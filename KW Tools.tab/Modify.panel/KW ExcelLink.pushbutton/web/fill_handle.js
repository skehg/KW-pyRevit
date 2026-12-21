export function attachFillHandle(table, grid, canStart, canUseColumn, onFill) {
  var holder = grid.querySelector(".tabulator-tableholder");
  var handle = document.createElement("span");
  var preview = document.createElement("div");
  handle.className = "drag-fill-handle";
  handle.title = "Drag up or down to fill";
  handle.setAttribute("aria-hidden", "true");
  preview.className = "drag-fill-preview";
  preview.setAttribute("aria-hidden", "true");
  handle.hidden = preview.hidden = true;
  grid.append(preview, handle);

  var source, drag, frame = null;
  function viewport() {
    var rect = holder.getBoundingClientRect();
    return {left: rect.left, top: rect.top, right: rect.left + holder.clientWidth,
      bottom: rect.top + holder.clientHeight};
  }
  function position(element, left, top) {
    var rect = grid.getBoundingClientRect();
    element.style.left = (left - rect.left - grid.clientLeft) + "px";
    element.style.top = (top - rect.top - grid.clientTop) + "px";
  }
  function fieldRect(row, field) {
    var cell = row.getCell(field);
    var element = cell && cell.getElement();
    return element && element.isConnected ? element.getBoundingClientRect() : null;
  }
  function leftEdge(row, area) {
    var frozen = row.getElement().querySelector(".row-number");
    return frozen ? Math.max(area.left, frozen.getBoundingClientRect().right) : area.left;
  }
  function redrawHandle(area) {
    var rect = source && canStart() && fieldRect(source.last, source.field);
    handle.hidden = !rect || rect.bottom <= area.top || rect.bottom > area.bottom ||
      rect.right <= leftEdge(source.last, area) || rect.right > area.right;
    if (!handle.hidden) { position(handle, rect.right - 1, rect.bottom - 1); }
  }
  function redrawPreview(area) {
    // Tabulator renders only a window of rows. Find the row under the pointer
    // by its Y coordinate, regardless of the pointer's column.
    var y = Math.min(Math.max(drag.y, area.top), area.bottom - 1);
    var visibleRows = table.getRows("visible");
    var row = visibleRows.find(function (candidate) { return candidate.getElement().getBoundingClientRect().bottom > y; })
      || visibleRows[visibleRows.length - 1];
    drag.target = row && drag.indices.get(row.getIndex());
    preview.hidden = true;
    if (drag.target === undefined || (drag.target >= drag.top && drag.target <= drag.bottom)) { return; }
    var target = fieldRect(row, drag.field);
    if (!target) { return; }
    var upwards = drag.target < drag.top;
    var end = fieldRect(upwards ? drag.rows[drag.top] : drag.rows[drag.bottom], drag.field);
    var top = Math.max(area.top, upwards ? target.top : (end ? end.bottom : area.top));
    var bottom = Math.min(area.bottom, upwards ? (end ? end.top : area.bottom) : target.bottom);
    var left = Math.max(leftEdge(row, area), target.left);
    var right = Math.min(area.right, target.right);
    if (bottom <= top || right <= left) { return; }
    position(preview, left, top);
    preview.style.width = (right - left) + "px";
    preview.style.height = (bottom - top) + "px";
    preview.hidden = false;
  }
  function redraw() {
    frame = null;
    var area = viewport();
    if (!drag) { redrawHandle(area); return; }
    if (!drag.moved) { return; }
    redrawPreview(area);
    var edge = 24;
    var distance = drag.y < area.top + edge ? drag.y - area.top - edge
      : (drag.y > area.bottom - edge ? drag.y - area.bottom + edge : 0);
    if (distance) {
      var before = holder.scrollTop;
      holder.scrollTop += Math.sign(distance) * Math.min(edge, Math.ceil(Math.abs(distance) / 2));
      if (holder.scrollTop !== before) { scheduleRedraw(); }
    }
  }
  function scheduleRedraw() {
    if (frame === null) { frame = requestAnimationFrame(redraw); }
  }
  function finish() {
    if (!drag) { return; }
    var pointer = drag.pointer;
    drag = null;
    preview.hidden = true;
    handle.classList.remove("dragging");
    if (handle.hasPointerCapture(pointer)) { handle.releasePointerCapture(pointer); }
    scheduleRedraw();
  }
  function selectionChanged() {
    finish();
    var ranges = table.getRanges();
    var range = ranges.length === 1 && ranges[0];
    var columns = range && range.getColumns();
    source = null;
    if (columns && columns.length === 1) {
      var field = columns[0].getField();
      var rows = range.getRows();
      if (rows.length && canUseColumn(field)) {
        source = {first: rows[0], last: rows[rows.length - 1], field: field};
      }
    }
    scheduleRedraw();
  }

  handle.addEventListener("pointerdown", function (event) {
    if (!event.isPrimary || event.button !== 0 || !source || !canStart()) { return; }
    var rows = table.getRows("display");
    var indices = new Map(rows.map(function (row, index) { return [row.getIndex(), index]; }));
    var top = indices.get(source.first.getIndex()), bottom = indices.get(source.last.getIndex());
    if (top === undefined || bottom === undefined || top > bottom) { return; }
    event.preventDefault();
    event.stopPropagation();
    handle.setPointerCapture(event.pointerId);
    handle.classList.add("dragging");
    drag = {pointer: event.pointerId, rows: rows, indices: indices, top: top, bottom: bottom,
      field: source.field, startY: event.clientY, y: event.clientY, moved: false};
  });
  handle.addEventListener("pointermove", function (event) {
    if (!drag || drag.pointer !== event.pointerId) { return; }
    drag.y = event.clientY;
    drag.moved = drag.moved || Math.abs(drag.y - drag.startY) >= 3;
    scheduleRedraw();
  });
  handle.addEventListener("pointerup", function (event) {
    if (!drag || drag.pointer !== event.pointerId) { return; }
    drag.y = event.clientY;
    if (!drag.moved && Math.abs(drag.y - drag.startY) < 3) { finish(); return; }
    redrawPreview(viewport());
    var fill = drag;
    finish();
    if (canStart() && fill.target !== undefined && (fill.target < fill.top || fill.target > fill.bottom)) {
      holder.focus({preventScroll: true});
      onFill(fill.rows, fill.field, fill.top, fill.bottom, fill.target);
    }
  });
  handle.addEventListener("pointercancel", finish);
  handle.addEventListener("lostpointercapture", finish);
  window.addEventListener("blur", finish);
  document.addEventListener("keydown", function (event) {
    if (drag && event.key === "Escape") {
      event.preventDefault();
      event.stopImmediatePropagation();
      finish();
    }
  }, true);
  ["rangeAdded", "rangeChanged", "rangeRemoved", "dataSorted", "dataFiltered", "dataLoading"].forEach(function (event) {
    table.on(event, selectionChanged);
  });
  ["scrollVertical", "scrollHorizontal", "renderComplete", "columnResized",
    "cellEditing", "cellEdited", "cellEditCancelled"].forEach(function (event) {
    table.on(event, scheduleRedraw);
  });
  selectionChanged();
}
