"""OpenAPI 3.x JSON parser, schema synthesizer, and local HTTP mock server."""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Pattern, Set, Tuple
from urllib.parse import urlparse

HTTP_METHODS = ("get", "post", "put", "patch", "delete", "head", "options")
_PARAM_RE = re.compile(r"\{([^{}]+)\}")


def resolve_ref(spec: Dict[str, Any], ref: str) -> Any:
    """Resolve an internal JSON Pointer ref like '#/components/schemas/User'."""
    if not ref.startswith("#/"):
        return {}
    node: Any = spec
    for raw_part in ref[2:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return {}
    return node


def synthesize_value(
    schema: Any,
    spec: Dict[str, Any],
    *,
    field_name: str = "",
    seen_refs: Optional[Set[str]] = None,
    depth: int = 0,
) -> Any:
    """Synthesize a realistic JSON value from an OpenAPI 3.x schema object."""
    if not isinstance(schema, dict) or depth > 12:
        return None

    seen = set(seen_refs) if seen_refs else set()

    if "$ref" in schema:
        ref = schema["$ref"]
        if ref in seen:
            return {}
        seen.add(ref)
        target = resolve_ref(spec, ref)
        return synthesize_value(target, spec, field_name=field_name, seen_refs=seen, depth=depth + 1)

    if "example" in schema:
        return schema["example"]
    if "default" in schema:
        return schema["default"]
    if "enum" in schema and isinstance(schema["enum"], list) and schema["enum"]:
        return schema["enum"][0]

    if "allOf" in schema and isinstance(schema["allOf"], list):
        merged: Dict[str, Any] = {}
        for sub in schema["allOf"]:
            val = synthesize_value(sub, spec, field_name=field_name, seen_refs=seen, depth=depth + 1)
            if isinstance(val, dict):
                merged.update(val)
        return merged

    for combiner in ("oneOf", "anyOf"):
        if combiner in schema and isinstance(schema[combiner], list) and schema[combiner]:
            return synthesize_value(
                schema[combiner][0],
                spec,
                field_name=field_name,
                seen_refs=seen,
                depth=depth + 1,
            )

    schema_type = schema.get("type")
    if isinstance(schema_type, list):
        non_null = [t for t in schema_type if t != "null"]
        schema_type = non_null[0] if non_null else "string"

    if not schema_type:
        if "properties" in schema:
            schema_type = "object"
        elif "items" in schema:
            schema_type = "array"
        else:
            schema_type = "string"

    if schema_type == "object":
        props = schema.get("properties")
        if isinstance(props, dict) and props:
            return {
                k: synthesize_value(v, spec, field_name=k, seen_refs=seen, depth=depth + 1)
                for k, v in props.items()
            }
        additional = schema.get("additionalProperties")
        if isinstance(additional, dict):
            return {
                "key": synthesize_value(additional, spec, field_name="key", seen_refs=seen, depth=depth + 1)
            }
        return {}

    if schema_type == "array":
        items = schema.get("items", {})
        return [synthesize_value(items, spec, field_name=field_name, seen_refs=seen, depth=depth + 1)]

    if schema_type == "integer":
        minimum = schema.get("minimum")
        if isinstance(minimum, int):
            return minimum
        return 1 if "id" in field_name.lower() else 42

    if schema_type == "number":
        minimum = schema.get("minimum")
        if isinstance(minimum, (int, float)):
            return float(minimum)
        return 19.99

    if schema_type == "boolean":
        return True

    if schema_type == "null":
        return None

    # string synthesis with format and field-name heuristics
    fmt = str(schema.get("format", "")).lower()
    lower_name = field_name.lower()
    if fmt == "uuid" or lower_name.endswith("uuid"):
        return "00000000-0000-4000-8000-000000000001"
    if fmt == "email" or "email" in lower_name:
        return "user@example.com"
    if fmt == "date-time" or lower_name.endswith("_at") or "timestamp" in lower_name:
        return "2026-01-15T10:30:00Z"
    if fmt == "date":
        return "2026-01-15"
    if fmt in ("uri", "url") or lower_name.endswith("url"):
        return "https://example.com/resource"
    if fmt == "ipv4":
        return "127.0.0.1"
    if lower_name == "id" or lower_name.endswith("_id"):
        return "id_001"
    if "name" in lower_name:
        return "Sample Name"
    if "status" in lower_name:
        return "active"
    return "string"


def _compile_path_template(template: str) -> Tuple[Pattern[str], int]:
    """Compile an OpenAPI path template like '/users/{id}' into a regex + param count."""
    param_count = 0
    parts: List[str] = ["^"]
    pos = 0
    for match in _PARAM_RE.finditer(template):
        parts.append(re.escape(template[pos : match.start()]))
        name = re.sub(r"[^A-Za-z0-9_]", "_", match.group(1))
        parts.append(f"(?P<{name}>[^/]+)")
        param_count += 1
        pos = match.end()
    parts.append(re.escape(template[pos:]))
    parts.append("$")
    return re.compile("".join(parts)), param_count


def _pick_response(responses: Dict[str, Any], spec: Dict[str, Any]) -> Tuple[int, Optional[Any], str]:
    """Choose the best status code, body, and content-type from an OpenAPI responses map."""
    if not isinstance(responses, dict) or not responses:
        return 200, {"ok": True}, "application/json"

    def sort_key(code_str: str) -> Tuple[int, int]:
        if code_str == "200":
            return (0, 200)
        if code_str == "201":
            return (1, 201)
        if code_str.isdigit():
            code_num = int(code_str)
            if 200 <= code_num < 300:
                return (2, code_num)
            return (3, code_num)
        return (4, 999)

    chosen_code_str = sorted(responses.keys(), key=sort_key)[0]
    raw_resp = responses[chosen_code_str]
    if isinstance(raw_resp, dict) and "$ref" in raw_resp:
        raw_resp = resolve_ref(spec, raw_resp["$ref"])

    status_code = int(chosen_code_str) if chosen_code_str.isdigit() else 200
    if status_code == 204 or not isinstance(raw_resp, dict):
        return status_code, None, "application/json"

    content = raw_resp.get("content")
    if not isinstance(content, dict) or not content:
        return status_code, {}, "application/json"

    media_type = "application/json" if "application/json" in content else next(iter(content.keys()))
    media_obj = content[media_type]
    if not isinstance(media_obj, dict):
        return status_code, {}, media_type

    if "example" in media_obj:
        return status_code, media_obj["example"], media_type

    examples = media_obj.get("examples")
    if isinstance(examples, dict) and examples:
        first_example = next(iter(examples.values()))
        if isinstance(first_example, dict) and "$ref" in first_example:
            first_example = resolve_ref(spec, first_example["$ref"])
        if isinstance(first_example, dict) and "value" in first_example:
            return status_code, first_example["value"], media_type

    schema = media_obj.get("schema")
    if isinstance(schema, dict):
        return status_code, synthesize_value(schema, spec), media_type

    return status_code, {}, media_type


@dataclass(frozen=True)
class MockRoute:
    """Single compiled route from an OpenAPI specification."""

    method: str
    path: str
    status_code: int
    content_type: str
    response_body: Any
    summary: str
    pattern: Pattern[str]
    param_count: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "method": self.method,
            "path": self.path,
            "status_code": self.status_code,
            "content_type": self.content_type,
            "summary": self.summary,
        }


class MockRouter:
    """Matches incoming HTTP requests against compiled OpenAPI routes."""

    def __init__(self, spec: Dict[str, Any]) -> None:
        self.spec = spec
        self.title = str(spec.get("info", {}).get("title", "OpenAPI Mock"))
        self.version = str(spec.get("info", {}).get("version", ""))
        self.routes: List[MockRoute] = self._compile_routes(spec)

    def _compile_routes(self, spec: Dict[str, Any]) -> List[MockRoute]:
        paths = spec.get("paths")
        if not isinstance(paths, dict):
            return []

        routes: List[MockRoute] = []
        for path_template, path_item in paths.items():
            if not isinstance(path_item, dict):
                continue
            pattern, param_count = _compile_path_template(path_template)
            for method in HTTP_METHODS:
                operation = path_item.get(method)
                if not isinstance(operation, dict):
                    continue
                status_code, body, content_type = _pick_response(operation.get("responses", {}), spec)
                routes.append(
                    MockRoute(
                        method=method.upper(),
                        path=path_template,
                        status_code=status_code,
                        content_type=content_type,
                        response_body=body,
                        summary=str(operation.get("summary", "")),
                        pattern=pattern,
                        param_count=param_count,
                    )
                )

        # Static routes take precedence over parameterized ones
        routes.sort(key=lambda r: (r.param_count, -len(r.path), r.path, r.method))
        return routes

    def match(self, method: str, raw_path: str) -> Tuple[Optional[MockRoute], List[str]]:
        """Return (matched_route, allowed_methods_for_path)."""
        clean_path = urlparse(raw_path).path or "/"
        upper_method = method.upper()
        allowed: List[str] = []
        for route in self.routes:
            if route.pattern.match(clean_path):
                if route.method == upper_method:
                    return route, []
                if route.method not in allowed:
                    allowed.append(route.method)
        return None, allowed


def load_spec(path: Path) -> Dict[str, Any]:
    """Load and validate an OpenAPI 3.x JSON file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "paths" not in data:
        raise ValueError("Invalid OpenAPI JSON: top-level object must contain 'paths'.")
    return data


def create_server(
    router: MockRouter,
    host: str = "127.0.0.1",
    port: int = 8080,
    log_fn: Optional[Callable[[str], None]] = None,
) -> ThreadingHTTPServer:
    """Create a ThreadingHTTPServer serving the compiled MockRouter."""
    logger = log_fn or (lambda msg: print(msg, file=sys.stderr, flush=True))

    class OpenAPIMockHandler(BaseHTTPRequestHandler):
        def _handle(self) -> None:
            # Drain request body if present so keep-alive/clients stay clean
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length > 0:
                self.rfile.read(length)

            route, allowed = router.match(self.command, self.path)
            if route is not None:
                status = route.status_code
                content_type = route.content_type
                body_bytes = b""
                if route.response_body is not None and self.command != "HEAD":
                    if "json" in content_type:
                        body_bytes = json.dumps(route.response_body, indent=2).encode("utf-8")
                    else:
                        body_bytes = str(route.response_body).encode("utf-8")
                logger(f"{self.command} {self.path} -> {status} ({route.path})")
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body_bytes)))
                self.end_headers()
                if body_bytes:
                    self.wfile.write(body_bytes)
                return

            if allowed:
                payload = json.dumps({"error": "Method Not Allowed", "allowed": allowed}).encode("utf-8")
                logger(f"{self.command} {self.path} -> 405")
                self.send_response(405)
                self.send_header("Allow", ", ".join(allowed))
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(payload)
                return

            payload = json.dumps({"error": "Not Found", "path": self.path}).encode("utf-8")
            logger(f"{self.command} {self.path} -> 404")
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(payload)

        def do_GET(self) -> None:  # noqa: N802
            self._handle()

        def do_POST(self) -> None:  # noqa: N802
            self._handle()

        def do_PUT(self) -> None:  # noqa: N802
            self._handle()

        def do_PATCH(self) -> None:  # noqa: N802
            self._handle()

        def do_DELETE(self) -> None:  # noqa: N802
            self._handle()

        def do_HEAD(self) -> None:  # noqa: N802
            self._handle()

        def do_OPTIONS(self) -> None:  # noqa: N802
            self._handle()

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return  # Handled by our structured logger

    return ThreadingHTTPServer((host, port), OpenAPIMockHandler)
