#! python3
"""Create room callouts in the active plan view."""

import json
import os
import sys
import traceback
import uuid

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("WindowsBase")

from Autodesk.Revit.Exceptions import OperationCanceledException
from Autodesk.Revit.UI.Selection import ISelectionFilter, ObjectType
from System import Environment, EnvironmentVariableTarget
from System.Windows import MessageBox, MessageBoxButton, MessageBoxImage
from System.Windows.Interop import WindowInteropHelper
from pyrevit import DB, revit
from pyrevit.revit.db import query

import geometry

REVALUE_DIR = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "..", "Modify.panel", "col2.stack",
    "KW ReValue.pushbutton"
))
if REVALUE_DIR not in sys.path:
    sys.path.insert(0, REVALUE_DIR)
from ui_styles import load_window
from name_composer import NameComposer

SESSION_SETTINGS_KEY = "KW_ROOM_CALLOUTS_SESSION_SETTINGS_V1"


class RoomSelectionFilter(ISelectionFilter):
    __namespace__ = "KW.RoomCallouts." + uuid.uuid4().hex

    def AllowElement(self, element):
        return isinstance(element, DB.Architecture.Room)

    def AllowReference(self, reference, point):
        return False


def alert(message, error=False):
    icon = MessageBoxImage.Error if error else MessageBoxImage.Information
    MessageBox.Show(message, "Room Callouts", MessageBoxButton.OK, icon)


def selected_rooms(uidoc, doc):
    rooms = [
        doc.GetElement(element_id)
        for element_id in uidoc.Selection.GetElementIds()
    ]
    rooms = [room for room in rooms if isinstance(room, DB.Architecture.Room)]
    if rooms:
        return sorted(rooms, key=lambda room: ((room.Number or "").casefold(), str(room.Id)))
    references = uidoc.Selection.PickObjects(
        ObjectType.Element, RoomSelectionFilter(),
        "Select rooms, then click Finish (Esc cancels)."
    )
    return [doc.GetElement(reference.ElementId) for reference in references]


def compatible_templates(doc, view):
    plan_types = [DB.ViewType.FloorPlan, DB.ViewType.EngineeringPlan, DB.ViewType.AreaPlan]
    if view.ViewType == DB.ViewType.CeilingPlan:
        template_types = [DB.ViewType.CeilingPlan]
    elif view.ViewType in plan_types:
        template_types = plan_types
    else:
        raise ValueError("The view does not have a supported plan type.")
    return sorted(
        (template for template in query.get_all_view_templates(
            doc=doc, view_types=template_types)
         if view.IsValidViewTemplate(template.Id)),
        key=lambda template: template.Name.casefold()
    )


def load_session_settings():
    raw = Environment.GetEnvironmentVariable(
        SESSION_SETTINGS_KEY, EnvironmentVariableTarget.Process
    )
    if not raw:
        return {}
    settings = json.loads(raw)
    if not isinstance(settings, dict):
        raise ValueError("The saved room callout settings are invalid.")
    return settings


def save_session_settings(doc, options):
    settings = load_session_settings()
    settings[str(doc.GetHashCode())] = options
    Environment.SetEnvironmentVariable(
        SESSION_SETTINGS_KEY, json.dumps(settings), EnvironmentVariableTarget.Process
    )


def options_dialog(doc, uiapp, view, rooms):
    path = os.path.join(os.path.dirname(__file__), "ui.xaml")
    window = load_window(path)
    WindowInteropHelper(window).Owner = uiapp.MainWindowHandle
    templates = compatible_templates(doc, view)
    saved = load_session_settings().get(str(doc.GetHashCode()), {})
    composer = NameComposer(window, doc, rooms, saved)
    if "offset_text" in saved:
        window.FindName("offset").Text = saved["offset_text"]
    window.FindName("footprint").IsChecked = saved.get("footprint", False)
    template_control = window.FindName("viewTemplate")
    template_control.Items.Add("<Revit default>")
    for template in templates:
        template_control.Items.Add(template.Name)
    template_control.SelectedIndex = 0
    saved_template = saved.get("template_uid")
    if saved_template:
        for index, template in enumerate(templates, 1):
            if str(template.UniqueId) == saved_template:
                template_control.SelectedIndex = index
                break
        else:
            window.FindName("templateMessage").Text = (
                "The previously selected template is unavailable for this view."
            )
    result = {}

    def create_clicked(sender, args):
        text = str(window.FindName("offset").Text).strip()
        parsed, value = DB.UnitFormatUtils.TryParse(
            doc.GetUnits(), DB.SpecTypeId.Length, text, 0.0
        )
        if not parsed or value < 0:
            alert("Enter a valid non-negative offset in project length units.", True)
            return
        try:
            name_settings = composer.settings()
        except ValueError as error:
            alert("Cannot build callout names:\n{}".format(error), True)
            return
        result["offset"] = value
        result["footprint"] = bool(window.FindName("footprint").IsChecked)
        index = template_control.SelectedIndex
        template = templates[index - 1] if index > 0 else None
        result["template_id"] = template.Id if template else None
        result["names"] = name_settings.pop("names")
        try:
            settings = {
                "offset_text": text,
                "footprint": result["footprint"],
                "template_uid": str(template.UniqueId) if template else None,
            }
            settings.update(name_settings)
            save_session_settings(doc, settings)
        except Exception as error:
            alert("Could not save room callout session settings:\n{}".format(error), True)
            return
        window.DialogResult = True

    window.FindName("create").Click += create_clicked
    return result if window.ShowDialog() else None


def unique_name(base, existing):
    if not DB.NamingUtils.IsValidName(base):
        raise ValueError("Room callout name is invalid: '{}'.".format(base))
    candidate = base
    number = 2
    while candidate.casefold() in existing:
        candidate = "{} ({})".format(base, number)
        number += 1
    existing.add(candidate.casefold())
    return candidate


def prepare_rooms(doc, view, rooms, options):
    names = {
        v.Name.casefold()
        for v in DB.FilteredElementCollector(doc).OfClass(DB.View)
        if v.Name
    }
    prepared = []
    if len(options["names"]) != len(rooms):
        raise ValueError("The number of generated names does not match the selected rooms.")
    for room, base_name in zip(rooms, options["names"]):
        try:
            points, curved = geometry.room_outline(
                room, doc.Application.ShortCurveTolerance
            )
            name = unique_name(base_name, names)
            loop = None
            if options["footprint"]:
                loop = geometry.footprint_loop(points, options["offset"])
                corners = geometry.view_corners(geometry.loop_points(loop), view, 0)
            else:
                corners = geometry.view_corners(points, view, options["offset"])
            prepared.append((room, name, loop, corners, curved))
        except Exception as error:
            raise ValueError(
                "Room {} ({}): {}".format(room.Number, room.Id, error)
            ) from error
    return prepared


def create_callouts(doc, view, prepared, template_id=None):
    transaction = DB.Transaction(doc, "Create room callouts")
    if transaction.Start() != DB.TransactionStatus.Started:
        raise RuntimeError("Could not start the room callout transaction.")
    try:
        for room, name, loop, corners, curved in prepared:
            try:
                callout = DB.ViewSection.CreateCallout(
                    doc, view.Id, view.GetTypeId(), corners[0], corners[1]
                )
                callout.Name = name
                if loop is not None:
                    doc.Regenerate()
                    manager = callout.GetCropRegionShapeManager()
                    if not manager.CanHaveShape or not manager.IsCropRegionShapeValid(loop):
                        raise ValueError("Revit cannot use this footprint as a crop.")
                    manager.SetCropShape(loop)
                if template_id is not None:
                    if not callout.IsValidViewTemplate(template_id):
                        raise ValueError("The chosen view template is not valid for this callout.")
                    callout.ViewTemplateId = template_id
            except Exception as error:
                raise ValueError(
                    "Room {} ({}): {}".format(room.Number, room.Id, error)
                ) from error
        status = transaction.Commit()
        if status != DB.TransactionStatus.Committed:
            raise RuntimeError("The room callout transaction did not commit: {}.".format(status))
    except Exception:
        if transaction.GetStatus() == DB.TransactionStatus.Started:
            transaction.RollBack()
        raise


def main():
    doc, uidoc = revit.doc, revit.uidoc
    if doc is None or uidoc is None or doc.IsFamilyDocument:
        raise ValueError("Open a project and activate a plan view.")
    view = doc.ActiveView
    if view.ViewType not in (
        DB.ViewType.FloorPlan, DB.ViewType.EngineeringPlan, DB.ViewType.CeilingPlan
    ):
        raise ValueError(
            "Use a floor, engineering/structural, or ceiling plan. "
            "Revit does not support creating callouts in area plans."
        )
    rooms = selected_rooms(uidoc, doc)
    if not rooms:
        return
    options = options_dialog(doc, __revit__, view, rooms)
    if options is None:
        return
    prepared = prepare_rooms(doc, view, rooms, options)
    create_callouts(doc, view, prepared, options["template_id"])
    approximated = sum(1 for item in prepared if item[4])
    message = "Created {} room callout(s).".format(len(prepared))
    if approximated:
        message += "\n{} room(s) had curved boundaries approximated.".format(approximated)
    alert(message)


try:
    main()
except OperationCanceledException:
    pass
except Exception as error:
    traceback.print_exc()
    alert("Room callouts could not be completed.\n\n{}".format(error), True)
