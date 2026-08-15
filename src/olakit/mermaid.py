"""Render ontology.yaml as Mermaid. Output only — never a second model source.

Rules:
  graph LR (default):
  - each object → node id["label"]
  - each link → from -->|label| to  (or --- if directed=false)
  - each action → actor -.->|action label| first object
    (or a synthetic action node if no actor)
  - Prefer subgraph clusters by object.context when present, else primary tag.

Usage:
  olakit render                 # → ./docs/ontology.mmd
  olakit render --stdout
  olakit render -i path/ontology.yaml -o /tmp/x.mmd
  olakit render --no-actions
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

from olakit.model import (
    cluster_key,
    context_names,
    default_input,
    default_mermaid_output,
    load_ontology,
    shown_path,
)


def _escape_label(text: str) -> str:
    """Mermaid node/edge labels: keep one line, escape quotes."""
    s = " ".join(str(text).split())
    return s.replace('"', "#quot;")


def _safe_node_id(object_id: str) -> str:
    """Mermaid node ids: alnum + underscore only."""
    return re.sub(r"[^A-Za-z0-9_]", "_", object_id)


def _subgraph_id(tag: str) -> str:
    return "sg_" + re.sub(r"[^A-Za-z0-9_]", "_", tag)


def render_mermaid(
    data: dict,
    *,
    direction: str = "LR",
    include_actions: bool = True,
    include_links: bool = True,
    cluster_by_tag: bool = True,
) -> str:
    objects = data.get("objects") or []
    links = data.get("links") or []
    actions = data.get("actions") or []

    obj_by_id = {o["id"]: o for o in objects if "id" in o}
    lines: list[str] = [f"graph {direction}"]
    order = context_names(data)
    index = {name: i for i, name in enumerate(order)}

    def cluster_sort_key(name: str) -> tuple[int, str]:
        return (index.get(name, 100), name)

    if cluster_by_tag:
        by_cluster: dict[str | None, list[dict]] = defaultdict(list)
        for o in objects:
            by_cluster[cluster_key(o)].append(o)

        ordered = sorted((t for t in by_cluster if t is not None), key=cluster_sort_key)
        if None in by_cluster:
            ordered.append(None)

        for cluster in ordered:
            group = by_cluster[cluster]
            if cluster is not None:
                lines.append(f"  subgraph {_subgraph_id(cluster)}[{_escape_label(cluster)}]")
                indent = "    "
            else:
                indent = "  "
            for o in group:
                nid = _safe_node_id(o["id"])
                label = _escape_label(o.get("label") or o["id"])
                lines.append(f'{indent}{nid}["{label}"]')
            if cluster is not None:
                lines.append("  end")
    else:
        for o in objects:
            nid = _safe_node_id(o["id"])
            label = _escape_label(o.get("label") or o["id"])
            lines.append(f'  {nid}["{label}"]')

    if include_links:
        for link in links:
            src = _safe_node_id(link["from"])
            dst = _safe_node_id(link["to"])
            label = _escape_label(link.get("label") or link.get("id") or "")
            directed = link.get("directed", True)
            if directed:
                lines.append(f"  {src} -->|{label}| {dst}")
            else:
                lines.append(f"  {src} ---|{label}| {dst}")

            for end, key in ((link["from"], "from"), (link["to"], "to")):
                if end not in obj_by_id:
                    print(
                        f"warning: link {link.get('id')!r} {key}={end!r} "
                        f"not in objects",
                        file=sys.stderr,
                    )

    if include_actions:
        for act in actions:
            act_label = _escape_label(act.get("label") or act.get("id") or "action")
            targets = act.get("objects") or []
            if not targets:
                print(
                    f"warning: action {act.get('id')!r} has empty objects[]",
                    file=sys.stderr,
                )
                continue
            target = _safe_node_id(targets[0])
            actor = act.get("actor")
            if actor:
                if actor not in obj_by_id:
                    print(
                        f"warning: action {act.get('id')!r} actor={actor!r} "
                        f"not in objects",
                        file=sys.stderr,
                    )
                lines.append(f"  {_safe_node_id(actor)} -.->|{act_label}| {target}")
            else:
                aid = _safe_node_id("action_" + str(act.get("id") or act_label))
                lines.append(f'  {aid}(["{act_label}"])')
                lines.append(f"  {aid} -.-> {target}")

    lines.append("")
    return "\n".join(lines)


def render_to_path(
    input_path: Path,
    output_path: Path,
    *,
    direction: str = "LR",
    include_actions: bool = True,
    include_links: bool = True,
    cluster_by_tag: bool = True,
    fence: bool = False,
) -> str:
    """Render ontology YAML to a Mermaid file. Returns the body written."""
    data = load_ontology(input_path)
    body = render_mermaid(
        data,
        direction=direction,
        include_actions=include_actions,
        include_links=include_links,
        cluster_by_tag=cluster_by_tag,
    )
    header = (
        "%% GENERATED from ontology.yaml — do not edit.\n"
        "%% Source of truth: ontology.yaml.\n"
        "%% Regenerate: olakit render\n"
        "%%\n"
    )
    text = f"```mermaid\n{body}```\n" if fence else header + body
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(text, encoding="utf-8")
    return body


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="olakit render",
        description="Render ontology.yaml to Mermaid (derived view, not a second model).",
    )
    parser.add_argument(
        "-i",
        "--input",
        type=Path,
        default=None,
        help="Path to ontology.yaml (default: $OLAKIT_INPUT or ./ontology.yaml)",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Write Mermaid here (default: ./docs/ontology.mmd)",
    )
    parser.add_argument(
        "--stdout",
        action="store_true",
        help="Print to stdout instead of writing a file",
    )
    parser.add_argument(
        "--direction",
        choices=("LR", "RL", "TB", "TD", "BT"),
        default="LR",
        help="graph direction (default: LR)",
    )
    parser.add_argument("--no-actions", action="store_true", help="Omit action edges")
    parser.add_argument(
        "--no-links",
        action="store_true",
        help="Omit structural links (objects + actions only)",
    )
    parser.add_argument(
        "--no-cluster",
        action="store_true",
        help="Do not group objects into subgraphs by context / primary tag",
    )
    parser.add_argument(
        "--fence",
        action="store_true",
        help="Wrap output in ```mermaid fences (for markdown paste)",
    )
    args = parser.parse_args(argv)

    input_path = args.input or default_input()
    output_path = args.output or default_mermaid_output()

    if not input_path.is_file():
        print(f"error: input not found: {input_path}", file=sys.stderr)
        print(
            "hint: pass -i path/to/ontology.yaml or run from a directory that has one",
            file=sys.stderr,
        )
        return 1

    if args.stdout:
        data = load_ontology(input_path)
        body = render_mermaid(
            data,
            direction=args.direction,
            include_actions=not args.no_actions,
            include_links=not args.no_links,
            cluster_by_tag=not args.no_cluster,
        )
        text = f"```mermaid\n{body}```\n" if args.fence else body
        sys.stdout.write(text)
        return 0

    body = render_to_path(
        input_path,
        output_path,
        direction=args.direction,
        include_actions=not args.no_actions,
        include_links=not args.no_links,
        cluster_by_tag=not args.no_cluster,
        fence=args.fence,
    )
    print(f"wrote {shown_path(output_path)} ({len(body.splitlines())} lines)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
