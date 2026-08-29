"""Live neighborhood explorer for ontology.yaml with hot-reload.

- Watches ontology.yaml (mtime poll)
- Serves Map / 2D Graph / 3D Galaxy
- Regenerates docs/ontology.mmd on change (derived view, not the UI)

  olakit view
  olakit view -i examples/todo/ontology.yaml --open

ontology.yaml remains the single model source.
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import re
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlparse

from olakit.mermaid import render_to_path
from olakit.model import (
    context_names,
    default_input,
    default_mermaid_output,
    facelet_map,
    load_ontology,
    shown_path,
)

DEFAULT_PORT = 8765
POLL_INTERVAL_S = 0.4

_lock = threading.Lock()
_generation = 0
_last_error: str | None = None
_payload: dict | None = None
_sse_queues: list = []
_available_contexts: list[str] = []
_available_facelets: dict[str, list[str]] = {}
_control: dict = {
    "mode": "map",
    "hops": 2,
    "show_actions": False,
    "contexts": [],
    "select": {"kind": "object", "id": ""},
    "group_by": "context",
    "facelet_filters": {},
    "facelet_colors": {},
    "facelet_focus": {"key": "", "value": ""},
}


def load_viewer_html() -> bytes:
    return files("olakit.data").joinpath("view.html").read_bytes()


def _snapshot_locked() -> dict:
    return {
        "mode": _control["mode"],
        "hops": _control["hops"],
        "show_actions": _control["show_actions"],
        "contexts": list(_control["contexts"]),
        "select": dict(_control["select"]),
        "group_by": _control["group_by"],
        "facelets": {k: list(v) for k, v in _available_facelets.items()},
        "facelet_filters": {
            k: list(v) for k, v in _control["facelet_filters"].items()
        },
        "facelet_colors": {k: dict(v) for k, v in _control["facelet_colors"].items()},
        "facelet_focus": dict(_control["facelet_focus"]),
    }


def control_snapshot() -> dict:
    with _lock:
        return _snapshot_locked()


def apply_control_patch(patch: dict) -> dict:
    """Merge a partial control update. Unknown keys ignored."""
    if not isinstance(patch, dict):
        raise ValueError("control body must be a JSON object")
    with _lock:
        if "mode" in patch:
            mode = str(patch["mode"]).lower()
            if mode in ("2d", "graph"):
                mode = "graph"
            elif mode in ("3d", "galaxy"):
                mode = "galaxy"
            if mode not in ("map", "graph", "galaxy"):
                raise ValueError("mode must be map | graph | galaxy")
            _control["mode"] = mode
        if "hops" in patch:
            hops = int(patch["hops"])
            if hops < 1 or hops > 8:
                raise ValueError("hops must be 1..8")
            _control["hops"] = hops
        if "show_actions" in patch:
            _control["show_actions"] = bool(patch["show_actions"])
        if "contexts" in patch:
            raw = patch["contexts"]
            if raw == "all" or raw is None:
                _control["contexts"] = list(_available_contexts)
            elif raw == "none" or raw == []:
                _control["contexts"] = []
            elif isinstance(raw, str):
                parts = [p.strip() for p in raw.split(",") if p.strip()]
                _control["contexts"] = parts
            elif isinstance(raw, list):
                _control["contexts"] = [str(x) for x in raw]
            else:
                raise ValueError("contexts must be a list, 'all', or 'none'")
        if "select" in patch and patch["select"]:
            sel = patch["select"]
            if isinstance(sel, str):
                _control["select"] = {"kind": "object", "id": sel}
            elif isinstance(sel, dict) and sel.get("id"):
                kind = sel.get("kind") or "object"
                if kind not in ("object", "action", "context"):
                    raise ValueError("select.kind must be object | action | context")
                _control["select"] = {"kind": kind, "id": str(sel["id"])}
            else:
                raise ValueError("select must be an object id or {kind, id}")
        if "group_by" in patch:
            _apply_group_by(patch["group_by"])
        if "facelet_filters" in patch:
            _apply_facelet_filters(patch["facelet_filters"])
        if "facelet_colors" in patch:
            _apply_facelet_colors(patch["facelet_colors"])
        if "facelet_focus" in patch:
            _apply_facelet_focus(patch["facelet_focus"])
        snap = _snapshot_locked()
    _notify_clients({"ok": True, "control": snap})
    return snap


def _normalize_value_list(raw, available: list[str], what: str) -> list[str]:
    """Resolve 'all' | 'none' | list | comma-string into a list of enabled values."""
    if raw == "all" or raw is None:
        return list(available)
    if raw == "none" or raw == []:
        return []
    if isinstance(raw, str):
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        return [p for p in parts if p in available]
    if isinstance(raw, list):
        return [str(x) for x in raw if str(x) in available]
    raise ValueError(f"{what} must be a list, 'all', or 'none'")


def _apply_group_by(raw) -> None:
    key = str(raw).strip()
    if key == "context":
        _control["group_by"] = "context"
        return
    if key in _available_facelets:
        _control["group_by"] = key
        return
    avail = ", ".join(_available_facelets) or "(none)"
    raise ValueError(f"group_by must be 'context' or a facelet key: {avail}")


def _apply_facelet_filters(raw) -> None:
    if raw == "all":
        for key, values in _available_facelets.items():
            _control["facelet_filters"][key] = list(values)
        return
    if raw == "none":
        for key in _available_facelets:
            _control["facelet_filters"][key] = []
        return
    if not isinstance(raw, dict):
        raise ValueError(
            "facelet_filters must be an object {key: values}, 'all', or 'none'"
        )
    for key, spec in raw.items():
        key = str(key)
        if key not in _available_facelets:
            continue
        _control["facelet_filters"][key] = _normalize_value_list(
            spec, _available_facelets[key], "facelet_filters"
        )


_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _apply_facelet_colors(raw) -> None:
    if not isinstance(raw, dict):
        raise ValueError("facelet_colors must be an object {key: {value: '#rrggbb'}}")
    for key, sub in raw.items():
        key = str(key)
        if key not in _available_facelets:
            continue
        if sub is None or sub == "none":
            _control["facelet_colors"].pop(key, None)
            continue
        if not isinstance(sub, dict):
            raise ValueError("facelet_colors[key] must be an object {value: '#rrggbb'}")
        colors = _control["facelet_colors"].setdefault(key, {})
        for value, color in sub.items():
            value = str(value)
            color = str(color).strip()
            if not _HEX_RE.match(color):
                raise ValueError(f"facelet color must be #rrggbb, got {color!r}")
            if value in _available_facelets[key]:
                colors[value] = color


def _apply_facelet_focus(raw) -> None:
    if raw is None or raw == "" or raw == "none":
        _control["facelet_focus"] = {"key": "", "value": ""}
        return
    if not isinstance(raw, dict):
        raise ValueError("facelet_focus must be {key, value}, 'none', or null")
    key = str(raw.get("key") or "")
    value = str(raw.get("value") or "")
    if key in _available_facelets and value in _available_facelets[key]:
        _control["facelet_focus"] = {"key": key, "value": value}
    elif key or value:
        raise ValueError("facelet_focus key/value not found")


def _notify_clients(payload: dict) -> None:
    import queue

    msg = f"data: {json.dumps(payload)}\n\n"
    with _lock:
        dead = []
        for q in _sse_queues:
            try:
                q.put_nowait(msg)
            except Exception:
                dead.append(q)
        for q in dead:
            _sse_queues.remove(q)


def _public_model(data: dict) -> dict:
    """Strip comment-only header keys; keep the model the explorer needs."""
    return {
        "version": data.get("version", 1),
        "meta": data.get("meta") or {},
        "objects": data.get("objects") or [],
        "links": data.get("links") or [],
        "actions": data.get("actions") or [],
    }


def _sync_control_from_model(model: dict) -> None:
    global _available_contexts, _available_facelets
    names = context_names(model)
    facelets = facelet_map(model)
    ids = [o["id"] for o in model.get("objects") or [] if "id" in o]
    with _lock:
        prev = set(_available_contexts)
        _available_contexts = names
        _available_facelets = facelets
        if not _control["contexts"]:
            _control["contexts"] = list(names)
        else:
            keep = [c for c in _control["contexts"] if c in names]
            for name in names:
                if name not in prev and name not in keep:
                    keep.append(name)
            _control["contexts"] = keep

        # Facelet filters: keep enabled values, enable newly discovered ones.
        prev_filters = {k: set(v) for k, v in _control["facelet_filters"].items()}
        _control["facelet_filters"] = {}
        for key, values in facelets.items():
            was = prev_filters.get(key)
            if was is None:
                _control["facelet_filters"][key] = list(values)
            else:
                keep = [v for v in values if v in was]
                for v in values:
                    if v not in keep:
                        keep.append(v)
                _control["facelet_filters"][key] = keep

        # Drop colors whose key/value no longer exist.
        _control["facelet_colors"] = {
            key: {v: c for v, c in sub.items() if v in facelets.get(key, [])}
            for key, sub in _control["facelet_colors"].items()
            if key in facelets
        }

        # Keep group_by and focus pointing at something real.
        if _control["group_by"] != "context" and _control["group_by"] not in facelets:
            _control["group_by"] = "context"
        fk = _control["facelet_focus"]["key"]
        fv = _control["facelet_focus"]["value"]
        if fk and (fk not in facelets or fv not in facelets.get(fk, [])):
            _control["facelet_focus"] = {"key": "", "value": ""}

        sel = _control["select"]
        if sel.get("kind") == "object" and sel.get("id") not in ids:
            _control["select"] = {
                "kind": "object",
                "id": ids[0] if ids else "",
            }


def render_once(input_path: Path, output_path: Path) -> tuple[bool, str]:
    """Parse YAML, cache JSON, write Mermaid. Returns (ok, message)."""
    global _generation, _last_error, _payload
    try:
        data = load_ontology(input_path)
        model = _public_model(data)
        body = render_to_path(input_path, output_path)
        _sync_control_from_model(model)
        with _lock:
            _generation += 1
            gen = _generation
            _last_error = None
            _payload = model
        _notify_clients(
            {
                "generation": gen,
                "ok": True,
                "objects": len(model["objects"]),
                "lines": len(body.splitlines()),
                "control": control_snapshot(),
            }
        )
        return True, f"ok gen={gen} objects={len(model['objects'])}"
    except SystemExit as e:
        err = str(e) or "render failed"
        with _lock:
            _last_error = err
        _notify_clients({"ok": False, "error": err})
        return False, err
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
        with _lock:
            _last_error = err
        _notify_clients({"ok": False, "error": err})
        return False, err


def watch_loop(input_path: Path, output_path: Path, stop: threading.Event) -> None:
    last_mtime: float | None = None
    while not stop.is_set():
        try:
            mtime = input_path.stat().st_mtime
        except FileNotFoundError:
            time.sleep(POLL_INTERVAL_S)
            continue
        if last_mtime is None or mtime > last_mtime:
            last_mtime = mtime
            ok, msg = render_once(input_path, output_path)
            stamp = time.strftime("%H:%M:%S")
            print(f"[{stamp}] re-render {msg}", flush=True)
        stop.wait(POLL_INTERVAL_S)


def make_handler(input_path: Path, output_path: Path, html: bytes):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args) -> None:
            if args and str(args[0]).startswith("GET /events"):
                return
            super().log_message(fmt, *args)

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self) -> None:  # noqa: N802
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def do_POST(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path != "/control":
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                patch = json.loads(raw.decode("utf-8") or "{}")
                snap = apply_control_patch(patch)
            except (ValueError, json.JSONDecodeError) as e:
                self._send(
                    400,
                    json.dumps({"error": str(e)}).encode(),
                    "application/json; charset=utf-8",
                )
                return
            self._send(
                200,
                json.dumps(snap, indent=2).encode(),
                "application/json; charset=utf-8",
            )

        def do_GET(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                self._send(200, html, "text/html; charset=utf-8")
                return

            if path == "/control":
                body = json.dumps(control_snapshot(), indent=2).encode("utf-8")
                self._send(200, body, "application/json; charset=utf-8")
                return

            if path == "/ontology.json":
                with _lock:
                    payload = _payload
                    err = _last_error
                if payload is None:
                    if err:
                        self._send(
                            500,
                            json.dumps({"error": err}).encode(),
                            "application/json; charset=utf-8",
                        )
                        return
                    render_once(input_path, output_path)
                    with _lock:
                        payload = _payload
                        err = _last_error
                    if payload is None:
                        self._send(
                            500,
                            json.dumps({"error": err or "no model"}).encode(),
                            "application/json; charset=utf-8",
                        )
                        return
                body = json.dumps(payload, indent=2).encode("utf-8")
                self._send(200, body, "application/json; charset=utf-8")
                return

            if path in ("/ontology.mmd", "/docs/ontology.mmd"):
                if not output_path.is_file():
                    render_once(input_path, output_path)
                if not output_path.is_file():
                    self.send_error(404)
                    return
                self._send(200, output_path.read_bytes(), "text/plain; charset=utf-8")
                return

            if path == "/events":
                import queue

                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                q: queue.SimpleQueue = queue.SimpleQueue()
                with _lock:
                    _sse_queues.append(q)
                    gen = _generation
                    err = _last_error
                hello = {
                    "generation": gen,
                    "ok": err is None,
                    "error": err,
                    "hello": True,
                    "control": control_snapshot(),
                }
                try:
                    self.wfile.write(f"data: {json.dumps(hello)}\n\n".encode())
                    self.wfile.flush()
                    while True:
                        try:
                            msg = q.get(timeout=15.0)
                        except queue.Empty:
                            self.wfile.write(b": ping\n\n")
                            self.wfile.flush()
                            continue
                        self.wfile.write(msg.encode("utf-8"))
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass
                finally:
                    with _lock:
                        if q in _sse_queues:
                            _sse_queues.remove(q)
                return

            self.send_error(404)

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="olakit view",
        description="Live ontology neighborhood explorer with hot-reload",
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
        help="Write derived Mermaid here (default: ./docs/ontology.mmd)",
    )
    parser.add_argument(
        "-p",
        "--port",
        type=int,
        default=int(os.environ.get("ONTOLOGY_VIEW_PORT", DEFAULT_PORT)),
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("ONTOLOGY_VIEW_HOST", "127.0.0.1"),
    )
    parser.add_argument(
        "--open",
        action="store_true",
        help="Open the viewer URL in the default browser",
    )
    parser.add_argument(
        "--no-watch",
        action="store_true",
        help="Render once and serve without watching ontology.yaml",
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

    try:
        html = load_viewer_html()
    except (FileNotFoundError, ModuleNotFoundError, OSError) as e:
        print(f"error: viewer HTML not packaged: {e}", file=sys.stderr)
        return 1

    ok, msg = render_once(input_path, output_path)
    if not ok:
        print(f"error: initial render failed: {msg}", file=sys.stderr)
        return 1
    print(f"wrote {shown_path(output_path)} ({msg})", flush=True)

    stop = threading.Event()
    if not args.no_watch:
        t = threading.Thread(
            target=watch_loop,
            args=(input_path, output_path, stop),
            daemon=True,
            name="ontology-watch",
        )
        t.start()

    handler = make_handler(input_path, output_path, html)
    port = args.port
    httpd = None
    for _ in range(100):
        try:
            httpd = ThreadingHTTPServer((args.host, port), handler)
            break
        except OSError as e:
            if e.errno != errno.EADDRINUSE:
                print(f"error: cannot bind {args.host}:{port}: {e}", file=sys.stderr)
                return 1
            port += 1
    if httpd is None:
        print(
            f"error: no free port found starting at {args.port}",
            file=sys.stderr,
        )
        return 1

    if port != args.port:
        print(f"port {args.port} in use — using {port} instead", flush=True)

    url = f"http://{args.host}:{port}/"
    print(f"Olakit explorer: {url}", flush=True)
    src = shown_path(input_path)
    if args.no_watch:
        print(f"Serving (no watch): {src}", flush=True)
    else:
        print(f"Watching: {src} (edit → auto reload)", flush=True)
    print("Ctrl+C to stop.", flush=True)

    if args.open:
        webbrowser.open(url)

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped.", flush=True)
    finally:
        stop.set()
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
