"""Enforce strict air-gap isolation: services/anon-pulse must never import ist_api."""

import ast
from pathlib import Path


def test_no_ist_api_imports_or_deps() -> None:
    """Verify neither source imports nor pyproject dependencies reference ist_api."""
    service_root = Path(__file__).resolve().parents[1]
    pyproject_text = (service_root / "pyproject.toml").read_text(encoding="utf-8")
    assert "ist-api" not in pyproject_text
    assert "ist_api" not in pyproject_text

    for py_file in (service_root / "src").rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("ist_api")
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                assert not node.module.startswith("ist_api")
