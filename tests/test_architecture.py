"""Architecture boundaries, checked by reading imports.

domain       -> imports nothing from the app
application  -> domain, ports
adapters     -> anything but bootstrap / cli
"""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "dme_coord"

FORBIDDEN = {
    "domain": ("dme_coord.application", "dme_coord.adapters", "dme_coord.ports", "anthropic"),
    "application": ("dme_coord.adapters", "dme_coord.bootstrap", "anthropic"),
    "adapters": ("dme_coord.bootstrap", "dme_coord.cli"),
}


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


@pytest.mark.parametrize("layer", sorted(FORBIDDEN))
def test_layer_imports_respect_boundaries(layer: str) -> None:
    violations = [
        f"{path.relative_to(SRC)} imports {name}"
        for path in (SRC / layer).rglob("*.py")
        for name in _imports(path)
        if name.startswith(FORBIDDEN[layer])
    ]
    assert violations == []
