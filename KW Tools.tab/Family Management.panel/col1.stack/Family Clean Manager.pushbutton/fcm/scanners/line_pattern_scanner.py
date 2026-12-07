# -*- coding: utf-8 -*-

from Autodesk.Revit.DB import (
    CADLinkType,
    FilteredElementCollector,
    GraphicsStyleType,
    ImportInstance,
    LinePatternElement,
)

from fcm.interfaces import IScanner
from fcm.models import Issue, Severity


class LinePatternScanner(IScanner):
    CATEGORY = "Line Patterns"

    def scan(self, doc):
        patterns = list(FilteredElementCollector(doc).OfClass(LinePatternElement))
        references = {pattern.Id.ToString(): {} for pattern in patterns}
        import_category_ids = set()
        for element_class in (ImportInstance, CADLinkType):
            for element in FilteredElementCollector(doc).OfClass(element_class):
                if element.Category is not None:
                    import_category_ids.add(element.Category.Id.ToString())

        for parent in doc.Settings.Categories:
            is_import = parent.Id.ToString() in import_category_ids
            categories = [(parent, parent.Name, is_import)]
            while categories:
                category, name, is_import = categories.pop()
                is_import = is_import or category.Id.ToString() in import_category_ids
                categories.extend(
                    (subcategory, "{0} :: {1}".format(name, subcategory.Name), is_import)
                    for subcategory in category.SubCategories
                )
                object_type = "Import" if is_import else str(category.CategoryType)
                if object_type == "AnalyticalModel":
                    object_type = "Analytical Model"
                for style in (GraphicsStyleType.Projection, GraphicsStyleType.Cut):
                    pattern_id = category.GetLinePatternId(style)
                    if pattern_id is not None and pattern_id.ToString() in references:
                        references[pattern_id.ToString()][category.Id.ToString()] = (
                            object_type, name
                        )

        issues = []
        for pattern in patterns:
            uses = sorted(
                references[pattern.Id.ToString()].values(),
                key=lambda use: (use[0].lower(), use[1].lower()),
            )
            object_types = sorted(set(use[0] for use in uses))
            categories = []
            previous_type = None
            for object_type, name in uses:
                if len(object_types) > 1:
                    if object_type != previous_type:
                        categories.append(object_type)
                        previous_type = object_type
                    categories.append("    {0}".format(name))
                else:
                    categories.append(name)
            if uses:
                notes = "Category graphics: {0} assignment(s); {1}".format(
                    len(uses), "; ".join(use[1] for use in uses[:2])
                )
            else:
                notes = "No category graphics references found"
            issues.append(
                Issue(
                    category=self.CATEGORY,
                    name=pattern.Name,
                    element_id=pattern.Id,
                    severity=Severity.WARNING if uses else Severity.INFO,
                    can_delete=True,
                    notes=notes,
                    metadata={
                        "object_types": ", ".join(object_types),
                        "categories": "\n".join(categories),
                        "has_references": bool(uses),
                    },
                )
            )
        issues.sort(key=lambda issue: issue.name.lower())
        return issues
