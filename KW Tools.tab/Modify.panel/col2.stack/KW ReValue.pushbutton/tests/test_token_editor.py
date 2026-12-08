import ast
import copy
import pathlib
import types
import unittest


path = pathlib.Path(__file__).resolve().parents[1] / "token_editor.py"
tree = ast.parse(path.read_text(encoding="utf-8"))
editor = next(node for node in tree.body
              if isinstance(node, ast.ClassDef) and node.name == "TokenEditor")
edit = next(node for node in editor.body
            if isinstance(node, ast.FunctionDef) and node.name == "edit")
namespace = {"copy": copy}
exec(compile(ast.Module(body=[edit], type_ignores=[]), str(path), "exec"), namespace)


class TokenEditorProgressionTests(unittest.TestCase):
    def test_progression_menu_starts_from_unconfigured_parameter(self):
        opened = []

        class Settings:
            def __init__(self, editor, item):
                opened.append(item)

            def show(self):
                return None

        namespace["TokenSettings"] = Settings
        editor = types.SimpleNamespace(
            host=types.SimpleNamespace(commit_preview_edits=lambda: True),
            items=[{"kind": "parameter", "progression": None}],
        )
        namespace["edit"](editor, 0, operation="inc")
        self.assertEqual(opened[0]["progression"], {"kind": "inc", "step": 1})


if __name__ == "__main__":
    unittest.main()
