"""OpenAPI 3.0.3 contract parity tests (T134, Constitution Principle IV).

Verifies that live `app.openapi()` stays 100% synchronized with
`specs/001-bodyshift-mvp/contracts/openapi.yaml` (served by Swagger UI on `:8081`):
- Strict OpenAPI `3.0.3` (zero OpenAPI 3.1 / JSON Schema 2020-12 leakage)
- Zero FastAPI default `HTTPValidationError` / `ValidationError` schemas
- Every `$ref` pointer resolves cleanly
- Exact server URL and `cookieAuth` (`bodyshift_session`) security scheme alignment
- 100% of Wave 1A + Wave 1B + Wave 1C MVP endpoints implemented and matching
  contract paths, HTTP methods, response codes, `2xx` media types, parameters, and security
- Exact property & `required` field parity across all shared component schemas
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from bodyshift.main import app

HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete"})

# Endpoints intentionally scheduled for Wave 2 (US-08, US-09) and Wave 3 (US-17).
# Once implemented in Waves 2-3, they automatically enter COMMON_OPS parity verification;
# any Wave 1A/1B/1C endpoint missing from live `app.openapi()` fails immediately.
DEFERRED_WAVE2_WAVE3_OPERATIONS: frozenset[tuple[str, str]] = frozenset(
    {
        # Wave 2: US-08 (Shift templates)
        ("/templates", "get"),
        ("/templates", "post"),
        ("/templates/{template_id}", "delete"),
        ("/templates/{template_id}/apply", "post"),
        # Wave 2: US-09 (Consolidated team absence calendar & vacation review)
        ("/unavailability/calendar", "get"),
        ("/unavailability/{record_id}/review", "post"),
        # Wave 3: US-17 (Shift checklists & handover notes)
        ("/shift-types/{shift_type_id}/checklist-templates", "get"),
        ("/shift-types/{shift_type_id}/checklist-templates", "put"),
        ("/shifts/{shift_id}/checklist", "get"),
        ("/shifts/{shift_id}/checklist", "post"),
        ("/shifts/{shift_id}/handover-notes", "get"),
        ("/shifts/{shift_id}/handover-notes", "post"),
    }
)


def _find_openapi_yaml_path() -> Path:
    """Locate `specs/001-bodyshift-mvp/contracts/openapi.yaml` in Docker or host workspace."""
    candidates = [
        Path("/app/specs/001-bodyshift-mvp/contracts/openapi.yaml"),
        Path(__file__).resolve().parents[3]
        / "specs"
        / "001-bodyshift-mvp"
        / "contracts"
        / "openapi.yaml",
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise AssertionError(
        f"Contract file openapi.yaml not found in any expected location: {candidates}"
    )


def _load_contract_spec() -> dict[str, Any]:
    with _find_openapi_yaml_path().open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    assert isinstance(data, dict)
    return data


def _extract_operations(doc: dict[str, Any]) -> set[tuple[str, str]]:
    ops: set[tuple[str, str]] = set()
    for path, path_item in doc.get("paths", {}).items():
        if not isinstance(path_item, dict):
            continue
        for method in path_item:
            lowered = method.lower()
            if lowered in HTTP_METHODS:
                ops.add((path, lowered))
    return ops


def _resolve_schema_fields(
    schema: dict[str, Any],
    all_schemas: dict[str, Any],
) -> tuple[dict[str, Any], set[str]]:
    """Resolve `properties` and `required` recursively across `$ref` and `allOf`."""
    props: dict[str, Any] = {}
    required: set[str] = set()
    if "$ref" in schema:
        ref_name = str(schema["$ref"]).split("/")[-1]
        return _resolve_schema_fields(all_schemas[ref_name], all_schemas)
    if "allOf" in schema and isinstance(schema["allOf"], list):
        for branch in schema["allOf"]:
            if isinstance(branch, dict):
                branch_props, branch_req = _resolve_schema_fields(branch, all_schemas)
                props.update(branch_props)
                required.update(branch_req)
    if isinstance(schema.get("properties"), dict):
        props.update(schema["properties"])
    if isinstance(schema.get("required"), list):
        required.update(schema["required"])
    return props, required


def _collect_31_violations(node: Any, path: str = "$") -> list[str]:
    """Recursively scan an OpenAPI document for OpenAPI 3.1 / JSON Schema 2020-12 constructs."""
    violations: list[str] = []
    if isinstance(node, list):
        for idx, item in enumerate(node):
            violations.extend(_collect_31_violations(item, f"{path}[{idx}]"))
        return violations
    if not isinstance(node, dict):
        return violations

    if node.get("type") == "null":
        violations.append(f"{path}: forbidden `type: null` (use `nullable: true`)")
    if isinstance(node.get("type"), list):
        violations.append(f"{path}: forbidden OpenAPI 3.1 list `type: {node['type']}`")
    if isinstance(node.get("anyOf"), list) and any(
        isinstance(b, dict) and b == {"type": "null"} for b in node["anyOf"]
    ):
        violations.append(f"{path}: forbidden `anyOf` null branch")
    if "$schema" in node:
        violations.append(f"{path}: forbidden `$schema` keyword")
    if "const" in node:
        violations.append(f"{path}: forbidden `const` keyword (use `enum`)")
    if "prefixItems" in node:
        violations.append(f"{path}: forbidden `prefixItems` keyword")
    for bound_key in ("exclusiveMinimum", "exclusiveMaximum"):
        val = node.get(bound_key)
        if val is not None and not isinstance(val, bool):
            violations.append(
                f"{path}: numeric `{bound_key}: {val}` (OpenAPI 3.0.3 requires boolean)"
            )
    # Inside schema objects, plural `examples` is JSON Schema 2020-12 (OpenAPI 3.0.3 uses `example`)
    if isinstance(node.get("examples"), list):
        violations.append(f"{path}: plural `examples` list inside schema")

    for key, val in node.items():
        violations.extend(_collect_31_violations(val, f"{path}.{key}"))
    return violations


def _collect_broken_refs(
    node: Any,
    root: dict[str, Any],
    path: str = "$",
) -> list[str]:
    broken: list[str] = []
    if isinstance(node, list):
        for idx, item in enumerate(node):
            broken.extend(_collect_broken_refs(item, root, f"{path}[{idx}]"))
        return broken
    if not isinstance(node, dict):
        return broken

    ref = node.get("$ref")
    if isinstance(ref, str):
        if not ref.startswith("#/"):
            broken.append(f"{path}: non-local $ref {ref!r}")
        else:
            target: Any = root
            for segment in ref[2:].split("/"):
                if isinstance(target, dict) and segment in target:
                    target = target[segment]
                else:
                    broken.append(f"{path}: unresolved $ref {ref!r}")
                    break

    for key, val in node.items():
        broken.extend(_collect_broken_refs(val, root, f"{path}.{key}"))
    return broken


def test_openapi_contract_and_live_schema_are_strict_303() -> None:
    spec = _load_contract_spec()
    live = app.openapi()

    assert spec["openapi"] == "3.0.3"
    assert live["openapi"] == "3.0.3"

    # Server gateway alignment
    assert live["servers"][0]["url"] == spec["servers"][0]["url"]
    assert live["servers"][0]["url"] == "http://localhost:8080/api/v1"

    # Cookie-based security scheme alignment
    spec_auth = spec["components"]["securitySchemes"]["cookieAuth"]
    live_auth = live["components"]["securitySchemes"]["cookieAuth"]
    assert live_auth["type"] == spec_auth["type"] == "apiKey"
    assert live_auth["in"] == spec_auth["in"] == "cookie"
    assert live_auth["name"] == spec_auth["name"] == "bodyshift_session"

    # Zero FastAPI built-in validation schemas
    live_schemas = live.get("components", {}).get("schemas", {})
    assert "HTTPValidationError" not in live_schemas
    assert "ValidationError" not in live_schemas

    # Zero OpenAPI 3.1 / JSON Schema 2020-12 constructs
    violations = _collect_31_violations(live)
    assert violations == [], "OpenAPI 3.0.3 violations in live schema:\n" + "\n".join(violations)

    # Every $ref resolves cleanly in both spec and live schema
    assert _collect_broken_refs(live, live) == []
    assert _collect_broken_refs(spec, spec) == []


def test_all_wave1_mvp_paths_and_methods_match_openapi_contract() -> None:
    spec = _load_contract_spec()
    live = app.openapi()

    spec_ops = _extract_operations(spec)
    live_ops = _extract_operations(live)

    # Zero undocumented routes in live app
    undocumented = sorted(live_ops - spec_ops)
    assert undocumented == [], f"Live routes missing from openapi.yaml: {undocumented}"

    # 100% of Wave 1A + 1B + 1C operations must be present in live app
    required_wave1_ops = spec_ops - DEFERRED_WAVE2_WAVE3_OPERATIONS
    missing_wave1 = sorted(required_wave1_ops - live_ops)
    assert missing_wave1 == [], (
        f"Wave 1A/1B/1C contract endpoints missing from live app: {missing_wave1}"
    )


def test_implemented_operations_match_contract_responses_params_and_security() -> None:
    spec = _load_contract_spec()
    live = app.openapi()

    common_ops = sorted(_extract_operations(spec) & _extract_operations(live))
    assert len(common_ops) >= 50

    for path, method in common_ops:
        spec_op = spec["paths"][path][method]
        live_op = live["paths"][path][method]

        # 1. Response status codes
        spec_codes = set(spec_op.get("responses", {}).keys())
        live_codes = set(live_op.get("responses", {}).keys())
        missing_codes = sorted(spec_codes - live_codes)
        assert missing_codes == [], (
            f"{method.upper()} {path}: missing documented response codes {missing_codes} "
            f"(live has {sorted(live_codes)})"
        )

        # 2. 2xx content media types
        for code in sorted(spec_codes):
            if not str(code).startswith("2"):
                continue
            spec_content = spec_op["responses"][code].get("content", {})
            live_content = live_op["responses"][code].get("content", {})
            for media_type in spec_content:
                assert media_type in live_content, (
                    f"{method.upper()} {path} [{code}]: missing media type {media_type!r} "
                    f"(live has {list(live_content.keys())})"
                )

        # 3. Path & query parameter names
        spec_params = {
            (p["in"], p["name"])
            for p in spec_op.get("parameters", [])
            if isinstance(p, dict) and "in" in p and "name" in p
        }
        live_params = {
            (p["in"], p["name"])
            for p in live_op.get("parameters", [])
            if isinstance(p, dict) and "in" in p and "name" in p
        }
        missing_params = sorted(spec_params - live_params)
        assert missing_params == [], (
            f"{method.upper()} {path}: missing contract parameters {missing_params}"
        )

        # 4. Public vs cookieAuth security boundary
        if spec_op.get("security") == []:
            assert live_op.get("security") == [], (
                f"{method.upper()} {path}: public endpoint must declare `security: []`"
            )
        else:
            assert live_op.get("security") != [], (
                f"{method.upper()} {path}: protected endpoint must NOT disable security"
            )


def test_shared_component_schemas_match_contract_fields_and_required() -> None:
    spec = _load_contract_spec()
    live = app.openapi()

    spec_schemas = spec["components"]["schemas"]
    live_schemas = live["components"]["schemas"]

    common_names = sorted(set(spec_schemas) & set(live_schemas))
    assert len(common_names) >= 70

    mismatches: list[str] = []
    for name in common_names:
        spec_props, spec_req = _resolve_schema_fields(spec_schemas[name], spec_schemas)
        live_props, live_req = _resolve_schema_fields(live_schemas[name], live_schemas)

        missing_props = sorted(set(spec_props) - set(live_props))
        extra_props = sorted(set(live_props) - set(spec_props))
        missing_req = sorted(spec_req - live_req)
        extra_req = sorted(live_req - spec_req)
        if missing_props or extra_props or missing_req or extra_req:
            mismatches.append(
                f"{name}: missing_props={missing_props} extra_props={extra_props} "
                f"missing_req={missing_req} extra_req={extra_req}"
            )

    assert mismatches == [], "OpenAPI schema property/required drift:\n" + "\n".join(mismatches)
