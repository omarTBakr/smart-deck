// Shared by the phone page and the laptop editor: signing, transport, icons.
"use strict";

const GLYPHS = {
  "media:play-pause": "⏯", "media:next": "⏭", "media:previous": "⏮",
  "volume:up": "🔊", "volume:down": "🔉", "volume:mute": "🔇",
  url: "🌐", path: "📁", app: "▫",
};
const CONTROLS = [
  { type: "media", target: "play-pause", label: "Play / Pause" },
  { type: "media", target: "previous", label: "Previous" },
  { type: "media", target: "next", label: "Next" },
  { type: "volume", target: "down", label: "Vol -" },
  { type: "volume", target: "mute", label: "Mute" },
  { type: "volume", target: "up", label: "Vol +" },
];
const SLOTS = 15;

const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
const randomHex = (n) => hex(crypto.getRandomValues(new Uint8Array(n)));
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
};

class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

// Inside the Android app the network, the key and the signing are on the Java
// side; the page only names a request and gets the answer back.
const native = window.DeckNative || null;
const nativeWaiting = new Map();
window.nativeReply = (id, status, via, type, base64) => {
  nativeWaiting.get(id)?.({ status, via, type, base64 });
  nativeWaiting.delete(id);
};
function nativeRequest(method, path, body) {
  const id = randomHex(8);
  return new Promise((resolve) => {
    nativeWaiting.set(id, resolve);
    native.request(id, method, path, body);
  });
}

class Api {
  constructor(client) {
    this.client = client;
    this.offset = 0; // laptop clock minus this device's clock
    this.via = "";
    this.icons = new Map();
    if (native) {
      this.key = "native";
      return;
    }
    const given = new URLSearchParams(location.hash.slice(1)).get("k");
    if (given && /^[0-9a-f]{64}$/.test(given)) localStorage.setItem("key-" + client, given);
    if (location.hash) history.replaceState(null, "", location.pathname);
    this.key = localStorage.getItem("key-" + client);
    this.lan = JSON.parse(localStorage.getItem("lan") || "[]");
  }

  async sign(method, path, body) {
    const enc = new TextEncoder();
    const bytes = Uint8Array.from(this.key.match(/../g), (h) => parseInt(h, 16));
    this.hmac ||= await crypto.subtle.importKey(
      "raw", bytes, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    const stamp = String(Date.now() + this.offset), nonce = randomHex(12);
    const digest = hex(await crypto.subtle.digest("SHA-256", enc.encode(body)));
    const text = [method, path, stamp, nonce, digest].join("\n");
    return {
      "X-Deck-Client": this.client, "X-Deck-Time": stamp, "X-Deck-Nonce": nonce,
      "X-Deck-Sig": hex(await crypto.subtle.sign("HMAC", this.hmac, enc.encode(text))),
    };
  }

  // USB (this page's own address) first, then the laptop's Wi-Fi addresses.
  async request(method, path, data) {
    if (!this.key) throw new ApiError(401, "Not paired");
    const body = data === undefined ? "" : JSON.stringify(data);
    if (native) {
      const got = await nativeRequest(method, path, body);
      this.via = got.via;
      if (!got.status) throw new ApiError(0, "Laptop not reachable");
      const bytes = Uint8Array.from(atob(got.base64), (c) => c.charCodeAt(0));
      const response = new Response(bytes, { status: got.status, headers: { "Content-Type": got.type } });
      if (response.ok) return response;
      const info = await response.json().catch(() => ({}));
      throw new ApiError(got.status, info.error || "Error " + got.status);
    }
    const bases = ["", ...(this.client === "phone" ? this.lan : [])];
    for (const base of bases) {
      let response;
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          response = await fetch(base + path, {
            method, headers: await this.sign(method, path, body), body: body || undefined,
            cache: "no-store", signal: AbortSignal.timeout(method === "GET" ? 2500 : 6000),
          });
        } catch { response = null; break; }
        if (response.status !== 401 || attempt) break;
        const info = await response.clone().json().catch(() => ({}));
        if (info.error !== "clock") break;
        this.offset = info.now - Date.now();
      }
      if (!response) continue;
      this.via = base ? "wifi" : "usb";
      if (response.ok) return response;
      const info = await response.json().catch(() => ({}));
      throw new ApiError(response.status, info.error || "Error " + response.status);
    }
    this.via = "";
    throw new ApiError(0, "Laptop not reachable");
  }

  async json(method, path, data) { return (await this.request(method, path, data)).json(); }

  async state() {
    const state = await this.json("GET", "/api/state" + (this.query || ""));
    if (native || this.client === "editor") return state;
    this.lan = state.addresses;
    localStorage.setItem("lan", JSON.stringify(this.lan));
    return state;
  }

  // Icons are kept in Cache Storage so the deck also draws them when offline.
  icon(id) {
    if (!this.icons.has(id)) this.icons.set(id, this.loadIcon(id).catch(() => {
      this.icons.delete(id);
      return null;
    }));
    return this.icons.get(id);
  }

  async loadIcon(id) {
    const path = "/api/icon/" + encodeURIComponent(id);
    const cache = await caches.open("deck-icons");
    let response = await cache.match(path);
    if (!response) {
      response = await this.request("GET", path);
      await cache.put(path, response.clone());
    }
    return URL.createObjectURL(await response.blob());
  }
}

function fillIcon(api, holder, button) {
  holder.replaceChildren();
  const custom = button.icon || "";
  const appId = custom.startsWith("app:") ? custom.slice(4) : button.type === "app" && !custom ? button.target : "";
  const glyph = GLYPHS[button.type + ":" + button.target] || GLYPHS[button.type];
  if (!appId) {
    holder.append(el("span", "glyph", custom || glyph));
    return;
  }
  api.icon(appId).then((src) => {
    if (!src) return holder.replaceChildren(el("span", "glyph", (button.label || "?")[0].toUpperCase()));
    const img = el("img");
    img.alt = "";
    img.draggable = false;
    img.src = src;
    holder.replaceChildren(img);
  });
}

function paint(tile, button) {
  tile.style.setProperty("--tile", button?.color || "");
}
