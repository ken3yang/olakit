"""olakit command-line entry point.

  olakit render / turtle / view     — model I/O and live explorer
  olakit status / mode / hops / …   — control a running explorer
"""

from __future__ import annotations

import argparse
import sys

from olakit import ctl, mermaid, turtle, view

_IO = {"render", "mermaid", "turtle", "view", "serve"}
_CTL = {
    "status",
    "mode",
    "hops",
    "actions",
    "filter",
    "select",
    "group",
    "facelet-color",
    "facelet-bg",
    "facelets",
}


def _extract_url(argv: list[str]) -> tuple[str | None, list[str]]:
    """Pull --url / --url= from anywhere so it works before or after the command."""
    url: str | None = None
    out: list[str] = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--url" and i + 1 < len(argv):
            url = argv[i + 1]
            i += 2
            continue
        if arg.startswith("--url="):
            url = arg.split("=", 1)[1]
            i += 1
            continue
        out.append(arg)
        i += 1
    return url, out


def _usage() -> str:
    return """\
usage: olakit <command> [options]

Model (cwd or -i / $OLAKIT_INPUT):
  render     Write Mermaid to docs/ontology.mmd
  turtle     Write RDF Turtle to docs/ontology.ttl
  view       Live Map / 2D Graph / 3D Galaxy explorer

Control (viewer must be running; --url or $ONTOLOGY_VIEW_URL):
  status     Current mode, hops, filters, selection
  mode       map | graph | galaxy   (2d / 3d aliases)
  hops       Neighborhood depth 1..8
  actions    on | off
  filter     --context A,B | --facelet K=V | --all | --none
  group      context | <facelet-key>   (group objects in nav + 2D/3D)
  facelet-color  <key=value> <#rrggbb>
  facelet-bg     <key=value> | --none   (tint 2D/3D background)
  facelets   List facelets, filters, colors, focus
  select     <object-id> | --action ID | --context NAME

Examples:
  olakit render --stdout -i examples/todo/ontology.yaml
  olakit view -i examples/todo/ontology.yaml --open
  olakit mode galaxy
  olakit hops 3
  olakit select Task
"""


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    url, argv = _extract_url(argv)
    if not argv or argv[0] in ("-h", "--help"):
        sys.stdout.write(_usage())
        return 0
    if argv[0] in ("-V", "--version"):
        from olakit import __version__

        sys.stdout.write(f"olakit {__version__}\n")
        return 0

    cmd, rest = argv[0], argv[1:]

    if cmd in ("render", "mermaid"):
        return mermaid.main(rest)
    if cmd == "turtle":
        return turtle.main(rest)
    if cmd in ("view", "serve"):
        return view.main(rest)
    ctl_argv = (["--url", url] if url else []) + (rest if cmd == "ctl" else argv)
    if cmd == "ctl":
        return ctl.main(ctl_argv)
    if cmd in _CTL:
        return ctl.main(ctl_argv)

    parser = argparse.ArgumentParser(prog="olakit", add_help=False)
    parser.print_usage(sys.stderr)
    print(f"olakit: unknown command {cmd!r}", file=sys.stderr)
    print("try: olakit --help", file=sys.stderr)
    return 2
