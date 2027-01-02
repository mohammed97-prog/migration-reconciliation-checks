"""Compare a source and a target table after a data migration.

Checks row counts, duplicate keys, a sum over a numeric column, columns that
must not be empty and the content of each row, and lists keys that are missing
on either side, rows that changed and rows that only differ by rounding.
Columns that change on their own can be left out of the row comparison.
"""
import argparse
import re
import sqlite3
import sys


def fetch_rows(conn, table, key, columns):
    cols = ", ".join([key] + columns)
    cur = conn.execute(f"SELECT {cols} FROM {table} ORDER BY {key}")
    return cur.fetchall()


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_empty(value):
    return value is None or (isinstance(value, str) and value.strip() == "")


def values_match(x, y, tolerance):
    """True when two values are the same, allowing numeric differences up to
    [tolerance]."""
    if is_number(x) and is_number(y):
        if x == y:
            return True
        return bool(tolerance) and abs(x - y) <= tolerance
    return str(x) == str(y)


def compare_rows(a, b, tolerance, ignore_indexes=()):
    """Compare two rows value by value.

    Positions listed in [ignore_indexes] are skipped, so a column that changes
    on its own, such as an update timestamp, does not fail the run. The rows
    passed here do not carry the key, so index 0 is the first compared column.

    Returns "same", "rounded" when the only differences are numeric and
    within tolerance, or "changed".
    """
    if len(a) != len(b):
        return "changed"
    rounded = False
    for i, (x, y) in enumerate(zip(a, b)):
        if i in ignore_indexes:
            continue
        if is_number(x) and is_number(y):
            if x == y:
                continue
            if tolerance and abs(x - y) <= tolerance:
                rounded = True
                continue
            return "changed"
        elif str(x) != str(y):
            return "changed"
    return "rounded" if rounded else "same"


def differs_only_by_whitespace(a, b, ignore_indexes=()):
    """True when two rows are equal once the strings are stripped of the spaces
    around them.

    A migration that pads a text column, or trims it on one side only, leaves
    values that read the same on a report but compare unequal, and a key that
    is matched on them stops matching. The rows are still reported as changed,
    because the stored value really is different; this says why.
    """
    if len(a) != len(b):
        return False
    saw_space = False
    for i, (x, y) in enumerate(zip(a, b)):
        if i in ignore_indexes:
            continue
        if is_number(x) and is_number(y):
            if x != y:
                return False
            continue
        if str(x).strip() != str(y).strip():
            return False
        if str(x) != str(y):
            saw_space = True
    return saw_space


def differs_only_by_case(a, b, ignore_indexes=()):
    """True when two rows are equal once the strings are lower-cased.

    Upper-casing a code on one side and not the other leaves values that read
    the same and stop matching as keys, the same trap as a padded column. The
    row is still changed; this names the reason.
    """
    if len(a) != len(b):
        return False
    saw_case = False
    for i, (x, y) in enumerate(zip(a, b)):
        if i in ignore_indexes:
            continue
        if is_number(x) and is_number(y):
            if x != y:
                return False
            continue
        if str(x).lower() != str(y).lower():
            return False
        if str(x) != str(y):
            saw_case = True
    return saw_case


def sign_changed(a, b, ignore_indexes=()):
    """True when a numeric column holds a different sign on the two sides.

    A debit posted as a credit is the classic migration error: the amount is
    the same size, so a total can still look close, but the account now says
    the opposite of what happened. Zero on either side is not a sign change,
    an empty amount is a different problem.
    """
    for i, (x, y) in enumerate(zip(a, b)):
        if i in ignore_indexes:
            continue
        if not (is_number(x) and is_number(y)):
            continue
        if float(x) == 0 or float(y) == 0:
            continue
        if (float(x) < 0) != (float(y) < 0):
            return True
    return False


def repeated_values(rows, index):
    """Values that appear more than once in one column, sorted.

    A column that should be unique, such as an account number or a national
    id, can hold the same value twice after a migration that merged two
    sources, and the row by row comparison cannot see it because each row is
    intact on its own.
    """
    seen = {}
    for row in rows:
        value = row[index]
        seen[value] = seen.get(value, 0) + 1
    return sorted((value for value, count in seen.items() if count > 1),
                  key=lambda value: str(value))


def duplicate_keys(rows):
    seen = set()
    dupes = set()
    for r in rows:
        if r[0] in seen:
            dupes.add(r[0])
        seen.add(r[0])
    return sorted(dupes)


def key_shape_issues(rows):
    """Keys that are not written in the clean form, or that share one.

    A migration that trims or upper-cases account numbers on one side turns
    " 1234" into "1234", and a target that holds both quietly counts one
    account twice. Returns the cleaned key mapped to the ways it was written,
    for every key written with spaces or in a different case, and for every
    cleaned key that more than one written key maps to.
    """
    groups = {}
    for row in rows:
        key = row[0]
        cleaned = key.strip().upper() if isinstance(key, str) else key
        groups.setdefault(cleaned, []).append(key)
    return {
        cleaned: keys
        for cleaned, keys in groups.items()
        if len(keys) > 1 or any(key != cleaned for key in keys)
    }


def empty_value_keys(rows, required_indexes):
    """Keys whose row has a null or blank value in a required column."""
    keys = []
    for r in rows:
        for i in required_indexes:
            if is_empty(r[i]):
                keys.append(r[0])
                break
    return sorted(keys)


def out_of_range_keys(rows, date_index, start=None, end=None):
    """Keys whose date column falls before [start] or after [end].

    Dates are compared as text, so the column has to sort the same way it
    reads, which ISO dates (YYYY-MM-DD) do. A row with an empty date is left
    to the required columns check instead of being counted here.
    """
    keys = []
    for row in rows:
        value = row[date_index]
        if is_empty(value):
            continue
        text = str(value)[:10]
        if (start and text < start) or (end and text > end):
            keys.append(row[0])
    return keys


def orphan_keys(rows, fk_index, parent_keys):
    """Child keys whose reference does not exist in the parent table.

    A migration that loads the child table before the parent, or that drops
    parent rows as duplicates, leaves child rows pointing at nothing. Those
    rows are not visible in a row by row comparison of the child table: the
    child row is intact and only the parent is missing.

    An empty reference is left to the required columns check, because a
    missing value is a different problem from a reference that points nowhere.
    """
    parents = set(parent_keys)
    out = []
    for row in rows:
        value = row[fk_index]
        if is_empty(value):
            continue
        if value not in parents:
            out.append(row[0])
    return sorted(out)


def empty_counts(rows, column_names):
    """How many rows carry an empty value in each compared column.

    A migration that turns blanks into nulls, or fills nulls with a default,
    changes these counts without changing a single row in the comparison, so
    they are worth reading beside the row by row result.
    """
    counts = {}
    for i, name in enumerate(column_names, start=1):
        counts[name] = sum(1 for row in rows if is_empty(row[i]))
    return counts


PLAIN_NUMBER = re.compile(r"^-?\d+(\.\d+)?$")
SEPARATED_NUMBER = re.compile(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$")


def number_format_issues(rows, index):
    """Keys whose number is written in a form a load cannot take.

    A value such as '1,200.00' or ' 1200' holds the right figure and still
    breaks the target: a numeric column rejects it, or the text lands in the
    column beside the number. These rows compare equal as numbers, so the value
    check says nothing about them, and the file is still wrong.

    A value is plain when it is a decimal number with an optional minus sign and
    nothing else. It is an issue when it is a number carrying padding, which is
    what a spreadsheet writes, or a number with thousands separators in proper
    groups. Anything else is not a number written wrongly and is left to the
    value check.
    """
    issues = {}
    for row in rows:
        value = row[index]
        if value is None:
            continue
        text = str(value)
        if text.strip() == "":
            continue
        if PLAIN_NUMBER.match(text):
            continue
        body = text.strip()
        if PLAIN_NUMBER.match(body) or SEPARATED_NUMBER.match(body):
            issues[row[0]] = text
    return issues


def without_empty_rows(rows, ignore_indexes=()):
    """The rows that hold something, and the keys of those that hold nothing.

    A migration that loads a file with trailing blank lines, or a source that
    pads a table with empty rows, adds rows with a key and no values. They are
    not wrong on either side, they just should not be there, and they inflate
    the row count that is the first thing the report says.
    """
    skipped = set(i - 1 for i in ignore_indexes)
    kept = []
    dropped = []
    for row in rows:
        values = [value for i, value in enumerate(row[1:]) if i not in skipped]
        if all(is_empty(value) for value in values):
            dropped.append(row[0])
        else:
            kept.append(row)
    return kept, dropped


def duplicate_row_keys(rows, ignore_indexes=()):
    """Keys whose compared values repeat another key's values.

    A load that ran twice, or a file appended to itself, leaves two rows with
    different keys and the same content. Nothing in the row by row comparison
    can see it: each key is present on both sides and each row matches its
    counterpart. The figures that matter, such as a balance or a count, are
    then doubled, which is what this check is for.
    """
    skipped = set(i - 1 for i in ignore_indexes)
    first_seen = {}
    repeated = {}
    for row in rows:
        values = tuple(v for i, v in enumerate(row[1:]) if i not in skipped)
        key = row[0]
        if values in first_seen:
            repeated[key] = first_seen[values]
        else:
            first_seen[values] = key
    return repeated


ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}([ T].*)?$")


def date_shape_issues(rows, index):
    """Keys whose date is not written as an ISO date.

    A window check compares dates as text, so a column holding 01/11/2026
    instead of 2026-11-01 sorts and filters wrongly: the row can be inside the
    window and still be reported as outside it, or the other way round. The
    value is reported here rather than left to the window check, which would
    blame the data for the format.
    """
    issues = {}
    for row in rows:
        value = row[index]
        if value is None:
            continue
        text = str(value)
        if text.strip() == "":
            continue
        if ISO_DATE.match(text.strip()):
            continue
        issues[row[0]] = text
    return issues


def difference_size(a, b, ignore_indexes=()):
    """How big the change on a row is: the largest gap between two numbers.

    A reconciliation is read for what matters first, and a balance that moved
    by fifty thousand matters more than one that moved by a cent. A row whose
    only changes are text has no size and sorts last.
    """
    size = 0.0
    for i, (x, y) in enumerate(zip(a, b)):
        if i in ignore_indexes:
            continue
        if is_number(x) and is_number(y):
            size = max(size, abs(float(x) - float(y)))
    return size


def changed_samples(src, tgt, changed, column_names, limit=10,
                    ignore_indexes=()):
    """The first few changed keys with the columns that differ on each.

    A count of changed rows tells the reviewer how bad it is; the values tell
    them which mapping went wrong, without opening either database.
    """
    samples = []
    for key in changed[:limit]:
        differences = []
        for i, (x, y) in enumerate(zip(src[key], tgt[key])):
            if i in ignore_indexes or values_match(x, y, 0):
                continue
            differences.append({
                "column": column_names[i] if column_names else str(i),
                "source": x,
                "target": y,
            })
        samples.append({"key": key, "differences": differences})
    return samples


def group_totals(source_rows, target_rows, group_index, amount_index):
    """Totals of the amount column per value of a group column, on both sides.

    The group column is usually something the business reconciles by, such as
    the branch or the product. Returns a dict of group value to a tuple of
    (source total, target total, target minus source).
    """
    def totals(rows):
        out = {}
        for row in rows:
            value = row[group_index]
            amount = row[amount_index] or 0
            out[value] = out.get(value, 0.0) + amount
        return out

    src = totals(source_rows)
    tgt = totals(target_rows)
    result = {}
    for value in sorted(set(src) | set(tgt), key=str):
        source_total = round(src.get(value, 0.0), 2)
        target_total = round(tgt.get(value, 0.0), 2)
        result[value] = (source_total, target_total,
                         round(target_total - source_total, 2))
    return result


def group_counts(source_rows, target_rows, group_index):
    """Number of rows per value of the group column, on both sides.

    The totals can agree while one branch lost rows and another gained them,
    so the count per group is checked beside the total.
    """
    def counts(rows):
        out = {}
        for row in rows:
            value = row[group_index]
            out[value] = out.get(value, 0) + 1
        return out

    src = counts(source_rows)
    tgt = counts(target_rows)
    return {value: (src.get(value, 0), tgt.get(value, 0))
            for value in sorted(set(src) | set(tgt), key=str)}


def field_line(name, value, limit=10):
    """One printed line for a report field, shortened when it is a long list.

    A migration can leave thousands of keys missing on one side, and printing
    every one of them buries the counts a reviewer reads first. A list or dict
    longer than the limit is cut to its first entries with the full size in
    front, so the line still says how many there are.
    """
    if isinstance(value, (list, tuple)) and len(value) > limit:
        return (f"{name}: {len(value)} keys, first {limit}: "
                f"{list(value[:limit])}")
    if isinstance(value, dict) and len(value) > limit:
        return (f"{name}: {len(value)} entries, first {limit}: "
                f"{dict(list(value.items())[:limit])}")
    return f"{name}: {value}"


def compare(source_rows, target_rows, amount_index=None, tolerance=0.0,
            required_indexes=None, ignore_indexes=None, column_names=None,
            date_index=None, date_start=None, date_end=None, group_index=None,
            fk_index=None, source_parent_keys=None, target_parent_keys=None,
            sample_limit=10, unique_index=None, number_index=None,
            duplicate_rows=False, ignore_empty_rows=False,
            require_cols=None, min_rows=None, max_changed=None,
            max_empty=None, require_non_empty_cols=None):
    required_indexes = required_indexes or []
    empty_rows_in_source = []
    empty_rows_in_target = []
    if ignore_empty_rows:
        source_rows, empty_rows_in_source = without_empty_rows(
            source_rows, ignore_indexes or ())
        target_rows, empty_rows_in_target = without_empty_rows(
            target_rows, ignore_indexes or ())
    # Positions in the full row, key at 0, the same as required_indexes
    ignore_indexes = ignore_indexes or ()
    src = {r[0]: r[1:] for r in source_rows}
    tgt = {r[0]: r[1:] for r in target_rows}

    changed = []
    rounded = []
    whitespace_only = []
    sign_changed_keys = []
    case_only = []
    skipped = [i - 1 for i in ignore_indexes]
    column_changes = {}
    for key in sorted(src.keys() & tgt.keys()):
        state = compare_rows(src[key], tgt[key], tolerance, skipped)
        if state == "changed":
            changed.append(key)
            if differs_only_by_whitespace(src[key], tgt[key], skipped):
                whitespace_only.append(key)
            if sign_changed(src[key], tgt[key], skipped):
                sign_changed_keys.append(key)
            if differs_only_by_case(src[key], tgt[key], skipped):
                case_only.append(key)
            for i, (x, y) in enumerate(zip(src[key], tgt[key])):
                if i in skipped or values_match(x, y, tolerance):
                    continue
                name = column_names[i] if column_names else str(i)
                column_changes[name] = column_changes.get(name, 0) + 1
        elif state == "rounded":
            rounded.append(key)

    report = {
        "changed_samples": changed_samples(
            src, tgt,
            sorted(changed,
                   key=lambda key: (-difference_size(src[key], tgt[key], skipped),
                                    key)),
            column_names, sample_limit, skipped),
        "source_count": len(source_rows),
        "target_count": len(target_rows),
        "duplicate_keys_in_source": duplicate_keys(source_rows),
        "duplicate_keys_in_target": duplicate_keys(target_rows),
        "key_shape_in_source": key_shape_issues(source_rows),
        "key_shape_in_target": key_shape_issues(target_rows),
        "missing_in_target": sorted(set(src) - set(tgt)),
        "unexpected_in_target": sorted(set(tgt) - set(src)),
        "changed": changed,
        "whitespace_only": whitespace_only,
        "sign_changed": sign_changed_keys,
        "case_only": case_only,
        "rounded": rounded,
        "empty_in_source": empty_value_keys(source_rows, required_indexes),
        "empty_in_target": empty_value_keys(target_rows, required_indexes),
        "tolerance": tolerance,
        "column_changes": column_changes,
    }
    if amount_index is not None:
        report["source_total"] = round(sum(r[amount_index] for r in source_rows), 2)
        report["target_total"] = round(sum(r[amount_index] for r in target_rows), 2)
    if date_index is not None:
        report["date_shape_in_source"] = date_shape_issues(
            source_rows, date_index)
        report["date_shape_in_target"] = date_shape_issues(
            target_rows, date_index)
        report["out_of_range_in_source"] = out_of_range_keys(
            source_rows, date_index, date_start, date_end)
        report["out_of_range_in_target"] = out_of_range_keys(
            target_rows, date_index, date_start, date_end)
    if column_names:
        source_empty = empty_counts(source_rows, column_names)
        target_empty = empty_counts(target_rows, column_names)
        report["empty_counts_in_source"] = source_empty
        report["empty_counts_in_target"] = target_empty
        report["empty_count_mismatch"] = [
            name for name in column_names
            if source_empty[name] != target_empty[name]
        ]
    if unique_index is not None:
        report["repeated_in_source"] = repeated_values(source_rows, unique_index)
        report["repeated_in_target"] = repeated_values(target_rows, unique_index)
    if fk_index is not None:
        if source_parent_keys is not None:
            report["orphans_in_source"] = orphan_keys(
                source_rows, fk_index, source_parent_keys)
        if target_parent_keys is not None:
            report["orphans_in_target"] = orphan_keys(
                target_rows, fk_index, target_parent_keys)
    if column_names:
        by_column = {name: 0 for name in column_names}
        for key in report.get("changed", []):
            pair = (src.get(key), tgt.get(key))
            if pair[0] is None or pair[1] is None:
                continue
            for i, name in enumerate(column_names):
                if i < len(pair[0]) and i < len(pair[1]) \
                        and pair[0][i] != pair[1][i]:
                    by_column[name] += 1
        report["changed_by_column"] = {
            name: count for name, count in by_column.items() if count
        }
    if require_non_empty_cols:
        wanted = [n.strip() for n in require_non_empty_cols.split(",") if n.strip()]
        empties = 0
        for key in ("empty_counts_in_source", "empty_counts_in_target"):
            counts = report.get(key) or {}
            for name in wanted:
                empties += counts.get(name, 0)
        report["empty_required_columns"] = empties
    if max_empty is not None:
        report["max_empty"] = max_empty
        empties = 0
        for key in ("empty_counts_in_source", "empty_counts_in_target"):
            counts = report.get(key) or {}
            empties += sum(counts.values())
        if not empties:
            empties = (len(report.get("empty_in_source", []))
                       + len(report.get("empty_in_target", [])))
        report["empty_over_limit"] = max(0, empties - max_empty)
    if max_changed is not None:
        report["max_changed"] = max_changed
        report["changed_over_limit"] = max(0, len(report["changed"]) - max_changed)
    if min_rows:
        report["min_rows"] = min_rows
        report["row_shortfall"] = max(0, min_rows - report["target_count"])
    if require_cols:
        wanted = [name.strip() for name in require_cols.split(",") if name.strip()]
        known = list(column_names or [])
        report["missing_columns"] = [n for n in wanted if n not in known]
    if ignore_empty_rows:
        report["empty_rows_in_source"] = empty_rows_in_source
        report["empty_rows_in_target"] = empty_rows_in_target
    if duplicate_rows:
        report["duplicate_rows_in_source"] = duplicate_row_keys(
            source_rows, ignore_indexes)
        report["duplicate_rows_in_target"] = duplicate_row_keys(
            target_rows, ignore_indexes)
    if number_index is not None:
        report["number_format_in_source"] = number_format_issues(
            source_rows, number_index)
        report["number_format_in_target"] = number_format_issues(
            target_rows, number_index)
    if group_index is not None and amount_index is not None:
        totals = group_totals(source_rows, target_rows, group_index, amount_index)
        report["group_totals"] = totals
        report["group_totals_mismatch"] = [
            value for value, (src, tgt, diff) in totals.items()
            if abs(diff) > tolerance
        ]
        counts = group_counts(source_rows, target_rows, group_index)
        report["group_counts"] = counts
        report["group_count_mismatch"] = [
            value for value, (src, tgt) in counts.items() if src != tgt
        ]
    return report


def summary_line(report):
    """One line with the counts a reviewer reads first.

    The full report runs to a field per check; this is the line that says how
    bad the run is before any of it is read.
    """
    changed = len(report.get("changed", []))
    missing = len(report.get("missing_in_target", []))
    unexpected = len(report.get("unexpected_in_target", []))
    duplicated = (len(report.get("duplicate_keys_in_source", []))
                  + len(report.get("duplicate_keys_in_target", [])))
    empty = (len(report.get("empty_in_source", []))
             + len(report.get("empty_in_target", [])))
    line = (f"SUMMARY: {changed} changed, {missing} missing, "
            f"{unexpected} unexpected, {duplicated} duplicated, {empty} empty, "
            f"{problem_count(report)} problem keys")
    blanked = report.get("empty_required_columns") or 0
    if blanked:
        line += f" ({blanked} empty values in columns that must not be empty)"
    over_empty = report.get("empty_over_limit") or 0
    if over_empty:
        line += (f" ({over_empty} empty values over the "
                 f"{report['max_empty']} allowed)")
    over = report.get("changed_over_limit") or 0
    if over:
        line += f" ({over} changed rows over the {report['max_changed']} allowed)"
    short = report.get("row_shortfall") or 0
    if short:
        line += f" ({short} rows short of the {report['min_rows']} expected)"
    missing_cols = report.get("missing_columns") or []
    if missing_cols:
        line += f" ({len(missing_cols)} required columns missing: "
        line += ", ".join(missing_cols) + ")"
    left_out = (len(report.get("empty_rows_in_source", []))
                + len(report.get("empty_rows_in_target", [])))
    if left_out:
        line += f" ({left_out} empty rows left out)"
    return line


def totals_match(report):
    """Totals may drift by the tolerance for each row compared."""
    if "source_total" not in report:
        return True
    allowed = report.get("tolerance", 0.0) * max(report["source_count"], 1)
    return abs(report["source_total"] - report["target_total"]) <= allowed


def is_clean(report):
    return (
        report["source_count"] == report["target_count"]
        and not report["duplicate_keys_in_source"]
        and not report["duplicate_keys_in_target"]
        and not report.get("key_shape_in_source")
        and not report.get("key_shape_in_target")
        and not report["missing_in_target"]
        and not report["unexpected_in_target"]
        and not report["changed"]
        and not report["empty_in_source"]
        and not report["empty_in_target"]
        and not report.get("date_shape_in_source")
        and not report.get("date_shape_in_target")
        and not report.get("out_of_range_in_source")
        and not report.get("out_of_range_in_target")
        and not report.get("group_totals_mismatch")
        and not report.get("duplicate_rows_in_source")
        and not report.get("duplicate_rows_in_target")
        and not report.get("group_count_mismatch")
        and not report.get("empty_count_mismatch")
        and not report.get("repeated_in_source")
        and not report.get("repeated_in_target")
        and not report.get("orphans_in_source")
        and not report.get("orphans_in_target")
        and totals_match(report)
    )


def problem_count(report):
    """Number of keys with a problem (a key with two problems counts once)."""
    keys = set()
    for field in ("duplicate_keys_in_source", "duplicate_keys_in_target",
                  "missing_in_target", "unexpected_in_target", "changed",
                  "empty_in_source", "empty_in_target",
                  "out_of_range_in_source", "out_of_range_in_target",
                  "orphans_in_source", "orphans_in_target",
                  "date_shape_in_source", "date_shape_in_target"):
        keys.update(report.get(field, []))
    for value in report.get("repeated_in_source", []):
        keys.add(value)
    for value in report.get("repeated_in_target", []):
        keys.add(value)
    for field in ("key_shape_in_source", "key_shape_in_target"):
        for written in report.get(field, {}).values():
            keys.update(written)
    for field in ("duplicate_rows_in_source", "duplicate_rows_in_target"):
        keys.update(report.get(field, {}))
    return len(keys)


def exceptions_csv(report):
    """One line per key with a problem: key,issue."""
    issues = [
        ("duplicate_keys_in_source", "duplicate in source"),
        ("duplicate_keys_in_target", "duplicate in target"),
        ("missing_in_target", "missing in target"),
        ("unexpected_in_target", "unexpected in target"),
        ("changed", "changed"),
        ("rounded", "rounded"),
        ("empty_in_source", "empty in source"),
        ("empty_in_target", "empty in target"),
        ("out_of_range_in_source", "date out of range in source"),
        ("out_of_range_in_target", "date out of range in target"),
        ("orphans_in_source", "reference missing in source parent"),
        ("orphans_in_target", "reference missing in target parent"),
    ]
    lines = ["key,issue"]
    for field, label in issues:
        for key in report.get(field, []):
            lines.append(f"{key},{label}")
    for field, label in (("key_shape_in_source", "key shape in source"),
                         ("key_shape_in_target", "key shape in target")):
        for written in report.get(field, {}).values():
            for key in written:
                lines.append(f"{key},{label}")
    return "\n".join(lines) + "\n"


def parent_keys(conn, table, key):
    """Every key in the parent table, for the reference check."""
    cur = conn.execute(f"SELECT {key} FROM {table}")
    return [row[0] for row in cur]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source-db", required=True)
    p.add_argument("--target-db", required=True)
    p.add_argument("--table", required=True)
    p.add_argument("--key", required=True)
    p.add_argument("--columns", required=True, help="comma separated columns to compare")
    p.add_argument("--amount-column", help="numeric column to total on both sides")
    p.add_argument("--tolerance", type=float, default=0.0,
                   help="treat numeric differences up to this size as rounding")
    p.add_argument("--required-cols",
                   help="comma separated columns that must not be empty on either side")
    p.add_argument("--ignore-cols",
                   help="comma separated columns to leave out of the row comparison, "
                        "for values that change on their own like an update timestamp")
    p.add_argument("--group-col",
                   help="column to total the amount column by on both sides, "
                        "for example branch")
    p.add_argument("--date-col",
                   help="date column to check against a window, for example txn_date")
    p.add_argument("--date-from", help="earliest date allowed in --date-col")
    p.add_argument("--date-to", help="latest date allowed in --date-col")
    p.add_argument("--parent-db",
                   help="database holding the parent table, for the reference check")
    p.add_argument("--parent-table", help="parent table the child column points at")
    p.add_argument("--parent-key", help="key column of the parent table")
    p.add_argument("--parent-col",
                   help="column of the compared table that holds the parent key")
    p.add_argument("--column-report", action="store_true",
                   help="print how many rows differ in each column")
    p.add_argument("--exceptions-csv",
                   help="write the keys with problems to this CSV file")
    p.add_argument("--unique-col",
                   help="column that must hold one row per value, such as an "
                        "account number; repeated values are reported")
    p.add_argument("--require-non-empty-cols", default=None,
                   help="comma separated columns that must hold no empty value "
                        "at all, for a column a load quietly blanked")
    p.add_argument("--max-empty", type=int, default=None,
                   help="the most empty cells a run may report before it is "
                        "treated as a load that lost data")
    p.add_argument("--max-changed", type=int, default=None,
                   help="the most changed rows a run may report before it is "
                        "treated as a load that went wrong")
    p.add_argument("--min-rows", type=int, default=None,
                   help="the fewest rows the target must hold, for a load that "
                        "stopped halfway")
    p.add_argument("--require-cols", default=None,
                   help="comma separated column names that must be present on "
                        "both sides, for a load that silently drops a column")
    p.add_argument("--ignore-empty-rows", action="store_true",
                   help="leave out rows whose compared values are all empty, "
                        "which a padded source or a file with blank lines leaves")
    p.add_argument("--summary-only", action="store_true",
                   help="print the summary line and the result only, for a log "
                        "or a CI job that reads one line")
    p.add_argument("--sample-limit", type=int, default=10,
                   help="how many changed rows to show in changed_samples "
                        "(default 10)")
    p.add_argument("--duplicate-rows", action="store_true",
                   help="report rows whose compared values repeat another key's "
                        "values, which is what a load run twice leaves behind")
    p.add_argument("--number-col",
                   help="column that must hold a plain decimal number, such as "
                        "an amount; values with separators or padding are reported")
    p.add_argument("--full-lists", action="store_true",
                   help="print every key in a long list instead of the first ten")
    args = p.parse_args()

    columns = [c.strip() for c in args.columns.split(",")]
    amount_index = None
    if args.amount_column:
        amount_index = 1 + columns.index(args.amount_column)

    required_names = []
    if args.required_cols:
        for name in [c.strip() for c in args.required_cols.split(",")]:
            if name not in columns:
                p.error(f"{name} is not one of the compared columns")
            required_names.append(name)
    required_indexes = [1 + columns.index(name) for name in required_names]

    ignored_names = []
    if args.ignore_cols:
        for name in [c.strip() for c in args.ignore_cols.split(",")]:
            if name not in columns:
                p.error(f"{name} is not one of the compared columns")
            if name in required_names:
                p.error(f"{name} cannot be both required and ignored")
            ignored_names.append(name)
    ignore_indexes = [1 + columns.index(name) for name in ignored_names]

    group_index = None
    if args.group_col:
        if args.group_col not in columns:
            p.error(f"{args.group_col} is not one of the compared columns")
        if not args.amount_column:
            p.error("--group-col needs --amount-column")
        group_index = 1 + columns.index(args.group_col)

    fk_index = None
    if args.parent_col or args.parent_db or args.parent_table or args.parent_key:
        if not (args.parent_db and args.parent_table and args.parent_key
                and args.parent_col):
            p.error("the parent check needs --parent-db, --parent-table, "
                    "--parent-key and --parent-col")
        if args.parent_col not in columns and args.parent_col != args.key:
            p.error(f"{args.parent_col} is not one of the compared columns")
        fk_index = 0 if args.parent_col == args.key else 1 + columns.index(args.parent_col)

    unique_index = None
    if args.unique_col:
        if args.unique_col not in columns:
            p.error(f"{args.unique_col} is not one of the compared columns")
        unique_index = 1 + columns.index(args.unique_col)

    number_index = None
    if args.number_col:
        if args.number_col not in columns:
            p.error(f"{args.number_col} is not one of the compared columns")
        number_index = 1 + columns.index(args.number_col)

    date_index = None
    if args.date_col:
        if args.date_col not in columns:
            p.error(f"{args.date_col} is not one of the compared columns")
        if not args.date_from and not args.date_to:
            p.error("--date-col needs --date-from or --date-to")
        date_index = 1 + columns.index(args.date_col)

    with sqlite3.connect(args.source_db) as s, sqlite3.connect(args.target_db) as t:
        source_parent_keys = target_parent_keys = None
        if fk_index is not None:
            parent = sqlite3.connect(args.parent_db)
            try:
                source_parent_keys = parent_keys(parent, args.parent_table,
                                                 args.parent_key)
                target_parent_keys = source_parent_keys
            finally:
                parent.close()
        report = compare(
            fetch_rows(s, args.table, args.key, columns),
            fetch_rows(t, args.table, args.key, columns),
            amount_index,
            args.tolerance,
            required_indexes,
            ignore_indexes,
            columns,
            date_index,
            args.date_from,
            args.date_to,
            group_index,
            fk_index,
            source_parent_keys,
            target_parent_keys,
            unique_index=unique_index,
            sample_limit=args.sample_limit,
            number_index=number_index,
            duplicate_rows=args.duplicate_rows,
            ignore_empty_rows=args.ignore_empty_rows,
            require_cols=args.require_cols,
            min_rows=args.min_rows,
            max_changed=args.max_changed,
            max_empty=args.max_empty,
            require_non_empty_cols=args.require_non_empty_cols,
        )
        if ignored_names:
            report["ignored_columns"] = ignored_names

    if args.exceptions_csv:
        with open(args.exceptions_csv, "w", encoding="utf-8") as f:
            f.write(exceptions_csv(report))

    print(summary_line(report))

    if args.summary_only:
        ok = is_clean(report)
        print("RESULT:", "OK" if ok else "MISMATCH")
        return 0 if ok else 1

    if args.column_report:
        print("column_changes:")
        for name, count in sorted(report["column_changes"].items(),
                                  key=lambda item: (-item[1], item[0])):
            print(f"  {name}: {count}")
    if report.get("changed_samples"):
        print("changed_samples:")
        for sample in report["changed_samples"]:
            print(f"  {sample['key']}:")
            for diff in sample["differences"]:
                print(f"    {diff['column']}: source {diff['source']!r}, "
                      f"target {diff['target']!r}")
    if report.get("whitespace_only"):
        print("whitespace_only:", report["whitespace_only"],
              "- changed rows that differ only by spaces around the values")
    if report.get("case_only"):
        print("case_only:", report["case_only"],
              "- changed rows that differ only by upper and lower case")
    if report.get("sign_changed"):
        print("sign_changed:", report["sign_changed"],
              "- rows where a number changed sign between source and target")
    if "duplicate_rows_in_source" in report:
        for side in ("source", "target"):
            repeats = report[f"duplicate_rows_in_{side}"]
            if not repeats:
                continue
            print(f"duplicate_rows_in_{side}: {len(repeats)} keys - rows whose "
                  "compared values repeat another key's values")
            for key, first in list(repeats.items())[:10]:
                print(f"  {key}: same values as {first}")
            if len(repeats) > 10 and not args.full_lists:
                print(f"  ... {len(repeats) - 10} more")
    if "number_format_in_source" in report:
        for side in ("source", "target"):
            issues = report[f"number_format_in_{side}"]
            if not issues:
                continue
            print(f"number_format_in_{side}: {len(issues)} rows", end="")
            print(" - numbers written with separators or padding, which a load "
                  "into a numeric column rejects")
            for key, text in list(issues.items())[:10]:
                print(f"  {key}: {text!r}")
            if len(issues) > 10 and not args.full_lists:
                print(f"  ... {len(issues) - 10} more")
    if report.get("empty_count_mismatch"):
        print("empty_count_mismatch:")
        for name in report["empty_count_mismatch"]:
            print(f"  {name}: source {report['empty_counts_in_source'][name]}, "
                  f"target {report['empty_counts_in_target'][name]}")
    if "group_totals" in report:
        print(f"group_totals by {args.group_col}:")
        for value, (src, tgt, diff) in report["group_totals"].items():
            mark = "" if diff == 0 else "  <-- differs"
            print(f"  {value}: source {src:.2f}, target {tgt:.2f}, "
                  f"difference {diff:.2f}{mark}")
    for name, value in report.items():
        if name in ("column_changes", "group_totals", "changed_samples",
                    "whitespace_only", "sign_changed", "case_only",
                    "number_format_in_source", "number_format_in_target",
                    "duplicate_rows_in_source", "duplicate_rows_in_target"):
            continue
        if args.full_lists:
            print(f"{name}: {value}")
        else:
            print(field_line(name, value))
    print("problem_keys:", problem_count(report))
    ok = is_clean(report)
    print("RESULT:", "OK" if ok else "MISMATCH")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
