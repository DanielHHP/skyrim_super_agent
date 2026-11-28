from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class InputTemplate:
    id: str
    name: str
    description: str
    directory: str
    artifact_mode: str

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
        }


INPUT_TEMPLATES = (
    InputTemplate(
        id="member-feature-code",
        name="会员功能代码",
        description="会员权益页面样例代码与测试说明，不包含凭据。",
        directory="member-feature-code",
        artifact_mode="coding",
    ),
    InputTemplate(
        id="member-learning-content",
        name="会员学习路径资料",
        description="带稳定来源编号的课程内容资料，供撰写草稿使用。",
        directory="member-learning-content",
        artifact_mode="content",
    ),
)


class InputTemplateCatalog:
    def __init__(self, root: Path) -> None:
        self.root = root.expanduser().resolve(strict=False)

    def list(self) -> list[InputTemplate]:
        return [
            item
            for item in INPUT_TEMPLATES
            if self._directory(item).is_dir()
        ]

    def get(self, template_id: str) -> InputTemplate:
        for item in INPUT_TEMPLATES:
            if item.id == template_id:
                directory = self._directory(item)
                if directory.is_dir() and not directory.is_symlink():
                    return item
                break
        raise KeyError(template_id)

    def directory_for(self, template: InputTemplate) -> Path:
        return self._directory(template)

    def _directory(self, template: InputTemplate) -> Path:
        candidate = (self.root / template.directory).resolve(strict=False)
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise ValueError("template directory escaped its root") from exc
        return candidate
