"""Agent CLI for the live olakit viewer.

Talks to the viewer HTTP control API. The viewer must already be running
(`olakit view`, default http://127.0.0.1:8765).

  olakit status
  olakit mode graph
  olakit hops 2
  olakit actions off
  olakit filter --context People,Work
  olakit filter --facelet department=sales,module=crm
  olakit filter --all
  olakit group department
  olakit facelet-color department=sales '#7aa2f7'
  olakit facelet-bg department=sales
  olakit facelets
  olakit select Task
  olakit select --action create_task

Every command prints JSON on stdout. Override the viewer with
--url or ONTOLOGY_VIEW_URL.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

DEFAULT_URL = os.environ.get("ONTOLOGY_VIEW_URL", "http://127.0.0.1:8765")


def _request(url: str, method: str = "GET", body: dict | None = None) -> dict:
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(err_body)
        except json.JSONDecodeError:
            parsed = {"error": err_body or str(e)}
        raise SystemExit(json.dumps({"error": parsed.get("error", str(e)), "http": e.code})) from e
    except urllib.error.URLError as e:
        raise SystemExit(
            json.dumps(
                {
                    "error": (
                        f"viewer not reachable at {url} ({e.reason}). "
                        "Start it with: olakit view"
                    ),
                }
            )
        ) from e


def _print(data: dict) -> None:
    sys.stdout.write(json.dumps(data, indent=2) + "\n")


def cmd_status(args: argparse.Namespace) -> None:
    _print(_request(args.url.rstrip("/") + "/control"))


def cmd_view(args: argparse.Namespace) -> None:
    _print(_request(args.url.rstrip("/") + "/control", "POST", {"mode": args.mode}))


def cmd_hops(args: argparse.Namespace) -> None:
    _print(_request(args.url.rstrip("/") + "/control", "POST", {"hops": args.n}))


def cmd_actions(args: argparse.Namespace) -> None:
    on = args.state in ("on", "true", "1", "yes")
    _print(_request(args.url.rstrip("/") + "/control", "POST", {"show_actions": on}))


def _parse_pair(raw: str) -> tuple[str, str]:
    if "=" not in raw:
        raise SystemExit(json.dumps({"error": f"expected key=value, got {raw!r}"}))
    key, value = raw.split("=", 1)
    key = key.strip()
    value = value.strip()
    if not key or not value:
        raise SystemExit(json.dumps({"error": f"expected key=value, got {raw!r}"}))
    return key, value


def _parse_facelet_pairs(raw: str) -> dict:
    pairs: dict = {}
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        key, value = _parse_pair(part)
        pairs.setdefault(key, []).append(value)
    return pairs


def cmd_filter(args: argparse.Namespace) -> None:
    patch: dict = {}
    if args.all:
        patch["contexts"] = "all"
    elif args.none:
        patch["contexts"] = "none"
    elif args.context:
        patch["contexts"] = [p.strip() for p in args.context.split(",") if p.strip()]

    if args.facelet_all:
        patch["facelet_filters"] = "all"
    elif args.facelet_none:
        patch["facelet_filters"] = "none"
    elif args.facelet:
        patch["facelet_filters"] = _parse_facelet_pairs(args.facelet)

    if not patch:
        raise SystemExit(
            json.dumps(
                {
                    "error": (
                        "filter requires --context C,C | --facelet K=V | "
                        "--all | --none"
                    )
                }
            )
        )
    _print(_request(args.url.rstrip("/") + "/control", "POST", patch))


def cmd_group(args: argparse.Namespace) -> None:
    _print(_request(args.url.rstrip("/") + "/control", "POST", {"group_by": args.key}))


def cmd_facelet_color(args: argparse.Namespace) -> None:
    key, value = _parse_pair(args.pair)
    _print(
        _request(
            args.url.rstrip("/") + "/control",
            "POST",
            {"facelet_colors": {key: {value: args.color}}},
        )
    )


def cmd_facelet_bg(args: argparse.Namespace) -> None:
    if args.none:
        patch: dict = {"facelet_focus": "none"}
    else:
        if not args.pair:
            raise SystemExit(
                json.dumps({"error": "facelet-bg requires key=value or --none"})
            )
        key, value = _parse_pair(args.pair)
        patch = {"facelet_focus": {"key": key, "value": value}}
    _print(_request(args.url.rstrip("/") + "/control", "POST", patch))


def cmd_facelets(args: argparse.Namespace) -> None:
    snap = _request(args.url.rstrip("/") + "/control")
    _print(
        {
            "group_by": snap.get("group_by", "context"),
            "facelets": snap.get("facelets", {}),
            "filters": snap.get("facelet_filters", {}),
            "colors": snap.get("facelet_colors", {}),
            "focus": snap.get("facelet_focus", {}),
        }
    )


def cmd_select(args: argparse.Namespace) -> None:
    if args.action:
        sel = {"kind": "action", "id": args.action}
    elif args.context_id:
        sel = {"kind": "context", "id": args.context_id}
    elif args.id:
        sel = {"kind": "object", "id": args.id}
    else:
        raise SystemExit(
            json.dumps({"error": "select requires an object id, --action ID, or --context NAME"})
        )
    _print(_request(args.url.rstrip("/") + "/control", "POST", {"select": sel}))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="olakit",
        description="Control the live ontology viewer (JSON in, JSON out). Viewer must be running.",
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_URL,
        help=f"Viewer base URL (default: {DEFAULT_URL})",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Current mode, hops, filters, selection")

    p_view = sub.add_parser("view", help="Switch display: map | graph (2D) | galaxy (3D)")
    p_view.add_argument("mode", choices=("map", "graph", "galaxy", "2d", "3d"))

    p_mode = sub.add_parser("mode", help="Alias for view (map | graph | galaxy)")
    p_mode.add_argument("mode", choices=("map", "graph", "galaxy", "2d", "3d"))

    p_hops = sub.add_parser("hops", help="Neighborhood hop depth (1-8)")
    p_hops.add_argument("n", type=int)

    p_act = sub.add_parser("actions", help="Show or hide action labels on 2D/3D edges")
    p_act.add_argument("state", choices=("on", "off"))

    p_f = sub.add_parser("filter", help="Restrict which contexts are drawn")
    p_f.add_argument(
        "--context",
        metavar="LIST",
        help="Comma-separated contexts, e.g. People,Work",
    )
    p_f.add_argument("--all", action="store_true", help="Show every context")
    p_f.add_argument("--none", action="store_true", help="Hide every context")

    p_f.add_argument(
        "--facelet",
        metavar="K=V,K=V",
        help="Filter facelet values, e.g. department=sales,module=crm",
    )
    p_f.add_argument("--facelet-all", action="store_true", help="Show every facelet value")
    p_f.add_argument("--facelet-none", action="store_true", help="Hide every facelet value")

    p_group = sub.add_parser(
        "group", help="Group objects by context or a facelet key in the nav and 2D/3D"
    )
    p_group.add_argument("key", help="'context' or a facelet key, e.g. department")

    p_fc = sub.add_parser("facelet-color", help="Set a facelet value's 2D/3D background color")
    p_fc.add_argument("pair", help="key=value, e.g. department=sales")
    p_fc.add_argument("color", help="Hex color, e.g. #7aa2f7")

    p_fb = sub.add_parser(
        "facelet-bg", help="Tint the 2D/3D background with a facelet value's color"
    )
    p_fb.add_argument("pair", nargs="?", help="key=value, e.g. department=sales")
    p_fb.add_argument("--none", action="store_true", help="Clear the background facelet")

    sub.add_parser("facelets", help="List facelets, filters, colors, and focus")

    p_sel = sub.add_parser("select", help="Focus an object, action, or context")
    p_sel.add_argument("id", nargs="?", help="Object id")
    p_sel.add_argument("--action", help="Action id")
    p_sel.add_argument("--context", dest="context_id", help="Context name")

    args = parser.parse_args(argv)
    if args.cmd == "status":
        cmd_status(args)
    elif args.cmd in ("view", "mode"):
        cmd_view(args)
    elif args.cmd == "hops":
        cmd_hops(args)
    elif args.cmd == "actions":
        cmd_actions(args)
    elif args.cmd == "filter":
        cmd_filter(args)
    elif args.cmd == "group":
        cmd_group(args)
    elif args.cmd == "facelet-color":
        cmd_facelet_color(args)
    elif args.cmd == "facelet-bg":
        cmd_facelet_bg(args)
    elif args.cmd == "facelets":
        cmd_facelets(args)
    elif args.cmd == "select":
        cmd_select(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
