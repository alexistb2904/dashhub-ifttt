const { html, hooks, state, editing, now, registerWidget, Icon, Key, Feed, Empty, run, openSheet, closeSheet, t, locale, TextField } = window.DashHub;
const { useState, useEffect } = hooks;

const SWATCHES = ["#ff3b30", "#ff8a3d", "#ffd60a", "#34c759", "#32d3e6", "#3478f6", "#af52de", "#ffffff"];
const ICONS = { light: "lightbulb", plug: "plug", fan: "windy", shade: "window", garage: "garage", lock: "lock", thermostat: "thermometer",
  tv: "tv", speaker: "speaker", vacuum: "bot" };
const TOGGLES = ["light", "plug", "fan", "tv", "speaker"];

const link = () => state.value.ifttt ?? {};
const devState = (base) => state.value.ifttt_devices?.[base] ?? {};
const act = (w, name, params) => !editing.value && run(w, `ifttt.${name}`, params);
const cmd = (w, command, value = "") => act(w, "device", { event: w.event, command, value: String(value) });
const fmt = (n, digits = 1) => Number(n).toLocaleString(locale(), { maximumFractionDigits: digits });
const listOf = (v) => (Array.isArray(v) ? v : String(v ?? "").split("\n")).map((s) => String(s.value ?? s).trim()).filter(Boolean);
const pretty = (name) => String(name).replace(/[_-]+/g, " ").replace(/^\w/, (c) => c.toUpperCase());
const slug = (text) => String(text).trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");

function ago(at) {
  const s = Math.max(0, now() - at);
  if (s < 60) return t("ifttt.just_now");
  if (s < 3600) return t("ifttt.n_min_ago", { n: Math.floor(s / 60) });
  if (s < 86400) return t("ifttt.n_h_ago", { n: Math.floor(s / 3600) });
  return new Date(at * 1000).toLocaleDateString(locale(), { day: "numeric", month: "short" });
}

function lastSent(event) {
  const log = state.value.ifttt_log ?? [];
  for (let i = log.length - 1; i >= 0; i--) if (log[i].event === event) return log[i];
  return null;
}

function useMinute() {
  const [, tick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => tick((n) => n + 1), 30000);
    return () => clearInterval(timer);
  }, []);
}

function onRelease(open) {
  const done = (ev) => {
    removeEventListener("pointerup", done);
    removeEventListener("pointercancel", done);
    if (ev.type === "pointerup") open();
  };
  addEventListener("pointerup", done);
  addEventListener("pointercancel", done);
}

function NoKey() {
  return html`<${Empty} icon="bolt" title=${t("ifttt.no_key")} hint=${t("ifttt.no_key_hint")} />`;
}

// Device

function commandsOf(w) {
  const kind = w.kind ?? "light";
  const modes = listOf(w.modes).length > 0;
  const level = w.dim ? ["level"] : [];
  return {
    light: ["on", "off", ...level, ...(w.color ? ["color"] : [])],
    plug: ["on", "off"],
    fan: ["on", "off", ...level],
    shade: ["open", "close", "stop", ...level],
    garage: ["open", "close"],
    lock: ["lock", "unlock"],
    thermostat: ["temp", "on", "off"],
    tv: ["on", "off", "volume_up", "volume_down", "mute", "channel_up", "channel_down", "play", "pause"],
    speaker: ["on", "off", "volume_up", "volume_down", "mute", "play", "pause"],
    vacuum: ["start", "pause", "dock"],
  }[kind].concat(modes ? ["mode"] : []);
}

function describe(w, d) {
  const kind = w.kind ?? "light";
  if (kind === "thermostat") {
    const parts = [d.mode, d.temp !== undefined && `${fmt(d.temp)}°`, d.current !== undefined && t("ifttt.now_n", { n: `${fmt(d.current)}°` })];
    return parts.filter(Boolean).join(", ");
  }
  if (kind === "lock") return d.locked === undefined ? "" : t(d.locked ? "ifttt.s_locked" : "ifttt.s_unlocked");
  if (kind === "shade" || kind === "garage") {
    if (d.level !== undefined && kind === "shade" && d.open !== false) return t("ifttt.n_percent", { n: d.level });
    return d.open === undefined ? "" : t(d.open ? "ifttt.s_open" : "ifttt.s_closed");
  }
  if (kind === "vacuum") return d.running === undefined ? "" : t(d.running ? "ifttt.s_cleaning" : "ifttt.s_docked");
  if (d.on === undefined) return d.state ? String(d.state) : "";
  if (!d.on) return t("ifttt.s_off");
  if (d.level !== undefined && w.dim) return t("ifttt.n_percent", { n: d.level });
  return d.mode ? String(d.mode) : t("ifttt.s_on");
}

const lit = (w, d) => Boolean(d.on || d.open || d.locked === false || d.running || d.playing);

function Device({ w }) {
  if (!link().ready) return html`<${NoKey} />`;
  if (!w.event) return html`<${Empty} icon="lightbulb" title=${t("ifttt.name_the_events")} hint=${t("ifttt.in_the_editor")} />`;
  const d = devState(w.event);
  const kind = w.kind ?? "light";
  const name = w.name || pretty(w.event);
  const text = describe(w, d);
  const sheet = () => openSheet(DeviceSheet, { w });
  const tap = TOGGLES.includes(kind) ? () => cmd(w, "toggle") : kind === "vacuum" ? () => cmd(w, d.running ? "dock" : "start") : sheet;
  return html`
    <${Key} class="if-tile" active=${lit(w, d)} label=${text ? `${name}, ${text}` : name} onPress=${tap} onHold=${() => onRelease(sheet)}>
      <${Icon} name=${w.icon || ICONS[kind]} size=${30} />
      <span class="key-label">${name}</span>
      ${text && html`<span class="if-state">${text}</span>`}
    <//>`;
}

function Range({ label, value, min = 0, max = 100, step = 1, show, onSet }) {
  const [local, setLocal] = useState(null);
  const shown = local ?? value ?? min;
  return html`
    <label class="if-range">
      <span class="if-range-head"><span>${label}</span><span>${show(shown)}</span></span>
      <input type="range" min=${min} max=${max} step=${step} value=${shown}
        style=${{ "--v": `${max > min ? ((shown - min) / (max - min)) * 100 : 0}%` }}
        onInput=${(ev) => setLocal(Number(ev.currentTarget.value))}
        onChange=${(ev) => { onSet(Number(ev.currentTarget.value)); setTimeout(() => setLocal(null), 1500); }} />
    </label>`;
}

function Button({ icon, text, on, onClick, wide }) {
  return html`
    <button class="if-btn${on ? " on" : ""}${wide ? " wide" : ""}" aria-pressed=${on === undefined ? undefined : Boolean(on)} onClick=${onClick}>
      ${icon && html`<${Icon} name=${icon} size=${22} />`}<span>${text}</span>
    </button>`;
}

function Row({ w, items, d }) {
  return html`<div class="if-row">${items.map(([command, icon, on]) => html`
    <${Button} key=${command} icon=${icon} text=${t(`ifttt.c_${command}`)} on=${on?.(d)} onClick=${() => cmd(w, command)} />`)}</div>`;
}

function DeviceSheet({ w }) {
  const d = devState(w.event);
  const kind = w.kind ?? "light";
  const modes = listOf(w.modes);
  const temp = d.temp ?? 20;
  const power = html`<${Row} w=${w} d=${d} items=${[["on", "power", (x) => x.on === true], ["off", "power", (x) => x.on === false]]} />`;
  const level = (label) => w.dim && html`<${Range} label=${label} value=${d.level ?? 50} show=${(v) => t("ifttt.n_percent", { n: v })}
    onSet=${(v) => cmd(w, "level", v)} />`;
  let body;
  switch (kind) {
    case "shade":
      body = html`<${Row} w=${w} d=${d} items=${[["open", "chevron-up", (x) => x.open === true], ["stop", "stop"], ["close", "chevron-down", (x) => x.open === false]]} />
        ${level(t("ifttt.position"))}`;
      break;
    case "garage":
      body = html`<${Row} w=${w} d=${d} items=${[["open", "chevron-up", (x) => x.open === true], ["close", "chevron-down", (x) => x.open === false]]} />`;
      break;
    case "lock":
      body = html`<${Row} w=${w} d=${d} items=${[["lock", "lock", (x) => x.locked === true], ["unlock", "lock-open", (x) => x.locked === false]]} />`;
      break;
    case "thermostat":
      body = html`
        <div class="if-stepper big">
          <button class="if-round" aria-label=${t("ifttt.cooler")} onClick=${() => cmd(w, "temp", temp - 0.5)}><${Icon} name="minus" size=${24} /></button>
          <span class="if-target">
            <span class="if-target-now">${fmt(temp)}°</span>
            ${d.current !== undefined && html`<span class="if-target-sub">${t("ifttt.now_n", { n: `${fmt(d.current)}°` })}</span>`}
          </span>
          <button class="if-round" aria-label=${t("ifttt.warmer")} onClick=${() => cmd(w, "temp", temp + 0.5)}><${Icon} name="plus" size=${24} /></button>
        </div>
        ${power}`;
      break;
    case "tv":
    case "speaker":
      body = html`
        ${power}
        <${Row} w=${w} d=${d} items=${[["volume_down", "minus"], ["mute", "volume-off", (x) => x.muted], ["volume_up", "plus"]]} />
        ${kind === "tv" && html`<${Row} w=${w} d=${d} items=${[["channel_down", "chevron-down"], ["channel_up", "chevron-up"]]} />`}
        <${Row} w=${w} d=${d} items=${[["play", "play", (x) => x.playing === true], ["pause", "pause", (x) => x.playing === false]]} />`;
      break;
    case "vacuum":
      body = html`<${Row} w=${w} d=${d} items=${[["start", "play", (x) => x.running === true], ["pause", "pause"], ["dock", "home", (x) => x.running === false]]} />`;
      break;
    default:
      body = html`
        ${power}
        ${level(t(kind === "fan" ? "ifttt.speed" : "ifttt.brightness"))}
        ${w.color && kind === "light" && html`
          <div class="if-group" role="group" aria-label=${t("ifttt.color")}>
            <span class="if-group-title">${t("ifttt.color")}</span>
            <div class="if-chips">
              ${SWATCHES.map((c) => html`<button key=${c} class="if-swatch${d.color === c ? " on" : ""}" style=${{ background: c }} aria-label=${c}
                onClick=${() => cmd(w, "color", c)} />`)}
            </div>
          </div>`}`;
  }
  return html`
    <div class="sheet-body if-sheet">
      <h2 class="sheet-title">${w.name || pretty(w.event)}</h2>
      <p class="sheet-sub">${[describe(w, d), d.at && ago(d.at)].filter(Boolean).join(" · ")}</p>
      <div class="if-controls">
        ${body}
        ${modes.length > 0 && html`
          <div class="if-group" role="group" aria-label=${t("ifttt.mode")}>
            <span class="if-group-title">${t("ifttt.mode")}</span>
            <div class="if-chips">${modes.map((m) => html`<${Button} key=${m} text=${m} on=${d.mode === m} onClick=${() => cmd(w, "mode", m)} />`)}</div>
          </div>`}
        <details class="if-help">
          <summary>${t("ifttt.applets_to_create")}</summary>
          <p>${t("ifttt.applets_to_create_hint")}</p>
          <ul>${commandsOf(w).map((c) => html`<li key=${c}><code>${w.event}_${c}</code>${t(`ifttt.v_${c}`, {}) !== `ifttt.v_${c}` && html` · ${t(`ifttt.v_${c}`)}`}</li>`)}</ul>
        </details>
      </div>
    </div>`;
}

// Applet board

function entries(w) {
  return listOf(w.events).map((line) => {
    const [a, b] = line.split(/\s*[:=]\s*/);
    const event = (b ?? a).trim();
    return { label: b ? a.trim() : pretty(event), event };
  }).filter((e) => /^[A-Za-z0-9_-]+$/.test(e.event));
}

function Board({ w }) {
  useMinute();
  const [hit, setHit] = useState(null);
  if (!link().ready) return html`<${NoKey} />`;
  const list = entries(w);
  if (!list.length) return html`<${Empty} icon="grid" title=${t("ifttt.add_applets")} hint=${t("ifttt.add_applets_hint")} />`;
  const fire = (e) => {
    act(w, "trigger", { event: e.event });
    setHit(e.event);
    setTimeout(() => setHit(null), 1200);
  };
  return html`
    <div class="if-board" data-noswipe>
      ${list.map((e) => {
        const last = lastSent(e.event);
        const failed = last && !last.ok;
        return html`
          <${Key} key=${e.event} class="if-applet${failed ? " failed" : ""}" active=${hit === e.event} label=${e.label}
            onPress=${() => fire(e)} onHold=${() => onRelease(() => openSheet(SendSheet, { w, event: e.event, label: e.label }))}>
            <${Icon} name=${hit === e.event ? "check" : failed ? "alert" : w.icon || "bolt"} size=${24} />
            <span class="key-label">${e.label}</span>
            <span class="if-state">${last ? (failed ? t("ifttt.failed") : ago(last.at)) : ""}</span>
          <//>`;
      })}
    </div>`;
}

function SendSheet({ w, event, label }) {
  const [values, setValues] = useState(["", "", ""]);
  const set = (i) => (text) => setValues(values.map((v, j) => (i === j ? text : v)));
  return html`
    <div class="sheet-body if-sheet">
      <h2 class="sheet-title">${label}</h2>
      <p class="sheet-sub"><code>${event}</code></p>
      <form class="if-controls" onSubmit=${(ev) => {
        ev.preventDefault();
        act(w, "trigger", { event, value1: values[0], value2: values[1], value3: values[2] });
        closeSheet();
      }}>
        ${values.map((v, i) => html`<${TextField} key=${i} value=${v} label=${t(`ifttt.value${i + 1}`)} placeholder=${t(`ifttt.value${i + 1}`)} onInput=${set(i)} />`)}
        <${Button} wide icon="send" text=${t("ifttt.send")} />
      </form>
    </div>`;
}

// Modes

function Modes({ w }) {
  if (!link().ready) return html`<${NoKey} />`;
  const base = w.event || "home_mode";
  const modes = listOf(w.modes ?? ["Home", "Away", "Night"]);
  const current = link().modes?.[base];
  const icon = (m) => ({ home: "home", away: "walk", night: "moon", sleep: "moon", vacation: "rocket", movie: "film", work: "monitor" })[slug(m)] ?? "home";
  return html`
    <div class="if-modes" role="radiogroup" aria-label=${t("ifttt.home_modes")} data-noswipe>
      ${modes.map((m) => html`
        <button key=${m} role="radio" aria-checked=${m === current} class="if-mode${m === current ? " on" : ""}"
          onClick=${() => act(w, "mode", { event: base, mode: m })}>
          <${Icon} name=${icon(m)} size=${22} /><span>${m}</span>
        </button>`)}
    </div>`;
}

// Message

function Send({ w }) {
  const [text, setText] = useState("");
  const [sent, setSent] = useState(false);
  if (!link().ready) return html`<${NoKey} />`;
  if (!w.event) return html`<${Empty} icon="send" title=${t("ifttt.pick_an_event")} hint=${t("ifttt.in_the_editor")} />`;
  const go = (value) => {
    if (!String(value).trim()) return;
    act(w, "trigger", { event: w.event, value1: String(value).trim() });
    setText("");
    setSent(true);
    setTimeout(() => setSent(false), 1500);
  };
  const quick = listOf(w.quick);
  return html`
    <div class="if-send">
      <span class="value-head"><${Icon} name="send" size=${18} /><span>${w.title || pretty(w.event)}</span></span>
      ${quick.length > 0 && html`
        <div class="if-quick" data-noswipe>
          ${quick.map((q) => html`<button key=${q} class="if-btn" onClick=${() => go(q)}>${q}</button>`)}
        </div>`}
      <form class="if-send-row" onSubmit=${(ev) => { ev.preventDefault(); go(text); }}>
        <${TextField} value=${text} placeholder=${t("ifttt.write_something")} label=${t("ifttt.message")} disabled=${editing.value} onInput=${setText} />
        <button class="if-round${sent ? " on" : ""}" aria-label=${t("ifttt.send")}><${Icon} name=${sent ? "check" : "send"} size=${22} /></button>
      </form>
    </div>`;
}

// Values received from IFTTT

function Values({ w }) {
  const s = link();
  const vars = s.vars ?? {};
  const names = listOf(w.names).map(slug);
  const shown = (names.length ? names : Object.keys(vars)).filter((n) => vars[n] !== undefined && vars[n] !== null);
  if (!shown.length) {
    return html`<${Empty} icon="chart" title=${t("ifttt.no_values")} hint=${s.inbox ? t("ifttt.no_values_hint") : t("ifttt.turn_on_receiving")} />`;
  }
  return html`
    <div class="if-values" data-noswipe>
      ${shown.map((n) => html`
        <div key=${n} class="if-val">
          <span class="if-val-name">${pretty(n)}</span>
          <span class="if-val-text">${typeof vars[n] === "number" ? fmt(vars[n], 2) : typeof vars[n] === "boolean" ? t(vars[n] ? "ifttt.yes" : "ifttt.no") : String(vars[n])}</span>
        </div>`)}
    </div>`;
}

function Inbox() {
  const s = link();
  return html`<${Feed} items=${state.value.ifttt_feed}
    empty=${{ icon: "bell", title: t("ifttt.nothing_yet"), hint: s.inbox ? t("ifttt.inbox_hint") : t("ifttt.turn_on_receiving") }} />`;
}

registerWidget("ifttt.device", Device);
registerWidget("ifttt.board", Board);
registerWidget("ifttt.modes", Modes);
registerWidget("ifttt.send", Send);
registerWidget("ifttt.values", Values);
registerWidget("ifttt.inbox", Inbox);
