from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Dict, List, Optional

from .utils import read_yaml, write_yaml


@dataclass
class AppConfig:
    host: str
    port: int
    secret_key: str
    max_jobs: int
    restic_binary: str
    restic_password_file: str
    restic_compression: str
    restic_cache_dir: Optional[str]
    keep_daily: int
    keep_weekly: int
    ls_max_paths: Optional[int]
    search_timeout_seconds: int
    log_dir: str
    job_store: str
    restore_root: str
    backup_user_home: str
    backup_software: str
    default_restore_target: str
    restore_log: str
    aws_binary: str
    aws_default_region: str
    aws_default_endpoint: str
    users_file: str
    debug_log_file: Optional[str]


class ConfigStore:
    def __init__(self, config_path: Path, app_config_path: Path) -> None:
        self.config_path = config_path
        self.app_config_path = app_config_path
        self.lock = Lock()

    def load_backups(self) -> Dict[str, List[dict]]:
        with self.lock:
            data = read_yaml(self.config_path)
        data.setdefault("destinations", [])
        data.setdefault("filesystems", [])
        return data

    def save_backups(self, data: dict) -> None:
        with self.lock:
            write_yaml(self.config_path, data)

    def load_app_config(self) -> AppConfig:
        raw = read_yaml(self.app_config_path)
        app = raw.get("app", {})
        restic = raw.get("restic", {})
        paths = raw.get("paths", {})
        aws = raw.get("aws", {})
        return AppConfig(
            host=app.get("host", "0.0.0.0"),
            port=int(app.get("port", 8080)),
            secret_key=app.get("secret_key", "change-me"),
            max_jobs=int(app.get("max_jobs", 4)),
            restic_binary=restic.get("binary", "/usr/local/bin/restic"),
            restic_password_file=restic.get("password_file", "/root/.backup_pass"),
            restic_compression=restic.get("compression", "auto"),
            restic_cache_dir=(restic.get("cache_dir") or None),
            keep_daily=int(restic.get("keep_daily", 14)),
            keep_weekly=int(restic.get("keep_weekly", 2)),
            ls_max_paths=(int(restic["ls_max_paths"]) if restic.get("ls_max_paths") else None),
            search_timeout_seconds=int(
                restic.get("search_timeout_seconds", restic.get("ls_timeout_seconds", 240))
            ),
            log_dir=paths.get("log_dir", "./data/logs"),
            job_store=paths.get("job_store", "./data/job_history.json"),
            restore_root=paths.get("restore_root", "/mnt/restores"),
            backup_user_home=paths.get("backup_user_home", "/mnt/backup_home/home3"),
            backup_software=paths.get("backup_software", "/mnt/backup_software/software"),
            default_restore_target=paths.get("default_restore_target", "/tmp"),
            restore_log=paths.get("restore_log", "/db/restic/log/restore.log"),
            aws_binary=aws.get("binary", "/usr/local/bin/aws"),
            aws_default_region=aws.get("default_region", "us-east-1"),
            aws_default_endpoint=aws.get("default_endpoint", "s3.amazonaws.com"),
            users_file=paths.get("users_file", "/db/restic/sec/users"),
            debug_log_file=paths.get("debug_log_file") or None,
        )

    @staticmethod
    def find_destination(destinations: List[dict], dest_id: str) -> Optional[dict]:
        return next((dest for dest in destinations if dest.get("id") == dest_id), None)

    @staticmethod
    def find_filesystem(filesystems: List[dict], fs_id: str) -> Optional[dict]:
        return next((fs for fs in filesystems if fs.get("id") == fs_id), None)
