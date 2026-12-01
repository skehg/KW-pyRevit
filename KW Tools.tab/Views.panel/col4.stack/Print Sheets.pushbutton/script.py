# -*- coding: utf-8 -*-
# pylint: disable=unused-argument,too-many-lines
# pylint: disable=missing-function-docstring,missing-class-docstring
__title__ = "Print Sheets"
__min_revit_ver__ = 2020
__version__ = 1.0
__beta__ = True
__doc__ = """Date    = 18.11.2026

Print sheets in order from a sheet index.

Note:
When using the `Combine into one file` option
in Revit 2022 and earlier,
the tool adds non-printable character u'\u200e'
(Left-To-Right Mark) at the start of the sheet names
to push Revit's internal printing engine to sort
the sheets correctly per the drawing index order.

Make sure your drawings indices consider this
when filtering for sheet numbers.

Shift-Click:
Shift-Clicking the tool will remove all
non-printable characters from the sheet numbers,
in case an error in the tool causes these characters
to remain.
"""

# pylint: disable=import-error,invalid-name,broad-except,superfluous-parens
import re
import os.path as op
import codecs
import os
import datetime
import locale
import json
from collections import namedtuple

from pyrevit import HOST_APP, EXEC_PARAMS
from pyrevit import framework
from pyrevit.framework import Windows, Drawing, ObjectModel, Forms, List
from pyrevit import coreutils
from pyrevit import forms
from pyrevit import revit, DB
from pyrevit import script
from pyrevit.compat import get_elementid_value_func
from Autodesk.Revit.Exceptions import InvalidOperationException
import clr
clr.AddReference("PresentationCore")
clr.AddReference("PresentationFramework")
clr.AddReference("WindowsBase")
from System import Enum
from System.Windows.Data import CollectionViewSource
from System.Windows.Controls import DataGridColumn
from System.ComponentModel import SortDescription
from System.Diagnostics import Process
from System.Windows import Visibility


get_elementid_value = get_elementid_value_func()

logger = script.get_logger()
config = script.get_config()


class PrintSheetsSettingsStore(object):
    DEFAULT_NAMING_FORMATS = {
        "0001 A1.00 1ST FLOOR PLAN.pdf": "{index} {number} {name}.pdf",
        "0001_A1.00_1ST FLOOR PLAN.pdf": "{index}_{number}_{name}.pdf",
        "0001-A1.00-1ST FLOOR PLAN.pdf": "{index}-{number}-{name}.pdf",
    }

    def __init__(self, legacy_config):
        self.legacy_config = legacy_config
        appdata_dir = os.environ.get("APPDATA", "")
        self.folder = os.path.join(appdata_dir, "pyRevit", "PrintSheets")
        self.path = os.path.join(self.folder, "config.json")
        self.data = self._load()
        self._migrate_legacy()

    def _load(self):
        if not os.path.exists(self.path):
            return {}
        try:
            with open(self.path, "r") as config_file:
                data = json.load(config_file)
                return data if isinstance(data, dict) else {}
        except Exception as error:
            logger.warning("Could not load Print Sheets settings: %s", error)
            return {}

    def _migrate_legacy(self):
        changed = False
        for key in ("namingformats", "issueoutput"):
            if key in self.data:
                continue
            legacy_value = self.legacy_config.get_option(key, None)
            if legacy_value is not None:
                self.data[key] = legacy_value
                changed = True
        naming_formats = self.data.get("namingformats")
        if not isinstance(naming_formats, dict) or not naming_formats:
            self.data["namingformats"] = dict(
                self.DEFAULT_NAMING_FORMATS
            )
            changed = True
        if changed:
            self.save()

        removed_legacy = False
        for key in ("namingformats", "issueoutput"):
            if self.legacy_config.has_option(key):
                self.legacy_config.remove_option(key)
                removed_legacy = True
        if changed or removed_legacy:
            script.save_config()

    def get_option(self, key, default_value=None):
        return self.data.get(key, default_value)

    def set_option(self, key, value):
        self.data[key] = value
        self.save()

    def save(self):
        try:
            if not os.path.exists(self.folder):
                os.makedirs(self.folder)
            with open(self.path, "w") as config_file:
                json.dump(self.data, config_file, indent=2, sort_keys=True)
        except Exception as error:
            logger.warning("Could not save Print Sheets settings: %s", error)


settings_store = PrintSheetsSettingsStore(config)


class ListSortDirection(object):
    """Resolve the sort enum across .NET Framework and .NET 8 Revit hosts."""
    _enum_type = clr.GetClrType(DataGridColumn).GetProperty(
        "SortDirection"
    ).PropertyType.GetGenericArguments()[0]
    Ascending = Enum.Parse(_enum_type, "Ascending")
    Descending = Enum.Parse(_enum_type, "Descending")


# Non Printable Char
NPC = u"\u200e"  # fmt: skip
INDEX_FORMAT = "{{:0{digits}}}"


EXPORT_ENCODING = "utf_8"

IS_REVIT_2022_OR_NEWER = HOST_APP.is_newer_than(2021)

STANDARD_PAPER_FORMATS = (
    'ANSI_A', 'ANSI_B', 'ANSI_C', 'ANSI_D', 'ANSI_E',
    'ARCH_A', 'ARCH_B', 'ARCH_C', 'ARCH_D',
    'ARCH_E', 'ARCH_E1', 'ARCH_E2', 'ARCH_E3',
    'ISO_A0', 'ISO_A1', 'ISO_A2', 'ISO_A3', 'ISO_A4',
    'ISO_B1', 'ISO_B2', 'ISO_B3', 'ISO_B4',
    )

PAPER_FORMAT_ALIASES = {
    'LETTER': 'ANSI_A',
    'USLETTER': 'ANSI_A',
    'TABLOID': 'ANSI_B',
    'LEDGER': 'ANSI_B',
    }

MM_PER_INCH = 25.4
CM_TO_MM = 10.0

STANDARD_PAPER_SIZES_MM = {
    'ANSI_A': (215.9, 279.4),
    'ANSI_B': (279.4, 431.8),
    'ANSI_C': (431.8, 558.8),
    'ANSI_D': (558.8, 863.6),
    'ANSI_E': (863.6, 1117.6),
    'ARCH_A': (228.6, 304.8),
    'ARCH_B': (304.8, 457.2),
    'ARCH_C': (457.2, 609.6),
    'ARCH_D': (609.6, 914.4),
    'ARCH_E': (914.4, 1219.2),
    'ARCH_E1': (762.0, 1066.8),
    'ARCH_E2': (660.4, 965.2),
    'ARCH_E3': (685.8, 990.6),
    'ISO_A0': (841.0, 1189.0),
    'ISO_A1': (594.0, 841.0),
    'ISO_A2': (420.0, 594.0),
    'ISO_A3': (297.0, 420.0),
    'ISO_A4': (210.0, 297.0),
    'ISO_B1': (707.0, 1000.0),
    'ISO_B2': (500.0, 707.0),
    'ISO_B3': (353.0, 500.0),
    'ISO_B4': (250.0, 353.0),
    }

PAPER_SIZE_TOLERANCE_MM = 3.0

WARNED_PAPER_SIZES = set()


AvailableDoc = namedtuple("AvailableDoc", ["name", "hash", "linked"])

NamingFormatter = namedtuple("NamingFormatter", ["template", "desc"])

SheetRevision = namedtuple("SheetRevision", ["number", "desc", "date", "sequence", "is_set"])
UNSET_REVISION = SheetRevision(number=None, desc=None, date=None, sequence=None, is_set=False)

TitleBlockPrintSettings = namedtuple(
    "TitleBlockPrintSettings", ["psettings", "set_by_param"]
)


class PrintUtils:
    """Utility functions for printing and exporting sheets."""

    @staticmethod
    def get_doc():
        return revit.doc

    @staticmethod
    def get_dir():
        return os.path.join(os.path.expanduser("~"), "Desktop", "pyRevit Print Folder")

    @staticmethod
    def get_folder(task="_PDF"):
        dateStamp = datetime.datetime.today().strftime("%y%m%d")
        timeStamp = datetime.datetime.today().strftime("%H%M%S")
        return dateStamp + "_" + timeStamp + task

    @staticmethod
    def ensure_dir(dp):
        if not os.path.exists(dp):
            os.makedirs(dp)
        return dp

    @staticmethod
    def sanitize_path_component(value, fallback="Unknown"):
        value = re.sub(r'[<>:"/\\|?*]', "-", (value or "").strip())
        value = re.sub(r"\s+", " ", value).strip(" .")
        return value or fallback

    @staticmethod
    def format_issue_date(date_format):
        now = datetime.datetime.today()
        formats = {
            "YYMMDD": "%y%m%d",
            "YYYYMMDD": "%Y%m%d",
            "DDMMYY": "%d%m%y",
            "MMDDYY": "%m%d%y",
        }
        return now.strftime(formats.get(date_format, "%y%m%d"))

    @staticmethod
    def resolve_extension_token(template, export_format):
        mode = {
            "PDF": "pdf",
            "DWG": "dwg",
            "BOTH": "both",
        }.get(export_format, "pdf")

        substitution_pattern = r"\{ext\|sub\(([^}]*)\)\}"

        def replace_substitution(match):
            mappings = {}
            for mapping in match.group(1).split(","):
                if "=" not in mapping:
                    continue
                key, value = mapping.split("=", 1)
                mappings[key.strip().lower()] = value.strip()
            replacement = mappings.get(mode)
            if replacement is None:
                if mode == "pdf":
                    return mappings.get("pdf", "")
                if mode == "dwg":
                    return mappings.get("dwg", "")
                return mappings.get("both", "")
            return PrintUtils.sanitize_path_component(replacement, "")

        resolved = re.sub(substitution_pattern, replace_substitution, template)
        resolved = re.sub(
            r"\{ext\}",
            "pdf" if mode == "pdf" else "dwg" if mode == "dwg" else "",
            resolved,
        )
        has_extension_token = bool(
            re.search(substitution_pattern, template)
            or re.search(r"\{ext\}", template)
        )
        return resolved, has_extension_token

    @staticmethod
    def open_dir(dp):
        try:
            os.startfile(dp)
        except Exception:
            pass
        return dp

    @staticmethod
    def paper_dimensions_mm(name):
        """Read a paper size's measurements out of its name, in millimeters.

        Print drivers may include units after either dimension. Returns None
        when the name carries no usable pair of measurements.
        """
        text = (name or '').lower().replace(u'\u00d7', 'x').replace(',', '.')
        unit = (
            u'(mm[.]?|cm[.]?|millimet(?:er|re)s?[.]?|'
            u'centimet(?:er|re)s?[.]?|in(?:ch(?:es)?)?[.]?|["\u2033])?'
            )
        found = re.search(
            r'(\d+(?:\.\d+)?)[\s_]*' + unit + r'[\s_]*x[\s_]*'
            r'(\d+(?:\.\d+)?)[\s_]*' + unit,
            text)
        if not found:
            return None
        width, height = float(found.group(1)), float(found.group(3))
        if width <= 0 or height <= 0:
            return None
        recognized_units = [
            found.group(2), found.group(4)
            ]
        recognized_units = [item for item in recognized_units if item]
        if recognized_units:
            scales = [
                PrintUtils._paper_unit_scale(item)
                for item in recognized_units
                ]
            if any(value != scales[0] for value in scales):
                return None
            scale = scales[0]
        else:
            scale = 1.0 if max(width, height) >= 100 else MM_PER_INCH
        scaled_width, scaled_height = width * scale, height * scale
        return min(scaled_width, scaled_height), max(scaled_width, scaled_height)

    @staticmethod
    def _paper_unit_scale(unit):
        if unit.startswith('mm') or unit.startswith('millim'):
            return 1.0
        if unit.startswith('cm') or unit.startswith('centim'):
            return CM_TO_MM
        return MM_PER_INCH

    @staticmethod
    def paper_format_name(name):
        """Return the standard format a paper size's name refers to."""
        key = re.sub(r'[^A-Z0-9]', '', (name or '').upper())
        if not key:
            return None
        key = key.replace('ARCHITECTURE', 'ARCH')
        if key.endswith('SHEET'):
            key = key[:-len('SHEET')]
        key = PAPER_FORMAT_ALIASES.get(key, key).replace('_', '')
        keys = {key}
        if key not in {'A', 'B', 'C', 'D', 'E'}:
            keys.update(('ISO' + key, 'ANSI' + key, 'ARCH' + key))
        for member in STANDARD_PAPER_FORMATS:
            if member.replace('_', '') in keys:
                return member
        return None

    @staticmethod
    def paper_format_size(name):
        """Return the standard format a paper size's measurements match."""
        dims = PrintUtils.paper_dimensions_mm(name)
        if not dims:
            return None
        width, height = dims
        for member in STANDARD_PAPER_FORMATS:
            standard = STANDARD_PAPER_SIZES_MM.get(member)
            if standard \
                    and abs(standard[0] - width) <= PAPER_SIZE_TOLERANCE_MM \
                    and abs(standard[1] - height) <= PAPER_SIZE_TOLERANCE_MM:
                return member
        return None

    @staticmethod
    def paper_format(paper_size):
        """Resolve a print setting's paper size to an ExportPaperFormat.

        Falls back to the sheet's own size, warning once per size, when the
        paper has no standard format that PDF export can represent.
        """
        name = getattr(paper_size, 'Name', None) or ''
        member = PrintUtils.paper_format_name(name) \
            or PrintUtils.paper_format_size(name)
        if member:
            paper_fmt = getattr(DB.ExportPaperFormat, member, None)
            if paper_fmt is not None:
                return paper_fmt
        if name and name not in WARNED_PAPER_SIZES:
            WARNED_PAPER_SIZES.add(name)
            logger.warning(
                'Paper size "%s" is not a standard size that PDF export can '
                'apply; exporting at sheet size instead.', name
                )
        return DB.ExportPaperFormat.Default

    @staticmethod
    def pdf_opts(hcb=True, hsb=True, hrp=True, hvt=True, mcl=True, print_params=None):
        """Build PDF export options and map compatible print settings."""
        opts = DB.PDFExportOptions()
        opts.HideCropBoundaries = hcb
        opts.HideScopeBoxes = hsb
        opts.HideReferencePlane = hrp
        opts.HideUnreferencedViewTags = hvt
        opts.MaskCoincidentLines = mcl
        opts.PaperFormat = DB.ExportPaperFormat.Default
        if print_params:
            try:
                opts.ColorDepth = print_params.ColorDepth
            except Exception as ex:
                logger.debug('Could not map ColorDepth: %s', ex)
            try:
                opts.RasterQuality = print_params.RasterQuality
            except Exception as ex:
                logger.debug('Could not map RasterQuality: %s', ex)
            try:
                opts.AlwaysUseRaster = (
                    print_params.HiddenLineViews
                    == DB.HiddenLineViewsType.RasterProcessing
                    )
            except Exception as ex:
                logger.debug('Could not map HiddenLineViews: %s', ex)
            try:
                paper_format = PrintUtils.paper_format(print_params.PaperSize)
                opts.PaperFormat = paper_format
            except Exception as ex:
                logger.debug('Could not map PaperSize: %s', ex)
                paper_format = DB.ExportPaperFormat.Default
            if paper_format == DB.ExportPaperFormat.Default:
                opts.PaperPlacement = DB.PaperPlacementType.Center
            else:
                try:
                    opts.PaperOrientation = print_params.PageOrientation
                except Exception as ex:
                    logger.debug('Could not map PageOrientation: %s', ex)
                try:
                    opts.PaperPlacement = print_params.PaperPlacement
                except Exception as ex:
                    logger.debug('Could not map PaperPlacement: %s', ex)
                try:
                    opts.OriginOffsetX = print_params.OriginOffsetX
                    opts.OriginOffsetY = print_params.OriginOffsetY
                except Exception as ex:
                    logger.debug('Could not map OriginOffset: %s', ex)
                try:
                    opts.ZoomType = print_params.ZoomType
                    opts.ZoomPercentage = int(print_params.Zoom)
                except Exception as ex:
                    logger.debug('Could not map Zoom: %s', ex)
        return opts

    @staticmethod
    def dwg_opts(sc=False, mv=True):
        opts = DB.DWGExportOptions()
        opts.SharedCoords = sc
        opts.MergedViews = mv
        return opts

    @staticmethod
    def export_sheet_pdf(dir_path, sheet, opt, doc, filename):
        """Export one sheet to PDF and raise if Revit reports a failure."""
        pdf_doc_name = op.splitext(filename)[0]
        opt.FileName = pdf_doc_name
        export_sheet = List[DB.ElementId]()
        export_sheet.Add(sheet.Id)
        if not doc.Export(dir_path, export_sheet, opt):
            raise RuntimeError('Revit reported an incomplete PDF export.')
        return True

    @staticmethod
    def export_combined_pdf(dir_path, sheet_ids, opt, doc, filename):
        """Export ordered sheets into one PDF and return Revit's result.

        The export writes a single file in ``dir_path`` using ``filename``
        without its extension. A false return means at least one sheet was
        not exported successfully.
        """
        opt.FileName = op.splitext(filename)[0]
        opt.Combine = True
        export_sheets = List[DB.ElementId]()
        for sheet_id in sheet_ids:
            export_sheets.Add(sheet_id)
        return doc.Export(dir_path, export_sheets, opt)

    @staticmethod
    def export_sheet_dwg(dir_path, sheet, opt, doc, filename):
        base_name = op.splitext(filename)[0]
        dwg_doc_name = base_name + ".dwg"
        export_sheet = List[DB.ElementId]()
        export_sheet.Add(sheet.Id)
        doc.Export(dir_path, dwg_doc_name, export_sheet, opt)
        return True


class NamingFormat(forms.Reactive):
    """Print File Naming Format"""

    def __init__(self, name, template):
        self._name = name
        self._template = self.verify_template(template)

    @staticmethod
    def verify_template(value):
        """Verify template is valid"""
        if not value.lower().endswith(".pdf"):
            value += ".pdf"
        return value

    @forms.reactive
    def name(self):
        """Format name"""
        return self._name

    @name.setter
    def name(self, value):
        self._name = value

    @forms.reactive
    def template(self):
        """Format template string"""
        return self._template

    @template.setter
    def template(self, value):
        self._template = self.verify_template(value)


class ViewSheetListItem(forms.Reactive):
    """Revit Sheet show in Print Window"""

    def __init__(self, view_sheet, view_tblock, print_settings=None, rev_settings=None):
        self._sheet = view_sheet
        self._tblock = view_tblock
        if self._tblock:
            self._tblock_type = view_sheet.Document.GetElement(view_tblock.GetTypeId())
        else:
            self._tblock_type = None
        self.name = self._sheet.Name
        self.number = (
            self._sheet.SheetNumber if hasattr(self._sheet, "SheetNumber") else ""
        )
        self.issue_date = (
            self._sheet.Parameter[DB.BuiltInParameter.SHEET_ISSUE_DATE].AsString()
            if self._sheet.Parameter[DB.BuiltInParameter.SHEET_ISSUE_DATE]
            else ""
        )
        self.printable = self._sheet.CanBePrinted
        self.revision_date_sortable = ""
        self.revision_number_sortable = ""
        self.revision_number_numeric = 0
        self.revision_sequence_sortable = 0
        self.revision_sequence = ""
        self.revision_date = ""
        self.revision_description = ""
        self._print_index = 0
        self._print_filename = ""

        self._tblock_psettings = print_settings
        self._print_settings = self._tblock_psettings.psettings
        self.all_print_settings = self._tblock_psettings.psettings
        if self.all_print_settings:
            self._print_settings = self.all_print_settings[0]
        self.read_only = self._tblock_psettings.set_by_param

        per_sheet_revisions = (
            rev_settings.RevisionNumbering == DB.RevisionNumbering.PerSheet
            if rev_settings
            else False
        )
        cur_rev = (
            revit.query.get_current_sheet_revision(self._sheet)
            if hasattr(self._sheet, "GetCurrentRevision")
            else ""
        )
        self.revision = UNSET_REVISION
        if cur_rev:
            on_sheet = self._sheet if per_sheet_revisions else None
            self.revision = SheetRevision(
                number=revit.query.get_rev_number(cur_rev, sheet=on_sheet),
                desc=cur_rev.Description,
                date=cur_rev.RevisionDate,
                sequence=cur_rev.SequenceNumber,
                is_set=True,
            )
            self.revision_number_sortable = (
                str(self.revision.number or "").strip()
            )
            try:
                self.revision_sequence_sortable = int(cur_rev.SequenceNumber)
            except Exception:
                self.revision_sequence_sortable = 0
            self.revision_sequence = str(cur_rev.SequenceNumber)
            try:
                self.revision_number_numeric = int(
                    re.sub(r"[^0-9]", "", self.revision_number_sortable) or 0
                )
            except Exception:
                self.revision_number_numeric = 0
            self.revision_date = str(self.revision.date or "").strip()
            self.revision_description = str(self.revision.desc or "").strip()

    @property
    def revit_sheet(self):
        """Revit sheet instance"""
        return self._sheet

    @property
    def revit_tblock(self):
        """Revit titleblock instance"""
        return self._tblock

    @property
    def revit_tblock_type(self):
        """Revit titleblock type"""
        return self._tblock_type

    @forms.reactive
    def print_settings(self):
        """Sheet pring settings"""
        return self._print_settings

    @print_settings.setter
    def print_settings(self, value):
        self._print_settings = value

    @forms.reactive
    def print_index(self):
        """Sheet print index"""
        return self._print_index

    @print_index.setter
    def print_index(self, value):
        self._print_index = value

    @forms.reactive
    def print_filename(self):
        """Sheet print output filename"""
        return self._print_filename

    @print_filename.setter
    def print_filename(self, value):
        self._print_filename = coreutils.cleanup_filename(value, windows_safe=True)


class PrintSettingListItem(forms.TemplateListItem):
    """Print Setting shown in Print Window"""

    def __init__(self, print_settings=None):
        super(PrintSettingListItem, self).__init__(print_settings)
        self.is_compatible = isinstance(self.item, DB.InSessionPrintSetting)

    @property
    def name(self):
        if isinstance(self.item, DB.InSessionPrintSetting):
            return "<In Session>"
        else:
            return self.item.Name

    @property
    def print_settings(self):
        return self.item

    @property
    def print_params(self):
        if self.print_settings:
            return self.print_settings.PrintParameters

    @property
    def paper_size(self):
        try:
            if self.print_params:
                return self.print_params.PaperSize
        except Exception:
            pass

    @property
    def allows_variable_paper(self):
        return False

    @property
    def is_user_defined(self):
        return not self.name.startswith("<")


class VariablePaperPrintSettingListItem(PrintSettingListItem):
    def __init__(self):
        PrintSettingListItem.__init__(self, None)
        # always compatible
        self.is_compatible = True

    @property
    def name(self):
        return "<Variable Paper Size>"

    @property
    def allows_variable_paper(self):
        return True


class EditNamingFormatsWindow(forms.WPFWindow):
    resolve_theme = True

    def __init__(self, xaml_file_name, start_with=None):
        forms.WPFWindow.__init__(self, xaml_file_name)

        self._drop_pos = 0
        self._starting_item = start_with
        self._saved = False
        issue_output = EditNamingFormatsWindow.get_issue_output_settings()
        self.issuefoldertemplate_tb.Text = issue_output["template"]
        for item in self.issuedateformat_cb.Items:
            if getattr(item, "Tag", "") == issue_output["date_format"]:
                self.issuedateformat_cb.SelectedItem = item
                break

        self.reset_naming_formats()
        self.reset_formatters()

    @staticmethod
    def get_default_formatters():
        return [
            NamingFormatter(template="{index}", desc='Print Index Number e.g. "0001"'),
            NamingFormatter(template="{number}", desc='Sheet Number e.g. "A1.00"'),
            NamingFormatter(template="{name}", desc='Sheet Name e.g. "1ST FLOOR PLAN"'),
            NamingFormatter(
                template="{name_dash}",
                desc='Sheet Name (with - for space) e.g. "1ST-FLOOR-PLAN"',
            ),
            NamingFormatter(
                template="{name_underline}",
                desc='Sheet Name (with _ for space) e.g. "1ST_FLOOR_PLAN"',
            ),
            NamingFormatter(
                template="{current_date}", desc='Todays Date e.g. "2019-10-12"'
            ),
            NamingFormatter(
                template="{issue_date}", desc='Sheet Issue Date e.g. "2019-10-12"'
            ),
            NamingFormatter(template="{rev_number}", desc='Revision Number e.g. "01"'),
            NamingFormatter(
                template="{rev_desc}", desc='Revision Description e.g. "ASI01"'
            ),
            NamingFormatter(
                template="{rev_date}", desc='Revision Date e.g. "2019-10-12"'
            ),
            NamingFormatter(
                template="{proj_name}", desc='Project Name e.g. "MY_PROJECT"'
            ),
            NamingFormatter(
                template="{proj_number}", desc='Project Number e.g. "PR2019.12"'
            ),
            NamingFormatter(
                template="{proj_building_name}",
                desc='Project Building Name e.g. "BLDG01"',
            ),
            NamingFormatter(
                template="{proj_issue_date}",
                desc='Project Issue Date e.g. "2019-10-12"',
            ),
            NamingFormatter(
                template="{proj_org_name}",
                desc='Project Organization Name e.g. "MYCOMP"',
            ),
            NamingFormatter(
                template="{proj_status}", desc='Project Status e.g. "CD100"'
            ),
            NamingFormatter(
                template="{issue_reason}",
                desc='Issue Reason entered in the main Print Sheets window',
            ),
            NamingFormatter(
                template="{browse}",
                desc='User-selected target folder',
            ),
            NamingFormatter(
                template="{ext}",
                desc='File extension: pdf or dwg',
            ),
            NamingFormatter(
                template="{ext|sub(dwg=DWG Drawings,pdf=PDF Drawings)}",
                desc='Substitute custom folder names for pdf or dwg',
            ),
            NamingFormatter(
                template="{username}", desc='Active User e.g. "eirannejad"'
            ),
            NamingFormatter(
                template="{revit_version}", desc='Active Revit Version e.g. "2019"'
            ),
            NamingFormatter(
                template="{sheet_param:PARAM_NAME}",
                desc="Value of Given Sheet Parameter e.g. "
                "Replace PARAM_NAME with target parameter name",
            ),
            NamingFormatter(
                template="{tblock_param:PARAM_NAME}",
                desc="Value of Given TitleBlock Parameter e.g. "
                "Replace PARAM_NAME with target parameter name",
            ),
            NamingFormatter(
                template="{proj_param:PARAM_NAME}",
                desc="Value of Given Project Information Parameter e.g. "
                "Replace PARAM_NAME with target parameter name",
            ),
            NamingFormatter(
                template="{glob_param:PARAM_NAME}",
                desc="Value of Given Global Parameter. "
                "Replace PARAM_NAME with target parameter name",
            ),
        ]

    @staticmethod
    def get_naming_formats():
        naming_formats_dict = settings_store.get_option("namingformats", {})
        naming_formats = []
        for name, template in naming_formats_dict.items():
            naming_formats.append(NamingFormat(name=name, template=template))
        return naming_formats

    @staticmethod
    def set_naming_formats(naming_formats):
        user_formats = [
            x for x in naming_formats
            if isinstance(x, NamingFormat)
        ]
        if not user_formats:
            return False
        naming_formats_dict = {
            x.name: x.template for x in user_formats
        }
        settings_store.set_option("namingformats", naming_formats_dict)
        return True

    @staticmethod
    def get_issue_output_settings():
        defaults = {
            "template": (
                r"P:\{proj_number}_{proj_name}\Drawings\{proj_status}"
                r"\{current_date|YYMMDD}_{issue_reason}"
            ),
            "date_format": "YYMMDD",
        }
        saved = settings_store.get_option("issueoutput", {})
        for key, value in defaults.items():
            if key not in saved:
                saved[key] = value
        return saved

    @staticmethod
    def set_issue_output_settings(template, date_format):
        settings_store.set_option("issueoutput", {
            "template": template,
            "date_format": date_format,
        })

    @property
    def naming_formats(self):
        return self.formats_lb.ItemsSource

    @property
    def selected_naming_format(self):
        return self.formats_lb.SelectedItem

    @selected_naming_format.setter
    def selected_naming_format(self, value):
        self.formats_lb.SelectedItem = value
        self.namingformat_edit.DataContext = value

    def reset_formatters(self):
        self.formatters_wp.ItemsSource = (
            EditNamingFormatsWindow.get_default_formatters()
        )

    def reset_naming_formats(self):
        self.formats_lb.ItemsSource = ObjectModel.ObservableCollection[object](
            EditNamingFormatsWindow.get_naming_formats()
        )
        if isinstance(self._starting_item, NamingFormat):
            for item in self.formats_lb.ItemsSource:
                if item.name == self._starting_item.name:
                    self.selected_naming_format = item
                    break

    # https://www.wpftutorial.net/DragAndDrop.html
    def start_drag(self, sender, args):
        name_formatter = args.OriginalSource.DataContext
        Windows.DragDrop.DoDragDrop(
            self.formatters_wp,
            Windows.DataObject("name_formatter", name_formatter),
            Windows.DragDropEffects.Copy,
        )

    # https://social.msdn.microsoft.com/Forums/vstudio/en-US/941f6bf2-a321-459e-85c9-501ec1e13204/how-do-you-get-a-drag-and-drop-event-for-a-wpf-textbox-hosted-in-a-windows-form
    def preview_drag(self, sender, args):
        mouse_pos = Forms.Cursor.Position
        mouse_po_pt = Windows.Point(mouse_pos.X, mouse_pos.Y)
        drop_target = (
            self.issuefoldertemplate_tb
            if sender == self.issuefoldertemplate_tb
            else self.template_tb
        )
        self._drop_target = drop_target
        self._drop_pos = drop_target.GetCharacterIndexFromPoint(
            point=drop_target.PointFromScreen(mouse_po_pt), snapToText=True
        )
        drop_target.SelectionStart = self._drop_pos
        drop_target.SelectionLength = 0
        drop_target.Focus()
        args.Effects = Windows.DragDropEffects.Copy
        args.Handled = True

    def stop_drag(self, sender, args):
        name_formatter = args.Data.GetData("name_formatter")
        if name_formatter:
            drop_target = getattr(self, "_drop_target", self.template_tb)
            new_template = (
                str(drop_target.Text)[: self._drop_pos]
                + name_formatter.template
                + str(drop_target.Text)[self._drop_pos :]
            )
            drop_target.Text = new_template
            drop_target.Focus()

    def namingformat_changed(self, sender, args):
        naming_format = self.selected_naming_format
        self.namingformat_edit.DataContext = naming_format

    def duplicate_namingformat(self, sender, args):
        naming_format = self.selected_naming_format
        new_naming_format = NamingFormat(
            name="<unnamed>", template=naming_format.template
        )
        self.naming_formats.Add(new_naming_format)
        self.selected_naming_format = new_naming_format

    def delete_namingformat(self, sender, args):
        naming_format = self.selected_naming_format
        if not naming_format:
            return
        if self.naming_formats.Count <= 1:
            forms.alert(
                "At least one naming format must remain.",
                title="Cannot Delete Naming Format",
            )
            return
        item_index = self.naming_formats.IndexOf(naming_format)
        self.naming_formats.Remove(naming_format)
        next_index = min([item_index, self.naming_formats.Count - 1])
        self.selected_naming_format = self.naming_formats[next_index]

    def save_formats(self, sender, args):
        if not EditNamingFormatsWindow.set_naming_formats(
            self.naming_formats
        ):
            return
        EditNamingFormatsWindow.set_issue_output_settings(
            self.issuefoldertemplate_tb.Text,
            getattr(
                self.issuedateformat_cb.SelectedItem,
                "Tag",
                "YYMMDD",
            ),
        )
        self._saved = True
        self.Close()

    def cancelled(self, sender, args):
        if not self._saved:
            self.reset_naming_formats()

    def show_dialog(self):
        self.ShowDialog()


class SheetSetList(object):
    """List of sheets from a named Revit Sheet Set."""

    def __init__(self, view_sheetset):
        self.doc = view_sheetset.Document
        self.name = view_sheetset.Name
        self.sheetset = view_sheetset

    def get_sheets(self, doc):
        if doc == self.doc:
            return list(self.sheetset.Views)
        return []


class ScheduleSheetList(object):
    def __init__(self, view_shedule):
        self.doc = view_shedule.Document
        self.name = view_shedule.Name
        self.schedule = view_shedule

    def get_sheets(self, doc):
        return self._get_ordered_schedule_sheets(doc)

    def _get_schedule_text_data(self, view_shedule):
        schedule_data_file = script.get_instance_data_file(
            str(get_elementid_value(view_shedule.Id))
        )
        vseop = DB.ViewScheduleExportOptions()
        vseop.TextQualifier = coreutils.get_enum_none(DB.ExportTextQualifier)
        view_shedule.Export(
            op.dirname(schedule_data_file), op.basename(schedule_data_file), vseop
        )

        sched_data = []
        try:
            with codecs.open(
                schedule_data_file, "r", EXPORT_ENCODING
            ) as sched_data_file:
                return [x.strip() for x in sched_data_file.readlines()]
        except Exception as open_err:
            logger.error(
                "Error opening sheet index export: %s | %s",
                schedule_data_file,
                open_err,
            )
            return sched_data

    def _order_sheets_by_schedule_data(self, view_shedule, sheet_list):
        sched_data = self._get_schedule_text_data(view_shedule)

        if not sched_data:
            return sheet_list

        ordered_sheets_dict = {}
        for sheet in sheet_list:
            logger.debug("finding index for: %s", sheet.SheetNumber)
            for line_no, data_line in enumerate(sched_data):
                match_pattern = r"(^|.*\t){}(\t.*|$)".format(sheet.SheetNumber)
                matches_sheet = re.match(match_pattern, data_line)
                logger.debug("match: %s", matches_sheet)
                try:
                    if matches_sheet:
                        ordered_sheets_dict[line_no] = sheet
                        break
                    if not sheet.CanBePrinted:
                        logger.debug("Sheet %s is not printable.", sheet.SheetNumber)
                except Exception:
                    continue

        sorted_keys = sorted(ordered_sheets_dict.keys())
        return [ordered_sheets_dict[x] for x in sorted_keys]

    def _get_ordered_schedule_sheets(self, doc):
        if doc == self.doc:
            sheets = (
                DB.FilteredElementCollector(self.doc, self.schedule.Id)
                .OfClass(framework.get_type(DB.ViewSheet))
                .WhereElementIsNotElementType()
                .ToElements()
            )

            return self._order_sheets_by_schedule_data(self.schedule, sheets)
        return []


class AllSheetsList(object):
    @property
    def name(self):
        return "<All Sheets>"

    def get_sheets(self, doc):
        return (
            DB.FilteredElementCollector(doc)
            .OfClass(framework.get_type(DB.ViewSheet))
            .WhereElementIsNotElementType()
            .ToElements()
        )


class UnlistedSheetsList(object):
    @property
    def name(self):
        return "<Unlisted Sheets>"

    def get_sheets(self, doc):
        scheduled_param_id = DB.ElementId(DB.BuiltInParameter.SHEET_SCHEDULED)
        param_prov = DB.ParameterValueProvider(scheduled_param_id)
        param_equality = DB.FilterNumericEquals()
        value_rule = DB.FilterIntegerRule(param_prov, param_equality, 0)
        param_filter = DB.ElementParameterFilter(value_rule)
        return (
            DB.FilteredElementCollector(doc)
            .OfClass(framework.get_type(DB.ViewSheet))
            .WherePasses(param_filter)
            .WhereElementIsNotElementType()
            .ToElements()
        )


class PrintSheetsWindow(forms.WPFWindow):
    resolve_theme = True

    def __init__(self, xaml_file_name):
        self._initialized = False
        forms.WPFWindow.__init__(self, xaml_file_name)

        self._init_psettings = None
        self._scheduled_sheets = []
        self._browse_folder = ""
        self._overwrite_existing = True
        self._overwrite_action = "overwrite"
        self._session_config = script.get_config("print_sheets_session")
        self._session_config_key = "process_{}".format(
            Process.GetCurrentProcess().Id
        )

        self.project_info = revit.query.get_project_info(doc=revit.doc)
        self.sheet_cat_id = revit.query.get_category(DB.BuiltInCategory.OST_Sheets).Id

        self._setup_docs_list()
        self._setup_naming_formats()

        self._apply_projectinfo_naming_format_default()

        self._all_sheets_list = (
            list(self.sheets_lb.ItemsSource) if self.sheets_lb.ItemsSource else []
        )
        self._restore_session_control_state()
        self._restore_session_grid_state()
        self._initialized = True
        self._update_combine_visibility()
        self.outputroute_changed(None, None)

    def copy_naming_format(self, sender, args):
        try:
            naming_format = sender.DataContext
            if not naming_format:
                return

            script.clipboard_copy(naming_format.name)

        except Exception as e:
            logger.error("Failed to copy naming format: %s", e)

    def _apply_projectinfo_naming_format_default(self):
        pi = self.selected_doc.ProjectInformation
        param = pi.LookupParameter("Naming Format") if pi else None
        param_value = param.AsString() if param else None

        selected_item = next(
            (nf for nf in self.namingformat_cb.ItemsSource if nf.name == param_value),
            None,
        )

        if not selected_item and self.namingformat_cb.ItemsSource:
            selected_item = self.namingformat_cb.ItemsSource[0]

        self.namingformat_cb.SelectedItem = selected_item

    def sheet_search_changed(self, sender, args):
        if not getattr(self, "_initialized", False):
            return
        state = self._capture_grid_state()
        self._apply_sheet_search(state)
        self._save_session_grid_state()

    def grid_sorting(self, sender, args):
        if not getattr(self, "_initialized", False):
            return
        self._save_session_grid_state()

    def window_closing(self, sender, args):
        if not getattr(self, "_initialized", False):
            return
        self._save_session_grid_state()

    def _capture_grid_state(self):
        sort_descriptions = []
        if not hasattr(self, "sheets_lb"):
            return {
                "search_text": "",
                "sort_descriptions": [],
                "sort_directions": [],
                "selected_keys": [],
            }
        view = CollectionViewSource.GetDefaultView(self.sheets_lb.ItemsSource)
        if view is not None:
            sort_descriptions = [x for x in view.SortDescriptions]

        sort_directions = [
            column.SortDirection for column in self.sheets_lb.Columns
        ]
        selected_keys = [
            (x.number, x.name)
            for x in self.sheets_lb.SelectedItems
            if hasattr(x, "number")
        ]
        return {
            "search_text": self.sheetsearch_tb.Text,
            "sort_descriptions": sort_descriptions,
            "sort_directions": sort_directions,
            "selected_keys": selected_keys,
        }

    def _save_session_grid_state(self):
        if not getattr(self, "_initialized", False):
            return
        state = self._capture_grid_state()
        serialized_sorts = []
        for sort_description in state["sort_descriptions"]:
            serialized_sorts.append({
                "property_name": sort_description.PropertyName,
                "direction": sort_description.Direction.ToString(),
            })

        state_value = {
            "search_text": state["search_text"],
            "sort_descriptions": serialized_sorts,
            "selected_keys": [
                {"number": key[0], "name": key[1]}
                for key in state["selected_keys"]
            ],
            "naming_format": (
                self.selected_naming_format.name
                if self.selected_naming_format else ""
            ),
            "printer": (
                self.selected_printer if self.selected_printer else ""
            ),
            "print_setting": (
                self.selected_print_setting.name
                if self.selected_print_setting else ""
            ),
            "sheet_index": (
                self.selected_sheetlist.name
                if self.selected_sheetlist else ""
            ),
            "export_format": self.export_format,
            "output_route": "CUSTOM" if self.custom_output_path else "DEFAULT",
            "open_output_folder": bool(self.openoutput_cb.IsChecked),
            "issue_reason": (
                self.issuereason_tb.Text
                if hasattr(self, "issuereason_tb")
                else ""
            ) or "",
            "browse_folder": self._browse_folder,
        }
        setattr(
            self._session_config,
            self._session_config_key,
            state_value,
        )
        script.save_config()

    def _restore_session_grid_state(self):
        state_value = self._session_config.get_option(
            self._session_config_key, {}
        )
        if not state_value:
            return

        sort_descriptions = []
        for sort_value in state_value.get("sort_descriptions", []):
            direction = (
                ListSortDirection.Descending
                if sort_value.get("direction") == "Descending"
                else ListSortDirection.Ascending
            )
            sort_descriptions.append(
                SortDescription(sort_value.get("property_name", ""), direction)
            )

        state = {
            "search_text": state_value.get("search_text", ""),
            "sort_descriptions": sort_descriptions,
            "sort_directions": [],
            "selected_keys": [
                (key.get("number", ""), key.get("name", ""))
                for key in state_value.get("selected_keys", [])
            ],
        }

        self._apply_sheet_search(state)

    def _restore_session_control_state(self):
        state_value = self._session_config.get_option(
            self._session_config_key, {}
        )
        if not state_value:
            return

        sheet_index_name = state_value.get("sheet_index", "")
        if sheet_index_name:
            sheet_index = next(
                (
                    item for item in (self.schedules_cb.ItemsSource or [])
                    if item.name == sheet_index_name
                ),
                None,
            )
            if sheet_index is not None:
                self.schedules_cb.SelectedItem = sheet_index

        naming_format_name = state_value.get("naming_format", "")
        if naming_format_name:
            naming_format = next(
                (
                    item for item in (self.namingformat_cb.ItemsSource or [])
                    if item.name == naming_format_name
                ),
                None,
            )
            if naming_format is not None:
                self.namingformat_cb.SelectedItem = naming_format

        printer_name = state_value.get("printer", "")
        if printer_name:
            for printer in (self.printers_cb.ItemsSource or []):
                if printer == printer_name:
                    self.printers_cb.SelectedItem = printer
                    break

        print_setting_name = state_value.get("print_setting", "")
        if print_setting_name:
            print_setting = next(
                (
                    item for item in (self.printsettings_cb.ItemsSource or [])
                    if item.name == print_setting_name
                ),
                None,
            )
            if print_setting is not None:
                self.printsettings_cb.SelectedItem = print_setting

        export_format = state_value.get("export_format", "PDF")
        for item in self.exportformat_cb.Items:
            if getattr(item, "Tag", "") == export_format:
                self.exportformat_cb.SelectedItem = item
                break

        if state_value.get("output_route", "DEFAULT") == "CUSTOM":
            self.outputroute_custom_rb.IsChecked = True
        else:
            self.outputroute_default_rb.IsChecked = True

        self.openoutput_cb.IsChecked = state_value.get(
            "open_output_folder", True
        )

        self.issuereason_tb.Text = state_value.get("issue_reason", "")
        self._browse_folder = state_value.get("browse_folder", "")

    def _restore_grid_state(self, state, restore_search=True):
        if restore_search:
            self.sheetsearch_tb.Text = state["search_text"]

        view = CollectionViewSource.GetDefaultView(self.sheets_lb.ItemsSource)
        if view is not None:
            view.SortDescriptions.Clear()
            for sort_description in state["sort_descriptions"]:
                view.SortDescriptions.Add(sort_description)

        for column in self.sheets_lb.Columns:
            if hasattr(column, "SortMemberPath"):
                for sort_description in state["sort_descriptions"]:
                    if column.SortMemberPath == sort_description.PropertyName:
                        column.SortDirection = sort_description.Direction

        selected_keys = set(state["selected_keys"])
        if selected_keys:
            self.sheets_lb.SelectedItems.Clear()
            for sheet in list(self.sheets_lb.ItemsSource or []):
                if (sheet.number, sheet.name) in selected_keys:
                    self.sheets_lb.SelectedItems.Add(sheet)

    def _apply_sheet_search(self, state=None, restore_search=True):
        state = state or self._capture_grid_state()
        search_text = (
            state["search_text"].strip().lower()
            if restore_search
            else self.sheetsearch_tb.Text.strip().lower()
        )

        if not self._all_sheets_list:
            self.sheets_lb.ItemsSource = []
            return

        if not search_text:
            filtered = self._all_sheets_list
        else:
            filtered = []
            for sheet in self._all_sheets_list:
                number = sheet.number.lower() if sheet.number else ""
                name = sheet.name.lower() if sheet.name else ""
                if search_text in number or search_text in name:
                    filtered.append(sheet)

        self.sheets_lb.ItemsSource = filtered
        self._restore_grid_state(state)

    def _clear_grid_presentation_state(self):
        self.sheetsearch_tb.Text = ""
        view = CollectionViewSource.GetDefaultView(self.sheets_lb.ItemsSource)
        if view is not None:
            view.SortDescriptions.Clear()
        for column in self.sheets_lb.Columns:
            column.SortDirection = None
        self.sheets_lb.SelectedItems.Clear()

    # doc and schedule
    @property
    def selected_doc(self):
        selected_doc = self.documents_cb.SelectedItem
        for opened_doc in revit.docs:
            if opened_doc.GetHashCode() == selected_doc.hash:
                return opened_doc

    @property
    def selected_sheetlist(self):
        return self.schedules_cb.SelectedItem

    # misc
    @property
    def has_errors(self):
        return self.errormsg_tb.Text != ""

    # ordering configs
    @property
    def reverse_print(self):
        return self.reverse_cb.IsChecked

    @property
    def combine_print(self):
        return self.combine_cb.IsChecked

    @property
    def custom_output_path(self):
        return self.outputroute_custom_rb.IsChecked

    @property
    def issue_reason(self):
        reason = (
            self.issuereason_tb.Text.strip()
            if hasattr(self, "issuereason_tb")
            else ""
        )
        return reason or "ReasonEmpty"

    @property
    def issue_date_format(self):
        issue_output = EditNamingFormatsWindow.get_issue_output_settings()
        return issue_output["date_format"]

    @property
    def issue_template_uses_browse(self):
        if not self.custom_output_path:
            return False
        issue_output = EditNamingFormatsWindow.get_issue_output_settings()
        template = issue_output["template"] or ""
        return "{browse}" in template

    def get_export_directory(self, export_format):
        if not self.custom_output_path:
            task = "_PDF"
            if export_format == "DWG":
                task = "_DWG"
            elif export_format == "BOTH":
                task = "_PDF_DWG"
            return os.path.join(PrintUtils.get_dir(), PrintUtils.get_folder(task))

        issue_output = EditNamingFormatsWindow.get_issue_output_settings()
        template = issue_output["template"] or (
            r"P:\{proj_number}_{proj_name}\Drawings\{proj_status}"
            r"\{current_date|YYMMDD}_{issue_reason}"
        )
        values = {
            "proj_number": PrintUtils.sanitize_path_component(
                self.project_info.number, "UnknownProject"
            ),
            "proj_name": PrintUtils.sanitize_path_component(
                self.project_info.name, "UnknownName"
            ),
            "proj_status": PrintUtils.sanitize_path_component(
                self.project_info.status, "UnknownStatus"
            ),
            "issue_reason": PrintUtils.sanitize_path_component(
                self.issue_reason, "ReasonEmpty"
            ),
            "browse": self._browse_folder or "<Select target folder>",
        }
        def replace_value(match):
            key = match.group(1)
            if key == "current_date":
                date_format = match.group(2) or issue_output["date_format"]
                return PrintUtils.format_issue_date(date_format)
            return values.get(key, "")
        base_folder = re.sub(
            r"\{(current_date)(?:\|([^}]+))?\}",
            replace_value,
            template,
        )
        for key, value in values.items():
            base_folder = base_folder.replace("{" + key + "}", value)
        base_folder, has_extension_token = (
            PrintUtils.resolve_extension_token(
                base_folder, export_format
            )
        )
        return base_folder

    def get_output_path_preview(self):
        if not self.custom_output_path:
            return PrintUtils.get_dir()
        preview_format = self.export_format
        return self.get_export_directory(preview_format)

    def get_output_folder_for_explorer(self):
        if not self.custom_output_path:
            return PrintUtils.get_dir()

        issue_output = EditNamingFormatsWindow.get_issue_output_settings()
        template = issue_output["template"] or ""
        if not template:
            return PrintUtils.get_dir()

        template = re.sub(
            r"[\\/]+\{ext(?:\|sub\([^}]*\))?\}[\\/]*$",
            "",
            template,
        )
        template = re.sub(
            r"\{(?:ext(?:\|sub\([^}]*\))?)\}",
            "",
            template,
        )

        values = {
            "proj_number": PrintUtils.sanitize_path_component(
                self.project_info.number, "UnknownProject"
            ),
            "proj_name": PrintUtils.sanitize_path_component(
                self.project_info.name, "UnknownName"
            ),
            "proj_status": PrintUtils.sanitize_path_component(
                self.project_info.status, "UnknownStatus"
            ),
            "issue_reason": PrintUtils.sanitize_path_component(
                self.issue_reason, "ReasonEmpty"
            ),
            "browse": self._browse_folder or "",
        }
        def replace_value(match):
            key = match.group(1)
            if key == "current_date":
                date_format = match.group(2) or issue_output["date_format"]
                return PrintUtils.format_issue_date(date_format)
            return values.get(key, "")

        folder = re.sub(
            r"\{(current_date)(?:\|([^}]+))?\}",
            replace_value,
            template,
        )
        for key, value in values.items():
            folder = folder.replace("{" + key + "}", value)
        folder = folder.strip()
        folder = folder.rstrip("\\/")
        return folder

    @property
    def export_format(self):
        if self.exportformat_cb.SelectedItem is None:
            return "PDF"
        return getattr(self.exportformat_cb.SelectedItem, "Tag", "PDF")

    @property
    def exports_pdf(self):
        return self.export_format in ("PDF", "BOTH")

    @property
    def exports_dwg(self):
        return self.export_format in ("DWG", "BOTH")

    @property
    def show_placeholders(self):
        return self.placeholder_cb.IsChecked

    @property
    def index_digits(self):
        return int(self.index_slider.Value)

    @property
    def index_start(self):
        return int(self.indexstart_tb.Text or 0)

    @property
    def include_placeholders(self):
        return self.indexspace_cb.IsChecked

    # print settings
    @property
    def selected_naming_format(self):
        return self.namingformat_cb.SelectedItem

    @property
    def selected_printer(self):
        return self.printers_cb.SelectedItem

    @property
    def selected_print_setting(self):
        return self.printsettings_cb.SelectedItem

    @property
    def has_print_settings(self):
        # self.selected_print_setting implements __nonzero__
        # manually check None-ness
        return self.selected_print_setting is not None

    @property
    def print_settings(self):
        return self.printsettings_cb.ItemsSource

    # sheet list
    @property
    def sheet_list(self):
        return self.sheets_lb.ItemsSource

    @sheet_list.setter
    def sheet_list(self, value):
        self.sheets_lb.ItemsSource = value

    @property
    def selected_sheets(self):
        return self.sheets_lb.SelectedItems

    @property
    def printable_sheets(self):
        return [x for x in self.sheet_list if x.printable]

    @property
    def selected_printable_sheets(self):
        return [x for x in self.selected_sheets if x.printable]

    # private utils
    def _is_sheet_index(self, schedule_view):
        return (
            self.sheet_cat_id == schedule_view.Definition.CategoryId
            and not schedule_view.IsTemplate
        )

    def _get_sheet_index_list(self):
        schedules = (
            DB.FilteredElementCollector(self.selected_doc)
            .OfClass(framework.get_type(DB.ViewSchedule))
            .WhereElementIsNotElementType()
            .ToElements()
        )

        return [ScheduleSheetList(s) for s in schedules if self._is_sheet_index(s)]

    def _get_printmanager(self):
        try:
            return self.selected_doc.PrintManager
        except Exception as printerr:
            logger.critical(
                "Error getting printer manager from document. "
                "Most probably there is not a printer defined "
                "on your system. | %s",
                printerr,
            )
            script.exit()

    def _setup_docs_list(self):
        if not revit.doc.IsFamilyDocument:
            docs = [
                AvailableDoc(
                    name=revit.doc.Title, hash=revit.doc.GetHashCode(), linked=False
                )
            ]
            docs.extend(
                [
                    AvailableDoc(name=x.Title, hash=x.GetHashCode(), linked=True)
                    for x in revit.query.get_all_linkeddocs(doc=revit.doc)
                ]
            )
            self.documents_cb.ItemsSource = docs
            self.documents_cb.SelectedIndex = 0

    def _setup_naming_formats(self):
        self.namingformat_cb.ItemsSource = EditNamingFormatsWindow.get_naming_formats()
        self.namingformat_cb.SelectedIndex = 0

    def _setup_printers(self):
        printers = list(Drawing.Printing.PrinterSettings.InstalledPrinters)

        if IS_REVIT_2022_OR_NEWER:
            printers.insert(0, "Revit Internal Printer")

        self.printers_cb.ItemsSource = printers
        if IS_REVIT_2022_OR_NEWER and "Revit Internal Printer" in printers:
            self.printers_cb.SelectedItem = "Revit Internal Printer"
        else:
            print_mgr = self._get_printmanager()
            self.printers_cb.SelectedItem = print_mgr.PrinterName

    def _get_psetting_items(self, doc, psettings=None, include_varsettings=False):
        if include_varsettings:
            psetting_items = [VariablePaperPrintSettingListItem()]
        else:
            psetting_items = []

        psettings = psettings or revit.query.get_all_print_settings(doc=doc)
        psetting_items.extend([PrintSettingListItem(x) for x in psettings])

        print_mgr = self._get_printmanager()
        compatible_sizes = {x.Name for x in print_mgr.PaperSizes}
        for psetting_item in psetting_items:
            if isinstance(psetting_item, PrintSettingListItem):
                if (
                    psetting_item.paper_size
                    and psetting_item.paper_size.Name in compatible_sizes
                ):
                    psetting_item.is_compatible = True
        return psetting_items

    def _setup_print_settings(self):
        psetting_items = self._get_psetting_items(
            doc=self.selected_doc, include_varsettings=not self.selected_doc.IsLinked
        )
        self.printsettings_cb.ItemsSource = psetting_items

        print_mgr = self._get_printmanager()
        if isinstance(
            print_mgr.PrintSetup.CurrentPrintSetting, DB.InSessionPrintSetting
        ):
            in_session = PrintSettingListItem(print_mgr.PrintSetup.CurrentPrintSetting)
            psetting_items.append(in_session)
            self.printsettings_cb.SelectedItem = in_session
        else:
            self._init_psettings = print_mgr.PrintSetup.CurrentPrintSetting
            cur_psetting_name = print_mgr.PrintSetup.CurrentPrintSetting.Name
            for psetting_item in psetting_items:
                if psetting_item.name == cur_psetting_name:
                    self.printsettings_cb.SelectedItem = psetting_item

        if self.selected_doc.IsLinked:
            self.disable_element(self.printsettings_cb)
        else:
            self.enable_element(self.printsettings_cb)

        self._update_combine_option()

    def _update_combine_option(self):
        self._update_combine_visibility()
        if self.export_format != "PDF":
            return
        self.enable_element(self.combine_cb)
        if self.selected_doc.IsLinked or (
            (self.selected_sheetlist and self.has_print_settings)
            and self.selected_print_setting.allows_variable_paper
        ):
            self.disable_element(self.combine_cb)
            self.combine_cb.IsChecked = False

    def _update_combine_visibility(self):
        if self.export_format == "PDF":
            self.combine_cb.Visibility = Visibility.Visible
            self.combine_cb.IsEnabled = True
        else:
            self.combine_cb.Visibility = Visibility.Collapsed
            self.combine_cb.IsEnabled = False
            self.combine_cb.IsChecked = False

    def _setup_sheet_list(self):
        sheet_indices = self._get_sheet_index_list()
        try:
            cl = DB.FilteredElementCollector(self.selected_doc)
            sheetsets = (
                cl.OfClass(framework.get_type(DB.ViewSheetSet))
                .WhereElementIsNotElementType()
                .ToElements()
            )
            for ss in sheetsets:
                sheet_indices.append(SheetSetList(ss))
        except Exception as e:
            logger.warning("Could not load sheet sets: {}".format(e))
        sheet_indices.append(AllSheetsList())
        sheet_indices.append(UnlistedSheetsList())

        self.schedules_cb.ItemsSource = sheet_indices
        self.schedules_cb.SelectedIndex = 0
        if self.schedules_cb.ItemsSource:
            self.enable_element(self.schedules_cb)
        else:
            self.disable_element(self.schedules_cb)

    def _verify_print_filename(self, sheet_name, sheet_print_filepath):
        if getattr(self, "_overwrite_existing", True):
            return True
        if op.exists(sheet_print_filepath):
            logger.warning(
                'Skipping sheet "%s" File already exist at %s.',
                sheet_name,
                sheet_print_filepath,
            )
            return False
        return True

    def _get_existing_output_counts(self, target_sheets):
        pdf_count = 0
        dwg_count = 0
        combined_count = 0
        existing_paths = set()

        if self.combine_print:
            combined_dir = self.get_export_directory("PDF")
            combined_path = op.join(combined_dir, "Ordered Sheet Set.pdf")
            if op.exists(combined_path):
                combined_count = 1
                existing_paths.add(combined_path.lower())
        else:
            pdf_dir = self.get_export_directory("PDF")
            dwg_dir = self.get_export_directory("DWG")
            for sheet in target_sheets:
                if not sheet.printable or not sheet.print_filename:
                    continue

                if self.exports_pdf:
                    pdf_path = op.join(
                        pdf_dir,
                        op.splitext(sheet.print_filename)[0] + ".pdf",
                    )
                    if op.exists(pdf_path):
                        existing_paths.add(pdf_path.lower())

                if self.exports_dwg:
                    dwg_path = op.join(
                        dwg_dir,
                        op.splitext(sheet.print_filename)[0] + ".dwg",
                    )
                    if op.exists(dwg_path):
                        existing_paths.add(dwg_path.lower())

        if combined_count:
            total_pdf_count = 0
            total_dwg_count = 0
        else:
            total_pdf_count = 0
            total_dwg_count = 0
            pdf_dir = self.get_export_directory("PDF")
            dwg_dir = self.get_export_directory("DWG")
            for sheet in target_sheets:
                if not sheet.printable or not sheet.print_filename:
                    continue
                if self.exports_pdf:
                    pdf_path = op.join(
                        pdf_dir,
                        op.splitext(sheet.print_filename)[0] + ".pdf",
                    )
                    if pdf_path.lower() in existing_paths:
                        total_pdf_count += 1
                if self.exports_dwg:
                    dwg_path = op.join(
                        dwg_dir,
                        op.splitext(sheet.print_filename)[0] + ".dwg",
                    )
                    if dwg_path.lower() in existing_paths:
                        total_dwg_count += 1

        pdf_count = total_pdf_count
        dwg_count = total_dwg_count
        return pdf_count, dwg_count, combined_count

    def _confirm_loaded_keynotes(self):
        table = DB.KeynoteTable.GetKeynoteTable(self.selected_doc)
        warnings = []
        for entry in table.GetExternalResourceReferences():
            resource = entry.Value
            location = resource.InSessionPath or "Keynote resource"
            if not resource.IsValidReference(entry.Key):
                warnings.append("{} (status unavailable)".format(location))
                continue
            try:
                status = resource.GetResourceVersionStatus()
            except InvalidOperationException as error:
                logger.warning("Could not check keynote resource status: %s", error)
                warnings.append("{} (status unavailable)".format(location))
                continue
            if status == DB.ResourceVersionStatus.OutOfDate:
                warnings.append("{} (out of date)".format(location))
            elif status != DB.ResourceVersionStatus.Current:
                warnings.append("{} (status unavailable)".format(location))

        if not warnings:
            return True

        return forms.alert(
            "The keynote resource is out of date or its status is unavailable.",
            sub_msg=(
                "{}\n\nContinue using the currently loaded keynote data, "
                "or cancel and reload the resource before printing."
            ).format("\n".join(warnings)),
            title="Update Resources",
            options=["Continue", "Cancel"],
        ) == "Continue"

    def _confirm_existing_outputs(self, target_sheets):
        pdf_count, dwg_count, combined_count = (
            self._get_existing_output_counts(target_sheets)
        )
        total_count = pdf_count + dwg_count + combined_count
        if not total_count:
            self._overwrite_existing = True
            self._overwrite_action = "overwrite"
            return True

        message = (
            "{} existing output file{} found:\n\n"
            "PDFs: {}\nDWGs: {}\nCombined PDFs: {}"
        ).format(
            total_count,
            "" if total_count == 1 else "s",
            pdf_count,
            dwg_count,
            combined_count,
        )
        action = forms.alert(
            message,
            title="Overwrite Existing Output Files?",
            ok=False,
            cancel=False,
            options=["Skip", "Cancel", "Overwrite"],
        )
        if action == "Skip":
            self._overwrite_existing = False
            self._overwrite_action = "skip"
            return True
        if action == "Overwrite":
            self._overwrite_existing = True
            self._overwrite_action = "overwrite"
            return True

        self._overwrite_existing = False
        self._overwrite_action = "cancel"
        return False

    def _print_combined_sheets_in_order(self, target_sheets):
        if self.selected_print_setting is not None \
                and self.selected_print_setting.allows_variable_paper:
            forms.alert(
                "Combined export is unavailable when paper sizes vary "
                "by sheet."
                )
            return
        combined_dir = self.get_export_directory("PDF")
        PrintUtils.ensure_dir(combined_dir)
        combined_path = op.join(combined_dir, "Ordered Sheet Set.pdf")
        if op.exists(combined_path) and not getattr(
            self, "_overwrite_existing", True
        ):
            return
        if IS_REVIT_2022_OR_NEWER \
                and self.selected_printer == "Revit Internal Printer":
            self._export_combined_pdf_internal(target_sheets)
            return
        # make sure we can access the print config
        print_mgr = self._get_printmanager()
        if not print_mgr:
            forms.alert(
                "Error getting print manager for this document", exitscript=True
            )
        with revit.TransactionGroup("Print Sheets in Order", doc=self.selected_doc):
            with revit.Transaction(
                "Set Printer Settings", doc=self.selected_doc, log_errors=False
            ):
                try:
                    print_mgr.PrintSetup.CurrentPrintSetting = (
                        self.selected_print_setting.print_settings
                    )
                    print_mgr.SelectNewPrintDriver(self.selected_printer)
                    print_mgr.PrintRange = DB.PrintRange.Select
                except Exception as cpSetEx:
                    forms.alert(
                        "Print setting is incompatible with printer.",
                        expanded=str(cpSetEx),
                    )
                    return
            # The OrderedViewList property was added to the IViewSheetSet
            # interface in Revit 2023 and makes the non-printable char
            # technique unnecessary.
            supports_OrderedViewList = HOST_APP.is_newer_than(2022)
            if supports_OrderedViewList:
                sheet_list = List[DB.View]()
                for sheet in target_sheets:
                    if sheet.printable:
                        sheet_list.Add(sheet.revit_sheet)
            else:
                # add non-printable char in front of sheet Numbers
                # to push revit to sort them per user
                sheet_set = DB.ViewSet()
                original_sheetnums = []
                with revit.Transaction("Fix Sheet Numbers", doc=self.selected_doc):
                    for idx, sheet in enumerate(target_sheets):
                        rvtsheet = sheet.revit_sheet
                        # removing any NPC from previous failed prints
                        if NPC in rvtsheet.SheetNumber:
                            rvtsheet.SheetNumber = rvtsheet.SheetNumber.replace(NPC, "")
                        # create a list of the existing sheet numbers
                        original_sheetnums.append(rvtsheet.SheetNumber)
                        # add a prefix (NPC) for sorting purposes
                        rvtsheet.SheetNumber = NPC * (idx + 1) + rvtsheet.SheetNumber
                        if sheet.printable:
                            sheet_set.Insert(rvtsheet)

            # Collect existing sheet sets
            cl = DB.FilteredElementCollector(self.selected_doc)
            viewsheetsets = (
                cl.OfClass(framework.get_type(DB.ViewSheetSet))
                .WhereElementIsNotElementType()
                .ToElements()
            )
            all_viewsheetsets = {vss.Name: vss for vss in viewsheetsets}

            sheetsetname = "OrderedPrintSet"

            with revit.Transaction("Remove Previous Print Set", doc=self.selected_doc):
                # Delete existing matching sheet set
                if sheetsetname in all_viewsheetsets:
                    print_mgr.ViewSheetSetting.CurrentViewSheetSet = all_viewsheetsets[
                        sheetsetname
                    ]
                    print_mgr.ViewSheetSetting.Delete()

            with revit.Transaction("Update Ordered Print Set", doc=self.selected_doc):
                try:
                    viewsheet_settings = print_mgr.ViewSheetSetting
                    if supports_OrderedViewList:
                        viewsheet_settings.CurrentViewSheetSet.IsAutomatic = False
                        viewsheet_settings.CurrentViewSheetSet.OrderedViewList = (
                            sheet_list
                        )
                    else:
                        viewsheet_settings.CurrentViewSheetSet.Views = sheet_set
                    viewsheet_settings.SaveAs(sheetsetname)
                except Exception as viewset_err:
                    sheet_report = ""
                    for sheet in sheet_set:
                        sheet_report += "{} {}\n".format(
                            sheet.SheetNumber
                            if isinstance(sheet, DB.ViewSheet)
                            else "---",
                            type(sheet),
                        )
                    logger.critical(
                        "Error setting sheet set on print mechanism. "
                        "These items are included in the viewset "
                        "object:\n%s",
                        sheet_report,
                    )
                    raise viewset_err

            # set print job configurations
            print_mgr.PrintOrderReverse = self.reverse_print
            try:
                print_mgr.CombinedFile = True
            except Exception as e:
                forms.alert(str(e) + "\nSet printer correctly in Print settings.")
                script.exit()
            combined_dir = self.get_export_directory("PDF")
            PrintUtils.ensure_dir(combined_dir)
            print_filepath = op.join(combined_dir, "Ordered Sheet Set.pdf")
            if op.exists(print_filepath) and not getattr(
                self, "_overwrite_existing", True
            ):
                return
            print_mgr.PrintToFile = True
            print_mgr.PrintToFileName = print_filepath

            print_mgr.Apply()
            print_mgr.SubmitPrint()
            if not supports_OrderedViewList:
                # now fix the sheet names
                with revit.Transaction("Restore Sheet Numbers", doc=self.selected_doc):
                    for sheet, sheetnum in zip(target_sheets, original_sheetnums):
                        rvtsheet = sheet.revit_sheet
                        rvtsheet.SheetNumber = sheetnum

            self._reset_psettings()

    def _export_combined_pdf_internal(self, target_sheets):
        WARNED_PAPER_SIZES.clear()
        doc = self.selected_doc
        dirPath = self.get_export_directory("PDF")
        PrintUtils.ensure_dir(dirPath)
        self.open_output_folder()
        combined_path = op.join(dirPath, "Ordered Sheet Set.pdf")
        if op.exists(combined_path) and not getattr(
            self, "_overwrite_existing", True
        ):
            return

        sheet_ids = [x.revit_sheet.Id for x in target_sheets if x.printable]
        if not sheet_ids:
            return

        optspdf = PrintUtils.pdf_opts(
            print_params=self.selected_print_setting.print_params)
        try:
            with forms.ProgressBar(
                    title="Exporting combined PDF...",
                    indeterminate=True):
                exported = PrintUtils.export_combined_pdf(
                    dirPath, sheet_ids, optspdf, doc, "Ordered Sheet Set")
        except Exception as e:
            logger.error('Failed to export combined PDF: %s', e)
            forms.alert('Failed to export combined PDF: {}'.format(e))
        else:
            if not exported:
                message = (
                    'Combined PDF export was incomplete; some sheets may be '
                    'missing.'
                    )
                logger.error(message)
                forms.alert(message)

    def _print_sheets_in_order(self, target_sheets):
        WARNED_PAPER_SIZES.clear()
        # make sure we can access the print config
        print_mgr = self._get_printmanager()
        print_mgr.PrintToFile = True
        per_sheet_psettings = self.selected_print_setting.allows_variable_paper

        # make sure you can print, construct print path and make directory
        dirPath = self.get_export_directory(self.export_format)
        if not self.custom_output_path:
            PrintUtils.ensure_dir(dirPath)
        doc = self.selected_doc
        pdfDir = (
            self.get_export_directory("PDF")
            if self.custom_output_path
            else dirPath
        )
        dwgDir = (
            self.get_export_directory("DWG")
            if self.custom_output_path
            else dirPath
        )
        if self.exports_pdf:
            PrintUtils.ensure_dir(pdfDir)
        if self.exports_dwg:
            PrintUtils.ensure_dir(dwgDir)

        if (
            self.selected_printer == "Revit Internal Printer"
            or self.exports_dwg
        ):
            self.open_output_folder()
        with revit.DryTransaction("Set Printer Settings", doc=self.selected_doc):
            try:
                if not per_sheet_psettings:
                    print_mgr.PrintSetup.CurrentPrintSetting = (
                        self.selected_print_setting.print_settings
                    )
                if not (
                    IS_REVIT_2022_OR_NEWER
                    and self.selected_printer == "Revit Internal Printer"
                ):
                    print_mgr.SelectNewPrintDriver(self.selected_printer)
                print_mgr.PrintRange = DB.PrintRange.Current
            except Exception as cpSetEx:
                forms.alert(
                    "Print setting is incompatible with printer.", expanded=str(cpSetEx)
                )
                return
            if target_sheets:
                if self.export_format == "BOTH":
                    with forms.ProgressBar(
                        step=1,
                        title="Exporting PDF & DWGs... " + "{value} of {max_value}",
                        cancellable=True,
                    ) as pb1:
                        pbTotal1 = len(target_sheets) * 2
                        pbCount1 = 1
                        for sheet in target_sheets:
                            if pb1.cancelled:
                                break
                            else:
                                if sheet.printable:
                                    if sheet.print_filename:
                                        print_filepath = op.join(
                                            pdfDir
                                            if self.export_format == "BOTH"
                                            else dirPath,
                                            sheet.print_filename
                                        )
                                        print_mgr.PrintToFileName = print_filepath

                                        # set the per-sheet print settings if required
                                        if per_sheet_psettings:
                                            print_mgr.PrintSetup.CurrentPrintSetting = (
                                                sheet.print_settings
                                            )

                                        if self._verify_print_filename(
                                            sheet.name, print_filepath
                                        ):
                                            try:
                                                pb1.update_progress(pbCount1, pbTotal1)
                                                pbCount1 += 1
                                                if (
                                                    IS_REVIT_2022_OR_NEWER
                                                    and self.selected_printer
                                                    == "Revit Internal Printer"
                                                ):
                                                    _params = (
                                                        sheet.print_settings.PrintParameters
                                                        if per_sheet_psettings
                                                        else self.selected_print_setting.print_params
                                                    )
                                                    optspdf = PrintUtils.pdf_opts(
                                                        print_params=_params
                                                    )
                                                    PrintUtils.export_sheet_pdf(
                                                        pdfDir,
                                                        sheet.revit_sheet,
                                                        optspdf,
                                                        doc,
                                                        sheet.print_filename,
                                                    )
                                                else:
                                                    print_mgr.SubmitPrint(
                                                        sheet.revit_sheet
                                                    )
                                            except Exception as e:
                                                logger.error(
                                                    "Failed to export PDF for sheet %s: %s",
                                                    sheet.number,
                                                    e,
                                                )
                                        else:
                                            pb1.update_progress(pbCount1, pbTotal1)
                                            pbCount1 += 1

                                        dwg_path = op.join(
                                            dwgDir,
                                            op.splitext(sheet.print_filename)[0] + ".dwg",
                                        )
                                        if self._verify_print_filename(
                                            sheet.name, dwg_path
                                        ):
                                            try:
                                                pb1.update_progress(pbCount1, pbTotal1)
                                                pbCount1 += 1
                                                optsdwg = PrintUtils.dwg_opts()
                                                PrintUtils.export_sheet_dwg(
                                                    dwgDir,
                                                    sheet.revit_sheet,
                                                    optsdwg,
                                                    doc,
                                                    sheet.print_filename,
                                                )
                                            except Exception as e:
                                                logger.error(
                                                    "Failed to export DWG for sheet %s: %s",
                                                    sheet.number,
                                                    e,
                                                )
                                        else:
                                            pb1.update_progress(pbCount1, pbTotal1)
                                            pbCount1 += 1
                                    else:
                                        pbCount1 += 2
                                        logger.debug(
                                            "Sheet %s does not have a valid file name.",
                                            sheet.number,
                                        )
                                else:
                                    pbCount1 += 2
                                    logger.debug(
                                        "Sheet %s is not printable. Skipping print.",
                                        sheet.number,
                                    )
                elif self.export_format == "DWG":
                    with forms.ProgressBar(
                        step=1,
                        title="Exporting DWGs... " + "{value} of {max_value}",
                        cancellable=True,
                    ) as pb1:
                        pbTotal1 = len(target_sheets)
                        pbCount1 = 1
                        for sheet in target_sheets:
                            if pb1.cancelled:
                                break
                            if sheet.printable and sheet.print_filename:
                                dwg_path = op.join(
                                    dwgDir,
                                    op.splitext(sheet.print_filename)[0] + ".dwg",
                                )
                                if self._verify_print_filename(
                                    sheet.name,
                                    dwg_path,
                                ):
                                    try:
                                        pb1.update_progress(pbCount1, pbTotal1)
                                        pbCount1 += 1
                                        optsdwg = PrintUtils.dwg_opts()
                                        PrintUtils.export_sheet_dwg(
                                            dwgDir,
                                            sheet.revit_sheet,
                                            optsdwg,
                                            doc,
                                            sheet.print_filename,
                                        )
                                    except Exception as e:
                                        logger.error(
                                            "Failed to export DWG for sheet %s: %s",
                                            sheet.number,
                                            e,
                                        )
                            else:
                                pbCount1 += 1
                                logger.debug(
                                    "Sheet %s is not printable or has no valid file name.",
                                    sheet.number,
                                )
                else:
                    with forms.ProgressBar(
                        step=1,
                        title="Exporting PDFs... " + "{value} of {max_value}",
                        cancellable=True,
                    ) as pb1:
                        pbTotal1 = len(target_sheets)
                        pbCount1 = 1
                        for sheet in target_sheets:
                            if pb1.cancelled:
                                break
                            else:
                                if sheet.printable:
                                    if sheet.print_filename:
                                        print_filepath = op.join(
                                            pdfDir
                                            if self.export_format in ("PDF", "BOTH")
                                            else dwgDir,
                                            sheet.print_filename
                                        )

                                        print_mgr.PrintToFileName = print_filepath

                                        if per_sheet_psettings:
                                            print_mgr.PrintSetup.CurrentPrintSetting = (
                                                sheet.print_settings
                                            )

                                        if self._verify_print_filename(
                                            sheet.name, print_filepath
                                        ):
                                            try:
                                                pb1.update_progress(pbCount1, pbTotal1)
                                                pbCount1 += 1
                                                if (
                                                    IS_REVIT_2022_OR_NEWER
                                                    and self.selected_printer
                                                    == "Revit Internal Printer"
                                                ):
                                                    _params = (
                                                        sheet.print_settings.PrintParameters
                                                        if per_sheet_psettings
                                                        else self.selected_print_setting.print_params
                                                    )
                                                    optspdf = PrintUtils.pdf_opts(
                                                        print_params=_params
                                                    )
                                                    PrintUtils.export_sheet_pdf(
                                                        pdfDir,
                                                        sheet.revit_sheet,
                                                        optspdf,
                                                        doc,
                                                        sheet.print_filename,
                                                    )
                                                else:
                                                    print_mgr.SubmitPrint(
                                                        sheet.revit_sheet
                                                    )
                                            except Exception as e:
                                                logger.error(
                                                    "Failed to export PDF for sheet %s: %s",
                                                    sheet.number,
                                                    e,
                                                )

                                    else:
                                        pbCount1 += 1
                                        logger.debug(
                                            "Sheet %s does not have a valid file name.",
                                            sheet.number,
                                        )
                                else:
                                    pbCount1 += 1
                                    logger.debug(
                                        "Sheet %s is not printable. Skipping print.",
                                        sheet.number,
                                    )

    def _print_linked_sheets_in_order(self, target_sheets, target_doc):
        WARNED_PAPER_SIZES.clear()
        dirPath = self.get_export_directory(self.export_format)
        doc = target_doc

        print_mgr = None
        if self.exports_pdf:
            print_mgr = self._get_printmanager()
            print_mgr.PrintToFile = True
            linked_pdf_dir = self.get_export_directory("PDF")
            if self.custom_output_path:
                PrintUtils.ensure_dir(linked_pdf_dir)
            if not (
                IS_REVIT_2022_OR_NEWER
                and self.selected_printer == "Revit Internal Printer"
            ):
                print_mgr.SelectNewPrintDriver(self.selected_printer)
            print_mgr.PrintRange = DB.PrintRange.Current

        if self.exports_dwg:
            linked_dwg_dir = self.get_export_directory("DWG")
            if self.custom_output_path:
                PrintUtils.ensure_dir(linked_dwg_dir)

        if self.selected_printer == "Revit Internal Printer" or self.exports_dwg:
            self.open_output_folder()

        if target_sheets:
            title = "Exporting Linked Sheets..."
            if self.export_format == "PDF":
                title = "Exporting Linked PDFs..."
            elif self.export_format == "DWG":
                title = "Exporting Linked DWGs..."
            with forms.ProgressBar(
                step=1,
                title=title + " " + "{value} of {max_value}",
                cancellable=True,
            ) as pb1:
                pbTotal1 = len(target_sheets) * (
                    2 if self.export_format == "BOTH" else 1
                )
                pbCount1 = 1
                for sheet in target_sheets:
                    if pb1.cancelled:
                        break
                    else:
                        if sheet.printable:
                            if sheet.print_filename:
                                print_filepath = op.join(
                                    linked_pdf_dir
                                    if self.exports_pdf
                                    else linked_dwg_dir,
                                    sheet.print_filename,
                                )
                                if self.exports_pdf:
                                    print_mgr.PrintToFileName = print_filepath
                                    if self._verify_print_filename(
                                        sheet.name, print_filepath
                                    ):
                                        try:
                                            pb1.update_progress(pbCount1, pbTotal1)
                                            pbCount1 += 1
                                            if (
                                                IS_REVIT_2022_OR_NEWER
                                                and self.selected_printer
                                                == "Revit Internal Printer"
                                            ):
                                                optspdf = PrintUtils.pdf_opts(
                                                    print_params=self.selected_print_setting.print_params
                                                )
                                                PrintUtils.export_sheet_pdf(
                                                    self.get_export_directory("PDF"),
                                                    sheet.revit_sheet,
                                                    optspdf,
                                                    doc,
                                                    sheet.print_filename,
                                                )
                                            else:
                                                print_mgr.SubmitPrint(sheet.revit_sheet)
                                        except Exception as e:
                                            logger.error(
                                                "Failed to export PDF for sheet %s: %s",
                                                sheet.number,
                                                e,
                                            )
                                if self.exports_dwg:
                                    try:
                                        dwg_path = op.join(
                                            self.get_export_directory("DWG"),
                                            op.splitext(sheet.print_filename)[0] + ".dwg",
                                        )
                                        if not self._verify_print_filename(
                                            sheet.name, dwg_path
                                        ):
                                            pb1.update_progress(pbCount1, pbTotal1)
                                            pbCount1 += 1
                                            continue
                                        pb1.update_progress(pbCount1, pbTotal1)
                                        pbCount1 += 1
                                        optsdwg = PrintUtils.dwg_opts()
                                        PrintUtils.export_sheet_dwg(
                                            self.get_export_directory("DWG"),
                                            sheet.revit_sheet,
                                            optsdwg,
                                            doc,
                                            sheet.print_filename,
                                        )
                                    except Exception as e:
                                        logger.error(
                                            "Failed to export DWG for sheet %s: %s",
                                            sheet.number,
                                            e,
                                        )
                            else:
                                pbCount1 += 1
                                logger.debug(
                                    "Sheet %s does not have a valid file name.",
                                    sheet.number,
                                )
                        else:
                            pbCount1 += 1
                            logger.debug(
                                "Sheet %s is not printable. Skipping print.",
                                sheet.number,
                            )

    def _reset_error(self):
        self.enable_element(self.print_b)
        self.hide_element(self.errormsg_block)
        self.errormsg_tb.Text = ""

    def _set_error(self, err_msg):
        if self.errormsg_tb.Text != err_msg:
            self.disable_element(self.print_b)
            self.show_element(self.errormsg_block)
            self.errormsg_tb.Text = err_msg

    def _update_print_indices(self, sheet_list):
        start_idx = self.index_start
        for idx, sheet in enumerate(sheet_list):
            sheet.print_index = INDEX_FORMAT.format(digits=self.index_digits).format(
                idx + start_idx
            )

    def _update_filename_template(self, template, value_type, value_getter):
        finder_pattern = r"{" + value_type + r":(.*?)}"
        for param_name in re.findall(finder_pattern, template):
            param_value = value_getter(param_name)
            repl_pattern = r"{" + value_type + ":" + param_name + r"}"
            if param_value:
                template = re.sub(repl_pattern, str(param_value), template)
            template = re.sub(repl_pattern, "", template)
        return template

    def _update_print_filename(self, template, sheet):
        # resolve sheet-level custom param values
        # get titleblock param values
        template = self._update_filename_template(
            template=template,
            value_type="tblock_param",
            value_getter=lambda x: (
                revit.query.get_param_value(
                    revit.query.get_param(sheet.revit_tblock, x)
                )
                or revit.query.get_param_value(
                    revit.query.get_param(sheet.revit_tblock_type, x)
                )
            ),
        )

        # get sheet param values
        template = self._update_filename_template(
            template=template,
            value_type="sheet_param",
            value_getter=lambda x: revit.query.get_param_value(
                revit.query.get_param(sheet.revit_sheet, x)
            ),
        )

        # get date for sortable list
        rev_date_str = sheet.revision.date or ""
        sortable_date = ""

        # Try to detect user's locale
        locale_tuple = locale.getdefaultlocale()
        user_locale = locale_tuple[0] if locale_tuple and locale_tuple[0] else "en_GB"
        dayfirst = not user_locale.startswith("en_US")

        # Try several common patterns
        date_formats = ["%d.%m.%y", "%m.%d.%y", "%d/%m/%y", "%m/%d/%y"]
        if not dayfirst:
            date_formats = ["%m.%d.%y", "%m/%d/%y", "%d.%m.%y", "%d/%m/%y"]

        for fmt in date_formats:
            try:
                parsed = datetime.datetime.strptime(rev_date_str, fmt)
                sortable_date = parsed.strftime("%Y%m%d")
                break
            except (ValueError, TypeError):
                continue

        sheet.revision_date_sortable = sortable_date
        sheet.revision_number_sortable = (
            str(sheet.revision.number or "").strip()
        )
        sheet.revision_date = str(sheet.revision.date or "").strip()
        try:
            sheet.revision_sequence_sortable = int(
                sheet.revision.sequence or 0
            )
        except Exception:
            sheet.revision_sequence_sortable = 0
        sheet.revision_sequence = str(sheet.revision.sequence or "").strip()
        try:
            sheet.revision_number_numeric = int(
                re.sub(r"[^0-9]", "", sheet.revision_number_sortable) or 0
            )
        except Exception:
            sheet.revision_number_numeric = 0
        # resolved the fixed formatters
        try:
            output_fname = template.format(
                index=sheet.print_index,
                number=sheet.number,
                name=sheet.name,
                name_dash=sheet.name.replace(" ", "-"),
                name_underline=sheet.name.replace(" ", "_"),
                current_date=coreutils.current_date(),
                issue_date=sheet.issue_date,
                rev_number=sheet.revision.number if sheet.revision else "",
                rev_desc=sheet.revision.desc if sheet.revision else "",
                rev_date=sheet.revision.date if sheet.revision else "",
                proj_name=self.project_info.name,
                proj_number=self.project_info.number,
                proj_building_name=self.project_info.building_name,
                proj_issue_date=self.project_info.issue_date,
                proj_org_name=self.project_info.org_name,
                proj_status=self.project_info.status,
                username=HOST_APP.username,
                revit_version=HOST_APP.version,
            )
        except Exception as ferr:
            output_fname = ""
            if isinstance(ferr, KeyError):
                self._set_error("Unknown key in selected naming format")
        # and set the sheet file name
        sheet.print_filename = output_fname

    def _update_print_filenames(self, sheet_list):
        doc = self.selected_doc
        naming_fmt = self.selected_naming_format
        if naming_fmt:
            template = naming_fmt.template
            # resolve project-level custom param values
            # project info param values
            template = self._update_filename_template(
                template=template,
                value_type="proj_param",
                value_getter=lambda x: revit.query.get_param_value(
                    doc.ProjectInformation.LookupParameter(x)
                ),
            )

            # global param values
            template = self._update_filename_template(
                template=template,
                value_type="glob_param",
                value_getter=lambda x: revit.query.get_param_value(
                    revit.query.get_global_parameter(x, doc=doc)
                ),
            )

            for sheet in sheet_list:
                self._update_print_filename(template, sheet)

    def _find_sheet_tblock(self, revit_sheet, tblocks):
        for tblock in tblocks:
            view_sheet = revit_sheet.Document.GetElement(tblock.OwnerViewId)
            if view_sheet.Id == revit_sheet.Id:
                return tblock

    def _get_sheet_printsettings(self, tblocks, psettings):
        tblock_printsettings = {}
        sheet_printsettings = {}
        for tblock in tblocks:
            tblock_psetting = None
            sheet = self.selected_doc.GetElement(tblock.OwnerViewId)
            # build a unique id for this tblock
            tblock_tform = tblock.GetTotalTransform()
            tblock_tid = get_elementid_value(tblock.GetTypeId())
            tblock_tid = (
                tblock_tid * 100 + tblock_tform.BasisX.X * 10 + tblock_tform.BasisX.Y
            )
            # can not use None as default. see notes below
            tblock_psetting = tblock_printsettings.get(tblock_tid, None)
            # if found a tblock print settings, assign that to sheet
            if tblock_psetting:
                sheet_printsettings[sheet.SheetNumber] = tblock_psetting
            # otherwise, analyse the tblock and determine print settings
            else:
                # try the type parameter "Print Setting"
                tblock_type = tblock.Document.GetElement(tblock.GetTypeId())
                if tblock_type:
                    psparam = tblock_type.LookupParameter("Print Setting")
                    if psparam:
                        psetting_name = psparam.AsString()
                        psparam_psetting = next(
                            (x for x in psettings if x.Name == psetting_name), None
                        )
                        if psparam_psetting:
                            tblock_psetting = TitleBlockPrintSettings(
                                psettings=[psparam_psetting], set_by_param=True
                            )
                # otherwise, try to detect applicable print settings
                # based on title block geometric properties
                if not tblock_psetting:
                    tblock_psetting = TitleBlockPrintSettings(
                        psettings=revit.query.get_titleblock_print_settings(
                            tblock, self.selected_printer, psettings
                        ),
                        set_by_param=False,
                    )
                # the analysis result might be None
                tblock_printsettings[tblock_tid] = tblock_psetting
                sheet_printsettings[sheet.SheetNumber] = tblock_psetting
        return sheet_printsettings

    def _reset_psettings(self):
        if self._init_psettings:
            print_mgr = self._get_printmanager()
            with revit.Transaction("Revert to Original Print Settings"):
                print_mgr.PrintSetup.CurrentPrintSetting = self._init_psettings

    def _update_index_slider(self):
        index_digits = coreutils.get_integer_length(
            len(self._scheduled_sheets) + self.index_start
        )
        self.index_slider.Minimum = max([index_digits, 2])
        self.index_slider.Maximum = self.index_slider.Minimum + 3

    # event handlers
    def doclist_changed(self, sender, args):
        self.project_info = revit.query.get_project_info(doc=self.selected_doc)
        self._setup_printers()
        self._setup_print_settings()
        self._setup_sheet_list()

    def _rebuild_scheduled_sheets(self):
        print_settings = None
        tblocks = revit.query.get_elements_by_categories(
            [DB.BuiltInCategory.OST_TitleBlocks], doc=self.selected_doc
        )
        if self.selected_sheetlist and self.has_print_settings:
            rev_cfg = DB.RevisionSettings.GetRevisionSettings(revit.doc)
            if self.selected_print_setting.allows_variable_paper:
                sheet_printsettings = self._get_sheet_printsettings(
                    tblocks, revit.query.get_all_print_settings(doc=self.selected_doc)
                )
                self.show_element(self.varsizeguide)
                self.show_element(self.psettingcol)
                self._scheduled_sheets = [
                    ViewSheetListItem(
                        view_sheet=x,
                        view_tblock=self._find_sheet_tblock(x, tblocks),
                        print_settings=sheet_printsettings.get(x.SheetNumber, None),
                        rev_settings=rev_cfg,
                    )
                    for x in self.selected_sheetlist.get_sheets(doc=self.selected_doc)
                ]
            else:
                print_settings = self.selected_print_setting.print_settings
                self.hide_element(self.varsizeguide)
                self.hide_element(self.psettingcol)
                self._scheduled_sheets = [
                    ViewSheetListItem(
                        view_sheet=x,
                        view_tblock=self._find_sheet_tblock(x, tblocks),
                        print_settings=TitleBlockPrintSettings(
                            psettings=[print_settings], set_by_param=False
                        ),
                        rev_settings=rev_cfg,
                    )
                    for x in self.selected_sheetlist.get_sheets(doc=self.selected_doc)
                ]
        self._update_combine_option()
        self.options_changed(None, None)

    def sheet_index_changed(self, sender, args):
        self._clear_grid_presentation_state()
        self._rebuild_scheduled_sheets()
        self._save_session_grid_state()

    def printsettings_changed(self, sender, args):
        if not self._scheduled_sheets:
            self._rebuild_scheduled_sheets()
            self._save_session_grid_state()
            return
        state = self._capture_grid_state()
        self._rebuild_scheduled_sheets()
        self._restore_grid_state(state)
        self._save_session_grid_state()

    def sheetlist_changed(self, sender, args):
        self.printsettings_changed(sender, args)

    def printers_changed(self, sender, args):
        print_mgr = self._get_printmanager()

        if self.selected_printer == "Revit Internal Printer":
            self._save_session_grid_state()
            return
        print_mgr.SelectNewPrintDriver(self.selected_printer)
        self._setup_print_settings()
        self._save_session_grid_state()

    def exportformat_changed(self, sender, args):
        if not getattr(self, "_initialized", False):
            return
        self.options_changed(sender, args)
        self._save_session_grid_state()

    def outputroute_changed(self, sender, args):
        if not getattr(self, "_initialized", False):
            return
        if self.custom_output_path:
            self.issuereason_dp.Visibility = Visibility.Visible
        else:
            self.issuereason_dp.Visibility = Visibility.Collapsed
        self._update_browse_visibility()
        self.outputpath_changed(sender, args)

    def _update_browse_visibility(self):
        if not hasattr(self, "browsefolder_dp"):
            return
        if self.custom_output_path:
            self.browsefolder_dp.Visibility = Visibility.Visible
        else:
            self.browsefolder_dp.Visibility = Visibility.Collapsed
        if self.issue_template_uses_browse:
            self.browsefolder_label.Visibility = Visibility.Visible
            self.browsefolder_btn.Visibility = Visibility.Visible
        else:
            self.browsefolder_label.Visibility = Visibility.Collapsed
            self.browsefolder_btn.Visibility = Visibility.Collapsed

    def browsefolder_clicked(self, sender, args):
        selected_folder = forms.pick_folder(
            title="Select Issue Target Folder",
            init_dir=self._browse_folder,
        )
        if selected_folder:
            self._browse_folder = selected_folder
            self.outputpath_changed(sender, args)

    def outputpath_changed(self, sender, args):
        if not getattr(self, "_initialized", False):
            return
        self.outputpath_preview_tb.Text = self.get_output_path_preview()
        self._save_session_grid_state()

    def openoutput_changed(self, sender, args):
        if not getattr(self, "_initialized", False):
            return
        self._save_session_grid_state()

    def open_output_folder(self):
        if not getattr(self, "openoutput_cb", None):
            return
        if not self.openoutput_cb.IsChecked:
            return
        if not self.custom_output_path:
            folder = self.get_export_directory(self.export_format)
        else:
            folder = self.get_output_folder_for_explorer()
        if folder:
            PrintUtils.ensure_dir(folder)
            PrintUtils.open_dir(folder)

    def options_changed(self, sender, args):
        if not hasattr(self, "sheets_lb"):
            return
        grid_state = self._capture_grid_state()
        self._reset_error()

        if self.export_format == "PDF":
            self.combine_cb.Visibility = Visibility.Visible
            self.combine_cb.IsEnabled = True
        else:
            self.combine_cb.Visibility = Visibility.Collapsed
            self.combine_cb.IsEnabled = False
            self.combine_cb.IsChecked = False

        # update index digit range
        self._update_index_slider()

        # reverse sheet if reverse is set
        sheet_list = [x for x in self._scheduled_sheets]
        if self.reverse_print:
            sheet_list.reverse()

        if self.combine_cb.IsChecked:
            self.hide_element(self.order_sp)
            self.hide_element(self.namingformat_dp)
            self.hide_element(self.pfilename)
            self.exportformat_cb.IsEnabled = False
        else:
            self.show_element(self.order_sp)
            self.show_element(self.namingformat_dp)
            self.show_element(self.pfilename)
            self.exportformat_cb.IsEnabled = True

        if self.selected_doc.IsLinked:
            self.exportformat_cb.IsEnabled = False

        # decide whether to show the placeholders or not
        if not self.show_placeholders:
            self.indexspace_cb.IsEnabled = True
            # update print indices with placeholder sheets
            self._update_print_indices(sheet_list)
            # remove placeholders if requested
            printable_sheets = []
            for sheet in sheet_list:
                if sheet.printable:
                    printable_sheets.append(sheet)
            # update print indices without placeholder sheets
            if not self.include_placeholders:
                self._update_print_indices(printable_sheets)
            self._all_sheets_list = printable_sheets
            self.sheet_list = printable_sheets
        else:
            self.indexspace_cb.IsChecked = True
            self.indexspace_cb.IsEnabled = False
            # update print indices
            self._update_print_indices(sheet_list)
            # Show all sheets
            self._all_sheets_list = sheet_list
            self.sheet_list = sheet_list

        # update sheet naming formats
        self._update_print_filenames(sheet_list)
        self._apply_sheet_search(grid_state)
        self._save_session_grid_state()

    def set_sheet_printsettings(self, sender, args):
        if self.selected_printable_sheets:
            # make sure none of the sheets has readonly print setting
            if any(x.read_only for x in self.selected_printable_sheets):
                forms.alert(
                    "Print settings has been set by titleblock "
                    "for one or more sheets and can only be changed "
                    "by modifying the titleblock print setting"
                )
                return

            all_psettings = [x for x in self.print_settings if x.is_user_defined]
            sheet_psettings = self.selected_printable_sheets[0].all_print_settings
            if sheet_psettings:
                options = {
                    "Matching Print Settings": self._get_psetting_items(
                        doc=self.selected_doc, psettings=sheet_psettings
                    ),
                    "All Print Settings": all_psettings,
                }
            else:
                options = all_psettings or []

            if options:
                psetting_item = forms.SelectFromList.show(
                    options,
                    name_attr="name",
                    group_selector_title="Print Settings:",
                    default_group="Matching Print Settings",
                    title="Select Print Setting",
                    item_container_template=self.Resources["printSettingsItem"],
                    width=450,
                    height=400,
                )
                if psetting_item:
                    for sheet in self.selected_printable_sheets:
                        sheet.print_settings = psetting_item
            else:
                forms.alert("There are no print settings in this model.")

    def sheet_selection_changed(self, sender, args):
        if not getattr(self, "_initialized", False):
            return
        if self.selected_printable_sheets:
            self._save_session_grid_state()
            return self.enable_element(self.sheetopts_wp)
        self._save_session_grid_state()
        self.disable_element(self.sheetopts_wp)

    def validate_index_start(self, sender, args):
        args.Handled = re.match(r"[^0-9]+", args.Text)

    def rest_index(self, sender, args):
        self.indexstart_tb.Text = "0"

    def edit_formats(self, sender, args):
        editfmt_wnd = EditNamingFormatsWindow(
            "EditNamingFormats.xaml", start_with=self.selected_naming_format
        )
        editfmt_wnd.show_dialog()
        self.namingformat_cb.ItemsSource = editfmt_wnd.naming_formats
        self.namingformat_cb.SelectedItem = editfmt_wnd.selected_naming_format
        self._update_browse_visibility()
        self.outputpath_changed(sender, args)

    def copy_filenames(self, sender, args):
        if self.selected_sheets:
            filenames = [x.print_filename for x in self.selected_sheets]
            script.clipboard_copy("\n".join(filenames))

    def print_sheets(self, sender, args):
        if self.sheet_list:
            if self.issue_template_uses_browse and not self._browse_folder:
                selected_folder = forms.pick_folder(
                    title="Select Issue Target Folder",
                )
                if not selected_folder:
                    return
                self._browse_folder = selected_folder
                self.outputpath_changed(sender, args)

            selected_only = False
            if self.selected_sheets:
                opts = forms.alert(
                    "You have a series of sheets selected. Do you want to "
                    "print the selected sheets or all sheets?",
                    options=["Only Selected Sheets", "All Scheduled Sheets"],
                )
                selected_only = opts == "Only Selected Sheets"

            target_sheets = self.selected_sheets if selected_only else self.sheet_list

            if not self._confirm_existing_outputs(target_sheets):
                return

            if not self.combine_print:
                # verify all sheets have print settings
                if self.selected_print_setting.allows_variable_paper and not all(
                    x.print_settings for x in target_sheets
                ):
                    forms.alert(
                        "Not all sheets have a print setting assigned to them. "
                        "Select sheets and assign print settings."
                    )
                    return
                # confirm print if a lot of sheets are going to be printed
                printable_count = len([x for x in target_sheets if x.printable])
                if printable_count > 5:
                    # prepare warning message
                    sheet_count = len(target_sheets)
                    message = str(printable_count)
                    if printable_count != sheet_count:
                        message += " (out of {} total)".format(sheet_count)

                    if not forms.alert(
                        "Are you sure you want to print {} "
                        "sheets individually? The process can "
                        "not be cancelled.".format(message),
                        ok=False,
                        yes=True,
                        no=True,
                    ):
                        return
            if not self._confirm_loaded_keynotes():
                return

            # close window and submit print
            self.Close()
            if self.combine_print:
                self._print_combined_sheets_in_order(target_sheets)
            else:
                if self.selected_doc.IsLinked:
                    self._print_linked_sheets_in_order(target_sheets, self.selected_doc)
                else:
                    self._print_sheets_in_order(target_sheets)


def cleanup_sheetnumbers(doc):
    sheets = revit.query.get_sheets(doc=doc)
    with revit.Transaction("Cleanup Sheet Numbers", doc=doc):
        for sheet in sheets:
            sheet.SheetNumber = sheet.SheetNumber.replace(NPC, "")


# verify model is printable
forms.check_modeldoc(exitscript=True)
# ensure there is nothing selected
revit.selection.get_selection().clear()

# TODO: add copy filenames to sheet list
if EXEC_PARAMS.config_mode:
    open_docs = forms.select_open_docs(check_more_than_one=False)
    if open_docs:
        for open_doc in open_docs:
            cleanup_sheetnumbers(open_doc)
else:
    PrintSheetsWindow("PrintSheets.xaml").ShowDialog()
