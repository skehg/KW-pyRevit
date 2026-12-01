# -*- coding: utf-8 -*-
import os

import clr
clr.AddReference("PresentationFramework")
clr.AddReference("System.Data")
clr.AddReference("WindowsBase")

from System import Boolean, Int32, String
from System.Data import DataTable
from System.IO import File
from System.Windows.Markup import XamlReader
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
        self.txtSearch.TextChanged += self.on_search_changed
        self.chkShowAllViews.Checked += self.on_show_all_changed
        self.chkShowAllViews.Unchecked += self.on_show_all_changed
        self.btnSelectAll.Click += self.on_select_all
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

    def _refresh_rows(self):
        visible_rows = self._visible_rows()
        table = DataTable()
        table.Columns.Add("RowId", Int32)
        table.Columns.Add("ViewName", String)
        table.Columns.Add("ViewTypeName", String)
        table.Columns.Add("ScaleLabel", String)
        table.Columns.Add("Status", String)
        table.Columns.Add("IsReady", Boolean)
        for row in visible_rows:
            data_row = table.NewRow()
            data_row["RowId"] = next(
                key for key, value in self._rows_by_key.items()
                if value is row
            )
            data_row["ViewName"] = row.ViewName
            data_row["ViewTypeName"] = row.ViewTypeName
            data_row["ScaleLabel"] = row.ScaleLabel
            data_row["Status"] = row.Status
            data_row["IsReady"] = row.IsReady
            table.Rows.Add(data_row)
        self.viewGrid.ItemsSource = table.DefaultView
        ready_count = len([row for row in self._all_rows if row.IsReady])
        matching_count = len([
            row for row in self._all_rows
            if row.HasMatchingDimension
        ])
        hidden_count = len(self._all_rows) - matching_count
        self.txtSummary.Text = (
            "{0} of {1} compatible view(s) shown; {2} ready. "
            "{3} without a match hidden."
        ).format(
            len(visible_rows),
            len(self._all_rows),
            ready_count,
            hidden_count if not bool(self.chkShowAllViews.IsChecked) else 0,
        )

    def on_search_changed(self, sender, args):
        self._refresh_rows()

    def on_show_all_changed(self, sender, args):
        self._refresh_rows()

    def on_select_all(self, sender, args):
        self.viewGrid.SelectedItems.Clear()
        for item in self.viewGrid.Items:
            if bool(item["IsReady"]):
                self.viewGrid.SelectedItems.Add(item)

    def on_apply(self, sender, args):
        selected = []
        for item in self.viewGrid.SelectedItems:
            if bool(item["IsReady"]):
                selected.append(self._rows_by_key[int(item["RowId"])])
        if not selected:
            forms.alert(
                "Select at least one ready target view.",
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
