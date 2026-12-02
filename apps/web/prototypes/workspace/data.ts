export type Theme = "studio" | "workbench" | "notebook";

export interface Region {
  name: string;
  amount: number;
}

export interface Artifact {
  id: string;
  title: string;
  version: number;
  regions: Region[];
}

export interface Attachment {
  name: string;
  size: number;
  rows: number;
  regions: Region[];
}

export interface Turn {
  id: string;
  prompt: string;
  reply?: string;
  outcome: "completed" | "running" | "failed" | "cancelled";
  artifactId?: string;
  usedPython?: boolean;
  reusedResult?: boolean;
  model?: string;
  effort?: string;
}

export interface Thread {
  id: string;
  title: string;
  when: string;
  group: "Today" | "Earlier";
  turns: Turn[];
  artifacts: Artifact[];
  attachment?: Attachment;
}

export const regionalSales: Region[] = [
  { name: "East", amount: 48200 },
  { name: "West", amount: 36740 },
  { name: "North", amount: 27300 },
  { name: "South", amount: 16190 },
];

export const sampleAttachment = {
  name: "regional-sales.csv",
  size: 4812,
  rows: 120,
  regions: regionalSales,
};

export const seedThreads: Thread[] = [
  {
    id: "regional",
    title: "Regional sales review",
    when: "Just now",
    group: "Today",
    attachment: sampleAttachment,
    turns: [{
      id: "sales",
      prompt: "Group this CSV by region and build an interactive view that lets me compare sales.",
      reply: "East led with $48,200 in revenue, followed by West at $36,740. Together they account for 66% of total sales. Use the region filter to inspect an individual market.",
      outcome: "completed",
      artifactId: "sales-v2",
      usedPython: true,
    }],
    artifacts: [
      { id: "sales-v1", title: "Regional sales", version: 1, regions: regionalSales.map((region) => ({ ...region, amount: Math.round(region.amount * 0.87) })) },
      { id: "sales-v2", title: "Regional sales", version: 2, regions: regionalSales },
    ],
  },
  {
    id: "retention",
    title: "Q3 retention by cohort",
    when: "10:24",
    group: "Today",
    turns: [{
      id: "retention-turn",
      prompt: "What would you track to tell whether onboarding is improving retention?",
      reply: "Group new users by signup week. Compare the share that completes onboarding in 24 hours and returns in week one. Keep the cohort window and activation rule fixed so you can compare weeks.",
      outcome: "completed",
    }],
    artifacts: [],
  },
  {
    id: "pricing",
    title: "Pricing page exploration",
    when: "Yesterday",
    group: "Earlier",
    turns: [{
      id: "pricing-turn",
      prompt: "How should I structure a pricing comparison for two plans?",
      reply: "Start with the use case for each plan. Give both cards the same order for price, limits, and included features. Then test whether a new visitor can tell which plan fits their needs in one pass.",
      outcome: "completed",
    }],
    artifacts: [],
  },
  {
    id: "import",
    title: "CSV import checks",
    when: "Yesterday",
    group: "Earlier",
    attachment: sampleAttachment,
    turns: [{
      id: "import-turn",
      prompt: "Analyze regional-sales.csv and turn the result into an HTML comparison.",
      outcome: "failed",
      usedPython: true,
    }],
    artifacts: [],
  },
];

export const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });

export function readAttachment(file: File, text: string): Attachment {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const char = text[i];
    if (char === '"') {
      if (quoted && text[i + 1] === '"') {
        cell += char;
        i += 1;
      } else quoted = !quoted;
    } else if (!quoted && (char === "," || char === "\n" || char === "\r")) {
      row.push(cell);
      cell = "";
      if (char !== ",") {
        if (row.some((value) => value.trim())) rows.push(row);
        row = [];
        if (char === "\r" && text[i + 1] === "\n") i += 1;
      }
    } else cell += char;
  }
  if (quoted) throw new Error("A quoted field is incomplete.");
  if (cell || row.length) rows.push([...row, cell]);
  const [headers, ...records] = rows;
  if (!headers?.length) throw new Error("Choose a CSV with a header row.");
  const groupColumn = Math.max(0, headers.findIndex((value) => /region|category|market/i.test(value)));
  const amountColumn = headers.findIndex((value, index) => index !== groupColumn && /amount|sales|revenue|total|value/i.test(value));
  const totals = new Map<string, number>();
  for (const record of records) {
    const group = record[groupColumn]?.trim() || "Unassigned";
    const amount = amountColumn < 0 ? 1 : Number(record[amountColumn]?.replace(/[$,]/g, ""));
    if (Number.isFinite(amount)) totals.set(group, (totals.get(group) ?? 0) + amount);
  }
  const regions = [...totals].map(([name, amount]) => ({ name, amount })).sort((a, b) => b.amount - a.amount);
  return { name: file.name, size: file.size, rows: records.length, regions };
}

const previewColors = {
  studio: { canvas: "#f7faf7", panel: "#ffffff", text: "#20372f", muted: "#567066", line: "#dce7df", accent: "#255b45", hero: "#143b30", heroText: "#f4faef", track: "#e9f1ec", bars: ["#2c684e", "#58806a", "#8da995", "#b6c7b5"] },
  workbench: { canvas: "#171e1a", panel: "#1b2520", text: "#e8f4ea", muted: "#a0b4a8", line: "#36473e", accent: "#a1e8bb", hero: "#21362b", heroText: "#e8f7e9", track: "#2b3c32", bars: ["#a4dfb9", "#74b18c", "#568c72", "#416c58"] },
  notebook: { canvas: "#fffefa", panel: "#fffefa", text: "#30392e", muted: "#656d5d", line: "#e6e3d6", accent: "#3d624a", hero: "#f1f2e7", heroText: "#334638", track: "#eceee4", bars: ["#4b7253", "#72876a", "#a0aa8b", "#c3c9b0"] },
};

export function artifactDocument(artifact: Artifact, theme: Theme): string {
  const palette = previewColors[theme];
  const payload = JSON.stringify(artifact).replaceAll("<", "\\u003c");
  return `<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" href="data:,">
<title>Sales artifact</title>
<style>
  * { box-sizing: border-box; }
  html { color-scheme: ${theme === "workbench" ? "dark" : "light"}; }
  body {
    margin: 0; background: ${palette.canvas}; color: ${palette.text};
    font: 13px/1.5 system-ui, sans-serif;
    padding: ${theme === "notebook" ? "0" : "clamp(14px, 4vw, 28px)"};
  }
  .hero {
    background: ${palette.hero}; color: ${palette.heroText}; border-radius: 13px;
    display: flex; align-items: flex-end; justify-content: space-between; flex-wrap: wrap;
    padding: clamp(15px, 4vw, 25px); gap: 8px 18px;
  }
  .hero p { margin: 0; }
  .hero .amount { font-size: clamp(26px, 6vw, 43px); font-weight: 650; line-height: 1.15; letter-spacing: -.055em; }
  .hero .label { opacity: .84; margin-bottom: 5px; }
  .hero .count { opacity: .85; font-size: 12px; }
  .plot {
    border: 1px solid ${palette.line}; background: ${palette.panel}; border-radius: 13px;
    margin-top: 13px; padding: clamp(12px, 4vw, 19px);
  }
  header { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; }
  h1 { margin: 0; font-size: 15px; letter-spacing: -.02em; }
  select {
    border: 1px solid ${palette.line}; background: ${palette.panel}; color: ${palette.text}; border-radius: 7px;
    padding: 4px 6px; font: inherit; max-width: 100%;
  }
  .rows { display: grid; gap: 10px; margin-top: 19px; }
  .row { display: grid; grid-template-columns: minmax(38px, 64px) 1fr minmax(50px, auto); align-items: center; gap: 8px; }
  .row span:first-child { overflow-wrap: anywhere; }
  .value { text-align: right; font-variant-numeric: tabular-nums; color: ${palette.muted}; font-size: 12px; }
  .track { height: 11px; border-radius: 3px; background: ${palette.track}; overflow: hidden; }
  .bar { height: 100%; border-radius: 3px; }
  .note { color: ${palette.muted}; font-size: 11px; margin: 13px 0 0; }
  ${theme === "notebook" ? `
  @media (min-width: 480px) {
    body { display: grid; grid-template-columns: minmax(0, .75fr) minmax(0, 1.6fr); gap: 8px; }
    .hero { align-items: flex-start; flex-direction: column; justify-content: space-between; }
    .hero .amount { font-size: clamp(24px, 4.5vw, 38px); }
    .plot { margin-top: 0; padding: 12px; }
    .rows { margin-top: 12px; gap: 7px; }
    .note { grid-column: 1 / -1; margin-top: 0; }
  }` : ""}
  @media (max-width: 330px) { .row { grid-template-columns: 42px 1fr minmax(45px,auto); gap: 5px; } }
</style>
<div class="hero">
  <div><p class="label" id="total-label">Total revenue</p><p class="amount" id="total"></p></div>
  <p class="count" id="count"></p>
</div>
<section class="plot" aria-label="Revenue breakdown">
  <header><h1 id="chart-title">Revenue by region</h1><select id="region" aria-label="Region"><option value="">All regions</option></select></header>
  <div class="rows" id="rows"></div>
</section>
<p class="note">Source · CSV analysis</p>
<script type="application/json" id="csv-result">${payload}</script>
<script>
  const data = JSON.parse(document.getElementById("csv-result").textContent);
  const format = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD", maximumFractionDigits: 0});
  const select = document.getElementById("region");
  const rows = document.getElementById("rows");
  const colors = ${JSON.stringify(palette.bars)};
  for (const region of data.regions) select.add(new Option(region.name, region.name));
  const maximum = Math.max(1, ...data.regions.map(region => Math.abs(region.amount)));
  function render() {
    const shown = data.regions.filter(region => !select.value || region.name === select.value);
    document.getElementById("total").textContent = format.format(shown.reduce((total, region) => total + region.amount, 0));
    document.getElementById("total-label").textContent = select.value ? select.value + " revenue" : "Total revenue";
    document.getElementById("count").textContent = shown.length + (shown.length === 1 ? " region" : " regions");
    rows.replaceChildren();
    for (const region of shown) {
      const row = document.createElement("div");
      row.className = "row";
      const name = document.createElement("span");
      name.textContent = region.name;
      const track = document.createElement("div");
      track.className = "track";
      const bar = document.createElement("div");
      bar.className = "bar";
      bar.style.width = Math.max(2, Math.abs(region.amount) / maximum * 100) + "%";
      bar.style.background = colors[data.regions.indexOf(region) % colors.length];
      track.append(bar);
      const value = document.createElement("span");
      value.className = "value";
      value.textContent = format.format(region.amount);
      row.append(name, track, value);
      rows.append(row);
    }
    if (!shown.length) rows.textContent = "No data rows";
  }
  select.addEventListener("change", render);
  render();
</script>
</html>`;
}
