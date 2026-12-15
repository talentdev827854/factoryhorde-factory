"use strict";

const STORAGE_KEY = "spending-tracker.entries";
const CATEGORIES = ["food", "transport", "fun", "other"];
const FIELDS = ["description", "amount", "category", "date"];
const CSV_COLUMNS = ["date", "description", "category", "amount"];
const EXPORT_FILE_NAME = "spending.csv";
const MAX_CENTS = 100000000;
const MONTH_NAMES = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];
const NOT_SPENDING_CSV =
  "This file is not a spending CSV. Its first row must name the columns date, description, category and amount.";

const state = { entries: [], year: 0, month: 0, editingId: null };
const ui = {};

/* Formatting and parsing */

function pad2(number) {
  return String(number).padStart(2, "0");
}

function plural(count, singular, pluralForm) {
  return `${count} ${count === 1 ? singular : pluralForm}`;
}

function toIsoDate(date) {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
}

function isValidIsoDate(text) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) {
    return false;
  }
  const [year, month, day] = text.split("-").map(Number);
  const date = new Date(2000, 0, 1);
  date.setFullYear(year, month - 1, day);
  return date.getFullYear() === year && date.getMonth() === month - 1 && date.getDate() === day;
}

function formatDisplayDate(isoDate) {
  const [year, month, day] = isoDate.split("-").map(Number);
  return `${day} ${MONTH_NAMES[month - 1].slice(0, 3)} ${year}`;
}

function centsToPlain(cents) {
  return `${Math.floor(cents / 100)}.${pad2(cents % 100)}`;
}

function formatEuro(cents) {
  const whole = String(Math.floor(cents / 100)).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `€${whole}.${pad2(cents % 100)}`;
}

function parseAmount(raw) {
  const text = raw.replace(/€/g, "").trim().replace(",", ".");
  if (text === "") {
    return { error: "Please enter an amount." };
  }
  if (!/^[-+]?(\d+\.?\d*|\.\d+)$/.test(text)) {
    return { error: "The amount must be a number, like 12.50." };
  }
  if (Number(text) <= 0) {
    return { error: "The amount must be greater than zero." };
  }
  if (!/^\+?\d*(\.\d{0,2})?$/.test(text)) {
    return { error: "The amount can have at most two decimal places." };
  }
  const [whole, fraction = ""] = text.replace("+", "").split(".");
  const cents = Number(whole || "0") * 100 + Number(fraction.padEnd(2, "0"));
  if (cents > MAX_CENTS) {
    return { error: `The amount can be at most ${formatEuro(MAX_CENTS)}.` };
  }
  return { cents };
}

function validateEntry(raw) {
  const errors = {};
  const description = String(raw.description ?? "").trim();
  if (description === "") {
    errors.description = "Please enter a description.";
  }
  const amount = parseAmount(String(raw.amount ?? ""));
  if (amount.error) {
    errors.amount = amount.error;
  }
  const category = String(raw.category ?? "").trim().toLowerCase();
  if (!CATEGORIES.includes(category)) {
    errors.category = "Please choose a category: food, transport, fun or other.";
  }
  const date = String(raw.date ?? "").trim();
  if (date === "") {
    errors.date = "Please choose a date.";
  } else if (!isValidIsoDate(date)) {
    errors.date = "Please enter a valid date.";
  }
  if (Object.keys(errors).length > 0) {
    return { errors };
  }
  return { errors, entry: { date, description, category, cents: amount.cents } };
}

/* Storage */

function isStoredEntry(item) {
  return (
    item !== null &&
    typeof item === "object" &&
    typeof item.id === "string" &&
    typeof item.description === "string" &&
    item.description.trim() !== "" &&
    CATEGORIES.includes(item.category) &&
    typeof item.date === "string" &&
    isValidIsoDate(item.date) &&
    Number.isInteger(item.cents) &&
    item.cents > 0
  );
}

function loadEntries() {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "[]");
    return Array.isArray(parsed) ? parsed.filter(isStoredEntry) : [];
  } catch {
    return [];
  }
}

function saveEntries() {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(state.entries));
}

function newId() {
  if (typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
}

/* Month view */

function monthKey(year, month) {
  return `${year}-${pad2(month)}`;
}

function showMonthOf(isoDate) {
  const [year, month] = isoDate.split("-").map(Number);
  state.year = year;
  state.month = month;
}

function shiftMonth(delta) {
  const index = state.year * 12 + state.month - 1 + delta;
  state.year = Math.floor(index / 12);
  state.month = (index % 12) + 1;
  setMessage(ui.listStatus, "");
  render();
}

function byDate(a, b) {
  if (a.date === b.date) {
    return 0;
  }
  return a.date < b.date ? -1 : 1;
}

function entriesOfShownMonth() {
  const prefix = `${monthKey(state.year, state.month)}-`;
  return state.entries.filter((entry) => entry.date.startsWith(prefix)).sort(byDate);
}

function sumCents(entries) {
  return entries.reduce((total, entry) => total + entry.cents, 0);
}

/* Rendering */

function createElement(tag, className, text) {
  const node = document.createElement(tag);
  if (className) {
    node.className = className;
  }
  if (text !== undefined) {
    node.textContent = text;
  }
  return node;
}

function createCategoryLabel(category, className) {
  const label = createElement("span", className);
  const swatch = createElement("span", `swatch color-${category}`);
  swatch.setAttribute("aria-hidden", "true");
  label.append(swatch, category);
  return label;
}

function setMessage(node, text, kind = "info") {
  node.textContent = text;
  node.className = `message message--${kind}`;
  node.hidden = text === "";
}

function render() {
  const entries = entriesOfShownMonth();
  renderMonthSummary(entries);
  renderCategoryChart(entries);
  renderEntriesTable(entries);
}

function renderMonthSummary(entries) {
  const label = `${MONTH_NAMES[state.month - 1]} ${state.year}`;
  ui.monthLabel.textContent = label;
  ui.monthTotal.textContent = formatEuro(sumCents(entries));
  ui.monthCount.textContent = plural(entries.length, "entry", "entries");
  ui.entriesCaption.textContent = `Entries for ${label}`;
}

function renderCategoryChart(entries) {
  const total = sumCents(entries);
  const rows = CATEGORIES.map((category) => {
    const cents = sumCents(entries.filter((entry) => entry.category === category));
    const percent = total === 0 ? 0 : (cents / total) * 100;
    return createCategoryRow(category, cents, percent);
  });
  ui.categoryChart.replaceChildren(...rows);
  ui.chartEmpty.hidden = total > 0;
}

function createCategoryRow(category, cents, percent) {
  const row = createElement("li", "category-row");
  const head = createElement("div", "category-head");
  head.append(
    createCategoryLabel(category, "category-name"),
    createElement("span", "category-amount", formatEuro(cents)),
    createElement("span", "category-share", `${Math.round(percent)}%`),
  );
  const bar = createElement("div", "bar");
  bar.setAttribute("aria-hidden", "true");
  const fill = createElement("div", `bar-fill color-${category}`);
  fill.style.width = `${percent}%`;
  bar.append(fill);
  row.append(head, bar);
  return row;
}

function renderEntriesTable(entries) {
  ui.entriesBody.replaceChildren(...entries.map(createEntryRow));
  ui.entriesTable.hidden = entries.length === 0;
  ui.entriesEmpty.hidden = entries.length > 0;
}

function createCell(label, content, className) {
  const cell = createElement("td", className);
  cell.dataset.label = label;
  cell.append(content);
  return cell;
}

function createEntryRow(entry) {
  const row = document.createElement("tr");
  row.classList.toggle("is-editing", entry.id === state.editingId);
  const date = createElement("time", "cell-value", formatDisplayDate(entry.date));
  date.dateTime = entry.date;
  row.append(
    createCell("Date", date, "date-cell"),
    createCell("Description", createElement("span", "cell-value", entry.description), "description-cell"),
    createCell("Category", createCategoryLabel(entry.category, "cell-value category-label")),
    createCell("Amount", createElement("span", "cell-value", formatEuro(entry.cents)), "num amount-cell"),
    createCell("Actions", createRowActions(entry), "actions-cell"),
  );
  return row;
}

function createRowActions(entry) {
  const actions = createElement("div", "cell-value row-actions");
  const editButton = createElement("button", "button button-secondary button-small", "Edit");
  editButton.type = "button";
  editButton.setAttribute("aria-label", `Edit ${entry.description}`);
  editButton.addEventListener("click", () => startEdit(entry.id));
  const deleteButton = createElement("button", "button button-danger button-small", "Delete");
  deleteButton.type = "button";
  deleteButton.setAttribute("aria-label", `Delete ${entry.description}`);
  deleteButton.addEventListener("click", () => deleteEntry(entry.id));
  actions.append(editButton, deleteButton);
  return actions;
}

/* Entry form */

function readForm() {
  return Object.fromEntries(FIELDS.map((field) => [field, ui[field].value]));
}

function showFieldErrors(errors) {
  for (const field of FIELDS) {
    const message = errors[field] ?? "";
    ui.fieldErrors[field].textContent = message;
    ui.fieldErrors[field].hidden = message === "";
    if (message) {
      ui[field].setAttribute("aria-invalid", "true");
    } else {
      ui[field].removeAttribute("aria-invalid");
    }
  }
}

function resetForm(full) {
  ui.description.value = "";
  ui.amount.value = "";
  if (full) {
    ui.category.value = CATEGORIES[0];
    ui.date.value = toIsoDate(new Date());
  }
  showFieldErrors({});
}

function updateFormMode() {
  const editing = state.editingId !== null;
  ui.formTitle.textContent = editing ? "Edit entry" : "Add entry";
  ui.submitButton.textContent = editing ? "Save changes" : "Add entry";
  ui.cancelEdit.hidden = !editing;
}

function stopEditing() {
  state.editingId = null;
  resetForm(true);
  updateFormMode();
}

function handleSubmit(event) {
  event.preventDefault();
  const { errors, entry } = validateEntry(readForm());
  showFieldErrors(errors);
  if (!entry) {
    setMessage(ui.formStatus, "The entry was not saved. Please correct the marked fields.", "error");
    ui[FIELDS.find((field) => errors[field])].focus();
    return;
  }
  const editing = state.editingId !== null;
  if (editing) {
    const id = state.editingId;
    state.entries = state.entries.map((item) => (item.id === id ? { id, ...entry } : item));
  } else {
    state.entries.push({ id: newId(), ...entry });
  }
  saveEntries();
  if (editing) {
    stopEditing();
  } else {
    resetForm(false);
  }
  showMonthOf(entry.date);
  setMessage(ui.listStatus, "");
  render();
  const summary = `“${entry.description}” (${formatEuro(entry.cents)})`;
  setMessage(ui.formStatus, editing ? `Saved changes to ${summary}.` : `Added ${summary}.`, "success");
}

function startEdit(id) {
  const entry = state.entries.find((item) => item.id === id);
  state.editingId = id;
  ui.description.value = entry.description;
  ui.amount.value = centsToPlain(entry.cents);
  ui.category.value = entry.category;
  ui.date.value = entry.date;
  showFieldErrors({});
  setMessage(ui.formStatus, "");
  updateFormMode();
  render();
  ui.formCard.scrollIntoView({ block: "start" });
  ui.description.focus({ preventScroll: true });
}

function cancelEdit() {
  stopEditing();
  render();
  setMessage(ui.formStatus, "Editing cancelled. Nothing was changed.");
}

function deleteEntry(id) {
  const entry = state.entries.find((item) => item.id === id);
  state.entries = state.entries.filter((item) => item.id !== id);
  saveEntries();
  if (state.editingId === id) {
    stopEditing();
    setMessage(ui.formStatus, "");
  }
  render();
  setMessage(ui.listStatus, `Deleted “${entry.description}” (${formatEuro(entry.cents)}).`, "success");
  ui.entriesTitle.focus();
}

/* CSV export and import */

function csvField(value) {
  return /[",\r\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value;
}

function entriesToCsv(entries) {
  const rows = [...entries]
    .sort(byDate)
    .map((entry) => [entry.date, entry.description, entry.category, centsToPlain(entry.cents)]);
  return [CSV_COLUMNS, ...rows].map((row) => row.map(csvField).join(",")).join("\n") + "\n";
}

function exportCsv() {
  const blob = new Blob([entriesToCsv(state.entries)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = createElement("a");
  link.href = url;
  link.download = EXPORT_FILE_NAME;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  setMessage(
    ui.backupMessage,
    `Downloaded ${plural(state.entries.length, "entry", "entries")} as ${EXPORT_FILE_NAME}.`,
    "success",
  );
}

function detectDelimiter(text) {
  const firstLine = text.split(/\r?\n/, 1)[0];
  return !firstLine.includes(",") && firstLine.includes(";") ? ";" : ",";
}

function parseCsv(text) {
  const delimiter = detectDelimiter(text);
  const rows = [];
  let row = [];
  let field = "";
  let inQuotes = false;
  for (let i = 0; i < text.length; i += 1) {
    const char = text[i];
    if (inQuotes) {
      if (char === '"' && text[i + 1] === '"') {
        field += '"';
        i += 1;
      } else if (char === '"') {
        inQuotes = false;
      } else {
        field += char;
      }
    } else if (char === '"') {
      inQuotes = true;
    } else if (char === delimiter) {
      row.push(field);
      field = "";
    } else if (char === "\n" || char === "\r") {
      row.push(field);
      rows.push(row);
      row = [];
      field = "";
      if (char === "\r" && text[i + 1] === "\n") {
        i += 1;
      }
    } else {
      field += char;
    }
  }
  if (inQuotes) {
    return null;
  }
  if (field !== "" || row.length > 0) {
    row.push(field);
    rows.push(row);
  }
  return rows.filter((cells) => cells.some((cell) => cell.trim() !== ""));
}

function entryKey(entry) {
  return JSON.stringify([entry.date, entry.description, entry.category, entry.cents]);
}

function readCsvEntries(text) {
  const rows = parseCsv(text.replace(/^﻿/, ""));
  if (rows === null) {
    return { error: "This file could not be read: a quoted value is never closed." };
  }
  if (rows.length === 0) {
    return { error: "This file is empty." };
  }
  const header = rows[0].map((name) => name.trim().toLowerCase());
  const columns = CSV_COLUMNS.map((name) => header.indexOf(name));
  if (columns.includes(-1)) {
    return { error: NOT_SPENDING_CSV };
  }
  const entries = [];
  const invalidRows = [];
  rows.slice(1).forEach((cells, index) => {
    const raw = Object.fromEntries(CSV_COLUMNS.map((name, i) => [name, cells[columns[i]] ?? ""]));
    const { entry } = validateEntry(raw);
    if (entry) {
      entries.push(entry);
    } else {
      invalidRows.push(index + 2);
    }
  });
  return { entries, invalidRows };
}

function describeInvalidRows(invalidRows) {
  if (invalidRows.length === 0) {
    return "";
  }
  const shown = invalidRows.slice(0, 5).join(", ");
  const more = invalidRows.length > 5 ? ", …" : "";
  const label = invalidRows.length === 1 ? "row" : "rows";
  return ` Skipped ${plural(invalidRows.length, "invalid row", "invalid rows")} (${label} ${shown}${more}).`;
}

function importCsvText(text) {
  const result = readCsvEntries(text);
  if (result.error) {
    setMessage(ui.backupMessage, result.error, "error");
    return;
  }
  const { entries, invalidRows } = result;
  if (entries.length === 0) {
    const reason = invalidRows.length === 0 ? "it contains no entries" : "none of its rows is valid";
    setMessage(ui.backupMessage, `Nothing was imported: ${reason}.`, "error");
    return;
  }
  const existing = new Set(state.entries.map(entryKey));
  const added = entries.filter((entry) => !existing.has(entryKey(entry)));
  const duplicates = entries.length - added.length;
  const duplicateNote =
    duplicates === 0 ? "" : ` ${plural(duplicates, "entry was", "entries were")} already in your list.`;
  const invalidNote = describeInvalidRows(invalidRows);
  if (added.length === 0) {
    setMessage(ui.backupMessage, `No new entries to import.${duplicateNote}${invalidNote}`);
    return;
  }
  state.entries.push(...added.map((entry) => ({ id: newId(), ...entry })));
  saveEntries();
  showMonthOf(added.map((entry) => entry.date).sort().at(-1));
  setMessage(ui.listStatus, "");
  render();
  const message = `Imported ${plural(added.length, "entry", "entries")}.${duplicateNote}${invalidNote}`;
  setMessage(ui.backupMessage, message, invalidRows.length > 0 ? "info" : "success");
}

async function handleImport(event) {
  const input = event.target;
  const [file] = input.files;
  if (!file) {
    return;
  }
  const text = await file.text();
  input.value = "";
  importCsvText(text);
}

/* Start-up */

function cacheElements() {
  const byId = (id) => document.getElementById(id);
  Object.assign(ui, {
    form: byId("entry-form"),
    formCard: byId("form-card"),
    formTitle: byId("form-title"),
    submitButton: byId("submit-button"),
    cancelEdit: byId("cancel-edit"),
    formStatus: byId("form-status"),
    monthLabel: byId("month-label"),
    monthTotal: byId("month-total"),
    monthCount: byId("month-count"),
    prevMonth: byId("prev-month"),
    nextMonth: byId("next-month"),
    categoryChart: byId("category-chart"),
    chartEmpty: byId("chart-empty"),
    entriesTitle: byId("entries-title"),
    entriesTable: byId("entries"),
    entriesCaption: byId("entries-caption"),
    entriesBody: byId("entries-body"),
    entriesEmpty: byId("entries-empty"),
    listStatus: byId("list-status"),
    exportButton: byId("export-csv"),
    importInput: byId("import-csv"),
    backupMessage: byId("backup-message"),
  });
  for (const field of FIELDS) {
    ui[field] = byId(field);
  }
  ui.fieldErrors = Object.fromEntries(FIELDS.map((field) => [field, byId(`${field}-error`)]));
}

function init() {
  cacheElements();
  state.entries = loadEntries();
  const today = new Date();
  state.year = today.getFullYear();
  state.month = today.getMonth() + 1;
  ui.date.value = toIsoDate(today);
  ui.form.addEventListener("submit", handleSubmit);
  ui.cancelEdit.addEventListener("click", cancelEdit);
  ui.prevMonth.addEventListener("click", () => shiftMonth(-1));
  ui.nextMonth.addEventListener("click", () => shiftMonth(1));
  ui.exportButton.addEventListener("click", exportCsv);
  ui.importInput.addEventListener("change", handleImport);
  updateFormMode();
  render();
}

init();
