"use strict";

const $ = (id) => document.getElementById(id);
const number = new Intl.NumberFormat("en");
const modes = { compare: "Compare", generated: "Generated", selected: "Selected" };
const files = new Map();
let catalog;
let cases;
let current;
let loadedCase;
let renderVersion = 0;

function element(name, value, className) {
  const node = document.createElement(name);
  if (value !== undefined) node.textContent = value;
  if (className) node.className = className;
  return node;
}

function sumReplies(row) {
  return row.generated + row.selected;
}

async function fetchJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`Couldn't load ${path} (${response.status})`);
  return response.json();
}

function getCase(id) {
  if (!files.has(id)) {
    if (files.size >= 8) files.delete(files.keys().next().value);
    files.set(id, fetchJson(`data/cases/${id}.json`).catch((error) => {
      files.delete(id);
      throw error;
    }));
  }
  return files.get(id);
}

function route() {
  const values = new URLSearchParams(location.hash.slice(1));
  const requested = values.get("case");
  const scope = values.get("scope") === "original" ? "original" : "all";
  const condition = values.get("ablation");
  const model = values.get("model");
  const repeat = Number(values.get("repeat"));
  const mode = values.get("view");
  return {
    id: cases.has(requested) ? requested : catalog.cases[0].id,
    scope,
    condition: catalog.conditions.some((row) => row.key === condition && (scope === "all" || !row.additional))
      ? condition : "I1_A1",
    model: catalog.models.some((row) => row.key === model) ? model : catalog.models[0].key,
    repeat: catalog.repeats.includes(repeat) ? repeat : catalog.repeats[0],
    mode: Object.hasOwn(modes, mode) ? mode : "compare",
  };
}

function linkFor(state) {
  return "#" + new URLSearchParams({
    case: state.id, ablation: state.condition, model: state.model,
    repeat: state.repeat, view: state.mode, scope: state.scope,
  });
}

function navigate(change) {
  const next = { ...current, ...change };
  if (next.scope === "original" && next.condition === "SMILES_A1") next.condition = "I1_A1";
  if (linkFor(next) !== location.hash) location.hash = linkFor(next);
}

function renderCatalog() {
  const terms = $("search").value.toLowerCase().trim().split(/\s+/).filter(Boolean);
  const part = $("part").value;
  const filtered = catalog.cases.filter((row) => {
    if (part !== "all" && part !== row.part) return false;
    const searchable = [row.title, row.doi, row.id, row.target, row.reason].join(" ").toLowerCase();
    return terms.every((term) => searchable.includes(term));
  });
  const list = $("cases");
  list.replaceChildren();
  $("case-count").textContent = `${filtered.length} of ${catalog.cases.length}`;
  for (const row of filtered) {
    const item = element("li");
    const link = element("a", undefined, "case-link");
    link.dataset.case = row.id;
    link.href = linkFor({ ...current, id: row.id });
    const top = element("span", undefined, "case-line");
    top.append(element("span", row.id, "case-code"), element("span", row.part, "case-small"));
    link.append(top, element("span", row.title, "case-label"));
    link.addEventListener("click", (event) => {
      if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      navigate({ id: row.id });
      if (window.matchMedia("(max-width: 650px)").matches) $("detail").scrollIntoView({ block: "start" });
    });
    item.append(link);
    list.append(item);
  }
  if (filtered.length === 0) list.append(element("li", "No matching cases", "case-empty"));
  setActiveCase();
}

function setActiveCase() {
  for (const link of $("cases").querySelectorAll("a")) {
    link.href = linkFor({ ...current, id: link.dataset.case });
    if (link.dataset.case === current.id) link.setAttribute("aria-current", "true");
    else link.removeAttribute("aria-current");
  }
}

function makeButtons(parent, options, action, describe = () => {}) {
  for (const option of options) {
    const button = element("button");
    button.type = "button";
    button.dataset.key = option.key;
    button.textContent = option.name;
    button.addEventListener("click", () => action(option.key));
    describe(button, option);
    parent.append(button);
  }
}

function pressButtons(parent, value) {
  for (const button of parent.querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.key === String(value)));
  }
}

function initializeControls() {
  makeButtons($("conditions"), catalog.conditions, (condition) => navigate({ condition }), (button, row) => {
    button.className = "condition";
    button.dataset.additional = String(row.additional);
    const name = row.additional ? "SMILES + methods, no compound ID" : row.name;
    button.replaceChildren(element("code", row.key), element("span", name));
    button.title = row.description;
    button.setAttribute("aria-label", `${row.key}. ${row.description}`);
  });
  makeButtons($("repeats"), catalog.repeats.map((key) => ({ key, name: key })),
    (repeat) => navigate({ repeat }));
  makeButtons($("modes"), Object.entries(modes).map(([key, name]) => ({ key, name })),
    (mode) => navigate({ mode }));
  for (const model of catalog.models) $("model").add(new Option(model.name, model.key));
  $("model").addEventListener("change", () => navigate({ model: $("model").value }));
  $("scope").addEventListener("change", () => navigate({ scope: $("scope").value }));
  $("search").addEventListener("input", renderCatalog);
  $("part").addEventListener("change", renderCatalog);
}

function updateControls() {
  $("model").value = current.model;
  $("scope").value = current.scope;
  $("conditions").dataset.scope = current.scope;
  for (const button of $("conditions").querySelectorAll("button[data-additional='true']")) {
    button.hidden = current.scope === "original";
  }
  pressButtons($("conditions"), current.condition);
  pressButtons($("repeats"), current.repeat);
  pressButtons($("modes"), current.mode);
  const counts = current.scope === "original" ? catalog.counts.original : {
    generated: catalog.counts.original.generated + catalog.counts.additional.generated,
    selected: catalog.counts.original.selected + catalog.counts.additional.selected,
  };
  $("metric-replies").textContent = number.format(sumReplies(counts));
}

function textPanel(text, label, copyLabel) {
  const box = element("div");
  const top = element("div", undefined, "output-heading");
  const copy = element("button", "Copy", "small-button");
  copy.type = "button";
  copy.setAttribute("aria-label", copyLabel);
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(text);
      copy.textContent = "Copied";
      $("action-status").textContent = `${label} copied.`;
      setTimeout(() => { copy.textContent = "Copy"; }, 1500);
    } catch {
      $("action-status").textContent = "Clipboard unavailable. Select the text or download the run.";
    }
  });
  top.append(element("b", label), copy);
  const pre = element("pre", text);
  pre.tabIndex = 0;
  pre.setAttribute("aria-label", label);
  box.append(top, pre);
  return box;
}

function downloadButton(id, mode, prompt, reply) {
  const button = element("button", "Download run", "small-button");
  button.type = "button";
  button.addEventListener("click", () => {
    const model = catalog.models.find((row) => row.key === current.model);
    const payload = {
      case_id: id, ablation: current.condition, mode, repetition: current.repeat,
      model: model.id, request_id: prompt.requestId, messages_sha256: prompt.messagesSha256,
      messages: prompt.messages, response_text: reply.text, runner_status: reply.status,
      judgment: reply.judgment,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2) + "\n"], { type: "application/json" });
    const anchor = element("a");
    anchor.href = URL.createObjectURL(blob);
    anchor.download = `${id}-${current.condition}-${current.model}-R${current.repeat}-${mode}.json`;
    anchor.click();
    const url = anchor.href;
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  });
  return button;
}

function hitTable(scores, scheduled) {
  const table = element("table", undefined, "hit-table");
  table.setAttribute("aria-label", scheduled ? "Model and ablation hit rates" : "Response correctness");
  const header = table.createTHead().insertRow();
  for (const label of ["Correctness", "Hit@1", "Hit@3", "Hit@5"]) {
    const cell = element("th", label);
    cell.scope = "col";
    header.append(cell);
  }
  const body = table.createTBody();
  for (const [key, label] of [["semantic", "Semantic"], ["exact", "Exact reference"]]) {
    if (!scores[key]) continue;
    const row = body.insertRow();
    const name = element("th", label);
    name.scope = "row";
    row.append(name);
    for (const value of scores[key]) {
      const cell = row.insertCell();
      if (scheduled) {
        cell.textContent = `${(100 * value / scheduled).toFixed(1)}%`;
        cell.title = `${value} of ${scheduled} scheduled responses`;
      } else {
        cell.textContent = value ? "Hit" : "Miss";
        cell.className = value ? "hit" : "miss";
      }
    }
  }
  return table;
}

function correctness(mode, judgment) {
  const box = element("div", undefined, "judgment");
  if (judgment.status === "judged") box.append(hitTable(judgment));
  else box.append(element("p", judgment.status === "missing" ? "Missing reply · unscored" : "Unjudged", "reply-note"));
  const score = catalog.judgmentScores?.[mode]?.[current.model]?.[current.condition];
  if (score?.judged) {
    const summary = element("details", undefined, "model-scores");
    const label = `${score.scheduled} scheduled${score.judged === score.scheduled ? "" : `, ${score.judged} judged`}`;
    summary.append(element("summary", `Model × ablation (${label})`), hitTable(score, score.scheduled));
    box.append(summary);
  }
  return box;
}

function judgedRanks(ranks, selected) {
  const list = element("ol", undefined, "ranked");
  list.setAttribute("aria-label", "Ranked reasons and semantic judgments");
  const labels = { specific: "Specific match", related: "Related", no_match: "No match" };
  for (const rank of ranks) {
    const item = element("li");
    item.value = rank.rank;
    if (selected) item.append(element("code", rank.id), document.createTextNode(" "));
    item.append(document.createTextNode(rank.text + " "));
    const label = element("span", labels[rank.decision], `rank-label ${rank.decision}`);
    label.title = rank.rationale;
    item.append(label);
    if (rank.duplicate) item.append(element("span", "Repeated wording", "duplicate-label"));
    list.append(item);
  }
  return list;
}

function transcript(mode, run, openPrompt) {
  const selected = mode === "selected";
  const reply = run.replies[mode][current.model][current.repeat - 1];
  const prompt = selected ? run.selected[current.repeat - 1] : run.generated;
  const article = element("article", undefined, "transcript");
  article.dataset.mode = mode;
  const top = element("header", undefined, "transcript-top");
  top.append(element("h4", selected ? "Selected reasons" : "Generated reasons"));
  const body = element("div", undefined, "transcript-body");
  const details = element("details", undefined, "prompt");
  details.open = openPrompt;
  details.append(element("summary", reply.status === "not_attempted" ? "Scheduled prompt" : "Prompt"));
  for (const message of prompt.messages) {
    const label = message.role === "system" ? "System message" : "User message";
    details.append(textPanel(message.content, label, `Copy ${mode} ${message.role} message`));
  }
  body.append(details);

  const answer = catalog.selectionAnswers?.[current.id];
  if (selected && answer) {
    const box = element("div", undefined, "correct-answer");
    box.append(element("strong", "Exact-reference answer"), document.createTextNode(" "),
      element("code", answer.ids[current.repeat - 1].join(", ")),
      document.createTextNode(` · ${answer.reason}`));
    body.append(box);
  }
  const judgment = reply.judgment;
  if (judgment) body.append(correctness(mode, judgment));
  if (judgment?.status === "judged" && selected) {
    body.append(judgedRanks(judgment.ranks, true));
  } else if (judgment?.status === "judged") {
    const ranked = element("details", undefined, "rank-judgments");
    ranked.append(element("summary", "Rank judgments"), judgedRanks(judgment.ranks, false));
    body.append(ranked);
  } else if (reply.choices) {
    const choices = element("ol", undefined, "ranked");
    choices.setAttribute("aria-label", "Ranked candidate choices");
    for (const [id, wording] of reply.choices) {
      const item = element("li");
      item.append(element("code", id), document.createTextNode(` ${wording}`));
      choices.append(item);
    }
    body.append(choices);
  }
  if (reply.text === null || !reply.text.trim()) {
    const note = reply.status === "not_attempted" ? "No reply saved (not attempted)."
      : reply.text === null ? "No reply saved." : "Empty reply.";
    body.append(element("p", note, "missing"));
  }
  if (reply.text !== null) body.append(textPanel(reply.text, "Verbatim reply", `Copy ${mode} reply`));
  if (reply.text !== null && reply.status !== "valid") {
    const status = reply.status.replaceAll("_", " ");
    body.append(element("p", `Runner status: ${status}${judgment?.status === "judged" ? " · judged" : ""}`, "reply-note"));
  }
  body.append(downloadButton(current.id, mode, prompt, reply));
  article.append(top, body);
  return article;
}

function renderRun() {
  const contents = loadedCase.conditions[current.condition];
  const keepOpen = new Set([...$("transcripts").querySelectorAll(".transcript:has(.prompt[open])")]
    .map((node) => node.dataset.mode));
  const requested = current.mode === "compare" ? ["generated", "selected"] : [current.mode];
  const model = catalog.models.find((row) => row.key === current.model);
  const counts = requested.map((mode) => {
    const replies = contents.replies[mode][current.model];
    const saved = replies.filter((reply) => reply.text && reply.text.trim()).length;
    return `${modes[mode]} ${saved}/${replies.length} saved`;
  });
  $("run-summary").textContent = [model.id, ...counts].join(" · ");
  $("action-status").textContent = "";
  $("transcripts").replaceChildren(...requested.map((mode) => transcript(mode, contents, keepOpen.has(mode))));
}

function renderCase() {
  const row = loadedCase.case;
  $("case-id").textContent = row.id;
  $("case-part").textContent = row.part;
  $("case-target").textContent = row.target;
  $("paper-title").textContent = row.title;
  $("doi").textContent = row.doi;
  $("doi").href = "https://doi.org/" + row.doi.split("/").map(encodeURIComponent).join("/");
  $("reference").textContent = row.reason;
  $("case-error").hidden = true;
  $("case-content").hidden = false;
}

async function renderRoute() {
  const version = ++renderVersion;
  current = route();
  setActiveCase();
  updateControls();
  const id = current.id;
  if (loadedCase?.case.id === id) {
    renderCase();
    renderRun();
    return;
  }
  $("case-content").hidden = true;
  $("case-error").hidden = false;
  $("case-error").textContent = `Loading ${id}…`;
  try {
    const data = await getCase(id);
    if (version !== renderVersion) return;
    loadedCase = data;
    $("transcripts").replaceChildren();
    renderCase();
    renderRun();
  } catch (error) {
    if (version !== renderVersion) return;
    $("case-error").textContent = error.message;
    const retry = element("button", "Retry", "small-button");
    retry.type = "button";
    retry.addEventListener("click", renderRoute);
    $("case-error").append(" ", retry);
  }
}

function renderCoverage() {
  const table = element("table", undefined, "coverage-table");
  const heading = table.createTHead().insertRow();
  for (const title of ["Ablations", "Generated saved", "Selected saved"]) {
    const cell = element("th", title);
    cell.scope = "col";
    heading.append(cell);
  }
  const body = table.createTBody();
  for (const [label, scope, count] of [["Original six", "original", 6], ["SMILES_A1", "additional", 1]]) {
    const row = body.insertRow();
    const cell = element("th", label);
    cell.scope = "row";
    row.append(cell);
    const scheduled = number.format(catalog.cases.length * catalog.models.length * catalog.repeats.length * count);
    for (const value of Object.values(catalog.counts[scope])) {
      row.insertCell().textContent = `${number.format(value)} / ${scheduled}`;
    }
  }
  $("coverage").append(table);
}

for (const anchor of document.querySelectorAll("[data-jump]")) {
  anchor.addEventListener("click", (event) => {
    event.preventDefault();
    const target = $(anchor.hash.slice(1));
    if (target instanceof HTMLDetailsElement) target.open = true;
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "start" });
  });
}

async function initialize() {
  try {
    catalog = await fetchJson("data/catalog.json");
    cases = new Map(catalog.cases.map((row) => [row.id, row]));
    current = route();
    $("metric-cases").textContent = number.format(catalog.cases.length);
    $("metric-papers").textContent = number.format(catalog.papers);
    $("metric-models").textContent = number.format(catalog.models.length);
    initializeControls();
    renderCoverage();
    renderCatalog();
    window.addEventListener("hashchange", renderRoute);
    await renderRoute();
  } catch (error) {
    $("case-error").textContent = location.protocol === "file:"
      ? "Open this folder through a static web server to load the benchmark data."
      : `The benchmark index could not be loaded. ${error.message}`;
  }
}

initialize();
