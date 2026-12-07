# -*- coding: utf-8 -*-

from System.Collections.Generic import List

from Autodesk.Revit.DB import ElementId, Transaction, TransactionStatus

from fcm.scanners.line_pattern_scanner import LinePatternScanner


def delete_line_patterns(doc, rows):
    if not rows:
        raise ValueError("Select at least one line pattern.")

    current = {
        issue.element_id.ToString(): issue
        for issue in LinePatternScanner().scan(doc)
    }
    ids = List[ElementId]()
    selected = set()
    for row in rows:
        element_id = row.Issue.element_id
        key = element_id.ToString()
        issue = current.get(key)
        if issue is None:
            raise ValueError("A selected line pattern no longer exists. Refresh and try again.")
        if key not in selected:
            ids.Add(element_id)
            selected.add(key)

    transaction = Transaction(doc, "Delete Line Patterns")
    try:
        if transaction.Start() != TransactionStatus.Started:
            raise RuntimeError("Could not start the line pattern deletion transaction.")
        deleted = set(element_id.ToString() for element_id in doc.Delete(ids))
        if deleted != selected:
            raise RuntimeError(
                "Revit would delete additional elements or did not delete all selected patterns. "
                "The operation was rolled back."
            )
        status = transaction.Commit()
        if status != TransactionStatus.Committed:
            raise RuntimeError("Line pattern deletion did not commit (status: {0}).".format(status))
    except Exception:
        if transaction.GetStatus() == TransactionStatus.Started:
            transaction.RollBack()
        raise
    finally:
        transaction.Dispose()
    return len(selected)
