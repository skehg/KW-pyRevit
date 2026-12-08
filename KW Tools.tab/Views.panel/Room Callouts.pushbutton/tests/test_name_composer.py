import ast
import copy
import pathlib
import sys
import types
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[3]
REVALUE = ROOT / "Modify.panel" / "col2.stack" / "KW ReValue.pushbutton"
sys.path.insert(0, str(REVALUE))
from composition_engine import (
    build_tokenizer, evaluate_composition, _resolve_progression_source,
    _sequence_source_refs,
)
from rule_model import operation, validate_composition

PATH = pathlib.Path(__file__).resolve().parents[1] / "name_composer.py"
TREE = ast.parse(PATH.read_text(encoding="utf-8"))
NAMES = {"default_composition", "available_parameters", "room_parameter_value",
         "migrate_composition", "compose_names"}
FUNCTIONS = [node for node in TREE.body
             if isinstance(node, ast.FunctionDef) and node.name in NAMES]


class Parameter:
    def __init__(self, value, storage="string"):
        self.value = value
        self.StorageType = storage
        self.HasValue = value is not None
        self.Definition = types.SimpleNamespace(Name="")

    def AsString(self):
        return self.value

    def AsValueString(self):
        return str(self.value) if self.value is not None else None


class Room:
    def __init__(self, number, name, parameters=None):
        self.Number = number
        self.Id = number
        self.name = Parameter(name)
        self.parameters = parameters or {}
        self.Parameters = []

    def get_Parameter(self, parameter):
        return self.name

    def GetParameters(self, name):
        return self.parameters.get(name, [])


DB = types.SimpleNamespace(
    BuiltInParameter=types.SimpleNamespace(ROOM_NAME="room name"),
    StorageType=types.SimpleNamespace(
        String="string", Double="double", Integer="integer", ElementId="id"
    ),
)
NAMESPACE = {
    "DB": DB, "ROOM_NUMBER": "Room Number", "ROOM_NAME": "Room Name",
    "DEFAULT_DELIMITERS": r"-_/,\|", "copy": copy,
    "operation": operation, "validate_composition": validate_composition,
    "build_tokenizer": build_tokenizer, "evaluate_composition": evaluate_composition,
    "_resolve_progression_source": _resolve_progression_source,
    "_sequence_source_refs": _sequence_source_refs,
}
exec(compile(ast.Module(body=FUNCTIONS, type_ignores=[]), str(PATH), "exec"), NAMESPACE)

SCRIPT = PATH.with_name("script.py")
SCRIPT_TREE = ast.parse(SCRIPT.read_text(encoding="utf-8"))
PREPARATION = [node for node in SCRIPT_TREE.body
               if isinstance(node, ast.FunctionDef)
               and node.name in ("unique_name", "prepare_rooms", "selected_rooms")]

EDITOR = next(node for node in TREE.body
              if isinstance(node, ast.ClassDef) and node.name == "RoomTokenEditor")


class RoomNameTests(unittest.TestCase):
    def setUp(self):
        self.rooms = [
            Room("101", "Main Office", {"Code": [Parameter("AA-First-Last")]}),
            Room("102", "Store", {"Code": [Parameter("BB-Second-End")]}),
        ]

    def compose(self, composition):
        return NAMESPACE["compose_names"](None, self.rooms, composition)

    def test_default_uses_each_rooms_number_and_name(self):
        self.assertEqual(
            ["101 - Main Office", "102 - Store"],
            self.compose(NAMESPACE["default_composition"]()),
        )

    def test_parameter_token_case_and_literal_text(self):
        composition = {"version": 1, "operations": [
            operation("parameter", parameter="Code", tokenize=True, case="upper",
                      selections=[{"kind": "single", "position": {
                          "direction": "end", "index": 1}}]),
            operation("text", text="-suffix"),
        ]}
        self.assertEqual(["LAST-suffix", "END-suffix"], self.compose(composition))

    def test_text_only_does_not_read_any_source_property(self):
        composition = {"version": 1, "operations": [
            operation("text", text="Fixed name")
        ]}
        self.assertEqual(["Fixed name", "Fixed name"], self.compose(composition))

    def test_legacy_source_chips_are_migrated_without_changing_values(self):
        original = {"version": 1, "operations": [
            operation("original", case="upper"),
            operation("text", text=":"),
            operation("source", selections=[{"kind": "single", "position": {
                "direction": "end", "index": 1}}]),
        ]}
        saved = {"name_composition": original, "name_source": "Code",
                 "name_delimiters": "-"}
        migrated = NAMESPACE["migrate_composition"](saved)
        self.assertEqual(["parameter", "text", "parameter"],
                         [item["kind"] for item in migrated["operations"]])
        self.assertEqual(["AA-FIRST-LAST:Last", "BB-SECOND-END:End"],
                         self.compose(migrated))
        self.assertEqual("source", original["operations"][2]["kind"])

    def test_legacy_counter_requires_removal(self):
        composition = {"version": 1, "operations": [
            operation("counter", start="01", increment=1)
        ]}
        with self.assertRaisesRegex(ValueError, "Remove unsupported saved chips.*counter"):
            self.compose(composition)

    def test_palette_and_add_menu_offer_only_parameter_and_text(self):
        class Menu:
            def __init__(self):
                self.entries = []

        namespace = {"TokenEditor": object, "ContextMenu": Menu, "operation": operation}
        exec(compile(ast.Module(body=[EDITOR], type_ignores=[]), str(PATH), "exec"),
             namespace)
        editor = namespace["RoomTokenEditor"]()
        children = types.SimpleNamespace(items=[], Clear=lambda: children.items.clear(),
                                         Add=lambda item: children.items.append(item))
        editor.palette = types.SimpleNamespace(Children=children)
        editor.palette_button = lambda title, item, configure: (title, item["kind"], configure)
        editor.render_palette()
        self.assertEqual([("Parameter...", "parameter", True), ("Text...", "text", True)],
                         children.items)
        menus = []
        editor.menu_item = lambda menu, title, callback: (
            menus.append(menu), menu.entries.append((title, callback))
        )
        added = []
        editor.add = lambda item, configure: added.append((item["kind"], configure))
        editor.add_menu(object(), None)
        self.assertEqual(["Parameter...", "Text..."], [entry[0] for entry in menus[0].entries])
        for _, callback in menus[0].entries:
            callback(None, None)
        self.assertEqual([("parameter", True), ("text", True)], added)

    def test_sequence_uses_first_selected_room_as_seed(self):
        composition = {"version": 1, "operations": [
            operation("parameter", parameter="Room Number",
                      progression={"kind": "seq", "step": 3})
        ]}
        self.assertEqual(["101", "104"], self.compose(composition))

    def test_progression_errors_are_not_silently_ignored(self):
        composition = {"version": 1, "operations": [
            operation("parameter", parameter="Room Name",
                      progression={"kind": "inc", "step": 1})
        ]}
        with self.assertRaisesRegex(ValueError, "Room 101"):
            self.compose(composition)

    def test_missing_and_ambiguous_parameter_are_errors(self):
        composition = {"version": 1, "operations": [
            operation("parameter", parameter="Code")
        ]}
        self.rooms[1].parameters["Code"] = []
        with self.assertRaisesRegex(ValueError, "Room 102 .*unavailable"):
            self.compose(composition)
        self.rooms[1].parameters["Code"] = [Parameter("a"), Parameter("b")]
        with self.assertRaisesRegex(ValueError, "Room 102 .*ambiguous"):
            self.compose(composition)

    def test_preparation_uses_generated_names_and_resolves_collisions(self):
        names = [types.SimpleNamespace(Name="ROOM-101")]

        class Collector:
            def OfClass(self, kind):
                return names

        db = types.SimpleNamespace(
            NamingUtils=types.SimpleNamespace(IsValidName=lambda name: bool(name)),
            FilteredElementCollector=lambda doc: Collector(),
            View=object,
        )
        geometry = types.SimpleNamespace(
            room_outline=lambda room, tolerance: (["point"], False),
            view_corners=lambda points, view, offset: ("a", "b"),
        )
        namespace = {"DB": db, "geometry": geometry}
        exec(compile(ast.Module(body=PREPARATION, type_ignores=[]), str(SCRIPT), "exec"),
             namespace)
        document = types.SimpleNamespace(
            Application=types.SimpleNamespace(ShortCurveTolerance=0.01)
        )
        prepared = namespace["prepare_rooms"](
            document, None, self.rooms,
            {"names": ["ROOM-101", "ROOM-101"], "footprint": False, "offset": 0}
        )
        self.assertEqual(["ROOM-101 (2)", "ROOM-101 (3)"],
                         [item[1] for item in prepared])

    def test_preselected_rooms_have_stable_number_order(self):
        db = types.SimpleNamespace(Architecture=types.SimpleNamespace(Room=Room))
        namespace = {"DB": db}
        exec(compile(ast.Module(body=PREPARATION, type_ignores=[]), str(SCRIPT), "exec"),
             namespace)
        document = types.SimpleNamespace(GetElement=lambda value: value)
        selection = types.SimpleNamespace(GetElementIds=lambda: list(reversed(self.rooms)))
        uidoc = types.SimpleNamespace(Selection=selection)
        result = namespace["selected_rooms"](uidoc, document)
        self.assertEqual(["101", "102"], [room.Number for room in result])


if __name__ == "__main__":
    unittest.main()
