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
  // Each node keeps one colour on every page, from the number in its name.
  function colour(nodeId) {
    // An address has no node number, so it gets the neutral colour.
    if (String(nodeId || "").includes(".")) return "var(--tblr-secondary-color)";
    const n = Number(String(nodeId || "").replace(/\D/g, ""));
    return n ? `var(--n${((n - 1) % NODE_COLOURS) + 1})` : "var(--tblr-secondary-color)";
  }
  function nodeMark(name, options = {}) {
    const mark = el("span", null, "bx-node" + (options.down ? " off" : ""));
    const dot = el("span", null, "bx-dot");
    dot.style.background = colour(name);
    if (!options.down) mark.style.borderColor = colour(name);
    mark.append(dot, name || "–");
    for (const tag of options.tags || []) mark.append(el("span", tag, "bx-tag " + tag.toLowerCase()));
    if (options.down) mark.append(el("span", "DOWN", "bx-tag down"));
    return mark;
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

  window.App = { storageGet, storageSet, el, colour, nodeMark, time, shell, setLevel, live };
})();
