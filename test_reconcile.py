import unittest

from reconcile import (changed_samples, compare, duplicate_keys,
                       date_shape_issues, duplicate_row_keys, empty_counts,
                       without_empty_rows,
                       exceptions_csv, field_line, is_clean, key_shape_issues,
                       number_format_issues, orphan_keys, problem_count,
                       summary_line)


class CompareTests(unittest.TestCase):
    def test_identical_tables_are_clean(self):
        rows = [(1, "a", 10.0), (2, "b", 20.0)]
        self.assertTrue(is_clean(compare(rows, list(rows), amount_index=2)))

    def test_missing_and_extra_rows(self):
        src = [(1, "a", 10.0), (2, "b", 20.0)]
        tgt = [(1, "a", 10.0), (3, "c", 5.0)]
        report = compare(src, tgt)
        self.assertEqual(report["missing_in_target"], [2])
        self.assertEqual(report["unexpected_in_target"], [3])

    def test_changed_row_detected(self):
        src = [(1, "a", 10.0)]
        tgt = [(1, "a", 11.0)]
        report = compare(src, tgt, amount_index=2)
        self.assertEqual(report["changed"], [1])
        self.assertFalse(is_clean(report))

    def test_duplicate_keys_are_reported(self):
        src = [(1, "a", 10.0), (1, "a", 10.0), (2, "b", 20.0)]
        tgt = [(1, "a", 10.0), (2, "b", 20.0)]
        report = compare(src, tgt, amount_index=2)
        self.assertEqual(report["duplicate_keys_in_source"], [1])
        self.assertEqual(report["duplicate_keys_in_target"], [])
        self.assertFalse(is_clean(report))

    def test_duplicate_keys_in_target_fail_the_check(self):
        src = [(1, "a", 10.0)]
        tgt = [(1, "a", 10.0), (1, "a", 10.0)]
        report = compare(src, tgt)
        self.assertEqual(report["duplicate_keys_in_target"], [1])
        self.assertFalse(is_clean(report))

    def test_ignored_column_is_not_compared(self):
        src = [(1, "a", 10.0, "2026-11-01 10:00:00")]
        tgt = [(1, "a", 10.0, "2026-11-02 09:30:00")]
        report = compare(src, tgt, ignore_indexes=(3,))
        self.assertEqual(report["changed"], [])
        self.assertTrue(is_clean(report))

    def test_other_columns_are_still_compared_when_one_is_ignored(self):
        src = [(1, "a", 10.0, "2026-11-01")]
        tgt = [(1, "b", 10.0, "2026-11-02")]
        report = compare(src, tgt, ignore_indexes=(3,))
        self.assertEqual(report["changed"], [1])
        self.assertFalse(is_clean(report))

    def test_ignoring_every_value_column_leaves_only_the_key(self):
        src = [(1, "a", 10.0)]
        tgt = [(1, "z", 99.0)]
        report = compare(src, tgt, ignore_indexes=(1, 2))
        self.assertTrue(is_clean(report))

    def test_column_changes_count_the_rows_that_differ_per_column(self):
        src = [(1, "a", 10.0), (2, "b", 20.0), (3, "c", 30.0)]
        tgt = [(1, "a", 10.0), (2, "z", 20.0), (3, "c", 31.0)]
        report = compare(src, tgt, column_names=["holder", "balance"])
        self.assertEqual(report["column_changes"], {"holder": 1, "balance": 1})

    def test_an_ignored_column_is_left_out_of_the_column_changes(self):
        src = [(1, "a", "2026-11-01")]
        tgt = [(1, "a", "2026-11-02")]
        report = compare(src, tgt, ignore_indexes=(2,),
                         column_names=["holder", "updated_at"])
        self.assertEqual(report["column_changes"], {})

    def test_duplicate_keys_helper(self):
        self.assertEqual(duplicate_keys([]), [])
        self.assertEqual(duplicate_keys([(1,), (2,), (1,), (1,)]), [1])



    def test_rounding_within_tolerance_is_not_a_change(self):
        src = [(1, "a", 10.005)]
        tgt = [(1, "a", 10.0)]
        strict = compare(src, tgt, amount_index=2)
        self.assertEqual(strict["changed"], [1])
        self.assertFalse(is_clean(strict))

        lenient = compare(src, tgt, amount_index=2, tolerance=0.01)
        self.assertEqual(lenient["changed"], [])
        self.assertEqual(lenient["rounded"], [1])
        self.assertTrue(is_clean(lenient))

    def test_tolerance_does_not_hide_a_real_difference(self):
        report = compare([(1, "a", 100.0)], [(1, "a", 100.5)],
                         amount_index=2, tolerance=0.01)
        self.assertEqual(report["changed"], [1])
        self.assertFalse(is_clean(report))

    def test_totals_use_tolerance(self):
        src = [(1, "a", 10.0), (2, "b", 10.0)]
        tgt = [(1, "a", 10.004), (2, "b", 10.004)]
        report = compare(src, tgt, amount_index=2, tolerance=0.01)
        self.assertEqual(report["rounded"], [1, 2])
        self.assertTrue(is_clean(report))

    def test_text_differences_ignore_tolerance(self):
        report = compare([(1, "Amal")], [(1, "Amal ")], tolerance=1.0)
        self.assertEqual(report["changed"], [1])
        self.assertFalse(is_clean(report))


    def test_exceptions_csv_lists_each_problem_key(self):
        src = [(1, "a", 10.0), (2, "b", 20.0), (3, "c", 5.0)]
        tgt = [(1, "a", 11.0), (3, "c", 5.0), (9, "x", 1.0)]
        text = exceptions_csv(compare(src, tgt))
        self.assertEqual(text.splitlines(),
                         ["key,issue", "2,missing in target",
                          "9,unexpected in target", "1,changed"])

    def test_exceptions_csv_is_header_only_when_clean(self):
        rows = [(1, "a", 10.0)]
        self.assertEqual(exceptions_csv(compare(rows, list(rows))), "key,issue\n")

    def test_problem_count_counts_a_key_once(self):
        src = [(1, "a", 10.0), (1, "a", 10.0), (2, "b", 5.0)]
        tgt = [(1, "a", 11.0), (3, "c", 1.0)]
        report = compare(src, tgt)
        self.assertEqual(problem_count(report), 3)
        self.assertEqual(problem_count(compare([(1, "a")], [(1, "a")])), 0)

if __name__ == "__main__":
    unittest.main()

class RequiredColumnTests(unittest.TestCase):
    def test_empty_value_in_source_is_reported(self):
        src = [(1, "", 10.0), (2, "b", 20.0)]
        tgt = [(1, "a", 10.0), (2, "b", 20.0)]
        report = compare(src, tgt, required_indexes=[1])
        self.assertEqual(report["empty_in_source"], [1])
        self.assertEqual(report["empty_in_target"], [])
        self.assertFalse(is_clean(report))

    def test_empty_value_in_target_is_reported(self):
        src = [(1, "a", 10.0)]
        tgt = [(1, None, 10.0)]
        report = compare(src, tgt, required_indexes=[1])
        self.assertEqual(report["empty_in_target"], [1])
        self.assertFalse(is_clean(report))

    def test_filled_columns_are_clean(self):
        rows = [(1, "a", 10.0), (2, "b", 20.0)]
        report = compare(rows, list(rows), amount_index=2, required_indexes=[1, 2])
        self.assertEqual(report["empty_in_source"], [])
        self.assertTrue(is_clean(report))

    def test_empty_value_counts_once_in_problem_count(self):
        src = [(1, "", 10.0)]
        tgt = [(1, None, 11.0)]
        report = compare(src, tgt, required_indexes=[1])
        self.assertEqual(problem_count(report), 1)

    def test_empty_values_appear_in_the_exceptions_csv(self):
        src = [(1, "", 10.0)]
        tgt = [(1, "a", 10.0)]
        report = compare(src, tgt, required_indexes=[1])
        csv = exceptions_csv(report)
        self.assertIn("1,empty in source", csv)

    def test_dates_outside_the_window_are_listed(self):
        src = [(1, "a", "2026-11-01"), (2, "b", "2026-11-15"), (3, "c", "2026-12-20")]
        report = compare(src, list(src), date_index=2,
                         date_start="2026-11-01", date_end="2026-11-30")
        self.assertEqual(report["out_of_range_in_source"], [3])
        self.assertEqual(report["out_of_range_in_target"], [3])
        self.assertFalse(is_clean(report))
        self.assertEqual(problem_count(report), 1)

    def test_rows_inside_the_window_stay_clean(self):
        rows = [(1, "a", "2026-11-01"), (2, "b", "2026-11-30")]
        report = compare(rows, list(rows), date_index=2,
                         date_start="2026-11-01", date_end="2026-11-30")
        self.assertEqual(report["out_of_range_in_source"], [])
        self.assertTrue(is_clean(report))

    def test_empty_date_is_left_to_the_required_columns_check(self):
        rows = [(1, "a", None), (2, "b", "2026-12-31")]
        report = compare(rows, list(rows), date_index=2, date_end="2026-11-30")
        self.assertEqual(report["out_of_range_in_source"], [2])

    def test_group_totals_per_branch(self):
        src = [(1, "Main", 100.0), (2, "Main", 50.0), (3, "Branch", 25.0)]
        tgt = [(1, "Main", 100.0), (2, "Main", 40.0), (3, "Branch", 25.0)]
        report = compare(src, tgt, amount_index=2, group_index=1)
        self.assertEqual(report["group_totals"]["Main"], (150.0, 140.0, -10.0))
        self.assertEqual(report["group_totals_mismatch"], ["Main"])
        self.assertFalse(is_clean(report))

    def test_group_totals_that_agree_stay_clean(self):
        rows = [(1, "Main", 100.0), (2, "Branch", 25.0)]
        report = compare(rows, list(rows), amount_index=2, group_index=1)
        self.assertEqual(report["group_totals_mismatch"], [])
        self.assertTrue(is_clean(report))

    def test_group_totals_include_a_group_only_on_one_side(self):
        src = [(1, "Main", 100.0)]
        tgt = [(1, "Main", 100.0), (2, "New Branch", 40.0)]
        report = compare(src, tgt, amount_index=2, group_index=1)
        self.assertEqual(report["group_totals"]["New Branch"], (0.0, 40.0, 40.0))
        self.assertEqual(report["group_totals_mismatch"], ["New Branch"])


class KeyShapeTests(unittest.TestCase):
    def test_a_padded_key_collides_with_the_clean_one(self):
        src = [("1234", "a", 10.0)]
        tgt = [(" 1234", "a", 10.0)]
        report = compare(src, tgt)
        self.assertEqual(report["key_shape_in_target"], {"1234": [" 1234"]})
        self.assertEqual(report["key_shape_in_source"], {})
        self.assertFalse(is_clean(report))

    def test_keys_differing_only_in_case_collide(self):
        rows = [("ACC-1", "a", 10.0), ("acc-1", "b", 20.0)]
        self.assertEqual(key_shape_issues(rows), {"ACC-1": ["ACC-1", "acc-1"]})

    def test_unique_keys_leave_the_check_empty(self):
        rows = [("ACC-1", "a", 10.0), ("ACC-2", "b", 20.0)]
        self.assertEqual(key_shape_issues(rows), {})
        report = compare(rows, list(rows))
        self.assertEqual(report["key_shape_in_source"], {})
        self.assertTrue(is_clean(report))

    def test_numeric_keys_are_compared_as_they_are(self):
        rows = [(1, "a"), (2, "b")]
        self.assertEqual(key_shape_issues(rows), {})

    def test_the_colliding_keys_count_once_each(self):
        src = [("ACC-1", "a", 10.0)]
        tgt = [("ACC-1", "a", 10.0), ("acc-1 ", "b", 20.0)]
        report = compare(src, tgt)
        self.assertEqual(report["key_shape_in_target"],
                         {"ACC-1": ["ACC-1", "acc-1 "]})
        # The padded key is unexpected in the target and both written forms
        # fail the key shape check, so two keys carry a problem.
        self.assertEqual(problem_count(report), 2)

    def test_the_exceptions_csv_names_the_collision(self):
        src = [("1234", "a", 10.0)]
        tgt = [(" 1234", "a", 10.0)]
        csv = exceptions_csv(compare(src, tgt))
        self.assertIn(" 1234,key shape in target", csv)


class GroupCountTests(unittest.TestCase):
    def test_rows_per_branch_are_counted_on_both_sides(self):
        src = [(1, "Main", 100.0), (2, "Main", 50.0), (3, "Branch", 25.0)]
        tgt = [(1, "Main", 100.0), (2, "Main", 50.0), (3, "Branch", 25.0)]
        report = compare(src, tgt, amount_index=2, group_index=1)
        self.assertEqual(report["group_counts"],
                         {"Branch": (1, 1), "Main": (2, 2)})
        self.assertEqual(report["group_count_mismatch"], [])
        self.assertTrue(is_clean(report))

    def test_a_branch_that_lost_a_row_fails_the_run(self):
        src = [(1, "Main", 100.0), (2, "Main", 50.0)]
        tgt = [(1, "Main", 150.0)]
        report = compare(src, tgt, amount_index=2, group_index=1)
        self.assertEqual(report["group_counts"]["Main"], (2, 1))
        self.assertEqual(report["group_count_mismatch"], ["Main"])
        self.assertFalse(is_clean(report))

    def test_totals_can_agree_while_the_counts_do_not(self):
        # A zero value posting that did not survive the migration leaves the
        # branch total alone and takes a row with it.
        src = [(1, "Main", 100.0), (2, "Main", 0.0)]
        tgt = [(1, "Main", 100.0)]
        report = compare(src, tgt, amount_index=2, group_index=1)
        self.assertEqual(report["group_totals_mismatch"], [])
        self.assertEqual(report["group_count_mismatch"], ["Main"])
        self.assertFalse(is_clean(report))

    def test_a_group_on_one_side_only_is_a_count_mismatch(self):
        src = [(1, "Main", 100.0)]
        tgt = [(1, "Main", 100.0), (2, "New Branch", 40.0)]
        report = compare(src, tgt, amount_index=2, group_index=1)
        self.assertEqual(report["group_counts"]["New Branch"], (0, 1))
        self.assertEqual(report["group_count_mismatch"], ["New Branch"])


class OrphanTests(unittest.TestCase):
    def test_child_rows_pointing_at_a_missing_parent_are_listed(self):
        child = [(1, 10, 500.0), (2, 11, 300.0), (3, 12, 100.0)]
        self.assertEqual(orphan_keys(child, 1, [10, 12]), [2])

    def test_an_empty_reference_is_left_to_the_required_check(self):
        child = [(1, None, 500.0), (2, 11, 300.0)]
        self.assertEqual(orphan_keys(child, 1, [11]), [])

    def test_a_reference_that_resolves_keeps_the_report_clean(self):
        rows = [(1, "Amal", 10), (2, "Omar", 11)]
        report = compare(rows, list(rows), fk_index=2,
                         source_parent_keys=[10, 11],
                         target_parent_keys=[10, 11])
        self.assertEqual(report["orphans_in_source"], [])
        self.assertEqual(report["orphans_in_target"], [])
        self.assertTrue(is_clean(report))

    def test_an_orphan_fails_the_run(self):
        rows = [(1, "Amal", 10), (2, "Omar", 99)]
        report = compare(rows, list(rows), fk_index=2,
                         source_parent_keys=[10, 11],
                         target_parent_keys=[10, 11])
        self.assertEqual(report["orphans_in_source"], [2])
        self.assertFalse(is_clean(report))
        self.assertEqual(problem_count(report), 1)
        self.assertIn("2,reference missing in source parent",
                      exceptions_csv(report))


class EmptyCountTests(unittest.TestCase):
    def test_counts_empties_per_column(self):
        rows = [(1, "Amal", None), (2, "  ", 5.0), (3, "Huda", 7.0)]
        self.assertEqual(empty_counts(rows, ["holder", "balance"]),
                         {"holder": 1, "balance": 1})

    def test_the_same_counts_keep_the_run_clean(self):
        rows = [(1, "Amal", None), (2, "Omar", 5.0)]
        report = compare(rows, list(rows), column_names=["holder", "balance"])
        self.assertEqual(report["empty_count_mismatch"], [])
        self.assertTrue(is_clean(report))

    def test_a_filled_in_value_is_reported_even_when_the_column_is_ignored(self):
        source = [(1, "Amal", None), (2, "Omar", 5.0)]
        target = [(1, "Amal", 0.0), (2, "Omar", 5.0)]
        report = compare(source, target, ignore_indexes=[2],
                         column_names=["holder", "balance"])
        self.assertEqual(report["empty_count_mismatch"], ["balance"])
        self.assertEqual(report["empty_counts_in_source"], {"holder": 0, "balance": 1})
        self.assertEqual(report["empty_counts_in_target"], {"holder": 0, "balance": 0})
        self.assertFalse(is_clean(report))


class ChangedSampleTests(unittest.TestCase):
    def test_a_changed_row_is_shown_with_the_columns_that_differ(self):
        source = [(1, "Amal", 1500.0), (2, "Omar", 320.5)]
        target = [(1, "Amal", 1500.0), (2, "Omar", 330.5)]
        report = compare(source, target, column_names=["holder", "balance"])
        self.assertEqual(report["changed"], [2])
        self.assertEqual(report["changed_samples"], [
            {"key": 2, "differences": [
                {"column": "balance", "source": 320.5, "target": 330.5}]},
        ])

    def test_the_sample_stops_at_the_limit(self):
        source = [(i, "A", float(i)) for i in range(1, 8)]
        target = [(i, "A", float(i) + 1) for i in range(1, 8)]
        report = compare(source, target, column_names=["holder", "balance"],
                         sample_limit=3)
        self.assertEqual(len(report["changed"]), 7)
        self.assertEqual(len(report["changed_samples"]), 3)
        self.assertEqual([s["key"] for s in report["changed_samples"]], [1, 2, 3])

    def test_an_ignored_column_is_left_out_of_the_sample(self):
        source = [(1, "Amal", 10.0)]
        target = [(1, "Amal", 11.0)]
        report = compare(source, target, ignore_indexes=[2],
                         column_names=["holder", "balance"])
        self.assertEqual(report["changed"], [])
        self.assertEqual(report["changed_samples"], [])


class FieldLineTests(unittest.TestCase):
    """The printed report cuts long lists so the counts stay readable."""

    def test_a_short_list_is_printed_in_full(self):
        self.assertEqual(field_line("missing_in_target", [1, 2, 3]),
                         "missing_in_target: [1, 2, 3]")

    def test_a_long_list_keeps_its_size_and_the_first_ten(self):
        keys = list(range(1, 26))
        line = field_line("missing_in_target", keys)
        self.assertTrue(line.startswith("missing_in_target: 25 keys, first 10: "))
        self.assertTrue(line.endswith("[1, 2, 3, 4, 5, 6, 7, 8, 9, 10]"))

    def test_the_limit_is_the_number_of_entries_shown(self):
        line = field_line("unexpected_in_target", list(range(1, 6)), limit=2)
        self.assertTrue(line.startswith("unexpected_in_target: 5 keys, first 2: "))
        self.assertTrue(line.endswith("[1, 2]"))

    def test_a_long_dict_is_also_cut(self):
        value = {str(i): i for i in range(1, 15)}
        line = field_line("key_shape_in_source", value)
        self.assertTrue(line.startswith("key_shape_in_source: 14 entries, first 10: "))


class WhitespaceOnlyTests(unittest.TestCase):
    """A value that differs only by the spaces around it is still a change,
    but the report says that is all it is."""

    def test_padded_text_is_reported_as_whitespace_only(self):
        source = [(1, "Amal", 10.0)]
        target = [(1, " Amal ", 10.0)]
        report = compare(source, target, column_names=["holder", "balance"])
        self.assertEqual(report["changed"], [1])
        self.assertEqual(report["whitespace_only"], [1])
        self.assertFalse(is_clean(report))

    def test_a_different_word_is_not_whitespace_only(self):
        source = [(1, "Amal", 10.0)]
        target = [(1, "Amal Ahmed", 10.0)]
        report = compare(source, target, column_names=["holder", "balance"])
        self.assertEqual(report["changed"], [1])
        self.assertEqual(report["whitespace_only"], [])

    def test_a_number_change_is_not_whitespace_only(self):
        source = [(1, "Amal", 10.0)]
        target = [(1, "Amal", 11.0)]
        report = compare(source, target, column_names=["holder", "balance"])
        self.assertEqual(report["whitespace_only"], [])

    def test_identical_rows_are_clean_and_not_listed(self):
        rows = [(1, "Amal", 10.0)]
        report = compare(rows, list(rows), column_names=["holder", "balance"])
        self.assertEqual(report["whitespace_only"], [])
        self.assertTrue(is_clean(report))


class SignChangedTests(unittest.TestCase):
    """A number that changed sign is called out on its own."""

    def test_a_flipped_amount_is_reported(self):
        source = [(1, "Amal", 500.0)]
        target = [(1, "Amal", -500.0)]
        report = compare(source, target, column_names=["holder", "balance"])
        self.assertEqual(report["changed"], [1])
        self.assertEqual(report["sign_changed"], [1])

    def test_a_bigger_amount_is_not_a_sign_change(self):
        source = [(1, "Amal", 500.0)]
        target = [(1, "Amal", 5000.0)]
        report = compare(source, target, column_names=["holder", "balance"])
        self.assertEqual(report["changed"], [1])
        self.assertEqual(report["sign_changed"], [])

    def test_a_zero_on_one_side_is_not_a_sign_change(self):
        source = [(1, "Amal", 0.0)]
        target = [(1, "Amal", -500.0)]
        report = compare(source, target, column_names=["holder", "balance"])
        self.assertEqual(report["sign_changed"], [])

    def test_an_unchanged_row_is_not_listed(self):
        rows = [(1, "Amal", -500.0)]
        report = compare(rows, list(rows), column_names=["holder", "balance"])
        self.assertEqual(report["sign_changed"], [])


class CaseOnlyTests(unittest.TestCase):
    """A value that differs only by case is still a change, and is named."""

    def test_upper_cased_code_is_reported(self):
        source = [(1, "ACC-1", 10.0)]
        target = [(1, "acc-1", 10.0)]
        report = compare(source, target, column_names=["code", "balance"])
        self.assertEqual(report["changed"], [1])
        self.assertEqual(report["case_only"], [1])

    def test_a_different_word_is_not_case_only(self):
        source = [(1, "ACC-1", 10.0)]
        target = [(1, "ACC-2", 10.0)]
        report = compare(source, target, column_names=["code", "balance"])
        self.assertEqual(report["case_only"], [])

    def test_a_padded_value_is_not_case_only(self):
        source = [(1, "Amal", 10.0)]
        target = [(1, " Amal ", 10.0)]
        report = compare(source, target, column_names=["holder", "balance"])
        self.assertEqual(report["case_only"], [])
        self.assertEqual(report["whitespace_only"], [1])

    def test_an_unchanged_row_is_not_listed(self):
        rows = [(1, "ACC-1", 10.0)]
        report = compare(rows, list(rows), column_names=["code", "balance"])
        self.assertEqual(report["case_only"], [])


class UniqueColumnTests(unittest.TestCase):
    """A column that must hold one row per value is checked on both sides."""

    def test_a_repeated_value_is_reported(self):
        source = [(1, "ACC-1", 10.0), (2, "ACC-1", 20.0)]
        target = [(1, "ACC-1", 10.0), (2, "ACC-1", 20.0)]
        report = compare(source, target, column_names=["account", "balance"],
                         unique_index=1)
        self.assertEqual(report["repeated_in_source"], ["ACC-1"])
        self.assertEqual(report["repeated_in_target"], ["ACC-1"])
        self.assertFalse(is_clean(report))

    def test_a_unique_column_passes(self):
        source = [(1, "ACC-1", 10.0), (2, "ACC-2", 20.0)]
        report = compare(source, list(source), column_names=["account", "balance"],
                         unique_index=1)
        self.assertEqual(report["repeated_in_source"], [])
        self.assertTrue(is_clean(report))

    def test_the_repeated_values_count_as_problem_keys(self):
        source = [(1, "ACC-1", 10.0), (2, "ACC-1", 20.0)]
        report = compare(source, list(source), column_names=["account", "balance"],
                         unique_index=1)
        self.assertEqual(problem_count(report), 1)

    def test_without_the_option_the_check_is_not_run(self):
        source = [(1, "ACC-1", 10.0), (2, "ACC-1", 20.0)]
        report = compare(source, list(source), column_names=["account", "balance"])
        self.assertNotIn("repeated_in_source", report)


class DifferenceOrderTests(unittest.TestCase):
    """The samples show the rows that moved the most first."""

    def test_the_biggest_numeric_change_comes_first(self):
        source = [(1, "A", 10.0), (2, "B", 20.0), (3, "C", 30.0)]
        target = [(1, "A", 11.0), (2, "B", 9020.0), (3, "C", 32.0)]
        report = compare(source, target, column_names=["holder", "balance"])
        self.assertEqual([s["key"] for s in report["changed_samples"]], [2, 3, 1])
        self.assertEqual(report["changed"], [1, 2, 3])

    def test_a_text_only_change_sorts_after_a_numeric_one(self):
        source = [(1, "Amal", 10.0), (2, "Omar", 20.0)]
        target = [(1, "Amal Ahmed", 10.0), (2, "Omar", 25.0)]
        report = compare(source, target, column_names=["holder", "balance"])
        self.assertEqual([s["key"] for s in report["changed_samples"]], [2, 1])

    def test_equal_sizes_keep_the_key_order(self):
        source = [(1, "A", 10.0), (2, "B", 20.0)]
        target = [(1, "A", 11.0), (2, "B", 21.0)]
        report = compare(source, target, column_names=["holder", "balance"])
        self.assertEqual([s["key"] for s in report["changed_samples"]], [1, 2])


class SummaryLineTests(unittest.TestCase):
    """The one line at the top says how bad the run is."""

    def test_a_clean_run_reads_zero_everywhere(self):
        rows = [(1, "Amal", 10.0)]
        report = compare(rows, list(rows), amount_index=2,
                         column_names=["holder", "balance"])
        self.assertEqual(summary_line(report),
                         "SUMMARY: 0 changed, 0 missing, 0 unexpected, "
                         "0 duplicated, 0 empty, 0 problem keys")

    def test_the_counts_match_the_report(self):
        source = [(1, "Amal", 10.0), (2, "Omar", 20.0), (3, "Sara", 30.0)]
        target = [(1, "Amal", 11.0), (4, "Ali", 40.0)]
        report = compare(source, target, column_names=["holder", "balance"])
        line = summary_line(report)
        self.assertIn("1 changed", line)
        self.assertIn("2 missing", line)
        self.assertIn("1 unexpected", line)
        self.assertTrue(line.endswith(f"{problem_count(report)} problem keys"))

    def test_an_empty_report_does_not_raise(self):
        self.assertTrue(summary_line({}).startswith("SUMMARY: 0 changed"))


class NumberFormatTests(unittest.TestCase):
    def test_a_thousands_separator_is_reported(self):
        rows = [(1, "1,200.00"), (2, "1200.00")]
        self.assertEqual(number_format_issues(rows, 1), {1: "1,200.00"})

    def test_padding_is_reported(self):
        rows = [(1, " 1200.00"), (2, "1200.00 "), (3, "1200.00")]
        self.assertEqual(number_format_issues(rows, 1),
                         {1: " 1200.00", 2: "1200.00 "})

    def test_a_plain_number_is_not_reported(self):
        rows = [(1, "1200.00"), (2, "-45.5"), (3, "0")]
        self.assertEqual(number_format_issues(rows, 1), {})

    def test_empty_values_are_left_alone(self):
        rows = [(1, ""), (2, "   "), (3, None)]
        self.assertEqual(number_format_issues(rows, 1), {})

    def test_text_that_is_not_a_number_is_left_alone(self):
        rows = [(1, "unknown"), (2, "1,2,3,4"), (3, "1200.00 EGP")]
        self.assertEqual(number_format_issues(rows, 1), {})

    def test_the_report_carries_both_sides(self):
        src = [(1, "1,200.00"), (2, "300.00")]
        tgt = [(1, "1200.00"), (2, " 300.00")]
        report = compare(src, tgt, number_index=1)
        self.assertEqual(report["number_format_in_source"], {1: "1,200.00"})
        self.assertEqual(report["number_format_in_target"], {2: " 300.00"})

    def test_the_check_is_not_run_without_the_column(self):
        report = compare([(1, "1,200.00")], [(1, "1200.00")])
        self.assertNotIn("number_format_in_source", report)

    def test_the_format_issue_sits_beside_the_value_difference(self):
        # The text differs, so the row is changed as well; the format check says
        # which side is written in a form a numeric load rejects.
        src = [(1, "1,200.00")]
        tgt = [(1, "1200.00")]
        report = compare(src, tgt, number_index=1)
        self.assertEqual(report["changed"], [1])
        self.assertEqual(report["number_format_in_source"], {1: "1,200.00"})
        self.assertEqual(report["number_format_in_target"], {})


class DuplicateRowTests(unittest.TestCase):
    def test_rows_with_the_same_values_under_other_keys_are_reported(self):
        rows = [(1, "Amal", 10.0), (2, "Amal", 10.0), (3, "Omar", 20.0)]
        self.assertEqual(duplicate_row_keys(rows), {2: 1})

    def test_rows_that_differ_are_not_reported(self):
        rows = [(1, "Amal", 10.0), (2, "Amal", 11.0)]
        self.assertEqual(duplicate_row_keys(rows), {})

    def test_an_ignored_column_does_not_make_a_row_different(self):
        rows = [(1, "Amal", "2026-11-01 10:00"), (2, "Amal", "2026-11-01 10:05")]
        # The timestamp sits at position 2 of the full row, and the ignored
        # indexes are full row positions, the same ones compare takes.
        self.assertEqual(duplicate_row_keys(rows, (2,)), {2: 1})
        self.assertEqual(duplicate_row_keys(rows), {})

    def test_the_check_only_runs_when_asked_for(self):
        report = compare([(1, "a"), (2, "a")], [(1, "a"), (2, "a")])
        self.assertNotIn("duplicate_rows_in_source", report)

    def test_a_repeated_row_fails_the_run_when_asked_for(self):
        src = [(1, "a", 10.0), (2, "a", 10.0)]
        tgt = [(1, "a", 10.0), (2, "a", 10.0)]
        report = compare(src, tgt, duplicate_rows=True)
        self.assertEqual(report["duplicate_rows_in_source"], {2: 1})
        self.assertEqual(report["duplicate_rows_in_target"], {2: 1})
        self.assertFalse(is_clean(report))
        # Key 2 is the problem on both sides, and a key counts once.
        self.assertEqual(problem_count(report), 1)


class DateShapeTests(unittest.TestCase):
    def test_an_iso_date_is_not_reported(self):
        rows = [(1, "2026-11-01"), (2, "2026-11-01 10:15:00")]
        self.assertEqual(date_shape_issues(rows, 1), {})

    def test_a_slashed_date_is_reported(self):
        rows = [(1, "01/11/2026"), (2, "2026-11-01")]
        self.assertEqual(date_shape_issues(rows, 1), {1: "01/11/2026"})

    def test_an_empty_date_is_left_alone(self):
        rows = [(1, ""), (2, None), (3, "   ")]
        self.assertEqual(date_shape_issues(rows, 1), {})

    def test_the_report_carries_both_sides_and_fails_the_run(self):
        src = [(1, "01/11/2026")]
        tgt = [(1, "2026-11-01")]
        report = compare(src, tgt, date_index=1,
                         date_start="2026-11-01", date_end="2026-11-30")
        self.assertEqual(report["date_shape_in_source"], {1: "01/11/2026"})
        self.assertEqual(report["date_shape_in_target"], {})
        self.assertFalse(is_clean(report))


class SampleLimitTests(unittest.TestCase):
    def test_the_default_shows_ten_samples(self):
        src = [(i, "a", float(i)) for i in range(1, 16)]
        tgt = [(i, "a", float(i) + 1) for i in range(1, 16)]
        report = compare(src, tgt, amount_index=2)
        self.assertEqual(len(report["changed_samples"]), 10)

    def test_the_limit_is_honoured(self):
        src = [(i, "a", float(i)) for i in range(1, 16)]
        tgt = [(i, "a", float(i) + 1) for i in range(1, 16)]
        report = compare(src, tgt, amount_index=2, sample_limit=3)
        self.assertEqual(len(report["changed_samples"]), 3)


class EmptyRowTests(unittest.TestCase):
    def test_a_row_with_nothing_in_it_is_dropped(self):
        rows = [(1, "Amal", 10.0), (2, "", None), (3, "Omar", 20.0)]
        kept, dropped = without_empty_rows(rows)
        self.assertEqual([row[0] for row in kept], [1, 3])
        self.assertEqual(dropped, [2])

    def test_a_row_with_one_value_is_kept(self):
        rows = [(1, "", 10.0)]
        kept, dropped = without_empty_rows(rows)
        self.assertEqual(len(kept), 1)
        self.assertEqual(dropped, [])

    def test_the_dropped_keys_are_reported_and_the_counts_shrink(self):
        src = [(1, "a", 10.0), (2, "", None)]
        tgt = [(1, "a", 10.0), (2, "", None)]
        report = compare(src, tgt, ignore_empty_rows=True)
        self.assertEqual(report["source_count"], 1)
        self.assertEqual(report["target_count"], 1)
        self.assertEqual(report["empty_rows_in_source"], [2])
        self.assertEqual(report["empty_rows_in_target"], [2])
        self.assertTrue(is_clean(report))

    def test_without_the_flag_the_row_stays(self):
        src = [(1, "a", 10.0), (2, "", None)]
        report = compare(src, list(src))
        self.assertEqual(report["source_count"], 2)
        self.assertNotIn("empty_rows_in_source", report)


class SummaryEmptyRowTests(unittest.TestCase):
    def test_the_summary_says_how_many_rows_were_left_out(self):
        src = [(1, "a", 10.0), (2, "", None)]
        report = compare(src, list(src), ignore_empty_rows=True)
        line = summary_line(report)
        self.assertIn("(2 empty rows left out)", line)

    def test_without_the_flag_the_summary_is_unchanged(self):
        src = [(1, "a", 10.0)]
        line = summary_line(compare(src, list(src)))
        self.assertNotIn("left out", line)


class RequireColumnsFlagTests(unittest.TestCase):
    def test_a_column_the_run_compares_is_not_missing(self):
        src = [(1, "a", 10.0)]
        report = compare(src, list(src), column_names=["name", "amount"],
                         require_cols="name,amount")
        self.assertEqual(report["missing_columns"], [])

    def test_a_required_column_that_is_not_compared_is_reported(self):
        src = [(1, "a", 10.0)]
        report = compare(src, list(src), column_names=["name"],
                         require_cols="name,amount")
        self.assertEqual(report["missing_columns"], ["amount"])
        self.assertIn("1 required columns missing: amount", summary_line(report))

    def test_without_the_flag_nothing_is_checked(self):
        src = [(1, "a", 10.0)]
        report = compare(src, list(src), column_names=["name"])
        self.assertNotIn("missing_columns", report)


class MinRowsFlagTests(unittest.TestCase):
    def test_a_target_with_enough_rows_is_not_short(self):
        src = [(1, "a", 10.0), (2, "b", 20.0)]
        report = compare(src, list(src), min_rows=2)
        self.assertEqual(report["row_shortfall"], 0)
        self.assertNotIn("rows short", summary_line(report))

    def test_a_target_under_the_minimum_is_reported(self):
        src = [(1, "a", 10.0)]
        report = compare(src, list(src), min_rows=5)
        self.assertEqual(report["row_shortfall"], 4)
        self.assertIn("4 rows short of the 5 expected", summary_line(report))

    def test_without_the_flag_nothing_is_checked(self):
        src = [(1, "a", 10.0)]
        report = compare(src, list(src))
        self.assertNotIn("row_shortfall", report)


class MaxChangedFlagTests(unittest.TestCase):
    def test_a_run_inside_the_ceiling_is_not_over(self):
        src = [(1, "a", 10.0)]
        tgt = [(1, "b", 10.0)]
        report = compare(src, tgt, max_changed=5)
        self.assertEqual(report["changed_over_limit"], 0)
        self.assertNotIn("over the", summary_line(report))

    def test_a_run_over_the_ceiling_is_reported(self):
        src = [(1, "a", 10.0), (2, "b", 20.0), (3, "c", 30.0)]
        tgt = [(1, "x", 10.0), (2, "y", 20.0), (3, "z", 30.0)]
        report = compare(src, tgt, max_changed=1)
        self.assertEqual(report["changed_over_limit"], 2)
        self.assertIn("2 changed rows over the 1 allowed", summary_line(report))

    def test_without_the_flag_nothing_is_checked(self):
        src = [(1, "a", 10.0)]
        tgt = [(1, "b", 10.0)]
        report = compare(src, tgt)
        self.assertNotIn("changed_over_limit", report)


class MaxEmptyFlagTests(unittest.TestCase):
    def test_a_run_inside_the_ceiling_is_not_over(self):
        src = [(1, "a", 10.0)]
        report = compare(src, list(src), max_empty=5)
        self.assertEqual(report["empty_over_limit"], 0)
        self.assertNotIn("empty values over", summary_line(report))

    def test_columns_with_empty_values_over_the_ceiling_are_reported(self):
        src = [(1, "", None), (2, "", None)]
        report = compare(src, list(src), column_names=["name", "amount"],
                         max_empty=1)
        self.assertGreater(report["empty_over_limit"], 0)
        self.assertIn("empty values over the 1 allowed", summary_line(report))


class RequireNonEmptyFlagTests(unittest.TestCase):
    def test_a_column_with_no_empties_is_clean(self):
        src = [(1, "a", 10.0)]
        report = compare(src, list(src), column_names=["name", "amount"],
                         require_non_empty_cols="name")
        self.assertEqual(report["empty_required_columns"], 0)
        self.assertNotIn("must not be empty", summary_line(report))

    def test_a_blanked_column_is_reported(self):
        src = [(1, "", 10.0), (2, "", 20.0)]
        report = compare(src, list(src), column_names=["name", "amount"],
                         require_non_empty_cols="name")
        self.assertEqual(report["empty_required_columns"], 4)
        self.assertIn("empty values in columns that must not be empty",
                      summary_line(report))


class ChangedByColumnTests(unittest.TestCase):
    def test_the_report_says_which_columns_carry_the_changes(self):
        src = [(1, "a", 10.0), (2, "b", 20.0)]
        tgt = [(1, "x", 10.0), (2, "b", 25.0)]
        report = compare(src, tgt, column_names=["name", "amount"])
        self.assertEqual(report["changed_by_column"], {"name": 1, "amount": 1})

    def test_a_clean_run_reports_no_column(self):
        src = [(1, "a", 10.0)]
        report = compare(src, list(src), column_names=["name", "amount"])
        self.assertEqual(report["changed_by_column"], {})
