import logging
import os
import select
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass
from glob import escape as glob_escape
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

_log = logging.getLogger("orcd.restic.restic")


@dataclass
class ResticConfig:
    binary: str
    password_file: str
    compression: str
    keep_daily: int
    keep_weekly: int
    cache_dir: Optional[str] = None


def run_command(
    args: List[str],
    log_path: Path,
    cwd: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
) -> Tuple[int, str, str]:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    cmd_preview = " ".join(args)
    _log.debug("restic cmd: %s", cmd_preview)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(f"$ {cmd_preview}\n")
        result = subprocess.run(
            args,
            cwd=cwd,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
        if result.stdout:
            handle.write(result.stdout)
        if result.stderr:
            handle.write(result.stderr)
        code = result.returncode
        if code == 0:
            _log.debug("restic ok exit=0 cmd=%s", cmd_preview[:200])
        else:
            err_snip = (result.stderr or result.stdout or "")[:1500]
            _log.warning("restic fail exit=%s cmd=%s stderr=%s", code, cmd_preview[:200], err_snip)
        return code, result.stdout, result.stderr


def run_command_stream(
    args: List[str],
    log_path: Path,
    line_handler: Callable[[str], bool],
    cwd: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    timeout: Optional[float] = None,
) -> Tuple[int, str]:
    """Run a command, streaming stdout to line_handler one line at a time.

    Avoids holding the whole stdout in memory (the cause of multi-GB spikes on
    `restic ls` of large repos). line_handler returns False to stop early, in which
    case the child process is terminated. stderr is small for ls (errors/locks only)
    and is collected in a private temporary file to avoid pipe deadlocks. The child
    process group is killed on timeout. Returns (exit_code, stderr).
    """
    log_path.parent.mkdir(parents=True, exist_ok=True)
    cmd_preview = " ".join(args)
    _log.debug("restic stream cmd: %s", cmd_preview)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(f"$ {cmd_preview}\n")
    stopped_early = False
    timed_out = False
    started = time.monotonic()
    with tempfile.TemporaryFile(mode="w+b") as stderr_file:
        proc = subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=stderr_file,
            bufsize=1,
            start_new_session=True,
        )
        try:
            assert proc.stdout is not None
            while True:
                if timeout is not None:
                    remaining = timeout - (time.monotonic() - started)
                    if remaining <= 0:
                        timed_out = True
                        break
                    wait_for = min(0.5, remaining)
                else:
                    wait_for = 0.5
                readable, _, _ = select.select([proc.stdout], [], [], wait_for)
                if not readable:
                    if proc.poll() is not None:
                        break
                    continue
                line = proc.stdout.readline()
                if not line:
                    break
                if not line_handler(line):
                    stopped_early = True
                    break
        finally:
            if proc.stdout is not None:
                proc.stdout.close()
            if (stopped_early or timed_out) and proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            code = proc.wait()
            stderr_file.seek(0)
            stderr_bytes = stderr_file.read(1024 * 1024 + 1)
            stderr = stderr_bytes[: 1024 * 1024].decode("utf-8", errors="replace")
            if len(stderr_bytes) > 1024 * 1024:
                stderr += "\n[stderr truncated at 1 MiB]\n"
    if timed_out:
        stderr = f"restic command timed out after {timeout:g} seconds"
        code = 124
    if stderr:
        try:
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(stderr)
        except OSError:
            pass
    if stopped_early:
        # Early stop (e.g. hit max_paths) is an intentional success, not a restic failure.
        code = 0
    if code != 0:
        _log.warning("restic stream fail exit=%s cmd=%s stderr=%s", code, cmd_preview[:200], (stderr or "")[:1500])
    return code, stderr


class ResticService:
    def __init__(self, cfg: ResticConfig) -> None:
        self.cfg = cfg

    def _base_args(self, repo: str) -> List[str]:
        args = [
            self.cfg.binary,
            "--repo",
            repo,
            "--password-file",
            self.cfg.password_file,
        ]
        # Global flag; must precede the subcommand. Pins the metadata cache to a persistent,
        # fast location instead of relying on the service user's ambient $HOME/.cache.
        if self.cfg.cache_dir:
            args += ["--cache-dir", self.cfg.cache_dir]
        return args

    def snapshots(self, repo: str, log_path: Path) -> Tuple[int, str, str]:
        args = self._base_args(repo) + ["snapshots", "--json"]
        return run_command(args, log_path)

    def init_repo(self, repo: str, log_path: Path) -> Tuple[int, str, str]:
        args = self._base_args(repo) + ["init"]
        return run_command(args, log_path)

    def unlock(self, repo: str, log_path: Path) -> Tuple[int, str, str]:
        args = self._base_args(repo) + ["unlock"]
        return run_command(args, log_path)

    def forget_prune(self, repo: str, log_path: Path) -> Tuple[int, str, str]:
        args = self._base_args(repo) + [
            "forget",
            "--keep-daily",
            str(self.cfg.keep_daily),
            "--keep-weekly",
            str(self.cfg.keep_weekly),
            "--prune",
        ]
        return run_command(args, log_path)

    def backup(self, source: str, repo: str, tag: str, log_path: Path) -> Tuple[int, str, str]:
        args = self._base_args(repo) + [
            "backup",
            source,
            "--tag",
            tag,
            "--compression",
            self.cfg.compression,
            "--verbose",
            "--skip-if-unchanged",
        ]
        return run_command(args, log_path)

    def ls(self, repo: str, snapshot: str, log_path: Path) -> Tuple[int, str, str]:
        """List files in snapshot. Stdout is one path per line."""
        args = self._base_args(repo) + ["ls", snapshot]
        return run_command(args, log_path)

    def ls_paths(
        self,
        repo: str,
        snapshot: str,
        log_path: Path,
        max_paths: Optional[int] = None,
        query: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> Tuple[int, List[str], str, bool]:
        """List a snapshot's file paths, streaming restic's stdout line-by-line.

        Unlike ls(), this never buffers the entire (potentially multi-GB) output as a
        single string: it filters to real paths on the fly and can stop early at
        max_paths. Returns (exit_code, paths, stderr, truncated).
        """
        args = self._base_args(repo) + ["ls", snapshot]
        paths: List[str] = []
        query_folded = query.casefold() if query else None
        state = {"truncated": False}

        def handle(line: str) -> bool:
            s = line.rstrip("\n")
            # restic ls prints one absolute path per line; skip the occasional header/blank.
            if not s or not s.startswith("/"):
                return True
            if query_folded and query_folded not in s.casefold():
                return True
            if max_paths is not None and len(paths) >= max_paths:
                state["truncated"] = True
                return False  # signal the runner to stop early
            paths.append(s)
            return True

        code, stderr = run_command_stream(args, log_path, handle, timeout=timeout)
        summary = f"# ls_paths: {len(paths)} path(s)" + (" (truncated)" if state["truncated"] else "")
        try:
            with log_path.open("a", encoding="utf-8") as handle_f:
                handle_f.write(summary + "\n")
        except OSError:
            pass
        return code, paths, stderr, state["truncated"]

    def find_paths(
        self,
        repo: str,
        snapshot: str,
        query: str,
        log_path: Path,
        max_paths: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> Tuple[int, List[str], str, bool]:
        """Search one snapshot using native `restic find`, streaming matching paths."""
        literal = glob_escape(query.strip("/"))
        pattern = f"**/*{literal}*" if "/" in literal else f"*{literal}*"
        args = self._base_args(repo) + [
            "find",
            "--snapshot",
            snapshot,
            "--ignore-case",
            pattern,
        ]
        paths: List[str] = []
        state = {"truncated": False}

        def handle(line: str) -> bool:
            path = line.rstrip("\n")
            # Human output includes snapshot headers; matches are absolute paths.
            if not path.startswith("/"):
                return True
            if max_paths is not None and len(paths) >= max_paths:
                state["truncated"] = True
                return False
            paths.append(path)
            return True

        code, stderr = run_command_stream(args, log_path, handle, timeout=timeout)
        summary = f"# find_paths: {len(paths)} path(s)" + (
            " (truncated)" if state["truncated"] else ""
        )
        try:
            with log_path.open("a", encoding="utf-8") as handle_f:
                handle_f.write(summary + "\n")
        except OSError:
            pass
        return code, paths, stderr, state["truncated"]

    def restore(
        self,
        repo: str,
        snapshot: str,
        target_path: str,
        log_path: Path,
        include_paths: Optional[Sequence[str]] = None,
        exclude_paths: Optional[Sequence[str]] = None,
    ) -> Tuple[int, str, str]:
        args = self._base_args(repo) + [
            "restore",
            snapshot,
            "--target",
            target_path,
        ]
        if include_paths:
            for p in include_paths:
                args.extend(["--include", p])
        if exclude_paths:
            for p in exclude_paths:
                args.extend(["--exclude", p])
        return run_command(args, log_path)
