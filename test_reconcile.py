import unittest

from reconcile import compare, duplicate_keys, is_clean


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

    def test_duplicate_keys_helper(self):
        self.assertEqual(duplicate_keys([]), [])
        self.assertEqual(duplicate_keys([(1,), (2,), (1,), (1,)]), [1])


if __name__ == "__main__":
    unittest.main()
