// Companion-Dashboard (M1.6): liest /api/stream (Server-Sent Events) und
// zeichnet den Zustand. Einzige Eingabe: Kamera/Mikrofon schalten (M1.7),
// nur wenn der Server es erlaubt (Token gesetzt). Texte nur per
// textContent, nie als HTML.
"use strict";

const CONNECTIONS = [
  [0, 1], [1, 2], [2, 3], [3, 7], [0, 4], [4, 5], [5, 6], [6, 8], [9, 10],
  [11, 12], [11, 13], [13, 15], [15, 17], [15, 19], [15, 21], [17, 19],
  [12, 14], [14, 16], [16, 18], [16, 20], [16, 22], [18, 20],
  [11, 23], [12, 24], [23, 24], [23, 25], [24, 26], [25, 27], [26, 28],
  [27, 29], [28, 30], [29, 31], [30, 32], [27, 31], [28, 32],
];
const MIN_VISIBILITY = 0.5;
const STALE_S = 3;
const DB_MIN = -90;

const $ = (id) => document.getElementById(id);
const token = new URLSearchParams(location.search).get("token");
const query = token ? `?token=${encodeURIComponent(token)}` : "";

function ago(seconds) {
  if (seconds == null) return "–";
  if (seconds < 60) return `vor ${Math.round(seconds)} s`;
  if (seconds < 3600) return `vor ${Math.round(seconds / 60)} min`;
  return `vor ${Math.round(seconds / 3600)} h`;
}

function setBadge(el, text, kind) {
  el.textContent = text;
  el.className = `badge ${kind}`;
}

function fillList(el, items, render, empty) {
  el.replaceChildren();
  if (!items.length) {
    const li = document.createElement("li");
    li.className = "muted";
    li.textContent = empty;
    el.append(li);
    return;
  }
  for (const item of items) {
    const li = document.createElement("li");
    render(li, item);
    el.append(li);
  }
}

function drawPose(pose) {
  const canvas = $("pose");
  const ctx = canvas.getContext("2d");
  const w = (pose && pose.image_width) || 640;
  const h = (pose && pose.image_height) || 480;
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
  ctx.clearRect(0, 0, w, h);
  if (!pose) return;
  const color = getComputedStyle(document.documentElement).getPropertyValue("--pose");
  const pts = pose.landmarks;
  const visible = (i) => pts[i] && pts[i][2] >= MIN_VISIBILITY;
  ctx.strokeStyle = color;
  ctx.fillStyle = color;
  ctx.lineWidth = Math.max(2, w / 160);
  ctx.lineCap = "round";
  for (const [a, b] of CONNECTIONS) {
    if (!visible(a) || !visible(b)) continue;
    ctx.beginPath();
    ctx.moveTo(pts[a][0] * w, pts[a][1] * h);
    ctx.lineTo(pts[b][0] * w, pts[b][1] * h);
    ctx.stroke();
  }
  pts.forEach((p, i) => {
    if (!visible(i)) return;
    ctx.beginPath();
    ctx.arc(p[0] * w, p[1] * h, ctx.lineWidth * 1.2, 0, 2 * Math.PI);
    ctx.fill();
  });
}

function renderVision(vision) {
  const persons = vision.persons;
  const pose = vision.pose;
  $("vision-meta").textContent = persons
    ? `${persons.count} Person(en), ${vision.pose_rate} Posen/s`
    : "keine Daten";
  drawPose(pose);
  const stale = !pose || pose.age_s > STALE_S;
  $("pose").classList.toggle("stale", stale);
  $("pose-info").textContent = pose
    ? `${pose.sensor || ""} · ${pose.image_width}×${pose.image_height} · ${ago(pose.age_s)}`
    : "Keine Pose.";
}

function renderAudio(audio) {
  const level = audio.level;
  const pct = (db) => Math.max(0, Math.min(100, ((db - DB_MIN) / -DB_MIN) * 100));
  if (level) {
    $("rms").style.width = `${pct(level.rms_dbfs)}%`;
    $("peak").style.left = `${pct(level.peak_dbfs)}%`;
    $("level-text").textContent = `RMS ${level.rms_dbfs} dBFS · Spitze ${level.peak_dbfs} dBFS · ${ago(level.age_s)}`;
    $("audio-meta").textContent = level.sensor || "";
  } else {
    $("rms").style.width = "0";
    $("level-text").textContent = "kein Pegel";
  }
  const vad = audio.vad;
  if (vad && vad.active) setBadge($("vad"), "Sprache", "speech");
  else setBadge($("vad"), vad && vad.duration_s ? `Stille (zuletzt ${vad.duration_s} s Sprache)` : "Stille", "off");
  fillList($("transcripts"), audio.transcripts, (li, t) => {
    li.textContent = t.text;
    const meta = document.createElement("span");
    meta.className = "muted";
    meta.textContent = ` · ${ago(t.age_s)}${t.processing_s != null ? `, ${t.processing_s} s` : ""}`;
    li.append(meta);
  }, "Noch nichts gehört.");
}

function renderNodes(state) {
  const server = state.server || {};
  const rows = [];
  if (server.node) rows.push([server.node, "Server", state.feed.connected ? "online" : "getrennt", server.age_s, null]);
  for (const [id, w] of Object.entries(server.workers || {})) {
    rows.push([id, w.device_model, w.status, null, w.resources && w.resources.ram_available_mb, w.last_seen]);
  }
  const body = $("workers");
  body.replaceChildren();
  for (const [id, model, status, age, ram, lastSeen] of rows) {
    const tr = document.createElement("tr");
    const seen = age != null ? ago(age) : lastSeen ? new Date(lastSeen).toLocaleTimeString() : "–";
    for (const text of [id, status, seen, ram != null ? `${ram} MB` : "–"]) {
      const td = document.createElement("td");
      td.textContent = text;
      tr.append(td);
    }
    tr.title = model || "";
    tr.cells[1].className = status === "online" ? "ok" : "warn";
    body.append(tr);
  }
  fillList($("modules"), Object.entries(server.modules || {}), (li, [name, m]) => {
    li.textContent = `${name}: ${m.status}${m.restarts ? ` (${m.restarts} Neustarts)` : ""}`;
    if (m.last_error) li.title = m.last_error;
  }, "–");
  const sensors = Object.entries(state.sensors || {});
  fillList($("sensors"), sensors, (li, [id, s]) => {
    li.textContent = `${id} (${s.sensor_type}): ${s.recording ? "nimmt auf" : s.enabled ? "bereit" : "aus"}`;
  }, "Keine Meldung.");
  $("recording").hidden = !sensors.some(([, s]) => s.recording);
}

const SENSOR_LABEL = { camera: "Kamera", microphone: "Mikrofon" };

// Zustand je Sensortyp aus Schalter (privacy) und Meldungen (sensor.state).
function sensorStatus(state, type) {
  const sw = (state.privacy || {})[type];
  const reports = Object.values(state.sensors || {}).filter((s) => s.sensor_type === type);
  const recording = reports.some((s) => s.recording);
  const enabled = sw ? sw.enabled : null;
  if (enabled === false) {
    return recording ? ["schaltet aus …", "warn"] : ["Aus", "off"];
  }
  if (recording) return ["● Aufnahme", "rec"];
  if (!reports.length) return [enabled ? "an, keine Meldung" : "unbekannt", "off"];
  return ["an, nimmt nicht auf", "warn"];
}

function showSwitchError(text) {
  const info = $("privacy-info");
  info.textContent = text;
  info.dataset.error = "1";
  setTimeout(() => { delete info.dataset.error; }, 5000);
}

async function sendSwitch(button) {
  const sensor = button.dataset.sensor;
  const enabled = button.dataset.enabled === "true";
  button.disabled = true;
  try {
    const res = await fetch(`api/privacy${query}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sensor, enabled }),
    });
    if (!res.ok) showSwitchError(`Schalten fehlgeschlagen (${res.status})`);
  } catch (error) {
    showSwitchError("Schalten fehlgeschlagen (keine Verbindung)");
  } finally {
    setTimeout(() => { button.disabled = false; }, 1500);
  }
}

function renderPrivacy(state) {
  for (const type of Object.keys(SENSOR_LABEL)) {
    const row = $(`switch-${type}`);
    const [text, kind] = sensorStatus(state, type);
    setBadge(row.querySelector("[data-role=status]"), text, kind);
    const button = row.querySelector("button");
    const sw = (state.privacy || {})[type];
    const on = !sw || sw.enabled;
    button.hidden = !state.controls;
    button.textContent = on ? "Ausschalten" : "Einschalten";
    button.dataset.enabled = on ? "false" : "true";
  }
  if (!$("privacy-info").dataset.error) {
    $("privacy-info").textContent = state.controls
      ? "Ausgeschaltet bleibt ausgeschaltet, auch nach einem Neustart."
      : "Nur Anzeige. Schalten im Dashboard braucht ein Token, sonst: companion privacy in Termux.";
  }
}

function renderNotices(notices) {
  fillList($("notices"), notices, (li, n) => {
    const detail = n.data && (n.data.node_id || n.data.module || n.data.reason || "");
    li.textContent = `${n.name} ${n.source || ""} ${detail || ""} · ${ago(n.age_s)}`;
  }, "Keine.");
}

function render(state) {
  $("node").textContent = state.feed.node || "";
  const fresh = state.feed.connected && state.feed.age_s != null && state.feed.age_s < 10;
  if (!state.feed.connected) setBadge($("feed"), "Server getrennt", "bad");
  else setBadge($("feed"), fresh ? "verbunden" : "keine Daten", fresh ? "ok" : "warn");
  renderPrivacy(state);
  renderVision(state.vision);
  renderAudio(state.audio);
  renderNodes(state);
  renderNotices(state.notices);
}

function connect() {
  const source = new EventSource(`api/stream${query}`);
  source.onmessage = (msg) => render(JSON.parse(msg.data));
  source.onerror = () => setBadge($("feed"), "Dashboard nicht erreichbar", "bad");
}

for (const button of document.querySelectorAll("#privacy button")) {
  button.addEventListener("click", () => sendSwitch(button));
}
connect();
