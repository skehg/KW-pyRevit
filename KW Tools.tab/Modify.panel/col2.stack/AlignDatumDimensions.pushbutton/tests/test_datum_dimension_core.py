import os
import sys
import unittest


SCRIPT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import datum_dimension_core as core


class DatumDimensionCoreTests(unittest.TestCase):
    def test_signature_is_order_independent(self):
        self.assertEqual(
            core.make_signature(("grid-c", "grid-a", "grid-b")),
            core.make_signature(("grid-b", "grid-c", "grid-a")),
        )

    def test_signature_preserves_repeated_references(self):
        self.assertNotEqual(
            core.make_signature(("grid-a", "grid-b")),
            core.make_signature(("grid-a", "grid-a", "grid-b")),
        )

    def test_parallel_accepts_opposite_curve_direction(self):
        self.assertTrue(core.are_parallel((1.0, 0.0, 0.0), (-2.0, 0.0, 0.0)))

    def test_orientation_rejects_opposite_view_normal(self):
        self.assertFalse(core.orientations_match(
            (0.0, 0.0, 1.0),
            (0.0, 0.0, -1.0),
            (0.0, 1.0, 0.0),
            (0.0, 1.0, 0.0),
        ))

    def test_orientation_rejects_rotated_view(self):
        self.assertFalse(core.orientations_match(
            (0.0, 0.0, 1.0),
            (0.0, 0.0, 1.0),
            (0.0, 1.0, 0.0),
            (1.0, 0.0, 0.0),
        ))

    def test_translation_ignores_view_depth(self):
        translation = core.view_plane_translation(
            (10.0, 20.0, 30.0),
            (3.0, 5.0, 70.0),
            (0.0, 0.0, 1.0),
        )
        self.assertEqual(translation, (7.0, 15.0, 0.0))

    def test_translation_supports_non_axis_view_normal(self):
        translation = core.view_plane_translation(
            (4.0, 4.0, 0.0),
            (1.0, 1.0, 0.0),
            (1.0, -1.0, 0.0),
        )
        self.assertEqual(translation, (3.0, 3.0, 0.0))

    def test_line_translation_ignores_dimension_direction_component(self):
        translation = core.dimension_line_translation(
            (12.0, 20.0, 0.0),
            (2.0, 20.0, 0.0),
            (0.0, 0.0, 1.0),
            (1.0, 0.0, 0.0),
        )
        self.assertEqual(translation, (0.0, 0.0, 0.0))

    def test_line_translation_preserves_perpendicular_offset(self):
        translation = core.dimension_line_translation(
            (12.0, 25.0, 0.0),
            (2.0, 20.0, 0.0),
            (0.0, 0.0, 1.0),
            (1.0, 0.0, 0.0),
        )
        self.assertEqual(translation, (0.0, 5.0, 0.0))

    def test_zero_translation_is_negligible(self):
        self.assertTrue(core.is_negligible((0.0, 0.0, 0.0)))
        self.assertFalse(core.is_negligible((0.001, 0.0, 0.0)))


if __name__ == "__main__":
    unittest.main()
