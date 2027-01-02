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
const STATES = {
  AL: "Alabama", AK: "Alaska", AZ: "Arizona", AR: "Arkansas", CA: "California", CO: "Colorado",
  CT: "Connecticut", DE: "Delaware", FL: "Florida", GA: "Georgia", HI: "Hawaii", ID: "Idaho", IL: "Illinois",
  IN: "Indiana", IA: "Iowa", KS: "Kansas", KY: "Kentucky", LA: "Louisiana", ME: "Maine", MD: "Maryland",
  MA: "Massachusetts", MI: "Michigan", MN: "Minnesota", MS: "Mississippi", MO: "Missouri", MT: "Montana",
  NE: "Nebraska", NV: "Nevada", NH: "New Hampshire", NJ: "New Jersey", NM: "New Mexico", NY: "New York",
  NC: "North Carolina", ND: "North Dakota", OH: "Ohio", OK: "Oklahoma", OR: "Oregon", PA: "Pennsylvania",
  RI: "Rhode Island", SC: "South Carolina", SD: "South Dakota", TN: "Tennessee", TX: "Texas", UT: "Utah",
  VT: "Vermont", VA: "Virginia", WA: "Washington", WV: "West Virginia", WI: "Wisconsin", WY: "Wyoming",
  DC: "District of Columbia", PR: "Puerto Rico", GU: "Guam", VI: "Virgin Islands", AS: "American Samoa",
  MP: "Northern Mariana Islands",
};
const app = document.getElementById("app");
// The Android app has its own menu, so the one on the page is hidden there.
if (navigator.userAgent.includes("KnowInfluenceApp")) document.documentElement.classList.add("in-app");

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
  const response = await fetch(`data/${path}`, { cache: "no-cache" }).catch((cause) => {
    throw Object.assign(new Error(`${path}: no connection`, { cause }), { offline: true });
  });
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  if (response.headers.has("X-Saved-Copy") && !document.getElementById("offline")) { // set by sw.js
    document.getElementById("main").prepend(el("p", { class: "notice", id: "offline", role: "status" },
      "You seem to be offline. This is the copy saved on your last visit and may be out of date."));
  }
  return response.json();
}

const showDate = (iso) => new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-US",
  { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" });
const money = (n) => "$" + n.toLocaleString("en-US",
  { minimumFractionDigits: Number.isInteger(n) ? 0 : 2 });
const plural = (n, word) => `${n.toLocaleString("en-US")} ${word}${n === 1 ? "" : "s"}`;
// For searching: "Barragán" is found by "barragan".
const plain = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").trim().toLowerCase();
const memberUrl = (m) => `member.html?id=${encodeURIComponent(m.id)}`;

function amount(t) {
  if (t.amountMax === null) return `Over ${money(t.amountMin)}`;
  return t.amountMin === t.amountMax ? money(t.amountMin) : `${money(t.amountMin)} – ${money(t.amountMax)}`;
}

function seat(m) {
  const place = m.chamber === "senate" ? ["Senate", m.state] : [m.district ? `${m.state}-${m.district}` : m.state];
  return [m.party, ...place].filter(Boolean).join(", ");
}

// Status comes from pipeline/roster.py.
function statusText(m) {
  if (m.status === "former") return `Former member${m.leftOn ? `, left ${showDate(m.leftOn)}` : ""}`;
  return m.status === "unconfirmed" ? "Status not confirmed" : "";
}
const updatedText = (iso) => iso ? ` The public list we use was last updated ${showDate(iso)}.` : "";

// Must give the same key as company_key() in pipeline/companies.py.
const companyUrl = (ticker) => `company.html?id=${encodeURIComponent(ticker.replace(/[^A-Z0-9]+/g, "."))}`;

const committeeUrl = (c) => `committee.html?id=${encodeURIComponent(c.id)}`;

function committeeList(seats) {
  return el("ul", { class: "members" }, ...seats.map((c) => el("li", {},
    el("a", { href: committeeUrl(c) }, c.name),
    c.title ? el("small", {}, c.title) : null,
    c.industries ? el("small", {}, `Handles: ${c.industries.join("; ")}. `,
      el("a", { href: `${committeeUrl(c)}#overlap` }, `${plural(c.industryTrades, "trade")} by this member in those industries`)) : null,
    c.subcommittees.length ? el("small", {}, "Subcommittees: "
      + c.subcommittees.map((s) => s.title ? `${s.name} (${s.title})` : s.name).join("; ")) : null)));
}

function officialLink(filing, text) {
  return el("a", { href: filing.sourceUrl.startsWith("https://") ? filing.sourceUrl : null,
    target: "_blank", rel: "noopener" }, text);
}

const daysBetween = (first, last) => Math.round((new Date(last) - new Date(first)) / 864e5);

// A trade cannot happen after it was filed, and the law requiring these reports dates from 2012.
const oddDate = (iso, filing) => iso > filing.filingDate || iso < "2012-01-01";

// Notes come from pipeline/notes.py. The first four are worth a reader's attention.
const NOTES = {
  late: [(v) => `Filed ${plural(v, "day")} after the trade, past the usual 45-day limit`, "Filed late",
    (n) => `${plural(n, "trade")} filed past the usual 45-day limit`],
  soldBefore: [(v) => `Also reported as fully sold on ${showDate(v)}, with no purchase since in the reports we could read`, "Sold again after a full sale",
    (n) => `${plural(n, "sale")} of a stock already reported as fully sold`],
  repeat: [() => "Same trade is listed in another report", "Listed twice",
    (n) => `${plural(n, "trade")} also listed in another report`],
  badNotification: [(v) => `Notification date in the report (${showDate(v)}) looks wrong`, "Odd date",
    (n) => `${plural(n, "trade")} with a notification date that looks wrong`],
  noPurchase: [() => "No earlier purchase in our records, which start in January 2025", "No earlier purchase"],
};
const noteLines = (t) => Object.entries(t.notes || {}).map(([kind, value]) =>
  el("small", { class: kind === "noPurchase" ? null : "flag" }, NOTES[kind][0](value)));
// The member's current committees that handle the company's industry, from pipeline/industries.py.
const committeeTag = (t) => t.handledBy ? el("small", { class: "tag" }, "Industry handled by their committee: ",
  ...t.handledBy.flatMap((c, i) => [i ? ", " : "", el("a", { href: `${committeeUrl(c)}#overlap` }, c.name.replace(/^(House|Senate) Committee on (the )?/, ""))])) : null;

function filingNotes(filing) {
  return filing.notes ? el("p", { class: "notice" }, "Worth checking: "
    + Object.entries(filing.notes).map(([kind, n]) => NOTES[kind][2](n)).join("; ") + ". ",
    el("a", { href: "about.html#notes" }, "What these notes mean")) : "";
}

// Columns: the member is shown on company pages, the filing date wherever reports are mixed.
function tradeRow({ trade: t, filing, member }, showMember, showFiled) {
  const [label, style] = TYPES[t.type];
  const days = daysBetween(t.transactionDate, filing.filingDate);
  const cell = (name, ...content) => el("td", { "data-label": name },
    el("div", {}, ...content.filter((c) => c !== null)));
  const notes = [
    t.status === "amended" ? el("small", { class: "flag" }, "Amends an earlier entry") : null,
    t.status === "deleted" ? el("small", { class: "flag" }, "Deletes an earlier entry") : null,
    t.description ? el("small", {}, t.description) : null,
    t.comments ? el("small", {}, t.comments) : null,
    ...noteLines(t),
    committeeTag(t),
  ];
  const first = showMember
    ? cell("Member", el("a", { href: memberUrl(member) }, member.name), el("small", {}, seat(member)),
      el("small", {}, t.assetName, ...(showMember === "both" && t.ticker ? [" (", el("a", { href: companyUrl(t.ticker) }, t.ticker), ")"] : [])), ...notes)
    : cell("Asset", t.assetName, ...(t.ticker ? [" (", el("a", { href: companyUrl(t.ticker) }, t.ticker), ")"] : []), ...notes);
  return el("tr", {}, first,
    cell("Type", el("span", { class: style }, label)),
    cell("Owner", OWNERS[t.owner]),
    cell("Amount", amount(t)),
    cell("Traded", el("span", { class: "nowrap" }, showDate(t.transactionDate)),
      oddDate(t.transactionDate, filing) ? el("small", { class: "flag" }, "Date as filed, looks wrong")
        : el("small", {}, `${plural(days, "day")} before filing`)),
    showFiled ? cell("Filed", el("span", { class: "nowrap" }, showDate(filing.filingDate)), el("small", {}, officialLink(filing, "Official filing"))) : null);
}

function tradeTable(rows, showMember, showFiled) {
  const heads = [showMember ? "Member" : "Asset", "Type", "Owner", "Amount", "Traded", ...(showFiled ? ["Filed"] : [])];
  return el("table", {},
    el("thead", {}, el("tr", {}, ...heads.map((h) => el("th", { scope: "col" }, h)))),
    el("tbody", {}, ...rows.map((row) => tradeRow(row, showMember, showFiled))));
}

// "Traded" choices. inRange(day) says whether a day such as "2026-12-01" is in the chosen range.
const RANGES = [["7", "Last 7 days"], ["30", "Last 30 days"], ["90", "Last 90 days"], ["365", "Last 12 months"]];
const isoDay = (date) => new Date(date - date.getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
function dateRange(onChange, longest = Infinity) {
  const select = el("select", {}, el("option", { value: "" }, longest < Infinity ? `All ${longest} days` : "Any date"),
    ...RANGES.filter(([days]) => Number(days) < longest).map(([value, label]) => el("option", { value }, label)),
    el("option", { value: "custom" }, "Choose dates"));
  const from = el("input", { type: "date" });
  const to = el("input", { type: "date" });
  const custom = [el("label", {}, "From", from), el("label", {}, "To", to)];
  const showCustom = () => custom.forEach((label) => { label.hidden = select.value !== "custom"; });
  showCustom();
  select.addEventListener("input", () => { showCustom(); onChange(); });
  for (const input of [from, to]) input.addEventListener("input", onChange);
  return {
    fields: [el("label", {}, "Traded", select), ...custom],
    active: () => select.value === "custom" ? Boolean(from.value || to.value) : Boolean(select.value),
    limits() {
      if (select.value === "custom") return [from.value || "0000", to.value || "9999"];
      if (!select.value) return ["0000", "9999"];
      const start = new Date();
      start.setDate(start.getDate() - Number(select.value));
      return [isoDay(start), "9999"];
    },
  };
}
const within = (day, [first, last]) => day >= first && day <= last;

// Days from trade to filing, for sorting. Past the limit only the "late" note counts: it knows about
// corrections, whose filing date is later than that of the first report.
function filingDelay({ trade: t, filing }) {
  if (t.notes?.late) return t.notes.late;
  return oddDate(t.transactionDate, filing) ? -1 : Math.min(daysBetween(t.transactionDate, filing.filingDate), 45);
}

// A searchable, sortable list of trades. rows: [{ trade, filing, member }], newest filed first.
// showMember: false on member pages, true on company pages, "both" where members and assets are mixed.
function tradeList(rows, showMember, longest) {
  const query = el("input", { type: "search", autocomplete: "off" });
  const type = el("select", {}, el("option", { value: "" }, "All"),
    ...Object.entries(TYPES).map(([value, [label]]) => el("option", { value }, label)));
  const note = el("select", {}, el("option", { value: "" }, "All trades"),
    ...Object.entries(NOTES).filter(([kind]) => rows.some(({ trade }) => trade.notes?.[kind]))
      .map(([value, [, label]]) => el("option", { value }, label)),
    rows.some(({ trade }) => trade.handledBy) ? el("option", { value: "handledBy" }, "Committee’s industry") : "");
  const order = el("select", {}, el("option", { value: "traded" }, "Newest traded"),
    el("option", { value: "filed" }, "Newest filed"), el("option", { value: "amount" }, "Largest amount"),
    el("option", { value: "delay" }, "Longest filing delay"));
  const count = el("p", { class: "muted", "aria-live": "polite" });
  const results = el("div");
  let shown = PAGE_SIZE;
  const range = dateRange(() => { shown = PAGE_SIZE; draw(); }, longest);
  const draw = () => {
    const words = plain(query.value).split(/\s+/);
    const limits = range.limits();
    const found = rows.filter(({ trade: t, member }) => {
      const who = `${member.name} ${member.state} ${STATES[member.state]} ${member.party}`;
      const what = `${t.assetName} ${t.ticker || ""}`;
      const text = plain(showMember === "both" ? `${who} ${what}` : showMember ? who : what);
      return within(t.transactionDate, limits) && (!type.value || t.type === type.value) && (!note.value || (note.value === "handledBy" ? t.handledBy : t.notes?.[note.value])) && words.every((w) => text.includes(w));
    });
    // Dates that cannot be right go last, so that a typo is not the newest trade.
    const day = ({ trade, filing }) => oddDate(trade.transactionDate, filing) ? "" : trade.transactionDate;
    if (order.value === "traded") found.sort((a, b) => day(b).localeCompare(day(a)));
    if (order.value === "amount") found.sort((a, b) => b.trade.amountMin - a.trade.amountMin);
    if (order.value === "delay") found.sort((a, b) => filingDelay(b) - filingDelay(a));
    count.textContent = plural(found.length, "trade");
    results.replaceChildren(found.length ? tradeTable(found.slice(0, shown), showMember, true) : "");
    if (found.length > shown) {
      results.append(el("button", { type: "button", class: "more",
        onclick: () => { shown += PAGE_SIZE; draw(); } }, `Show more (${(found.length - shown).toLocaleString("en-US")} left)`));
    }
  };
  for (const input of [query, type, note, order]) {
    input.addEventListener("input", () => { shown = PAGE_SIZE; draw(); });
  }
  draw();
  return [el("div", { class: "filters" },
    el("label", {}, showMember === "both" ? "Member, company or ticker" : showMember ? "Member, state or party" : "Company or ticker", query),
    ...range.fields,
    el("label", {}, "Type", type), note.length > 1 ? el("label", {}, "Notes", note) : null, el("label", {}, "Order", order)),
    rows.some(({ trade }) => trade.handledBy) ? el("p", { class: "muted small" }, "Committee labels use current assignments and are not evidence of wrongdoing. ",
      el("a", { href: "about.html#overlap" }, "How they are chosen")) : null, count, results].filter(Boolean);
}

function filingCard(filing) {
  const { member, transactions: trades, transactionCount: total } = filing;
  const card = el("article", { class: "filing" },
    el("h2", {}, el("a", { href: memberUrl(member) }, member.name), " ", el("small", {}, seat(member))),
    el("p", { class: "meta" }, `Filed ${showDate(filing.filingDate)}. `,
      trades ? `${plural(total, "trade")}. ` : "", officialLink(filing, filing.source === "house" ? "Official report (PDF)" : "Official report (Senate)")), filingNotes(filing));
  if (!trades) {
    card.append(el("p", {}, filing.needsManualReview
      ? "The trades in this report could not be read automatically. Open the official report to see them."
      : "The trades in this report have not been read yet."));
    return card;
  }
  const draw = (count) => tradeTable(trades.slice(0, count).map((trade) => ({ trade, filing, member })), false, false);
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
  const view = document.getElementById("view");
  showSources().catch(console.error); // the page works without the dates
  const show = { trades: recentTrades, groups: recentGroups, reports: recentReports };
  view.addEventListener("input", () => show[view.value]().catch((error) => {
    console.error(error);
    app.replaceChildren(el("p", { class: "notice" }, "This list could not be loaded. Please try again."));
  }));
  await show[view.value]();
}

// Fills in how current each source is, on the cards at the top of the home page.
async function showSources() {
  const dates = await load("sources.json");
  for (const node of document.querySelectorAll("[data-source]")) {
    const date = dates[node.dataset.source];
    if (date) node.textContent = `${node.dataset.label} ${showDate(date)}`;
  }
}

async function recentTrades() {
  const { members, filings, trades } = await load("recent.json");
  const rows = trades.map((trade) => ({ trade, filing: filings[trade.filingId], member: members[trade.memberId] }));
  app.replaceChildren(...(rows.length ? tradeList(rows, "both", 90) : [el("p", {}, "No trades from the last 90 days have been reported yet.")]));
}

// One group of trades. Company pages leave out the company's name, which is already the page's title.
function groupItem(group, members, showCompany) {
  const people = group.members.map(({ id, trades }) => [el("a", { href: memberUrl(members[id]) }, members[id].name),
    ` (${[[members[id].party?.[0], members[id].state].filter(Boolean).join("-"), trades > 1 && `${trades} trades`].filter(Boolean).join(", ")})`]);
  const what = `${plural(people.length, "member")} ${group.side}`;
  return el("li", {},
    showCompany ? el("strong", {}, `${what} `, el("a", { href: companyUrl(group.company) }, `${group.name} (${group.company})`)) : el("strong", {}, what),
    el("small", {}, group.from === group.to ? showDate(group.from) : `${showDate(group.from)} to ${showDate(group.to)}`,
      showCompany ? `. ${plural(group.traders, "member")} traded it since 2025.` : ""),
    el("div", { class: "people" }, ...people.flatMap((person, i) => [i ? ", " : "", ...person])));
}
const groupNote = () => el("p", { class: "muted" },
  "Three or more members who all bought, or all sold, the same stock within two weeks. Popular stocks are traded so often that some groups happen by chance, and a company buyout can count as a sale for every shareholder. ",
  el("a", { href: "about.html#groups" }, "How groups are found"));

async function recentGroups() {
  const { members, groups } = await load("groups.json");
  const query = el("input", { type: "search", autocomplete: "off" });
  const side = el("select", {}, el("option", { value: "" }, "All"), el("option", { value: "bought" }, "Bought"), el("option", { value: "sold" }, "Sold"));
  const order = el("select", {}, el("option", { value: "newest" }, "Newest"), el("option", { value: "members" }, "Most members"),
    el("option", { value: "share" }, "Least often traded stocks"));
  const count = el("p", { class: "muted", "aria-live": "polite" });
  const results = el("div");
  let shown = PAGE_SIZE;
  const range = dateRange(() => { shown = PAGE_SIZE; draw(); });
  const draw = () => {
    const words = plain(query.value).split(/\s+/);
    const [first, last] = range.limits();
    const found = groups.filter((g) => {
      const text = plain([g.name, g.company, ...g.members.map((m) => members[m.id].name)].join(" "));
      return g.to >= first && g.from <= last && (!side.value || g.side === side.value) && words.every((w) => text.includes(w));
    });
    if (order.value === "members") found.sort((a, b) => b.members.length - a.members.length);
    if (order.value === "share") found.sort((a, b) => a.traders - b.traders || b.members.length - a.members.length);
    count.textContent = plural(found.length, "group");
    results.replaceChildren(el("ul", { class: "groups" }, ...found.slice(0, shown).map((g) => groupItem(g, members, true))));
    if (found.length > shown) {
      results.append(el("button", { type: "button", class: "more", onclick: () => { shown += PAGE_SIZE; draw(); } },
        `Show more (${(found.length - shown).toLocaleString("en-US")} left)`));
    }
  };
  for (const input of [query, side, order]) input.addEventListener("input", () => { shown = PAGE_SIZE; draw(); });
  draw();
  app.replaceChildren(groupNote(), el("div", { class: "filters" }, el("label", {}, "Member, company or ticker", query),
    ...range.fields, el("label", {}, "Type", side), el("label", {}, "Order", order)), count, results);
}

async function recentReports() {
  const { filings } = await load("latest.json");
  const reports = filings.filter((f) => f.filingType === "ptr" && !f.supersededBy);
  app.replaceChildren(...(reports.length ? reports.map(filingCard)
    : [el("p", {}, "No recent trade reports. ", el("a", { href: "members.html" }, "Browse by member"), ".")]));
}

async function membersPage() {
  const { members, updated } = await load("members/index.json");
  const surname = (m) => m.name.replace(/,? (Jr\.?|Sr\.?|I{2,3}|IV)$/, "").split(" ").pop();
  members.sort((a, b) => surname(a).localeCompare(surname(b)) || a.name.localeCompare(b.name));
  const form = document.getElementById("filters");
  for (const key of ["state", "party"]) {
    const values = [...new Set(members.map((m) => m[key]).filter(Boolean))]
      .sort((a, b) => (STATES[a] || a).localeCompare(STATES[b] || b));
    form.elements[key].append(...values.map((v) => el("option", { value: v }, STATES[v] || v)));
  }
  // Stable sorting keeps last-name order within a seat. Senators come first.
  const bySeat = (a, b) => (STATES[a.state] || "~").localeCompare(STATES[b.state] || "~")
    || (b.chamber === "senate") - (a.chamber === "senate") || (a.district || 0) - (b.district || 0)
    || (a.status === "former") - (b.status === "former");
  const unconfirmed = members.filter((m) => m.status === "unconfirmed").length;
  if (unconfirmed) {
    form.before(el("p", { class: "notice" }, `The status of ${plural(unconfirmed, "member")} is not confirmed, because the public list of members has not caught up with a recent change.`));
  }
  const draw = () => {
    const text = plain(form.elements.q.value);
    const words = text.split(/\s+/);
    const district = /^([a-z]{2})[ -]?0*(\d{1,2})$/.exec(text);
    const matches = (m) => district
      ? m.chamber === "house" && m.state?.toLowerCase() === district[1] && m.district === Number(district[2])
      : words.every((w) => plain(m.name).includes(w));
    const { chamber, state, party, status, order } = form.elements;
    const found = members.filter((m) => matches(m)
      && (!status.value || (m.bioguideId && (m.status === "former") === (status.value === "former")))
      && (!chamber.value || m.chamber === chamber.value) && (!state.value || m.state === state.value) && (!party.value || m.party === party.value));
    if (order.value === "seat") found.sort(bySeat);
    document.getElementById("count").textContent = `${plural(found.length, "member")}.${updatedText(updated)}`;
    app.replaceChildren(el("ul", { class: "members" }, ...found.map((m) => el("li", {},
      el("a", { href: memberUrl(m) }, m.name),
      el("small", {}, m.bioguideId ? seat(m) : `${seat(m)}. Not matched to a member`),
      statusText(m) ? el("small", {}, statusText(m)) : null,
      el("small", {}, m.filingCount ? `${plural(m.filingCount, "filing")}, latest ${showDate(m.latestFilingDate)}` : "No filings yet")))));
  };
  form.addEventListener("input", draw);
  form.addEventListener("submit", (event) => event.preventDefault());
  draw();
}

// Reported assets and debts, from pipeline/wealth.py.
const estimated = (t) => t.items === t.unknown ? (t.items ? "Not stated" : "None") : `About ${money(round(t.estimate))}`;
const limits = (t) => t.max === null ? `At least ${money(t.min)}` : amount({ amountMin: t.min, amountMax: t.max });

function wealthSection(all) {
  const heads = ["Dec 31", "Assets", "Debts", "Assets minus debts"];
  const readable = all.filter((y) => y.assets);
  const signed = (n) => `${n < 0 ? "−" : ""}${money(Math.abs(n))}`;
  const cell = (t) => [estimated(t), t.items ? el("small", {}, limits(t)) : "",
    t.unknown ? el("small", {}, `${plural(t.unknown, "item")} with no stated value`) : ""];
  const net = ({ assets: a, debts: d }) => {
    const low = d.max === null ? null : a.min - d.max;
    const high = a.max === null ? null : a.max - d.min;
    return [`About ${signed(round(a.estimate - d.estimate))}`, el("small", {},
      low === null && high === null ? "No limits can be given" : low === null ? `At most ${signed(high)}`
        : high === null ? `At least ${signed(low)}` : low === high ? "" : `${signed(low)} to ${signed(high)}`)];
  };
  const rows = [...all].reverse().map((y) => {
    const report = el("small", {}, el("a", { href: y.url, target: "_blank", rel: "noopener" }, "Official report"));
    return [[String(y.year), report, y.newerUnread ? el("small", { class: "flag" }, "A later correction could not be read") : ""],
      ...(y.assets ? [cell(y.assets), cell(y.debts), net(y)] : [["Could not be read"], ["–"], ["–"]])];
  });
  return [el("h2", {}, "Reported assets and debts"),
    el("p", { class: "muted" }, "Reports give ranges, so these are rough estimates and not net worth. Members’ own homes and federal retirement savings are usually not listed, but mortgages on those homes are. ",
      el("a", { href: "about.html#assets" }, "How this is counted")),
    readable.length ? wealthChart(all) : "",
    el("table", {}, el("thead", {}, el("tr", {}, ...heads.map((h) => el("th", { scope: "col" }, h)))),
      el("tbody", {}, ...rows.map((row) => el("tr", {}, ...row.map((content, i) =>
        el("td", { "data-label": heads[i] }, el("div", {}, ...content)))))))];
}

// For each year, a bar from the lowest to the highest possible total, with a line at the estimate.
function wealthChart(all) {
  const svg = (tag, attrs, ...children) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
    node.append(...children);
    return node;
  };
  const width = Math.min(app.clientWidth || 640, 680), height = 260, left = 58, bottom = 26, top = 16;
  const years = [];
  for (let year = all[0].year; year <= all[all.length - 1].year; year += 1) years.push(year);
  const highest = Math.max(1, ...all.flatMap((y) => y.assets ? [y.assets, y.debts].map((t) => t.max ?? t.estimate) : []));
  const power = 10 ** Math.floor(Math.log10(highest / 4));
  const step = [1, 2, 2.5, 5, 10].map((n) => n * power).find((n) => n * 4 >= highest);
  const ceiling = step * Math.ceil(highest / step);
  const y = (value) => top + (height - top - bottom) * (1 - value / ceiling);
  const short = (n) => "$" + n.toLocaleString("en-US", { notation: "compact", maximumFractionDigits: 1 });
  const chart = svg("svg", { class: "chart", viewBox: `0 0 ${width} ${height}`, width, height, role: "img",
    "aria-label": "Range of reported assets and debts by year. The table below has the same figures." });
  for (let value = 0; value <= ceiling; value += step) {
    chart.append(svg("line", { class: "grid", x1: left, x2: width, y1: y(value), y2: y(value) }),
      svg("text", { x: left - 8, y: y(value) + 4, "text-anchor": "end" }, short(value)));
  }
  const slot = (width - left) / years.length, bar = Math.min(22, slot / 4);
  years.forEach((year, i) => {
    const middle = left + slot * (i + 0.5);
    chart.append(svg("text", { x: middle, y: height - 6, "text-anchor": "middle" }, year));
    const entry = all.find((e) => e.year === year);
    if (!entry?.assets) {
      chart.append(svg("text", { x: middle, y: y(0) - 8, "text-anchor": "middle" }, entry ? "Unread" : "No report"));
      return;
    }
    [["assets", "Assets", -bar - 1], ["debts", "Debts", 1]].forEach(([key, label, shift]) => {
      const t = entry[key];
      if (t.items === t.unknown) return;
      const high = y(t.max ?? t.estimate), x = middle + shift;
      chart.append(svg("g", { class: key },
        svg("title", {}, `${label}, Dec 31, ${year}: ${estimated(t)} (${limits(t)})`),
        svg("rect", { class: "hit", x, y: top, width: bar, height: y(0) - top }),
        svg("rect", { class: "range", x, y: high, width: bar, height: Math.max(2, y(t.min) - high), rx: Math.min(4, bar / 4) }),
        svg("line", { class: "middle", x1: x, x2: x + bar, y1: y(t.estimate), y2: y(t.estimate) }),
        ...(t.max === null ? [svg("text", { x: x + bar / 2, y: high - 4, "text-anchor": "middle" }, "+")] : [])));
    });
  });
  const key = (name, label) => el("span", { class: `key ${name}` }, label);
  const open = all.some((e) => e.assets && (e.assets.max === null || e.debts.max === null));
  return el("figure", {}, el("figcaption", {}, key("assets", "Assets"), key("debts", "Debts"),
    el("span", {}, `Bars show the possible range, lines the estimate.${open ? " “+” means there is no upper limit." : ""}`)), chart);
}

// Totals come from pipeline/outlay.py.
function yearTotals(years) {
  const heads = ["Year", "Bought", "Sold", "Net"];
  const side = (s) => s.trades ? [`About ${money(round(s.estimate))}`,
    el("small", {}, `${plural(s.trades, "trade")}, ${amount({ amountMin: s.min, amountMax: s.max })}`)] : ["None"];
  const signed = (n) => `${n < 0 ? "−" : "+"}${money(Math.abs(n))}`;
  const net = ({ bought, sold }) => {
    const middle = round(bought.estimate - sold.estimate);
    const low = sold.max === null ? "no lower limit" : signed(bought.min - sold.max);
    const high = bought.max === null ? "no upper limit" : signed(bought.max - sold.min);
    return [middle === 0 ? "About even" : `About ${money(Math.abs(middle))} ${middle > 0 ? "put in" : "taken out"}`,
      el("small", {}, `Could be ${low} to ${high}`)];
  };
  // Trades can be reported 45 days later, so a year is not complete until mid-February.
  const open = (year) => new Date() < new Date(Date.UTC(year + 1, 1, 16));
  return [el("h2", {}, "Stocks and bonds by year"),
    el("p", { class: "muted" }, "Purchases minus sales in each calendar year. Estimates use the middle of each reported range. This is money moved, not profit or wealth. ",
      el("a", { href: "about.html#years" }, "How this is counted")),
    el("table", {}, el("thead", {}, el("tr", {}, ...heads.map((h) => el("th", { scope: "col" }, h)))),
      el("tbody", {}, ...years.map((y) => el("tr", {},
        ...[[String(y.year), open(y.year) ? el("small", {}, "Still being reported") : ""], side(y.bought), side(y.sold), net(y)]
          .map((content, i) => el("td", { "data-label": heads[i] }, el("div", {}, ...content)))))))];
}

// Two significant digits: the ranges do not support more.
function round(n) {
  const step = 10 ** Math.max(0, Math.floor(Math.log10(Math.abs(n) || 1)) - 1);
  return Math.round(n / step) * step;
}

// How Congress.gov names each kind in its addresses, and the usual short form.
const BILLS = {
  HR: ["house-bill", "H.R."], S: ["senate-bill", "S."], HRES: ["house-resolution", "H.Res."], SRES: ["senate-resolution", "S.Res."],
  HJRES: ["house-joint-resolution", "H.J.Res."], SJRES: ["senate-joint-resolution", "S.J.Res."],
  HCONRES: ["house-concurrent-resolution", "H.Con.Res."], SCONRES: ["senate-concurrent-resolution", "S.Con.Res."],
};
const ordinal = (n) => n + (n % 100 > 10 && n % 100 < 14 ? "th" : ["th", "st", "nd", "rd"][n % 10] || "th");

// Topics that a bill's main topic would not lead you to expect. Long lists start closed.
function otherTopics(also) {
  const areas = Object.entries(also);
  if (areas.flatMap(([, subjects]) => subjects).length <= 6) {
    return el("small", { class: "also" }, "Also touches on: ", areas.map(([area, subjects]) => `${area} (${subjects.join(", ")})`).join("; "));
  }
  return el("details", { class: "also" }, el("summary", {}, `Also touches on ${plural(areas.length, "other topic")}: ${areas.slice(0, 4).map(([area]) => area).join("; ")}${areas.length > 4 ? `; and ${areas.length - 4} more` : ""}`),
    el("ul", {}, ...areas.map(([area, subjects]) => el("li", {}, el("strong", {}, `${area}: `), subjects.join(", ")))));
}

function billsSection({ updated, list }) {
  const query = el("input", { type: "search", autocomplete: "off" });
  const topics = [...new Set(list.map((b) => b.topic).filter(Boolean))].sort();
  const topic = el("select", {}, el("option", { value: "" }, "All"), ...topics.map((t) => el("option", { value: t }, t)));
  const count = el("p", { class: "muted", "aria-live": "polite" });
  const results = el("div");
  let shown = PREVIEW_ROWS;
  const draw = () => {
    const words = plain(query.value).split(/\s+/);
    const found = list.filter((b) => (!topic.value || b.topic === topic.value)
      && words.every((w) => plain(`${b.title} ${BILLS[b.type][1]} ${b.number}`).includes(w)));
    const laws = found.filter((b) => b.law).length;
    count.textContent = `${found.length.toLocaleString("en-US")} sponsored since January 2025. ${laws ? `${laws} became law.` : "None became law under its own number."}`;
    results.replaceChildren(el("ul", { class: "groups" }, ...found.slice(0, shown).map((b) => el("li", {},
      el("a", { href: `https://www.congress.gov/bill/${ordinal(b.congress)}-congress/${BILLS[b.type][0]}/${b.number}`, target: "_blank", rel: "noopener" }, b.title),
      el("small", {}, `${BILLS[b.type][1]} ${b.number}. Introduced ${showDate(b.introduced)}`),
      el("small", {}, b.topic ? `Main topic: ${b.topic}${b.subjects ? ` (${b.subjects.join(", ")})` : ""}` : "No topic assigned yet"),
      b.also ? otherTopics(b.also) : null,
      b.action ? el("small", {}, `Latest step${b.actionDate ? `, ${showDate(b.actionDate)}` : ""}: ${b.action}`) : null))));
    if (found.length > shown) {
      results.append(el("button", { type: "button", class: "more", onclick: () => { shown += PAGE_SIZE; draw(); } },
        `Show more (${(found.length - shown).toLocaleString("en-US")} left)`));
    }
  };
  for (const input of [query, topic]) input.addEventListener("input", () => { shown = PREVIEW_ROWS; draw(); });
  draw();
  return [el("h2", { id: "bills" }, "Bills and resolutions sponsored"),
    el("p", { class: "muted" }, `From Congress, last checked ${showDate(updated)}. Detailed topics are only available for some bills. `, el("a", { href: "about.html#bills" }, "What this includes")),
    el("div", { class: "filters" }, el("label", {}, "Title or number", query), topics.length > 1 ? el("label", {}, "Main topic", topic) : null), count, results];
}

function campaignSection({ updated, periods }) {
  const heads = ["Years", "Raised", "From individuals", "From PACs", "Other sources", "Spent", "Cash left"];
  const both = new Set(periods.map((p) => p.office)).size > 1;
  const share = (part, p) => [money(part), p.raised > 0 && p.individuals + p.committees <= p.raised ? el("small", {}, `${part > 0 && part / p.raised < 0.01 ? "Under 1" : Math.round(100 * part / p.raised)}% of raised`) : ""];
  const rows = periods.map((p) => {
    const other = p.raised - p.individuals - p.committees;
    return [[el("a", { href: `https://www.fec.gov/data/candidate/${encodeURIComponent(p.id)}/?cycle=${p.period}`, target: "_blank", rel: "noopener" }, `${p.period - 1}–${p.period}`),
      both ? el("small", {}, p.office === "senate" ? "Senate campaign" : "House campaign") : "",
      p.through ? el("small", {}, `Through ${showDate(p.through)}`) : ""],
    [money(p.raised)], share(p.individuals, p), share(p.committees, p),
    [...(other >= 0 ? share(other, p) : ["Not clear"]), p.own > 0 ? el("small", {}, `Includes ${money(p.own)} of the member’s own money or loans`) : ""],
    [money(p.spent)], [money(p.cash), p.debts > 0 ? el("small", {}, `Owes ${money(p.debts)}`) : ""]];
  });
  const overlapping = new Set(periods.map((p) => p.period)).size < periods.length;
  return [el("h2", { id: "campaigns" }, "Campaign money"),
    el("p", { class: "muted" }, `What the member’s own campaigns reported to the Federal Election Commission, last checked ${showDate(updated)}. Money spent by outside groups is not included. `,
      el("a", { href: "about.html#campaigns" }, "What this includes")),
    overlapping ? el("p", { class: "notice" }, "This member had a House and a Senate campaign in the same years. Money can move between them and be counted in both, so these amounts should not be added up.") : "",
    el("table", {}, el("thead", {}, el("tr", {}, ...heads.map((h) => el("th", { scope: "col" }, h)))),
      el("tbody", {}, ...rows.map((row) => el("tr", {}, ...row.map((content, i) =>
        el("td", { "data-label": heads[i] }, el("div", {}, ...content)))))))];
}

// "$59 billion", for amounts of at least a million.
const bigMoney = (n) => n >= 9.995e8 ? `$${round(n) / 1e9} billion` : `$${round(n) / 1e6} million`;

async function memberPage() {
  const id = new URLSearchParams(location.search).get("id") || "";
  if (!/^[A-Za-z0-9-]+$/.test(id)) throw new Error("bad member id");
  const { member, filings, years, wealth, committees, committeesUpdated, bills, campaigns } = await load(`members/${id}.json`);
  document.title = `${member.name} | KnowInfluence`;
  const trades = filings.filter((f) => !f.supersededBy)
    .flatMap((filing) => (filing.transactions || []).map((trade) => ({ trade, filing, member })));
  const unread = filings.filter((f) => f.filingType === "ptr" && !f.transactions).length;

  app.replaceChildren(
    el("h1", {}, member.name), el("p", { class: "intro" }, seat(member)),
    member.status === "former" ? el("p", {}, `${statusText(member)}. The seat shown is their last one.`) : "",
    member.status === "unconfirmed" ? el("p", { class: "notice" },
      "We can’t confirm whether this person is still in office, because the public list of members has not caught up with a recent change.") : "",
    member.bioguideId ? "" : el("p", { class: "notice" },
      "This filer could not be matched to a member of Congress and may not be one."),
    el("p", {}, "On this page: ", ...[["#trades", "Trades"], bills && ["#bills", "Bills sponsored"], campaigns && ["#campaigns", "Campaign money"], ["#filings", "All filings"]]
      .filter(Boolean).flatMap(([href, text], i) => [i ? " · " : "", el("a", { href }, text)])),
    unread ? el("p", { class: "notice" },
      `The list below is incomplete. ${plural(unread, "trade report")} could not be read automatically, usually because of scanning. Open ${unread === 1 ? "it" : "them"} under All filings.`) : "",
    ...(committees ? [el("h2", {}, "Current committees"), committeeList(committees),
      el("p", { class: "muted" }, `Current assignments, which may have been different when a trade was made.${updatedText(committeesUpdated)}`)] : []),
    ...(wealth.length ? wealthSection(wealth) : []),
    ...(years.length ? yearTotals(years) : []),
    el("h2", { id: "trades" }, "Trades"),
    ...(trades.length ? tradeList(trades, false)
      : [el("p", {}, "No trades have been read from this member’s filings since 2025.")]),
    ...(bills ? billsSection(bills) : []),
    ...(campaigns ? campaignSection(campaigns) : []),
    el("h2", { id: "filings" }, "All filings"),
    filings.length ? "" : el("p", {}, "No filings found since January 2025."),
    el("ul", { class: "members" }, ...filings.map((f) => el("li", {},
      officialLink(f, FILINGS[f.filingType] || "Filing"),
      el("small", {}, `Filed ${showDate(f.filingDate)}`
        + (f.transactions ? `, ${plural(f.transactions.length, "trade")}`
          : f.format === "scanned" ? ", scanned" : "")
        + (f.supersededBy ? ". Replaced by a later amendment" : "")),
      ...Object.entries(f.notes || {}).map(([kind, n]) => el("small", { class: "flag" }, NOTES[kind][2](n)))))));
}

const MAX_COMPANIES = 100;

// Adds up one company's trades in a date range. rows come from pipeline/activity.py.
function activity(rows, [first, last]) {
  const number = (day) => Number(day.replaceAll("-", "").padEnd(8, day.startsWith("9") ? "9" : "0"));
  const [start, end] = [number(first), number(last)];
  const people = new Set();
  const total = { trades: 0, members: 0, bought: 0, sold: 0 };
  for (const [day, member, sign, low, high] of rows) {
    if (day < start || day > end) continue;
    total.trades += 1;
    people.add(member);
    const middle = high === null ? low : (low + high) / 2;
    if (sign > 0) total.bought += middle;
    if (sign < 0) total.sold += middle;
  }
  total.members = people.size;
  return total;
}

const PREVIEW_MEMBERS = 10;
const COMPANY_ORDERS = {
  members: [(c) => c.members, "Traded by the most members"],
  trades: [(c) => c.trades, "Most trades"],
  bought: [(c) => c.bought, "Most money put in"],
  sold: [(c) => c.sold, "Most money taken out"],
  netBought: [(c) => c.bought - c.sold, "More bought than sold"],
  netSold: [(c) => c.sold - c.bought, "More sold than bought"],
  contracts: [(c) => c.contracts || 0, "Most federal contracts in the last 12 months"],
};

async function companiesPage() {
  const [{ companies: all, listsUpdated }, activities] = await Promise.all([load("companies/index.json"), load("companies/trades.json")]);
  const form = document.getElementById("filters");
  const range = dateRange(() => draw());
  form.append(...range.fields);
  const asked = new URLSearchParams(location.search).get("order");
  if (Object.hasOwn(COMPANY_ORDERS, asked)) form.elements.order.value = asked;
  const listNote = document.getElementById("list-note");
  const draw = () => {
    const { order, show } = form.elements;
    const [score, orderText] = COMPANY_ORDERS[order.value];
    const limits = range.limits();
    const searching = Boolean(form.elements.q.value.trim()); // then nothing is hidden for having no such money
    const byMoney = !["members", "trades"].includes(order.value);
    const companies = all.filter((c) => !show.value || c[show.value])
      .map((c) => ({ ...c, ...activity(activities.companies[c.id] || [], limits) }))
      .filter((c) => c.trades && (!byMoney || searching || score(c) > 0));
    companies.sort((a, b) => score(b) - score(a) || b.members - a.members || b.trades - a.trades || a.name.localeCompare(b.name));
    listNote.replaceChildren(
      range.active() ? el("p", { class: "muted" }, "Dates are when the trade was made. Members have up to 45 days to report, so recent weeks are incomplete.") : "",
      show.value === "uncommon" ? el("p", { class: "muted" }, `Leaves out funds, most foreign companies, and stocks in the S&P 500, S&P MidCap 400, Nasdaq-100 or Dow. Lists from ${showDate(listsUpdated)}. Some are still large companies. `,
        el("a", { href: "about.html#uncommon" }, "How this is chosen")) : "");
    const text = plain(form.elements.q.value);
    const words = text.split(/\s+/);
    // An exact ticker or other name ("Google") comes first.
    const isTicker = (c) => [c.ticker, ...c.otherTickers, ...c.otherNames].some((n) => n && plain(n) === text);
    const matches = (c) => words.every((w) => plain([c.name, c.ticker, ...c.otherTickers, ...c.otherNames].join(" ")).includes(w));
    const found = companies.filter(matches);
    found.sort((a, b) => isTicker(b) - isTicker(a));
    document.getElementById("count").textContent = !text
      ? `${orderText}. ${companies.length > MAX_COMPANIES ? `Showing the first ${MAX_COMPANIES} of ${companies.length.toLocaleString("en-US")}.` : `${companies.length} found.`}`
      : found.length > MAX_COMPANIES ? `${found.length.toLocaleString("en-US")} matches, showing the first ${MAX_COMPANIES}`
        : plural(found.length, "match").replace("matchs", "matches");
    if (text && show.value && all.filter(matches).length > found.length) {
      document.getElementById("count").textContent += ". To search bonds and everything else too, set Show to Everything";
    }
    app.replaceChildren(el("ul", { class: "members" }, ...found.slice(0, MAX_COMPANIES).map((c) => el("li", {},
      el("a", { href: `company.html?id=${encodeURIComponent(c.id)}` }, c.name, c.ticker ? ` (${c.ticker})` : ""),
      el("small", {}, `${plural(c.trades, "trade")} by ${plural(c.members, "member")}`),
      c.contracts && order.value === "contracts" ? el("small", {}, `Federal contracts: about ${bigMoney(c.contracts)} in 12 months`) : null,
      c.bought || c.sold ? el("small", {}, `Bought: ${c.bought ? `about ${money(round(c.bought))}` : "none"}. Sold: ${c.sold ? `about ${money(round(c.sold))}` : "none"}.`) : null))));
  };
  form.addEventListener("input", draw);
  form.addEventListener("submit", (event) => event.preventDefault());
  draw();
}

// One row per member: what they bought and sold of this company.
function peopleTotals(rows, limits) {
  const people = new Map();
  for (const { trade: t, filing, member } of rows) {
    if (!within(t.transactionDate, limits)) continue;
    const side = { purchase: "bought", sale: "sold", partial_sale: "sold" }[t.type];
    if (!side || t.status === "deleted") continue;
    if (!people.has(member.id)) {
      const none = () => ({ count: 0, min: 0, max: 0, last: "" });
      people.set(member.id, { member, bought: none(), sold: none() });
    }
    const total = people.get(member.id)[side];
    total.count += 1;
    total.min += t.amountMin;
    total.max = t.amountMax === null || total.max === null ? null : total.max + t.amountMax;
    if (t.transactionDate > total.last && !oddDate(t.transactionDate, filing)) total.last = t.transactionDate;
  }
  return [...people.values()];
}

function peopleList(rows) {
  const option = (value, label) => el("option", { value }, label);
  const show = el("select", {}, option("", "Buyers and sellers"), option("bought", "Buyers"),
    option("sold", "Sellers"), option("onlyBought", "Only bought"), option("onlySold", "Only sold"), option("both", "Did both"));
  const order = el("select", {}, option("last", "Most recent trade"), option("min", "Largest total"),
    option("count", "Most trades"), option("name", "Name"));
  const count = el("p", { class: "muted", "aria-live": "polite" });
  const results = el("div");
  const tests = { "": () => true, bought: (p) => p.bought.count, sold: (p) => p.sold.count,
    onlyBought: (p) => !p.sold.count, onlySold: (p) => !p.bought.count, both: (p) => p.bought.count && p.sold.count };
  let shown = 20;
  const side = (s) => s.count ? [`${plural(s.count, "trade")}, ${amount({ amountMin: s.min, amountMax: s.max })}`,
    s.last ? el("small", {}, `Latest ${showDate(s.last)}`) : ""] : ["None"];
  const range = dateRange(() => draw());
  const draw = () => {
    const all = peopleTotals(rows, range.limits());
    // Order by the side being looked at, or by both together.
    const sides = { bought: ["bought"], onlyBought: ["bought"], sold: ["sold"], onlySold: ["sold"] }[show.value] || ["bought", "sold"];
    const found = all.filter(tests[show.value]);
    const sum = (p, key) => sides.reduce((total, s) => total + p[s][key], 0);
    const last = (p) => sides.map((s) => p[s].last).sort().pop();
    found.sort((a, b) => (order.value === "last" ? last(b).localeCompare(last(a))
      : order.value === "name" ? 0 : sum(b, order.value) - sum(a, order.value)) || a.member.name.localeCompare(b.member.name));
    count.textContent = plural(found.length, "member");
    const heads = ["Member", "Bought", "Sold"];
    results.replaceChildren(found.length ? el("table", {},
      el("thead", {}, el("tr", {}, ...heads.map((h) => el("th", { scope: "col" }, h)))),
      el("tbody", {}, ...found.slice(0, shown).map((p) => el("tr", {},
        ...[[el("a", { href: memberUrl(p.member) }, p.member.name), el("small", {}, seat(p.member))], side(p.bought), side(p.sold)]
          .map((content, i) => el("td", { "data-label": heads[i] }, el("div", {}, ...content))))))) : "");
    if (found.length > shown) {
      results.append(el("button", { type: "button", class: "more", onclick: () => { shown = Infinity; draw(); } },
        `Show ${found.length - shown} more`));
    }
  };
  for (const input of [show, order]) input.addEventListener("input", draw);
  draw();
  return [el("p", { class: "muted" }, "Totals add up the ranges in the reports. They include stock options and trades by spouses and children, and are not what anyone owns now."),
    el("div", { class: "filters" }, el("label", {}, "Show", show), ...range.fields, el("label", {}, "Order", order)), count, results];
}

// Must pick the same file as shard_name() in pipeline/companies.py.
function shardName(id) {
  const first = id.replace(/^n-/, "").charAt(0).toLowerCase();
  if (!/^[a-z0-9]$/.test(first)) throw new Error("bad company id");
  return /[a-z]/.test(first) ? first : "0";
}

async function companyPage() {
  let id = new URLSearchParams(location.search).get("id") || "";
  let shard = await load(`companies/${shardName(id)}.json`);
  if (Object.hasOwn(shard.moved, id)) { // e.g. GOOG is on the GOOGL page
    id = shard.moved[id];
    history.replaceState(null, "", companyUrl(id)); // so links and the app use one address
    shard = await load(`companies/${shardName(id)}.json`);
  }
  if (!Object.hasOwn(shard.companies, id)) throw new Error("unknown company");
  const { name, ticker, otherTickers, otherNames, transactions, lobbying, contracts, grouped, industry, committees } = shard.companies[id];
  const rows = transactions.map((trade) => ({ trade,
    filing: shard.filings[trade.filingId], member: shard.members[trade.memberId] }));
  const people = new Set(transactions.map((t) => t.memberId)).size;
  document.title = `${ticker || name} | KnowInfluence`;
  app.replaceChildren(
    el("h1", {}, ticker ? `${name} (${[ticker, ...otherTickers].join(", ")})` : name),
    otherNames.length ? el("p", { class: "muted" }, `Also covers: ${otherNames.join(", ")}`) : "",
    el("p", { class: "intro" }, `${plural(people, "member")} reported ${plural(rows.length, "trade")} in filings since 2025.`),
    el("p", { class: "muted" }, "Trades in scanned reports are not included."
      + (ticker ? " Bonds and funds may be listed separately by name." : "")),
    committees.length ? el("p", {}, `${industry} is handled by: `,
      ...committees.flatMap((c, i) => [i ? ", " : "", el("a", { href: committeeUrl(c) }, c.name)]), ".") : "",
    el("p", {}, ...[contracts && ["#contracts", "Federal contracts"], lobbying && ["#lobbying", "Lobbying reports"]].filter(Boolean)
      .flatMap(([href, text], i) => [i ? " · " : "On this page: ", el("a", { href }, text)])),
    el("h2", {}, "Who is buying and selling"),
    ...peopleList(rows),
    ...(grouped ? [el("h2", {}, "Groups of trades"), groupNote(),
      el("p", {}, `${plural(grouped.traders, "member")} traded this stock since 2025.`), groupList(grouped.groups, shard.members)] : []),
    el("h2", {}, "Trades"),
    ...tradeList(rows, true),
    ...(contracts ? [contractSection(contracts)] : []));
  if (lobbying) await showLobbying(id);
}

function groupList(groups, members) {
  const list = (some) => el("ul", { class: "groups" }, ...some.map((g) => groupItem(g, members, false)));
  return groups.length <= PREVIEW_ROWS ? list(groups) : el("div", {}, list(groups.slice(0, PREVIEW_ROWS)),
    el("details", {}, el("summary", {}, `${groups.length - PREVIEW_ROWS} older`), list(groups.slice(PREVIEW_ROWS))));
}

function contractSection({ amount: total, updated, recipients }) {
  return el("section", { id: "contracts" }, el("h2", {}, "Federal contracts"),
    el("p", {}, `The government committed about ${bigMoney(total)} to this company in contracts over the 12 months before ${showDate(updated)}. This is shown for context and does not mean it is connected to any trade. `,
      el("a", { href: "about.html#contracts" }, "How this is counted")),
    el("ul", { class: "members" }, ...recipients.map((r) => el("li", {},
      el("a", { href: `https://www.usaspending.gov/recipient/${encodeURIComponent(r.id)}/latest`, target: "_blank", rel: "noopener" }, r.name),
      el("small", {}, `About ${bigMoney(r.amount)}`)))),
    el("p", { class: "muted" }, "Source: USAspending.gov."));
}

async function showLobbying(id) {
  const section = el("section", { id: "lobbying" }, el("h2", {}, "Lobbying"));
  app.append(section);
  let data;
  try {
    data = await load(`lobbying/${shardName(id)}.json`);
  } catch (error) {
    console.error(error);
    section.append(el("p", { class: "notice" }, "The lobbying reports could not be loaded. Please reload the page."));
    return;
  }
  const { quarters, issues, reports } = data.companies[id];
  const dollars = (n) => n === null ? "Under $5,000" : money(n);
  const table = (heads, rows) => el("table", {},
    el("thead", {}, el("tr", {}, ...heads.map((h) => el("th", { scope: "col" }, h)))),
    el("tbody", {}, ...rows.map((row) => el("tr", {}, ...row.map((value, i) =>
      el("td", { "data-label": heads[i] }, el("div", {}, value)))))));
  section.append(
    el("p", {}, "What this company reported spending to lobby the federal government. This is shown for context and does not mean it is connected to any trade. ",
      el("a", { href: "about.html#lobbying" }, "How this is counted")),
    table(["Quarter", "Amount", "Based on"], quarters.map((q) => [
      `${q.year} Q${q.quarter}`, dollars(q.amount),
      q.ownReport ? "The company’s own report" : `Fees reported by ${plural(q.reports, "outside report")}`])),
    el("h3", {}, "Issues listed"), el("p", {}, issues.join(", ") || "None"),
    el("details", {}, el("summary", {}, `All ${plural(reports.length, "report")}`),
      table(["Quarter", "Filed by", "For client", "Amount", "Report"], reports.map((r) => [
        `${r.year} Q${r.quarter}`, r.registrant, r.client, dollars(r.expenses ?? r.income),
        el("a", { href: `https://lda.gov/filings/public/filing/${encodeURIComponent(r.id)}/print/`,
          target: "_blank", rel: "noopener" }, "Official report")]))),
    el("p", { class: "muted" }, `Reports posted ${showDate(data.from)} to ${showDate(data.through)}, retrieved from LDA.gov on ${showDate(data.accessed)}. The Senate Office of Public Records cannot vouch for the data or analyses derived from these data after the data have been retrieved from LDA.gov.`));
}

const CHAMBERS = [["house", "House"], ["senate", "Senate"], ["joint", "Joint"]];

// Rounded for reading: $1.25 million.
const shortMoney = (n) => n >= 1e9 ? `$${+(n / 1e9).toPrecision(3)} billion` : n >= 1e6 ? `$${+(n / 1e6).toPrecision(3)} million`
  : money(+n.toPrecision(3));
function span({ low, high }) {
  const from = shortMoney(low - low % 10); // ranges start at $1,001, $15,001 and so on
  return high === null ? `more than ${from}` : `${from} to ${shortMoney(high)}`;
}
const percent = (share) => share >= 0.1 ? `${Math.round(share * 100)}%` : share >= 0.001 ? `${(share * 100).toFixed(1)}%` : "less than 0.1%";
const outside = (url, text) => el("a", { href: url, target: "_blank", rel: "noopener" }, text);
const BILL_PAGES = { HR: ["H.R.", "house-bill"], S: ["S.", "senate-bill"], HJRES: ["H.J.Res.", "house-joint-resolution"], SJRES: ["S.J.Res.", "senate-joint-resolution"] };

function notableReasons(t) {
  const { assets, notes, before } = t;
  const items = [];
  if (assets) {
    items.push([`Worth about ${percent(t.share)} of their reported assets, about ${shortMoney(round(assets.estimate))} at the end of ${assets.year} (`,
      outside(assets.url, "report"), ")", assets.unknown ? `. ${plural(assets.unknown, "more asset")} had no stated value, so the real share is smaller` : "",
      assets.later ? ". That report came out after this trade was filed" : ""]);
  } else items.push(["We could not read an annual report for this member, so we can’t compare this with their assets"]);
  if (t.amount >= 5 * t.usual) items.push([`About ${Math.round(t.amount / t.usual).toLocaleString("en-US")} times this member’s usual stock trade`]);
  if (t.handledBy.length) items.push([`Industry handled by a committee they sat on: ${t.handledBy.join(", ")}`]);
  if (t.group) items.push([`${t.group} members traded it the same way within two weeks`]);
  if (t.late) items.push([`Filed ${t.late} days after the trade. The limit is 45`]);
  if (t.uncommon) items.push(["Not in the big stock indexes"]);
  items.push([before.bought || before.sold ? `Earlier trades in this company since January 2025: ${before.bought} bought, ${before.sold} sold`
    : "No earlier trades in this company in our records, which start in January 2025"]);
  if (t.said.length) items.push([`The report says: ${t.said.slice(0, 2).map((text) => `“${text}”`).join(" and ")}${t.said.length > 2 ? ", and more like this" : ""}`]);
  for (const tie of notes.ties || []) items.push([el("strong", {}, "Known tie: "), `${tie.text} (`, outside(tie.url, tie.source), ")"]);
  return items;
}

function notableContext(t) {
  const { lobbying } = t.notes;
  const items = [[t.committees.length ? `Committees at the time: ${t.committees.join(", ")}` : "No committee seats recorded at the time"]];
  if (t.bills && t.bills.count) items.push([`Sponsored ${plural(t.bills.count, "bill")} on “${t.bills.topic}” within six months of the trade`]);
  for (const r of t.notes.related || []) items.push([`${r.text} (`, outside(r.url, r.source), ")"]);
  if (lobbying) {
    items.push(["The newest lobbying reports we checked for the company (",
      ...lobbying.reports.flatMap((r, i) => [i ? ", " : "", outside(r.url, `quarter ${r.quarter} of ${r.year}`)]), ") ",
      lobbying.named ? `name ${plural(lobbying.named, "bill")} from this Congress` : `name no bills by number. Their subjects: ${lobbying.issues.join(", ")}`,
      lobbying.bills.length ? el("ul", {}, ...lobbying.bills.map((b) => {
        const [label, path] = BILL_PAGES[b.type];
        return el("li", {}, outside(`https://www.congress.gov/bill/${b.congress}th-congress/${path}/${b.number}`, `${label} ${b.number}`), ` ${b.title}`,
          b.law ? " (became law)" : "", b.own ? ". Sponsored by this member" : "");
      }), lobbying.named > lobbying.bills.length ? el("li", {}, `and ${lobbying.named - lobbying.bills.length} more`) : "") : ""]);
  }
  return items;
}

function notableNext(t) {
  const items = t.next.map((s) => {
    const when = el("strong", {}, showDate(s.date));
    if (s.kind === "contract") return [when, `: ${shortMoney(s.amount)} federal contract to the company (`, outside(s.url, s.agency), `). It has won ${plural(s.total, "contract")} of $50 million or more since January 2025`];
    const verb = (s.sign > 0 ? "Bought" : "Sold") + (s.option ? " options" : s.exercised ? " by exercising options" : s.sign === t.sign ? " more" : s.sign > 0 ? " back" : "");
    return [when, s.to === s.date ? "" : ` to ${showDate(s.to)}`, `: ${verb}, ${span(s)} (`, outside(s.url, `filed ${showDate(s.filed)}`), ")"];
  });
  if (!items.length) items.push([t.watching ? "No later trade in this company reported so far, and no large federal contract to it. Still watching"
    : "No trade in this company reported in the next 180 days, and no large federal contract to it"]);
  return items;
}

function notableCard(t) {
  const list = (items) => el("ul", {}, ...items.map((parts) => el("li", {}, ...parts.filter((p) => p !== ""))));
  const by = t.owners.map((o) => ({ self: "the member", spouse: "their spouse", joint: "a joint account", dependent_child: "a dependent child" }[o] || "an unnamed owner"));
  const [type, style] = t.sign > 0 ? ["bought", "buy"] : ["sold", "sell"];
  return el("article", { class: "filing notable", id: t.id },
    el("h2", {}, el("a", { href: memberUrl(t.member) }, t.member.name), " ", el("span", { class: style }, type), " ", el("a", { href: companyUrl(t.company) }, t.name), ` (${t.ticker})`),
    el("p", { class: "meta" }, seat(t.member)),
    el("p", {}, el("strong", {}, span(t)), `, ${plural(t.trades, "trade")}, by ${by.join(" and ")}. Traded ${showDate(t.from)}${t.to === t.from ? "" : ` to ${showDate(t.to)}`}. `,
      outside(t.url, "Official filing"), `, ${showDate(t.filed)}.`),
    el("p", {}, el("strong", {}, "The company: "), t.notes.about),
    el("h3", {}, "Why it stands out"), list(notableReasons(t)),
    el("h3", {}, "What happened next"), list(notableNext(t)),
    el("h3", {}, "Committees and bills"), list(notableContext(t)));
}

async function notablePage() {
  const { trades } = await load("notable.json");
  const form = document.getElementById("filters");
  const tests = { "": () => true, committee: (t) => t.handledBy.length, tie: (t) => t.notes.ties, bought: (t) => t.sign > 0, sold: (t) => t.sign < 0 };
  const cards = new Map(trades.map((t) => [t, notableCard(t)]));
  const draw = () => {
    const words = plain(form.q.value), order = form.order.value;
    const shown = trades.filter((t) => tests[form.show.value](t) && plain(`${t.member.name} ${t.name} ${t.ticker}`).includes(words));
    if (order !== "filed") shown.sort((a, b) => (b[order] || 0) - (a[order] || 0));
    document.getElementById("count").textContent = plural(shown.length, "trade");
    app.replaceChildren(...shown.map((t) => cards.get(t)));
  };
  form.addEventListener("input", draw);
  form.addEventListener("submit", (event) => event.preventDefault());
  // Outline the trade that an alert or a link opened.
  const mark = () => cards.forEach((card) => card.classList.toggle("opened", `#${card.id}` === decodeURIComponent(location.hash)));
  addEventListener("hashchange", mark);
  mark();
  draw();
}

async function committeesPage() {
  const { committees, updated } = await load("committees/index.json");
  const short = (c) => c.name.replace(/^(House|Senate) (Committee on )?(the )?/, "");
  app.replaceChildren(el("p", { class: "muted" }, updatedText(updated).trim()), ...CHAMBERS.flatMap(([key, label]) => [
    el("h2", {}, label),
    el("ul", { class: "members" }, ...committees.filter((c) => c.chamber === key)
      .sort((a, b) => short(a).localeCompare(short(b))).map((c) => el("li", {},
        el("a", { href: committeeUrl(c) }, short(c)), el("small", {}, plural(c.members, "member")),
        c.industries && c.industries.length ? el("small", {}, `${plural(c.industryTrades, "trade")} in industries it handles`) : null))),
  ]));
}

const TOTAL_ORDERS = {
  trades: ["Most trades", (t) => t.trades],
  total: ["Largest dollar total", (t) => t.bought + t.sold],
  bought: ["Most bought", (t) => t.bought],
  sold: ["Most sold", (t) => t.sold],
};
const TRADE_ORDERS = {
  newest: ["Newest traded", (row) => row[0]],
  amount: ["Largest amount", (row) => row[3]],
};

// Trades on a committee page, which the reader can sort, limit to dates and list in several ways.
// rows: [day, member, sign, lowest, highest, company]. views: { label, orders, items(rows, limits), draw(item) }.
function sortedTrades(rows, views) {
  const options = (entries) => entries.map(([value, label]) => el("option", { value }, label));
  const show = el("select", {}, ...options(views.map((v, i) => [i, v.label])));
  const order = el("select");
  const count = el("p", { class: "muted", "aria-live": "polite" });
  const results = el("div");
  let shown = PREVIEW_MEMBERS;
  const range = dateRange(() => { shown = PREVIEW_MEMBERS; draw(); });
  const fillOrders = () => order.replaceChildren(...options(Object.entries(views[show.value].orders).map(([key, [label]]) => [key, label])));
  const draw = () => {
    const view = views[show.value];
    const score = view.orders[order.value][1];
    const items = view.items(rows, range.limits());
    items.sort((a, b) => score(b) - score(a)); // ties keep the order they came in
    count.textContent = view.count(items);
    results.replaceChildren(el("ul", { class: "members" }, ...items.slice(0, shown).map(view.draw)));
    if (items.length > shown) {
      const next = view.step || Infinity;
      results.append(el("button", { type: "button", class: "more", onclick: () => { shown += next; draw(); } },
        next < Infinity ? `Show more (${(items.length - shown).toLocaleString("en-US")} left)` : `Show all ${items.length}`));
    } else if (shown > PREVIEW_MEMBERS && items.length > PREVIEW_MEMBERS) {
      results.append(el("button", { type: "button", class: "more", onclick: () => { shown = PREVIEW_MEMBERS; draw(); count.scrollIntoView({ block: "center" }); } }, "Show fewer"));
    }
  };
  show.addEventListener("input", () => { shown = PREVIEW_MEMBERS; fillOrders(); draw(); });
  order.addEventListener("input", () => { shown = PREVIEW_MEMBERS; draw(); });
  fillOrders();
  draw();
  return [el("div", { class: "filters" }, views.length > 1 ? el("label", {}, "Show", show) : null,
    el("label", {}, "Order", order), ...range.fields), count, results];
}

// Adds up rows for each member (column 1) or company (column 5).
function totalsBy(rows, column, limits) {
  const groups = new Map();
  for (const row of rows) groups.set(row[column], [...(groups.get(row[column]) || []), row]);
  return new Map([...groups].map(([key, own]) => [key, activity(own, limits)]));
}

const moneyText = (t) => t.bought || t.sold
  ? `Bought: ${t.bought ? `about ${money(round(t.bought))}` : "none"}. Sold: ${t.sold ? `about ${money(round(t.sold))}` : "none"}.` : "";

// A section that can be folded away by its heading.
const foldable = (id, heading, ...content) => el("details", { class: "section", id, open: "" },
  el("summary", {}, el("h2", {}, heading)), ...content);

function committeeMembers(c, person) {
  const none = { trades: 0, bought: 0, sold: 0 };
  return foldable("members", `Members (${c.members.length})`,
    el("p", { class: "muted" }, updatedText(c.updated).trim()),
    ...sortedTrades(c.trades, [{
      label: "Members",
      orders: { ...TOTAL_ORDERS, rank: ["Committee rank", () => 0] },
      items: (rows, limits) => {
        const totals = totalsBy(rows, 1, limits);
        return c.members.map((m, i) => ({ ...none, ...totals.get(i), seat: m }));
      },
      count: (items) => `${items.filter((t) => t.trades).length} of ${plural(items.length, "member")} reported trades. Dollar totals are estimates and leave out options.`,
      draw: (t) => el("li", {}, person(t.seat),
        el("small", {}, [t.seat.title, t.seat.member && seat(t.seat.member), t.seat.member && statusText(t.seat.member)].filter(Boolean).join(". ")),
        el("small", {}, t.trades ? plural(t.trades, "trade") : "No trades found"),
        moneyText(t) ? el("small", {}, moneyText(t)) : null),
    }]));
}

function overlapSection(c, person) {
  const { industries, companies } = c.overlap;
  const rows = c.trades.filter((row) => row[5] >= 0);
  const stock = (i) => el("a", { href: companyUrl(companies[i].id) }, `${companies[i].name} (${companies[i].id})`);
  const totals = (column) => (some, limits) => [...totalsBy(some, column, limits)]
    .sort((a, b) => a[0] - b[0]).map(([key, t]) => ({ ...t, key })).filter((t) => t.trades);
  const companyCount = (n) => plural(n, "company").replace("companys", "companies");
  return foldable("overlap", "Trades in industries it handles",
    el("p", {}, `${industries.join("; ")}. Current members made ${plural(rows.length, "trade")} in ${companyCount(companies.length)} we list under ${industries.length > 1 ? "these industries" : "this industry"}.`),
    el("p", { class: "muted" }, "This is not evidence of wrongdoing. Members may trade these stocks, some trades are made by advisers or spouses, and some were made before the member joined. ",
      el("a", { href: "about.html#overlap" }, "How this is chosen")),
    ...(rows.length ? sortedTrades(rows, [
      { label: "By member", orders: TOTAL_ORDERS, items: totals(1), count: (items) => `${plural(items.length, "member")}. Dollar totals are estimates and leave out options.`,
        draw: (t) => el("li", {}, person(c.members[t.key]), el("small", {}, plural(t.trades, "trade")), moneyText(t) ? el("small", {}, moneyText(t)) : null) },
      { label: "By company", orders: { ...TOTAL_ORDERS, members: ["Most members", (t) => t.members] }, items: totals(5), count: (items) => `${companyCount(items.length)}. Dollar totals are estimates and leave out options.`,
        draw: (t) => el("li", {}, stock(t.key), el("small", {}, `${plural(t.trades, "trade")} by ${plural(t.members, "member")}`), moneyText(t) ? el("small", {}, moneyText(t)) : null) },
      { label: "Each trade", orders: TRADE_ORDERS, step: PAGE_SIZE, count: (items) => plural(items.length, "trade"),
        items: (some, limits) => some.filter((row) => within(dayText(row[0]), limits)),
        draw: ([day, member, sign, amountMin, amountMax, company]) => el("li", {}, stock(company),
          el("small", {}, { 1: "Bought", "-1": "Sold", 0: "Option or other trade" }[sign], `, ${amount({ amountMin, amountMax })}`),
          el("small", {}, person(c.members[member]), `, ${showDate(dayText(day))}`)) },
    ]) : []));
}
const dayText = (day) => String(day).replace(/(....)(..)(..)/, "$1-$2-$3");

async function committeePage() {
  const id = new URLSearchParams(location.search).get("id") || "";
  if (!/^[A-Z0-9]+$/.test(id)) throw new Error("bad committee id");
  const c = await load(`committees/${id}.json`);
  document.title = `${c.name} | KnowInfluence`;
  const person = (m) => m.member ? el("a", { href: memberUrl(m.member) }, m.member.name) : m.name;
  const known = new Map(c.members.map((m) => [m.id, m]));
  app.replaceChildren(
    el("h1", {}, c.name),
    c.jurisdiction ? el("p", { class: "intro" }, c.jurisdiction) : "",
    c.url?.startsWith("https://") ? el("p", {}, el("a", { href: c.url, target: "_blank", rel: "noopener" }, "Committee website")) : "",
    el("p", {}, ...[["#members", "Members"], c.overlap && ["#overlap", "Trades in industries it handles"],
      c.companies.length && ["#stocks", "Most-traded stocks"], c.subcommittees.length && ["#subcommittees", "Subcommittees"]].filter(Boolean)
      .flatMap(([href, text], i) => [i ? " · " : "On this page: ", el("a", { href }, text)])),
    committeeMembers(c, person),
    c.overlap ? overlapSection(c, person) : "",
    ...(c.companies.length ? [el("h2", { id: "stocks" }, "Stocks traded by the most members"),
      el("p", { class: "muted" }, "Trades reported since 2025 by the members listed above. Some were made before they joined it."),
      el("ul", { class: "members" }, ...c.companies.map((x) => el("li", {},
        el("a", { href: `company.html?id=${encodeURIComponent(x.id)}` }, `${x.name} (${x.id})`),
        el("small", {}, `${x.members} of ${plural(c.members.length, "member")}`))))] : []),
    ...(c.subcommittees.length ? [el("h2", { id: "subcommittees" }, "Subcommittees"), ...c.subcommittees.map((s) => el("details", {},
      el("summary", {}, `${s.name} (${s.members.length})`),
      el("p", {}, ...s.members.flatMap((m, i) => [i ? ", " : "", person(known.get(m.id) || m), m.title ? ` (${m.title})` : ""]))))] : []));
}

// Browsers that can install the site say so; others get the steps on the About page.
addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  const button = el("button", { type: "button", class: "more", onclick: async () => {
    button.remove(); // the browser allows one use per offer
    event.prompt();
  } }, "Install as an app");
  document.querySelector(".colophon .more")?.remove();
  document.querySelector(".colophon").prepend(button);
});
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(console.error);

const page = document.body.dataset.page;
document.querySelector(`nav a[href="${{ recent: "index", member: "members", company: "companies",
  committee: "committees" }[page] || page}.html"]`)
  ?.setAttribute("aria-current", "page");
const start = { recent: recentPage, members: membersPage, member: memberPage,
  companies: companiesPage, company: companyPage, notable: notablePage,
  committees: committeesPage, committee: committeePage }[page];
// The section a link points to does not exist until the page's data has loaded.
start?.().then(() => {
  if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
}).catch((error) => {
  console.error(error);
  app.replaceChildren(el("p", { class: "notice" }, error.offline ? "Could not connect. Check your internet connection, then reload the page." : {
    member: "This member’s filings could not be loaded. Check the link, or search on the Members page.",
    company: "No trades were found for this link. Try searching on the Companies page.",
    committee: "This committee could not be loaded. Choose one on the Committees page.",
  }[page] || "The filings could not be loaded. Please reload the page."));
});
