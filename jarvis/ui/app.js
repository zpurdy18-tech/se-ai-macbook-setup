(function () {
  "use strict";

  // How long the mic can be quiet before a turn is considered over.
  // Tune this one constant if turns cut off too early/late.
  const SILENCE_MS = 900;
  const LEVEL_POLL_MS = 80;       // setInterval, not rAF - rAF stops in a backgrounded tab
  const SILENCE_LEVEL = 0.04;     // normalized 0..1 RMS threshold
  const STATUS_POLL_MS = 5000;
  const HISTORY_LIMIT = 10;       // turns (user+assistant pairs) kept for follow-ups
  const EXAMPLE_PROMPTS = [
    "Brief me",
    "What's due before Friday?",
    "Plan my day",
    "Anything from Professor Reyes?",
    "Remember that I switched study groups to Sundays",
    "What's the esterification mechanism again?",
  ];

  const appEl = document.getElementById("app");
  const conversationEl = document.getElementById("conversation");
  const askInput = document.getElementById("ask-input");
  const captionEl = document.getElementById("caption");
  const levelsEl = document.getElementById("levels");
  const reactorStateEl = document.getElementById("reactor-state");
  const micBtn = document.getElementById("mic-btn");
  const muteBtn = document.getElementById("mute-btn");

  const LEVEL_BARS = 12;
  for (let i = 0; i < LEVEL_BARS; i++) {
    const bar = document.createElement("div");
    bar.className = "bar";
    levelsEl.appendChild(bar);
  }

  let history = [];
  let sessionActive = false;
  let audioMuted = false;
  let currentAudio = null;

  // ------------------------------------------------------------- reactor

  function setState(state) {
    appEl.dataset.state = state;
    reactorStateEl.textContent = state;
  }

  function setCaption(text) {
    captionEl.textContent = text || "";
  }

  // --------------------------------------------------------- conversation

  function addMessage(role, spoken, card) {
    const wrap = document.createElement("div");
    wrap.className = "msg " + (role === "user" ? "user" : "jarvis");
    const p = document.createElement("div");
    p.textContent = spoken;
    wrap.appendChild(p);
    if (card) wrap.appendChild(renderCard(card));
    const time = document.createElement("span");
    time.className = "time";
    time.textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    wrap.appendChild(time);
    conversationEl.appendChild(wrap);
    conversationEl.scrollTop = conversationEl.scrollHeight;

    history.push({ role: role === "user" ? "user" : "assistant", content: spoken });
    history = history.slice(-HISTORY_LIMIT * 2);
  }

  function renderCard(card) {
    const box = document.createElement("div");
    box.className = "card-inline";
    const tool = card.tool;

    if (tool === "search_brain" && card.matches) {
      box.innerHTML = card.matches.map(
        (m) => `<div class="row"><b>${escapeHtml(m.title)}</b><span>${escapeHtml(m.path)}</span></div>
                <pre>${escapeHtml(m.snippet)}</pre>`
      ).join("<hr style='opacity:.15'>") || "<em>no matches</em>";
    } else if (tool === "plan_day" && card.items) {
      box.innerHTML = card.items.map(
        (a, i) => `<div class="row"><b>${i + 1}. ${escapeHtml(a.title)}</b><span>${escapeHtml(a.due || "")} · ${escapeHtml(a.weight || "?")}%</span></div>`
      ).join("") || "<em>nothing open</em>";
    } else if (tool === "brief_me") {
      let html = `<div class="row"><b>Unread</b><span>${card.unread_count}</span></div>`;
      (card.calendar || []).forEach((e) => {
        html += `<div class="row"><span>${escapeHtml(e.title)}</span><span>${escapeHtml(e.date)} ${escapeHtml(e.start || "")}</span></div>`;
      });
      (card.slipping || []).forEach((a) => {
        html += `<div class="row"><span>${escapeHtml(a.title)}</span><span>due ${escapeHtml(a.due)}</span></div>`;
      });
      box.innerHTML = html;
    } else if (tool === "read_inbox" && card.messages) {
      box.innerHTML = card.messages.map(
        (m) => `<div class="row"><b>${escapeHtml(m.from)}</b><span>${m.read ? "" : "● unread"}</span></div>
                <div>${escapeHtml(m.subject)}${m.already_in_notes ? ` — already in <i>${escapeHtml(m.matched_note)}</i>` : ""}</div>`
      ).join("<hr style='opacity:.15'>") || "<em>empty</em>";
    } else if (tool === "remember") {
      box.innerHTML = `<div class="row"><b>${escapeHtml(card.file)}</b></div><pre>${escapeHtml(card.fact)}</pre>`;
    } else if (tool === "research_web") {
      box.innerHTML = `<b>${escapeHtml(card.title || "")}</b><pre>${escapeHtml(card.snippet || card.error || "")}</pre>`;
    } else {
      box.innerHTML = `<pre>${escapeHtml(JSON.stringify(card, null, 2))}</pre>`;
    }
    return box;
  }

  function escapeHtml(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  // -------------------------------------------------------------- chat flow

  async function sendMessage(text) {
    text = text.trim();
    if (!text) return;
    addMessage("user", text, null);
    setState("thinking");
    setCaption("Thinking…");

    let result;
    try {
      const resp = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, history }),
      });
      result = await resp.json();
    } catch (e) {
      addMessage("jarvis", "Server's unreachable, sir.", null);
      setState(sessionActive ? "listening" : "idle");
      return;
    }

    addMessage("jarvis", result.spoken, result.card);
    updateModelBadge(result.model_used);

    if (result.tool === "brief_me" || result.tool === "plan_day") refreshGraphSoon();

    await speak(result.spoken);

    if (sessionActive) {
      startListening();
    } else {
      setState("idle");
      setCaption("");
    }
  }

  async function speak(text) {
    if (audioMuted) return;
    setState("speaking");
    try {
      const resp = await fetch("/api/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        setCaption(err.error || "Voice out failed.");
        return;
      }
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      currentAudio = new Audio(url);
      await new Promise((resolve) => {
        currentAudio.onended = resolve;
        currentAudio.onerror = resolve;
        currentAudio.play().catch(resolve);
      });
    } catch (e) {
      setCaption("Voice out unreachable.");
    } finally {
      currentAudio = null;
    }
  }

  function stopSpeaking() {
    if (currentAudio) {
      currentAudio.pause();
      currentAudio = null;
    }
  }

  // ------------------------------------------------------------------ mic

  let mediaStream = null;
  let mediaRecorder = null;
  let audioCtx = null;
  let analyser = null;
  let levelTimer = null;
  let silenceStart = null;
  let chunks = [];

  async function startListening() {
    setState("listening");
    setCaption("Listening…");
    chunks = [];
    silenceStart = null;

    try {
      if (!mediaStream) {
        mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      }
    } catch (e) {
      setCaption("Microphone blocked — check browser permissions.");
      setState("idle");
      sessionActive = false;
      micBtn.classList.remove("active", "recording");
      return;
    }

    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    const source = audioCtx.createMediaStreamSource(mediaStream);
    analyser = audioCtx.createAnalyser();
    analyser.fftSize = 512;
    source.connect(analyser);

    mediaRecorder = new MediaRecorder(mediaStream, { mimeType: pickMimeType() });
    mediaRecorder.ondataavailable = (e) => { if (e.data.size > 0) chunks.push(e.data); };
    mediaRecorder.start();

    const data = new Uint8Array(analyser.frequencyBinCount);
    levelTimer = setInterval(() => {
      analyser.getByteTimeDomainData(data);
      let sumSq = 0;
      for (let i = 0; i < data.length; i++) {
        const v = (data[i] - 128) / 128;
        sumSq += v * v;
      }
      const rms = Math.sqrt(sumSq / data.length);
      renderLevels(rms);

      if (rms < SILENCE_LEVEL) {
        if (silenceStart === null) silenceStart = Date.now();
        else if (Date.now() - silenceStart >= SILENCE_MS && chunks.length) {
          endTurn();
        }
      } else {
        silenceStart = null;
      }
    }, LEVEL_POLL_MS);

    micBtn.classList.add("active", "recording");
  }

  function pickMimeType() {
    const options = ["audio/webm", "audio/ogg", "audio/mp4"];
    for (const o of options) if (MediaRecorder.isTypeSupported(o)) return o;
    return "";
  }

  function renderLevels(rms) {
    const bars = levelsEl.children;
    for (let i = 0; i < bars.length; i++) {
      const jitter = 0.6 + Math.random() * 0.4;
      const h = Math.max(3, Math.min(22, rms * 90 * jitter));
      bars[i].style.height = h + "px";
    }
  }

  function stopListeningInternals() {
    if (levelTimer) clearInterval(levelTimer);
    levelTimer = null;
    if (mediaRecorder && mediaRecorder.state !== "inactive") mediaRecorder.stop();
    if (audioCtx) audioCtx.close();
    audioCtx = null;
    micBtn.classList.remove("recording");
  }

  async function endTurn() {
    stopListeningInternals();
    setState("thinking");
    setCaption("Transcribing…");

    const blob = new Blob(chunks, { type: mediaRecorder.mimeType || "audio/webm" });
    chunks = [];

    let transcript = "";
    try {
      const resp = await fetch("/api/listen", {
        method: "POST",
        headers: { "Content-Type": blob.type || "audio/webm" },
        body: blob,
      });
      const data = await resp.json();
      if (!resp.ok) {
        setCaption(data.error || "Couldn't hear that, sir.");
        setState(sessionActive ? "listening" : "idle");
        if (sessionActive) startListening();
        return;
      }
      transcript = data.transcript;
    } catch (e) {
      setCaption("Transcription unreachable.");
      setState("idle");
      sessionActive = false;
      micBtn.classList.remove("active");
      return;
    }

    setCaption(`"${transcript}"`);
    await sendMessage(transcript);
  }

  function toggleMic() {
    if (appEl.dataset.state === "speaking") {
      // barge-in: cut JARVIS off and start listening immediately
      stopSpeaking();
      startListening();
      sessionActive = true;
      micBtn.classList.add("active");
      return;
    }
    if (sessionActive) {
      sessionActive = false;
      stopListeningInternals();
      setState("idle");
      setCaption("");
      micBtn.classList.remove("active");
    } else {
      sessionActive = true;
      micBtn.classList.add("active");
      startListening();
    }
  }

  function bargeInStop() {
    stopSpeaking();
    stopListeningInternals();
    sessionActive = false;
    setState("idle");
    setCaption("");
    micBtn.classList.remove("active");
  }

  micBtn.addEventListener("click", toggleMic);
  muteBtn.addEventListener("click", () => {
    audioMuted = !audioMuted;
    muteBtn.classList.toggle("active", audioMuted);
    if (audioMuted) stopSpeaking();
  });

  window.addEventListener("keydown", (ev) => {
    if (document.activeElement === askInput) return;
    if (ev.code === "Space") {
      ev.preventDefault();
      toggleMic();
    } else if (ev.code === "Escape") {
      bargeInStop();
    }
  });

  // -------------------------------------------------------------- ask bar

  document.getElementById("send-btn").addEventListener("click", () => {
    const text = askInput.value;
    askInput.value = "";
    sendMessage(text);
  });
  askInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      const text = askInput.value;
      askInput.value = "";
      sendMessage(text);
    }
  });

  let exampleIdx = 0;
  setInterval(() => {
    if (document.activeElement === askInput || askInput.value) return;
    exampleIdx = (exampleIdx + 1) % EXAMPLE_PROMPTS.length;
    askInput.placeholder = EXAMPLE_PROMPTS[exampleIdx];
  }, 4000);

  document.getElementById("brief-btn").addEventListener("click", () => sendMessage("Brief me"));
  document.getElementById("plan-btn").addEventListener("click", () => sendMessage("Plan my day"));
  document.getElementById("clear-conv").addEventListener("click", () => {
    conversationEl.innerHTML = "";
    history = [];
  });
  document.getElementById("memory-btn").addEventListener("click", openMemoryPanel);

  async function openMemoryPanel() {
    const resp = await fetch("/api/memory");
    const data = await resp.json();
    if (!data.facts.length) {
      addMessage("jarvis", "Nothing in memory yet, sir.", null);
      return;
    }
    addMessage("jarvis", `${data.facts.length} thing(s) remembered.`, {
      tool: "remember", file: "memory/", fact: data.facts.map((f) => `${f.file}: ${f.fact}`).join("\n"),
    });
  }

  // ------------------------------------------------------------- graph UI

  const canvas = document.getElementById("graph-canvas");
  const graph = new window.JarvisGraph.Graph(canvas);
  const hiddenTypes = new Set();
  graph.setHiddenTypes(hiddenTypes);

  graph.onNodeClick = async (node) => {
    const resp = await fetch("/api/note?id=" + encodeURIComponent(node.id));
    if (!resp.ok) return;
    const note = await resp.json();
    renderInspector(note);
  };

  function renderInspector(note) {
    const el = document.getElementById("inspector");
    const links = note.links_out.length + note.links_in.length;
    el.innerHTML = `
      <div class="note-title">${escapeHtml(note.title)}</div>
      <div class="note-meta">${escapeHtml(note.type)} · ${escapeHtml(note.path)} · ${links} link(s)</div>
      <div class="note-body">${escapeHtml(note.content.slice(0, 1200))}</div>
      ${note.warnings.length ? `<div class="warning">⚠ ${escapeHtml(note.warnings.join("; "))}</div>` : ""}
    `;
  }

  function renderHubs(hubs) {
    const el = document.getElementById("hubs");
    el.innerHTML = "";
    hubs.forEach((h) => {
      const row = document.createElement("div");
      row.className = "hub-row";
      row.innerHTML = `<span>${escapeHtml(h.title)}</span><span class="n">${h.connections}</span>`;
      row.addEventListener("click", async () => {
        graph.focus(h.id);
        const resp = await fetch("/api/note?id=" + encodeURIComponent(h.id));
        if (resp.ok) renderInspector(await resp.json());
      });
      el.appendChild(row);
    });
  }

  function renderFilters(counts) {
    const el = document.getElementById("filters");
    el.innerHTML = "";
    let total = 0;
    Object.entries(counts).forEach(([type, count]) => {
      total += count;
      const row = document.createElement("div");
      row.className = "filter-row";
      row.innerHTML = `<span class="filter-label"><span class="swatch" style="background:${window.JarvisGraph.colorForType(type)}"></span>${escapeHtml(type)}</span><span class="count">${count}</span>`;
      row.addEventListener("click", () => {
        if (hiddenTypes.has(type)) hiddenTypes.delete(type); else hiddenTypes.add(type);
        row.classList.toggle("off", hiddenTypes.has(type));
      });
      el.appendChild(row);
    });
    document.getElementById("filter-total").textContent = ` ${total} total`;
  }

  let graphRefreshTimer = null;
  function refreshGraphSoon() {
    if (graphRefreshTimer) clearTimeout(graphRefreshTimer);
    graphRefreshTimer = setTimeout(loadGraph, 800);
  }

  async function loadGraph() {
    const resp = await fetch("/api/graph");
    const data = await resp.json();
    graph.loadData(data);
    renderHubs(data.top_hubs);
    renderFilters(data.counts_by_type);
  }

  // ------------------------------------------------------------------ status

  function updateModelBadge(modelUsed) {
    document.getElementById("model-pill").style.display = modelUsed ? "none" : "inline-flex";
  }

  async function pollStatus() {
    try {
      const resp = await fetch("/api/status");
      const s = await resp.json();
      document.getElementById("online-dot").className = "dot good";
      document.getElementById("online-text").textContent = "online";
      document.getElementById("model-pill").style.display = s.model_available ? "none" : "inline-flex";
      document.getElementById("voice-pill").style.display = s.voice_available ? "none" : "inline-flex";
      document.getElementById("demo-pill").style.display = s.demo ? "inline-flex" : "none";
      document.getElementById("note-count-pill").textContent = `${s.note_count} notes indexed`;
    } catch (e) {
      document.getElementById("online-dot").className = "dot bad";
      document.getElementById("online-text").textContent = "server unreachable";
    }
  }

  function tickClock() {
    const now = new Date();
    document.getElementById("clock").textContent =
      now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) +
      "  |  " + now.toLocaleDateString([], { month: "long", day: "numeric", year: "numeric" });
  }

  // --------------------------------------------------------------- boot

  setState("idle");
  loadGraph();
  pollStatus();
  setInterval(pollStatus, STATUS_POLL_MS);
  tickClock();
  setInterval(tickClock, 1000);

  addMessage("jarvis", "Evening, sir. Ready when you are.", null);
})();
