# openapifake

[![CI](https://github.com/rfc1180/openapifake/actions/workflows/ci.yml/badge.svg)](https://github.com/rfc1180/openapifake/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Zero-dependency instant local HTTP mock server from any **OpenAPI 3.x JSON** specification.

## Why

Frontend and integration work often stalls waiting on a backend endpoint, while heavyweight mock tools require Node/Docker stacks or manual stub files. `openapifake` reads your OpenAPI 3.x JSON spec, synthesizes realistic JSON payloads from `example`, `examples`, or `schema` (including `$ref`, `allOf`, `oneOf`, formats, and enums), and serves every route locally using only Python's standard library.

## Install

```bash
# Try instantly without installing (requires uv)
uvx --from git+https://github.com/rfc1180/openapifake.git openapifake --help

# Or install permanently
pip install git+https://github.com/rfc1180/openapifake.git@v0.1.0
```

Zero runtime dependencies. Requires Python 3.9+.

## Usage

```bash
# Start a mock server on http://127.0.0.1:8080
openapifake openapi.json

# Bind to a custom host and port
openapifake openapi.json --host 0.0.0.0 --port 9000

# Inspect compiled routes without starting the server
openapifake openapi.json --list-routes

# Machine-readable route list (dry run)
openapifake openapi.json --dry-run --json
```

## Options

| Flag | Description |
| --- | --- |
| `spec` | Path to OpenAPI 3.x JSON file |
| `--host HOST` | Host interface to bind (default: `127.0.0.1`) |
| `--port PORT` | Port to listen on (default: `8080`) |
| `--list-routes`, `--dry-run` | Print compiled routes and exit without starting the server |
| `--json` | Emit route table as JSON (with `--list-routes` / `--dry-run`) |
| `--version` | Print installed version |

## Related

- [hookbox](https://github.com/rfc1180/hookbox) — local webhook catcher, inspector & replayer
- [httpprobe](https://github.com/rfc1180/httpprobe) — concurrent HTTP/API latency profiler & CI SLA gate

## License

MIT
