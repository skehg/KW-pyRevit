import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const source = readFileSync(new URL("../app.js", import.meta.url), "utf8");
const start = source.indexOf("  function setApplyingChanges(busy) {");
const end = source.indexOf("  // Re-adds changes", start);
const listenerStart = source.indexOf('    window.chrome.webview.addEventListener("message",');
const listenerEnd = source.indexOf('    showStatus("Loading workbook from Revit...', listenerStart);
const reloadStart = source.indexOf('  document.getElementById("reloadButton").addEventListener(');
const reloadEnd = source.indexOf('  document.getElementById("saveButton").addEventListener(', reloadStart);
assert.ok(start >= 0 && end > start);
assert.ok(listenerStart >= 0 && listenerEnd > listenerStart);
assert.ok(reloadStart >= 0 && reloadEnd > reloadStart);

function setup() {
  const grid = {inert: false};
  const posts = [];
  const errors = [];
  const reloadButton = {addEventListener: (_type, callback) => {
    reloadButton.click = callback;
  }};
  const context = vm.createContext({
    applyingChanges: false,
    typeNameConflicts: new Map(),
    pendingChanges: new Map([["visible", {value: "new"}], ["hidden", {value: "later"}]]),
    originalValues: new Map([["hidden", "old"]]),
    carryOver: [],
    workbook: {sheets: []},
    TN: {findNameConflicts: () => new Map(), nameRecords: () => []},
    proposedTypeNames: () => new Map(),
    document: {
      getElementById: id => id === "reloadButton" ? reloadButton : grid,
      body: {inert: false}
    },
    applyButton: {disabled: false},
    importButton: {},
    presetButton: {},
    showStatus: () => {},
    post: message => {
      assert.equal(grid.inert, true, "grid must be blocked before dispatch");
      assert.equal(context.applyButton.disabled, true);
      posts.push(message);
    },
    reportChangeCount: () => {
      context.applyButton.disabled = context.applyingChanges;
    },
    console: {error: error => errors.push(error)},
    window: {chrome: {webview: {addEventListener: (_name, callback) => {
      context.receive = callback;
    }}}},
    clearTimeout: () => {},
    startupTimer: null,
    clearEditHistory: () => {},
    formulaValues: new Map(),
    formulaTexts: new Map(),
    formulaEvaluationStack: new Set(),
    renderWorkbook: () => {},
    restoreCarryOver: () => 0,
    setRevitButtons: () => {}
  });
  vm.runInContext(
    source.slice(start, end) + source.slice(listenerStart, listenerEnd) +
      source.slice(reloadStart, reloadEnd),
    context
  );
  return {context, grid, posts, errors, reloadButton};
}

test("apply blocks grid interaction before dispatch and preserves filtered-out changes", () => {
  const {context, grid, posts} = setup();
  context.sendApply(["hidden"]);
  assert.equal(grid.inert, true);
  assert.equal(context.applyingChanges, true);
  assert.deepEqual(JSON.parse(JSON.stringify(posts)), [{type: "apply", changes: [{value: "new"}]}]);
  assert.equal(context.carryOver[0].oldValue, "old");
});

test("validation rejection does not block the grid or dispatch changes", () => {
  const {context, grid, posts} = setup();
  context.TN.findNameConflicts = () => new Map([["conflict", "duplicate name"]]);
  context.sendApply([]);
  assert.equal(grid.inert, false);
  assert.equal(context.applyingChanges, false);
  assert.equal(posts.length, 0);
});

test("completion, workbook refresh and host error all restore grid interaction", () => {
  for (const type of ["applied", "workbook", "error"]) {
    const {context, grid} = setup();
    context.sendApply([]);
    context.receive({data: {type, workbook: {sheets: []}, result: {applied: 2}, message: "Failed"}});
    assert.equal(grid.inert, false, type);
    assert.equal(context.applyingChanges, false, type);
  }
});

test("bridge dispatch failure restores grid interaction and reports the error", () => {
  const {context, grid, errors} = setup();
  const failure = new Error("Bridge unavailable");
  context.post = () => { throw failure; };
  context.sendApply([]);
  assert.equal(grid.inert, false);
  assert.equal(context.applyingChanges, false);
  assert.equal(context.applyButton.disabled, false);
  assert.deepEqual(errors, [failure]);
  assert.equal(context.pendingChanges.size, 2);
});

test("cancel acknowledgement restores interaction without discarding any staged edits", () => {
  const {context, grid} = setup();
  context.sendApply(["hidden"]);
  context.receive({data: {type: "applyCancelled"}});
  assert.equal(grid.inert, false);
  assert.equal(context.applyingChanges, false);
  assert.equal(context.pendingChanges.size, 2);
  assert.equal(context.originalValues.get("hidden"), "old");
  assert.equal(context.carryOver.length, 0);
});

test("missing acknowledgement leaves Reload reachable for explicit refresh recovery", () => {
  const {context, grid, posts, reloadButton} = setup();
  const confirmations = [];
  context.window.confirm = message => { confirmations.push(message); return true; };
  context.sendApply([]);
  assert.equal(grid.inert, true);
  assert.equal(context.document.body.inert, false);
  reloadButton.click();
  assert.match(confirmations[0], /discard pending changes/);
  assert.equal(posts[1].type, "reload");
  context.receive({data: {type: "workbook", workbook: {sheets: []}}});
  assert.equal(grid.inert, false);
  assert.equal(context.applyingChanges, false);
  assert.equal(context.pendingChanges.size, 0);
});
