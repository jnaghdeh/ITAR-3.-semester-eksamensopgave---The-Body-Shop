"""Genuine OpenAPI 3.0.3 schema generator & normalizer for FastAPI + Pydantic v2.

Layer 1 (presentation) ONLY: converts Pydantic v2's JSON Schema 2020-12 output
into strict OpenAPI 3.0.3 (eliminating `type: null`, `anyOf[..., null]`, plural
schema `examples`, numeric `exclusiveMinimum`/`exclusiveMaximum`, and aligning
`servers`, `paths`, and `components.securitySchemes.cookieAuth` with
`specs/001-bodyshift-mvp/contracts/openapi.yaml`).
"""

from __future__ import annotations

import copy
from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

from bodyshift.config import DEFAULT_SESSION_COOKIE_NAME


def _is_null_schema(item: Any) -> bool:
    return isinstance(item, dict) and item == {"type": "null"}


def _convert_schema_node(node: Any) -> Any:
    """Recursively convert a JSON Schema 2020-12 node into strict OpenAPI 3.0.3."""
    if isinstance(node, list):
        return [_convert_schema_node(item) for item in node]
    if not isinstance(node, dict):
        return node

    out: dict[str, Any] = {k: _convert_schema_node(v) for k, v in node.items()}

    # Strip non-nullable marker used by partial-update DTOs
    non_nullable_hint = bool(out.pop("x-non-nullable", False))

    # Convert JSON Schema 2020-12 `anyOf: [T, {type: null}]` -> OpenAPI 3.0.3 `nullable: true`
    if isinstance(out.get("anyOf"), list):
        branches = out["anyOf"]
        has_null = any(_is_null_schema(b) for b in branches)
        non_null = [b for b in branches if not _is_null_schema(b)]
        if has_null and non_null:
            out.pop("anyOf")
            if len(non_null) == 1 and isinstance(non_null[0], dict):
                target = non_null[0]
                if "$ref" in target:
                    if not non_nullable_hint:
                        out["allOf"] = [target]
                        out["nullable"] = True
                    else:
                        out.clear()
                        out.update(target)
                else:
                    for key, val in target.items():
                        out.setdefault(key, val)
                    if not non_nullable_hint:
                        out["nullable"] = True
            else:
                out["anyOf"] = non_null
                if not non_nullable_hint:
                    out["nullable"] = True

    # Convert OpenAPI 3.1 type array `["string", "null"]` -> `"type": "string", "nullable": true`
    if isinstance(out.get("type"), list):
        types = [t for t in out["type"] if t != "null"]
        had_null = "null" in out["type"]
        if len(types) == 1:
            out["type"] = types[0]
        elif types:
            out.pop("type")
            out["anyOf"] = [{"type": t} for t in types]
        if had_null and not non_nullable_hint:
            out["nullable"] = True

    # Convert Schema Object `examples: [...]` (list) -> singular `example`
    if isinstance(out.get("examples"), list):
        examples_list = out.pop("examples")
        if examples_list and "example" not in out:
            out["example"] = examples_list[0]

    # Convert numeric exclusiveMinimum/exclusiveMaximum -> OpenAPI 3.0.3 boolean form
    exc_min = out.get("exclusiveMinimum")
    if isinstance(exc_min, (int, float)) and not isinstance(exc_min, bool):
        out["minimum"] = exc_min
        out["exclusiveMinimum"] = True

    exc_max = out.get("exclusiveMaximum")
    if isinstance(exc_max, (int, float)) and not isinstance(exc_max, bool):
        out["maximum"] = exc_max
        out["exclusiveMaximum"] = True

    # Convert JSON Schema 2020-12 `const` -> `enum: [val]`
    if "const" in out:
        const_val = out.pop("const")
        out["enum"] = [const_val]

    # Convert `prefixItems` -> `items` if present
    if "prefixItems" in out and "items" not in out:
        prefix_items = out.pop("prefixItems")
        if isinstance(prefix_items, list) and prefix_items:
            out["items"] = prefix_items[0]

    out.pop("$schema", None)
    return out


def build_openapi_303_schema(
    app: FastAPI,
    *,
    api_prefix: str = "/api/v1",
    server_url: str = "http://localhost:8080/api/v1",
    cookie_name: str = DEFAULT_SESSION_COOKIE_NAME,
) -> dict[str, Any]:
    """Generate a strict OpenAPI 3.0.3 document aligned with contracts/openapi.yaml."""
    raw = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
        openapi_version="3.0.3",
    )
    doc = copy.deepcopy(raw)
    doc["openapi"] = "3.0.3"
    doc["servers"] = [
        {
            "url": server_url,
            "description": "Local Docker Compose gateway (Nginx reverse proxy)",
        }
    ]
    doc["security"] = [{"cookieAuth": []}]

    # Normalize `/api/v1/...` route keys to match `servers[0].url` + `contracts/openapi.yaml`
    normalized_paths: dict[str, Any] = {}
    for path_key, path_item in doc.get("paths", {}).items():
        short_key = (
            path_key.removeprefix(api_prefix)
            if path_key.startswith(f"{api_prefix}/")
            else path_key
        )
        normalized_paths[short_key] = _convert_schema_node(path_item)
    doc["paths"] = normalized_paths

    components = doc.setdefault("components", {})
    if "schemas" in components:
        components["schemas"] = {
            name: _convert_schema_node(schema)
            for name, schema in components["schemas"].items()
        }
    components.setdefault("securitySchemes", {})["cookieAuth"] = {
        "type": "apiKey",
        "in": "cookie",
        "name": cookie_name,
        "description": (
            "Opaque 256-bit server-side session token stored hashed in PostgreSQL (`sessions`), "
            "set with `HttpOnly; SameSite=Lax` (`Secure` enabled under HTTPS)."
        ),
    }
    return doc
