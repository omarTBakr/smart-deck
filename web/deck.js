"use strict";

const api = new Api("phone");
const $ = (id) => document.getElementById(id);
const grid = $("grid");
const HOLD_MS = 550, MOVE_PX = 14, SWIPE_PX = 70, DIM_MS = 5 * 60_000;
let layout = JSON.parse(localStorage.getItem("layout") || "null");
let page = 0, editing = false, touch = null, apps = null, slotToFill = -1, saving = false, build = "";

function toast(text) {
  $("toast").textContent = text;
  $("toast").classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => $("toast").classList.remove("show"), 2600);
}

function render() {
  document.body.classList.toggle("editing", editing);
  $("done").hidden = !editing;
  $("unpair").hidden = !(native && editing);
  if (!layout) return;
  page = Math.min(page, layout.pages.length - 1);
  const current = layout.pages[page];
  $("page").textContent = editing ? "Tap + to add, drag to move" : current.name;
  grid.replaceChildren(...current.buttons.map((button, slot) => {
    const tile = el("div", "tile" + (button ? "" : " empty"));
    tile.dataset.slot = slot;
    if (button) {
      paint(tile, button);
      const icon = el("div", "icon");
      fillIcon(api, icon, button);
      tile.append(icon, el("div", "label", button.label), el("button", "remove", "×"));
    }
    return tile;
  }));
  $("dots").replaceChildren(...(layout.pages.length > 1
    ? layout.pages.map((_, i) => el("i", i === page ? "on" : "")) : []));
}

function showLink() {
  $("link").className = api.via;
  $("link").textContent = !api.key ? "Not paired: plug in USB"
    : { usb: "USB", wifi: "Wi-Fi" }[api.via] || "Offline";
}

async function sync() {
  if (document.hidden || touch || saving) return;
  try {
    const state = await api.state();
    if (!native && build && state.build !== build && !editing) return location.reload();
    build ||= state.build;
    if (!layout || state.rev !== layout.rev) {
      const fresh = await api.json("GET", "/api/layout");
      if (touch || saving) return;
      layout = fresh;
      localStorage.setItem("layout", JSON.stringify(layout));
      render();
    }
  } catch (error) {
    if (error.status === 401) {
      $("page").textContent = native ? "This phone is no longer paired" : "Pairing changed: replug the USB cable";
      $("unpair").hidden = !native;
    }
  } finally { showLink(); }
}

async function save() {
  saving = true;
  try {
    layout.rev = (await api.json("PUT", "/api/layout", layout)).rev;
    localStorage.setItem("layout", JSON.stringify(layout));
  } catch (error) {
    toast(error.message);
    layout.rev = -1; // take the laptop's version again
  } finally { saving = false; }
  sync();
}

async function press(tile, button) {
  navigator.vibrate?.(15);
  let result = "ok";
  try {
    await api.json("POST", "/api/press", { id: button.id, press: randomHex(8) });
  } catch (error) {
    result = "bad";
    toast(error.message);
  }
  tile.classList.add(result);
  setTimeout(() => tile.classList.remove(result), 500);
  showLink();
}

// --- touch: tap, hold, drag and swipe -------------------------------------
const tileAt = (x, y) => document.elementFromPoint(x, y)?.closest("#grid .tile");

grid.addEventListener("pointerdown", (e) => {
  if (touch) return;
  const tile = e.target.closest(".tile");
  touch = { id: e.pointerId, x: e.clientX, y: e.clientY, tile, remove: e.target.closest(".remove") };
  if (!tile) return;
  tile.classList.add("down");
  if (!editing) touch.hold = setTimeout(() => {
    navigator.vibrate?.(40);
    tile.classList.remove("down");
    editing = true;
    touch.done = true;
    render();
  }, HOLD_MS);
});

addEventListener("pointermove", (e) => {
  if (!touch || e.pointerId !== touch.id || touch.done) return;
  const dx = e.clientX - touch.x, dy = e.clientY - touch.y;
  if (!touch.moved && Math.hypot(dx, dy) < MOVE_PX) return;
  touch.moved = true;
  clearTimeout(touch.hold);
  touch.tile?.classList.remove("down");
  if (editing && touch.tile && !touch.tile.classList.contains("empty")) {
    touch.tile.classList.add("drag");
    touch.tile.style.transform = `translate(${dx}px, ${dy}px)`;
    grid.querySelectorAll(".target").forEach((t) => t.classList.remove("target"));
    touch.over = tileAt(e.clientX, e.clientY);
    touch.over?.classList.add("target");
  }
});

function release(e, cancelled) {
  if (!touch || e.pointerId !== touch.id) return;
  const t = touch;
  touch = null;
  clearTimeout(t.hold);
  t.tile?.classList.remove("down");
  if (t.done) return;
  const buttons = layout?.pages[page].buttons, slot = Number(t.tile?.dataset.slot);
  if (cancelled) return render();
  if (t.moved) {
    const dx = e.clientX - t.x;
    if (t.tile?.classList.contains("drag")) {
      if (t.over && t.over !== t.tile) {
        const to = Number(t.over.dataset.slot);
        [buttons[slot], buttons[to]] = [buttons[to], buttons[slot]];
        save();
      }
      render();
    } else if (Math.abs(dx) > SWIPE_PX && layout) {
      page = Math.max(0, Math.min(layout.pages.length - 1, page - Math.sign(dx)));
      render();
    }
    return;
  }
  if (!t.tile || !layout) return;
  if (!editing) {
    if (buttons[slot]) press(t.tile, buttons[slot]);
  } else if (t.remove) {
    buttons[slot] = null;
    render();
    save();
  } else if (!buttons[slot]) openPicker(slot);
}
addEventListener("pointerup", (e) => release(e, false));
addEventListener("pointercancel", (e) => release(e, true));
addEventListener("contextmenu", (e) => e.preventDefault());
$("unpair").onclick = () => native.forget();
$("done").onclick = () => { editing = false; render(); };

// --- adding a button ------------------------------------------------------
const seen = new IntersectionObserver((entries) => entries.forEach((entry) => {
  if (!entry.isIntersecting) return;
  seen.unobserve(entry.target);
  fillIcon(api, entry.target, entry.target.button);
}), { rootMargin: "200px" });

function showResults() {
  const query = $("search").value.trim().toLowerCase();
  const all = [...(apps || []).map((a) => ({ type: "app", target: a.id, label: a.name.slice(0, 40) })), ...CONTROLS];
  $("results").replaceChildren(...all.filter((b) => b.label.toLowerCase().includes(query)).map((button) => {
    const row = el("button", "row"), icon = el("div", "icon");
    icon.button = button;
    seen.observe(icon);
    row.append(icon, el("span", "", button.label));
    row.onclick = () => {
      layout.pages[page].buttons[slotToFill] = { ...button, id: randomHex(8), color: "", icon: "" };
      $("picker").hidden = true;
      render();
      save();
    };
    return row;
  }));
}

// The tap that opens the picker also ends in a click on whatever row is now
// under the finger. Only clicks that began inside the picker count.
let pickerTouched = false;
$("picker").addEventListener("pointerdown", () => { pickerTouched = true; }, true);
$("picker").addEventListener("click", (e) => {
  if (!pickerTouched) { e.stopPropagation(); e.preventDefault(); }
}, true);

async function openPicker(slot) {
  pickerTouched = false;
  slotToFill = slot;
  $("search").value = "";
  $("picker").hidden = false;
  showResults();
  try {
    apps = (await api.json("GET", "/api/apps")).apps;
    showResults();
  } catch (error) { toast(error.message); }
}
$("search").oninput = showResults;
$("close").onclick = () => { $("picker").hidden = true; };

// Called by the Android app for the Back button; true when it closed something.
window.deckBack = () => {
  if (!$("picker").hidden) $("picker").hidden = true;
  else if (editing) { editing = false; render(); }
  else return false;
  return true;
};

// --- full screen, wake lock, dimming --------------------------------------
let lock = null;
async function stayAwake() {
  if (native || lock || document.hidden) return;
  try {
    lock = await navigator.wakeLock.request("screen");
    lock.addEventListener("release", () => { lock = null; });
  } catch { lock = null; }
}
addEventListener("click", () => {
  if (!native && !document.fullscreenElement) document.documentElement.requestFullscreen({ navigationUI: "hide" }).catch(() => {});
  stayAwake();
});
document.addEventListener("visibilitychange", () => { stayAwake(); sync(); });

function active() {
  clearTimeout(active.timer);
  active.timer = setTimeout(() => { $("dimmer").hidden = false; }, DIM_MS);
}
addEventListener("pointerdown", active, true);
// The touch that wakes the deck lands on the dimmer, so it presses nothing.
$("dimmer").addEventListener("click", () => { $("dimmer").hidden = true; });

addEventListener("hashchange", () => location.reload()); // paired again
if (!native) navigator.serviceWorker?.register("/sw.js");
render();
showLink();
active();
stayAwake();
sync();
setInterval(sync, 2000);
