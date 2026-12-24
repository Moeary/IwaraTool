"""A row that wraps cannot hold a control that takes the rest of it (``expand``): Flutter then draws a grey block in
place of the whole page below.  The play history was one on phones, unnoticed for four releases.

Read from the source: the controls given to such a row directly, by a name, in a list built step by step, or by a
function of the app that returns an expanding one.
"""
from __future__ import annotations

import ast
import unittest
from collections.abc import Iterator
from pathlib import Path

UI = Path(__file__).resolve().parents[3] / "app" / "ui"
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _given(call: ast.Call, name: str) -> ast.expr | None:
    """An argument that is there and not simply off."""
    value = next((item.value for item in call.keywords if item.arg == name), None)
    return None if isinstance(value, ast.Constant) and not value.value else value


def _expands(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Call) and _given(node, "expand") is not None


def expanding_functions(trees: list[ast.Module]) -> set[str]:
    return {node.name for tree in trees for node in ast.walk(tree) if isinstance(node, FUNCTIONS)
            if any(isinstance(item, ast.Return) and _expands(item.value) for item in ast.walk(node))}


def _values(scope: ast.AST) -> dict[str, list[ast.expr]]:
    """What the names in a function are given: at once, or added to their list."""
    found: dict[str, list[ast.expr]] = {}
    for node in ast.walk(scope):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and node.value is not None:
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    found.setdefault(target.id, []).append(node.value)
        elif (isinstance(node, ast.Call) and node.args and isinstance(node.func, ast.Attribute)
              and node.func.attr in ("append", "extend", "insert") and isinstance(node.func.value, ast.Name)):
            found.setdefault(node.func.value.id, []).append(node.args[-1])
    return found


def _controls(node: ast.expr | None, values: dict[str, list[ast.expr]], depth: int = 0) -> Iterator[ast.Call]:
    if isinstance(node, ast.Call):
        yield node
    elif isinstance(node, ast.Name) and depth < 5:
        for value in values.get(node.id, ()):
            yield from _controls(value, values, depth + 1)
    else:
        inside = {ast.List: "elts", ast.Tuple: "elts", ast.Starred: "value", ast.ListComp: "elt", ast.GeneratorExp: "elt"}
        items = [node.body, node.orelse] if isinstance(node, ast.IfExp) else getattr(node, inside.get(type(node), ""), None)
        for item in items if isinstance(items, list) else [items] if items is not None else []:
            yield from _controls(item, values, depth)


def broken_rows(tree: ast.Module, expanding: set[str]) -> set[int]:
    lines = set()
    for scope in (node for node in ast.walk(tree) if isinstance(node, FUNCTIONS)):
        values = _values(scope)
        for row in ast.walk(scope):
            if not (isinstance(row, ast.Call) and getattr(row.func, "attr", "") == "Row" and _given(row, "wrap")):
                continue
            for control in _controls(_given(row, "controls") or next(iter(row.args), None), values):
                if _expands(control) or getattr(control.func, "id", "") in expanding:
                    lines.add(row.lineno)
    return lines


class WrappingRowTests(unittest.TestCase):
    def test_no_wrapping_row_holds_an_expanding_control(self):
        trees = {path: ast.parse(path.read_text(encoding="utf-8")) for path in sorted(UI.rglob("*.py"))}
        expanding = expanding_functions(list(trees.values()))
        broken = {str(path.relative_to(UI)): lines for path, tree in trees.items() if (lines := broken_rows(tree, expanding))}
        on_purpose = broken.pop("desktop_check.py", ())  # the build's self-check: does the client tell of it?
        self.assertEqual((broken, len(on_purpose)), ({}, 1), "Give the expanding control a row of its own")

    def test_it_sees_every_way_to_put_one_in(self):
        for body in ("ft.Row(wrap=narrow, controls=[ft.TextField(expand=True)])",
                     "field = ft.TextField(expand=True)\n ft.Row(wrap=True, controls=[one, *([field] if some else [])])",
                     "items = [one]\n items.append(ft.Text(expand=2))\n ft.Row(wrap=True, controls=items)",
                     "ft.Row([made() for _ in some], wrap=True)"):
            tree = ast.parse(f"def page():\n {body}\n\ndef made():\n return ft.Text(expand=True)\n")
            self.assertEqual(len(broken_rows(tree, expanding_functions([tree]))), 1, body)
        fine = ast.parse("def page():\n ft.Row(controls=[ft.Text(expand=True)])\n ft.Row(wrap=True, controls=[ft.Text(expand=False)])")
        self.assertEqual(broken_rows(fine, set()), set())


if __name__ == "__main__":
    unittest.main()
