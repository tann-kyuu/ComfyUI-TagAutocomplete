/**
 * ComfyUI-TagAutocomplete
 * -----------------------
 * Tab-completion for prompt textareas, backed by a server side SQLite index of
 * ~1.4M Gelbooru tags (see scripts/build_db.py).
 *
 * Behaviour
 *   - type part of a tag, press Tab  -> suggestion list pops up
 *   - Tab / Enter                    -> accept the highlighted tag
 *   - Up / Down                      -> move in the list
 *   - Esc                            -> close
 *   - optional: popup automatically while typing
 */

import { app } from "../../scripts/app.js";

const API = "/tagautocomplete";
const ROOT_CLASS = "tagac-root";

const CATEGORY_NAMES = {
  0: "general",
  1: "artist",
  2: "invalid",
  3: "copyright",
  4: "character",
  5: "meta",
  6: "deprecated",
};

const CATEGORY_COLORS = {
  0: "#8fb4ff",
  1: "#ff9d5c",
  3: "#c58cff",
  4: "#6fe3a8",
  5: "#ffd166",
  6: "#9a9a9a",
};

/* ------------------------------------------------------------------ config */

const CONF = {
  enabled: true,
  autoPopup: false,
  minChars: 1,
  limit: 20,
  spaceInsteadOfUnderscore: false,
  appendComma: false,
  debounce: 180,
};

const SETTINGS = [
  {
    key: "enabled",
    id: "TagAutocomplete.Enabled",
    name: "Tag Autocomplete: 启用 Tab 补全",
    type: "boolean",
    defaultValue: true,
  },
  {
    key: "autoPopup",
    id: "TagAutocomplete.AutoPopup",
    name: "Tag Autocomplete: 输入时自动弹出候选",
    type: "boolean",
    defaultValue: false,
  },
  {
    key: "minChars",
    id: "TagAutocomplete.MinChars",
    name: "Tag Autocomplete: 触发补全所需的最少字符数",
    type: "number",
    defaultValue: 1,
    attrs: { min: 1, max: 10, step: 1 },
  },
  {
    key: "limit",
    id: "TagAutocomplete.Limit",
    name: "Tag Autocomplete: 候选数量",
    type: "number",
    defaultValue: 20,
    attrs: { min: 5, max: 50, step: 1 },
  },
  {
    key: "spaceInsteadOfUnderscore",
    id: "TagAutocomplete.SpaceInsteadOfUnderscore",
    name: "Tag Autocomplete: 插入空格代替下划线",
    type: "boolean",
    defaultValue: false,
  },
  {
    key: "appendComma",
    id: "TagAutocomplete.AppendComma",
    name: "Tag Autocomplete: 补全后自动加逗号",
    type: "boolean",
    defaultValue: false,
  },
];

const SETTING_VALUE_IDS = Object.fromEntries(SETTINGS.map((s) => [s.key, s.id]));

function readSetting(key, fallback) {
  const id = SETTING_VALUE_IDS[key];
  try {
    if (typeof app.ui?.settings?.getSettingValue === "function") {
      const v = app.ui.settings.getSettingValue(id);
      if (v !== undefined && v !== null) return v;
    }
  } catch (e) {
    /* ignore */
  }
  return fallback;
}

function registerSettings() {
  for (const s of SETTINGS) {
    const cfg = {
      id: s.id,
      name: s.name,
      type: s.type,
      defaultValue: s.defaultValue,
      onChange: (v) => {
        CONF[s.key] = v;
        if (s.key === "enabled" && !v) close();
      },
    };
    if (s.attrs) cfg.attrs = s.attrs;
    try {
      app.ui.settings.addSetting(cfg);
    } catch (e) {
      console.warn("[TagAutocomplete] could not register setting", s.id, e);
    }
    CONF[s.key] = readSetting(s.key, s.defaultValue);
  }
}

/* ------------------------------------------------------------------- style */

function injectStyle() {
  const css = `
  .${ROOT_CLASS} {
    position: fixed;
    z-index: 100000;
    min-width: 200px;
    max-width: 520px;
    max-height: 50vh;
    overflow-y: auto;
    padding: 4px;
    border: 1px solid var(--border-color, #444);
    border-radius: 6px;
    background: var(--comfy-menu-bg, #202020);
    color: var(--fg-color, #ddd);
    box-shadow: 0 8px 28px rgba(0, 0, 0, 0.55);
    font: 12px/1.5 ui-monospace, SFMono-Regular, Consolas, monospace;
    user-select: none;
  }
  .${ROOT_CLASS} .tagac-item {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
    padding: 2px 8px;
    border-radius: 4px;
    cursor: pointer;
  }
  .${ROOT_CLASS} .tagac-item.sel {
    background: var(--p-primary-color, #3b6fd4);
    color: #fff;
  }
  .${ROOT_CLASS} .tagac-name b { color: var(--p-primary-color, #7aa2f7); font-weight: 600; }
  .${ROOT_CLASS} .tagac-item.sel .tagac-name b { color: #fff; text-decoration: underline; }
  .${ROOT_CLASS} .tagac-meta { opacity: .65; font-size: 11px; white-space: nowrap; }
  .${ROOT_CLASS} .tagac-empty { padding: 4px 8px; opacity: .6; }
  `;
  const style = document.createElement("style");
  style.textContent = css;
  document.head.appendChild(style);
}

/* ------------------------------------------------------------------ mirror */

/** Caret coordinates of a textarea, based on a hidden mirror div. */
function caretCoords(el, pos) {
  const rect = el.getBoundingClientRect();
  const cs = getComputedStyle(el);
  const mirror = document.createElement("div");
  const s = mirror.style;
  s.position = "absolute";
  s.top = "0";
  s.left = "-99999px";
  s.visibility = "hidden";
  s.whiteSpace = "pre-wrap";
  s.wordWrap = "break-word";
  s.overflow = "hidden";

  const props = [
    "boxSizing", "width", "borderTopWidth", "borderRightWidth", "borderBottomWidth",
    "borderLeftWidth", "paddingTop", "paddingRight", "paddingBottom", "paddingLeft",
    "fontStyle", "fontVariant", "fontWeight", "fontSize", "lineHeight", "fontFamily",
    "textAlign", "textTransform", "textIndent", "letterSpacing", "wordSpacing", "tabSize",
  ];
  for (const p of props) s[p] = cs[p];
  s.width = cs.width;

  mirror.textContent = el.value.substring(0, pos);
  const span = document.createElement("span");
  span.textContent = el.value.substring(pos) || ".";
  mirror.appendChild(span);
  document.body.appendChild(mirror);

  const left = span.offsetLeft - el.scrollLeft;
  const top = span.offsetTop - el.scrollTop;
  const lineHeight = span.offsetHeight || parseFloat(cs.lineHeight) || 16;
  document.body.removeChild(mirror);

  // the textarea may be scaled by the canvas zoom
  const scale = el.offsetWidth ? rect.width / el.offsetWidth : 1;
  return {
    left: rect.left + left * scale,
    top: rect.top + top * scale + lineHeight * scale,
    lineHeight: lineHeight * scale,
    scale: scale || 1,
  };
}

/* --------------------------------------------------------------- dropdown */

const state = {
  open: false,
  items: [],
  index: 0,
  token: null,
  textarea: null,
  reqId: 0,
};

let dropEl = null;

function dropdown() {
  if (!dropEl) {
    dropEl = document.createElement("div");
    dropEl.className = ROOT_CLASS;
    dropEl.style.display = "none";
    dropEl.addEventListener("mousedown", onDropdownMouseDown);
    document.body.appendChild(dropEl);
  }
  return dropEl;
}

function onDropdownMouseDown(ev) {
  ev.preventDefault(); // keep focus in the textarea
  const row = ev.target.closest(".tagac-item");
  if (!row) return;
  const idx = Number(row.dataset.index);
  if (Number.isInteger(idx)) accept(idx);
}

function formatCount(n) {
  if (n >= 1e6) return (n / 1e6).toFixed(1).replace(/\.0$/, "") + "M";
  if (n >= 1e3) return (n / 1e3).toFixed(1).replace(/\.0$/, "") + "k";
  return String(n);
}

function escapeHtml(s) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function render() {
  const el = dropdown();
  if (!state.items.length) {
    el.innerHTML = `<div class="tagac-empty">没有匹配的标签</div>`;
  } else {
    const q = (state.token?.text ?? "").toLowerCase();
    el.innerHTML = state.items
      .map((t, i) => {
        const name = t.name;
        const lower = name.toLowerCase();
        // highlight the part that actually matched: prefix > word start > anywhere
        let at = q ? lower.indexOf(q) : -1;
        const word = q ? lower.indexOf("_" + q) : -1;
        if (word >= 0) at = word + 1;
        let htmlName = escapeHtml(name);
        if (q && at >= 0) {
          htmlName =
            escapeHtml(name.slice(0, at)) +
            `<b>${escapeHtml(name.slice(at, at + q.length))}</b>` +
            escapeHtml(name.slice(at + q.length));
        }
        const cat = CATEGORY_NAMES[t.category] ?? "?";
        const color = CATEGORY_COLORS[t.category] ?? "#999";
        return (
          `<div class="tagac-item${i === state.index ? " sel" : ""}" data-index="${i}">` +
          `<span class="tagac-name">${htmlName}</span>` +
          `<span class="tagac-meta" style="color:${i === state.index ? "#fff" : color}">` +
          `${formatCount(t.count)} · ${cat}</span>` +
          `</div>`
        );
      })
      .join("");
  }
  place();
  el.style.display = "block";
  const sel = el.querySelector(".tagac-item.sel");
  if (sel && sel.scrollIntoView) sel.scrollIntoView({ block: "nearest" });
}

function place() {
  const el = dropdown();
  const ta = state.textarea;
  if (!ta || !document.body.contains(ta)) return void close();
  el.style.display = "block";
  el.style.left = "0px";
  el.style.top = "0px";
  const coords = caretCoords(ta, ta.selectionEnd ?? ta.value.length);
  const w = el.offsetWidth || 240;
  const h = el.offsetHeight || 200;
  let left = coords.left;
  if (left + w > window.innerWidth - 8) left = Math.max(8, window.innerWidth - w - 8);
  let top = coords.top;
  if (top + h > window.innerHeight - 8) top = Math.max(8, coords.top - coords.lineHeight - h);
  el.style.left = `${Math.round(left)}px`;
  el.style.top = `${Math.round(top)}px`;
}

/* ------------------------------------------------------------ token logic */

/** A tag can contain no comma / newline.  Wrapper syntax like "(tag:1.2)" is kept intact. */
const WORD_CHAR = /[A-Za-z0-9_\-'&]/;

function tokenAt(el) {
  const value = el.value;
  const caret = el.selectionStart ?? value.length;
  if (el.selectionStart !== el.selectionEnd) return null;

  let segStart = caret;
  while (segStart > 0 && value[segStart - 1] !== "," && value[segStart - 1] !== "\n") segStart--;
  let seg = value.slice(segStart, caret);
  let end = caret;

  // trailing weight of the *current* item, e.g. "(long_hair:1.2)" typed to the end
  const weight = seg.match(/::?\s*-?\d*\.?\d+\s*[)\]}]*$/);
  if (weight) {
    seg = seg.slice(0, seg.length - weight[0].length);
    end -= weight[0].length;
  }

  // leading wrappers: "(", "((", "[ ", ...
  const lead = seg.length - seg.replace(/^[\s([{]+/, "").length;
  seg = seg.slice(lead);

  // a closing bracket that has no opener inside the item belongs to an outer wrapper
  let extra = 0;
  while (seg.length && ")]}".includes(seg[seg.length - 1])) {
    const closeCh = seg[seg.length - 1];
    const openCh = closeCh === ")" ? "(" : closeCh === "]" ? "[" : "{";
    const opens = seg.split(openCh).length - 1;
    const closes = seg.split(closeCh).length - 1;
    if (closes <= opens) break;
    seg = seg.slice(0, -1);
    extra++;
  }
  end -= extra;

  // caret in the middle of a word: swallow the rest of the word
  while (end < value.length && WORD_CHAR.test(value[end])) end++;

  const text = seg.replace(/\\/g, "").trim();
  if (!text) return null;

  return { start: segStart + lead, end, text };
}

function insertText(el, text, start, end) {
  el.focus();
  el.setSelectionRange(start, end);
  let ok = false;
  try {
    ok = document.execCommand("insertText", false, text);
  } catch (e) {
    ok = false;
  }
  if (!ok) {
    el.setRangeText(text, start, end, "end");
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }
  el.setSelectionRange(start + text.length, start + text.length);
}

/* ----------------------------------------------------------------- lookup */

async function lookup(q) {
  const id = ++state.reqId;
  try {
    const res = await fetch(`${API}/search?q=${encodeURIComponent(q)}&limit=${CONF.limit}`);
    if (!res.ok) return null;
    const data = await res.json();
    if (id !== state.reqId) return null;
    return data.tags ?? [];
  } catch (e) {
    console.warn("[TagAutocomplete] search failed", e);
    return null;
  }
}

async function openFor(el, token) {
  state.textarea = el;
  state.token = token;
  const tags = await lookup(token.text);
  if (tags === null) return;
  if (!state.textarea || state.textarea.value.slice(token.start, token.end) !== token.text) return;
  state.items = tags;
  state.index = 0;
  state.open = true;
  render();
}

function close() {
  state.open = false;
  state.items = [];
  state.index = 0;
  state.token = null;
  if (dropEl) dropEl.style.display = "none";
}

function move(delta) {
  if (!state.items.length) return;
  const n = state.items.length;
  state.index = (state.index + delta + n) % n;
  render();
}

function accept(idx = state.index) {
  const item = state.items[idx];
  const el = state.textarea;
  if (!item || !el) return void close();

  let text = item.name;
  if (CONF.spaceInsteadOfUnderscore) text = text.replace(/_/g, " ");
  if (CONF.appendComma) text += ", ";

  const { start, end } = state.token ?? { start: el.selectionStart, end: el.selectionEnd };
  close();
  insertText(el, text, start, end);
}

/* ------------------------------------------------------------ event hooks */

function isTarget(el) {
  if (!(el instanceof HTMLTextAreaElement)) return false;
  if (el.classList.contains("comfy-multiline-input")) return true;
  // some custom nodes build their own textareas inside the graph canvas
  return !!el.closest(".litegraph, .graph-canvas, [data-testid='graph-canvas']");
}

function otherAutocompleteVisible() {
  const el = document.querySelector(".pysssss-autocomplete");
  if (!el) return false;
  const cs = getComputedStyle(el);
  return cs.display !== "none" && cs.visibility !== "hidden" && el.childElementCount > 0;
}

let debounceTimer = null;

function onKeyDown(e) {
  if (!CONF.enabled) return;
  if (e.isComposing || e.keyCode === 229) return; // IME
  const el = e.target;
  if (!isTarget(el)) return;

  if (state.open && el === state.textarea) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      e.stopPropagation();
      return move(1);
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      e.stopPropagation();
      return move(-1);
    }
    if (e.key === "Tab" || e.key === "Enter") {
      e.preventDefault();
      e.stopPropagation();
      return accept();
    }
    if (e.key === "Escape") {
      e.stopPropagation();
      return close();
    }
  }

  if (e.key === "Tab" && !e.ctrlKey && !e.altKey && !e.metaKey) {
    if (otherAutocompleteVisible()) return; // let pysssss' autocomplete win
    const token = tokenAt(el);
    if (!token || token.text.length < CONF.minChars) return;
    e.preventDefault();
    e.stopPropagation();
    indexInto(el, token);
  }
}

const indexing = new Set();

async function indexInto(el, token) {
  if (indexing.has(el)) return;
  indexing.add(el);
  try {
    const tags = await lookup(token.text);
    if (!tags) return;
    state.textarea = el;
    state.token = token;
    state.items = tags;
    state.index = 0;
    state.open = true;
    render(); // empty list still renders "没有匹配的标签" so Tab gives feedback
  } finally {
    indexing.delete(el);
  }
}

function onInput(e) {
  if (!CONF.enabled) return;
  const el = e.target;
  if (!isTarget(el)) return;

  if (state.open && el !== state.textarea) close();

  clearTimeout(debounceTimer);
  debounceTimer = setTimeout(() => {
    if (state.open && el === state.textarea) {
      const token = tokenAt(el);
      if (!token) return close();
      state.token = token;
      if (token.text.length < CONF.minChars) return close();
      lookup(token.text).then((tags) => {
        if (!tags || state.textarea !== el) return;
        if (!state.open) return;
        state.items = tags;
        state.index = 0;
        render();
      });
      return;
    }
    if (CONF.autoPopup && !otherAutocompleteVisible()) {
      const token = tokenAt(el);
      if (!token || token.text.length < CONF.minChars) return;
      // don't pop up right after a freshly inserted tag
      if (token.text.endsWith(",")) return;
      indexInto(el, token);
    }
  }, CONF.debounce);
}

function onFocusOut(e) {
  if (state.textarea && e.target === state.textarea) {
    setTimeout(() => {
      if (document.activeElement !== state.textarea) close();
    }, 120);
  }
}

function onPointerDown(e) {
  if (!state.open) return;
  if (dropEl && dropEl.contains(e.target)) return;
  if (e.target === state.textarea) return;
  close();
}

function onScrollOrResize() {
  if (state.open) close();
}

/* ---------------------------------------------------------------- install */

async function healthCheck() {
  try {
    const res = await fetch(`${API}/stats`);
    const s = await res.json();
    if (s.error) {
      console.warn("[TagAutocomplete]", s.error);
      app.extensionManager?.toast?.add({
        severity: "warn",
        summary: "Tag Autocomplete",
        detail: "标签库未构建：请运行 python scripts/build_db.py <tag dump> 后重启 ComfyUI",
        life: 12000,
      });
      return;
    }
    console.log(
      `[TagAutocomplete] ready - ${s.total.toLocaleString()} tags` +
        ` (substring index: ${s.substring_index ? "yes" : "no"})`
    );
  } catch (e) {
    console.warn("[TagAutocomplete] backend not reachable", e);
  }
}

injectStyle();

app.registerExtension({
  name: "ComfyUI.TagAutocomplete",
  async setup() {
    registerSettings();
    document.addEventListener("keydown", onKeyDown, true);
    document.addEventListener("input", onInput, true);
    document.addEventListener("focusout", onFocusOut, true);
    document.addEventListener("mousedown", onPointerDown, true);
    window.addEventListener("resize", onScrollOrResize, true);
    document.addEventListener("scroll", onScrollOrResize, true);
    healthCheck();
  },
});
