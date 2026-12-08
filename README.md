# KW-pyRevit
KW Tools for pyRevit

## Room Callouts

The Views panel's Room Callouts tool targets pyRevit 7 with CPython 3.12 and
Revit 2023 or newer. Select rooms in a floor, engineering/structural, or
ceiling plan, or pick them after launching the tool. Choose a view-aligned
rectangle or the outer room footprint and a non-negative offset in project
length units. Curves are approximated by straight segments; disconnected or
invalid boundaries are reported. Callouts are named `number - name`, with
suffixes for duplicates. All selected rooms are created as one transaction.
Optionally choose a compatible view template: floor and structural plans show
floor, structural, and area plan templates; ceiling plans show ceiling plan
templates. The default leaves Revit's template assignment unchanged.
The last accepted boundary, offset, and template are remembered per document
until Revit closes; cancelling the dialog does not change them.

Revit's API does not support creating callouts in area plans. Compatibility
with future Revit releases is a target, not a guarantee; validate each release
and CPython runtime before deployment.

## Agent-assisted development

The [workspace instructions](.github/copilot-instructions.md) connect the [four agents](.github/agents) and [task-specific skills](.github/skills). Use the orchestrator for multi-part work, the pyRevit engineer for command logic, the UI/UX engineer for interfaces, and QA for independent review. Small changes can stay direct.

The [tooling skill](.github/skills/workspace-tooling/SKILL.md) explains how to use installed VS Code extensions, pyRevit MCP, and Penpot MCP without assuming unavailable capabilities. Extension commands are not automatically chat tools; actual runtime and design checks require the relevant connected session.

Each handoff should carry acceptance criteria, runtime targets, file ownership, and verification evidence. Reports distinguish static/unit checks from live Revit/UI tests and explicitly identify blocked or unrun checks. Live writes, including rollback previews, require an approved test document and scope.
