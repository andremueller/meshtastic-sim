"""Self-contained interactive HTML visualization of a simulation result.

No third-party dependencies: the report embeds the scenario data and renders
an SVG map with vanilla JavaScript, so it works offline in any modern browser.
"""

from __future__ import annotations

import json

from .models import Scenario
from .simulation import SimulationResult

_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>meshtastic-sim report</title>
<style>
  :root {
    color-scheme: light dark;
    --bg: #0f1115;
    --panel: #171a21;
    --panel-2: #1e222b;
    --fg: #e6e8ee;
    --muted: #9aa2b1;
    --border: #2c313c;
    --accent: #6ea8fe;
    --ok: #4ade80;
    --warn: #fbbf24;
    --bad: #f87171;
  }
  @media (prefers-color-scheme: light) {
    :root {
      --bg: #f6f7f9;
      --panel: #ffffff;
      --panel-2: #f0f2f5;
      --fg: #1b1f27;
      --muted: #5b6472;
      --border: #d8dce3;
      --accent: #2563eb;
      --ok: #15803d;
      --warn: #b45309;
      --bad: #b91c1c;
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--fg);
    font: 14px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif;
  }
  header {
    padding: 18px 22px;
    border-bottom: 1px solid var(--border);
  }
  h1 { font-size: 18px; margin: 0 0 4px; }
  header .meta { color: var(--muted); }
  header .model {
    margin-top: 8px;
    padding: 8px 10px;
    border: 1px solid var(--border);
    border-left: 3px solid var(--warn);
    border-radius: 4px;
    background: var(--panel);
    color: var(--muted);
    max-width: 900px;
  }
  main {
    display: grid;
    grid-template-columns: minmax(0, 2fr) minmax(300px, 1fr);
    gap: 18px;
    padding: 18px 22px 32px;
    align-items: start;
  }
  @media (max-width: 900px) {
    main { grid-template-columns: minmax(0, 1fr); }
  }
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 14px;
  }
  .card h2 { font-size: 14px; margin: 0 0 10px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); }
  svg { display: block; width: 100%; height: auto; background: var(--panel-2); border-radius: 6px; }
  .legend { display: flex; flex-wrap: wrap; gap: 16px; margin-top: 10px; color: var(--muted); font-size: 12px; }
  .legend span { display: inline-flex; align-items: center; gap: 6px; }
  .swatch { width: 22px; height: 3px; border-radius: 2px; background: var(--muted); }
  .swatch.ok { background: var(--ok); }
  .swatch.bad { background: repeating-linear-gradient(90deg, var(--bad) 0 6px, transparent 6px 10px); }
  .tooltip {
    position: fixed;
    pointer-events: none;
    background: var(--panel);
    color: var(--fg);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 8px 10px;
    font-size: 12px;
    white-space: pre-line;
    box-shadow: 0 6px 20px rgb(0 0 0 / .25);
    display: none;
    z-index: 10;
  }
  .link { fill: none; stroke-width: 1.6; }
  .link.connected { stroke: var(--ok); }
  .link.disconnected { stroke: var(--bad); stroke-dasharray: 6 4; opacity: .8; }
  .link.dim { opacity: .12; }
  .link:hover { stroke-width: 3; opacity: 1; }
  .link-hit { fill: none; stroke: transparent; stroke-width: 16; pointer-events: stroke; }
  .node circle { stroke: var(--border); stroke-width: 2; cursor: pointer; }
  .node text { fill: var(--fg); font-size: 12px; paint-order: stroke; stroke: var(--panel-2); stroke-width: 3px; }
  .node.selected circle { fill: var(--accent); stroke: var(--accent); stroke-width: 3; }
  .node.relay-0 circle { fill: var(--ok); }
  .node.relay-1 circle { fill: var(--warn); }
  .node.relay-2 circle { fill: var(--bad); }
  .node.unreachable circle { fill: var(--muted); }
  .node.unreachable { opacity: .55; }
  .controls { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; }
  .controls label { color: var(--muted); }
  select {
    background: var(--panel-2);
    color: var(--fg);
    border: 1px solid var(--border);
    border-radius: 5px;
    padding: 5px 8px;
    font: inherit;
  }
  ul { list-style: none; margin: 0; padding: 0; }
  li { padding: 6px 0; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; gap: 10px; }
  li:last-child { border-bottom: 0; }
  li .count { color: var(--muted); font-variant-numeric: tabular-nums; }
  .empty { color: var(--muted); font-style: italic; }
  .clusters li { display: block; font-family: ui-monospace, "SFMono-Regular", monospace; font-size: 12px; }
</style>
</head>
<body>
<header>
  <h1 id="title">meshtastic-sim report</h1>
  <div class="meta" id="meta"></div>
  <div class="model" id="model"></div>
</header>
<main>
  <section class="card">
    <div class="controls">
      <label for="source">Reachability from</label>
      <select id="source"></select>
    </div>
    <svg id="map" viewBox="0 0 900 620" role="img" aria-label="Node map with directed radio links"></svg>
    <div class="legend">
      <span><i class="swatch ok"></i> connected</span>
      <span><i class="swatch bad"></i> below sensitivity</span>
      <span><i class="swatch" style="background: var(--accent)"></i> selected source</span>
      <span><i class="swatch" style="background: var(--ok)"></i> direct</span>
      <span><i class="swatch" style="background: var(--warn)"></i> 1 relay</span>
      <span><i class="swatch" style="background: var(--bad)"></i> 2+ relays</span>
    </div>
  </section>
  <div style="display: grid; gap: 18px;">
    <section class="card">
      <h2>Reachable within hop limit</h2>
      <ul id="reachable"></ul>
    </section>
    <section class="card">
      <h2>Mutual-link clusters</h2>
      <ul class="clusters" id="clusters"></ul>
    </section>
    <section class="card">
      <h2>Links</h2>
      <ul id="link-list"></ul>
    </section>
  </div>
</main>
<div class="tooltip" id="tooltip"></div>
<script id="scenario-data" type="application/json">__SCENARIO_JSON__</script>
<script>
"use strict";
const data = JSON.parse(document.getElementById("scenario-data").textContent);
const NS = "http://www.w3.org/2000/svg";
const W = 900, H = 620, PAD = 70;

const fmt = (value, digits) => Number(value).toFixed(digits);
const relayLabel = (count) => count === 0 ? "direct" : count === 1 ? "1 relay" : `${count} relays`;

document.getElementById("meta").textContent =
  `${data.nodes.length} nodes · ${fmt(data.radio.frequency_mhz, 1)} MHz · hop limit ${data.hop_limit}`;
document.getElementById("model").textContent =
  `Model: ${data.model.propagation} (${data.model.note})`;

const title = document.getElementById("title");
title.textContent = `meshtastic-sim — ${data.nodes.length}-node scenario`;

const svg = document.getElementById("map");
const tooltip = document.getElementById("tooltip");
const nodeLabel = new Map(data.nodes.map((node) => [node.id, node]));

const latMin = Math.min(...data.nodes.map((n) => n.lat));
const latMax = Math.max(...data.nodes.map((n) => n.lat));
const lonMin = Math.min(...data.nodes.map((n) => n.lon));
const lonMax = Math.max(...data.nodes.map((n) => n.lon));
const lonScale = Math.cos(((latMin + latMax) / 2) * Math.PI / 180);
const spanX = Math.max((lonMax - lonMin) * lonScale, 1e-9);
const spanY = Math.max(latMax - latMin, 1e-9);
const scale = Math.min((W - 2 * PAD) / spanX, (H - 2 * PAD) / spanY);
const offsetX = (W - spanX * scale) / 2;
const offsetY = (H - spanY * scale) / 2;

function position(node) {
  return {
    x: offsetX + (node.lon - lonMin) * lonScale * scale,
    y: offsetY + (latMax - node.lat) * scale,
  };
}

function element(tag, attrs, parent) {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  (parent || svg).appendChild(node);
  return node;
}

function showTooltip(event, text) {
  tooltip.textContent = text;
  tooltip.style.display = "block";
  tooltip.style.left = `${event.clientX + 14}px`;
  tooltip.style.top = `${event.clientY + 14}px`;
}
function hideTooltip() { tooltip.style.display = "none"; }

const defs = element("defs", {});
for (const [id, color] of [["arrow-ok", "var(--ok)"], ["arrow-bad", "var(--bad)"]]) {
  const marker = element("marker", {
    id, viewBox: "0 0 10 10", refX: "9", refY: "5",
    markerWidth: "5", markerHeight: "5", orient: "auto-start-reverse",
  }, defs);
  element("path", { d: "M0,0 L10,5 L0,10 z", fill: color }, marker);
}

const linkPaths = [];
for (const link of data.links) {
  const a = position(nodeLabel.get(link.tx));
  const b = position(nodeLabel.get(link.rx));
  const dx = b.x - a.x, dy = b.y - a.y;
  const length = Math.hypot(dx, dy) || 1;
  const ux = dx / length, uy = dy / length;
  const startX = a.x + ux * 11, startY = a.y + uy * 11;
  const endX = b.x - ux * 13, endY = b.y - uy * 13;
  const bend = (link.tx < link.rx ? 1 : -1) * Math.max(8, length * 0.05);
  const cx = (startX + endX) / 2 + -uy * bend;
  const cy = (startY + endY) / 2 + ux * bend;
  const path = element("path", {
    d: `M ${startX} ${startY} Q ${cx} ${cy} ${endX} ${endY}`,
    class: `link ${link.connected ? "connected" : "disconnected"}`,
    "marker-end": link.connected ? "url(#arrow-ok)" : "url(#arrow-bad)",
    "data-tx": link.tx,
    "data-rx": link.rx,
  });
  const detail =
    `${link.tx} → ${link.rx}\n` +
    `${fmt(link.distance_m / 1000, 1)} km · loss ${fmt(link.path_loss_db, 1)} dB\n` +
    `rx ${fmt(link.rx_power_dbm, 1)} dBm · margin ${fmt(link.margin_db, 1)} dB\n` +
    `${link.connected ? "connected" : "below sensitivity"}` +
    (link.terrain_loss_db > 0 ? `\nterrain ${fmt(link.terrain_loss_db, 1)} dB` : "");
  const hit = element("path", {
    d: `M ${startX} ${startY} Q ${cx} ${cy} ${endX} ${endY}`,
    class: "link-hit",
  });
  for (const target of [path, hit]) {
    target.addEventListener("mouseenter", (event) => showTooltip(event, detail));
    target.addEventListener("mousemove", (event) => showTooltip(event, detail));
    target.addEventListener("mouseleave", hideTooltip);
  }
  linkPaths.push(path);
}

const nodeGroups = [];
for (const node of data.nodes) {
  const point = position(node);
  const group = element("g", { class: "node", "data-id": node.id });
  element("circle", { cx: point.x, cy: point.y, r: 10 }, group);
  element("text", { x: point.x + 14, y: point.y + 4 }, group).textContent = node.id;
  const detail =
    `${node.id}\n` +
    `${node.lat.toFixed(4)}, ${node.lon.toFixed(4)}\n` +
    `tx ${fmt(node.tx_power_dbm, 1)} dBm · gain ${fmt(node.antenna_gain_dbi, 1)} dBi\n` +
    `sensitivity ${fmt(node.rx_sensitivity_dbm, 1)} dBm`;
  group.addEventListener("mouseenter", (event) => showTooltip(event, detail));
  group.addEventListener("mousemove", (event) => showTooltip(event, detail));
  group.addEventListener("mouseleave", hideTooltip);
  group.addEventListener("click", () => selectSource(node.id));
  nodeGroups.push(group);
}

const sourceSelect = document.getElementById("source");
for (const node of data.nodes) {
  const option = document.createElement("option");
  option.value = node.id;
  option.textContent = node.id;
  sourceSelect.appendChild(option);
}
sourceSelect.addEventListener("change", () => update(sourceSelect.value));

const linkList = document.getElementById("link-list");
for (const link of data.links) {
  const item = document.createElement("li");
  const name = document.createElement("span");
  name.textContent = `${link.tx} → ${link.rx}`;
  const detail = document.createElement("span");
  detail.className = "count";
  detail.textContent = link.connected ? "connected" : "below";
  item.append(name, detail);
  item.title = `${fmt(link.distance_m / 1000, 1)} km · margin ${fmt(link.margin_db, 1)} dB`;
  linkList.appendChild(item);
}

const clustersList = document.getElementById("clusters");
for (const cluster of data.clusters) {
  const item = document.createElement("li");
  item.textContent = `[${cluster.join(", ")}]`;
  clustersList.appendChild(item);
}

function update(sourceId) {
  const reach = data.reachability[sourceId] || {};
  const reached = new Set([sourceId, ...Object.keys(reach)]);

  for (const group of nodeGroups) {
    const id = group.dataset.id;
    group.classList.remove("selected", "relay-0", "relay-1", "relay-2", "unreachable");
    if (id === sourceId) group.classList.add("selected");
    else if (!(id in reach)) group.classList.add("unreachable");
    else group.classList.add(reach[id] >= 2 ? "relay-2" : `relay-${reach[id]}`);
  }

  for (const path of linkPaths) {
    path.classList.toggle("dim", !(reached.has(path.dataset.tx) && reached.has(path.dataset.rx)));
  }

  const list = document.getElementById("reachable");
  list.replaceChildren();
  const destinations = Object.entries(reach).sort((a, b) => a[1] - b[1] || a[0].localeCompare(b[0]));
  if (destinations.length === 0) {
    const item = document.createElement("li");
    item.className = "empty";
    item.textContent = "no other node reachable";
    list.appendChild(item);
  }
  for (const [id, relays] of destinations) {
    const item = document.createElement("li");
    const name = document.createElement("span");
    name.textContent = id;
    const count = document.createElement("span");
    count.className = "count";
    count.textContent = relayLabel(relays);
    item.append(name, count);
    list.appendChild(item);
  }
}

function selectSource(id) {
  sourceSelect.value = id;
  update(id);
}

selectSource(data.selected_source || (data.nodes[0] && data.nodes[0].id));
</script>
</body>
</html>
"""


def render_html(
    scenario: Scenario, result: SimulationResult, *, source: str | None = None
) -> str:
    """Render a self-contained HTML report for a scenario and its result."""
    data = {
        "radio": {"frequency_mhz": scenario.radio.frequency_mhz},
        "hop_limit": scenario.hop_limit,
        "model": dict(result.model),
        "nodes": [
            {
                "id": node.id,
                "lat": node.lat,
                "lon": node.lon,
                "tx_power_dbm": node.tx_power_dbm,
                "antenna_gain_dbi": node.antenna_gain_dbi,
                "rx_sensitivity_dbm": node.rx_sensitivity_dbm,
                "elevation_m": result.elevations.get(node.id, node.elevation_m),
                "antenna_height_m": node.antenna_height_m,
            }
            for node in scenario.nodes
        ],
        "links": [
            {
                "tx": link.tx,
                "rx": link.rx,
                "distance_m": link.distance_m,
                "path_loss_db": link.path_loss_db,
                "rx_power_dbm": link.rx_power_dbm,
                "margin_db": link.margin_db,
                "terrain_loss_db": link.terrain_loss_db,
                "connected": link.connected,
            }
            for link in result.links
        ],
        "clusters": [list(cluster) for cluster in result.clusters],
        "reachability": {
            source_id: dict(destinations)
            for source_id, destinations in result.reachability.items()
        },
        "selected_source": source or (scenario.nodes[0].id if scenario.nodes else None),
    }
    payload = json.dumps(data).replace("</", "<\\/")
    return _TEMPLATE.replace("__SCENARIO_JSON__", payload)
