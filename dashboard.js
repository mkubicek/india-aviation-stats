"use strict";
function period(p) {
  if (p.includes("Q")) return p.replace("Q", " Q");
  return new Date(p + "-01T00:00:00").toLocaleDateString("en-GB", {
    month: "short",
    year: "numeric",
  });
}
function span(range) {
  if (!range) return "Unavailable";
  return (
    (range.start === range.end ? "" : period(range.start) + " – ") +
    period(range.end)
  );
}
async function dashboard() {
  const cards = [...document.querySelectorAll(".stat-card")];
  const source = document.getElementById("source");
  try {
    const data = await getJSON("data/processed/dashboard_summary.json");
    if (data.schema_version !== "2.0") throw Error();
    for (const card of cards) {
      const m = data.metrics.find((entry) => entry.id === card.id);
      const change = element("p");
      change.append(
        element(
          "b",
          m.change_label,
          m.change_ratio > 0 ? "up" : m.change_ratio < 0 ? "down" : "",
        ),
      );
      if (m.compare) change.append(" vs " + span(m.compare));
      card.append(
        element("p", span(m.period)),
        element("strong", m.value?.toLocaleString("en-US") ?? "Unavailable"),
        change,
      );
    }
    const annual = data.metrics.find((m) => m.id === "trailing_12m");
    const flags = Object.entries(data.incomplete_periods).filter(
      ([p]) => p > (annual?.period?.end ?? data.latest_complete_month),
    );
    const notice = flags.map(([p, why]) => period(p) + " incomplete. " + why);
    for (const m of data.metrics)
      if (
        m.status === "incomplete" &&
        (m.id === "international_4q" ||
          !flags.length ||
          m.period.end !== data.latest_complete_month)
      )
        notice.push(
          "Last complete window shown through " + period(m.period.end) + ".",
        );
    document.getElementById("status").textContent = notice.join(" ");
    source.textContent =
      "Source · DGCA  /  Updated " +
      data.data_date +
      "  /  Domestic journeys count once. Airport totals count both endpoints.";
  } catch {
    for (const card of cards)
      card.replaceChildren(
        card.firstElementChild,
        element("strong", "Unavailable"),
      );
    source.textContent = "The summary could not be loaded.";
  }
}
async function charts() {
  const container = document.getElementById("charts");
  try {
    const manifest = await getJSON("charts/manifest.json");
    const order = [
      "india_domestic_demand_pulse",
      "top_airport_traffic_trends",
      "newcomer_airport_rampup_24m",
      "domestic_market_share_gainers",
      "international_gateway_share_gainers",
      "airport_seasonality_fingerprint",
    ];
    for (const id of order) {
      const item = manifest.charts[id];
      const article = element("article", null, "exhibit");
      const img = element("img");
      img.src = item.file;
      img.alt = item.alt;
      if (container.children.length) img.loading = "lazy";
      const link = element("a");
      link.href = item.file;
      link.append(img);
      const details = element("details");
      const download = element("a", "Download CSV");
      download.download = "";
      download.href = item.table;
      details.append(element("summary", "Data table"), download);
      article.append(link, details);
      container.append(article);
    }
  } catch {
    container.append(
      element(
        "p",
        "Charts could not be loaded. The source files are available below.",
      ),
    );
  }
}
dashboard();
charts();
