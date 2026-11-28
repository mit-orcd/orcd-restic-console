import tempfile
import unittest
from pathlib import Path

from lib.recovery_validation import (
    validate_recovery_repo,
    validate_restore_filters,
    validate_snapshot,
)


class RecoveryValidationTests(unittest.TestCase):
    def test_repository_must_be_immediate_child_of_configured_root(self):
        with tempfile.TemporaryDirectory() as tempdir:
            root = Path(tempdir) / "backups"
            repo = root / "bdarek"
            nested = repo / "nested"
            outside = Path(tempdir) / "outside"
            nested.mkdir(parents=True)
            outside.mkdir()
            roots = [str(root)]

            self.assertEqual(validate_recovery_repo(str(repo), roots), str(repo.resolve()))
            with self.assertRaises(ValueError):
                validate_recovery_repo(str(nested), roots)
            with self.assertRaises(ValueError):
                validate_recovery_repo(str(outside), roots)
            with self.assertRaises(ValueError):
                validate_recovery_repo("../relative", roots)

    def test_snapshot_and_restore_filter_validation(self):
        self.assertEqual(validate_snapshot("latest"), "latest")
        self.assertEqual(validate_snapshot("deadbeef"), "deadbeef")
        with self.assertRaises(ValueError):
            validate_snapshot("--option")
        self.assertEqual(validate_restore_filters(["/home/report"]), ["/home/report"])
        with self.assertRaises(ValueError):
            validate_restore_filters(["home/relative"])
        with self.assertRaises(ValueError):
            validate_restore_filters(["/home/../etc"])


if __name__ == "__main__":
    unittest.main()
