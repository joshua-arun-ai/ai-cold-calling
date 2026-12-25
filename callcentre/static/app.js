// Screens for the call centre. Text from leads and calls always goes in as text, never as HTML.

const $ = (id) => document.getElementById(id);
const page = $("page");
let setup, business, poll;

function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key in node && key !== "list" && typeof value !== "string") node[key] = value;
    else if (key === "value") node.value = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...kept(children));
  return node;
}
// Lets a list of children hold "condition && element" entries.
const kept = (children) => children.flat(3).filter((c) => c != null && c !== false);
const show = (node, ...children) => node.replaceChildren(...kept(children));

async function api(path, method = "GET", body) {
  const response = await fetch(`/api${path}`, {
    method, headers: body ? { "Content-Type": "application/json" } : {}, body: body && JSON.stringify(body),
  }).catch(() => { throw new Error("The app is not answering. Is it still running?"); });
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(data.detail) ? data.detail.map((d) => `${d.loc?.at(-1)}: ${d.msg}`).join(". ") : data.detail;
    throw Object.assign(new Error(detail || "Something went wrong"), { problems: data.problems });
  }
  return data;
}

let toastTimer;
function toast(message) {
  $("toast").textContent = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("toast").textContent = ""; }, 5000);
}
// Wrap a click or submit so a failure is always shown.
const act = (fn) => async (event) => {
  event?.preventDefault?.();
  const button = event?.submitter ?? event?.currentTarget;
  if (button?.tagName === "BUTTON") button.disabled = true;
  try { await fn(event); } catch (e) { toast(e.problems ? `${e.message}: ${e.problems[0]}` : e.message); }
  if (button?.tagName === "BUTTON") button.disabled = false;
};
const field = (label, input, hint) => h("label", {}, label, hint && h("span", { class: "soft small" }, ` ${hint}`), input);
const options = (pairs, chosen) => pairs.map(([v, text]) => h("option", { value: String(v), selected: String(v) === String(chosen) }, text));
const when = (iso) => iso ? new Date(iso).toLocaleString("en-GB", { timeZone: "Europe/London", dateStyle: "medium", timeStyle: "short" }) : "";
const plural = (n, one, many = `${one}s`) => `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;
const who = (details) => details.name || [details.first_name, details.last_name].filter(Boolean).join(" ") || details.company || "";
const lineTag = (line) => line === "vapi" ? h("span", { class: "tag real" }, "Real calls") : h("span", { class: "tag" }, "Practice");
const table = (heads, rows) => h("div", { class: "scroll" }, h("table", {},
  h("thead", {}, h("tr", {}, heads.map((t) => h("th", {}, t)))), h("tbody", {}, rows)));

// --- Frame -------------------------------------------------------------------

const SCREENS = [["campaigns", "Campaigns"], ["flows", "Call flows"], ["follow-ups", "Follow-ups"], ["permission", "Who we can call"]];

function drawRail(current) {
  show($("rail"), 
    h("strong", {}, "AI call centre"),
    setup.businesses.length > 0 && h("label", { for: "business" }, "Business"),
    setup.businesses.length > 0 && h("select", { id: "business", "aria-label": "Business", onchange: (e) => {
      if (e.target.value === "new") { location.hash = "#/business"; return; }
      chooseBusiness(Number(e.target.value)); location.hash = "#/campaigns"; route();
    } }, options([...setup.businesses.map((b) => [b.id, b.name]), ["new", "Add a business…"]], business?.id)),
    ...(business ? SCREENS.map(([id, name]) => h("a", { href: `#/${id}`, "aria-current": id === current ? "page" : null }, name)) : []),
    h("div", { class: "foot" }, setup.real_calls_need.length ? "Real calls are off. Practice calls never touch a phone." : "Real calls are set up."),
  );
}

function chooseBusiness(id) {
  business = setup.businesses.find((b) => b.id === id) ?? setup.businesses[0];
  if (business) localStorage.setItem("business", business.id);
}

async function route() {
  clearInterval(poll);
  $("drawer").hidden = true;
  const [screen, id] = location.hash.replace(/^#\//, "").split("/");
  if (!business || screen === "business") { drawRail(); return drawWelcome(); }
  const [name, draw] = { flows: ["flows", id ? drawEditor : drawFlows], "follow-ups": ["follow-ups", drawFollowUps],
    permission: ["permission", drawPermission], new: ["campaigns", drawNewCampaign] }[screen] ?? ["campaigns", id ? drawCampaign : drawCampaigns];
  drawRail(name);
  try { await draw(id); } catch (e) { show(page, h("div", { class: "note bad" }, e.message)); }
  page.focus({ preventScroll: true });
}

function drawWelcome() {
  const name = h("input", { required: true, maxlength: "100", placeholder: "Northgate Heating" });
  show(page, 
    h("div", { class: "head" }, h("h1", {}, setup.businesses.length ? "Add a business" : "Who are the calls for?")),
    h("section", {},
      h("p", {}, "Each business has its own call flows, campaigns and record of who agreed to be called. The do-not-call list is shared by all of them."),
      h("form", { onsubmit: act(async () => {
        const { id } = await api("/businesses", "POST", { name: name.value });
        setup = await api("/setup"); chooseBusiness(id); location.hash = "#/flows";
      }) }, field("Business name", name), h("div", {}, h("button", { class: "main" }, "Add business")))));
}

// --- Campaigns ---------------------------------------------------------------

async function drawCampaigns() {
  const rows = await api(`/businesses/${business.id}/campaigns`);
  show(page, 
    h("div", { class: "head" }, h("h1", {}, "Campaigns"), h("a", { class: "button", href: "#/new" }, "New campaign")),
    h("section", {}, rows.length ? table(["Campaign", "Line", "Status", "Leads", "Still to call", "Booked"], rows.map((r) => {
      const total = Object.values(r.counts).reduce((a, b) => a + b, 0);
      return h("tr", {}, h("td", {}, h("a", { href: `#/campaigns/${r.id}` }, r.name), r.pause_reason && h("div", { class: "small soft" }, r.pause_reason)),
        h("td", {}, lineTag(r.line)), h("td", {}, h("span", { class: `tag ${r.status}` }, r.status)),
        h("td", {}, total), h("td", {}, (r.counts.waiting ?? 0) + (r.counts.calling ?? 0)), h("td", {}, r.booked));
    })) : h("p", {}, "No campaigns yet. Write a call flow first, then start a practice campaign with the sample leads to see how it runs.")));
}

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

async function drawNewCampaign() {
  const flows = await api(`/businesses/${business.id}/flows`);
  if (!flows.length) {
    show(page, h("div", { class: "head" }, h("h1", {}, "New campaign")),
      h("section", {}, h("p", {}, "A campaign needs a call flow to follow."), h("a", { class: "button", href: "#/flows" }, "Go to call flows")));
    return;
  }
  const d = setup.default_settings;
  const name = h("input", { required: true, maxlength: "100", placeholder: "January boiler quotes" });
  const line = h("select", {}, options([["practice", "Practice: made-up people, no phone"], ["vapi", "Real calls through Vapi"]], "practice"));
  const leads = h("textarea", { required: true, rows: "7", placeholder: "phone,first_name,consent\n07700 900123,Sam,Ticked the AI calls box on 1 Dec 2026" });
  const file = h("input", { type: "file", accept: ".csv,text/csv,text/plain", onchange: act(async () => { if (file.files[0]) leads.value = await file.files[0].text(); }) });
  const number = (key, max) => h("input", { type: "number", min: "1", max: String(max), value: String(d[key]), required: true });
  const nums = { at_once: number("at_once", 10), per_minute: number("per_minute", 30), per_day: number("per_day", 2000), max_attempts: number("max_attempts", 5) };
  const start = h("input", { type: "time", value: d.start, min: "08:00", max: "21:00", required: true });
  const end = h("input", { type: "time", value: d.end, min: "08:00", max: "21:00", required: true });
  const days = DAYS.map((_, i) => h("input", { type: "checkbox", checked: d.days.includes(i) }));

  const versions = h("div", {});
  const addVersion = () => {
    if (versions.children.length >= 5) return;
    versions.append(h("div", { class: "row" },
      field("Flow", h("select", {}, options(flows.map((f) => [f.id, f.name])))),
      field("Share of leads (%)", h("input", { type: "number", min: "1", max: "100", value: "50", required: true })),
      h("button", { type: "button", class: "plain", onclick: (e) => { e.target.parentNode.remove(); showShares(); } }, "Remove")));
    showShares();
  };
  const showShares = () => [...versions.children].forEach((row) => {
    for (const el of [row.children[1], row.children[2]]) el.hidden = versions.children.length === 1;
  });
  addVersion();

  show(page, h("div", { class: "head" }, h("h1", {}, "New campaign")),
    h("form", { onsubmit: act(async () => {
      const made = await api("/campaigns", "POST", {
        business_id: business.id, name: name.value, line: line.value, leads: leads.value,
        versions: [...versions.children].map((row) => ({ flow_id: Number(row.querySelector("select").value), share: Number(row.querySelector("input").value) })),
        settings: { days: days.flatMap((box, i) => box.checked ? [i] : []), start: start.value, end: end.value,
          ...Object.fromEntries(Object.entries(nums).map(([k, el]) => [k, Number(el.value)])) },
      });
      skippedRows = { id: made.id, problems: made.problems, count: made.problem_count };
      location.hash = `#/campaigns/${made.id}`;
    }) },
      h("section", {}, h("div", { class: "row" }, field("Campaign name", name), field("Line", line))),
      h("section", {}, h("h2", {}, "What to say"), versions, h("p", {}),
        h("button", { type: "button", onclick: addVersion }, "Add a second version to compare")),
      h("section", {}, h("h2", {}, "Leads"),
        h("p", {}, "A CSV with a phone column. Other columns fill in {{names}} in the flow. Put where and when each person agreed to AI calls in a consent column. Anyone without it is kept but not called."),
        h("div", { class: "row" }, field("Choose a file", file), h("button", { type: "button", onclick: () => { leads.value = setup.sample_leads; } }, "Use sample leads")),
        h("p", {}), field("Or paste it here", leads)),
      h("section", {}, h("h2", {}, "When and how fast"),
        h("p", {}, "UK time, never before 8am or after 9pm. Practice calls ignore the clock and shrink the wait between tries to a few seconds."),
        h("div", { class: "days" }, DAYS.map((t, i) => h("label", {}, days[i], t))), h("p", {}),
        h("div", { class: "row" }, field("From", start), field("Until", end), field("Calls at once", nums.at_once),
          field("New calls a minute", nums.per_minute), field("Calls a day", nums.per_day), field("Tries per person", nums.max_attempts))),
      h("div", {}, h("button", { class: "main" }, "Create campaign"), h("span", { class: "soft" }, "  Nothing is called until you press start."))));
}
let skippedRows;

const KEY = [["waiting", "Waiting"], ["calling", "On a call"], ["booked", "Booked"], ["callback", "Wants a call back"], ["spoke", "Spoke, no booking"],
  ["opted_out", "Do not call"], ["exhausted", "Could not reach"], ["blocked", "Not allowed to call"], ["check", "Needs checking"]];
function lamp(c) {
  if (c.state === "do_not_call") return "opted_out";
  if (c.state !== "done") return c.state;
  return ["booked", "callback"].includes(c.result) ? c.result : "spoke";
}

async function drawCampaign(id) {
  let shown = "";
  const refresh = async () => {
    const data = await api(`/campaigns/${id}`);
    const fresh = JSON.stringify(data);
    if (fresh === shown) return;
    shown = fresh;
    const open = page.querySelector("details")?.open;
    const focus = document.activeElement?.dataset?.key;
    show(page, campaignView(id, data, refresh));
    if (open) page.querySelector("details").open = true;
    if (focus) page.querySelector(`[data-key="${focus}"]`)?.focus();
  };
  await refresh();
  poll = setInterval(() => refresh().catch((e) => toast(e.message)), 1500);
}

function campaignView(id, { campaign, counts, contacts, outcomes, versions, before, problems, log }, refresh) {
  const real = campaign.line === "vapi";
  // A finished campaign can carry on if someone who was not allowed to be called now is.
  const canStart = ["draft", "paused"].includes(campaign.status) || campaign.status === "finished" && before.to_call > 0;
  const start = act(async () => {
    if (real && !(await confirmReal(before))) return;
    await api(`/campaigns/${id}/start`, "POST", { real_calls: real }); await refresh();
  });
  const skipped = skippedRows?.id === Number(id) && skippedRows.count ? skippedRows : null;
  const key = KEY.filter(([k]) => contacts.some((c) => lamp(c) === k));
  return [
    h("div", { class: "head" }, h("h1", {}, campaign.name), lineTag(campaign.line), h("span", { class: `tag ${campaign.status}` }, campaign.status),
      canStart && h("button", { class: "main", "data-key": "go", disabled: problems.length > 0 || before.to_call === 0 && !counts.waiting, onclick: start },
        campaign.status === "draft" ? (real ? "Start real calls" : "Start practice") : "Carry on"),
      campaign.status === "running" && h("button", { class: "stop", "data-key": "go", onclick: act(async () => { await api(`/campaigns/${id}/pause`, "POST"); await refresh(); }) }, "Pause"),
      h("a", { class: "button", href: `/api/campaigns/${id}/export.csv` }, "Export CSV")),
    campaign.pause_reason && h("div", { class: "note" }, `Paused: ${campaign.pause_reason}.`),
    problems.length > 0 && canStart && h("div", { class: "note bad" }, "Before real calls can start:", h("ul", {}, problems.map((p) => h("li", {}, p)))),
    skipped && h("div", { class: "note" }, `${plural(skipped.count, "row")} in the lead list could not be used:`,
      h("ul", {}, skipped.problems.slice(0, 10).map((p) => h("li", {}, `Row ${p.row}: ${p.problem}`)))),
    canStart && h("section", {}, h("h2", {}, "Before you start"),
      h("p", {}, `${plural(before.to_call, "person", "people")} will be called. ${before.no_consent} will not, because there is no record they agreed to AI calls. ${before.do_not_call} will not, because they are on the do-not-call list.`),
      real && h("p", {}, `If every call lasts ${before.minutes_per_call} minutes, one call each costs about $${before.cost_usd.toFixed(2)}.`)),
    h("section", {}, h("h2", {}, "Call board"),
      h("div", { class: "board" }, contacts.map((c) => h("button", {
        class: `lamp ${lamp(c)}`, "data-key": `c${c.id}`, title: `${who(c.details) || c.number}: ${c.last || c.reason || c.state}`,
        "aria-label": `${who(c.details) || c.number}: ${c.last || c.reason || c.state}`, onclick: act(() => openCall(c, refresh)) }))),
      h("div", { class: "key" }, key.map(([k, text]) => h("span", {}, h("i", { class: `lamp ${k}` }), `${text} ${contacts.filter((c) => lamp(c) === k).length}`)))),
    outcomes.length > 0 && h("section", {}, h("h2", {}, "How calls ended"),
      table(["Ending", "Calls"], outcomes.map((o) => h("tr", {}, h("td", {}, o.label), h("td", {}, o.count))))),
    versions.length > 1 && h("section", {}, h("h2", {}, "Which version works better"),
      table(["Flow", "Share", "People called", "Picked up", "Booked", "Booked, of those who picked up", "Do not call"], versions.map((v) => h("tr", {},
        h("td", {}, v.name), h("td", {}, `${v.share}`), h("td", {}, v.people), h("td", {}, v.answered), h("td", {}, v.booked),
        h("td", {}, v.booked_rate == null ? "" : `${v.booked_rate}%`), h("td", {}, v.opted_out)))),
      h("p", { class: "small soft" }, "A few dozen conversations per version is too few to trust a small difference.")),
    h("section", {}, h("h2", {}, "People"), table(["Name", "Number", "Tries", "Last call", "Status"], contacts.slice(0, 300).map((c) => h("tr", {},
      h("td", {}, c.attempt_id ? h("button", { class: "plain", "data-key": `p${c.id}`, onclick: act(() => openCall(c, refresh)) }, who(c.details) || "Open call") : who(c.details)),
      h("td", {}, c.number), h("td", {}, c.attempts), h("td", {}, c.last),
      h("td", {}, (KEY.find(([k]) => k === lamp(c)) ?? [])[1], ["blocked", "check"].includes(c.state) && h("div", { class: "small soft" }, c.reason),
        c.state === "waiting" && c.attempts > 0 && campaign.status === "running" && real && h("div", { class: "small soft" }, `Next try ${when(c.next_at)}`))))),
      contacts.length > 300 && h("p", { class: "soft" }, "Showing the first 300. Export the CSV for everyone.")),
    h("details", {}, h("summary", {}, "History"), h("ul", {}, log.map((l) => h("li", {}, `${when(l.at)}: ${l.message}`)))),
  ];
}

function confirmReal(before) {
  return new Promise((resolve) => {
    const box = h("dialog", { onclose: () => { resolve(box.returnValue === "yes"); box.remove(); } },
      h("form", { method: "dialog" }, h("h2", {}, `Call ${plural(before.to_call, "real person", "real people")}?`),
        h("p", {}, "Phones will ring. Check that each of them agreed to AI marketing calls from this business, not just to marketing."),
        h("div", { class: "row" }, h("button", { value: "no", autofocus: true }, "Not yet"), h("button", { class: "main", value: "yes" }, "Start real calls"))));
    document.body.append(box); box.showModal();
  });
}

const talk = (turns) => h("div", { class: "talk" }, turns.map((t) => h("p", { class: t.role === "assistant" ? "ai" : "them" }, t.text)));

async function openCall(contact, refresh) {
  const box = $("drawer");
  const back = document.activeElement?.dataset?.key;
  const close = h("button", { onclick: () => { box.hidden = true; page.querySelector(`[data-key="${back}"]`)?.focus(); } }, "Close");
  const top = h("div", { class: "head" }, h("h2", {}, who(contact.details) || contact.number), close);
  if (!contact.attempt_id) {
    show(box, top, h("p", {}, contact.reason || "Not called yet."));
  } else {
    const a = await api(`/attempts/${contact.attempt_id}`);
    const facts = [["Ended", a.label], ["When", when(a.started_at)], ["They said", a.when_text], ["Summary", a.summary], ["Reason", a.ended_reason], ["Cost", a.cost_usd != null && `$${a.cost_usd.toFixed(2)}`]];
    const link = /^https:\/\//.test(a.recording_url ?? "") && h("p", {}, h("a", { href: a.recording_url, target: "_blank", rel: "noreferrer" }, "Listen to the recording"));
    const settle = (rang) => act(async () => { await api(`/attempts/${a.id}/resolve`, "POST", { rang }); box.hidden = true; await refresh(); });
    show(box, top,
      ...(a.status === "unconfirmed" ? [h("div", { class: "note" }, "We asked for this call but never heard if it rang. Look for it in your Vapi call log, then say what you found."),
        h("div", { class: "row" }, h("button", { onclick: settle(true) }, "It rang"), h("button", { onclick: settle(false) }, "It never rang"))] : []),
      h("dl", {}, facts.filter(([, v]) => v).map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])), ...(link ? [link] : []), talk(a.transcript));
  }
  box.hidden = false; close.focus();
}
addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("drawer").hidden) $("drawer").querySelector("button").click(); });

// --- Call flows --------------------------------------------------------------

async function drawFlows() {
  const flows = await api(`/businesses/${business.id}/flows`);
  show(page, h("div", { class: "head" }, h("h1", {}, "Call flows")),
    flows.length > 0 && h("section", {}, table(["Flow", "Goal", "Last changed"], flows.map((f) => h("tr", {},
      h("td", {}, h("a", { href: `#/flows/${f.id}` }, f.name)), h("td", {}, f.spec.goal), h("td", {}, when(f.updated_at)))))),
    h("section", {}, h("h2", {}, flows.length ? "Add another" : "Start from one of these"),
      h("p", {}, "Each is a full conversation you can edit. The caller always says it is an AI, and stops as soon as someone asks not to be called."),
      table(["Example", "What it does", ""], setup.starters.map((s) => h("tr", {}, h("td", {}, s.name), h("td", {}, s.goal),
        h("td", {}, h("button", { onclick: act(async () => {
          const { id } = await api(`/businesses/${business.id}/flows`, "POST", { spec: s }); location.hash = `#/flows/${id}`;
        }) }, "Use this")))))));
}

async function drawEditor(id) {
  const row = (await api(`/businesses/${business.id}/flows`)).find((f) => f.id === Number(id));
  if (!row) throw new Error("That flow belongs to another business or was removed.");
  const spec = row.spec;
  let picked = spec.start, chat = { step: null, history: [], ended: false }, dirty = false, checkTimer, variables = [];
  const values = {};
  const map = h("section"), form = h("section"), chatBox = h("section"), notes = h("div");
  const save = h("button", { class: "main", onclick: act(async () => {
    await api(`/flows/${id}`, "PUT", { spec }); dirty = false; save.textContent = "Saved"; toast("Flow saved. Campaigns already created keep the old version.");
  }) }, "Save flow");

  const check = async () => {
    try { variables = (await api("/flows/check", "POST", { spec })).variables; show(notes); save.disabled = false; }
    catch (e) {
      show(notes, h("div", { class: "note bad" }, "Fix these before saving:", h("ul", {}, (e.problems ?? [e.message]).map((p) => h("li", {}, p)))));
      save.disabled = true;
    }
  };
  const changed = (redrawMap = true) => {
    dirty = true; save.textContent = "Save flow"; if (redrawMap) drawMap();
    clearTimeout(checkTimer); checkTimer = setTimeout(async () => { await check(); drawChat(); }, 400);
  };
  const bind = (obj, key, input, redraw = false) => { input.value = obj[key] ?? ""; input.addEventListener("input", () => { obj[key] = input.value; changed(redraw); }); return input; };
  const pick = (stepId) => { picked = stepId; drawMap(); drawForm(); };

  // Conversation steps make up the line. Steps that end the call hang off it.
  function talkSteps() {
    const order = [], visit = (s) => {
      if (!spec.steps[s] || order.includes(s) || spec.steps[s].result) return;
      order.push(s); Object.values(spec.steps[s].next ?? {}).forEach(visit);
    };
    visit(spec.start);
    Object.keys(spec.steps).forEach((s) => { if (!spec.steps[s].result && !order.includes(s)) order.push(s); });
    return order;
  }
  function endButton(stepId) {
    const step = spec.steps[stepId];
    if (!step) return h("span", {}, "Nowhere");
    return h("button", { class: `end ${step.result ?? "onward"} ${chat.step === stepId ? "here" : ""}`, "aria-pressed": String(picked === stepId), onclick: () => pick(stepId) }, step.title);
  }
  function drawMap() {
    const stops = talkSteps(), free = Object.keys(spec.steps).filter((s) => spec.steps[s].result
      && !stops.some((t) => Object.values(spec.steps[t].next ?? {}).includes(s)));
    show(map, h("h2", {}, "The call"),
      h("ol", { class: "line" }, stops.map((s) => h("li", { class: chat.step === s ? "here" : "" },
        h("button", { class: "stop-name", "aria-pressed": String(picked === s), onclick: () => pick(s) }, spec.steps[s].title),
        h("div", { class: "exits" }, Object.entries(spec.steps[s].next ?? {}).map(([t, to]) => h("div", { class: "exit" }, h("span", {}, setup.triggers[t]), endButton(to))))))),
      free.length > 0 && h("div", { class: "exits" }, free.map((s) => h("div", { class: "exit" },
        h("span", {}, spec.steps[s].result === "opted_out" ? "asks us to stop, at any point" : "not used yet"), endButton(s)))),
      h("p", {}), h("div", { class: "row" }, h("button", { onclick: () => addStep(false) }, "Add a step"), h("button", { onclick: () => addStep(true) }, "Add an ending")));
  }
  function addStep(isEnd) {
    let n = 1; while (spec.steps[`step_${n}`]) n++;
    spec.steps[`step_${n}`] = isEnd ? { title: "New ending", say: "Thanks for your time.", result: "not_interested" }
      : { title: "New step", say: "What would you like to ask?", next: { agrees: Object.keys(spec.steps).find((s) => spec.steps[s].result === "booked") ?? spec.start } };
    pick(`step_${n}`); changed();
  }
  function drawForm() {
    const step = spec.steps[picked];
    const stepPairs = Object.entries(spec.steps).filter(([s]) => s !== picked).map(([s, v]) => [s, v.title]);
    show(form, h("h2", {}, step.title),
      h("form", { onsubmit: (e) => e.preventDefault() },
        field("Step name", bind(step, "title", h("input", { maxlength: "60" }), true)),
        field("What the AI says", bind(step, "say", h("textarea", { rows: "4" })), "{{first_name|there}} uses the lead's name, or \"there\" if it is missing"),
        step.result
          ? field("Record the call as", h("select", { disabled: step.result === "opted_out", onchange: (e) => { step.result = e.target.value; changed(); } },
            options(Object.entries(setup.results).filter(([r]) => r !== "opted_out" || step.result === r), step.result)))
          : Object.entries(setup.triggers).map(([t, text]) => field(`If the person ${text}`, h("select", { onchange: (e) => {
            if (e.target.value) (step.next ??= {})[t] = e.target.value; else delete step.next[t]; changed();
          } }, options([["", "Stay on this step"], ...stepPairs], step.next?.[t] ?? "")))),
        picked !== spec.start && step.result !== "opted_out" && h("div", {}, h("button", { type: "button", class: "stop", onclick: () => {
          delete spec.steps[picked];
          Object.values(spec.steps).forEach((s) => Object.entries(s.next ?? {}).forEach(([t, to]) => { if (to === picked) delete s.next[t]; }));
          pick(spec.start); changed();
        } }, "Delete step"))));
  }

  const facts = h("textarea", { rows: "4", oninput: () => { spec.facts = facts.value.split("\n").map((x) => x.trim()).filter(Boolean); changed(false); } });
  facts.value = (spec.facts ?? []).join("\n");
  const answers = h("div", { class: "exits" });
  const pairs = Object.entries(spec.objections ?? {});
  const keepPairs = () => { spec.objections = Object.fromEntries(pairs.filter(([q, a]) => q.trim() && a.trim())); changed(false); };
  const drawPairs = () => show(answers, ...pairs.map((pair, i) => {
    const [q, a] = [0, 1].map((n) => { const el = h(n ? "textarea" : "input", n ? { rows: "2" } : {}); el.value = pair[n]; el.addEventListener("input", () => { pair[n] = el.value; keepPairs(); }); return el; });
    return h("div", { class: "row" }, field("If they say", q), field("Answer", a), h("button", { type: "button", class: "plain", onclick: () => { pairs.splice(i, 1); drawPairs(); keepPairs(); } }, "Remove"));
  }), h("div", {}, h("button", { type: "button", onclick: () => { pairs.push(["", ""]); drawPairs(); } }, "Add an answer")));
  drawPairs();

  // Test chat
  async function say(text) {
    if (text) chat.history.push({ role: "user", text });
    drawChat(true);
    try {
      const turn = await api("/chat", "POST", { spec, values, step: text ? chat.step : null, history: chat.history });
      chat.history.push({ role: "assistant", text: turn.text }); chat.step = turn.step; chat.ended = turn.ended; chat.result = turn.result;
    } catch (e) { if (text) chat.history.pop(); throw e; } finally { drawChat(); drawMap(); }
    chatBox.querySelector(".reply")?.focus();
  }
  function drawChat(waiting = false) {
    const typing = chatBox.querySelector(".reply")?.value ?? "";
    const input = h("input", { class: "reply", placeholder: "Reply as the person called", "aria-label": "Your reply", maxlength: "500", disabled: waiting });
    if (!waiting) input.value = typing;
    const begin = act(async () => { chat = { step: null, history: [], ended: false }; await say(); });
    const names = variables.filter((v) => !["first_name"].includes(v));
    show(chatBox, h("h2", {}, "Test chat"), h("p", { class: "small soft" }, `You are the person being called. Answered by: ${setup.brain.label}. Tests the text of the page as it is now, saved or not.`),
      names.length > 0 && !chat.history.length && h("div", { class: "row" }, names.map((v) => { const el = h("input"); el.value = values[v] ?? ""; el.addEventListener("input", () => { values[v] = el.value; }); return field(v, el); })),
      talk(chat.history),
      chat.ended && h("div", { class: "note good" }, `Call over. Recorded as: ${setup.results[chat.result]}.`),
      chat.history.length && !chat.ended ? h("form", { onsubmit: act(async () => { const t = input.value.trim(); if (t) { input.value = ""; await say(t); } }) },
        input, h("div", { class: "row" }, h("button", { class: "main", disabled: waiting }, waiting ? "Waiting…" : "Say it"), h("button", { type: "button", onclick: begin }, "Start again")))
        : h("button", { class: "main", onclick: begin }, chat.history.length ? "Start again" : "Pick up the phone"));
    const box = chatBox.querySelector(".talk"); box.scrollTop = box.scrollHeight;
  }

  const contact = bind(spec, "contact", h("input"));
  show(page, h("div", { class: "head" }, h("h1", {}, spec.name), save,
      h("button", { class: "stop", onclick: act(async () => {
        if (!confirm("Delete this flow? Campaigns already created keep their own copy.")) return;
        await api(`/flows/${id}`, "DELETE"); dirty = false; location.hash = "#/flows";
      }) }, "Delete flow")),
    notes, h("div", { class: "editor" }, map, form, chatBox),
    h("section", {}, h("h2", {}, "About the call"), h("form", { onsubmit: (e) => e.preventDefault() },
      h("div", { class: "row" }, field("Flow name", bind(spec, "name", h("input"))), field("AI's name", bind(spec, "caller_name", h("input"))), field("Company", bind(spec, "company", h("input")))),
      field("Contact address or freephone number", contact, "Said at the end of real calls. UK rules expect automated marketing calls to give one."),
      field("Goal", bind(spec, "goal", h("input"))), field("Facts the AI may use", facts, "One on each line. It is told not to state anything else."),
      h("div", {}, h("h2", {}, "Answers to common questions"), answers))));
  window.onbeforeunload = () => dirty && location.hash === `#/flows/${id}` ? "" : undefined;
  await check(); drawMap(); drawForm(); drawChat();
}

// --- Follow-ups and permission -----------------------------------------------

const KINDS = { booked: "Confirm the appointment", callback: "Call them back", interested: "Interested, get in touch" };

async function drawFollowUps() {
  const rows = await api(`/businesses/${business.id}/follow-ups`);
  const update = (r, status, owner) => act(async () => { await api(`/follow-ups/${r.id}`, "POST", { status, owner }); await drawFollowUps(); });
  const take = (r) => act(async () => {
    const me = localStorage.getItem("me") || prompt("Your name, so others can see who is dealing with it");
    if (!me) return;
    localStorage.setItem("me", me); await api(`/follow-ups/${r.id}`, "POST", { status: "claimed", owner: me }); await drawFollowUps();
  });
  show(page, h("div", { class: "head" }, h("h1", {}, "Follow-ups")),
    h("section", {}, h("p", {}, "People who booked, asked for a call back or sounded keen. Bookings are not in a calendar yet, so a person needs to confirm each one."),
      rows.length ? table(["Person", "To do", "They said", "Who", ""], rows.map((r) => h("tr", {},
        h("td", {}, who(r.details), h("div", {}, r.number), r.line === "practice" && lineTag("practice")),
        h("td", {}, KINDS[r.kind], h("div", { class: "small soft" }, `${r.campaign}, ${when(r.ended_at)}`)),
        h("td", {}, r.when_text || r.summary), h("td", {}, r.status === "done" ? `Done${r.owner ? ` by ${r.owner}` : ""}` : r.owner),
        h("td", {}, r.status === "open" && h("button", { onclick: take(r) }, "I'll do it"),
          r.status === "claimed" && [h("button", { onclick: update(r, "done", r.owner) }, "Done"), " ", h("button", { class: "plain", onclick: update(r, "open", "") }, "Put back")]))))
        : h("p", { class: "soft" }, "Nothing to follow up yet.")));
}

async function drawPermission() {
  const [yes, no] = await Promise.all([api(`/businesses/${business.id}/consents`), api("/do-not-call")]);
  const adder = (path, button, hint, extra) => {
    const numbers = h("textarea", { required: true, placeholder: "07700 900123, one on each line" });
    const source = h("input", { required: true, minlength: "3", maxlength: "200", placeholder: hint });
    return h("form", { onsubmit: act(async () => {
      const r = await api(path, "POST", { numbers: numbers.value, source: source.value, ...extra });
      await drawPermission(); toast(`${plural(r.added, "number")} added${r.found - r.added ? `, ${r.found - r.added} already there` : ""}${r.skipped ? `, ${r.skipped} not readable` : ""}.`);
    }) }, field("Numbers", numbers), field("Where this came from", source), h("div", {}, h("button", { class: "main" }, button)));
  };
  const drop = (path, question) => act(async () => { if (confirm(question)) { await api(path, "DELETE"); await drawPermission(); } });
  show(page, h("div", { class: "head" }, h("h1", {}, "Who we can call")),
    h("section", {}, h("h2", {}, `Agreed to AI calls from ${business.name} (${yes.count.toLocaleString("en-GB")})`),
      h("p", {}, "UK rules need people to agree to automated marketing calls from your business in particular. Agreeing to marketing in general, or to calls from a person, is not enough. Nobody is called without an entry here."),
      adder("/consents", "Add to agreed list", "Web form, AI calls box ticked, 1 Dec 2026", { business_id: business.id }),
      yes.entries.length > 0 && table(["Number", "Where and when they agreed", ""], yes.entries.map((e) => h("tr", {}, h("td", {}, e.number), h("td", {}, e.evidence),
        h("td", {}, h("button", { class: "plain", onclick: drop(`/businesses/${business.id}/consents/${encodeURIComponent(e.number)}`, "Remove this record? They will not be called.") }, "Remove")))))),
    h("section", {}, h("h2", {}, `Do not call (${no.count.toLocaleString("en-GB")})`),
      h("p", {}, "Shared by every business and checked right before each call. Anyone who asks the AI to stop is added straight away. Paste your TPS and CTPS results here too."),
      adder("/do-not-call", "Add to do-not-call list", "TPS check, 5 Dec 2026"),
      no.entries.length > 0 && table(["Number", "Why", "Added", ""], no.entries.map((e) => h("tr", {}, h("td", {}, e.number, e.practice ? [" ", lineTag("practice")] : ""),
        h("td", {}, e.source, e.note && h("div", { class: "small soft" }, e.note)), h("td", {}, when(e.added_at)),
        h("td", {}, h("button", { class: "plain", onclick: drop(`/do-not-call/${encodeURIComponent(e.number)}?practice=${Boolean(e.practice)}`, "Remove this number? It could then be called again.") }, "Remove")))))));
}

// --- Start -------------------------------------------------------------------

try {
  setup = await api("/setup");
  chooseBusiness(Number(localStorage.getItem("business")));
  addEventListener("hashchange", route);
  await route();
} catch (e) { show(page, h("div", { class: "note bad" }, e.message)); }
