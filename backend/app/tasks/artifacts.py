from __future__ import annotations

import mimetypes
import os
import shutil
import stat
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.tasks.errors import TaskExecutionError
from app.tasks.templates import InputTemplate, InputTemplateCatalog

EXCLUDED_DIRECTORIES = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
}
EXCLUDED_FILES = {
    ".env",
    ".env.local",
    ".npmrc",
    ".pypirc",
    "credentials",
    "credentials.json",
}


@dataclass(frozen=True)
class PreparedArtifact:
    artifact_id: str
    name: str
    relative_path: str
    media_type: str
    artifact_type: str
    size: int
    absolute_path: Path


def prepare_workspace(
    *,
    workspace: Path,
    template: InputTemplate | None,
    catalog: InputTemplateCatalog,
    max_total_bytes: int,
    artifact_subdir: str,
) -> list[str]:
    warnings: list[str] = []
    workspace.mkdir(parents=True, exist_ok=False)
    result_dir = workspace / artifact_subdir
    result_dir.mkdir(exist_ok=True)
    if template is None:
        return warnings

    source_root = catalog.directory_for(template)
    total = 0
    for source in sorted(source_root.rglob("*")):
        relative = source.relative_to(source_root)
        if any(part in EXCLUDED_DIRECTORIES for part in relative.parts):
            continue
        mode = source.lstat().st_mode
        if stat.S_ISLNK(mode):
            raise TaskExecutionError(
                "TEMPLATE_SYMLINK_REJECTED",
                "input template contains a symbolic link",
            )
        if stat.S_ISDIR(mode):
            destination = workspace / relative
            destination.mkdir(parents=True, exist_ok=True)
            continue
        if not stat.S_ISREG(mode):
            raise TaskExecutionError(
                "TEMPLATE_SPECIAL_FILE_REJECTED",
                "input template contains a special file",
            )
        if source.name in EXCLUDED_FILES or source.name.startswith(".env."):
            warnings.append(f"已排除敏感或依赖文件：{relative.as_posix()}")
            continue
        total += source.stat().st_size
        if total > max_total_bytes:
            raise TaskExecutionError(
                "TEMPLATE_TOO_LARGE",
                "input template exceeds the configured total size",
            )
        destination = workspace / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination, follow_symlinks=False)
    return warnings


def scan_artifacts(
    *,
    workspace: Path,
    artifact_subdir: str,
    file_limit_bytes: int,
    count_limit: int,
) -> tuple[list[PreparedArtifact], list[str]]:
    root = workspace / artifact_subdir
    if not root.exists():
        return [], []
    if root.is_symlink() or not root.is_dir():
        return [], ["结果目录不是允许的普通目录，未登记交付文件。"]

    artifacts: list[PreparedArtifact] = []
    warnings: list[str] = []
    skipped = 0
    for path in sorted(root.rglob("*")):
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            continue
        if stat.S_ISLNK(mode) or not stat.S_ISREG(mode):
            skipped += 1
            continue
        size = path.stat().st_size
        if size > file_limit_bytes:
            skipped += 1
            continue
        if len(artifacts) >= count_limit:
            skipped += 1
            continue
        relative = path.relative_to(workspace)
        media_type, artifact_type = classify_artifact(path)
        artifacts.append(
            PreparedArtifact(
                artifact_id=str(uuid.uuid4()),
                name=path.name[:255],
                relative_path=relative.as_posix(),
                media_type=media_type,
                artifact_type=artifact_type,
                size=size,
                absolute_path=path,
            )
        )
    if skipped:
        warnings.append(
            f"有 {skipped} 个交付文件因类型、大小或数量限制未登记。"
        )
    return artifacts, warnings


def classify_artifact(path: Path) -> tuple[str, str]:
    suffix = path.suffix.lower()
    if suffix in {".md", ".markdown"}:
        return "text/markdown", "markdown"
    if suffix in {
        ".txt",
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".json",
        ".yaml",
        ".yml",
        ".css",
        ".html",
        ".xml",
        ".csv",
        ".log",
    }:
        media_type = (
            "text/html" if suffix in {".html", ".htm"} else "text/plain"
        )
        return media_type, "text"
    guessed, _encoding = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream", "file"


def validate_artifact_path(
    *,
    workspace: Path,
    relative_path: str,
    artifact_subdir: str,
    max_bytes: int,
) -> Path:
    root = workspace / artifact_subdir
    if root.is_symlink() or not root.is_dir():
        raise TaskExecutionError(
            "ARTIFACT_UNAVAILABLE", "artifact directory is unavailable"
        )
    candidate = workspace / relative_path
    try:
        resolved_root = root.resolve(strict=True)
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(resolved_root)
    except (FileNotFoundError, OSError, ValueError) as exc:
        raise TaskExecutionError(
            "ARTIFACT_UNAVAILABLE", "artifact is unavailable"
        ) from exc
    mode = candidate.lstat().st_mode
    if stat.S_ISLNK(mode) or not stat.S_ISREG(mode):
        raise TaskExecutionError(
            "ARTIFACT_UNAVAILABLE", "artifact is not a regular file"
        )
    if resolved.stat().st_size > max_bytes:
        raise TaskExecutionError(
            "ARTIFACT_TOO_LARGE", "artifact exceeds the configured limit"
        )
    if not os.access(resolved, os.R_OK):
        raise TaskExecutionError(
            "ARTIFACT_UNAVAILABLE", "artifact is unreadable"
        )
    return resolved
