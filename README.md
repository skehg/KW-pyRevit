# KW-pyRevit
KW Tools for pyRevit

## Room Callouts

The Views panel's Room Callouts tool targets pyRevit 7 with CPython 3.12 and
Revit 2023 or newer. Select rooms in a floor, engineering/structural, or
ceiling plan, or pick them after launching the tool. Choose a view-aligned
rectangle or the outer room footprint and a non-negative offset (100 mm by
default; unitless values use project length units). Curves are approximated by
straight segments; disconnected or
invalid boundaries are reported. Build view names with the ReValue chip editor:
choose Parameter and Text chips, with case conversions and token selections
configured on each Parameter chip.
The first-use default is `number - name`; duplicates receive suffixes. All
selected rooms are created as one transaction.
Optionally choose a compatible view template: floor and structural plans show
floor, structural, and area plan templates; ceiling plans show ceiling plan
templates. The default leaves Revit's template assignment unchanged.
The last accepted boundary, offset, template, and naming composition are
remembered per document until Revit closes; cancelling the dialog does not
change them. Names are previewed using the first selected room. Missing or
ambiguous room parameters and invalid names stop creation before the transaction.
Preselected rooms are processed by room number (then element ID); rooms picked
after launching are processed in pick order. Parameter sequences follow this
order. Previously saved source chips are converted to Parameter chips; remove
any saved Counter chips before creating callouts.

Revit's API does not support creating callouts in area plans. Compatibility
with future Revit releases is a target, not a guarantee; validate each release
and CPython runtime before deployment.

## Agent-assisted development

The [workspace instructions](.github/copilot-instructions.md) connect the [four agents](.github/agents) and [task-specific skills](.github/skills). Use the orchestrator for multi-part work, the pyRevit engineer for command logic, the UI/UX engineer for interfaces, and QA for independent review. Small changes can stay direct.

The [tooling skill](.github/skills/workspace-tooling/SKILL.md) explains how to use installed VS Code extensions, pyRevit MCP, and Penpot MCP without assuming unavailable capabilities. Extension commands are not automatically chat tools; actual runtime and design checks require the relevant connected session.

Each handoff should carry acceptance criteria, runtime targets, file ownership, and verification evidence. Reports distinguish static/unit checks from live Revit/UI tests and explicitly identify blocked or unrun checks. Live writes, including rollback previews, require an approved test document and scope.
