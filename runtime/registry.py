"""Composition of the capability/resource/skill registry (HARNESS §3.5, E5).

``registry_version`` hashes capability records, resource manifests and compiled
skill artifacts.  ``model_version`` is supplied separately and never derived
from this value.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Mapping

from contracts.serialize import serialize_canonical
from runtime.errors import error
from runtime.resources import ResourceRegistry
from runtime.retrieval import capability_text
from runtime.skills import SkillRegistry

__all__ = ["Registry"]


class Registry:
    def __init__(self, resources: ResourceRegistry, skills: SkillRegistry) -> None:
        self.resources = resources
        self.skills = skills
        payload = {"resources": resources.fingerprint(), "skills": skills.fingerprint()}
        self.version = hashlib.sha256(serialize_canonical(payload).encode("utf-8")).hexdigest()

    # ------------------------------------------------------------------
    @classmethod
    def build(
        cls,
        project_root: str | Path,
        *,
        compiled_dir: str | Path | None = None,
        require_compiled: bool = True,
        config: Mapping[str, Any] | None = None,
    ) -> "Registry":
        root = Path(project_root)
        resources = ResourceRegistry(root, root / "data", config=config).load()
        if compiled_dir is not None:
            skills = SkillRegistry.load_compiled(compiled_dir)
        elif require_compiled:
            skills = SkillRegistry.load_compiled(root / "data" / "compiled" / "skills")
        else:
            raise error("skill_invalid", "no compiled skill registry supplied")
        return cls(resources, skills)

    # ------------------------------------------------------------------
    def public_capabilities(self, names: list[str] | None = None) -> list[dict[str, Any]]:
        return self.resources.public_view(names)

    def project_capabilities(self, query: str = "", *, top_k: int = 12,
                             required: list[str] | tuple[str, ...] = (),
                             embedding=None) -> list[dict[str, Any]]:
        return self.resources.project_capabilities(
            query, top_k=top_k, required=required, embedding=embedding,
            texts=self.capability_texts(),
        )

    def search_capabilities(self, query: str = "", *, top_k: int = 12, embedding=None) -> list[dict[str, Any]]:
        return self.resources.search_capabilities(
            query, top_k=top_k, embedding=embedding, texts=self.capability_texts(),
        )

    def describe_capability(self, name: str, version: str | None = None) -> dict[str, Any]:
        return self.resources.describe_capability(name, version)

    def capability_texts(self) -> dict[str, str]:
        """Enrich capability search text with skill trigger examples.

        A capability description is often schema-generated and generic; the
        skill trigger is the human-facing "when to use" text that makes BM25
        useful for a large catalog.
        """
        texts = {name: capability_text(capability)
                 for name, capability in self.resources.capabilities.items()}
        for skill in self.skills.skills.values():
            trigger = skill.data.get('trigger') or {}
            extra = ' '.join([str(trigger.get('description', '')),
                              ' '.join(str(item) for item in trigger.get('examples', []))])
            for name in skill.data.get('allowed_capabilities', []):
                if name in texts:
                    texts[name] = f'{texts[name]} {extra}'
        return texts

    def project_skills(self, query: str = "", *, top_k: int = 5) -> list[dict[str, Any]]:
        return self.skills.project(query, top_k=top_k)

    def skill(self, skill_id: str):
        return self.skills.get(skill_id)

    def capability(self, name: str, version: str | None = None) -> dict[str, Any]:
        return self.resources.capability(name, version)
