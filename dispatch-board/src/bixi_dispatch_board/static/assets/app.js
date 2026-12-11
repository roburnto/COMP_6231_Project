// Shared by the four pages: the header, the theme, present mode and small helpers.
(function () {
  const NODE_COLOURS = 6;
  const PAGES = [["/", "Dispatch board"], ["/demo", "Demo console"], ["/cluster", "Cluster"], ["/agents", "Agents"]];

  function storageGet(key) {
    try { return localStorage.getItem(key) || ""; } catch (error) { return ""; }
  }
  function storageSet(key, value) {
    try { localStorage.setItem(key, value); } catch (error) { /* Only a convenience. */ }
  }
  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = text;
    if (className) node.className = className;
    return node;
  }
  // Friendly node names, so a projected page never shows an address, a hostname or a port.
  // Each board announces its node's address and label in node_registry, and setNodes records them.
  const names = { byId: {}, byAddress: {}, numbered: false };
  // A page shown to an audience names nodes by number only, ignoring each node's own label.
  function numberedNodes() {
    names.numbered = true;
    names.byId = {};
  }
  function setNodes(nodes) {
    for (const n of nodes || []) {
      const c = n.capabilities || {};
      if (c.label && !names.numbered) names.byId[n.node_id] = c.label;
      if (c.address) names.byAddress[c.address] = n.node_id;
    }
  }
  // A node ID or an address, as the node it belongs to: "node-2" or its address gives node-2.
  function nodeId(value) {
    const text = String(value || "");
    return names.byAddress[text] || text;
  }
  function label(value) {
    const id = nodeId(value);
    if (names.byId[id]) return names.byId[id];
    const match = /^node-(\d+)$/.exec(id);
    if (match) return `Node ${match[1]}`;
    // An address no node has announced yet, such as a node still joining.
    return /^[\d.:]+$|\./.test(id) ? "New node" : id;
  }
  // Takes addresses, hostnames, URLs and container names out of a message from the cluster.
  function scrub(text) {
    let out = String(text || "");
    for (const [address, id] of Object.entries(names.byAddress)) {
      const escaped = address.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      out = out.replace(new RegExp(escaped + "(:\\d+)?", "g"), label(id));
    }
    out = out.replace(/https?:\/\/\S+/g, "a node");
    out = out.replace(/comp6231-bixi-([a-z-]+?)-(\d+)\b/g, (_, service, n) => `${service} on ${label("node-" + n)}`);
    out = out.replace(/\b[\w-]+(\.[\w-]+)*\.ts\.net\b(:\d+)?/g, "a node");
    out = out.replace(/\b\d{1,3}(\.\d{1,3}){3}(:\d+)?\b/g, "a node");
    out = out.replace(/(^|\s)\/[\w./-]+/g, "$1a file");
    return out;
  }
  // Each node keeps one colour on every page, from the number in its name.
  function colour(value) {
    const id = nodeId(value);
    // An address has no node number, so it gets the neutral colour.
    if (id.includes(".")) return "var(--tblr-secondary-color)";
    const n = Number(id.replace(/\D/g, ""));
    return n ? `var(--n${((n - 1) % NODE_COLOURS) + 1})` : "var(--tblr-secondary-color)";
  }
  // A node's mark, from its ID or address, shown by its friendly name.
  function nodeMark(value, options = {}) {
    const mark = el("span", null, "bx-node" + (options.down ? " off" : ""));
    const dot = el("span", null, "bx-dot");
    dot.style.background = colour(value);
    if (!options.down) mark.style.borderColor = colour(value);
    mark.append(dot, value ? label(value) : "–");
    for (const tag of options.tags || []) mark.append(el("span", tag, "bx-tag " + tag.toLowerCase()));
    if (options.down) mark.append(el("span", "DOWN", "bx-tag down"));
    return mark;
  }
  // Who chose a trade or ordered a plan: a model, shown by its short name, or the rules.
  function decider(model) {
    const ai = Boolean(model) && model !== "rules";
    const badge = el("span", ai ? "AI" : "Rule", "bx-ai" + (ai ? "" : " rule"));
    badge.title = ai ? "The model picked this" : "The rules picked this";
    return badge;
  }
  function modelLabel(model) {
    return model ? String(model).split(/[:/]/).pop() : "";
  }
  // The agents' model use: totals across the cluster as figures, then one row per agent.
  function money(usd) {
    return usd === null || usd === undefined ? "–" : usd < 0.01 && usd > 0 ? "< $0.01" : `$${usd.toFixed(2)}`;
  }
  function percent(rate) {
    return rate === null || rate === undefined ? "–" : `${Math.round(rate * 100)}%`;
  }
  function wait(ms) {
    return ms === null || ms === undefined ? "–" : `${(ms / 1000).toFixed(1)} s`;
  }
  function aiFigures(ai) {
    const t = (ai && ai.totals) || {};
    const figure = (label, value, hint) => {
      const box = el("div", null, "col-6 col-md-3");
      box.append(el("div", label, "bx-label"), el("div", value, "bx-figure-sm"));
      if (hint) box.title = hint;
      return box;
    };
    const row = el("div", null, "row g-3");
    row.append(
      figure("Model calls a minute", ai ? String(t.calls_last_minute ?? 0) : "–", "Across every agent reporting now"),
      figure("Tokens a minute", ai ? Number(t.tokens_last_minute ?? 0).toLocaleString() : "–"),
      figure("Cost today", ai ? money(t.cost_usd) : "–"),
      figure("Fell back to rules", ai ? percent(t.fallback_rate) : "–",
        "Share of questions the rules answered because no model answered in time"));
    return row;
  }
  function aiTable(ai) {
    const table = el("table", null, "table table-sm table-vcenter card-table mb-0");
    const head = el("thead");
    const hr = el("tr");
    for (const [name, num] of [["Agent"], ["Model"], ["Calls/min", 1], ["Tokens/min", 1], ["Typical wait", 1],
      ["Cost today", 1], ["Rules fallback", 1]]) hr.append(el("th", name, num ? "num" : null));
    head.append(hr);
    const body = el("tbody");
    const agents = (ai && ai.agents) || [];
    if (!agents.length) {
      const td = el("td", ai ? "No model use recorded today" : "Model use can't be read right now", "bx-label");
      td.colSpan = 7;
      const tr = el("tr");
      tr.append(td);
      body.append(tr);
    }
    for (const a of agents) {
      const tr = el("tr", null, a.reporting ? null : "text-secondary");
      const who = el("td");
      who.append(nodeMark(a.agent));
      if (!a.reporting) who.append(el("span", " not reporting", "bx-label small"));
      const model = el("td");
      model.append(el("span", a.model ? modelLabel(a.model) : "–"));
      if (a.breaker_open) model.append(el("span", " paused after errors", "text-warn small"));
      tr.append(who, model,
        el("td", a.reporting ? String(a.calls_last_minute) : "–", "num"),
        el("td", a.reporting ? Number(a.tokens_last_minute).toLocaleString() : "–", "num"),
        el("td", wait(a.p50_ms), "num"), el("td", money(a.cost_usd), "num"),
        el("td", percent(a.fallback_rate), "num"));
      body.append(tr);
    }
    table.append(head, body);
    const box = el("div", null, "table-responsive");
    box.append(table);
    return box;
  }
  function time(iso) {
    return iso ? new Date(iso).toLocaleTimeString() : "–";
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-bs-theme", theme);
    const button = document.getElementById("bx-theme");
    if (button) button.textContent = theme === "dark" ? "Light" : "Dark";
  }
  function applyPresent(on) {
    document.body.classList.toggle("present", on);
    document.documentElement.classList.toggle("bx-present", on);
    const button = document.getElementById("bx-present");
    if (button) button.setAttribute("aria-pressed", String(on));
  }

  // The header: brand, the four pages, the board's read level, and the display switches.
  function shell(active) {
    const header = document.getElementById("shell");
    header.className = "bx-nav";
    const bar = el("div", null, "container-xl d-flex flex-wrap align-items-center gap-3 py-2");
    const brand = el("a", null, "bx-brand");
    brand.href = "/";
    brand.innerHTML = '<svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true">'
      + '<circle cx="13" cy="13" r="9" fill="none" stroke="currentColor" stroke-width="2.5" opacity=".35"/>'
      + '<circle cx="13" cy="4" r="3" fill="var(--n1)"/><circle cx="22" cy="13" r="3" fill="var(--n2)"/>'
      + '<circle cx="13" cy="22" r="3" fill="var(--n3)"/><circle cx="4" cy="13" r="3" fill="var(--n4)"/></svg>';
    brand.append("BIXI dispatch");
    const nav = el("nav", null, "nav gap-1");
    nav.setAttribute("aria-label", "Pages");
    for (const [path, label] of PAGES) {
      const link = el("a", label, "nav-link" + (path === active ? " active" : ""));
      link.href = path;
      if (path === active) link.setAttribute("aria-current", "page");
      nav.append(link);
    }
    const tools = el("div", null, "bx-tools ms-auto");
    const level = el("span", "–", "bx-level");
    level.id = "bx-level";
    level.title = "Consistency level of this board's latest reads";
    const present = el("button", "Present", "btn btn-outline-secondary btn-sm");
    present.id = "bx-present";
    present.type = "button";
    present.title = "Larger text for a projector";
    const theme = el("button", "Light", "btn btn-outline-secondary btn-sm");
    theme.id = "bx-theme";
    theme.type = "button";
    const live = el("span", "Connecting", "bx-live");
    live.id = "bx-live";
    live.setAttribute("role", "status");
    live.prepend(el("span", null, "bx-dot"));
    tools.append(live, el("span", "Reads at", "bx-label"), level, present, theme);
    bar.append(brand, nav, tools);
    header.replaceChildren(bar);

    applyTheme(storageGet("bixi-theme") || "dark");
    theme.addEventListener("click", () => {
      const next = document.documentElement.getAttribute("data-bs-theme") === "dark" ? "light" : "dark";
      storageSet("bixi-theme", next);
      applyTheme(next);
    });
    applyPresent(new URLSearchParams(location.search).has("present") || storageGet("bixi-present") === "1");
    present.addEventListener("click", () => {
      const on = !document.body.classList.contains("present");
      storageSet("bixi-present", on ? "1" : "");
      applyPresent(on);
    });
  }

  function setLevel(consistency, stale) {
    const level = document.getElementById("bx-level");
    if (!level) return;
    level.textContent = consistency ? consistency + (stale ? ", possibly stale" : "") : "–";
    level.className = "bx-level" + (consistency ? (stale ? " stale" : " ok") : "");
  }

  function setLive(state, text) {
    const live = document.getElementById("bx-live");
    if (!live) return;
    live.className = "bx-live " + state;
    live.lastChild.textContent = text;
  }

  // Each new snapshot is pushed by the board as it happens. While the stream is down, the page
  // falls back to asking every few seconds, and the stream reconnects by itself.
  function live(topics, onSnapshot, poll) {
    let connected = false;
    const source = new EventSource("/api/events?topics=" + topics.join(","));
    source.onopen = () => { connected = true; setLive("on", "Live"); };
    source.onerror = () => { connected = false; setLive("off", "Reconnecting"); };
    for (const topic of topics) {
      source.addEventListener(topic, event => {
        connected = true;
        setLive("on", "Live");
        onSnapshot(topic, JSON.parse(event.data));
      });
    }
    poll();
    setInterval(() => { if (!connected) poll(); }, 3000);
  }

  // The theme is set before the page paints, so a dark page never flashes white.
  document.documentElement.setAttribute("data-bs-theme", storageGet("bixi-theme") || "dark");

  window.App = { storageGet, storageSet, el, colour, nodeMark, time, shell, setLevel, live, setNodes, numberedNodes, nodeId, label, scrub,
    decider, modelLabel, aiFigures, aiTable };
})();
