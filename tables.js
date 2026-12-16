"use strict";
function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}
async function getJSON(url) {
  const response = await fetch(url);
  if (!response.ok) throw Error(url);
  return response.json();
}
function dataTable(headers, rows, label) {
  const box = element("div", null, "scroll");
  box.tabIndex = 0;
  const table = element("table");
  table.setAttribute("aria-label", label);
  box.append(table);
  const head = table.createTHead().insertRow();
  for (const h of headers) head.append(element("th", h.replaceAll("_", " ")));
  const body = table.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    for (const value of row)
      tr.insertCell().textContent = value === "" || value == null ? "—" : value;
  }
  return box;
}
function parseCSV(text) {
  const rows = [];
  let row = [],
    field = "",
    quoted = false;
  for (let i = 0; i < text.length; ++i) {
    const ch = text[i];
    if (ch === '"') {
      if (quoted && text[i + 1] === '"') {
        field += '"';
        i++;
      } else quoted = !quoted;
    } else if (!quoted && (ch === "," || ch === "\n")) {
      row.push(field);
      field = "";
      if (ch === "\n") {
        rows.push(row);
        row = [];
      }
    } else if (ch !== "\r") field += ch;
  }
  if (field || row.length) rows.push([...row, field]);
  return rows;
}
document.addEventListener(
  "toggle",
  async (event) => {
    const pane = event.target;
    if (!pane.matches("details[open]") || pane.dataset.loaded) return;
    const csv = pane.querySelector("a[download]");
    if (!csv) return;
    pane.dataset.loaded = "true";
    const status = element("p", "Loading table…");
    pane.append(status);
    try {
      const response = await fetch(csv.href);
      if (!response.ok) throw Error();
      const [headers, ...rows] = parseCSV(await response.text());
      const values = rows.map((row) =>
        row.map((value) =>
          /^-?\d+\.\d{4,}$/.test(value) ? Number(value).toFixed(3) : value,
        ),
      );
      status.replaceWith(
        dataTable(
          headers,
          values,
          pane.parentElement.querySelector("img")?.alt || "Chart data",
        ),
      );
    } catch {
      status.textContent = "Table unavailable. Try the CSV download.";
    }
  },
  true,
);
