import importlib.util
import math
import pathlib
import sys
import types
import unittest
from unittest import mock


class Point:
    def __init__(self, x, y, z=0):
        self.X, self.Y, self.Z = x, y, z

    def __add__(self, other):
        return Point(self.X + other.X, self.Y + other.Y, self.Z + other.Z)

    def __sub__(self, other):
        return Point(self.X - other.X, self.Y - other.Y, self.Z - other.Z)

    def __mul__(self, value):
        return Point(self.X * value, self.Y * value, self.Z * value)

    def DotProduct(self, other):
        return self.X * other.X + self.Y * other.Y + self.Z * other.Z

    def DistanceTo(self, other):
        delta = self - other
        return math.sqrt(delta.DotProduct(delta))


class Line:
    def __init__(self, start, end):
        self.start, self.end = start, end

    def Tessellate(self):
        return [self.start, self.end]


class Segment:
    def __init__(self, start, end):
        self.curve = Line(start, end)

    def GetCurve(self):
        return self.curve


class Options:
    def Dispose(self):
        pass


class Room:
    def __init__(self, loops):
        self.loops = loops

    def GetBoundarySegments(self, options):
        return self.loops


def segments(coords):
    points = [Point(*xy) for xy in coords]
    return [Segment(a, b) for a, b in zip(points, points[1:] + points[:1])]


def polygon(coords):
    return [Point(*xy) for xy in coords]


stub = types.ModuleType("pyrevit")
stub.DB = types.SimpleNamespace(Line=Line, SpatialElementBoundaryOptions=Options)
previous = sys.modules.get("pyrevit")
sys.modules["pyrevit"] = stub
try:
    path = pathlib.Path(__file__).resolve().parents[1] / "geometry.py"
    spec = importlib.util.spec_from_file_location("room_callout_geometry", path)
    geometry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(geometry)
finally:
    if previous is None:
        del sys.modules["pyrevit"]
    else:
        sys.modules["pyrevit"] = previous


class GeometryTests(unittest.TestCase):
    def test_rectangle_uses_view_axes_and_offset(self):
        view = types.SimpleNamespace(RightDirection=Point(0, 1), UpDirection=Point(-1, 0))
        points = [Point(0, 0), Point(4, 0), Point(4, 2), Point(0, 2)]
        low, high = geometry.view_corners(points, view, 1)
        self.assertEqual((low.X, low.Y), (5, -1))
        self.assertEqual((high.X, high.Y), (-1, 3))

    def test_outer_loop_selected_with_inner_hole(self):
        outer = segments([(0, 0), (6, 0), (6, 6), (0, 6)])
        hole = segments([(1, 1), (2, 1), (2, 2), (1, 2)])
        points, curved = geometry.room_outline(Room([hole, outer]), 0.001)
        self.assertEqual(abs(geometry._area(points)), 36)
        self.assertFalse(curved)

    def test_disconnected_boundaries_are_rejected(self):
        first = segments([(0, 0), (4, 0), (4, 4), (0, 4)])
        second = segments([(6, 0), (8, 0), (8, 2), (6, 2)])
        with self.assertRaisesRegex(ValueError, "disconnected"):
            geometry.room_outline(Room([first, second]), 0.001)

    def test_short_segments_are_rejected(self):
        loop = segments([(0, 0), (0.0001, 0), (1, 1), (0, 1)])
        with self.assertRaisesRegex(ValueError, "shorter"):
            geometry.room_outline(Room([loop]), 0.001)

    def test_self_intersections_and_overlapping_adjacent_edges_are_rejected(self):
        bow = polygon([(0, 0), (4, 4), (0, 4), (4, 0), (5, 1)])
        retrace = polygon([(0, 0), (4, 0), (2, 0), (2, 4), (0, 4)])
        self.assertFalse(geometry._simple(bow, 0.001))
        self.assertFalse(geometry._simple(retrace, 0.001))

    def test_offset_validation_checks_full_clearance_and_containment(self):
        source = polygon([(0, 0), (4, 0), (4, 4), (0, 4)])
        full = polygon([(-1, -1), (5, -1), (5, 5), (-1, 5)])
        too_small = polygon([(-0.5, -1), (5, -1), (5, 5), (-0.5, 5)])
        disjoint = polygon([(10, 10), (15, 10), (15, 15), (10, 15)])
        self.assertTrue(geometry._valid_offset(full, source, 1, 0.001))
        self.assertFalse(geometry._valid_offset(too_small, source, 1, 0.001))
        self.assertFalse(geometry._valid_offset(disjoint, source, 1, 0.001))

    def test_room_outline_retains_application_tolerance(self):
        points, _ = geometry.room_outline(
            Room([segments([(0, 0), (4, 0), (4, 4), (0, 4)])]), 0.003
        )
        self.assertEqual(points.short_curve_tolerance, 0.003)

    def test_area_is_stable_far_from_the_origin(self):
        points = polygon([(1e9, 1e9), (1e9 + 4, 1e9),
                          (1e9 + 4, 1e9 + 3), (1e9, 1e9 + 3)])
        self.assertEqual(geometry._area(points), 12)

    def test_non_revit_offset_errors_are_not_hidden(self):
        source = polygon([(0, 0), (4, 0), (4, 4), (0, 4)])
        exceptions = types.ModuleType("Autodesk.Revit.Exceptions")
        exceptions.ArgumentException = type("ArgumentException", (Exception,), {})
        exceptions.InternalException = type("InternalException", (Exception,), {})
        exceptions.InvalidOperationException = type("InvalidOperationException", (Exception,), {})
        curves = types.SimpleNamespace(CreateViaOffset=mock.Mock(side_effect=RuntimeError("unexpected")))
        with mock.patch.dict(sys.modules, {"Autodesk.Revit.Exceptions": exceptions}), \
             mock.patch.object(geometry.DB, "CurveLoop", curves, create=True), \
             mock.patch.object(geometry.DB, "XYZ", types.SimpleNamespace(BasisZ=1), create=True), \
             mock.patch.object(geometry, "_make_loop", return_value="original"), \
             mock.patch.object(geometry, "_expanded_outline") as expand:
            with self.assertRaisesRegex(RuntimeError, "unexpected"):
                geometry.footprint_loop(source, 1)
            expand.assert_not_called()

    def test_invalid_offsets_and_empty_footprints_fail_explicitly(self):
        for offset in (-1, float("nan"), float("inf")):
            with self.subTest(offset=offset):
                with self.assertRaisesRegex(ValueError, "finite and non-negative"):
                    geometry.footprint_loop([], offset)
        with self.assertRaisesRegex(ValueError, "simple usable"):
            geometry.footprint_loop([], 0)

    def test_zero_offset_preserves_original_loop(self):
        source = polygon([(0, 0), (4, 0), (4, 4), (0, 4)])
        with mock.patch.object(geometry, "_make_loop", return_value="original"):
            self.assertEqual(geometry.footprint_loop(source, 0), "original")

    def test_failed_or_self_intersecting_native_offset_uses_full_expansion(self):
        source = polygon([(0, 0), (4, 0), (4, 4), (0, 4)])
        expanded = polygon([(-1, -1), (5, -1), (5, 5), (-1, 5)])
        invalid = polygon([(-1, -1), (5, 5), (-1, 5), (5, -1)])
        exceptions = types.ModuleType("Autodesk.Revit.Exceptions")
        exceptions.ArgumentException = type("ArgumentException", (Exception,), {})
        exceptions.InternalException = type("InternalException", (Exception,), {})
        exceptions.InvalidOperationException = type("InvalidOperationException", (Exception,), {})
        for native in ("invalid", "throws"):
            with self.subTest(native=native):
                def create_offset(*args):
                    if native == "throws":
                        raise exceptions.InternalException("offset failed")
                    return "candidate"

                curves = types.SimpleNamespace(CreateViaOffset=create_offset)
                with mock.patch.dict(sys.modules, {"Autodesk.Revit.Exceptions": exceptions}), \
                     mock.patch.object(geometry.DB, "CurveLoop", curves, create=True), \
                     mock.patch.object(geometry.DB, "XYZ", types.SimpleNamespace(BasisZ=1), create=True), \
                     mock.patch.object(geometry, "_make_loop", side_effect=["original", "expanded"]), \
                     mock.patch.object(geometry, "loop_points", return_value=invalid), \
                     mock.patch.object(geometry, "_expanded_outline", return_value=expanded) as expand:
                    self.assertEqual(geometry.footprint_loop(source, 1), "expanded")
                    expand.assert_called_once_with(source, 1)

    def test_valid_native_offset_is_preserved_and_bad_expansion_is_an_error(self):
        source = polygon([(0, 0), (4, 0), (4, 4), (0, 4)])
        good = polygon([(-1, -1), (5, -1), (5, 5), (-1, 5)])
        bad = polygon([(-0.5, -1), (5, -1), (5, 5), (-0.5, 5)])
        exceptions = types.ModuleType("Autodesk.Revit.Exceptions")
        exceptions.ArgumentException = type("ArgumentException", (Exception,), {})
        exceptions.InternalException = type("InternalException", (Exception,), {})
        exceptions.InvalidOperationException = type("InvalidOperationException", (Exception,), {})
        curves = types.SimpleNamespace(CreateViaOffset=lambda *args: "candidate")
        with mock.patch.dict(sys.modules, {"Autodesk.Revit.Exceptions": exceptions}), \
             mock.patch.object(geometry.DB, "CurveLoop", curves, create=True), \
             mock.patch.object(geometry.DB, "XYZ", types.SimpleNamespace(BasisZ=1), create=True), \
             mock.patch.object(geometry, "_make_loop", return_value="original"), \
             mock.patch.object(geometry, "loop_points", return_value=good), \
             mock.patch.object(geometry, "_expanded_outline") as expand:
            self.assertEqual(geometry.footprint_loop(source, 1), "candidate")
            expand.assert_not_called()
        with mock.patch.dict(sys.modules, {"Autodesk.Revit.Exceptions": exceptions}), \
             mock.patch.object(geometry.DB, "CurveLoop", curves, create=True), \
             mock.patch.object(geometry.DB, "XYZ", types.SimpleNamespace(BasisZ=1), create=True), \
             mock.patch.object(geometry, "_make_loop", return_value="original"), \
             mock.patch.object(geometry, "loop_points", return_value=bad), \
             mock.patch.object(geometry, "_expanded_outline", return_value=bad):
            with self.assertRaisesRegex(ValueError, "requested offset"):
                geometry.footprint_loop(source, 1)


if __name__ == "__main__":
    unittest.main()
