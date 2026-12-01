import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


SCRIPT = Path(__file__).resolve().parents[1] / "script.py"


class ResourceError(Exception):
    pass


def load_methods(namespace):
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8-sig"))
    window = next(
        node for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "PrintSheetsWindow"
    )
    methods = [
        node for node in window.body
        if isinstance(node, ast.FunctionDef)
        and node.name in ("_confirm_loaded_keynotes", "print_sheets")
    ]
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(SCRIPT), "exec"),
         namespace)
    return namespace


class KeynoteWarningTests(unittest.TestCase):
    def setUp(self):
        self.alert = Mock(return_value="Continue")
        self.log = Mock()
        self.table = SimpleNamespace(GetExternalResourceReferences=Mock())
        self.status = SimpleNamespace(Current="current", OutOfDate="outdated")
        self.db = SimpleNamespace(
            KeynoteTable=SimpleNamespace(GetKeynoteTable=Mock(return_value=self.table)),
            ResourceVersionStatus=self.status,
        )
        self.methods = load_methods({
            "DB": self.db,
            "forms": SimpleNamespace(alert=self.alert),
            "logger": self.log,
            "InvalidOperationException": ResourceError,
        })
        self.window = SimpleNamespace(selected_doc=object())

    def resource(self, status="current", valid=True):
        resource = SimpleNamespace(
            InSessionPath="keynotes.txt",
            IsValidReference=Mock(return_value=valid),
            GetResourceVersionStatus=Mock(return_value=status),
        )
        self.table.GetExternalResourceReferences.return_value = [
            SimpleNamespace(Key="keynote", Value=resource)
        ]
        return resource

    def confirm(self):
        return self.methods["_confirm_loaded_keynotes"](self.window)

    def test_current_or_unconfigured_keynotes_do_not_prompt(self):
        self.resource()
        self.assertTrue(self.confirm())
        self.table.GetExternalResourceReferences.return_value = []
        self.assertTrue(self.confirm())
        self.alert.assert_not_called()

    def test_outdated_keynotes_offer_continue_or_cancel(self):
        self.resource("outdated")
        self.assertTrue(self.confirm())
        self.assertIn("keynotes.txt (out of date)", self.alert.call_args.kwargs["sub_msg"])
        self.assertEqual(self.alert.call_args.kwargs["options"], ["Continue", "Cancel"])
        self.alert.return_value = "Cancel"
        self.assertFalse(self.confirm())
        self.alert.return_value = False
        self.assertFalse(self.confirm())

    def test_unknown_or_invalid_status_is_not_silently_accepted(self):
        resource = self.resource("unknown")
        self.assertTrue(self.confirm())
        self.assertIn("status unavailable", self.alert.call_args.kwargs["sub_msg"])
        resource.IsValidReference.return_value = False
        self.alert.return_value = "Cancel"
        self.assertFalse(self.confirm())
        self.assertEqual(resource.GetResourceVersionStatus.call_count, 1)

    def test_missing_server_is_reported_and_requires_a_choice(self):
        resource = self.resource()
        resource.GetResourceVersionStatus.side_effect = ResourceError("server unavailable")
        self.alert.return_value = "Cancel"
        self.assertFalse(self.confirm())
        self.log.warning.assert_called_once()
        self.assertIn("status unavailable", self.alert.call_args.kwargs["sub_msg"])

    def test_cancel_stops_before_window_close_and_export(self):
        sheet = object()
        window = SimpleNamespace(
            sheet_list=[sheet], selected_sheets=[], issue_template_uses_browse=False,
            combine_print=True, selected_doc=self.window.selected_doc,
            _confirm_existing_outputs=Mock(return_value=True),
            _confirm_loaded_keynotes=Mock(return_value=False), Close=Mock(),
            _print_combined_sheets_in_order=Mock(),
        )
        self.methods["print_sheets"](window, None, None)
        window.Close.assert_not_called()
        window._print_combined_sheets_in_order.assert_not_called()
        window._confirm_loaded_keynotes.return_value = True
        self.methods["print_sheets"](window, None, None)
        window.Close.assert_called_once()
        window._print_combined_sheets_in_order.assert_called_once_with([sheet])


if __name__ == "__main__":
    unittest.main()
