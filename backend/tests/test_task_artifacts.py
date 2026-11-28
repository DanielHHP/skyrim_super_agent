from pathlib import Path

import pytest

from app.tasks.artifacts import (
    prepare_workspace,
    scan_artifacts,
    validate_artifact_path,
)
from app.tasks.errors import TaskExecutionError
from app.tasks.templates import InputTemplateCatalog


def test_template_copy_rejects_symlinks_and_excludes_sensitive_files(
    tmp_path: Path,
):
    template_root = tmp_path / "templates"
    source = template_root / "member-feature-code"
    source.mkdir(parents=True)
    (source / "README.md").write_text("safe", encoding="utf-8")
    (source / ".env").write_text("TOKEN=secret", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    (source / "leak.txt").symlink_to(outside)
    catalog = InputTemplateCatalog(template_root)
    template = catalog.get("member-feature-code")

    with pytest.raises(TaskExecutionError) as rejected:
        prepare_workspace(
            workspace=tmp_path / "workspace",
            template=template,
            catalog=catalog,
            max_total_bytes=1024,
            artifact_subdir="results",
        )
    assert rejected.value.code == "TEMPLATE_SYMLINK_REJECTED"

    (source / "leak.txt").unlink()
    workspace = tmp_path / "workspace-safe"
    warnings = prepare_workspace(
        workspace=workspace,
        template=template,
        catalog=catalog,
        max_total_bytes=1024,
        artifact_subdir="results",
    )
    assert (workspace / "README.md").read_text(encoding="utf-8") == "safe"
    assert not (workspace / ".env").exists()
    assert warnings


def test_artifact_scan_and_download_path_are_regular_file_only(
    tmp_path: Path,
):
    workspace = tmp_path / "workspace"
    results = workspace / "results"
    results.mkdir(parents=True)
    (results / "delivery.md").write_text("safe", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    (results / "link.txt").symlink_to(outside)

    artifacts, warnings = scan_artifacts(
        workspace=workspace,
        artifact_subdir="results",
        file_limit_bytes=1024,
        count_limit=10,
    )
    assert [item.name for item in artifacts] == ["delivery.md"]
    assert warnings

    assert validate_artifact_path(
        workspace=workspace,
        relative_path="results/delivery.md",
        artifact_subdir="results",
        max_bytes=1024,
    ).is_file()
    with pytest.raises(TaskExecutionError):
        validate_artifact_path(
            workspace=workspace,
            relative_path="results/link.txt",
            artifact_subdir="results",
            max_bytes=1024,
        )
    with pytest.raises(TaskExecutionError):
        validate_artifact_path(
            workspace=workspace,
            relative_path="results/../outside.txt",
            artifact_subdir="results",
            max_bytes=1024,
        )
