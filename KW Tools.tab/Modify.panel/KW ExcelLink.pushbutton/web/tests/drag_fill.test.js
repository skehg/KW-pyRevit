import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";
import * as formulajs from "@formulajs/formulajs";
import * as CF from "../column_formulas.js";
import {planDragFill, resolveDragFill} from "../drag_fill.js";

const source = readFileSync(new URL("../app.js", import.meta.url), "utf8");
const evaluator = vm.runInNewContext(source.slice(source.indexOf("  function letterToIndex("),
  source.indexOf("  function buildChange(")) + "\nevaluateFormula;", {formulajs});
const column = {field: "value", title: "Value", storageType: "Double", target: "instance", formulaAllowed: true};
const editable = (col, row) => !row[col.field + "__disabled"];
const changeKey = (row, col) => (col.target === "type" ? row.TypeElementId : row.UniqueId) + "|" + col.field;
const makeRows = values => values.map((value, i) => ({__rowNo: i + 1, UniqueId: String(i + 1), value}));
const plan = (rows, top, bottom, target, col = column, formulas = new Map(), count = rows.length) =>
  planDragFill(rows, col, top, bottom, target, count, editable, formulas);
const values = edits => edits.map(item => item.value);
const resolve = (input, rows, columns, formulas = new Map()) =>
  resolveDragFill(input, rows, columns, formulas, editable, changeKey, evaluator);

test("extends exact decimal steps vertically and keeps skipped rows in the sequence", () => {
  const rows = makeRows([9, 8, 0.5, 0.4, 0.3, 7, 6]);
  rows[5].value__disabled = true;
  const down = plan(rows, 2, 4, 6);
  assert.deepEqual(values(down.edits), [0.1]);
  assert.equal(down.skipped, 1);
  assert.deepEqual(values(plan(rows, 2, 4, 0).edits), [0.7, 0.6]);
  assert.deepEqual(values(plan(rows, 2, 2, 0).edits), [0.5, 0.5]);
  assert.deepEqual(plan(rows, 2, 4, 3).edits, []);
});

test("extends padded identifiers, repeats unclear and Yes/No patterns, and rejects an invalid series", () => {
  const text = {...column, storageType: "String"};
  const rows = makeRows(["old", "A-009", "A-011", "old", "old"]);
  assert.deepEqual(values(plan(rows, 1, 2, 4, text).edits), ["A-013", "A-015"]);
  assert.deepEqual(values(plan(rows, 1, 2, 0, text).edits), ["A-007"]);
  assert.deepEqual(values(plan(makeRows(["A", "B", "C", "", ""]), 0, 2, 4, text).edits), ["A", "B"]);
  assert.deepEqual(values(plan(makeRows([3, 5, 6, 0, 0]), 0, 2, 4).edits), [3, 5]);
  const flag = {...column, storageType: "Integer", dataType: "Yes/No"};
  assert.deepEqual(values(plan(makeRows([1, 0, null, null]), 0, 1, 3, flag).edits), [1, 0]);
  assert.throws(() => plan(makeRows([2147483646, 2147483647, 0]), 0, 1, 2, {...flag, dataType: "Integer"}),
    /outside the parameter/);
});

test("repeats mixed formulas and literals, using original row numbers for filtered/sorted fills", () => {
  const text = {...column, storageType: "String"};
  const rows = makeRows(["a", "old", "old", "old", "old", "old"]);
  const formulas = new Map([["3|value", '=SUM($A3:A$2)&"A3"&LOG10(10)']]);
  const display = [rows[2], rows[0], rows[5], rows[3]];
  const result = plan(display, 0, 1, 3, text, formulas, rows.length);
  assert.deepEqual(result.edits.map(item => [item.row.__rowNo, item.formula ?? item.value]), [
    [6, '=SUM($A6:A$2)&"A3"&LOG10(10)'], [4, "a"]
  ]);
  const up = plan(display, 2, 2, 1, text, new Map([["6|value", "=A6"]]), rows.length);
  assert.equal(up.edits[0].formula, "=A1");
  assert.throws(() => plan(display, 2, 2, 1, text, new Map([["6|value", "=A2"]]), rows.length),
    /outside this sheet/);
});

test("previews dependencies against proposed edits without mutating worksheet values", () => {
  const input = {...column, field: "input", title: "Input"};
  const total = {...column, field: "total", title: "Total"};
  const rows = makeRows([8, 0, 0]).map((row, i) => ({...row, input: 4 + i, total: 0}));
  const formulas = new Map([["1|value", "=A1*2"], ["3|total", "=SUM(B2:B3)"]]);
  const before = structuredClone(rows);
  const staged = resolve(plan(rows, 0, 0, 2, column, formulas), rows, [input, column, total], formulas);
  assert.deepEqual(staged.changes.map(item => [item.row.__rowNo, item.column.field, item.value]), [
    [2, "value", 10], [3, "value", 12], [3, "total", 22]
  ]);
  assert.deepEqual(staged.formulas.get("2|value"), {expression: "=A2*2", value: 10});
  assert.equal(staged.filled, 2);
  assert.deepEqual(rows, before);
  assert.equal(formulas.size, 2);
});

test("preserves formulas when values match and aborts on circular or invalid results", () => {
  const rows = makeRows([1, 1]);
  const formulas = new Map([["1|value", "=1"]]);
  const equal = resolve(plan(rows, 0, 0, 1, column, formulas), rows, [column], formulas);
  assert.equal(equal.changes.length, 0);
  assert.deepEqual(equal.formulas.get("2|value"), {expression: "=1", value: 1});

  for (const [expression, pattern] of [["=A1", /Circular/], ["=10/0", /not finite/], ["=2147483648", /supported range/]]) {
    const integer = {...column, storageType: "Integer"};
    const edited = new Map([["1|value", expression]]);
    assert.throws(() => resolve(plan(rows, 0, 0, 1, integer, edited), rows, [integer], edited), pattern);
  }
});

test("rejects conflicting shared-type changes, and exposes shared values to dependent formulas", () => {
  const shared = {...column, target: "type"};
  const total = {...column, field: "total"};
  const rows = makeRows([10, 15, 0, 0, 0]).map((row, i) => ({...row, TypeElementId: Math.min(i, 3), total: 0}));
  rows[2].TypeElementId = 3;
  assert.throws(() => resolve(plan(rows, 0, 1, 3, shared), rows, [shared]), /Conflicting fill values/);
  const formulas = new Map([["5|total", "=A5*2"]]);
  const matches = resolve(plan([rows[0], rows[2], rows[3]], 0, 0, 2, shared, formulas, rows.length),
    rows, [shared, total], formulas);
  assert.equal(matches.types, 1);
  assert.deepEqual(matches.changes.map(item => [item.column.field, item.value]), [["value", 10], ["total", 20]]);
});

test("manually entered formulas remain fill sources after the calculated value is displayed", () => {
  const row = makeRows(["=4+5"])[0];
  let oldValue = 7;
  let history = 0;
  const gridRow = {
    getData: () => row,
    update: data => { Object.assign(row, data); return Promise.resolve(); },
    reformat() {}
  };
  const cell = {
    getRow: () => gridRow, getField: () => column.field,
    getValue: () => row.value, getOldValue: () => oldValue,
    restoreOldValue: () => { row.value = oldValue; },
    setValue: value => { row.value = value; context.onCellEdited(cell); }
  };
  const context = vm.createContext({
    findColumn: () => ({...column, editable: true}), CF, evaluateFormula: evaluator, rowChangeKey: changeKey,
    activeSheetIndex: 0, captureEditState: () => ({cells: new Map(), refs: new Map()}),
    pendingChanges: new Map(), originalValues: new Map(), formulaTexts: new Map(), formulaValues: new Map(),
    buildChange: (_row, _column, value) => ({value}), recalculateFormulas() {}, reportChangeCount() {},
    recordHistory: () => { history += 1; }, showStatus() {}, reportGridError(error) { throw error; }
  });
  vm.runInContext(source.slice(source.indexOf("  function onCellEdited("),
    source.indexOf("  function isSharedByType(")), context);
  context.onCellEdited(cell);
  assert.equal(row.value, 9);
  assert.equal(context.formulaTexts.get("1|value"), "=4+5");
  assert.equal(context.originalValues.get("1|value"), 7);
  assert.equal(history, 1);

  oldValue = 9;
  row.value = "=1/0";
  context.onCellEdited(cell);
  assert.equal(row.value, 9);
  assert.equal(context.formulaTexts.get("1|value"), "=4+5");
  assert.equal(context.formulaValues.get("1|value"), 9);
  assert.equal(history, 1);
});
