"use strict";

const addNow = new URLSearchParams(location.hash.slice(1)).has("add");
const api = new Api("editor");
const $ = (id) => document.getElementById(id);
let phones = [], phone = "", layout = null, page = 0, selected = -1, dragged = null, apps = [], queue = Promise.resolve(), pending = 0;

function status(text, bad) {
  $("status").textContent = text;
  $("status").className = bad ? "bad" : "";
}
const slots = () => layout.pages[page].buttons;

async function load() {
  layout = await api.json("GET", "/api/layout" + api.query);
  page = Math.min(page, layout.pages.length - 1);
  render();
}

// Saves run one after another, so quick changes cannot overtake each other.
function save() {
  pending++;
  const target = api.query, edited = layout; // the selector may move on meanwhile
  status("Saving…");
  queue = queue.then(async () => {
    try {
      edited.rev = (await api.json("PUT", "/api/layout" + target, edited)).rev;
      status("Saved. The phone updates within 2 seconds.");
    } catch (error) {
      await load().catch(() => {});
      status(error.message, true);
    } finally { pending--; }
  });
}
function change() { render(); save(); }

function place(button, slot) {
  if (!layout) return;
  if (slot === undefined) slot = selected >= 0 && !slots()[selected] ? selected : slots().indexOf(null);
  if (slot < 0) return status("This page is full. Add another page.", true);
  slots()[slot] = { color: "", icon: "", ...button, id: randomHex(8) };
  selected = slot;
  change();
}

function item(button) {
  const row = el("button", "item"), icon = el("div", "icon");
  icon.button = button;
  seen.observe(icon);
  row.append(icon, el("span", "", button.label));
  row.draggable = true;
  row.ondragstart = (e) => { dragged = { button }; e.dataTransfer.setData("text/plain", button.label); };
  row.onclick = () => place(button);
  return row;
}
const seen = new IntersectionObserver((entries) => entries.forEach((entry) => {
  if (!entry.isIntersecting) return;
  seen.unobserve(entry.target);
  fillIcon(api, entry.target, entry.target.button);
}), { rootMargin: "300px" });

function showApps() {
  const query = $("search").value.trim().toLowerCase();
  $("apps").replaceChildren(...apps.filter((a) => a.name.toLowerCase().includes(query))
    .map((a) => item({ type: "app", target: a.id, label: a.name.slice(0, 40) })));
}

function render() {
  $("tabs").replaceChildren(...layout.pages.map((p, i) => {
    const tab = el("button", i === page ? "on" : "", p.name || "Page " + (i + 1));
    tab.onclick = () => { page = i; selected = -1; render(); };
    return tab;
  }));
  if (layout.pages.length < 10) {
    const add = el("button", "", "+ Page");
    add.onclick = () => {
      layout.pages.push({ name: "Page " + (layout.pages.length + 1), buttons: Array(SLOTS).fill(null) });
      page = layout.pages.length - 1;
      selected = -1;
      change();
    };
    $("tabs").append(add);
  }
  $("grid").replaceChildren(...slots().map((button, slot) => {
    const tile = el("div", "tile" + (button ? "" : " empty") + (slot === selected ? " on" : ""));
    tile.tabIndex = 0;
    if (button) {
      paint(tile, button);
      const icon = el("div", "icon");
      fillIcon(api, icon, button);
      tile.append(icon, el("div", "label", button.label));
      tile.draggable = true;
      tile.ondragstart = (e) => { dragged = { from: slot }; e.dataTransfer.setData("text/plain", button.label); };
    }
    tile.onclick = () => { selected = slot; render(); };
    tile.onkeydown = (e) => { if (e.key === "Enter") tile.onclick(); };
    tile.ondragover = (e) => { if (dragged) { e.preventDefault(); tile.classList.add("over"); } };
    tile.ondragleave = () => tile.classList.remove("over");
    tile.ondrop = (e) => {
      e.preventDefault();
      const what = dragged;
      dragged = null;
      if (!what) return;
      if (what.button) return place(what.button, slot);
      [slots()[what.from], slots()[slot]] = [slots()[slot], slots()[what.from]];
      selected = slot;
      change();
    };
    return tile;
  }));
  inspect();
}

function field(name, value, apply, attributes = {}) {
  const label = el("label", "", name), input = el("input");
  Object.assign(input, attributes);
  input.value = value;
  input.id = "f-" + name.replace(/\W/g, "");
  label.htmlFor = input.id;
  input.onchange = () => { apply(input.value.trim()); change(); };
  return [label, input];
}
function action(text, run, danger) {
  const b = el("button", danger ? "danger" : "", text);
  b.onclick = run;
  return b;
}

function inspect() {
  const box = $("inspector"), button = slots()[selected], actions = el("div", "actions");
  if (!button) {
    box.replaceChildren(
      el("p", "hint", "Drag an app onto the grid, or click it to fill the next free slot. Click a button to change it."),
      ...field("Page name", layout.pages[page].name, (v) => { layout.pages[page].name = v; }, { maxLength: 40 }));
    if (layout.pages.length > 1) actions.append(action("Delete this page", () => {
      const count = slots().filter(Boolean).length;
      if (count) return status("Remove its " + count + " buttons first.", true);
      layout.pages.splice(page, 1);
      page = Math.max(0, page - 1);
      change();
    }, true));
    return box.append(actions);
  }
  const usesApp = button.icon.startsWith("app:");
  box.replaceChildren(
    ...field("Label", button.label, (v) => { button.label = v; }, { maxLength: 40 }),
    ...(button.type === "url" || button.type === "path"
      ? field("Opens", button.target, (v) => Object.assign(button, linkButton(v), { label: button.label })) : []),
    ...field("Icon (an emoji; empty for the default)", usesApp ? "" : button.icon, (v) => { button.icon = v; }, { maxLength: 8 }),
    ...field("Colour", button.color || "#1d222b", (v) => { button.color = v; }, { type: "color" }));
  const list = el("select");
  list.style.cssText = "width:100%;margin-top:14px;padding:9px;background:var(--slot);color:inherit;border-radius:10px";
  list.append(new Option("Or use an app's icon…", ""), ...apps.map((a) => new Option(a.name, "app:" + a.id)));
  list.value = usesApp ? button.icon : "";
  list.onchange = () => { button.icon = list.value; change(); };
  actions.append(
    action("Test on this laptop", async () => {
      await queue;
      try {
        await api.json("POST", "/api/press" + api.query, { id: button.id, press: randomHex(8) });
        status("It worked.");
      } catch (error) { status(error.message, true); }
    }),
    action("Reset colour", () => { button.color = ""; change(); }),
    action("Remove button", () => { slots()[selected] = null; change(); }, true));
  box.append(list, actions);
}

function linkButton(text) {
  if (text.startsWith("/")) return { type: "path", target: text, label: text.split("/").filter(Boolean).pop() || "/" };
  const target = /^[a-z][a-z0-9+.-]*:\/\//i.test(text) ? text : "https://" + text;
  let host = text;
  try { host = new URL(target).hostname.replace(/^www\./, ""); } catch { /* the laptop reports it */ }
  return { type: "url", target, label: host.slice(0, 40) };
}
$("add-link").onsubmit = (e) => {
  e.preventDefault();
  const text = $("link").value.trim();
  if (!text) return;
  place(linkButton(text));
  $("link").value = "";
};
$("search").oninput = showApps;

// --- phones ---------------------------------------------------------------
async function loadPhones(wanted = phone) {
  phones = (await api.json("GET", "/api/phones")).phones;
  const next = phones.some((p) => p.id === wanted) ? wanted : phones[0]?.id || "";
  $("phone").replaceChildren(...phones.map((p) => new Option(p.name + (p.via ? " (connected)" : ""), p.id)));
  $("phone").value = next;
  for (const id of ["rename", "again", "forget"]) $(id).disabled = !next;
  $("copy").disabled = phones.length < 2;
  if (next === phone && layout) return;
  phone = next;
  api.query = "?phone=" + phone;
  page = 0;
  selected = -1;
  if (phone) await load();
  else {
    layout = null;
    $("grid").replaceChildren();
    $("tabs").replaceChildren();
    $("inspector").replaceChildren();
    status("No phone is paired. Choose Add phone.");
  }
}
$("phone").onchange = () => queue.then(() => loadPhones($("phone").value)).catch((e) => status(e.message, true));

function ask(text, { value, options, ok = "OK" } = {}) {
  $("ask-text").textContent = text;
  $("ask-ok").textContent = ok;
  $("ask-input").hidden = value === undefined;
  $("ask-input").value = value || "";
  $("ask-select").hidden = !options;
  $("ask-select").replaceChildren(...(options || []).map((p) => new Option(p.name, p.id)));
  $("ask").returnValue = "";
  $("ask").showModal();
  return new Promise((resolve) => {
    $("ask").onclose = () => resolve($("ask").returnValue !== "ok" ? null
      : options ? $("ask-select").value : value === undefined ? true : $("ask-input").value.trim());
  });
}
const phoneName = () => phones.find((p) => p.id === phone)?.name;
async function phoneAction(what, data) {
  try {
    await queue;
    await api.json("POST", "/api/phones/" + what, { phone, ...data });
    layout = null;
    await loadPhones();
    status("Done.");
  } catch (error) { status(error.message, true); }
}
$("rename").onclick = async () => {
  const name = await ask("New name", { value: phoneName() });
  if (name) phoneAction("rename", { name });
};
$("copy").onclick = async () => {
  const from = await ask("Replace the buttons of " + phoneName() + " with those of:",
    { options: phones.filter((p) => p.id !== phone), ok: "Replace" });
  if (from) phoneAction("copy", { from });
};
$("forget").onclick = async () => {
  if (await ask("Remove " + phoneName() + "? It can no longer press anything until it is paired again.", { ok: "Remove" })) phoneAction("remove");
};

let pairTimer = null;
const svgUrl = (svg) => URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
async function showPairing(existing) {
  clearInterval(pairTimer);
  $("pair-title").textContent = existing ? "Pair " + phoneName() + " again" : "Add a phone";
  $("new-code").onclick = () => showPairing(existing);
  try {
    const code = await api.json("POST", "/api/phones/pair", existing ? { phone } : {});
    $("install").hidden = !code.install;
    if (code.install) $("install-qr").src = svgUrl(code.installQr);
    $("install-link").textContent = $("install-link").href = code.install;
    $("pair-qr").src = svgUrl(code.qr);
    $("pair-qr").style.opacity = 1;
    if (!$("pairing").open) $("pairing").showModal();
    const until = Date.now() + code.seconds * 1000;
    const tick = async () => {
      const left = Math.max(0, Math.round((until - Date.now()) / 1000));
      $("left").textContent = left ? "Valid for " + left + " s, for one phone" : "Expired: make a new code";
      const got = await api.json("GET", "/api/pair?code=" + code.code).catch(() => null);
      if (got?.state === "paired") {
        clearInterval(pairTimer);
        $("pairing").close();
        layout = null;
        await loadPhones(got.phone);
        status("Paired.");
      } else if (!left) {
        clearInterval(pairTimer);
        $("pair-qr").style.opacity = 0.1;
      }
    };
    pairTimer = setInterval(tick, 1000);
    tick();
  } catch (error) { status(error.message, true); }
}
$("add-phone").onclick = () => showPairing(false);
$("again").onclick = () => showPairing(true);
$("close-pairing").onclick = () => $("pairing").close();
$("pairing").onclose = () => clearInterval(pairTimer);

(async () => {
  try {
    apps = (await api.json("GET", "/api/apps")).apps;
    $("controls").replaceChildren(...CONTROLS.map(item));
    showApps();
    status("Changes are saved as you make them.");
    await loadPhones();
    if (addNow) showPairing(false);
    setInterval(async () => {
      if (document.hidden || pending || !layout || document.querySelector("dialog[open]") || $("inspector").contains(document.activeElement)) return;
      const state = await api.state().catch(() => null);
      if (state && !pending && layout && state.rev !== layout.rev) load();
    }, 2000);
  } catch (error) {
    status(error.status === 401 ? "Open this page with: nokia-deck edit" : error.message, true);
  }
})();
