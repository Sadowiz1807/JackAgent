"""Resource layer (SKILL.md §6, HARNESS §10).

Loads ``resources/<id>/resource.json`` + ``capabilities.json``, enforces
``provides``/``requires``/path rules, exposes the prompt-safe capability view
and binds executors by ``{resource_id, entrypoint}``.  Resource code never
receives policy decisions and never grants permissions.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Mapping

from contracts.schema import validate_schema
from runtime.errors import error
from runtime.retrieval import rank_capabilities

__all__ = ["ResourceRegistry", "Resource", "ResourceContext"]


@dataclass
class ResourceContext:
    project_root: Path
    data_dir: Path
    config: Mapping[str, Any] = field(default_factory=dict)


@dataclass
class Resource:
    resource_id: str
    path: Path
    manifest: dict[str, Any]
    capabilities: dict[str, dict[str, Any]]
    revision: int = 0

    @property
    def provides(self) -> list[str]:
        return [item["capability"] for item in self.manifest["provides"]]


class ResourceRegistry:
    def __init__(self, project_root: str | Path, data_dir: str | Path, *, config: Mapping[str, Any] | None = None) -> None:
        self.project_root = Path(project_root).resolve()
        self.data_dir = Path(data_dir) if Path(data_dir).is_absolute() else self.project_root / data_dir
        self.config = dict(config or {})
        self.resources: dict[str, Resource] = {}
        self.capabilities: dict[str, dict[str, Any]] = {}
        self._modules: dict[tuple[str, str], ModuleType] = {}
        self._loaded = False

    # ------------------------------------------------------------------
    def load(self) -> "ResourceRegistry":
        root = self.project_root / "resources"
        if not root.exists():
            raise error("skill_invalid", f"resources directory missing: {root}")
        for directory in sorted(root.iterdir()):
            if not directory.is_dir() or directory.name.startswith(("_", ".")):
                continue
            manifest_path = directory / "resource.json"
            if not manifest_path.exists():
                raise error("skill_invalid", f"missing resource.json in {directory.name}")
            with manifest_path.open("r", encoding="utf-8") as handle:
                manifest = json.load(handle)
            try:
                validate_schema(manifest, "resource-1.1")
            except ValueError as exc:
                raise error("skill_invalid", f"{directory.name}: {exc}") from exc
            if manifest["resource_id"] != directory.name:
                raise error("skill_invalid", f"resource_id mismatch for {directory.name}")
            if manifest["path"] != f"resources/{directory.name}/":
                raise error("skill_invalid", f"resource path mismatch for {directory.name} (P3)")
            if not manifest["path"].startswith("resources/"):
                raise error("skill_invalid", f"resource path must be project-relative (P1): {manifest['path']}")
            capabilities = self._load_capabilities(directory, manifest)
            self.resources[directory.name] = Resource(directory.name, directory, manifest, capabilities)

        # requires + provides
        for resource in self.resources.values():
            if resource.manifest["status"] != "active":
                continue
            for required in resource.manifest["requires"]:
                target = self.resources.get(required)
                if target is None or target.manifest["status"] != "active":
                    raise error("skill_invalid", f"resource {resource.resource_id} requires inactive {required}")
            for capability_name, capability in resource.capabilities.items():
                if capability_name in self.capabilities:
                    raise error("skill_invalid", f"capability {capability_name} provided by more than one resource")
                self.capabilities[capability_name] = capability
            for provided in resource.manifest["provides"]:
                if provided["capability"] not in resource.capabilities:
                    raise error(
                        "skill_invalid",
                        f"resource {resource.resource_id} declares capability {provided['capability']} without a definition",
                    )
        for name, capability in self.capabilities.items():
            execution = capability["execution"]
            if execution["effect"] != "read" and execution["verification"] == "none":
                raise error("skill_invalid", f"capability {name} has effect {execution['effect']} without verification")
            if execution["effect"] in {"destructive", "external"} and not execution["requires_confirmation"]:
                raise error("skill_invalid", f"capability {name} must require confirmation")
            if execution["effect"] == "read" and execution["requires_confirmation"]:
                raise error("skill_invalid", f"read capability {name} must not require confirmation")
        if not self.capabilities:
            raise error("skill_invalid", "no active capability registered")
        self._loaded = True
        return self

    def _load_capabilities(self, directory: Path, manifest: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        path = directory / "capabilities.json"
        if not path.exists():
            raise error("skill_invalid", f"{directory.name} missing capabilities.json")
        with path.open("r", encoding="utf-8") as handle:
            entries = json.load(handle)
        if not isinstance(entries, list) or not entries:
            raise error("skill_invalid", f"{directory.name} capabilities.json must be a non-empty list")
        provided = {item["capability"] for item in manifest["provides"]}
        result: dict[str, dict[str, Any]] = {}
        for entry in entries:
            try:
                validate_schema(entry, "capability-1.0")
            except ValueError as exc:
                raise error("skill_invalid", f"{directory.name}: {exc}") from exc
            binding = entry["executor_binding"]
            if binding["resource_id"] != directory.name:
                raise error("skill_invalid", f"{directory.name}: executor_binding points to {binding['resource_id']}")
            if entry["name"] not in provided:
                raise error("skill_invalid", f"{directory.name}: capability {entry['name']} not declared in provides")
            result[entry["name"]] = entry
        return result

    # ------------------------------------------------------------------
    def get(self, resource_id: str) -> Resource:
        resource = self.resources.get(resource_id)
        if resource is None:
            raise error("skill_invalid", f"unknown resource {resource_id}")
        return resource

    def capability(self, name: str, version: str | None = None) -> dict[str, Any]:
        capability = self.capabilities.get(name)
        if capability is None:
            raise error("unsupported_capability", f"capability {name} not registered")
        if version is not None and capability["version"] != version:
            raise error("unsupported_capability", f"capability {name} version {version} not registered")
        return capability

    def public_view(self, names: list[str] | None = None) -> list[dict[str, Any]]:
        selected = [self.capabilities[name] for name in names] if names else list(self.capabilities.values())
        view = []
        for capability in selected:
            execution = capability["execution"]
            view.append(
                {
                    "name": capability["name"],
                    "version": capability["version"],
                    "description": capability["description"],
                    "input_schema": capability["input_schema"],
                    "output_schema": capability["output_schema"],
                    "execution": {
                        "effect": execution["effect"],
                        "requires_confirmation": execution["requires_confirmation"],
                        "idempotency": execution["idempotency"],
                        "timeout_ms": execution["timeout_ms"],
                        "verification": execution["verification"],
                    },
                }
            )
        return view

    def project_capabilities(self, query: str = "", *, top_k: int = 12,
                             required: list[str] | tuple[str, ...] = (),
                             embedding: Callable[[str], list[float]] | None = None,
                             texts: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
        """Return only the prompt candidates, never the authorization registry."""
        names = rank_capabilities(self.capabilities, query, top_k=top_k,
                                  required=required, embedding=embedding, texts=texts)
        return self.public_view(names)

    def search_capabilities(self, query: str = "", *, top_k: int = 12,
                            embedding: Callable[[str], list[float]] | None = None,
                            texts: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
        """Read-only capability discovery; same index as prompt projection."""
        return self.project_capabilities(query, top_k=top_k, embedding=embedding, texts=texts)

    def describe_capability(self, name: str, version: str | None = None) -> dict[str, Any]:
        capability = self.capability(name, version)
        return self.public_view([capability['name']])[0]

    def capabilities_for_resource(self, resource_id: str) -> list[str]:
        return list(self.get(resource_id).capabilities)

    def fingerprint(self) -> dict[str, Any]:
        return {
            "resources": {
                resource_id: {
                    "version": resource.manifest["version"],
                    "status": resource.manifest["status"],
                    "lock_keys": resource.manifest["lock_keys"],
                }
                for resource_id, resource in self.resources.items()
            },
            "capabilities": {
                name: {"version": capability["version"], "effect": capability["execution"]["effect"]}
                for name, capability in self.capabilities.items()
            },
        }

    # ------------------------------------------------------------------
    def executor(self, capability_name: str) -> Callable[[dict[str, Any], ResourceContext], dict[str, Any]]:
        capability = self.capability(capability_name)
        binding = capability["executor_binding"]
        resource = self.get(binding["resource_id"])
        module_name, function_name = binding["entrypoint"].split(":", 1)
        key = (resource.resource_id, module_name)
        module = self._modules.get(key)
        if module is None:
            path = resource.path / f"{module_name}.py"
            if not path.exists():
                raise error("skill_invalid", f"executor module missing: {path.name}")
            spec = importlib.util.spec_from_file_location(f"jackagent_resource_{resource.resource_id}_{module_name}", path)
            if spec is None or spec.loader is None:
                raise error("skill_invalid", f"cannot load executor {path}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)
            self._modules[key] = module
        function = getattr(module, function_name, None)
        if not callable(function):
            raise error("skill_invalid", f"executor entrypoint {binding['entrypoint']} is not callable")
        return function

    def resource_for_capability(self, capability_name: str) -> Resource:
        capability = self.capability(capability_name)
        return self.get(capability["executor_binding"]["resource_id"])

    def resource_keys(self, capability_name: str, arguments: Mapping[str, Any]) -> list[str]:
        capability = self.capability(capability_name)
        resource = self.resource_for_capability(capability_name)
        keys: list[str] = []
        for template in capability["execution"]["resource_templates"]:
            try:
                keys.append(template.format(**arguments))
            except (KeyError, IndexError):
                keys.append(template)
        if not keys:
            keys = list(resource.manifest.get("lock_keys", []))
            if not keys:
                keys = [f"resource.{resource.resource_id}"]
        return sorted(set(keys))

    def is_web(self, capability_name: str) -> bool:
        return "web" in self.resource_for_capability(capability_name).manifest.get("data_sources", [])
