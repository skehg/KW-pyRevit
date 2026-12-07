import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


BUNDLE = Path(__file__).resolve().parents[1]


class ElementId:
    def __init__(self, value):
        self.value = value

    def ToString(self):
        return str(self.value)


class NetList(list):
    def Add(self, item):
        self.append(item)

    @classmethod
    def __class_getitem__(cls, unused):
        return cls


class TransactionStatus:
    Started = "started"
    Committed = "committed"
    RolledBack = "rolled back"


class Transaction:
    def __init__(self, doc, name):
        self.doc = doc
        self.status = None
        doc.transaction = self

    def Start(self):
        self.status = TransactionStatus.Started
        return self.status

    def GetStatus(self):
        return self.status

    def Commit(self):
        self.status = TransactionStatus.Committed
        return self.status

    def RollBack(self):
        self.status = TransactionStatus.RolledBack
        return self.status

    def Dispose(self):
        pass


class Issue:
    def __init__(self, name, element_id, can_delete=True):
        self.name = name
        self.element_id = element_id
        self.can_delete = can_delete


class Document:
    def __init__(self, issues, extra_deleted=None):
        self.issues = issues
        self.extra_deleted = extra_deleted or []
        self.transaction = None

    def Delete(self, ids):
        return list(ids) + self.extra_deleted


class Scanner:
    def scan(self, doc):
        return doc.issues


def load_action():
    db = types.ModuleType("Autodesk.Revit.DB")
    db.ElementId = ElementId
    db.Transaction = Transaction
    db.TransactionStatus = TransactionStatus
    generic = types.ModuleType("System.Collections.Generic")
    generic.List = NetList
    scanner = types.ModuleType("fcm.scanners.line_pattern_scanner")
    scanner.LinePatternScanner = Scanner
    modules = {
        "Autodesk": types.ModuleType("Autodesk"),
        "Autodesk.Revit": types.ModuleType("Autodesk.Revit"),
        "Autodesk.Revit.DB": db,
        "System": types.ModuleType("System"),
        "System.Collections": types.ModuleType("System.Collections"),
        "System.Collections.Generic": generic,
        "fcm": types.ModuleType("fcm"),
        "fcm.scanners": types.ModuleType("fcm.scanners"),
        "fcm.scanners.line_pattern_scanner": scanner,
    }
    spec = importlib.util.spec_from_file_location(
        "line_pattern_delete_action",
        str(BUNDLE / "fcm" / "actions" / "line_pattern_delete_action.py"),
    )
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module.delete_line_patterns


delete_line_patterns = load_action()


def row(issue):
    return types.SimpleNamespace(Issue=issue)


class LinePatternDeletionTests(unittest.TestCase):
    def test_used_pattern_can_be_deleted_with_unused_pattern(self):
        unused = Issue("Unused", ElementId(1))
        used = Issue("Used", ElementId(2), False)
        doc = Document([unused, used])
        self.assertEqual(delete_line_patterns(doc, [row(unused), row(used)]), 2)
        self.assertEqual(doc.transaction.status, TransactionStatus.Committed)

    def test_missing_patterns_are_rejected_before_transaction(self):
        selected = Issue("Pattern", ElementId(1))
        doc = Document([])
        with self.assertRaisesRegex(ValueError, "no longer exists"):
            delete_line_patterns(doc, [row(selected)])
        self.assertIsNone(doc.transaction)

    def test_selected_patterns_commit_once(self):
        selected = Issue("Unused", ElementId(1))
        doc = Document([selected])
        self.assertEqual(delete_line_patterns(doc, [row(selected)]), 1)
        self.assertEqual(doc.transaction.status, TransactionStatus.Committed)

    def test_additional_deleted_elements_cause_rollback(self):
        selected = Issue("Unused", ElementId(1))
        doc = Document([selected], [ElementId(9)])
        with self.assertRaisesRegex(RuntimeError, "additional elements"):
            delete_line_patterns(doc, [row(selected)])
        self.assertEqual(doc.transaction.status, TransactionStatus.RolledBack)


class LinePatternScannerTests(unittest.TestCase):
    def test_reports_all_categories_and_deduplicates_cut_and_projection(self):
        class Pattern:
            def __init__(self, value, name):
                self.Id = ElementId(value)
                self.Name = name

        class ImportInstance:
            pass

        class CADLinkType:
            pass

        class GraphicsStyleType:
            Projection = "projection"
            Cut = "cut"

        class Category:
            def __init__(self, value, name, category_type, pattern, children=()):
                self.Id = ElementId(value)
                self.Name = name
                self.CategoryType = category_type
                self.pattern = pattern
                self.SubCategories = children

            def GetLinePatternId(self, style):
                return self.pattern

        used_id = ElementId(1)
        none_id = ElementId(-1)
        model = Category(10, "Fire Protection", "Model", used_id)
        annotation = Category(11, "Reference Planes", "Annotation", used_id)
        layer = Category(13, "Layer 1", "Model", used_id)
        imported = Category(12, "Drawing.dwg", "Model", none_id, [layer])
        single = Category(14, "Single Category", "Model", ElementId(3))
        doc = types.SimpleNamespace(
            Settings=types.SimpleNamespace(Categories=[model, annotation, imported, single]),
            collections={
                Pattern: [Pattern(1, "Used"), Pattern(2, "Ready"), Pattern(3, "Single")],
                ImportInstance: [types.SimpleNamespace(Category=imported)],
                CADLinkType: [],
            },
        )

        class Collector:
            def __init__(self, document):
                self.document = document

            def OfClass(self, element_class):
                return self.document.collections[element_class]

        class ScannerIssue:
            def __init__(self, **kwargs):
                self.__dict__.update(kwargs)

        db = types.ModuleType("Autodesk.Revit.DB")
        db.FilteredElementCollector = Collector
        db.GraphicsStyleType = GraphicsStyleType
        db.LinePatternElement = Pattern
        db.ImportInstance = ImportInstance
        db.CADLinkType = CADLinkType
        interfaces = types.ModuleType("fcm.interfaces")
        interfaces.IScanner = object
        models = types.ModuleType("fcm.models")
        models.Issue = ScannerIssue
        models.Severity = types.SimpleNamespace(WARNING="Warning", INFO="Info")
        modules = {
            "Autodesk": types.ModuleType("Autodesk"),
            "Autodesk.Revit": types.ModuleType("Autodesk.Revit"),
            "Autodesk.Revit.DB": db,
            "fcm": types.ModuleType("fcm"),
            "fcm.interfaces": interfaces,
            "fcm.models": models,
        }
        spec = importlib.util.spec_from_file_location(
            "line_pattern_scanner",
            str(BUNDLE / "fcm" / "scanners" / "line_pattern_scanner.py"),
        )
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, modules):
            spec.loader.exec_module(module)
        issues = {issue.name: issue for issue in module.LinePatternScanner().scan(doc)}
        self.assertEqual(issues["Used"].metadata["object_types"], "Annotation, Import, Model")
        self.assertEqual(
            issues["Used"].metadata["categories"].splitlines(),
            ["Annotation", "    Reference Planes", "Import", "    Drawing.dwg :: Layer 1",
             "Model", "    Fire Protection"],
        )
        self.assertTrue(issues["Used"].metadata["has_references"])
        self.assertTrue(issues["Used"].can_delete)
        self.assertEqual(issues["Single"].metadata["object_types"], "Model")
        self.assertEqual(issues["Single"].metadata["categories"], "Single Category")
        self.assertFalse(issues["Ready"].metadata["has_references"])
        self.assertEqual(issues["Ready"].metadata["categories"], "")


if __name__ == "__main__":
    unittest.main()
