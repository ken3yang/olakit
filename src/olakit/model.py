"""Shared ontology YAML load and path defaults.

Paths default to the process cwd (or $OLAKIT_INPUT) so `uvx olakit …`
works from a consumer repo. Never resolve relative to this package file.
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml

DEFAULT_INPUT_NAME = "ontology.yaml"
DEFAULT_MERMAID_NAME = Path("docs") / "ontology.mmd"
DEFAULT_TURTLE_NAME = Path("docs") / "ontology.ttl"
DEFAULT_TURTLE_BASE = "https://olakit.dev/ontology#"


def cwd() -> Path:
    return Path.cwd()


def default_input() -> Path:
    raw = os.environ.get("OLAKIT_INPUT")
    if raw:
        return Path(raw).expanduser()
    return cwd() / DEFAULT_INPUT_NAME


def default_mermaid_output() -> Path:
    return cwd() / DEFAULT_MERMAID_NAME


def default_turtle_output() -> Path:
    return cwd() / DEFAULT_TURTLE_NAME


def shown_path(path: Path, root: Path | None = None) -> Path:
    root = (root or cwd()).resolve()
    try:
        return path.resolve().relative_to(root)
    except ValueError:
        return path


def load_ontology(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"error: {path} root must be a mapping")
    return data


def cluster_key(obj: dict) -> str | None:
    """Bounded context for subgraphs. `context` wins; tags[0] is the fallback."""
    ctx = obj.get("context")
    if ctx:
        return str(ctx)
    tags = obj.get("tags") or []
    if not tags:
        return None
    return str(tags[0])


def context_names(data: dict) -> list[str]:
    """Stable context list: meta.context_order if set, else first-seen on objects."""
    meta = data.get("meta") or {}
    explicit = meta.get("context_order") or meta.get("contexts")
    if isinstance(explicit, list) and explicit:
        return [str(x) for x in explicit if str(x).strip()]
    seen: list[str] = []
    for obj in data.get("objects") or []:
        key = cluster_key(obj)
        if key and key not in seen:
            seen.append(key)
    return seen
