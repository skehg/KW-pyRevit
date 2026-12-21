import {cellColumn} from "./cell_metadata.js";
import {shiftFormulaRows, validateResult} from "./column_formulas.js";
import {ROW_NUMBER_FIELD} from "./filters.js";
import {literalValue} from "./range_clipboard.js";

function cellKey(row, column) {
  return row.UniqueId + "|" + column.field;
}

function decimalParts(value) {
  var parts = String(value).split("e");
  var point = parts[0].indexOf(".");
  return {
    digits: BigInt(parts[0].replace(".", "")),
    places: (point < 0 ? 0 : parts[0].length - point - 1) - Number(parts[1] || 0)
  };
}

function constantStep(values) {
  var step = values[1] - values[0];
  return values.every(function (value, i) { return i === 0 || value - values[i - 1] === step; })
    ? step : null;
}

function seriesFor(seeds, column) {
  if (seeds.length < 2 || seeds.some(function (seed) { return seed.formula; })) { return null; }
  var values = seeds.map(function (seed) { return seed.value; });
  if (column.storageType === "Integer" || column.storageType === "Double") {
    if (column.dataType === "Yes/No" || !values.every(Number.isFinite)) { return null; }
    // Use exact decimal steps so ordinary project-unit values (e.g. 0.1, 0.2, 0.3) don't drift.
    var parts = values.map(decimalParts);
    var places = parts.reduce(function (max, part) { return Math.max(max, part.places); }, -Infinity);
    var ticks = parts.map(function (part) { return part.digits * (10n ** BigInt(places - part.places)); });
    var step = constantStep(ticks);
    return step === null ? null : function (offset) {
      return Number(String(ticks[0] + BigInt(offset) * step) + "e" + (-places));
    };
  }
  if (column.storageType !== "String" && column.target !== "typeName") { return null; }
  var suffixes = values.map(function (value) {
    return typeof value === "string" && /^(.*?)([0-9]+)$/.exec(value);
  });
  if (!suffixes.every(function (match) { return match && match[1] === suffixes[0][1]; })) { return null; }
  var width = 0;
  suffixes.forEach(function (match) {
    if (/^0[0-9]/.test(match[2])) { width = Math.max(width, match[2].length); }
  });
  if (suffixes.some(function (match) { return match[2].length < width; })) { return null; }
  var numbers = suffixes.map(function (match) { return BigInt(match[2]); });
  var increment = constantStep(numbers);
  return increment === null ? null : function (offset) {
    var next = numbers[0] + BigInt(offset) * increment;
    if (next < 0n) { throw new Error("A numbered text series cannot extend below zero."); }
    return suffixes[0][1] + String(next).padStart(width, "0");
  };
}

export function planDragFill(rows, column, top, bottom, target, rowCount, editable, formulaTexts) {
  var field = column.field;
  var seeds = rows.slice(top, bottom + 1).map(function (row) {
    return {row: row, value: row[field], formula: formulaTexts.get(cellKey(row, column))};
  });
  var series = seriesFor(seeds, column);
  var edits = [], skipped = 0;
  if (target >= top && target <= bottom) { return {edits: edits, skipped: skipped}; }
  var first = target < top ? target : bottom + 1;
  var last = target < top ? top - 1 : target;
  for (var i = first; i <= last; i += 1) {
    var row = rows[i];
    if (!editable(column, row)) { skipped += 1; continue; }
    var offset = i - top;
    var seed = seeds[((offset % seeds.length) + seeds.length) % seeds.length];
    var metadata = cellColumn(column, row);
    try {
      if (seed.formula) {
        if (!metadata.formulaAllowed || metadata.storageType === "ElementId") {
          throw new Error("Formulas are disabled for this cell.");
        }
        edits.push({row: row, column: column, formula: shiftFormulaRows(seed.formula,
          row[ROW_NUMBER_FIELD] - seed.row[ROW_NUMBER_FIELD], rowCount)});
      } else {
        var value = series ? series(offset) : seed.value;
        edits.push({row: row, column: column,
          value: literalValue(value == null ? "" : String(value), metadata)});
      }
    } catch (error) {
      throw new Error("Row #" + row[ROW_NUMBER_FIELD] + " (" + column.title + "): " + error.message);
    }
  }
  return {edits: edits, skipped: skipped};
}

// Evaluate a prospective sheet without changing live formulas, rows, or pending edits.
export function resolveDragFill(plan, rows, columns, formulaTexts, editable, changeKey, evaluate) {
  var result = {changes: [], formulas: new Map(), types: 0, skipped: plan.skipped, filled: 0};
  if (!plan.edits.length) { return result; }
  var cells = new Map(), groups = new Map(), types = new Set();
  var rowsByNumber = new Map(rows.map(function (row) { return [row[ROW_NUMBER_FIELD], row]; }));
  var rowsById = new Map(rows.map(function (row) { return [row.UniqueId, row]; }));
  var columnsByField = new Map(columns.map(function (column) { return [column.field, column]; }));
  function add(item) {
    var key = cellKey(item.row, item.column);
    cells.set(key, item);
    var parameter = changeKey(item.row, item.column);
    if (!groups.has(parameter)) { groups.set(parameter, []); }
    groups.get(parameter).push(item);
  }

  plan.edits.forEach(add);
  formulaTexts.forEach(function (formula, key) {
    if (cells.has(key)) { return; }
    var separator = key.lastIndexOf("|");
    var row = rowsById.get(key.slice(0, separator));
    var column = columnsByField.get(key.slice(separator + 1));
    if (row && column && editable(column, row)) { add({row: row, column: column, formula: formula}); }
  });
  // A literal can supply the prospective value for other instances of the same type.
  var sharedValues = new Map();
  groups.forEach(function (items, key) {
    if (items[0].column.target === "type" || items[0].column.target === "typeName") {
      sharedValues.set(key, items.find(function (item) { return !item.formula; }) || items[0]);
    }
  });
  var visible = columns.filter(function (column) { return column.visible !== false; });
  var cache = new Map(), evaluating = new Set();
  function readReference(rowNumber, columnIndex) {
    var row = rowsByNumber.get(rowNumber), column = visible[columnIndex];
    if (!row || !column) { return 0; }
    var item = cells.get(cellKey(row, column)) || sharedValues.get(changeKey(row, column));
    var value = item ? resolve(item) : row[column.field];
    return value == null || value === "" ? 0 : value;
  }
  function resolve(item) {
    if (!item.formula) { return item.value; }
    if (cache.has(item)) { return cache.get(item); }
    if (evaluating.has(item)) { throw new Error("Circular formula reference."); }
    evaluating.add(item);
    try {
      var column = cellColumn(item.column, item.row);
      var value = validateResult(evaluate(item.formula, readReference), column.storageType, column.target);
      if (column.storageType === "Integer") { value = literalValue(String(value), column); }
      cache.set(item, value);
      return value;
    } catch (error) {
      throw new Error("Formula at row #" + item.row[ROW_NUMBER_FIELD] + " (" + item.column.title + "): " +
        error.message);
    } finally {
      evaluating.delete(item);
    }
  }

  plan.edits.forEach(function (item) {
    var key = cellKey(item.row, item.column), value = resolve(item);
    if (item.formula !== formulaTexts.get(key) || value !== item.row[item.column.field]) {
      result.filled += 1;
      result.formulas.set(key, {expression: item.formula, value: value});
    }
  });
  if (!result.filled) { return result; }
  groups.forEach(function (items, key) {
    var first = items[0], value = resolve(first);
    var calculated = items.map(resolve);
    var valueChanged = items.some(function (item, i) { return calculated[i] !== item.row[item.column.field]; });
    if ((valueChanged || items.some(function (item) { return result.formulas.has(cellKey(item.row, item.column)); })) &&
        calculated.some(function (other) { return other !== value; })) {
      throw new Error("Conflicting fill values for shared parameter " + first.column.title + ". No cells were changed.");
    }
    if (!valueChanged) { return; }
    result.changes.push({row: first.row, column: first.column, value: value});
    if (sharedValues.has(key)) { types.add(first.row.TypeElementId); }
    items.forEach(function (item) {
      if (item.formula) {
        result.formulas.set(cellKey(item.row, item.column), {expression: item.formula, value: value});
      }
    });
  });
  result.types = types.size;
  return result;
}
