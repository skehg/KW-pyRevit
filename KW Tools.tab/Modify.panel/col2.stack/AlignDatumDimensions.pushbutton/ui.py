# -*- coding: utf-8 -*-
import os

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("System.Data")
clr.AddReference("WindowsBase")

from System import Boolean, Int32, String
from System.Data import DataTable
from System.IO import File
from System.Windows.Controls import CheckBox
from System.Windows.Input import Key
from System.Windows.Markup import XamlReader
from System.Windows.Media import VisualTreeHelper
from pyrevit import forms


class CandidateViewRow(object):
    def __init__(self, view, view_type_name, scale_label, status, dimension,
                 is_ready, has_matching_dimension=True):
        self.View = view
        self.ViewName = view.Name
        self.ViewTypeName = view_type_name
        self.ScaleLabel = scale_label
        self.Status = status
        self.Dimension = dimension
        self.IsReady = bool(is_ready)
        self.HasMatchingDimension = bool(has_matching_dimension)


class AlignDatumDimensionsWindow(object):
    def __init__(self, source_label, rows):
        xaml_path = os.path.join(os.path.dirname(__file__), "ui.xaml")
        self._window = XamlReader.Parse(File.ReadAllText(xaml_path))
        self.txtSource = self._window.FindName("txtSource")
        self.txtSearch = self._window.FindName("txtSearch")
        self.txtSummary = self._window.FindName("txtSummary")
        self.chkShowAllViews = self._window.FindName("chkShowAllViews")
        self.viewGrid = self._window.FindName("viewGrid")
        self.btnSelectAll = self._window.FindName("btnSelectAll")
        self.btnApply = self._window.FindName("btnApply")

        self.txtSource.Text = source_label
        self._all_rows = sorted(rows, key=lambda row: row.ViewName.lower())
        self._rows_by_key = dict(
            (index, row) for index, row in enumerate(self._all_rows)
        )
        self._result = None
        self._updating_checks = False
        self._table = self._create_table()
        self._table.ColumnChanged += self.on_check_changed
        self.txtSearch.TextChanged += self.on_search_changed
        self.chkShowAllViews.Checked += self.on_show_all_changed
        self.chkShowAllViews.Unchecked += self.on_show_all_changed
        self.btnSelectAll.Click += self.on_select_all
        self.viewGrid.PreviewMouseLeftButtonDown += self.on_grid_mouse_down
        self.viewGrid.PreviewKeyDown += self.on_grid_key_down
        self.btnApply.Click += self.on_apply
        cancel_button = self._window.FindName("btnCancel")
        if cancel_button is not None:
            cancel_button.Click += self.on_cancel
        self._refresh_rows()

    @property
    def Title(self):
        return self._window.Title

    @property
    def result(self):
        return self._result

    def ShowDialog(self):
        return self._window.ShowDialog()

    def Close(self):
        return self._window.Close()

    def _visible_rows(self):
        search = str(self.txtSearch.Text or "").strip().lower()
        show_all = bool(self.chkShowAllViews.IsChecked)
        rows = self._all_rows if show_all else [
            row for row in self._all_rows
            if row.HasMatchingDimension
        ]
        if search:
            rows = [
                row for row in rows
                if search in row.ViewName.lower()
                or search in row.ViewTypeName.lower()
                or search in row.Status.lower()
            ]
        return rows

    def _create_table(self):
        table = DataTable()
        table.Columns.Add("RowId", Int32)
        table.Columns.Add("ViewName", String)
        table.Columns.Add("ViewTypeName", String)
        table.Columns.Add("ScaleLabel", String)
        table.Columns.Add("Status", String)
        table.Columns.Add("IsReady", Boolean)
        table.Columns.Add("IsChecked", Boolean)
        for key, row in sorted(self._rows_by_key.items()):
            data_row = table.NewRow()
            data_row["RowId"] = key
            data_row["ViewName"] = row.ViewName
            data_row["ViewTypeName"] = row.ViewTypeName
            data_row["ScaleLabel"] = row.ScaleLabel
            data_row["Status"] = row.Status
            data_row["IsReady"] = row.IsReady
            data_row["IsChecked"] = False
            table.Rows.Add(data_row)
        return table

    def _refresh_rows(self):
        visible_rows = self._visible_rows()
        visible_ids = set(id(row) for row in visible_rows)
        keys = [
            str(key) for key, row in self._rows_by_key.items()
            if id(row) in visible_ids
        ]
        self._table.DefaultView.RowFilter = (
            "RowId IN ({})".format(",".join(keys)) if keys else "1 = 0"
        )
        self.viewGrid.ItemsSource = self._table.DefaultView
        self._update_summary()

    def _update_summary(self):
        ready_count = len([row for row in self._all_rows if row.IsReady])
        matching_count = len([
            row for row in self._all_rows
            if row.HasMatchingDimension
        ])
        hidden_count = len(self._all_rows) - matching_count
        self.txtSummary.Text = (
            "{0} of {1} compatible view(s) shown; {2} ready; {4} checked. "
            "{3} without a match hidden."
        ).format(
            self._table.DefaultView.Count,
            len(self._all_rows),
            ready_count,
            hidden_count if not bool(self.chkShowAllViews.IsChecked) else 0,
            len(self._checked_rows()),
        )

    def _checked_rows(self):
        # DataRowCollection enumeration fails in the deployed IronPython runtime.
        return [
            self._rows_by_key[int(item["RowId"])]
            for item in (
                self._table.Rows[index]
                for index in range(self._table.Rows.Count)
            )
            if bool(item["IsReady"]) and bool(item["IsChecked"])
        ]

    def _set_checked(self, items, value):
        self._updating_checks = True
        try:
            for item in items:
                if bool(item["IsReady"]):
                    item["IsChecked"] = value
        finally:
            self._updating_checks = False
        self._update_summary()

    def _toggle_item(self, item):
        selected = list(self.viewGrid.SelectedItems)
        items = selected if item in selected else [item]
        self._set_checked(items, not bool(item["IsChecked"]))

    def on_check_changed(self, sender, args):
        if not self._updating_checks and args.Column.ColumnName == "IsChecked":
            self._update_summary()

    def on_grid_mouse_down(self, sender, args):
        source = args.OriginalSource
        while source is not None and source != self.viewGrid:
            if isinstance(source, CheckBox):
                item = source.DataContext
                if item is not None and bool(item["IsReady"]):
                    # Consume the gesture before DataGrid collapses the range.
                    args.Handled = True
                    self._toggle_item(item)
                return
            source = VisualTreeHelper.GetParent(source)

    def on_grid_key_down(self, sender, args):
        if args.Key == Key.Space and self.viewGrid.CurrentItem is not None:
            args.Handled = True
            self._toggle_item(self.viewGrid.CurrentItem)

    def on_search_changed(self, sender, args):
        self._refresh_rows()

    def on_show_all_changed(self, sender, args):
        self._refresh_rows()

    def on_select_all(self, sender, args):
        self.viewGrid.SelectedItems.Clear()
        for item in self.viewGrid.Items:
            if bool(item["IsReady"]):
                self.viewGrid.SelectedItems.Add(item)
        self._set_checked(list(self.viewGrid.SelectedItems), True)

    def on_apply(self, sender, args):
        selected = self._checked_rows()
        if not selected:
            forms.alert(
                "Tick at least one ready target view.",
                title="Align Datum Dimensions",
            )
            return
        self._result = selected
        self._window.DialogResult = True
        self._window.Close()

    def on_cancel(self, sender, args):
        self._result = None
        self._window.DialogResult = False
        self._window.Close()
