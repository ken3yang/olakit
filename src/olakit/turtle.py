"""Render ontology.yaml as RDF Turtle. Output only — never a second model source.

Mapping:
  object          → owl:Class (ola:<id>)
  object.property → owl:DatatypeProperty (ola:<ObjectId>_<propId>)
  link            → owl:ObjectProperty (ola:<id>) with rdfs:domain / rdfs:range
  action          → ola:Action individual (ola:<id>) with actor / touches / usesLink

Usage:
  olakit turtle
  olakit turtle --stdout
  olakit turtle -o /tmp/model.ttl --base https://example.com/ontology#
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from olakit.model import (
    DEFAULT_TURTLE_BASE,
    default_input,
    default_turtle_output,
    load_ontology,
    shown_path,
)

XSD_BY_TYPE = {
    "string": "xsd:string",
    "number": "xsd:decimal",
    "boolean": "xsd:boolean",
    "datetime": "xsd:dateTime",
    "enum": "xsd:string",
    "ref": "xsd:anyURI",
}


def _safe_local(name: str) -> str:
    """Turtle-safe local name (alnum + underscore)."""
    s = re.sub(r"[^A-Za-z0-9_]", "_", str(name))
    if not s or s[0].isdigit():
        s = "n_" + s
    return s


def _ttl_string(text: str) -> str:
    """Escape a string for Turtle double-quoted literals (long form if multiline)."""
    s = str(text).strip()
    if "\n" in s or '"' in s:
        esc = s.replace("\\", "\\\\").replace('"""', '\\"""')
        return f'"""{esc}"""'
    esc = s.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{esc}"'


def _iri(local: str) -> str:
    return f"ola:{_safe_local(local)}"


def _base_iri(data: dict, override: str | None = None) -> str:
    if override:
        return override
    meta = data.get("meta") or {}
    iri = meta.get("iri") or meta.get("base")
    if iri:
        return str(iri)
    return DEFAULT_TURTLE_BASE


def render_turtle(data: dict, *, base: str | None = None) -> str:
    meta = data.get("meta") or {}
    objects = data.get("objects") or []
    links = data.get("links") or []
    actions = data.get("actions") or []
    version = data.get("version", 1)
    base = _base_iri(data, base)

    name = meta.get("name") or "Ontology"
    notes = (meta.get("notes") or "").strip()
    status = meta.get("status") or ""
    glossary = meta.get("glossary") or ""

    lines: list[str] = [
        "# GENERATED from ontology.yaml — do not edit.",
        "# Source of truth: ontology.yaml.",
        "# Regenerate: olakit turtle",
        "#",
        f"@base <{base.rstrip('#')}> .",
        f"@prefix ola: <{base}> .",
        "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        "@prefix owl: <http://www.w3.org/2002/07/owl#> .",
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
        "@prefix dcterms: <http://purl.org/dc/terms/> .",
        "",
        f"<{base.rstrip('#')}> a owl:Ontology ;",
        f"  rdfs:label {_ttl_string(name)} ;",
        f"  owl:versionInfo {_ttl_string(str(version))} ;",
    ]
    if status:
        lines.append(f"  ola:status {_ttl_string(status)} ;")
    if glossary:
        lines.append(f"  ola:glossary {_ttl_string(glossary)} ;")
    if notes:
        lines.append(f"  dcterms:description {_ttl_string(notes)} ;")
    lines[-1] = lines[-1].rstrip(" ;") + " ."
    lines.append("")

    lines.extend(
        [
            "# --- Export vocabulary (derived; not domain types) ---",
            "ola:tag a owl:AnnotationProperty ;",
            '  rdfs:label "tag" ;',
            '  rdfs:comment "Primary free-form category from ontology.yaml tags[]." .',
            "",
            "ola:context a owl:AnnotationProperty ;",
            '  rdfs:label "context" ;',
            '  rdfs:comment "Bounded context cluster from ontology.yaml context." .',
            "",
            "ola:facelet a owl:AnnotationProperty ;",
            '  rdfs:label "facelet" ;',
            '  rdfs:comment "Facet key=value from ontology.yaml facelets." .',
            "",
            "ola:cardinality a owl:AnnotationProperty ;",
            '  rdfs:label "cardinality" ;',
            '  rdfs:comment "Link cardinality: one_to_one | one_to_many | many_to_one | many_to_many." .',
            "",
            "ola:directed a owl:AnnotationProperty ;",
            '  rdfs:label "directed" .',
            "",
            "ola:required a owl:AnnotationProperty ;",
            '  rdfs:label "required" .',
            "",
            "ola:enumValue a owl:AnnotationProperty ;",
            '  rdfs:label "enum value" .',
            "",
            "ola:Action a owl:Class ;",
            '  rdfs:label "Action" ;',
            '  rdfs:comment "A domain action from ontology.yaml actions[]." .',
            "",
            "ola:actor a owl:ObjectProperty ;",
            '  rdfs:label "actor" ;',
            "  rdfs:domain ola:Action ;",
            "  rdfs:range owl:Class .",
            "",
            "ola:touches a owl:ObjectProperty ;",
            '  rdfs:label "touches" ;',
            '  rdfs:comment "Object types this action reads or writes." ;',
            "  rdfs:domain ola:Action ;",
            "  rdfs:range owl:Class .",
            "",
            "ola:usesLink a owl:ObjectProperty ;",
            '  rdfs:label "uses link" ;',
            "  rdfs:domain ola:Action ;",
            "  rdfs:range owl:ObjectProperty .",
            "",
            "ola:precondition a owl:AnnotationProperty ;",
            '  rdfs:label "precondition" .',
            "",
            "ola:effect a owl:AnnotationProperty ;",
            '  rdfs:label "effect" .',
            "",
            "ola:status a owl:AnnotationProperty ;",
            '  rdfs:label "status" .',
            "",
            "ola:glossary a owl:AnnotationProperty ;",
            '  rdfs:label "glossary" .',
            "",
        ]
    )

    lines.append("# --- Objects (owl:Class) ---")
    obj_ids = {o["id"] for o in objects if "id" in o}
    for obj in objects:
        oid = obj["id"]
        cls = _iri(oid)
        lines.append(f"{cls} a owl:Class ;")
        lines.append(f"  rdfs:label {_ttl_string(obj.get('label') or oid)} ;")
        desc = (obj.get("description") or "").strip()
        if desc:
            lines.append(f"  rdfs:comment {_ttl_string(desc)} ;")
        for tag in obj.get("tags") or []:
            lines.append(f"  ola:tag {_ttl_string(tag)} ;")
        if obj.get("context"):
            lines.append(f"  ola:context {_ttl_string(obj['context'])} ;")
        facelets = obj.get("facelets")
        if isinstance(facelets, dict):
            for fk, fv in facelets.items():
                lines.append(f"  ola:facelet {_ttl_string(f'{fk}={fv}')} ;")
        lines[-1] = lines[-1].rstrip(" ;") + " ."
        lines.append("")

        for prop in obj.get("properties") or []:
            pid = prop.get("id")
            if not pid:
                continue
            prop_iri = _iri(f"{oid}_{pid}")
            ptype = prop.get("type") or "string"
            rng = XSD_BY_TYPE.get(ptype, "xsd:string")
            lines.append(f"{prop_iri} a owl:DatatypeProperty ;")
            lines.append(f"  rdfs:domain {cls} ;")
            lines.append(f"  rdfs:range {rng} ;")
            lines.append(f"  rdfs:label {_ttl_string(prop.get('label') or pid)} ;")
            pdesc = (prop.get("description") or "").strip()
            if pdesc:
                lines.append(f"  rdfs:comment {_ttl_string(pdesc)} ;")
            if prop.get("required") is True:
                lines.append('  ola:required "true"^^xsd:boolean ;')
            elif prop.get("required") is False:
                lines.append('  ola:required "false"^^xsd:boolean ;')
            for ev in prop.get("enum_values") or []:
                lines.append(f"  ola:enumValue {_ttl_string(ev)} ;")
            if ptype == "ref" and prop.get("ref_object"):
                lines.append(f"  rdfs:seeAlso {_iri(prop['ref_object'])} ;")
            lines[-1] = lines[-1].rstrip(" ;") + " ."
            lines.append("")

    lines.append("# --- Links (owl:ObjectProperty) ---")
    for link in links:
        lid = link["id"]
        prop = _iri(lid)
        src, dst = link.get("from"), link.get("to")
        lines.append(f"{prop} a owl:ObjectProperty ;")
        lines.append(f"  rdfs:label {_ttl_string(link.get('label') or lid)} ;")
        ldesc = (link.get("description") or "").strip()
        if ldesc:
            lines.append(f"  rdfs:comment {_ttl_string(ldesc)} ;")
        if src:
            if src not in obj_ids:
                print(f"warning: link {lid!r} from={src!r} not in objects", file=sys.stderr)
            lines.append(f"  rdfs:domain {_iri(src)} ;")
        if dst:
            if dst not in obj_ids:
                print(f"warning: link {lid!r} to={dst!r} not in objects", file=sys.stderr)
            lines.append(f"  rdfs:range {_iri(dst)} ;")
        if link.get("cardinality"):
            lines.append(f"  ola:cardinality {_ttl_string(link['cardinality'])} ;")
        directed = link.get("directed", True)
        lines.append(f'  ola:directed "{"true" if directed else "false"}"^^xsd:boolean ;')
        lines[-1] = lines[-1].rstrip(" ;") + " ."
        lines.append("")

    lines.append("# --- Actions (ola:Action individuals) ---")
    for act in actions:
        aid = act["id"]
        node = _iri(aid)
        lines.append(f"{node} a ola:Action ;")
        lines.append(f"  rdfs:label {_ttl_string(act.get('label') or aid)} ;")
        adesc = (act.get("description") or "").strip()
        if adesc:
            lines.append(f"  rdfs:comment {_ttl_string(adesc)} ;")
        actor = act.get("actor")
        if actor:
            if actor not in obj_ids:
                print(f"warning: action {aid!r} actor={actor!r} not in objects", file=sys.stderr)
            lines.append(f"  ola:actor {_iri(actor)} ;")
        for touched in act.get("objects") or []:
            lines.append(f"  ola:touches {_iri(touched)} ;")
        for used in act.get("links") or []:
            lines.append(f"  ola:usesLink {_iri(used)} ;")
        if act.get("preconditions"):
            lines.append(f"  ola:precondition {_ttl_string(act['preconditions'])} ;")
        if act.get("effects"):
            lines.append(f"  ola:effect {_ttl_string(act['effects'])} ;")
        lines[-1] = lines[-1].rstrip(" ;") + " ."
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_to_path(input_path: Path, output_path: Path, *, base: str | None = None) -> str:
    data = load_ontology(input_path)
    body = render_turtle(data, base=base)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(body, encoding="utf-8")
    return body


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="olakit turtle",
        description="Render ontology.yaml to RDF Turtle (derived view, not a second model).",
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
        help="Write Turtle here (default: ./docs/ontology.ttl)",
    )
    parser.add_argument(
        "--stdout",
        action="store_true",
        help="Print Turtle to stdout instead of writing a file",
    )
    parser.add_argument(
        "--base",
        default=None,
        help=f"Ontology IRI base / ola: prefix (default: meta.iri or {DEFAULT_TURTLE_BASE})",
    )
    args = parser.parse_args(argv)

    input_path = args.input or default_input()
    output_path = args.output or default_turtle_output()

    if not input_path.is_file():
        print(f"error: input not found: {input_path}", file=sys.stderr)
        print(
            "hint: pass -i path/to/ontology.yaml or run from a directory that has one",
            file=sys.stderr,
        )
        return 1

    data = load_ontology(input_path)
    body = render_turtle(data, base=args.base)

    if args.stdout:
        sys.stdout.write(body)
        return 0

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(body, encoding="utf-8")
    print(f"wrote {shown_path(output_path)} ({len(body.splitlines())} lines)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
