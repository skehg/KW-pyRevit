"""Room naming adapter for the shared ReValue composition editor."""

import copy

from System.Windows.Controls import ContextMenu
from pyrevit import DB
from composition_engine import (
    build_counter_generator, evaluate_composition,
    _resolve_progression_source, _sequence_source_refs,
)
from rule_model import operation, validate_composition
from token_editor import TokenEditor


ROOM_NUMBER = "Room Number"
ROOM_NAME = "Room Name"
DEFAULT_DELIMITERS = r"-_/,\|"


def default_composition():
    return {
        "version": 1,
        "operations": [
            operation("parameter", parameter=ROOM_NUMBER),
            operation("text", text=" - "),
            operation("parameter", parameter=ROOM_NAME),
        ],
    }


def available_parameters(rooms):
    names = {ROOM_NUMBER, ROOM_NAME}
    for room in rooms:
        for parameter in room.Parameters:
            if parameter.Definition and parameter.StorageType in (
                DB.StorageType.String, DB.StorageType.Double,
                DB.StorageType.Integer, DB.StorageType.ElementId,
            ):
                names.add(str(parameter.Definition.Name))
    return sorted(names, key=lambda name: name.casefold())


def room_parameter_value(doc, room, name):
    if name == ROOM_NUMBER:
        return room.Number or ""
    if name == ROOM_NAME:
        parameter = room.get_Parameter(DB.BuiltInParameter.ROOM_NAME)
        if parameter is None:
            raise ValueError("Room Name is unavailable.")
        return parameter.AsString() or ""
    matches = list(room.GetParameters(name))
    if len(matches) != 1:
        raise ValueError(
            "Room parameter '{}' is {}.".format(
                name, "unavailable" if not matches else "ambiguous"
            )
        )
    parameter = matches[0]
    if not parameter.HasValue:
        return ""
    if parameter.StorageType == DB.StorageType.String:
        return parameter.AsString() or ""
    value = parameter.AsValueString()
    if value is not None:
        return str(value)
    if parameter.StorageType == DB.StorageType.ElementId:
        reference = doc.GetElement(parameter.AsElementId())
        if reference is not None:
            return str(reference.Name)
    raise ValueError("Room parameter '{}' has no displayable value.".format(name))


def migrate_composition(saved):
    composition = copy.deepcopy(saved.get("name_composition", default_composition()))
    validate_composition(composition)
    source = saved.get("name_source", ROOM_NUMBER)
    delimiters = saved.get("name_delimiters", DEFAULT_DELIMITERS)
    for index, item in enumerate(composition["operations"]):
        if item["kind"] == "original":
            composition["operations"][index] = operation(
                "parameter", parameter=source, case=item.get("case", "Unchanged"),
                progression=item.get("progression")
            )
        elif item["kind"] == "source":
            composition["operations"][index] = operation(
                "parameter", parameter=source, tokenize=True, delimiters=delimiters,
                selections=item["selections"], separator=item.get("separator", ""),
                case=item.get("case", "Unchanged"), progression=item.get("progression")
            )
    validate_composition(composition)
    return composition


def compose_names(doc, rooms, composition):
    validate_composition(composition)
    unsupported = sorted({item["kind"] for item in composition["operations"]
                          if item["kind"] not in ("parameter", "text")})
    if unsupported:
        raise ValueError(
            "Remove unsupported saved chips before creating callouts: {}."
            .format(", ".join(unsupported))
        )
    names = {item["parameter"] for item in composition["operations"]
             if item["kind"] == "parameter"}
    contexts = []
    for room in rooms:
        try:
            values = {name: room_parameter_value(doc, room, name) for name in names}
            contexts.append(values)
        except Exception as error:
            raise ValueError("Room {} ({}): {}".format(room.Number, room.Id, error)) from error
    seeds = {}
    if contexts:
        first_values = contexts[0]
        for ref in _sequence_source_refs(composition):
            seeds[ref] = _resolve_progression_source(
                ref, [], first_values, composition
            )
    results = []
    for index, values in enumerate(contexts):
        warnings = []
        value = evaluate_composition(
            "", composition, values, sequence_seeds=seeds, row_index=index,
            warnings=warnings
        )
        if warnings:
            room = rooms[index]
            raise ValueError(
                "Room {} ({}): {}".format(room.Number, room.Id, "; ".join(warnings))
            )
        results.append(value)
    return results


class RoomTokenEditor(TokenEditor):
    def palette_entries(self):
        return [
            ("Parameter...", operation("parameter", parameter="")),
            ("Text...", operation("text", text="")),
        ]

    def render_palette(self):
        self.palette.Children.Clear()
        for title, item in self.palette_entries():
            self.palette.Children.Add(self.palette_button(title, item, True))

    def add_menu(self, sender, args):
        menu = ContextMenu()
        for title, item in self.palette_entries():
            self.menu_item(
                menu, title,
                lambda sender, args, value=item: self.add(value, True)
            )
        menu.PlacementTarget = sender
        menu.IsOpen = True


class NameComposer:
    def __init__(self, window, doc, rooms, saved):
        self.window = window
        self.doc = doc
        self.rooms = rooms
        self.available_params = available_parameters(rooms)
        self.composition = migrate_composition(saved)
        self._suspend_events = False
        self.editor = RoomTokenEditor(self, build_counter_generator)
        self.OnSettingsChanged(None, None)

    def get_tokenizer_func(self):
        return lambda value: []

    def get_token_sample_item(self):
        return None

    def commit_preview_edits(self):
        return True

    def OnSettingsChanged(self, sender, args):
        if self._suspend_events:
            return
        preview = self.window.FindName("namePreview")
        try:
            values = compose_names(self.doc, self.rooms[:1], self.composition)
            preview.Text = values[0] if values else "(no rooms)"
            preview.Foreground = self.window.FindName("token_status").Foreground
        except ValueError as error:
            from System.Windows.Media import Brushes
            preview.Text = str(error)
            preview.Foreground = Brushes.Firebrick
        if hasattr(self, "editor"):
            self.editor.refresh()

    def settings(self):
        names = compose_names(self.doc, self.rooms, self.composition)
        return {
            "name_composition": self.composition,
            "names": names,
        }
