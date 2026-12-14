"use strict";

const byId = id => document.getElementById(id);
const fragment = location.hash.slice(1);
const ledgerPage = fragment === "ledger" || fragment.startsWith("ledger/");
const providedToken = ledgerPage ? fragment.split("/")[1] : fragment;
const token = providedToken || sessionStorage.getItem("finance-token");
const invoiceTab = "finance-invoices";
const ledgerTab = "finance-ledger";
window.name = ledgerPage ? ledgerTab : invoiceTab;
if (token) {
  sessionStorage.setItem("finance-token", token);
  history.replaceState(null, "", ledgerPage ? "/#ledger" : "/");
  byId("ledger").href = "/#ledger/" + encodeURIComponent(token);
  byId("backToInvoices").href = "/#" + encodeURIComponent(token);
}
if (ledgerPage) {
  document.title = "发票台账与金额汇总 · 本地网页版";
  byId("invoicePage").hidden = true;
  byId("ledgerPage").hidden = false;
  byId("ledger").hidden = true;
  byId("stop").hidden = true;
  byId("settingsButton").hidden = true;
  byId("backToInvoices").hidden = false;
}
addEventListener("hashchange", () => {
  const onLedger = location.hash === "#ledger" || location.hash.startsWith("#ledger/");
  if (onLedger !== ledgerPage) location.reload();
});

for (const [id, targetName] of [["ledger", ledgerTab], ["backToInvoices", invoiceTab]]) {
  byId(id).addEventListener("click", event => {
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || !token) return;
    const target = window.open("", targetName);
    if (!target) return;
    event.preventDefault();
    try {
      const current = target.location;
      const matches = current.origin === location.origin &&
        (targetName === ledgerTab ? current.hash.startsWith("#ledger") : !current.hash.startsWith("#ledger"));
      if (!matches) current.replace(event.currentTarget.href);
      target.focus();
    } catch {
      window.open(event.currentTarget.href, "_blank", "noopener");
    }
  });
}
const fieldIds = { person: "person", reference: "reference", seller: "seller", date: "date",
  total: "amount", mode: "group", group: "groupName" };
const settingIds = ["archivePath", "wordPath", "inbox", "archiveToggle", "wordToggle",
  "recursive", "fund", "unit", "storage", "auto"];
let model;
let lastNotice = 0;
let noticeTimer;
let formRevision = 0;
let formPending = false;
let editTimer;
let pipeline = Promise.resolve();
let queued = 0;
let disconnected = false;
let refreshLedger;
let itemFields = [];
const dirtySettings = new Set();
const cardNodes = new Map();
const tabId = crypto.randomUUID();
let tabSequence = 0;

function presence(open, keepalive = false) {
  if (!token || disconnected) return;
  fetch("/api", {
    method: "POST", keepalive,
    headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
    body: JSON.stringify({ action: open ? "tab_open" : "tab_close", id: tabId, sequence: ++tabSequence })
  }).catch(() => {});
}

function toast(message) {
  clearTimeout(noticeTimer);
  byId("noticeText").textContent = message;
  byId("notice").hidden = false;
  noticeTimer = setTimeout(() => { byId("notice").hidden = true; }, 6500);
}

async function request(action, values = {}, download = false) {
  if (!token) throw new Error("请从桌面的网页版快捷方式打开。");
  const response = await fetch("/api", { method: "POST",
    headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
    body: JSON.stringify({ action, ...values }) });
  if (download && response.ok) return response.blob();
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "本地后台暂时不可用。");
  return data;
}

function formData() {
  if (!formPending || !model || (model.detail && !model.detail.editable)) return null;
  return { number: model.detail?.number ?? null,
    fields: Object.fromEntries(Object.entries(fieldIds).map(([key, id]) => [key, byId(id).value])),
    items: itemFields.map(row => row.map(input => input.value)) };
}

function perform(action, values = {}, { form = true, download = false } = {}) {
  const revision = formRevision;
  const formValues = form ? formData() : null;
  const body = formValues ? { ...values, form: formValues } : values;
  queued++;
  const task = pipeline.then(async () => {
    let response = await request(action, body, download);
    if (download) return response;
    if (response.question && window.confirm(response.question)) {
      response = await request(action, { ...body, confirmed: response.question });
    }
    if (formValues && revision === formRevision) formPending = false;
    if (response.state) render(response.state);
    return response;
  }).finally(() => { queued--; });
  pipeline = task.catch(() => {});
  return task;
}

function safely(action) {
  return Promise.resolve().then(action).catch(error => toast(error.message));
}

function setText(id, text) {
  const node = byId(id);
  if (node.textContent !== text) node.textContent = text;
}

function statusBadge(node, status) {
  if (node.dataset.state === status) return;
  node.dataset.state = status;
  const palette = { "识别中": "busy", "等待识别": "wait", "正在出单": "busy",
    "已出单": "done", "已核对": "done", "已移除": "wait", "重复": "wait" };
  node.className = "chip " + (palette[status] || "");
  node.textContent = status;
  if (status === "识别中" || status === "正在出单") {
    const dots = document.createElement("span");
    dots.className = "dots";
    dots.setAttribute("aria-hidden", "true");
    for (let index = 0; index < 3; index++) dots.append(document.createElement("i"));
    node.prepend(dots);
  }
}

function renderQueue(rows) {
  const queue = byId("queue");
  const numbers = new Set(rows.map(row => row.number));
  for (const [number, node] of cardNodes) {
    if (!numbers.has(number)) {
      node.remove();
      cardNodes.delete(number);
    }
  }
  for (const row of rows) {
    let node = cardNodes.get(row.number);
    if (!node) {
      node = document.createElement("div");
      node.className = "ticket";
      node.innerHTML = '<button class="ticket-main"><span class="ticket-line"><strong></strong><strong></strong></span><span class="ticket-line"><span class="quiet ellipsis"></span><span></span></span></button><button class="plain remove">×</button>';
      node.firstElementChild.onclick = () => safely(() => perform("select", { number: row.number }));
      node.lastElementChild.onclick = () => safely(() => perform("remove", { number: row.number }));
      node.lastElementChild.setAttribute("aria-label", `移除 ${row.number} 号发票`);
      queue.append(node);
      cardNodes.set(row.number, node);
    }
    node.classList.toggle("selected", row.selected);
    node.dataset.status = row.state;
    node.firstElementChild.setAttribute("aria-pressed", row.selected);
    node.lastElementChild.disabled = !row.removable;
    const [number, price, person, badge] = node.querySelectorAll("strong, .ellipsis, .ticket-line > span:last-child");
    number.textContent = `${row.number} 号`;
    price.textContent = row.amount || "—";
    person.textContent = row.person || row.filename;
    person.title = row.person || row.filename;
    statusBadge(badge, row.state);
  }
}

function makeItems(count) {
  const container = byId("items");
  container.replaceChildren();
  itemFields = Array.from({ length: count }, (_, index) => {
    const row = document.createElement("div");
    row.className = "item-line";
    const inputs = ["物资名称", "数量", "含税总价"].map((label, column) => {
      const input = document.createElement("input");
      input.type = column ? "number" : "text";
      if (column) { input.step = "any"; input.min = "0"; }
      input.setAttribute("aria-label", `第 ${index + 1} 行${label}`);
      input.oninput = edited;
      row.append(input);
      return input;
    });
    container.append(row);
    return inputs;
  });
}

function renderMode() {
  const mode = byId("group").value;
  byId("groupField").hidden = mode === "逐项填写";
  byId("itemTable").hidden = mode !== "逐项填写";
  byId("groupName").readOnly = mode !== "其他合并";
}

function render(state) {
  const switched = model?.detail?.number !== state.detail?.number;
  model = state;
  if (switched) {
    formPending = false;
    clearTimeout(editTimer);
  }
  for (const id of settingIds) {
    const input = byId(id);
    if (!dirtySettings.has(id)) {
      if (input.type === "checkbox") input.checked = state.settings[id];
      else if (input.value !== state.settings[id]) input.value = state.settings[id];
    }
  }
  byId("fund").readOnly = state.fundLocked;
  for (const id of ["archiveToggle", "wordToggle"]) {
    byId(id).parentElement.querySelector(".switch-text").textContent = byId(id).checked ? "已启用" : "已停用";
  }
  byId("archivePath").disabled = state.archiveLocked;
  for (const id of ["inbox", "wordPath", "recursive"]) byId(id).disabled = state.monitor;
  byId("monitor").firstElementChild.textContent = state.monitor ? "暂停监控" : "开始监控";
  byId("monitor").setAttribute("aria-pressed", state.monitor);
  setText("monitorStatus", state.monitorStatus);
  if (!byId("funds").hidden) renderFunds();
  renderQueue(state.rows);
  setText("count", `${state.count} 张`);
  setText("total", state.total);
  setText("summary", state.progress);
  setText("workflowNote", state.note);
  byId("clear").disabled = !state.clearable;
  byId("empty").hidden = !!state.detail;
  byId("invoiceStatus").hidden = !state.detail;
  byId("auto").disabled = !state.settings.wordToggle;
  if (state.detail) {
    const invoice = state.detail;
    setText("invoiceTitle", `${invoice.number} 号发票`);
    setText("filename", invoice.filename);
    statusBadge(byId("invoiceStatus"), invoice.state);
    if (itemFields.length !== state.capacity) makeItems(state.capacity);
    for (const [key, id] of Object.entries(fieldIds)) {
      const input = byId(id);
      const value = invoice.fields[key];
      input.disabled = !invoice.editable;
      if (!formPending && input.value !== value) input.value = value;
    }
    for (const [index, row] of itemFields.entries()) {
      row.forEach((input, column) => {
        input.disabled = !invoice.editable;
        const value = invoice.items[index][column];
        if (!formPending && input.value !== value) input.value = value;
      });
    }
    renderMode();
    byId("rename").disabled = !invoice.editable || !state.settings.archiveToggle;
    byId("original").disabled = false;
    byId("confirm").disabled = !invoice.editable;
    byId("generate").disabled = !invoice.editable || !state.settings.wordToggle;
    byId("generate").hidden = invoice.word;
    byId("openWord").hidden = !invoice.word;
  } else {
    setText("invoiceTitle", "尚未选择发票");
    setText("filename", "");
    statusBadge(byId("invoiceStatus"), "");
    if (itemFields.length !== state.capacity) makeItems(state.capacity);
    for (const [key, id] of Object.entries(fieldIds)) {
      const input = byId(id);
      input.disabled = key !== "person" && key !== "reference";
      if (!formPending) input.value = state.draft[key] || (key === "mode" ? "逐项填写" : "");
    }
    for (const row of itemFields) for (const input of row) {
      input.disabled = true;
      input.value = "";
    }
    renderMode();
    for (const id of ["rename", "original", "confirm", "generate"]) byId(id).disabled = true;
    byId("generate").hidden = false;
    byId("openWord").hidden = true;
  }
  const newest = state.notices.at(-1);
  if (newest && newest.id > lastNotice) {
    lastNotice = newest.id;
    toast(newest.text);
  }
}

function edited() {
  formRevision++;
  formPending = true;
  clearTimeout(editTimer);
  editTimer = setTimeout(() => safely(() => perform("state")), 280);
}

for (const id of Object.values(fieldIds)) byId(id).oninput = edited;
byId("group").onchange = () => {
  const mode = byId("group").value;
  if (mode !== "逐项填写") byId("groupName").value = mode === "其他合并" ? "" : mode;
  renderMode();
  edited();
};
for (const id of settingIds) {
  const input = byId(id);
  input.oninput = () => dirtySettings.add(id);
  input.onchange = () => safely(async () => {
    try {
      await perform("setting", { key: id, value: input.type === "checkbox" ? input.checked : input.value });
    } finally {
      dirtySettings.delete(id);
      if (model) render(model);
    }
  });
}

byId("closeNotice").onclick = () => { byId("notice").hidden = true; };
byId("settingsButton").onclick = event => {
  const hidden = byId("settings").toggleAttribute("hidden");
  event.currentTarget.setAttribute("aria-expanded", String(!hidden));
};
byId("import").onclick = () => safely(async () => {
  if (!byId("fund").value.trim()) {
    byId("fund").focus();
    throw new Error("请先填写本次经费来源。");
  }
  byId("import").disabled = true;
  try {
    const { paths } = await request("pick_files");
    if (paths.length) await perform("import", { paths });
  } finally {
    byId("import").disabled = false;
  }
});
for (const id of ["archivePath", "wordPath", "inbox"]) {
  const input = byId(id);
  const container = input.closest(id === "inbox" ? ".directory" : ".setting");
  const [choose, open] = container.querySelectorAll("button.folder");
  choose.onclick = () => safely(async () => {
    if (input.disabled) throw new Error("请先暂停目录监控或等待当前归档完成。");
    choose.disabled = true;
    try {
      const { paths } = await request("pick_directory", { path: input.value });
      if (paths.length) await perform("setting", { key: id, value: paths[0] });
    } finally {
      choose.disabled = false;
    }
  });
  open.onclick = () => safely(() => perform("directory", { key: id }));
}
for (const [id, action] of Object.entries({ clear: "clear", monitor: "monitor", rename: "rename",
  original: "original", openWord: "word", confirm: "confirm", generate: "generate" })) {
  byId(id).onclick = () => safely(() => perform(action));
}
byId("stop").onclick = () => safely(async () => {
  if (window.confirm("停止本地后台并暂停目录监控？")) {
    await perform("stop");
    disconnected = true;
    toast("后台已停止。可从桌面快捷方式重新打开。");
  }
});

const fundInput = byId("fund");
const fundPopup = byId("funds");
const fundControl = byId("fundControl");
let fundSearch = "";
let fundIndex = -1;

function showFunds(search = "") {
  fundSearch = search;
  fundPopup.hidden = false;
  fundInput.setAttribute("aria-expanded", "true");
  renderFunds();
}

function closeFunds() {
  fundPopup.hidden = true;
  fundInput.setAttribute("aria-expanded", "false");
  fundInput.removeAttribute("aria-activedescendant");
  fundPopup.dataset.key = "";
  fundIndex = -1;
}

function selectFund(value) {
  if (fundInput.readOnly) return;
  fundInput.value = value;
  dirtySettings.add("fund");
  fundInput.dispatchEvent(new Event("change"));
  closeFunds();
}

function renderFunds() {
  const names = (model?.funds || []).filter(name => name.toLowerCase().includes(fundSearch.toLowerCase()));
  const key = JSON.stringify([names, fundInput.readOnly, fundInput.value]);
  if (key === fundPopup.dataset.key) return;
  fundPopup.dataset.key = key;
  fundPopup.replaceChildren();
  fundIndex = -1;
  fundInput.removeAttribute("aria-activedescendant");
  if (!names.length) {
    const empty = document.createElement("div");
    empty.className = "fund-empty";
    empty.textContent = fundSearch ? "没有匹配的历史记录。" : "暂无历史经费来源。";
    fundPopup.append(empty);
  }
  names.forEach((name, index) => {
    const row = document.createElement("div");
    row.className = "fund-option";
    const use = document.createElement("button");
    use.className = "plain fund-value";
    use.id = `fundChoice${index}`;
    use.setAttribute("role", "option");
    use.setAttribute("aria-selected", name === fundInput.value);
    use.textContent = name;
    use.disabled = fundInput.readOnly;
    use.onclick = () => selectFund(name);
    const remove = document.createElement("button");
    remove.className = "plain fund-remove";
    remove.textContent = "×";
    remove.title = "删除这条经费来源历史";
    remove.setAttribute("aria-label", `删除历史经费来源 ${name}`);
    remove.onclick = () => safely(async () => {
      await perform("fund_remove", { funds: [name] });
    });
    row.append(use, remove);
    fundPopup.append(row);
  });
}

fundInput.onclick = () => showFunds();
fundInput.oninput = () => {
  dirtySettings.add("fund");
  showFunds(fundInput.value.trim());
};
fundInput.onkeydown = event => {
  if (event.key === "Escape" && !fundPopup.hidden) {
    event.preventDefault();
    closeFunds();
  } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    if (fundPopup.hidden) showFunds();
    const options = [...fundPopup.querySelectorAll(".fund-value:not(:disabled)")];
    if (!options.length) return;
    const step = event.key === "ArrowDown" ? 1 : -1;
    fundIndex = (fundIndex < 0 && step < 0 ? options.length - 1 : fundIndex + step + options.length) % options.length;
    options.forEach((option, i) => option.parentElement.classList.toggle("highlight", i === fundIndex));
    fundInput.setAttribute("aria-activedescendant", options[fundIndex].id);
    options[fundIndex].scrollIntoView({ block: "nearest" });
  } else if (event.key === "Enter" && fundIndex >= 0 && !fundPopup.hidden) {
    event.preventDefault();
    fundPopup.querySelectorAll(".fund-value")[fundIndex]?.click();
  }
};
fundPopup.onpointerdown = event => { if (event.target.closest("button")) event.preventDefault(); };
document.addEventListener("pointerdown", event => {
  if (!fundControl.contains(event.target)) closeFunds();
});
fundControl.addEventListener("focusout", event => {
  if (!fundControl.contains(event.relatedTarget)) closeFunds();
});

const ledgerColumns = [
  ["批次号", 0], ["含税金额（元）", 1], ["状态", 10], ["发票打印", 2], ["验收单打印", 3],
  ["开票日期", 4], ["经费来源", 5], ["报销人", 6], ["编号", 7], ["发票号码", 8],
  ["供货单位", 9], ["处理时间", 11],
];
const ledgerMetrics = [["已出单含税合计", 0], ["已出单张数", 3]];
async function initializeLedger() {
  byId("ledgerContent").innerHTML = `
      <form class="ledger-query" id="ledgerQuery">
        <div class="ledger-filters">
          <label class="field"><span>处理日期起</span><input id="ledgerProcessedStart" type="date"></label>
          <label class="field"><span>处理日期止</span><input id="ledgerProcessedEnd" type="date"></label>
          <label class="field amount-filter"><span>最低金额（元）</span><input id="ledgerMinimum" type="number" step=".01"></label>
          <label class="field amount-filter"><span>最高金额（元）</span><input id="ledgerMaximum" type="number" step=".01"></label>
          <label class="field keyword"><span>关键词</span><input id="ledgerKeyword" type="text" placeholder="报销人、编号、发票号码、供货单位或经费来源"></label>
        </div>
        <div class="ledger-filters">
          <label class="field"><span>开票日期起</span><input id="ledgerStart" type="date"></label>
          <label class="field"><span>开票日期止</span><input id="ledgerEnd" type="date"></label>
          <label class="field"><span>经费来源</span><select id="ledgerProject"></select></label>
          <button class="btn primary" id="ledgerRefresh" type="submit"><span>查询</span></button>
          <button class="plain" id="ledgerReset" type="button">清空筛选</button>
          <button class="btn" id="ledgerExport" type="button"><span>导出当前结果 Excel</span></button>
        </div>
      </form>
      <div class="ledger-metrics" id="ledgerMetrics"></div>
      <div class="ledger-table" id="ledgerTable" tabindex="0"><table><thead></thead><tbody></tbody></table></div>
      <div class="quiet" id="ledgerHint" aria-live="polite"></div>
      <div class="ledger-filters"><label class="field"><span>打印机</span><select id="printer"></select></label>
        <button class="btn" id="listPrinters"><span>刷新打印机</span></button></div>
      <div class="ledger-buttons">
        <button class="btn" id="ledgerPdf"><span>打开发票 PDF</span></button>
        <button class="btn" id="ledgerWord"><span>打开验收单</span></button>
        <button class="btn" id="packageLedger"><span>打包到文件夹</span></button>
        <button class="btn" id="printPdf"><span>打印发票</span></button>
        <button class="btn" id="printWord"><span>打印验收单</span></button>
        <button class="btn" id="selectAll"><span>全选当前结果</span></button>
        <label class="check"><input id="cleanFiles" type="checkbox">同时清理对应文件</label>
        <button class="btn" id="removeLedger"><span>移除所选记录</span></button>
      </div>`;
  const table = byId("ledgerTable");
  const head = table.querySelector("thead").insertRow();
  for (const [text] of ledgerColumns) {
    const th = document.createElement("th");
    th.textContent = text;
    head.append(th);
  }
  let visible = [];
  let selected = new Set();
  let anchor = null;
  let dragging = false;
  let dragPointer;
  let scrollFrame = null;
  const filterNames = ["start", "end", "processedStart", "processedEnd", "minimum", "maximum", "keyword", "project"];
  const filters = () => ({ state: "已出单", ...Object.fromEntries(filterNames.map(key =>
    [key, byId("ledger" + key[0].toUpperCase() + key.slice(1)).value])) });
  let appliedFilters = filters();
  function applySelection() {
    Array.from(table.querySelector("tbody").rows).forEach((row, i) =>
      row.setAttribute("aria-selected", selected.has(visible[i].id)));
  }
  function selectRange(row) {
    const start = Math.min(anchor, row), end = Math.max(anchor, row);
    selected = new Set(visible.slice(start, end + 1).map(item => item.id));
    applySelection();
  }
  function selectAll() {
    selected = new Set(visible.map(row => row.id));
    applySelection();
  }
  function autoScroll() {
    scrollFrame = null;
    if (!dragging || !dragPointer) return;
    const bounds = table.getBoundingClientRect();
    const distance = dragPointer.y < bounds.top + 24 ? -12 : dragPointer.y > bounds.bottom - 24 ? 12 : 0;
    if (!distance) return;
    const previous = table.scrollTop;
    table.scrollTop += distance;
    if (previous === table.scrollTop) return;
    const y = Math.max(bounds.top + 29, Math.min(dragPointer.y, bounds.bottom - 5));
    const row = document.elementFromPoint(dragPointer.x, y)?.closest("tbody tr");
    if (row) selectRange(Number(row.dataset.index));
    scrollFrame = requestAnimationFrame(autoScroll);
  }
  async function copy(value) {
    if (value) {
      await navigator.clipboard.writeText(value);
      setText("ledgerHint", "已复制。");
    }
  }
  function renderLedger(result) {
    visible = result.rows;
    selected = new Set(visible.filter(row => selected.has(row.id)).map(row => row.id));
    const project = byId("ledgerProject");
    const old = project.value;
    project.replaceChildren(new Option("全部", ""), ...result.projects.map(name => new Option(name, name)));
    if (result.projects.includes(old)) project.value = old;
    const printer = byId("printer");
    if (!Array.from(printer.options).some(option => option.value === result.printer)) {
      printer.add(new Option(result.printer, result.printer));
    }
    printer.value = result.printer;
    byId("ledgerMetrics").replaceChildren(...ledgerMetrics.map(([label, i]) => {
      const item = document.createElement("div");
      const value = document.createElement("strong");
      value.textContent = i === 3 ? result.totals[i] : "¥" + result.totals[i];
      item.append(document.createTextNode(label), value);
      return item;
    }));
    setText("ledgerHint", `查到 ${visible.length} 条已出单记录。 ` + (result.missing ? `缺少金额 ${result.missing} 张。 ` : "") +
      "右键复制字段 · Ctrl+C 复制选中行 · 可拖动框选");
    const body = table.querySelector("tbody");
    body.replaceChildren();
    for (const [index, item] of visible.entries()) {
      const row = body.insertRow();
      row.dataset.index = index;
      for (const [, column] of ledgerColumns) {
        const cell = row.insertCell();
        const value = item.cells[column];
        if (column === 2 || column === 3) {
          const badge = document.createElement("span");
          const submittedAt = item.printedAt[column - 2];
          badge.className = "print-badge";
          badge.classList.toggle("submitted", Boolean(submittedAt));
          badge.title = submittedAt
            ? `已提交到 Windows 打印队列 · ${submittedAt.slice(0, 19).replace("T", " ")}`
            : "暂无本软件的打印提交记录";
          badge.textContent = value;
          cell.append(badge);
        } else {
          cell.textContent = value || "—";
        }
      }
    }
    applySelection();
  }
  async function refresh(query = filters()) {
    const response = await perform("ledger", query, { form: false });
    appliedFilters = query;
    renderLedger(response.result);
  }
  refreshLedger = () => refresh(appliedFilters);
  addEventListener("focus", () => safely(refreshLedger));
  table.onpointerdown = event => {
    const row = event.target.closest("tbody tr");
    if (!row || event.button !== 0) return;
    event.preventDefault();
    table.focus();
    const index = Number(row.dataset.index);
    if (event.shiftKey && anchor !== null) selectRange(index);
    else if (event.ctrlKey || event.metaKey) {
      const id = visible[index].id;
      if (selected.has(id)) selected.delete(id);
      else selected.add(id);
      anchor = index;
      applySelection();
    } else {
      anchor = index;
      dragging = true;
      selectRange(index);
    }
  };
  table.onpointermove = event => {
    if (!event.buttons) dragging = false;
    const row = event.target.closest("tbody tr");
    if (dragging && row) selectRange(Number(row.dataset.index));
    dragPointer = { x: event.clientX, y: event.clientY };
    if (dragging && scrollFrame === null) scrollFrame = requestAnimationFrame(autoScroll);
  };
  table.onpointerup = () => { dragging = false; };
  table.onpointerleave = () => { dragging = false; };
  table.oncontextmenu = event => {
    const cell = event.target.closest("td");
    if (!cell) return;
    event.preventDefault();
    safely(() => copy(cell.textContent));
  };
  table.onkeydown = event => {
    if (!event.ctrlKey && !event.metaKey) return;
    if (event.key.toLowerCase() === "a") {
      event.preventDefault();
      selectAll();
    } else if (event.key.toLowerCase() === "c") {
      event.preventDefault();
      safely(() => copy(visible.filter(row => selected.has(row.id))
        .map(row => ledgerColumns.map(([, column]) => row.cells[column]).join("\t")).join("\n")));
    }
  };
  byId("ledgerQuery").onsubmit = event => {
    event.preventDefault();
    safely(() => refresh());
  };
  byId("ledgerReset").onclick = () => {
    byId("ledgerQuery").reset();
    safely(() => refresh());
  };
  byId("selectAll").onclick = selectAll;
  byId("ledgerExport").onclick = () => safely(async () => {
    const blob = await perform("xlsx", appliedFilters, { form: false, download: true });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "发票台账.xlsx";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  });
  const printer = byId("printer");
  const choosePrinter = async () => {
    const previous = printer.value;
    const response = await perform("printers", {}, { form: false });
    printer.replaceChildren(...response.result.map(name => new Option(name, name)));
    if (response.result.includes(previous)) printer.value = previous;
  };
  byId("listPrinters").onclick = () => safely(choosePrinter);
  printer.onchange = () => safely(() => perform("printer", { value: printer.value }, { form: false }));
  for (const [button, action, column] of [["ledgerPdf", "ledger_open", "pdf"], ["ledgerWord", "ledger_open", "word"],
    ["printPdf", "ledger_print", "pdf"], ["printWord", "ledger_print", "word"]]) {
    byId(button).onclick = () => safely(async () => {
      if (action === "ledger_print" && selected.size && !window.confirm(`提交 ${selected.size} 份打印作业？`)) return;
      await perform(action, { column, ids: [...selected] }, { form: false });
      if (action === "ledger_print") toast("正在提交打印作业。");
    });
  }
  byId("removeLedger").onclick = () => safely(async () => {
    await perform("ledger_remove", { ids: [...selected], clean: byId("cleanFiles").checked }, { form: false });
    await refresh(appliedFilters);
  });
  const packageButton = byId("packageLedger");
  packageButton.onclick = () => safely(async () => {
    if (!selected.size) throw new Error("请先选中要打包的台账记录。");
    const ids = [...selected];
    packageButton.disabled = true;
    try {
      const { paths } = await request("pick_directory");
      if (!paths.length) return;
      const result = await request("ledger_package", { ids, path: paths[0] });
      toast(`已打包 ${result.invoices} 条记录，复制 ${result.copied} 个文件。\n${result.path}`);
    } finally {
      packageButton.disabled = false;
    }
  });
  await refresh();
  await choosePrinter();
}

async function poll() {
  if (queued || disconnected || !token) return;
  try {
    const previousPrintRevision = model?.printRevision;
    await perform("state", {}, { form: false });
    if (refreshLedger && model.printRevision !== previousPrintRevision) await refreshLedger();
  } catch (error) {
    setText(ledgerPage ? "ledgerHint" : "workflowNote", "本地后台连接断开，可从桌面快捷方式重新打开。");
  }
}
if (token) {
  presence(true);
  addEventListener("pagehide", () => presence(false, true));
  addEventListener("pageshow", event => { if (event.persisted) presence(true); });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) presence(true); });
  setInterval(() => presence(true), 20000);
  safely(() => ledgerPage ? initializeLedger() : perform("state", {}, { form: false }));
  setInterval(poll, 700);
} else {
  setText(ledgerPage ? "ledgerConnection" : "workflowNote", "请从桌面的网页版快捷方式打开。");
}
