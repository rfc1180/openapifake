"""CLI entrypoint for openapifake."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__
from .core import MockRouter, create_server, load_spec


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="openapifake",
        description="Start an instant local HTTP mock server from any OpenAPI 3.x JSON spec.",
    )
    parser.add_argument("spec", type=Path, help="Path to OpenAPI 3.x JSON specification")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Bind port (default: 8080)")
    parser.add_argument(
        "--list-routes",
        "--dry-run",
        action="store_true",
        dest="list_routes",
        help="Print compiled routes and exit without starting the HTTP server",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output route table as JSON (used with --list-routes / --dry-run)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def format_routes(router: MockRouter) -> str:
    header = f"openapifake: {router.title}" + (f" ({router.version})" if router.version else "")
    lines = [header, f"Routes ({len(router.routes)}):"]
    for route in router.routes:
        summary = f"  # {route.summary}" if route.summary else ""
        lines.append(f"  {route.method:<7} {route.path:<32} -> {route.status_code}{summary}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.spec.is_file():
        print(f"openapifake: spec file not found: {args.spec}", file=sys.stderr)
        return 2

    try:
        spec = load_spec(args.spec)
    except (ValueError, json.JSONDecodeError) as exc:
        print(f"openapifake: failed to load spec: {exc}", file=sys.stderr)
        return 2

    router = MockRouter(spec)

    if args.list_routes:
        if args.as_json:
            print(
                json.dumps(
                    {
                        "title": router.title,
                        "version": router.version,
                        "routes": [r.to_dict() for r in router.routes],
                    },
                    indent=2,
                )
            )
        else:
            print(format_routes(router))
        return 0

    server = create_server(router, host=args.host, port=args.port)
    bound_host, bound_port = server.server_address[:2]
    print(f"openapifake serving {router.title} ({len(router.routes)} routes) on http://{bound_host}:{bound_port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
