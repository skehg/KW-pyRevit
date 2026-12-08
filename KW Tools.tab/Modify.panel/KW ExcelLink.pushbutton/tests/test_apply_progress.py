"""Native progress and host cancellation behavior without Revit model writes."""
import ast
import os
import time
import traceback
import types
import unittest
from unittest.mock import Mock


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ApplyCancelled(Exception):
    pass


def read_class(path, name):
    with open(os.path.join(ROOT, path), encoding="utf-8") as stream:
        tree = ast.parse(stream.read())
    return next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == name)


class ApplyProgressTests(unittest.TestCase):
    def setUp(self):
        dialog_class = read_class(os.path.join("ui", "apply_progress.py"), "ApplyProgressDialog")
        methods = [node for node in dialog_class.body
                   if isinstance(node, ast.FunctionDef) and node.name != "__init__"]
        namespace = {
            "ApplyCancelled": ApplyCancelled,
            "time": time, "traceback": traceback,
            "Action": lambda callback: callback,
            "DispatcherPriority": types.SimpleNamespace(Background="background"),
            "Key": types.SimpleNamespace(Escape="escape"),
        }
        exec(compile(ast.Module(body=methods, type_ignores=[]), "apply_progress", "exec"), namespace)
        self.dialog = types.SimpleNamespace(
            cancelled=False, _can_cancel=True, _allow_close=False, _started=False,
            _last_update=0, _action=None, result=None, error=None, error_traceback="",
            btnCancel=types.SimpleNamespace(IsEnabled=True),
            lblStatus=types.SimpleNamespace(Text="Applying changes..."),
            Dispatcher=Mock(), Close=Mock(),
        )
        for node in methods:
            setattr(self.dialog, node.name, types.MethodType(namespace[node.name], self.dialog))
        self.dialog.Dispatcher.Invoke.side_effect = lambda callback, priority: callback()
        self.dialog.ShowDialog = lambda: self.dialog._on_loaded(None, None)

    def test_cancel_is_processed_during_checkpoint_and_raised_to_the_host(self):
        self.dialog.Dispatcher.Invoke.side_effect = lambda callback, priority: self.dialog.on_cancel(None, None)
        action = Mock()
        with self.assertRaises(ApplyCancelled):
            self.dialog.run(action)
        action.assert_not_called()
        self.dialog.Close.assert_called_once()
        self.assertTrue(self.dialog._allow_close)

    def test_dialog_returns_result_and_closes_after_success(self):
        self.assertEqual(self.dialog.run(lambda dialog: "done"), "done")
        self.dialog.Close.assert_called_once()
        self.dialog._on_loaded(None, None)
        self.dialog.Close.assert_called_once()

    def test_callback_failure_preserves_traceback_and_is_raised_after_dialog_closes(self):
        with self.assertRaisesRegex(ValueError, "Revit rejected edit"):
            self.dialog.run(Mock(side_effect=ValueError("Revit rejected edit")))
        self.assertIn("ValueError: Revit rejected edit", self.dialog.error_traceback)
        self.dialog.Close.assert_called_once()

    def test_escape_and_close_request_cancel_without_dismissing_active_dialog(self):
        key = types.SimpleNamespace(Key="escape", Handled=False)
        self.dialog.on_key_down(None, key)
        self.assertTrue(key.Handled)
        self.assertTrue(self.dialog.cancelled)
        closing = types.SimpleNamespace(Cancel=False)
        self.dialog._on_closing(None, closing)
        self.assertTrue(closing.Cancel)
        self.dialog.Close.assert_not_called()

    def test_commit_boundary_checks_cancel_then_disables_all_cancellation_routes(self):
        self.dialog.begin_commit()
        self.assertFalse(self.dialog.btnCancel.IsEnabled)
        self.dialog.on_cancel(None, None)
        self.dialog.on_key_down(None, types.SimpleNamespace(Key="escape", Handled=False))
        closing = types.SimpleNamespace(Cancel=False)
        self.dialog._on_closing(None, closing)
        self.assertTrue(closing.Cancel)
        self.assertFalse(self.dialog.cancelled)

    def test_cancel_queued_at_commit_boundary_prevents_commit_phase(self):
        self.dialog.Dispatcher.Invoke.side_effect = lambda callback, priority: self.dialog.on_cancel(None, None)
        with self.assertRaises(ApplyCancelled):
            self.dialog.begin_commit()
        self.assertTrue(self.dialog._can_cancel)


class HostApplyProgressTests(unittest.TestCase):
    def setUp(self):
        handler = read_class(os.path.join("ui", "host.py"), "_WorkbookEventHandler")
        execute = next(node for node in handler.body
                       if isinstance(node, ast.FunctionDef) and node.name == "Execute")
        self.progress = Mock(error_traceback="")
        self.apply = Mock(return_value={"applied": 2})
        self.logger = Mock()
        namespace = {
            "ApplyCancelled": ApplyCancelled, "ApplyProgressDialog": Mock(return_value=self.progress),
            "apply_changes": self.apply, "traceback": traceback, "_LOGGER": self.logger,
            "script": Mock(), "collect_type_names": Mock(return_value=[]),
        }
        exec(compile(ast.Module(body=[execute], type_ignores=[]), "host.Execute", "exec"), namespace)
        self.execute = namespace["Execute"]
        self.document = Mock()
        self.document.Equals.return_value = True
        self.application = types.SimpleNamespace(
            ActiveUIDocument=types.SimpleNamespace(Document=self.document)
        )
        self.handler = types.SimpleNamespace(
            pending={"type": "apply", "changes": [{"value": "new"}]},
            document=self.document, window=Mock(), workbook={"sheets": []},
            _refresh=Mock(return_value=0),
        )
        self.progress.run.side_effect = lambda action: action(self.progress)

    def test_cancel_acknowledgement_does_not_refresh_or_replace_the_grid(self):
        self.apply.side_effect = ApplyCancelled("Canceled")
        self.execute(self.handler, self.application)
        self.handler.window._post.assert_called_once_with({"type": "applyCancelled"})
        self.handler._refresh.assert_not_called()
        self.logger.error.assert_not_called()

    def test_success_applies_with_callbacks_and_refreshes_before_acknowledgement(self):
        self.execute(self.handler, self.application)
        self.apply.assert_called_once_with(
            self.document, [{"value": "new"}],
            checkpoint=self.progress.check_cancel, before_commit=self.progress.begin_commit,
        )
        self.handler._refresh.assert_called_once_with(self.document)
        self.assertEqual(self.handler.window._post.call_args.args[0]["type"], "applied")

    def test_failed_rollback_is_an_error_not_a_cancellation_acknowledgement(self):
        self.apply.side_effect = RuntimeError("Revit did not roll back")
        self.execute(self.handler, self.application)
        self.assertEqual(self.handler.window._post.call_args.args[0]["type"], "error")
        self.handler._refresh.assert_not_called()
        self.logger.error.assert_called_once()


if __name__ == "__main__":
    unittest.main()
