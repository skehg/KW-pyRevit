import ast
import json
import os
import pathlib
import types
import unittest
import xml.etree.ElementTree as ET


path = pathlib.Path(__file__).resolve().parents[1] / "script.py"
tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
functions = [node for node in tree.body
             if isinstance(node, ast.FunctionDef)
             and node.name in ("load_session_settings", "save_session_settings", "options_dialog")]
namespace = {"__file__": str(path), "json": json, "os": os,
             "SESSION_SETTINGS_KEY": "test-key"}
exec(compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"), namespace)
xaml = ET.parse(path.with_name("ui.xaml"))
offset = next(element for element in xaml.iter()
              if element.get("{http://schemas.microsoft.com/winfx/2006/xaml}Name") == "offset")


class Environment:
    data = {}

    @classmethod
    def GetEnvironmentVariable(cls, key, target):
        return cls.data.get(key)

    @classmethod
    def SetEnvironmentVariable(cls, key, value, target):
        cls.data[key] = value


class Items(list):
    def Add(self, item):
        self.append(item)


class Event:
    def __iadd__(self, handler):
        self.handler = handler
        return self


class Window:
    def __init__(self, action):
        self.action = action
        self.DialogResult = False
        self.controls = {
            "offset": types.SimpleNamespace(Text=offset.get("Text")),
            "footprint": types.SimpleNamespace(IsChecked=False),
            "viewTemplate": types.SimpleNamespace(Items=Items(), SelectedIndex=-1),
            "templateMessage": types.SimpleNamespace(Text=""),
            "create": types.SimpleNamespace(Click=Event()),
        }

    def FindName(self, name):
        return self.controls[name]

    def ShowDialog(self):
        self.action(self)
        return self.DialogResult

    def click_create(self):
        self.FindName("create").Click.handler(None, None)


class Document:
    def __init__(self, document_id):
        self.document_id = document_id

    def GetHashCode(self):
        return self.document_id

    def GetUnits(self):
        return None


namespace.update({
    "Environment": Environment,
    "EnvironmentVariableTarget": types.SimpleNamespace(Process="process"),
    "WindowInteropHelper": lambda window: types.SimpleNamespace(Owner=None),
    "NameComposer": lambda window, doc, rooms, saved: types.SimpleNamespace(
        settings=lambda: {
            "names": ["101 - Office"],
            "name_composition": {"version": 1, "operations": []},
        }
    ),
    "DB": types.SimpleNamespace(
        UnitFormatUtils=types.SimpleNamespace(
            TryParse=lambda units, spec, text, value: (
                True, 100 / 304.8 if text == "100 mm" else float(text)
            )
        ),
        SpecTypeId=types.SimpleNamespace(Length="length"),
    ),
})


class SessionSettingsTests(unittest.TestCase):
    def setUp(self):
        Environment.data = {}
        self.templates = [
            types.SimpleNamespace(Name="First", Id=1, UniqueId="first"),
            types.SimpleNamespace(Name="Second", Id=2, UniqueId="second"),
        ]
        namespace["compatible_templates"] = lambda doc, view: self.templates
        namespace["alert"] = lambda message, error: self.fail(message)
        self.uiapp = types.SimpleNamespace(MainWindowHandle=1)

    def show(self, doc, action):
        window = Window(action)
        namespace["load_window"] = lambda path: window
        result = namespace["options_dialog"](doc, self.uiapp, None, [object()])
        return window, result

    def test_settings_restore_per_document_and_cancel_does_not_save(self):
        first, second = Document(1), Document(2)

        def accept(window):
            window.FindName("offset").Text = "250"
            window.FindName("footprint").IsChecked = True
            window.FindName("viewTemplate").SelectedIndex = 2
            window.click_create()

        _, selected = self.show(first, accept)
        self.assertEqual(selected["template_id"], 2)
        self.assertEqual(selected["names"], ["101 - Office"])
        stored = namespace["load_session_settings"]()["1"]
        self.assertIn("name_composition", stored)
        self.assertNotIn("name_source", stored)
        self.assertNotIn("name_delimiters", stored)

        def cancel(window):
            self.assertEqual(window.FindName("offset").Text, "250")
            self.assertTrue(window.FindName("footprint").IsChecked)
            self.assertEqual(window.FindName("viewTemplate").SelectedIndex, 2)
            window.FindName("offset").Text = "500"

        self.assertIsNone(self.show(first, cancel)[1])
        self.assertEqual(namespace["load_session_settings"]()["1"]["offset_text"], "250")
        window, _ = self.show(second, lambda window: None)
        self.assertEqual(window.FindName("offset").Text, "100 mm")
        self.assertEqual(window.FindName("viewTemplate").SelectedIndex, 0)

    def test_first_use_accepts_and_saves_100_mm_default(self):
        _, result = self.show(Document(1), lambda window: window.click_create())
        self.assertAlmostEqual(result["offset"] * 304.8, 100)
        self.assertEqual(namespace["load_session_settings"]()["1"]["offset_text"], "100 mm")

    def test_unavailable_template_is_reported(self):
        doc = Document(1)
        namespace["save_session_settings"](
            doc, {"offset_text": "100", "footprint": True, "template_uid": "removed"}
        )
        window, _ = self.show(doc, lambda window: None)
        self.assertEqual(window.FindName("viewTemplate").SelectedIndex, 0)
        self.assertIn("unavailable", window.FindName("templateMessage").Text)

    def test_invalid_offset_is_not_saved(self):
        messages = []
        namespace["alert"] = lambda message, error: messages.append(message)

        def invalid(window):
            window.FindName("offset").Text = "-1"
            window.click_create()

        _, result = self.show(Document(1), invalid)
        self.assertIsNone(result)
        self.assertTrue(messages)
        self.assertEqual(Environment.data, {})


if __name__ == "__main__":
    unittest.main()
