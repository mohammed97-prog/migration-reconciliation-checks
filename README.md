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
- columns that must not be empty, when `--required-cols` is set, so a null
  account number or holder name does not slip through
- columns left out of the row comparison, when `--ignore-cols` is set, for
  values the migration sets itself such as an update timestamp

## Try it

```
python make_sample_dbs.py
python reconcile.py --source-db source.db --target-db target.db \
    --table accounts --key id --columns holder,balance --amount-column balance
python -m unittest
```

Add `--required-cols holder` to a run where a column must not be null or blank
on either side. The keys with an empty value are listed as `empty_in_source`
and `empty_in_target`, and they fail the run like any other problem.

Add `--tolerance 0.01` to a run where the target stores amounts at a
different scale, so values that differ by a cent are reported as `rounded`
instead of `changed`.

Add `--ignore-cols updated_at` to leave a column out of the row comparison.
The column is still selected and listed under `ignored_columns`, but a
difference in it is not a mismatch.

Add `--column-report` to see which columns the differences sit in, as a count
of rows per column, which usually points at the mapping that went wrong.

The run prints `problem_keys`, the number of keys with at least one problem.
Add `--exceptions-csv problems.csv` to write one line per problem key, which
can be handed to whoever fixes the data.

The exit code is 0 when everything matches and 1 otherwise, so it can be used
in a cutover checklist or a CI job.

## Date window

A migration can also load the right rows with the wrong dates, which the row
comparison only catches when the date is one of the compared columns and the
target happens to differ. Pass the date column and the window the data should
sit in and the keys outside it are listed on both sides:

```
python reconcile.py --source-db source.db --target-db target.db \
    --table accounts --key id --columns holder,opened_date,balance \
    --date-col opened_date --date-from 2026-11-01 --date-to 2026-11-30
```

Dates are compared as text, so the column has to sort the way it reads, which
ISO dates do. An empty date is left to `--required-cols` rather than counted
as out of range.

## Totals by branch

The row comparison catches a changed amount, but the business often wants the
total per branch or per product to agree as well. Pass the group column with
the amount column and the script prints the totals on both sides with the
difference, and fails the run when a group does not agree:

```
python reconcile.py --source-db source.db --target-db target.db \
    --table accounts --key id --columns branch,holder,balance \
    --amount-column balance --group-col branch
```

A group that exists on one side only is listed too, with zero on the other
side, so a branch that was dropped or added in the migration shows up.
