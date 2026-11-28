import re
from pathlib import Path, PurePosixPath
from typing import Iterable, List

_SNAPSHOT_RE = re.compile(r"(?:latest|[0-9a-fA-F]{8,64})\Z")


def validate_recovery_repo(repo: str, allowed_root_paths: Iterable[str]) -> str:
    """Return a configured immediate-child repository path, rejecting traversal."""
    raw = Path(repo)
    if not raw.is_absolute():
        raise ValueError("repository path must be absolute")
    candidate = raw.resolve()
    allowed_roots = {Path(path).resolve() for path in allowed_root_paths}
    if candidate.parent not in allowed_roots:
        raise ValueError("repository must be directly under a configured recovery root")
    if not candidate.is_dir():
        raise ValueError("repository path not found")
    return str(candidate)


def validate_snapshot(snapshot: str) -> str:
    snapshot = snapshot.strip()
    if not _SNAPSHOT_RE.fullmatch(snapshot):
        raise ValueError("snapshot must be 'latest' or a hexadecimal snapshot ID")
    return snapshot


def validate_restore_filters(paths: list) -> List[str]:
    if len(paths) > 1000:
        raise ValueError("too many include/exclude paths")
    validated = []
    for value in paths:
        if not isinstance(value, str) or not value.startswith("/") or "\x00" in value:
            raise ValueError("include/exclude paths must be absolute snapshot paths")
        path = PurePosixPath(value)
        if ".." in path.parts or len(value) > 4096:
            raise ValueError("invalid include/exclude path")
        validated.append(value)
    return validated
