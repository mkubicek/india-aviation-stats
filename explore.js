"use strict";
const el = (id) => document.getElementById(id);
const search = el("search"),
  choices = el("choices"),
  from = el("from"),
  to = el("to");
const results = el("results"),
  feedback = el("feedback");
let directory,
  catalog,
  selected,
  active = -1,
  matches = [],
  current,
  version = 0;
const number = (n) => n.toLocaleString("en-US");
function shift(period, n) {
  const d = new Date(period + "-01T00:00Z");
  d.setUTCMonth(d.getUTCMonth() + n);
  return d.toISOString().slice(0, 7);
}
function codeAt(item, p) {
  if (item.iata_valid_from && p + "-01" < item.iata_valid_from) return "";
  if (item.iata_valid_to && shift(p, 1) + "-01" <= item.iata_valid_to)
    return item.iata;
  return item.iata_valid_to ? "" : item.iata || "";
}
function label(key) {
  const item = catalog[key];
  const code = to.value ? codeAt(item, to.value) : item.iata;
  return [code, item.name, item.state].filter(Boolean).join(" · ");
}
function closeChoices() {
  active = -1;
  choices.hidden = true;
  search.setAttribute("aria-expanded", "false");
  search.removeAttribute("aria-activedescendant");
}
function findAirports() {
  if (!catalog) return;
  closeChoices();
  const query = search.value.trim().toLowerCase();
  const score = ([key, a]) => {
    const fields = [
      codeAt(a, to.value),
      a.icao,
      a.id,
      key,
      a.city,
      a.name,
      a.state,
      a.iata,
      ...a.aliases,
    ]
      .filter(Boolean)
      .map((s) => s.toLowerCase());
    if (fields[0] === query) return 0;
    if (fields.includes(query)) return 1;
    return fields.some((s) => s.startsWith(query))
      ? 2
      : fields.some((s) => s.includes(query))
        ? 3
        : 4;
  };
  matches = Object.entries(catalog)
    .map((entry) => [entry[0], score(entry)])
    .filter((e) => e[1] < 4)
    .sort((a, b) => a[1] - b[1] || label(a[0]).localeCompare(label(b[0])))
    .slice(0, 12)
    .map((e) => e[0]);
  choices.replaceChildren();
  for (const [i, key] of matches.entries()) {
    const option = element("div", label(key));
    option.id = "match" + i;
    option.setAttribute("role", "option");
    option.setAttribute("aria-selected", "false");
    option.onmousedown = (e) => e.preventDefault();
    option.onclick = () => choose(key);
    choices.append(option);
  }
  if (!matches.length) choices.append(element("div", "No matching airports."));
  choices.hidden = false;
  search.setAttribute("aria-expanded", "true");
}
function choose(key) {
  closeChoices();
  selected = key;
  search.value = label(key);
  update();
}
search.oninput = findAirports;
search.onfocus = () => search.select();
search.onblur = () => setTimeout(closeChoices, 150);
search.onkeydown = (e) => {
  if (e.key === "Escape") {
    closeChoices();
    return;
  }
  if (e.key === "Enter" && !choices.hidden && matches.length) {
    e.preventDefault();
    choose(matches[Math.max(0, active)]);
    return;
  }
  if (!["ArrowDown", "ArrowUp"].includes(e.key)) return;
  e.preventDefault();
  if (choices.hidden) findAirports();
  if (!matches.length) return;
  active =
    active < 0
      ? e.key === "ArrowDown"
        ? 0
        : matches.length - 1
      : (active + (e.key === "ArrowDown" ? 1 : -1) + matches.length) %
        matches.length;
  [...choices.children].forEach((option, i) =>
    option.setAttribute("aria-selected", String(i === active)),
  );
  search.setAttribute("aria-activedescendant", "match" + active);
  el("match" + active).scrollIntoView({ block: "nearest" });
};
function update() {
  if (!directory) return;
  if (
    !from.checkValidity() ||
    !to.checkValidity() ||
    !from.value ||
    !to.value ||
    from.value > to.value
  ) {
    feedback.textContent =
      "Choose a valid date range between " +
      directory.start +
      " and " +
      directory.end +
      ".";
    results.replaceChildren();
    version++;
    return;
  }
  const hash = new URLSearchParams({
    a: selected || "",
    from: from.value,
    to: to.value,
  }).toString();
  if (location.hash.slice(1) === hash) restore();
  else location.hash = hash;
}
function preset(all) {
  from.value = all ? directory.start : shift(directory.window_end, -11);
  to.value = all ? directory.end : directory.window_end;
  update();
}
function plot(months, dom) {
  const max = Math.max(...months.map((p) => dom[p]?.[0] || 0), 1);
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const width = Math.max(330, Math.min(980, results.clientWidth - 42));
  const height = 188;
  svg.setAttribute("viewBox", "0 0 " + width + " 222");
  svg.setAttribute("role", "img");
  svg.setAttribute(
    "aria-label",
    "Monthly passenger movements. Gaps are unpublished months. Exact values follow in the monthly table.",
  );
  function add(tag, attrs, text) {
    const child = document.createElementNS(svg.namespaceURI, tag);
    for (const [k, v] of Object.entries(attrs)) child.setAttribute(k, v);
    if (text) child.textContent = text;
    svg.append(child);
    return child;
  }
  const step = (width - 84) / months.length;
  for (const share of [0, 0.5, 1]) {
    const y = height - 160 * share;
    add("line", { x1: 76, x2: width, y1: y, y2: y, stroke: "#e1e0d9" });
    add(
      "text",
      { x: 68, y: y + 4, "text-anchor": "end", "font-size": 12 },
      number(Math.round(max * share)),
    );
  }
  months.forEach((p, i) => {
    const x = 76 + step * i;
    if (dom[p]) {
      const h = (dom[p][0] / max) * 160;
      const bar = add("rect", {
        x: x + step * 0.1,
        y: height - h,
        width: step * 0.8,
        height: h,
        fill: "#2a78d6",
      });
      const title = document.createElementNS(svg.namespaceURI, "title");
      title.textContent = p + " · " + number(dom[p][0]);
      bar.append(title);
    }
    if (i === 0 || i === months.length - 1)
      add(
        "text",
        {
          x: i === 0 ? 76 : width - 2,
          y: 211,
          "font-size": 13,
          "text-anchor": i === 0 ? "start" : "end",
        },
        p,
      );
  });
  return svg;
}
function routeRows(key, routes, start, end) {
  const rows = [];
  for (const [partner, values] of Object.entries(routes)) {
    for (const [p, pair] of Object.entries(values)) {
      if (p < start || p > end) continue;
      pair.forEach((n, i) => {
        if (n == null) return;
        const row = p.split("-").map(Number);
        for (const k of i ? [partner, key] : [key, partner])
          row.push(k, catalog[k].id, codeAt(catalog[k], p));
        rows.push([...row, n]);
      });
    }
  }
  return rows.sort(
    (a, b) =>
      a[0] - b[0] ||
      a[1] - b[1] ||
      a[2].localeCompare(b[2]) ||
      a[5].localeCompare(b[5]),
  );
}
function destinations(key, data, start, end) {
  const rows = routeRows(key, data.routes, start, end);
  if (!rows.length) return;
  const sums = new Map();
  for (const row of rows) {
    const outbound = row[2] === key;
    const partner = outbound ? row[5] : row[2];
    const entry = sums.get(partner) || {
      key: partner,
      out: null,
      in: null,
      total: 0,
    };
    entry[outbound ? "out" : "in"] += row[8];
    entry.total += row[8];
    sums.set(partner, entry);
  }
  const ordered = [...sums.values()].sort(
    (a, b) => b.total - a.total || a.key.localeCompare(b.key),
  );
  const panel = element("section", null, "panel");
  const head = element("div", null, "row");
  const csv = element("button", "Download routes CSV");
  csv.onclick = () => {
    const text =
      [directory.route_columns, ...rows]
        .map((row) => row.join(","))
        .join("\n") + "\n";
    const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
    const link = element("a");
    link.download = key + "-" + start + "-" + end + ".csv";
    link.href = url;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  head.append(element("h3", "Domestic destinations"), csv);
  const status = element("p");
  const holder = element("div");
  const more = element("button", "Show all destinations");
  function show(all) {
    const shown = ordered.slice(0, all ? ordered.length : 10);
    status.textContent =
      shown.length +
      " of " +
      ordered.length +
      " shown · " +
      number(rows.reduce((a, r) => a + r[8], 0)) +
      " passenger movements across all routes";
    holder.replaceChildren(
      dataTable(
        ["Airport", "Outbound", "Inbound", "Total"],
        shown.map((r) => [
          label(r.key),
          r.out?.toLocaleString("en-US"),
          r.in?.toLocaleString("en-US"),
          number(r.total),
        ]),
        "Domestic destinations",
      ),
    );
    more.hidden = all || ordered.length <= 10;
  }
  more.onclick = () => show(true);
  show(false);
  panel.append(
    head,
    status,
    holder,
    more,
    element(
      "p",
      "Routes require two known, distinct endpoints. Airport totals can be higher.",
    ),
  );
  results.append(panel);
}
function render(key, data, start, end) {
  const months = [];
  for (let p = start; p <= end; p = shift(p, 1)) months.push(p);
  const domestic = data.dom;
  const observed = months.filter((p) => domestic[p]);
  const flagged = months.filter((p) => directory.incomplete[p]);
  feedback.textContent = flagged
    .map((p) => p + " incomplete. " + directory.incomplete[p])
    .join(" ");
  results.replaceChildren(element("h2", label(key)));
  if (observed.length) {
    const panel = element("section", null, "panel");
    const sum = (ps) => ps.reduce((a, p) => a + domestic[p][0], 0);
    const prior = months.map((p) => shift(p, -12));
    const total = sum(observed);
    const complete = (ps) =>
      ps.filter((p) => domestic[p] && !directory.incomplete[p]).length;
    let detail =
      observed.length +
      " of " +
      months.length +
      " months observed · " +
      start +
      " – " +
      end;
    if (months.length === 12) {
      if (complete(months) === 12 && complete(prior) === 12 && sum(prior) > 0) {
        const pct = 100 * (total / sum(prior) - 1);
        detail +=
          " · " +
          (pct > 0 ? "+" : pct < 0 ? "−" : "") +
          (pct && Math.abs(pct) < 0.005 ? "<0.01" : Math.abs(pct).toFixed(2)) +
          "% vs " +
          prior[0] +
          " – " +
          prior.at(-1);
      } else
        detail +=
          " · " +
          complete(months) +
          " of 12 months complete, " +
          complete(prior) +
          " of 12 in the prior year";
    }
    panel.append(
      element("h3", "Domestic passenger movements"),
      element("strong", number(total), "level"),
      element("p", detail),
      plot(months, domestic),
    );
    const pane = element("details");
    pane.append(
      element("summary", "Monthly traffic table"),
      dataTable(
        ["Month", "Total", "Departures", "Arrivals"],
        months.map((p) => [
          p,
          ...(domestic[p]?.map(number) ?? [null, null, null]),
        ]),
        "Monthly domestic movements",
      ),
    );
    panel.append(pane);
    results.append(panel);
    destinations(key, data, start, end);
  } else
    results.append(element("p", "No domestic observations in this window."));
  const quarters = Object.entries(data.intl)
    .filter(([p]) => {
      const last =
        p.slice(0, 4) + "-" + String(Number(p.at(-1)) * 3).padStart(2, "0");
      return shift(last, -2) >= start && last <= end;
    })
    .reverse();
  const intl = element("section", null, "panel");
  intl.append(
    element("h3", "International gateway traffic"),
    element("p", "Only whole quarters inside the window. No route detail."),
  );
  if (quarters.length)
    intl.append(
      dataTable(
        ["Quarter", "Total", "Departures", "Arrivals"],
        quarters.map(([p, row]) => [p, ...row.map(number)]),
        "International movements",
      ),
    );
  else
    intl.append(
      element("p", "No international quarters available for this selection."),
    );
  for (const [k, member] of Object.entries(catalog)) {
    if (!member.members?.includes(key) && !catalog[key].members?.includes(k))
      continue;

    const link = element("a", "View " + catalog[k].name);
    link.href = "#a=" + k + "&from=" + start + "&to=" + end;
    const related = element("p");
    related.append(link);
    intl.append(related);
  }
  results.append(intl);
}
async function restore() {
  const request = ++version;
  const hash = new URLSearchParams(location.hash.slice(1));
  const key = hash.get("a");
  selected = Object.hasOwn(catalog, key)
    ? key
    : Object.keys(catalog).find((k) => catalog[k].id === key);
  from.value = hash.get("from") || shift(directory.window_end, -11);
  to.value = hash.get("to") || directory.window_end;
  results.replaceChildren();
  if (
    !from.value ||
    !to.value ||
    !from.checkValidity() ||
    !to.checkValidity() ||
    from.value > to.value
  ) {
    feedback.textContent = "Invalid date range.";
    return;
  }
  search.value = selected ? label(selected) : "";
  if (!selected) {
    feedback.textContent = key ? "Airport not found. Try another code." : "";
    if (!key) {
      results.append(
        element("h2", "Busiest domestic airports · " + directory.complete),
      );
      const featured = element("div", null, "featured");
      for (const k of directory.busiest) {
        const link = element("a", label(k), "panel");
        link.href = "#a=" + k + "&from=" + from.value + "&to=" + to.value;
        featured.append(link);
      }
      const all = element("details");
      all.append(
        element(
          "summary",
          "Browse all " +
            Object.keys(catalog).length +
            " airports and gateways",
        ),
      );
      results.append(featured, all);
      const links = element("div", null, "row");
      for (const k of Object.keys(catalog).sort((a, b) =>
        label(a).localeCompare(label(b)),
      )) {
        const link = element("a", label(k));
        link.href = "#a=" + k + "&from=" + from.value + "&to=" + to.value;
        links.append(link);
      }
      all.append(links);
    }
    return;
  }
  feedback.textContent = "Loading airport data…";
  try {
    const data =
      current?.key === selected
        ? current.data
        : await getJSON("explore/airport/" + catalog[selected].id + ".json");
    if (request !== version) return;
    current = { key: selected, data };
    render(selected, data, from.value, to.value);
  } catch {
    if (request === version)
      feedback.textContent = "Airport data could not be loaded.";
  }
}
getJSON("explore/index.json")
  .then((data) => {
    directory = data;
    directory.window_end ??= directory.complete;
    catalog = data.airports;
    for (const field of [from, to]) {
      field.min = data.start;
      field.max = data.end;
      field.onchange = update;
    }
    el("latest").onclick = () => preset(false);
    el("all").onclick = () => preset(true);
    window.onhashchange = restore;
    restore();
  })
  .catch(() => (feedback.textContent = "Airport directory unavailable."));
