"""Compare a source and a target table after a data migration.

Checks row counts, duplicate keys, a sum over a numeric column and the
content of each row, and lists keys that are missing on either side, rows
that changed and rows that only differ by rounding.
"""
import argparse
import sqlite3
import sys


def fetch_rows(conn, table, key, columns):
    cols = ", ".join([key] + columns)
    cur = conn.execute(f"SELECT {cols} FROM {table} ORDER BY {key}")
    return cur.fetchall()


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def compare_rows(a, b, tolerance):
    """Compare two rows value by value.

    Returns "same", "rounded" when the only differences are numeric and
    within tolerance, or "changed".
    """
    if len(a) != len(b):
        return "changed"
    rounded = False
    for x, y in zip(a, b):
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


def duplicate_keys(rows):
    seen = set()
    dupes = set()
    for r in rows:
        if r[0] in seen:
            dupes.add(r[0])
        seen.add(r[0])
    return sorted(dupes)


def compare(source_rows, target_rows, amount_index=None, tolerance=0.0):
    src = {r[0]: r[1:] for r in source_rows}
    tgt = {r[0]: r[1:] for r in target_rows}

    changed = []
    rounded = []
    for key in sorted(src.keys() & tgt.keys()):
        state = compare_rows(src[key], tgt[key], tolerance)
        if state == "changed":
            changed.append(key)
        elif state == "rounded":
            rounded.append(key)

    report = {
        "source_count": len(source_rows),
        "target_count": len(target_rows),
        "duplicate_keys_in_source": duplicate_keys(source_rows),
        "duplicate_keys_in_target": duplicate_keys(target_rows),
        "missing_in_target": sorted(set(src) - set(tgt)),
        "unexpected_in_target": sorted(set(tgt) - set(src)),
        "changed": changed,
        "rounded": rounded,
        "tolerance": tolerance,
    }
    if amount_index is not None:
        report["source_total"] = round(sum(r[amount_index] for r in source_rows), 2)
        report["target_total"] = round(sum(r[amount_index] for r in target_rows), 2)
    return report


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
        and not report["missing_in_target"]
        and not report["unexpected_in_target"]
        and not report["changed"]
        and totals_match(report)
    )


def problem_count(report):
    """Number of keys with a problem (a key with two problems counts once)."""
    keys = set()
    for field in ("duplicate_keys_in_source", "duplicate_keys_in_target",
                  "missing_in_target", "unexpected_in_target", "changed"):
        keys.update(report[field])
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
    ]
    lines = ["key,issue"]
    for field, label in issues:
        for key in report[field]:
            lines.append(f"{key},{label}")
    return "\n".join(lines) + "\n"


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
    p.add_argument("--exceptions-csv",
                   help="write the keys with problems to this CSV file")
    args = p.parse_args()

    columns = [c.strip() for c in args.columns.split(",")]
    amount_index = None
    if args.amount_column:
        amount_index = 1 + columns.index(args.amount_column)

    with sqlite3.connect(args.source_db) as s, sqlite3.connect(args.target_db) as t:
        report = compare(
            fetch_rows(s, args.table, args.key, columns),
            fetch_rows(t, args.table, args.key, columns),
            amount_index,
            args.tolerance,
        )

    if args.exceptions_csv:
        with open(args.exceptions_csv, "w", encoding="utf-8") as f:
            f.write(exceptions_csv(report))

    for name, value in report.items():
        print(f"{name}: {value}")
    print("problem_keys:", problem_count(report))
    ok = is_clean(report)
    print("RESULT:", "OK" if ok else "MISMATCH")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
