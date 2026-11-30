"""Compare a source and a target table after a data migration.

Checks row counts, duplicate keys, a sum over a numeric column and a per-row
hash, and lists keys that are missing on either side or have different
content.
"""
import argparse
import hashlib
import sqlite3
import sys


def fetch_rows(conn, table, key, columns):
    cols = ", ".join([key] + columns)
    cur = conn.execute(f"SELECT {cols} FROM {table} ORDER BY {key}")
    return cur.fetchall()


def row_hash(values):
    text = "|".join("" if v is None else str(v) for v in values)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def duplicate_keys(rows):
    seen = set()
    dupes = set()
    for r in rows:
        if r[0] in seen:
            dupes.add(r[0])
        seen.add(r[0])
    return sorted(dupes)


def compare(source_rows, target_rows, amount_index=None):
    src = {r[0]: row_hash(r[1:]) for r in source_rows}
    tgt = {r[0]: row_hash(r[1:]) for r in target_rows}

    report = {
        "source_count": len(source_rows),
        "target_count": len(target_rows),
        "duplicate_keys_in_source": duplicate_keys(source_rows),
        "duplicate_keys_in_target": duplicate_keys(target_rows),
        "missing_in_target": sorted(set(src) - set(tgt)),
        "unexpected_in_target": sorted(set(tgt) - set(src)),
        "changed": sorted(k for k in src.keys() & tgt.keys() if src[k] != tgt[k]),
    }
    if amount_index is not None:
        report["source_total"] = round(sum(r[amount_index] for r in source_rows), 2)
        report["target_total"] = round(sum(r[amount_index] for r in target_rows), 2)
    return report


def is_clean(report):
    totals_match = report.get("source_total") == report.get("target_total")
    return (
        report["source_count"] == report["target_count"]
        and not report["duplicate_keys_in_source"]
        and not report["duplicate_keys_in_target"]
        and not report["missing_in_target"]
        and not report["unexpected_in_target"]
        and not report["changed"]
        and totals_match
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source-db", required=True)
    p.add_argument("--target-db", required=True)
    p.add_argument("--table", required=True)
    p.add_argument("--key", required=True)
    p.add_argument("--columns", required=True, help="comma separated columns to compare")
    p.add_argument("--amount-column", help="numeric column to total on both sides")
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
        )

    for name, value in report.items():
        print(f"{name}: {value}")
    ok = is_clean(report)
    print("RESULT:", "OK" if ok else "MISMATCH")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
