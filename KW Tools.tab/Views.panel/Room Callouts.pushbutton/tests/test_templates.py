import ast
import pathlib
import types
import unittest


path = pathlib.Path(__file__).resolve().parents[1] / "script.py"
tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
functions = [node for node in tree.body
             if isinstance(node, ast.FunctionDef)
             and node.name in ("create_callouts", "compatible_templates")]
namespace = {}
exec(compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"), namespace)


class Callout:
    def __init__(self, valid):
        self.valid = valid
        self.ViewTemplateId = "revit-default"

    def IsValidViewTemplate(self, template_id):
        return self.valid


class Document:
    def __init__(self, validity):
        self.validity = iter(validity)
        self.created = []


class Transaction:
    def __init__(self, doc, name):
        self.doc = doc
        self.status = "started"

    def Start(self):
        return self.status

    def Commit(self):
        self.status = "committed"
        return self.status

    def GetStatus(self):
        return self.status

    def RollBack(self):
        self.doc.created.clear()
        self.status = "rolled back"


def create_callout(doc, parent_id, type_id, point1, point2):
    child = Callout(next(doc.validity))
    doc.created.append(child)
    return child


namespace["DB"] = types.SimpleNamespace(
    Transaction=Transaction,
    TransactionStatus=types.SimpleNamespace(Started="started", Committed="committed"),
    ViewSection=types.SimpleNamespace(CreateCallout=create_callout),
    ViewType=types.SimpleNamespace(
        FloorPlan="floor", EngineeringPlan="structural", AreaPlan="area",
        CeilingPlan="ceiling"
    ),
)


class TemplateTests(unittest.TestCase):
    def setUp(self):
        self.view = types.SimpleNamespace(Id=1, GetTypeId=lambda: 2)
        room = types.SimpleNamespace(Number="1", Id=3)
        self.prepared = [(room, "1 - Room", None, (1, 2), False)]

    def test_selected_template_is_assigned_and_default_is_preserved(self):
        doc = Document([True, True])
        namespace["create_callouts"](doc, self.view, self.prepared)
        namespace["create_callouts"](doc, self.view, self.prepared, "template-id")
        self.assertEqual(doc.created[0].ViewTemplateId, "revit-default")
        self.assertEqual(doc.created[1].ViewTemplateId, "template-id")

    def test_incompatible_template_rolls_back_the_batch(self):
        doc = Document([True, False])
        with self.assertRaisesRegex(ValueError, "not valid"):
            namespace["create_callouts"](
                doc, self.view, self.prepared * 2, "template-id"
            )
        self.assertEqual(doc.created, [])

    def test_templates_match_parent_plan_group_and_compatibility(self):
        types_ = namespace["DB"].ViewType
        templates = [
            types.SimpleNamespace(Name=name, Id=name, ViewType=view_type)
            for name, view_type in (
                ("Floor", types_.FloorPlan),
                ("Structural", types_.EngineeringPlan),
                ("Area", types_.AreaPlan),
                ("Ceiling", types_.CeilingPlan),
                ("Elevation", "elevation"),
                ("Invalid", types_.FloorPlan),
            )
        ]
        namespace["query"] = types.SimpleNamespace(
            get_all_view_templates=lambda doc, view_types: [
                template for template in templates if template.ViewType in view_types
            ]
        )
        for parent_type in (types_.FloorPlan, types_.EngineeringPlan, types_.AreaPlan):
            view = types.SimpleNamespace(
                ViewType=parent_type, IsValidViewTemplate=lambda id_: id_ != "Invalid"
            )
            with self.subTest(parent=parent_type):
                result = namespace["compatible_templates"](None, view)
                self.assertEqual([template.Name for template in result],
                                 ["Area", "Floor", "Structural"])
        view = types.SimpleNamespace(
            ViewType=types_.CeilingPlan, IsValidViewTemplate=lambda id_: True
        )
        result = namespace["compatible_templates"](None, view)
        self.assertEqual([template.Name for template in result], ["Ceiling"])


if __name__ == "__main__":
    unittest.main()
