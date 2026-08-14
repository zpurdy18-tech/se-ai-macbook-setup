"use strict";

const SILENCE_THRESHOLD_MS = 900;
const LEVEL_POLL_MS = 50;
const MIN_SPEECH_MS = 300;

const EXAMPLE_PROMPTS = [
  "What should I do first?",
  "What's due this week?",
  "Brief me.",
  "What emails need attention?",
  "Help me plan today.",
  "What's my top priority?",
];

// ---------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------

const state = {
  reactor: "idle",
  muted: false,
  micState: "off", // off | ready | listening | blocked
  voiceOnline: false,
  modelOnline: false,
  graph: null,
  mediaStream: null,
  audioContext: null,
  analyser: null,
  recorder: null,
  chunks: [],
  levelTimer: null,
  silenceStartedAt: null,
  speechDetected: false,
  currentAudio: null,
};

const el = (id) => document.getElementById(id);
const reactorEl = el("reactor");
const captionEl = el("caption");
const barsEl = el("audio-bars");
const messagesEl = el("messages");
const inputEl = el("ask-input");

// ---------------------------------------------------------------------------
// Reactor / status
// ---------------------------------------------------------------------------

function setReactorState(s) {
  state.reactor = s;
  reactorEl.className = "state-" + s;
}

function setChip(id, text, cls) {
  const node = el(id);
  node.textContent = text;
  node.className = "chip" + (cls ? " " + cls : "");
}

async function pollStatus() {
  try {
    const res = await fetch("/api/status");
    const data = await res.json();
    state.modelOnline = data.model === "online";
    state.voiceOnline = data.voice === "online";

    setChip("chip-online", "ONLINE", "online");
    setChip("chip-model", "MODEL: " + data.model.toUpperCase(), data.model === "online" ? "online" : "offline");
    setChip("chip-voice", "VOICE: " + data.voice.toUpperCase(), data.voice === "online" ? "online" : "offline");
    setChip("chip-data", "DATA: " + data.data_mode.toUpperCase(), "online");
    updateMicChip();

    renderTopHubs(data.top_hubs || []);
  } catch (e) {
    setChip("chip-online", "OFFLINE", "error");
  }
}

function updateMicChip() {
  const map = { off: ["MIC: OFF", ""], ready: ["MIC: READY", "online"], listening: ["MIC: LISTENING", "online"], blocked: ["MIC: BLOCKED", "error"] };
  const [text, cls] = map[state.micState] || map.off;
  setChip("chip-mic", text, cls);
}

// ---------------------------------------------------------------------------
// Example prompts
// ---------------------------------------------------------------------------

let exampleIdx = 0;
function rotateExamplePrompt() {
  if (document.activeElement === inputEl && inputEl.value) return;
  el("example-prompt").textContent = '"' + EXAMPLE_PROMPTS[exampleIdx] + '"';
  exampleIdx = (exampleIdx + 1) % EXAMPLE_PROMPTS.length;
}

// ---------------------------------------------------------------------------
// Messages / conversation panel
// ---------------------------------------------------------------------------

function appendMessage(role, text, card, toolName) {
  const wrap = document.createElement("div");
  wrap.className = "msg " + role;
  const roleLabel = document.createElement("span");
  roleLabel.className = "role";
  roleLabel.textContent = role === "user" ? "ZANE" : (toolName ? toolName.toUpperCase() : "JARVIS");
  wrap.appendChild(roleLabel);
  const body = document.createElement("div");
  body.textContent = text;
  wrap.appendChild(body);

  if (card) {
    wrap.appendChild(renderCard(card, toolName));
  }

  messagesEl.appendChild(wrap);
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function renderCard(card, toolName) {
  const box = document.createElement("div");
  box.className = "card";

  const row = (label, value) => {
    if (value === undefined || value === null || value === "") return;
    const r = document.createElement("div");
    r.className = "card-row";
    const l = document.createElement("span");
    l.className = "card-label";
    l.textContent = label;
    r.appendChild(l);
    const v = document.createElement("div");
    if (Array.isArray(value)) {
      const ul = document.createElement("ul");
      for (const item of value) {
        const li = document.createElement("li");
        li.textContent = typeof item === "string" ? item : JSON.stringify(item);
        ul.appendChild(li);
      }
      v.appendChild(ul);
    } else {
      v.textContent = value;
    }
    r.appendChild(v);
    box.appendChild(r);
  };

  if (toolName === "search_brain") {
    row("ANSWER", card.answer);
    row("SOURCE", card.source);
    row("RELATED FILES", card.related);
  } else if (toolName === "read_inbox") {
    row("GMAIL", card.gmail);
    row("OUTLOOK", card.outlook);
    row("NEEDS ATTENTION", (card.important || []).map((m) => `${m.from} — ${m.subject}`));
  } else if (toolName === "brief_me") {
    row("SUMMARY", card.summary_lines);
  } else if (toolName === "plan_day") {
    row("TODAY", card.display_lines);
  } else if (toolName === "remember") {
    row("SAVED", card.saved ? card.filename : "not saved");
  } else if (toolName === "research_web") {
    if (card.unavailable) {
      row("STATUS", "Web research unavailable.");
    } else {
      row("RESULTS", (card.results || []).map((r) => `${r.title} — ${r.url}`));
    }
  } else {
    row("DATA", JSON.stringify(card));
  }
  return box;
}

// ---------------------------------------------------------------------------
// Chat pipeline
// ---------------------------------------------------------------------------

async function sendMessage(text) {
  if (!text.trim()) return;
  appendMessage("user", text);
  inputEl.value = "";
  setReactorState("thinking");

  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text }),
    });
    const data = await res.json();
    appendMessage("assistant", data.spoken, data.card, data.tool);
    speak(data.spoken);
  } catch (e) {
    appendMessage("assistant", "Something went wrong reaching JARVIS.");
    setReactorState("error");
    setTimeout(() => setReactorState("idle"), 1500);
    return;
  }
  if (!state.voiceOnline) setReactorState("idle");
}

async function callTool(name) {
  setReactorState("thinking");
  const routes = { brief_me: "/api/brief", plan_day: "/api/plan", read_inbox: "/api/inbox" };
  try {
    const res = await fetch(routes[name]);
    const data = await res.json();
    appendMessage("assistant", data.spoken, data.card, data.tool);
    speak(data.spoken);
  } catch (e) {
    setReactorState("error");
    setTimeout(() => setReactorState("idle"), 1500);
  }
}

// ---------------------------------------------------------------------------
// Voice output (server-side ElevenLabs; key never touches the browser)
// ---------------------------------------------------------------------------

async function speak(text) {
  if (state.muted || !state.voiceOnline || !text) {
    if (!state.voiceOnline) setReactorState("idle");
    return;
  }
  try {
    setMicDeaf(true);
    setReactorState("speaking");
    const res = await fetch("/api/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    if (!res.ok) {
      captionFlash("Voice service unavailable.");
      setReactorState("idle");
      setMicDeaf(false);
      return;
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    state.currentAudio = audio;
    audio.onended = () => {
      setReactorState("idle");
      setMicDeaf(false);
      state.currentAudio = null;
    };
    audio.onerror = () => {
      setReactorState("idle");
      setMicDeaf(false);
    };
    await audio.play();
  } catch (e) {
    captionFlash("Voice service unavailable.");
    setReactorState("idle");
    setMicDeaf(false);
  }
}

function stopSpeaking() {
  if (state.currentAudio) {
    state.currentAudio.pause();
    state.currentAudio = null;
    setReactorState("idle");
    setMicDeaf(false);
  }
}

function setMicDeaf(deaf) {
  // Mic safety: JARVIS must not hear itself while speaking.
  if (deaf) {
    if (state.micState === "listening") stopListening(true);
    updateMicChip();
  } else {
    updateMicChip();
  }
}

function captionFlash(text) {
  captionEl.textContent = text;
  captionEl.classList.remove("hidden");
  setTimeout(() => captionEl.classList.add("hidden"), 2500);
}

// ---------------------------------------------------------------------------
// Voice input: MediaRecorder + AnalyserNode silence detection
// ---------------------------------------------------------------------------

async function startListening() {
  if (state.reactor === "speaking") stopSpeaking(); // barge-in
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    state.mediaStream = stream;
    state.micState = "listening";
    updateMicChip();
    setReactorState("listening");
    captionEl.textContent = "Listening...";
    captionEl.classList.remove("hidden");
    barsEl.classList.remove("hidden");

    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    const audioCtx = new AudioCtx();
    const source = audioCtx.createMediaStreamSource(stream);
    const analyser = audioCtx.createAnalyser();
    analyser.fftSize = 512;
    source.connect(analyser);
    state.audioContext = audioCtx;
    state.analyser = analyser;

    const dataArray = new Uint8Array(analyser.frequencyBinCount);

    const mimeType = MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "";
    const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
    state.recorder = recorder;
    state.chunks = [];
    state.silenceStartedAt = null;
    state.speechDetected = false;
    const recordingStartedAt = Date.now();

    recorder.ondataavailable = (e) => {
      if (e.data && e.data.size > 0) state.chunks.push(e.data);
    };
    recorder.onstop = () => {
      finishListening(mimeType || "audio/webm");
    };
    recorder.start();

    state.levelTimer = setInterval(() => {
      analyser.getByteTimeDomainData(dataArray);
      let sumSquares = 0;
      for (let i = 0; i < dataArray.length; i++) {
        const v = (dataArray[i] - 128) / 128;
        sumSquares += v * v;
      }
      const rms = Math.sqrt(sumSquares / dataArray.length);
      const level = Math.min(1, rms * 4);
      renderAudioBars(level);

      const now = Date.now();
      const SPEECH_LEVEL = 0.04;
      if (level > SPEECH_LEVEL) {
        state.speechDetected = true;
        state.silenceStartedAt = null;
      } else if (state.speechDetected) {
        if (state.silenceStartedAt === null) state.silenceStartedAt = now;
        if (now - state.silenceStartedAt >= SILENCE_THRESHOLD_MS && now - recordingStartedAt >= MIN_SPEECH_MS) {
          stopListening(false);
        }
      }
    }, LEVEL_POLL_MS);
  } catch (e) {
    state.micState = "blocked";
    updateMicChip();
    captionFlash("Microphone access is blocked.");
    setReactorState("error");
    setTimeout(() => setReactorState("idle"), 1500);
  }
}

function renderAudioBars(level) {
  const bars = barsEl.querySelectorAll("span");
  bars.forEach((bar, i) => {
    const jitter = 0.6 + Math.random() * 0.8;
    const h = Math.max(4, Math.min(24, level * 24 * jitter));
    bar.style.height = h + "px";
  });
}

function stopListening(discard) {
  if (state.levelTimer) {
    clearInterval(state.levelTimer);
    state.levelTimer = null;
  }
  if (state.mediaStream) {
    state.mediaStream.getTracks().forEach((t) => t.stop());
    state.mediaStream = null;
  }
  if (state.audioContext) {
    state.audioContext.close();
    state.audioContext = null;
  }
  barsEl.classList.add("hidden");
  state.micState = "ready";
  updateMicChip();

  if (state.recorder && state.recorder.state !== "inactive") {
    if (discard) state.chunks = [];
    state.recorder.stop();
  } else if (!discard) {
    setReactorState("idle");
  }
}

async function finishListening(mimeType) {
  if (!state.speechDetected || state.chunks.length === 0) {
    captionEl.classList.add("hidden");
    setReactorState("idle");
    return;
  }
  setReactorState("thinking");
  captionEl.textContent = "Transcribing...";

  const blob = new Blob(state.chunks, { type: mimeType });
  try {
    const res = await fetch("/api/listen", {
      method: "POST",
      headers: { "Content-Type": mimeType },
      body: blob,
    });
    const data = await res.json();
    if (!data.ok) {
      captionFlash(data.error || "Transcription unavailable.");
      setReactorState("idle");
      return;
    }
    captionEl.classList.add("hidden");
    if (data.text && data.text.trim()) {
      await sendMessage(data.text.trim());
    } else {
      setReactorState("idle");
    }
  } catch (e) {
    captionFlash("Transcription unavailable.");
    setReactorState("idle");
  }
}

// ---------------------------------------------------------------------------
// Inspector
// ---------------------------------------------------------------------------

async function openInspector(node) {
  try {
    const res = await fetch("/api/note?id=" + encodeURIComponent(node.id));
    if (!res.ok) return;
    const data = await res.json();
    el("inspector-empty").classList.add("hidden");
    el("inspector-content").classList.remove("hidden");
    el("insp-title").textContent = data.title;
    el("insp-meta").textContent = `${data.filename} · ${data.ext.replace(".", "").toUpperCase()} · ${data.word_count} words · ${data.degree} connections`;
    el("insp-excerpt").textContent = data.extraction_failed
      ? "PDF text extraction unavailable."
      : (data.content || "").slice(0, 600);

    const linksEl = el("insp-links");
    linksEl.innerHTML = "";
    for (const title of data.links) {
      const li = document.createElement("li");
      li.textContent = title;
      linksEl.appendChild(li);
    }
    const backEl = el("insp-backlinks");
    backEl.innerHTML = "";
    for (const title of data.backlinks) {
      const li = document.createElement("li");
      li.textContent = title;
      backEl.appendChild(li);
    }
  } catch (e) {
    // silent -- inspector is a convenience panel, not critical path
  }
}

function renderTopHubs(hubs) {
  const hubEl = el("insp-hubs");
  hubEl.innerHTML = "";
  for (const hub of hubs) {
    const li = document.createElement("li");
    li.innerHTML = `<span>${hub.title}</span><span class="n">${hub.links}</span>`;
    li.addEventListener("click", () => state.graph && state.graph.focusOnNode(hub.id));
    hubEl.appendChild(li);
  }
}

// ---------------------------------------------------------------------------
// Onboarding
// ---------------------------------------------------------------------------

const ONBOARDING_STEPS = [
  { key: "intro", text: "I'm JARVIS. Before I start helping, I need to understand how you work.", input: false },
  { key: "name", text: "What should I call you?" },
  { key: "priorities", text: "What matters most to you right now?" },
  { key: "classes", text: "What classes are you taking?" },
  { key: "assignments", text: "What assignments or deadlines are coming up?" },
  { key: "career_meaning", text: "What does being an athlete brand strategist mean to you?" },
  { key: "career_interests", text: "What athletes, sports, brands, or companies interest you?" },
  { key: "gym", text: "When do you usually go to the gym?" },
  { key: "responsibilities", text: "What recurring responsibilities do you have?" },
  { key: "falls_behind", text: "What usually causes you to fall behind?" },
  { key: "projects", text: "What projects are you working on, and which matter most?" },
  { key: "email_priority", text: "What makes an email important to you?" },
  { key: "tools", text: "Which tools do you actually use? (Gmail, Outlook, Google Calendar, Microsoft Calendar, Google Drive, OneDrive, Notion, Apple Notes, other)" },
  { key: "memory", text: "What should I remember between conversations?" },
];

let onboardingIdx = 0;
const onboardingAnswers = {};

function startOnboarding() {
  el("onboarding-overlay").classList.remove("hidden");
  onboardingIdx = 0;
  showOnboardingStep();
}

function showOnboardingStep() {
  const step = ONBOARDING_STEPS[onboardingIdx];
  el("onboarding-text").textContent = step.text;
  el("onboarding-input").value = "";
  el("onboarding-input").classList.toggle("hidden", step.input === false);
  el("onboarding-next").textContent = onboardingIdx === ONBOARDING_STEPS.length - 1 ? "Review" : "Continue";
}

function advanceOnboarding() {
  const step = ONBOARDING_STEPS[onboardingIdx];
  if (step.input !== false) {
    const val = el("onboarding-input").value.trim();
    if (val) onboardingAnswers[step.key] = val;
  }
  onboardingIdx++;
  if (onboardingIdx >= ONBOARDING_STEPS.length) {
    showOnboardingReview();
  } else {
    showOnboardingStep();
  }
}

function showOnboardingReview() {
  const box = el("onboarding-box");
  const candidates = [];
  if (onboardingAnswers.priorities) candidates.push({ label: "Priorities", fact: `Zane's current priorities: ${onboardingAnswers.priorities}` });
  if (onboardingAnswers.career_meaning) candidates.push({ label: "Career meaning", fact: `Athlete brand strategist means to Zane: ${onboardingAnswers.career_meaning}` });
  if (onboardingAnswers.career_interests) candidates.push({ label: "Career interests", fact: `Career interests: ${onboardingAnswers.career_interests}` });
  if (onboardingAnswers.gym) candidates.push({ label: "Gym schedule", fact: `Usual gym time: ${onboardingAnswers.gym}` });
  if (onboardingAnswers.responsibilities) candidates.push({ label: "Responsibilities", fact: `Recurring responsibilities: ${onboardingAnswers.responsibilities}` });
  if (onboardingAnswers.falls_behind) candidates.push({ label: "Fall-behind risk", fact: `Tends to fall behind due to: ${onboardingAnswers.falls_behind}` });
  if (onboardingAnswers.email_priority) candidates.push({ label: "Email priority", fact: `Important email means: ${onboardingAnswers.email_priority}` });
  if (onboardingAnswers.tools) candidates.push({ label: "Tools used", fact: `Tools actually used: ${onboardingAnswers.tools}` });
  if (onboardingAnswers.memory) candidates.push({ label: "Explicit memory request", fact: onboardingAnswers.memory });

  el("onboarding-text").innerHTML = "Here's what I'd remember. Uncheck anything you don't want saved.";
  const list = document.createElement("div");
  candidates.forEach((c, i) => {
    const row = document.createElement("label");
    row.style.display = "block";
    row.style.fontSize = "12.5px";
    row.style.margin = "6px 0";
    row.innerHTML = `<input type="checkbox" checked data-idx="${i}" /> ${c.label}: ${c.fact}`;
    list.appendChild(row);
  });
  el("onboarding-input").replaceWith(list);
  list.id = "onboarding-input";

  el("onboarding-next").textContent = "Save & finish";
  el("onboarding-next").onclick = async () => {
    const checks = list.querySelectorAll("input[type=checkbox]");
    for (const cb of checks) {
      if (cb.checked) {
        const c = candidates[Number(cb.dataset.idx)];
        await fetch("/api/remember", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: "remember " + c.fact }),
        });
      }
    }
    await fetch("/api/onboarding-complete", { method: "POST" });
    el("onboarding-overlay").classList.add("hidden");
    if (onboardingAnswers.name) {
      appendMessage("assistant", `Good to meet you, ${onboardingAnswers.name}. Ask me anything.`);
    }
  };
}

// ---------------------------------------------------------------------------
// Wiring
// ---------------------------------------------------------------------------

function initGraph() {
  const canvas = el("graph-canvas");
  const graph = new JarvisGraph(canvas, { onFocus: openInspector });
  state.graph = graph;
  refreshGraph();
}

async function refreshGraph() {
  try {
    const res = await fetch("/api/graph");
    const data = await res.json();
    state.graph.setData(data.nodes, data.edges);
  } catch (e) {
    // graph is a visualization layer; failures here shouldn't break chat
  }
}

function wireControls() {
  el("ask-form").addEventListener("submit", (e) => {
    e.preventDefault();
    sendMessage(inputEl.value);
  });

  el("btn-mic").addEventListener("click", () => {
    if (state.micState === "listening") {
      stopListening(false);
    } else {
      startListening();
    }
  });

  el("btn-mute").addEventListener("click", () => {
    state.muted = !state.muted;
    el("btn-mute").classList.toggle("active", state.muted);
    if (state.muted) stopSpeaking();
  });

  el("btn-brief").addEventListener("click", () => callTool("brief_me"));
  el("btn-plan").addEventListener("click", () => callTool("plan_day"));
  el("btn-memory").addEventListener("click", () => {
    const note = prompt("What should I remember?");
    if (note) sendMessage("Remember " + note);
  });

  window.addEventListener("keydown", (e) => {
    if (e.code === "Space" && document.activeElement !== inputEl) {
      e.preventDefault();
      if (state.reactor === "speaking") stopSpeaking();
      else if (state.micState === "listening") stopListening(false);
      else startListening();
    }
    if (e.code === "Escape") {
      stopSpeaking();
      if (state.micState === "listening") stopListening(true);
    }
  });

  el("onboarding-next").addEventListener("click", () => advanceOnboarding());
  el("onboarding-skip").addEventListener("click", async () => {
    await fetch("/api/onboarding-complete", { method: "POST" });
    el("onboarding-overlay").classList.add("hidden");
  });
}

async function checkOnboarding() {
  try {
    const res = await fetch("/api/onboarding-status");
    const data = await res.json();
    if (!data.onboarded) startOnboarding();
  } catch (e) {
    // if we can't reach the server yet, skip onboarding rather than block the UI
  }
}

function init() {
  setReactorState("idle");
  wireControls();
  initGraph();
  pollStatus();
  setInterval(pollStatus, 6000);
  setInterval(refreshGraph, 30000);
  rotateExamplePrompt();
  setInterval(rotateExamplePrompt, 4000);
  checkOnboarding();
}

document.addEventListener("DOMContentLoaded", init);
