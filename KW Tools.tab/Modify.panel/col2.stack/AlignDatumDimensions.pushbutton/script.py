# -*- coding: utf-8 -*-
__title__ = "Align Datum Dimensions"
__author__ = "Kent Watson"
__min_revit_ver__ = 2023

import os
import sys
import traceback

from pyrevit import DB, forms, revit, script

SCRIPT_DIR = os.path.dirname(__file__)
if SCRIPT_DIR not in sys.path:
    sys.path.append(SCRIPT_DIR)

import datum_dimension_core as core
from ui import AlignDatumDimensionsWindow, CandidateViewRow


logger = script.get_logger()
TRANSACTION_NAME = "Align Datum Dimensions"


class DatumDimensionError(Exception):
    pass


def _xyz_tuple(value):
    return value.X, value.Y, value.Z


def _datum_reference_data(doc, dimension):
    try:
        references = list(dimension.References)
    except Exception:
        raise DatumDimensionError(
            "The selected dimension does not expose valid references."
        )

    if len(references) < 2:
        raise DatumDimensionError(
            "The dimension must reference at least two grid or level datums."
        )

    ids = []
    names = []
    kinds = set()
    for reference in references:
        element = doc.GetElement(reference.ElementId)
        if isinstance(element, DB.Grid):
            kind = "Grid"
        elif isinstance(element, DB.Level):
            kind = "Level"
        else:
            raise DatumDimensionError(
                "Every reference on the dimension must be a host-model grid or level."
            )
        ids.append(element.UniqueId)
        names.append(element.Name)
        kinds.add(kind)

    if len(kinds) != 1:
        raise DatumDimensionError(
            "Grid and level references cannot be mixed in one dimension."
        )

    return {
        "signature": core.make_signature(ids),
        "datum_type": next(iter(kinds)),
        "names": names,
    }


def _dimension_direction(dimension):
    curve = dimension.Curve
    if curve is None or not hasattr(curve, "Direction"):
        raise DatumDimensionError(
            "Only straight linear dimensions can be aligned."
        )
    return curve.Direction


def _dimension_location_point(dimension):
    try:
        segments = list(dimension.Segments)
    except Exception:
        segments = []
    if segments:
        return segments[0].Origin
    try:
        return dimension.Origin
    except Exception:
        raise DatumDimensionError(
            "The dimension line position cannot be read."
        )


def _validate_source_dimension(uidoc, doc):
    selected_ids = list(uidoc.Selection.GetElementIds())
    if len(selected_ids) != 1:
        raise DatumDimensionError(
            "Select exactly one grid or level dimension in the active view."
        )

    dimension = doc.GetElement(selected_ids[0])
    if not isinstance(dimension, DB.Dimension):
        raise DatumDimensionError(
            "The selected element is not a dimension."
        )
    if dimension.DimensionShape != DB.DimensionShape.Linear:
        raise DatumDimensionError(
            "Select a straight linear dimension. Angular, radial, spot and arc "
            "dimensions are not supported."
        )

    active_view = uidoc.ActiveGraphicalView
    if active_view is None or dimension.View is None:
        raise DatumDimensionError(
            "Open a graphical view containing the source dimension."
        )
    if dimension.View.Id != active_view.Id:
        raise DatumDimensionError(
            "The source dimension must belong to the active view."
        )

    reference_data = _datum_reference_data(doc, dimension)
    direction = _dimension_direction(dimension)
    return dimension, active_view, reference_data, direction


def _same_view_orientation(source_view, target_view):
    return core.orientations_match(
        _xyz_tuple(source_view.ViewDirection),
        _xyz_tuple(target_view.ViewDirection),
        _xyz_tuple(source_view.UpDirection),
        _xyz_tuple(target_view.UpDirection),
    )


def _compatible_view(source_view, target_view):
    if target_view.IsTemplate:
        return False
    if target_view.Id == source_view.Id:
        return False
    if target_view.ViewType != source_view.ViewType:
        return False
    if target_view.Scale != source_view.Scale:
        return False
    return _same_view_orientation(source_view, target_view)


def _is_matching_dimension(doc, dimension, reference_data):
    try:
        if dimension.DimensionShape != DB.DimensionShape.Linear:
            return False
        candidate_data = _datum_reference_data(doc, dimension)
    except Exception:
        return False
    return (
        candidate_data["signature"] == reference_data["signature"]
        and candidate_data["datum_type"] == reference_data["datum_type"]
    )


def _matching_dimensions_by_view(doc, reference_data, view_ids):
    matches = {}
    if not view_ids:
        return matches
    dimensions = (
        DB.FilteredElementCollector(doc)
        .OfClass(DB.Dimension)
        .WhereElementIsNotElementType()
    )
    for dimension in dimensions:
        # Check the cheap owner view first so references are only resolved
        # for dimensions in compatible views.
        try:
            owner_view_id = dimension.OwnerViewId
        except Exception:
            continue
        if owner_view_id not in view_ids:
            continue
        if not _is_matching_dimension(doc, dimension, reference_data):
            continue
        matches.setdefault(owner_view_id, []).append(dimension)
    return matches


def _compatible_views(doc, source_view):
    compatible = []
    views = (
        DB.FilteredElementCollector(doc)
        .OfClass(DB.View)
        .WhereElementIsNotElementType()
    )
    for view in views:
        try:
            if _compatible_view(source_view, view):
                compatible.append(view)
        except Exception:
            continue
    return compatible


def _candidate_rows(doc, source_view, source_dimension, reference_data,
                    source_direction):
    views = _compatible_views(doc, source_view)
    matches_by_view = _matching_dimensions_by_view(
        doc,
        reference_data,
        set(view.Id for view in views),
    )
    rows = []
    for view in views:
        matching = matches_by_view.get(view.Id, [])
        dimension = matching[0] if len(matching) == 1 else None
        has_matching_dimension = bool(matching)
        if not matching:
            status = "No matching dimension"
            ready = False
        elif len(matching) > 1:
            status = "Multiple matching dimensions"
            ready = False
        elif not core.are_parallel(
                _xyz_tuple(source_direction),
                _xyz_tuple(_dimension_direction(dimension))):
            status = "Dimension direction differs"
            ready = False
        elif dimension.Pinned:
            status = "Matching dimension is pinned"
            ready = False
        else:
            translation = _translation(source_dimension, dimension, view)
            if core.is_negligible(_xyz_tuple(translation)):
                status = "Already aligned"
                ready = True
            else:
                status = "Ready"
                ready = True

        rows.append(CandidateViewRow(
            view=view,
            view_type_name=view.ViewType.ToString(),
            scale_label="1 : {}".format(view.Scale),
            status=status,
            dimension=dimension,
            is_ready=ready,
            has_matching_dimension=has_matching_dimension,
        ))

    return rows


def _translation(source_dimension, target_dimension, target_view):
    translation_values = core.dimension_line_translation(
        _xyz_tuple(_dimension_location_point(source_dimension)),
        _xyz_tuple(_dimension_location_point(target_dimension)),
        _xyz_tuple(target_view.ViewDirection),
        _xyz_tuple(_dimension_direction(source_dimension)),
    )
    return DB.XYZ(*translation_values)


def _validate_targets(selected_rows, source_dimension, reference_data):
    doc = revit.doc
    if not source_dimension.IsValidObject:
        raise DatumDimensionError(
            "The source dimension is no longer available."
        )
    for row in selected_rows:
        if not row.View.IsValidObject:
            raise DatumDimensionError(
                "The target view {} is no longer available.".format(
                    row.ViewName
                )
            )
    matches_by_view = _matching_dimensions_by_view(
        doc,
        reference_data,
        set(row.View.Id for row in selected_rows),
    )
    prepared = []
    for row in selected_rows:
        dimension = doc.GetElement(row.Dimension.Id) if row.Dimension else None
        if dimension is None or not dimension.IsValidObject:
            raise DatumDimensionError(
                "A selected target dimension is no longer available."
            )
        current_matches = matches_by_view.get(row.View.Id, [])
        if (
                len(current_matches) != 1
                or current_matches[0].Id != dimension.Id):
            raise DatumDimensionError(
                "The matching dimensions in {} changed after the preview.".format(
                    row.ViewName
                )
            )
        if dimension.Pinned:
            raise DatumDimensionError(
                "The matching dimension in {} is pinned.".format(row.ViewName)
            )
        current_data = _datum_reference_data(doc, dimension)
        if current_data["signature"] != reference_data["signature"]:
            raise DatumDimensionError(
                "The references in {} changed after the preview.".format(
                    row.ViewName
                )
            )
        if not core.are_parallel(
                _xyz_tuple(_dimension_direction(source_dimension)),
                _xyz_tuple(_dimension_direction(dimension))):
            raise DatumDimensionError(
                "The dimension orientation in {} changed after the preview."
                    .format(row.ViewName)
            )
        translation = _translation(source_dimension, dimension, row.View)
        prepared.append((row, dimension, translation))
    return prepared


def _source_label(source_view, reference_data):
    datum_names = ", ".join(reference_data["names"])
    return (
        "Source: {0} | 1 : {1} | {2}s: {3}"
    ).format(
        source_view.Name,
        source_view.Scale,
        reference_data["datum_type"],
        datum_names,
    )


def _run():
    uidoc = revit.uidoc
    doc = revit.doc
    if doc is None or doc.IsFamilyDocument:
        raise DatumDimensionError("Open a project document before running.")
    if int(doc.Application.VersionNumber) < 2023:
        raise DatumDimensionError("Revit 2023 or newer is required.")

    source_dimension, source_view, reference_data, source_direction = (
        _validate_source_dimension(uidoc, doc)
    )
    rows = _candidate_rows(
        doc,
        source_view,
        source_dimension,
        reference_data,
        source_direction,
    )
    if not rows:
        raise DatumDimensionError(
            "No other views at the same scale, type and orientation are available."
        )

    dialog = AlignDatumDimensionsWindow(
        _source_label(source_view, reference_data),
        rows,
    )
    if not dialog.ShowDialog() or not dialog.result:
        return

    prepared = _validate_targets(
        dialog.result,
        source_dimension,
        reference_data,
    )
    moved_count = 0
    unchanged_count = 0
    with revit.Transaction(TRANSACTION_NAME):
        for row, dimension, translation in prepared:
            if core.is_negligible(_xyz_tuple(translation)):
                unchanged_count += 1
                continue
            if not dimension.Location.Move(translation):
                raise DatumDimensionError(
                    "Revit could not move the dimension in {}.".format(
                        row.ViewName
                    )
                )
            moved_count += 1

    forms.alert(
        "Processed {0} dimension(s).\n\nMoved: {1}\nAlready aligned: {2}".format(
            len(prepared),
            moved_count,
            unchanged_count,
        ),
        title=TRANSACTION_NAME,
    )


if __name__ == "__main__":
    try:
        _run()
    except DatumDimensionError as error:
        forms.alert(str(error), title=TRANSACTION_NAME)
    except Exception:
        logger.error(
            "Align Datum Dimensions failed:\n{}",
            traceback.format_exc(),
        )
        forms.alert(
            "The command could not complete. The transaction was rolled back.\n"
            "See the pyRevit log for details.",
            title=TRANSACTION_NAME,
        )
