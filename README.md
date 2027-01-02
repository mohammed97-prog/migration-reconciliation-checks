# migration-reconciliation-checks

A small Python script that compares a table before and after a data
migration. It uses SQLite so it runs anywhere, but the same approach works
with any database driver.

## What it checks

- row count on both sides
- duplicate keys on either side (a silent source of wrong totals)
- keys that are written differently but read the same once spaces and case are
  ignored (`1234` and ` 1234`, or `ACC-1` and `acc-1`), which a migration that
  trims or upper-cases keys on one side leaves behind as two accounts that are
  really one
- total of a numeric column (for example balances)
- rows missing in the target, unexpected rows in the target
- values repeated in a column that must hold one row per value, when
  `--unique-col` names it: two accounts sharing an account number after a
  merge leave every row intact on its own, so the row by row comparison cannot
  see it
- rows that differ only by upper and lower case, listed under `case_only`:
  upper-casing a code on one side leaves values that read the same and stop
  matching when they are used as a key
- rows where a number changed sign, listed under `sign_changed`: a debit
  posted as a credit keeps the same size and turns the account the other way
  round, which a total can hide
- rows whose values differ only by the spaces around them, listed under
  `whitespace_only`: a migration that padded a column, or trimmed it on one
  side only, leaves values that read the same on a report and stop matching
  when they are used as a key. The row still counts as changed, because the
  stored value is different
- dates that are not written as ISO dates, whenever `--date-col` is set:
  `01/11/2026` sorts and filters wrongly against a window that compares text,
  so the row can be inside the window and still be reported as outside it
- rows whose content differs, compared column by column, with the first ten
  shown key by key and column by column so the reviewer sees the values that
  moved without opening either database. The samples come out biggest change
  first, measured on the numbers, so a balance that moved by fifty thousand is
  read before one that moved by a cent and a text-only change comes last
- which compared columns carry the changes, under `changed_by_column`, when
  column names are given, so a migration that moved one field is obvious
- columns that must hold no empty value at all, when
  `--require-non-empty-cols` names them, for a column a load quietly blanked
- a ceiling on the empty values, when `--max-empty` is set: a load that lost
  data is reported as `empty_over_limit` and on the summary line
- a ceiling on the changed rows, when `--max-changed` is set: a load that
  changed more than it should is reported as `changed_over_limit` and on the
  summary line
- a floor on the target row count, when `--min-rows` is set: a load that
  stopped halfway is reported as `row_shortfall` and on the summary line
- columns that must be there, when `--require-cols` names them: a name that is
  not among the compared columns is reported under `missing_columns` and on the
  summary line, for a load that silently drops a column
- rows that hold nothing, when `--ignore-empty-rows` is set: a padded source or
  a file with blank lines leaves rows with a key and no values, which inflate
  the row count without being wrong on either side. The keys are listed under
  `empty_rows_in_source` and `empty_rows_in_target`, and the summary line says
  how many rows were left out
- how many changed rows are shown, when `--sample-limit` is set: the first ten
  are the default, and a reviewer chasing a mapping wants more or fewer
- rows that differ only by rounding, when `--tolerance` is set
- columns that must not be empty, when `--required-cols` is set, so a null
  account number or holder name does not slip through
- columns left out of the row comparison, when `--ignore-cols` is set, for
  values the migration sets itself such as an update timestamp
- child rows whose parent row is missing, when the `--parent-*` options are
  set, so a row that points at nothing after the migration is caught even
  though the child row itself is intact
- rows whose compared values repeat another key's values, when
  `--duplicate-rows` is set: a load that ran twice leaves every key present on
  both sides with every row matching its counterpart, and the figures that
  matter doubled, which the row by row comparison cannot see
- numbers written in a form a load cannot take, when `--number-col` names the
  column: `1,200.00`, ` 1200.00` and the like, which hold the right figure and
  still break a numeric column or land in the column beside it. They are listed
  per side under `number_format_in_source` and `number_format_in_target` with
  the value as it is written, because a spreadsheet export is the usual way
  they get in
- how many rows are empty in each compared column, on both sides: a migration
  that turns blanks into nulls, or fills nulls with a default, changes those
  counts without changing a single row in the row by row comparison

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

A long list is printed with its size in front and only the first ten keys,
so a migration that lost four thousand rows gives one readable line,
`missing_in_target: 4210 keys, first 10: [...]`, instead of four thousand. Add
`--full-lists` when the whole list is wanted, for example to pipe it into a
file.

Add `--summary-only` to print that summary line and the result and nothing
else, for a log or a CI job that reads one line. The exceptions CSV is still
written when it is asked for.

The first line of the run is a summary: how many rows changed, how many are
missing, how many are unexpected, how many keys are duplicated, how many are
empty and how many problem keys there are in total, so the size of the job is
known before the detail is read.

The run prints `problem_keys`, the number of keys with at least one problem.
Add `--exceptions-csv problems.csv` to write one line per problem key, which
can be handed to whoever fixes the data.

The exit code is 0 when everything matches and 1 otherwise, so it can be used
in a cutover checklist or a CI job.

## What changed, and by how much

`changed_samples` prints the first ten changed keys with the column, the source
value and the target value on each. It is the fastest way to see which mapping
went wrong: a whole column moving usually means a wrong source column, a few
rows usually means bad data. The count stays in `changed` and the full list in
the exceptions CSV.

## Empty values per column

Every run reports `empty_counts_in_source` and `empty_counts_in_target`, the
number of rows with a null or blank value in each compared column, and lists
any column where the two sides differ under `empty_count_mismatch`, which fails
the run. This is how a mapping that quietly replaces an empty value with a zero
or a default shows up, since the rows themselves compare as equal.

## A load that ran twice

A second run of the same load does not change any row the comparison looks at:
each key is still there, each row still matches its counterpart on the other
side. What changes is how many rows hold the same figures, which doubles a
balance or a count without a single row looking wrong. Ask for the check and
the run lists the keys whose values repeat another key's values, with the key
that held them first:

```
python reconcile.py --source-db source.db --target-db target.db \
    --table accounts --key id --columns holder,balance --duplicate-rows
```

Columns left out with `--ignore-cols` are left out of this check too, so a row
that only repeats a timestamp is not reported. A repeated row fails the run and
appears in the exceptions CSV.

## Numbers written in a form a load cannot take

The row comparison sees a value, not the way it is written: `1,200.00` and
`1200.00` are different text and the same figure. Pass the amount column and
the run says which rows are written in a form a numeric column rejects:

```
python reconcile.py --source-db source.db --target-db target.db \
    --table accounts --key id --columns holder,balance \
    --number-col balance
```

A value is reported when it is a number carrying padding or thousands
separators in proper groups. Anything else that is not a plain number, such as
a word in the column, is left to the value comparison rather than reported
here. The check says where the file will break, not that the migration lost
anything, so it is reported and does not change the result on its own.

## Reference check

A child row can be copied perfectly and still be broken, because the row it
points at did not come across. Point the run at the parent table and it lists
the child keys whose reference is not there:

```
python reconcile.py --source-db source.db --target-db target.db \
    --table accounts --key id --columns holder,balance,branch_id \
    --parent-db source.db --parent-table branches --parent-key id \
    --parent-col branch_id
```

The keys land in `orphans_in_source` and `orphans_in_target`, fail the run, and
appear in the exceptions CSV. An empty reference is not counted here: it is a
missing value, which `--required-cols` covers, rather than a reference that
points at nothing.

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

## Keys that look the same

A migration often trims or upper-cases keys on the target, so ` 1234` and
`1234` end up as two rows that reconcile by key but are one account. The check
runs on every run and lists the keys under `key_shape_in_source` and
`key_shape_in_target`, cleaned key first and the ways it was written after it:

```
key_shape_in_target: {'1234': ['1234', ' 1234']}
```

A key written with spaces or in another case, and a key that reads the same as
another one, fail the run like any other problem and appear in the exceptions
CSV as `key shape in source` or `key shape in target`.

A group whose row count differs fails the run as well and is listed under
`group_count_mismatch`, so a branch that lost rows while another gained them
does not slip through on the totals alone.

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
