"""openapifake: Zero-dependency OpenAPI 3.x JSON mock server."""

from .core import MockRouter, MockRoute, create_server, load_spec, synthesize_value

__all__ = [
    "MockRoute",
    "MockRouter",
    "create_server",
    "load_spec",
    "synthesize_value",
]
__version__ = "0.1.0"
