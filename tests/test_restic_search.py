import stat
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

from lib.restic import ResticConfig, ResticService, run_command_stream


class ResticSearchTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.log_path = self.root / "search.log"

    def tearDown(self):
        self.tempdir.cleanup()

    def _script(self, body):
        path = self.root / "fake-restic"
        path.write_text(
            f"#!{sys.executable}\n" + textwrap.dedent(body),
            encoding="utf-8",
        )
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return str(path)

    def _service(self, binary):
        return ResticService(
            ResticConfig(
                binary=binary,
                password_file="/unused",
                compression="auto",
                keep_daily=1,
                keep_weekly=1,
            )
        )

    def test_ls_filters_while_streaming_and_caps_matches(self):
        binary = self._script(
            """
            for path in [
                "/home/unrelated",
                "/home/report-one",
                "/home/report-two",
                "/home/report-three",
            ]:
                print(path, flush=True)
            """
        )

        code, paths, stderr, truncated = self._service(binary).ls_paths(
            "/repo",
            "latest",
            self.log_path,
            max_paths=2,
            query="REPORT",
            timeout=2,
        )

        self.assertEqual(code, 0)
        self.assertEqual(paths, ["/home/report-one", "/home/report-two"])
        self.assertEqual(stderr, "")
        self.assertTrue(truncated)

    def test_find_uses_native_snapshot_search_and_caps_results(self):
        binary = self._script(
            """
            import sys
            expected = ["find", "--snapshot", "deadbeef", "--ignore-case", "*report*"]
            if sys.argv[-5:] != expected:
                print("unexpected arguments: " + repr(sys.argv), file=sys.stderr)
                raise SystemExit(2)
            print("Found matching entries in snapshot deadbeef", flush=True)
            print("/home/report-one", flush=True)
            print("/home/report-two", flush=True)
            print("/home/report-three", flush=True)
            """
        )

        code, paths, stderr, truncated = self._service(binary).find_paths(
            "/repo",
            "deadbeef",
            "report",
            self.log_path,
            max_paths=2,
            timeout=2,
        )

        self.assertEqual(code, 0)
        self.assertEqual(paths, ["/home/report-one", "/home/report-two"])
        self.assertEqual(stderr, "")
        self.assertTrue(truncated)

    def test_large_stderr_does_not_deadlock_stdout(self):
        binary = self._script(
            """
            import sys
            sys.stderr.write("warning\\n" * 200000)
            print("/home/result", flush=True)
            """
        )

        lines = []
        code, stderr = run_command_stream(
            [binary],
            self.log_path,
            lambda line: not lines.append(line.rstrip()),
            timeout=5,
        )

        self.assertEqual(code, 0)
        self.assertEqual(lines, ["/home/result"])
        self.assertIn("warning", stderr)

    def test_timeout_kills_command(self):
        binary = self._script(
            """
            import time
            time.sleep(10)
            """
        )
        started = time.monotonic()

        code, stderr = run_command_stream(
            [binary],
            self.log_path,
            lambda _line: True,
            timeout=0.1,
        )

        self.assertEqual(code, 124)
        self.assertIn("timed out", stderr)
        self.assertLess(time.monotonic() - started, 2)


if __name__ == "__main__":
    unittest.main()
