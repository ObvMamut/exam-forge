"""Course models: source manifest (and, later, course configuration)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

DocKind = Literal["exam_subject", "exam_correction", "chapter", "refcard", "lab", "other"]


class SourceDoc(BaseModel):
    """One logical document cut out of the course sources.

    ``pdf`` and ``notebook`` are relative to the manifest's ``course_dir``
    (absolute paths are allowed). ``pages`` is an inclusive 1-based range; when
    omitted, a PDF doc spans the whole file.
    """

    id: str
    kind: DocKind
    pdf: Path | None = None
    pages: tuple[int, int] | None = None
    notebook: Path | None = None
    meta: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_source(self) -> SourceDoc:
        if (self.pdf is None) == (self.notebook is None):
            raise ValueError(f"doc {self.id!r}: set exactly one of 'pdf' or 'notebook'")
        if self.pages is not None:
            if self.pdf is None:
                raise ValueError(f"doc {self.id!r}: 'pages' only applies to a pdf")
            first, last = self.pages
            if first < 1 or last < first:
                raise ValueError(
                    f"doc {self.id!r}: invalid page range {first}-{last} "
                    "(inclusive, 1-based, first <= last)"
                )
        return self


class SourceManifest(BaseModel):
    course_dir: Path
    docs: list[SourceDoc]

    @model_validator(mode="after")
    def _check_unique_ids(self) -> SourceManifest:
        seen: set[str] = set()
        for doc in self.docs:
            if doc.id in seen:
                raise ValueError(f"duplicate doc id {doc.id!r} in manifest")
            seen.add(doc.id)
        return self


def load_manifest(course_dir: Path) -> SourceManifest:
    """Load ``course_dir/sources/manifest.yaml`` (top-level ``docs:`` list)."""
    course_dir = Path(course_dir)
    path = course_dir / "sources" / "manifest.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a mapping with a top-level 'docs' list")
    data["course_dir"] = course_dir
    return SourceManifest.model_validate(data)
