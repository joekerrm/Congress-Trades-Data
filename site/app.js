// Reads the JSON in data/ and draws the page. No libraries, no tracking.
// Text from filings is only ever inserted as text, never as HTML.
"use strict";

const PAGE_SIZE = 50;
const PREVIEW_ROWS = 5;
const TYPES = {
  purchase: ["Buy", "buy"], sale: ["Sell", "sell"],
  partial_sale: ["Partial sell", "sell"], exchange: ["Exchange", ""],
};
const OWNERS = { self: "Member", spouse: "Spouse", joint: "Joint", dependent_child: "Dependent child" };
const FILINGS = {
  ptr: "Trade report", annual: "Annual report", amendment: "Amended annual or other report",
  termination: "Final report on leaving office", new_filer: "New member report",
  blind_trust: "Blind trust notice",
};
const app = document.getElementById("app");

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (name === "onclick") node.addEventListener("click", value);
    else if (value !== null) node.setAttribute(name, value);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== ""));
  return node;
}

async function load(path) {
  // "no-cache" still uses the saved copy, but asks the server if it changed.
  const response = await fetch(`data/${path}`, { cache: "no-cache" });
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

const showDate = (iso) => new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-US",
  { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" });
const money = (n) => "$" + n.toLocaleString("en-US",
  { minimumFractionDigits: Number.isInteger(n) ? 0 : 2 });
const plural = (n, word) => `${n.toLocaleString("en-US")} ${word}${n === 1 ? "" : "s"}`;
const memberUrl = (m) => `member.html?id=${encodeURIComponent(m.id)}`;

function amount(t) {
  if (t.amountMax === null) return `Over ${money(t.amountMin)}`;
  return t.amountMin === t.amountMax ? money(t.amountMin) : `${money(t.amountMin)} – ${money(t.amountMax)}`;
}

function seat(m) {
  const place = m.chamber === "senate" ? `${m.state}, now in the Senate`
    : m.district ? `${m.state}-${m.district}` : m.state;
  return [m.party, place].filter(Boolean).join(", ");
}

function officialLink(filing, text) {
  return el("a", { href: filing.sourceUrl.startsWith("https://") ? filing.sourceUrl : null,
    target: "_blank", rel: "noopener" }, text);
}

// A trade cannot happen after it was filed, and the law requiring these reports dates from 2012.
const oddDate = (iso, filing) => iso > filing.filingDate || iso < "2012-01-01";

function tradeRow(t, filing, showFiled) {
  const [label, style] = TYPES[t.type];
  const days = Math.round((new Date(filing.filingDate) - new Date(t.transactionDate)) / 864e5);
  const odd = oddDate(t.transactionDate, filing);
  const cell = (name, ...content) => el("td", { "data-label": name }, el("div", {}, ...content));
  return el("tr", {},
    cell("Asset", t.assetName, t.ticker ? ` (${t.ticker})` : "",
      t.status === "new" ? null : el("small", { class: "flag" },
        t.status === "amended" ? "Amends an earlier entry" : "Deletes an earlier entry"),
      t.description ? el("small", {}, t.description) : null,
      t.comments ? el("small", {}, t.comments) : null),
    cell("Type", el("span", { class: style }, label)),
    cell("Owner", OWNERS[t.owner]),
    cell("Amount", amount(t)),
    cell("Traded", el("span", { class: "nowrap" }, showDate(t.transactionDate)),
      odd ? el("small", { class: "flag" }, "Date as filed, looks wrong")
        : el("small", {}, `${plural(days, "day")} before filing`)),
    showFiled ? cell("Filed", officialLink(filing, showDate(filing.filingDate))) : null);
}

function tradeTable(rows, showFiled) {
  const heads = ["Asset", "Type", "Owner", "Amount", "Traded", ...(showFiled ? ["Filed"] : [])];
  return el("table", {},
    el("thead", {}, el("tr", {}, ...heads.map((h) => el("th", { scope: "col" }, h)))),
    el("tbody", {}, ...rows.map(([t, filing]) => tradeRow(t, filing, showFiled))));
}

function filingCard(filing) {
  const { member, transactions: trades, transactionCount: total } = filing;
  const card = el("article", { class: "filing" },
    el("h2", {}, el("a", { href: memberUrl(member) }, member.name), " ", el("small", {}, seat(member))),
    el("p", { class: "meta" }, `Filed ${showDate(filing.filingDate)}. `,
      trades ? `${plural(total, "trade")}. ` : "", officialLink(filing, "Official report (PDF)")));
  if (!trades) {
    card.append(el("p", {}, filing.needsManualReview
      ? "The trades in this report could not be read automatically. Open the official report to see them."
      : "The trades in this report have not been read yet."));
    return card;
  }
  const draw = (count) => tradeTable(trades.slice(0, count).map((t) => [t, filing]), false);
  let table = draw(PREVIEW_ROWS);
  card.append(table);
  const rest = () => total > trades.length
    ? el("p", { class: "more" }, el("a", { href: memberUrl(member) }, `See all ${total.toLocaleString("en-US")} trades`)) : "";
  if (trades.length > PREVIEW_ROWS) {
    const button = el("button", { type: "button", class: "more", onclick: () => {
      const full = draw(trades.length);
      table.replaceWith(full);
      table = full;
      button.replaceWith(rest());
    } }, `Show ${trades.length - PREVIEW_ROWS} more`);
    card.append(button);
  }
  return card;
}

async function recentPage() {
  const { filings } = await load("latest.json");
  const reports = filings.filter((f) => f.filingType === "ptr");
  app.replaceChildren(...(reports.length ? reports.map(filingCard)
    : [el("p", {}, "No recent trade reports. ", el("a", { href: "members.html" }, "Browse by member"), ".")]));
}

async function membersPage() {
  const { members } = await load("members/index.json");
  const surname = (m) => m.name.replace(/,? (Jr\.?|Sr\.?|I{2,3}|IV)$/, "").split(" ").pop();
  members.sort((a, b) => surname(a).localeCompare(surname(b)) || a.name.localeCompare(b.name));
  const form = document.getElementById("filters");
  for (const key of ["state", "party"]) {
    const values = [...new Set(members.map((m) => m[key]).filter(Boolean))].sort();
    form.elements[key].append(...values.map((v) => el("option", { value: v }, v)));
  }
  const plain = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const draw = () => {
    const words = plain(form.elements.q.value).split(/\s+/);
    const { state, party } = form.elements;
    const found = members.filter((m) => words.every((w) => plain(m.name).includes(w))
      && (!state.value || m.state === state.value) && (!party.value || m.party === party.value));
    document.getElementById("count").textContent = plural(found.length, "member");
    app.replaceChildren(el("ul", { class: "members" }, ...found.map((m) => el("li", {},
      el("a", { href: memberUrl(m) }, m.name),
      el("small", {}, m.bioguideId ? seat(m) : `${seat(m)}. Not matched to a member`),
      el("small", {}, `${plural(m.filingCount, "filing")}, latest ${showDate(m.latestFilingDate)}`)))));
  };
  form.addEventListener("input", draw);
  form.addEventListener("submit", (event) => event.preventDefault());
  draw();
}

async function memberPage() {
  const id = new URLSearchParams(location.search).get("id") || "";
  if (!/^[A-Za-z0-9-]+$/.test(id)) throw new Error("bad member id");
  const { member, filings } = await load(`members/${id}.json`);
  document.title = `${member.name} | Congress Trades`;
  const trades = filings.flatMap((f) => (f.transactions || []).map((t) => [t, f]));
  const unread = filings.filter((f) => f.filingType === "ptr" && !f.transactions).length;

  const query = el("input", { type: "search", autocomplete: "off" });
  const type = el("select", {}, el("option", { value: "" }, "All"),
    ...Object.entries(TYPES).map(([value, [label]]) => el("option", { value }, label)));
  const order = el("select", {}, el("option", { value: "filed" }, "Newest filed"),
    el("option", { value: "traded" }, "Newest traded"), el("option", { value: "amount" }, "Largest amount"));
  const count = el("p", { class: "muted", "aria-live": "polite" });
  const results = el("div");
  let shown = PAGE_SIZE;
  const draw = () => {
    const text = query.value.trim().toLowerCase();
    const found = trades.filter(([t]) => (!type.value || t.type === type.value)
      && `${t.assetName} ${t.ticker || ""}`.toLowerCase().includes(text));
    if (order.value === "traded") found.sort(([a], [b]) => b.transactionDate.localeCompare(a.transactionDate));
    if (order.value === "amount") found.sort(([a], [b]) => b.amountMin - a.amountMin);
    count.textContent = plural(found.length, "trade");
    results.replaceChildren(found.length ? tradeTable(found.slice(0, shown), true) : "");
    if (found.length > shown) {
      results.append(el("button", { type: "button", class: "more",
        onclick: () => { shown += PAGE_SIZE; draw(); } }, `Show more (${(found.length - shown).toLocaleString("en-US")} left)`));
    }
  };
  for (const input of [query, type, order]) {
    input.addEventListener("input", () => { shown = PAGE_SIZE; draw(); });
  }

  app.replaceChildren(
    el("h1", {}, member.name), el("p", { class: "intro" }, seat(member)),
    member.bioguideId ? "" : el("p", { class: "notice" },
      "This filer could not be matched to a member of Congress and may not be one."),
    unread ? el("p", { class: "notice" },
      `The list below is incomplete. ${plural(unread, "trade report")} could not be read automatically, usually because of scanning. Open ${unread === 1 ? "it" : "them"} under All filings.`) : "",
    el("h2", {}, "Trades"),
    ...(trades.length ? [el("div", { class: "filters" }, el("label", {}, "Company or ticker", query),
      el("label", {}, "Type", type), el("label", {}, "Order", order)), count, results]
      : [el("p", {}, "No trades have been read from this member’s filings since 2025.")]),
    el("h2", {}, "All filings"),
    el("ul", { class: "members" }, ...filings.map((f) => el("li", {},
      officialLink(f, FILINGS[f.filingType] || "Filing"),
      el("small", {}, `Filed ${showDate(f.filingDate)}`
        + (f.transactions ? `, ${plural(f.transactions.length, "trade")}`
          : f.format === "scanned" ? ", scanned" : ""))))));
  if (trades.length) draw();
}

const page = document.body.dataset.page;
document.querySelector(`nav a[href="${{ recent: "index", member: "members" }[page] || page}.html"]`)
  ?.setAttribute("aria-current", "page");
const start = { recent: recentPage, members: membersPage, member: memberPage }[page];
start?.().catch((error) => {
  console.error(error);
  app.replaceChildren(el("p", { class: "notice" }, page === "member"
    ? "This member’s filings could not be loaded. Check the link, or search on the Members page."
    : "The filings could not be loaded. Please reload the page."));
});
