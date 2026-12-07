import os
import sys
import unittest


SCRIPT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

try:
    import clr
except ImportError:
    clr = None

if clr is not None:
    import ui
    from System.Windows import Rect, Size
    from System.Windows.Controls import CheckBox
    from System.Windows.Input import Key, Mouse, MouseButton, MouseButtonEventArgs
    from System.Windows.Media import VisualTreeHelper


class ViewStub(object):
    def __init__(self, name):
        self.Name = name


class EventStub(object):
    def __init__(self, source=None, key=None):
        self.OriginalSource = source
        self.Key = key
        self.Handled = False


class WindowStub(object):
    def __init__(self):
        self.DialogResult = None
        self.closed = False

    def Close(self):
        self.closed = True


@unittest.skipIf(clr is None, "Requires the Revit WPF/IronPython runtime")
class ViewCheckboxTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            ui.CandidateViewRow(
                ViewStub(name), "FloorPlan", "1 : 100",
                "Ready" if ready else "Blocked", None, ready, match
            )
            for name, ready, match in [
                ("Alpha", True, True),
                ("Beta", True, True),
                ("Gamma", True, True),
                ("Pinned", False, True),
                ("Unmatched", False, False),
            ]
        ]
        self.dialog = ui.AlignDatumDimensionsWindow("Test source", self.rows)
        self.addCleanup(self.dialog.Close)

    def items(self):
        return list(self.dialog.viewGrid.Items)

    def select(self, items):
        selected = self.dialog.viewGrid.SelectedItems
        selected.Clear()
        for item in items:
            selected.Add(item)

    def click_checkbox(self, item):
        checkbox = CheckBox()
        checkbox.DataContext = item
        event = EventStub(source=checkbox)
        self.dialog.on_grid_mouse_down(None, event)
        self.assertTrue(event.Handled)

    def checked_names(self):
        return [row.ViewName for row in self.dialog._checked_rows()]

    def test_checkbox_ticks_and_unticks_highlighted_range(self):
        items = self.items()
        self.select(items[:2])
        self.click_checkbox(items[0])
        self.assertEqual(self.checked_names(), ["Alpha", "Beta"])
        self.assertEqual(list(self.dialog.viewGrid.SelectedItems), items[:2])
        self.click_checkbox(items[1])
        self.assertEqual(self.checked_names(), [])

    def test_real_checkbox_binding_and_tunneled_mouse_event(self):
        grid = self.dialog.viewGrid
        grid.Measure(Size(780, 350))
        grid.Arrange(Rect(0, 0, 780, 350))
        grid.UpdateLayout()
        self.select(self.items()[:2])

        def find_checkbox(node):
            if isinstance(node, CheckBox):
                return node
            for index in range(VisualTreeHelper.GetChildrenCount(node)):
                checkbox = find_checkbox(VisualTreeHelper.GetChild(node, index))
                if checkbox is not None:
                    return checkbox

        checkbox = find_checkbox(
            grid.ItemContainerGenerator.ContainerFromIndex(0)
        )
        self.assertIsNotNone(checkbox)
        for expected in (True, False):
            event = MouseButtonEventArgs(
                Mouse.PrimaryDevice, 0, MouseButton.Left
            )
            event.RoutedEvent = Mouse.PreviewMouseDownEvent
            checkbox.RaiseEvent(event)
            grid.UpdateLayout()
            self.assertTrue(event.Handled)
            self.assertEqual(bool(checkbox.IsChecked), expected)
            self.assertEqual(
                self.checked_names(), ["Alpha", "Beta"] if expected else []
            )
            self.assertEqual(grid.SelectedItems.Count, 2)

    def test_checkbox_outside_highlighted_range_only_changes_clicked_view(self):
        items = self.items()
        self.select(items[:2])
        self.click_checkbox(items[2])
        self.assertEqual(self.checked_names(), ["Gamma"])
        self.assertEqual(list(self.dialog.viewGrid.SelectedItems), items[:2])

    def test_space_ticks_and_unticks_range_with_mixed_checked_state(self):
        items = self.items()
        self.click_checkbox(items[0])
        self.select(items[:2])
        self.dialog.viewGrid.CurrentItem = items[1]
        event = EventStub(key=Key.Space)
        self.dialog.on_grid_key_down(None, event)
        self.assertTrue(event.Handled)
        self.assertEqual(self.checked_names(), ["Alpha", "Beta"])
        self.dialog.on_grid_key_down(None, EventStub(key=Key.Space))
        self.assertEqual(self.checked_names(), [])
        self.dialog.on_grid_key_down(None, EventStub(key=Key.Space))
        self.assertEqual(self.checked_names(), ["Alpha", "Beta"])

    def test_checks_survive_search_empty_results_and_show_all(self):
        self.dialog.on_select_all(None, None)
        self.assertEqual(self.checked_names(), ["Alpha", "Beta", "Gamma"])
        self.dialog.txtSearch.Text = "Alpha"
        self.assertEqual(len(self.items()), 1)
        self.click_checkbox(self.items()[0])
        self.dialog.txtSearch.Text = "No such view"
        self.assertEqual(len(self.items()), 0)
        self.dialog.chkShowAllViews.IsChecked = True
        self.dialog.txtSearch.Text = ""
        self.assertEqual(len(self.items()), 5)
        self.assertEqual(self.checked_names(), ["Beta", "Gamma"])
        self.assertIn("2 checked", self.dialog.txtSummary.Text)

    def test_tick_all_only_checks_visible_ready_views(self):
        self.dialog.txtSearch.Text = "Beta"
        self.dialog.on_select_all(None, None)
        self.dialog.txtSearch.Text = ""
        self.dialog.chkShowAllViews.IsChecked = True
        self.dialog.on_select_all(None, None)
        self.assertEqual(self.checked_names(), ["Alpha", "Beta", "Gamma"])
        self.assertFalse(bool(self.items()[3]["IsChecked"]))
        self.assertFalse(bool(self.items()[4]["IsChecked"]))

    def test_apply_uses_checked_views_including_hidden_not_highlighted(self):
        self.click_checkbox(self.items()[0])
        self.dialog.txtSearch.Text = "Beta"
        self.select(self.items())
        window = self.dialog._window
        self.dialog._window = WindowStub()
        try:
            self.dialog.on_apply(None, None)
            self.assertEqual(
                [row.ViewName for row in self.dialog.result], ["Alpha"]
            )
            self.assertTrue(self.dialog._window.DialogResult)
            self.dialog.on_cancel(None, None)
            self.assertIsNone(self.dialog.result)
            self.assertFalse(self.dialog._window.DialogResult)
        finally:
            self.dialog._window = window

    def test_apply_without_checks_alerts_and_keeps_window_open(self):
        alerts = []
        original_alert = ui.forms.alert
        ui.forms.alert = lambda message, **kwargs: alerts.append(message)
        try:
            self.select(self.items()[:2])
            self.dialog.on_apply(None, None)
            self.assertIsNone(self.dialog.result)
            self.assertEqual(alerts, ["Tick at least one ready target view."])
        finally:
            ui.forms.alert = original_alert


if __name__ == "__main__":
    unittest.main()
