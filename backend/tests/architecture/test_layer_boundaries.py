"""AST 3-layer architecture boundary verifier for BodyShift backend (T020).

Enforces Constitution Principle III (`presentation -> business -> data` strictly
downward without layer skipping):
- Layer 1 (`bodyshift.presentation`): MUST NOT import `bodyshift.data`, `bodyshift.main`,
  `psycopg`, `psycopg_pool`, or `pywebpush`.
- Layer 2 (`bodyshift.business`): MUST NOT import `bodyshift.presentation`,
  `bodyshift.main`, `fastapi`, `starlette`, `pydantic`, `uvicorn`, `psycopg`,
  `psycopg_pool`, `pywebpush`, `requests`, `httpx`, or `urllib.request`.
- Layer 3 (`bodyshift.data`): MUST NOT import `bodyshift.business`,
  `bodyshift.presentation`, `bodyshift.main`, `fastapi`, or `starlette`.
- Shared configuration (`bodyshift.config`): MUST NOT import any layer package,
  web framework, or database driver.
- Composition root (`bodyshift.main`): the ONLY module permitted to wire all three
  layers (`presentation`, `business`, `data`) together.
"""

from __future__ import annotations

import ast
import importlib.util
from dataclasses import dataclass
from pathlib import Path

import pytest

SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "bodyshift"

ALLOWED_ROOT_FILES = frozenset({"__init__.py", "config.py", "main.py"})
ALLOWED_LAYER_DIRS = frozenset({"presentation", "business", "data"})

FORBIDDEN_IMPORTS_BY_LAYER: dict[str, tuple[str, ...]] = {
    "presentation": (
        "bodyshift.data",
        "bodyshift.main",
        "psycopg",
        "psycopg_pool",
        "pywebpush",
    ),
    "business": (
        "bodyshift.presentation",
        "bodyshift.main",
        "fastapi",
        "starlette",
        "pydantic",
        "uvicorn",
        "psycopg",
        "psycopg_pool",
        "pywebpush",
        "requests",
        "httpx",
        "urllib.request",
    ),
    "data": (
        "bodyshift.business",
        "bodyshift.presentation",
        "bodyshift.main",
        "fastapi",
        "starlette",
    ),
    "config": (
        "bodyshift.presentation",
        "bodyshift.business",
        "bodyshift.data",
        "bodyshift.main",
        "fastapi",
        "starlette",
        "psycopg",
        "psycopg_pool",
        "pywebpush",
        "requests",
        "httpx",
        "urllib.request",
    ),
    "root_init": (
        "bodyshift.presentation",
        "bodyshift.business",
        "bodyshift.data",
        "bodyshift.main",
        "fastapi",
        "starlette",
        "psycopg",
        "psycopg_pool",
        "pywebpush",
        "requests",
        "httpx",
        "urllib.request",
    ),
}


@dataclass(frozen=True, slots=True)
class ImportRef:
    """Resolved import target extracted from a Python AST."""

    target: str
    lineno: int


def resolve_module_name(file_path: Path, src_root: Path = SRC_ROOT) -> tuple[str, bool]:
    """Return `(dotted_module_name, is_package)` for a source file under `bodyshift/`."""
    rel = file_path.relative_to(src_root)
    parts = list(rel.parts)
    if parts[-1] == "__init__.py":
        pkg_parts = ["bodyshift", *parts[:-1]]
        return ".".join(pkg_parts), True
    mod_parts = ["bodyshift", *parts[:-1], rel.stem]
    return ".".join(mod_parts), False


def classify_layer(module_name: str) -> str:
    """Map a dotted `bodyshift.*` module name to its architectural layer."""
    if module_name == "bodyshift":
        return "root_init"
    if module_name == "bodyshift.config":
        return "config"
    if module_name == "bodyshift.main":
        return "main"
    parts = module_name.split(".")
    if len(parts) >= 2 and parts[1] in ALLOWED_LAYER_DIRS:
        return parts[1]
    return "unknown"


def _resolve_relative_base(module_name: str, is_package: bool, level: int) -> str:
    """Resolve the package prefix for a relative import (`from ..foo import bar`)."""
    package_parts = module_name.split(".") if is_package else module_name.split(".")[:-1]
    ascend = level - 1
    if ascend > len(package_parts):
        return ""
    if ascend == 0:
        return ".".join(package_parts)
    return ".".join(package_parts[:-ascend])


def _str_literal(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        stripped = node.value.strip()
        return stripped if stripped else None
    return None


def _kwarg_node(node: ast.Call, keyword_name: str) -> ast.AST | None:
    for kw in node.keywords:
        if kw.arg == keyword_name:
            return kw.value
    return None


def _extract_dynamic_import_targets(node: ast.Call) -> list[str]:
    """Extract literal module targets from `__import__(...)` and `import_module(...)`.

    Supports positional and keyword arguments (`name=...`, `package=...`) as well as
    relative dynamic imports resolved against `package`.
    """
    func = node.func
    is_dunder_import = isinstance(func, ast.Name) and func.id == "__import__"
    is_import_module = (
        isinstance(func, ast.Attribute) and func.attr == "import_module"
    ) or (isinstance(func, ast.Name) and func.id == "import_module")
    if not (is_dunder_import or is_import_module):
        return []

    name_node = node.args[0] if len(node.args) >= 1 else _kwarg_node(node, "name")
    name_val = _str_literal(name_node)

    targets: list[str] = []

    if is_dunder_import:
        if name_val:
            targets.append(name_val)
        return targets

    package_node = node.args[1] if len(node.args) >= 2 else _kwarg_node(node, "package")
    package_val = _str_literal(package_node)

    if package_val:
        targets.append(package_val)

    if name_val:
        if name_val.startswith("."):
            if package_val:
                try:
                    resolved = importlib.util.resolve_name(name_val, package_val)
                except ValueError:
                    resolved = ""
                if resolved:
                    targets.append(resolved)
        else:
            targets.append(name_val)

    return targets


def extract_imports(source: str, module_name: str, *, is_package: bool = False) -> list[ImportRef]:
    """Parse Python source with `ast` and return all static and literal dynamic imports."""
    tree = ast.parse(source, filename=module_name)
    refs: list[ImportRef] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                refs.append(ImportRef(target=alias.name, lineno=node.lineno))

        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                base = _resolve_relative_base(module_name, is_package, node.level)
                if node.module:
                    resolved_module = f"{base}.{node.module}" if base else node.module
                else:
                    resolved_module = base
            else:
                resolved_module = node.module or ""

            if resolved_module:
                refs.append(ImportRef(target=resolved_module, lineno=node.lineno))

            for alias in node.names:
                if alias.name == "*":
                    continue
                if resolved_module:
                    refs.append(
                        ImportRef(
                            target=f"{resolved_module}.{alias.name}",
                            lineno=node.lineno,
                        )
                    )
                else:
                    refs.append(ImportRef(target=alias.name, lineno=node.lineno))

        elif isinstance(node, ast.Call):
            for dynamic_target in _extract_dynamic_import_targets(node):
                refs.append(ImportRef(target=dynamic_target, lineno=node.lineno))

    return refs


def _matches_prefix(target: str, forbidden_prefix: str) -> bool:
    return target == forbidden_prefix or target.startswith(f"{forbidden_prefix}.")


def check_module_boundaries(
    module_name: str,
    source: str,
    *,
    is_package: bool = False,
) -> list[str]:
    """Return a list of human-readable 3-layer boundary violations for a module."""
    layer = classify_layer(module_name)
    if layer == "main":
        return []
    if layer == "unknown":
        return [f"{module_name}: module is not assigned to presentation, business, or data"]

    forbidden_prefixes = FORBIDDEN_IMPORTS_BY_LAYER[layer]
    violations: list[str] = []
    seen: set[tuple[int, str, str]] = set()

    for ref in extract_imports(source, module_name, is_package=is_package):
        for prefix in forbidden_prefixes:
            if _matches_prefix(ref.target, prefix):
                key = (ref.lineno, ref.target, prefix)
                if key not in seen:
                    seen.add(key)
                    violations.append(
                        f"{module_name}:{ref.lineno} [{layer}] forbids importing "
                        f"'{ref.target}' (banned prefix '{prefix}')"
                    )
    return violations


def iter_backend_python_files(src_root: Path = SRC_ROOT) -> list[Path]:
    """Return all Python source files under `backend/src/bodyshift` in deterministic order."""
    return sorted(
        p for p in src_root.rglob("*.py") if "__pycache__" not in p.parts
    )


def _check_layer_directory(layer_name: str) -> list[str]:
    layer_dir = SRC_ROOT / layer_name
    assert layer_dir.is_dir(), f"Expected layer directory to exist: {layer_dir}"
    violations: list[str] = []
    for py_file in sorted(layer_dir.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        module_name, is_package = resolve_module_name(py_file)
        source = py_file.read_text(encoding="utf-8")
        violations.extend(
            check_module_boundaries(module_name, source, is_package=is_package)
        )
    return violations


def test_all_backend_modules_belong_to_defined_layers() -> None:
    """Every module under `backend/src/bodyshift/` belongs to exactly one layer or root file."""
    assert SRC_ROOT.is_dir(), f"Missing backend source root: {SRC_ROOT}"
    unexpected: list[str] = []

    for entry in sorted(SRC_ROOT.iterdir()):
        if entry.name == "__pycache__":
            continue
        if entry.is_dir():
            if entry.name not in ALLOWED_LAYER_DIRS:
                unexpected.append(f"Unexpected package directory: {entry.name}/")
        elif entry.suffix == ".py" and entry.name not in ALLOWED_ROOT_FILES:
            unexpected.append(f"Unexpected root module: {entry.name}")

    assert not unexpected, "Unassigned backend modules found:\n" + "\n".join(unexpected)

    for layer_dir in sorted(ALLOWED_LAYER_DIRS):
        assert (SRC_ROOT / layer_dir).is_dir(), f"Missing mandatory layer package: {layer_dir}/"


def test_presentation_layer_never_imports_data_or_db_drivers() -> None:
    """Layer 1 (presentation) may only call Layer 2 (business), never Layer 3 (data) or psycopg."""
    violations = _check_layer_directory("presentation")
    assert not violations, "Presentation layer boundary violations:\n" + "\n".join(violations)


def test_business_layer_never_imports_presentation_fastapi_or_psycopg() -> None:
    """Layer 2 (business) must stay free of presentation, HTTP/network I/O, Pydantic, and DB."""
    violations = _check_layer_directory("business")
    assert not violations, "Business layer boundary violations:\n" + "\n".join(violations)

    for net_pkg in ("pywebpush", "requests", "httpx", "urllib.request"):
        synthetic = check_module_boundaries(
            "bodyshift.business.services.bad",
            f"import {net_pkg}\n",
            is_package=False,
        )
        assert synthetic and any(net_pkg in item for item in synthetic)


def test_data_layer_has_zero_upward_or_http_imports() -> None:
    """Layer 3 (data) must never import business, presentation, FastAPI, or Starlette."""
    violations = _check_layer_directory("data")
    assert not violations, "Data layer boundary violations:\n" + "\n".join(violations)


def test_config_and_root_init_are_layer_independent() -> None:
    """`config.py` and `bodyshift/__init__.py` must not depend on any architectural layer."""
    violations: list[str] = []
    for filename in ("__init__.py", "config.py"):
        file_path = SRC_ROOT / filename
        assert file_path.is_file(), f"Missing required root file: {file_path}"
        module_name, is_package = resolve_module_name(file_path)
        violations.extend(
            check_module_boundaries(
                module_name,
                file_path.read_text(encoding="utf-8"),
                is_package=is_package,
            )
        )
    assert not violations, "Root module boundary violations:\n" + "\n".join(violations)


def test_only_main_is_composition_root() -> None:
    """Only `bodyshift.main` wires presentation, business, and data together."""
    main_file = SRC_ROOT / "main.py"
    assert main_file.is_file(), "Missing composition root: backend/src/bodyshift/main.py"
    main_refs = {
        ref.target
        for ref in extract_imports(
            main_file.read_text(encoding="utf-8"),
            "bodyshift.main",
            is_package=False,
        )
    }
    assert any(_matches_prefix(t, "bodyshift.presentation") for t in main_refs)
    assert any(_matches_prefix(t, "bodyshift.business") for t in main_refs)
    assert any(_matches_prefix(t, "bodyshift.data") for t in main_refs)

    all_violations: list[str] = []
    for py_file in iter_backend_python_files():
        module_name, is_package = resolve_module_name(py_file)
        if module_name == "bodyshift.main":
            continue
        all_violations.extend(
            check_module_boundaries(
                module_name,
                py_file.read_text(encoding="utf-8"),
                is_package=is_package,
            )
        )
    assert not all_violations, "3-layer architecture violations detected:\n" + "\n".join(
        all_violations
    )


@pytest.mark.parametrize(
    ("module_name", "is_package", "source", "expected_prefix"),
    [
        (
            "bodyshift.presentation.api.routes.bad",
            False,
            "from bodyshift.data.db import create_pool\n",
            "bodyshift.data",
        ),
        (
            "bodyshift.presentation.api.routes.bad",
            False,
            "from bodyshift import data as data_layer\n",
            "bodyshift.data",
        ),
        (
            "bodyshift.presentation.api.routes.bad",
            False,
            "import bodyshift.data as data_layer\n",
            "bodyshift.data",
        ),
        (
            "bodyshift.presentation.deps",
            False,
            "from ..data import db\n",
            "bodyshift.data",
        ),
        (
            "bodyshift.presentation",
            True,
            "from ..data import db\n",
            "bodyshift.data",
        ),
        (
            "bodyshift.presentation.deps",
            False,
            "import psycopg\n",
            "psycopg",
        ),
        (
            "bodyshift.presentation.api.routes.bad",
            False,
            "import importlib\nimportlib.import_module('bodyshift.data.uow')\n",
            "bodyshift.data",
        ),
        (
            "bodyshift.presentation.api.routes.bad",
            False,
            "import importlib\nimportlib.import_module(name='bodyshift.data.db')\n",
            "bodyshift.data",
        ),
        (
            "bodyshift.presentation.api.routes.bad",
            False,
            "import importlib\nimportlib.import_module('.db', package='bodyshift.data')\n",
            "bodyshift.data",
        ),
        (
            "bodyshift.presentation.api.routes.bad",
            False,
            (
                "import importlib\n"
                "importlib.import_module('..data.db', package='bodyshift.presentation')\n"
            ),
            "bodyshift.data",
        ),
        (
            "bodyshift.presentation.api.routes.bad",
            False,
            (
                "import importlib\n"
                "importlib.import_module('...data.db', package='bodyshift.presentation.api')\n"
            ),
            "bodyshift.data",
        ),
        (
            "bodyshift.presentation.api.routes.bad",
            False,
            "__import__(name='bodyshift.data.uow')\n",
            "bodyshift.data",
        ),
        (
            "bodyshift.business.services.bad",
            False,
            "from fastapi import HTTPException\n",
            "fastapi",
        ),
        (
            "bodyshift.business.services.bad",
            False,
            "from starlette.responses import JSONResponse\n",
            "starlette",
        ),
        (
            "bodyshift.business.services.bad",
            False,
            "from pydantic import BaseModel\n",
            "pydantic",
        ),
        (
            "bodyshift.business.services.bad",
            False,
            "import uvicorn\n",
            "uvicorn",
        ),
        (
            "bodyshift.business.services.bad",
            False,
            "import psycopg_pool\n",
            "psycopg_pool",
        ),
        (
            "bodyshift.business.services.bad",
            False,
            "from bodyshift.presentation.schemas.common import RoleEnum\n",
            "bodyshift.presentation",
        ),
        (
            "bodyshift.business.rules.bad",
            False,
            "from ...presentation import deps\n",
            "bodyshift.presentation",
        ),
        (
            "bodyshift.business.services.bad",
            False,
            (
                "from typing import TYPE_CHECKING\n"
                "if TYPE_CHECKING:\n"
                "    from bodyshift.presentation.ws.manager import ConnectionManager\n"
            ),
            "bodyshift.presentation",
        ),
        (
            "bodyshift.data.repositories.bad",
            False,
            "from bodyshift.business.models import AuthenticatedUser\n",
            "bodyshift.business",
        ),
        (
            "bodyshift.data.repositories.bad",
            False,
            "from bodyshift.presentation.errors import register_exception_handlers\n",
            "bodyshift.presentation",
        ),
        (
            "bodyshift.data.db",
            False,
            "from fastapi import FastAPI\n",
            "fastapi",
        ),
        (
            "bodyshift.data.repositories.bad",
            False,
            "from ...business import exceptions\n",
            "bodyshift.business",
        ),
    ],
)
def test_ast_verifier_detects_synthetic_layer_violations(
    module_name: str,
    is_package: bool,
    source: str,
    expected_prefix: str,
) -> None:
    """Self-test ensuring the AST checker catches every forbidden import pattern."""
    violations = check_module_boundaries(module_name, source, is_package=is_package)
    assert violations, f"Expected violation for {module_name} importing {expected_prefix}"
    assert any(expected_prefix in v for v in violations), violations
