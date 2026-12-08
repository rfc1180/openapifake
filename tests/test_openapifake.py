"""Unit tests for openapifake."""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from openapifake.cli import main
from openapifake.core import MockRouter, create_server, synthesize_value

SAMPLE_SPEC = {
    "openapi": "3.0.3",
    "info": {"title": "Demo API", "version": "1.0.0"},
    "components": {
        "schemas": {
            "User": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "email": {"type": "string", "format": "email"},
                    "role": {"type": "string", "enum": ["admin", "member"]},
                    "active": {"type": "boolean"},
                },
            },
            "Node": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "parent": {"$ref": "#/components/schemas/Node"},
                },
            },
        }
    },
    "paths": {
        "/users": {
            "get": {
                "summary": "List users",
                "responses": {
                    "200": {
                        "description": "OK",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "array",
                                    "items": {"$ref": "#/components/schemas/User"},
                                }
                            }
                        },
                    }
                },
            },
            "post": {
                "summary": "Create user",
                "responses": {
                    "201": {
                        "description": "Created",
                        "content": {
                            "application/json": {
                                "example": {"id": 99, "email": "new@example.com"},
                            }
                        },
                    }
                },
            },
        },
        "/users/{id}": {
            "get": {
                "summary": "Get user by id",
                "responses": {
                    "200": {
                        "description": "OK",
                        "content": {
                            "application/json": {
                                "examples": {
                                    "default": {"value": {"id": 7, "email": "seven@example.com"}}
                                }
                            }
                        },
                    }
                },
            }
        },
    },
}


class TestOpenAPIFake(unittest.TestCase):
    def test_synthesize_ref_and_cycle_guard(self) -> None:
        user = synthesize_value({"$ref": "#/components/schemas/User"}, SAMPLE_SPEC)
        self.assertEqual(user["email"], "user@example.com")
        self.assertEqual(user["role"], "admin")
        self.assertIs(user["active"], True)

        node = synthesize_value({"$ref": "#/components/schemas/Node"}, SAMPLE_SPEC)
        self.assertEqual(node["label"], "string")
        self.assertEqual(node["parent"], {})

    def test_route_matching_templates_and_methods(self) -> None:
        router = MockRouter(SAMPLE_SPEC)
        route, allowed = router.match("GET", "/users/42?expand=true")
        self.assertIsNotNone(route)
        assert route is not None
        self.assertEqual(route.path, "/users/{id}")
        self.assertEqual(route.status_code, 200)
        self.assertEqual(route.response_body["id"], 7)

        missing, allowed_methods = router.match("DELETE", "/users/42")
        self.assertIsNone(missing)
        self.assertEqual(allowed_methods, ["GET"])

    def test_live_http_server_responses_and_errors(self) -> None:
        router = MockRouter(SAMPLE_SPEC)
        logs = []
        server = create_server(router, host="127.0.0.1", port=0, log_fn=logs.append)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urlopen(f"http://127.0.0.1:{port}/users") as resp:
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertIsInstance(data, list)
                self.assertEqual(data[0]["email"], "user@example.com")

            req = Request(
                f"http://127.0.0.1:{port}/users",
                data=b'{"email":"a@b.c"}',
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(req) as resp:
                self.assertEqual(resp.status, 201)
                self.assertEqual(json.loads(resp.read().decode("utf-8"))["id"], 99)

            with self.assertRaises(HTTPError) as ctx_405:
                urlopen(Request(f"http://127.0.0.1:{port}/users/123", method="DELETE"))
            self.assertEqual(ctx_405.exception.code, 405)

            with self.assertRaises(HTTPError) as ctx_404:
                urlopen(f"http://127.0.0.1:{port}/nonexistent")
            self.assertEqual(ctx_404.exception.code, 404)
            self.assertGreaterEqual(len(logs), 4)
        finally:
            server.shutdown()
            server.server_close()

    def test_cli_dry_run_and_json_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            spec_path = Path(tmp) / "openapi.json"
            spec_path.write_text(json.dumps(SAMPLE_SPEC), encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main([str(spec_path), "--dry-run", "--json"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["title"], "Demo API")
            self.assertEqual(len(payload["routes"]), 3)


if __name__ == "__main__":
    unittest.main()
