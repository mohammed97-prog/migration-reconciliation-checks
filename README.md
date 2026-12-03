# migration-reconciliation-checks

A small Python script that compares a table before and after a data
migration. It uses SQLite so it runs anywhere, but the same approach works
with any database driver.

## What it checks

- row count on both sides
- duplicate keys on either side (a silent source of wrong totals)
- total of a numeric column (for example balances)
- rows missing in the target, unexpected rows in the target
- rows whose content differs, compared column by column
- rows that differ only by rounding, when `--tolerance` is set

## Try it

```
python make_sample_dbs.py
python reconcile.py --source-db source.db --target-db target.db \
    --table accounts --key id --columns holder,balance --amount-column balance
python -m unittest
```

Add `--tolerance 0.01` to a run where the target stores amounts at a
different scale, so values that differ by a cent are reported as `rounded`
instead of `changed`.

The run prints `problem_keys`, the number of keys with at least one problem.
Add `--exceptions-csv problems.csv` to write one line per problem key, which
can be handed to whoever fixes the data.

The exit code is 0 when everything matches and 1 otherwise, so it can be used
in a cutover checklist or a CI job.
