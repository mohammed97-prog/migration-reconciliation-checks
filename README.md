# migration-reconciliation-checks

A small Python script that compares a table before and after a data
migration. It uses SQLite so it runs anywhere, but the same approach works
with any database driver.

## What it checks

- row count on both sides
- duplicate keys on either side (a silent source of wrong totals)
- total of a numeric column (for example balances)
- rows missing in the target, unexpected rows in the target
- rows whose content differs (compared with a SHA-256 hash per row)

## Try it

```
python make_sample_dbs.py
python reconcile.py --source-db source.db --target-db target.db \
    --table accounts --key id --columns holder,balance --amount-column balance
python -m unittest
```

The exit code is 0 when everything matches and 1 otherwise, so it can be used
in a cutover checklist or a CI job.
