/* Force-directed note graph on <canvas>. No dependencies.
 * Spatial-grid repulsion keeps cost near-linear past ~1500 nodes.
 * Labels are drawn most-connected-first and skipped on collision. */
(function () {
  const TYPE_COLORS = {
    classes: "#4fd6ff",
    assignments: "#ff9f4f",
    notes: "#9f7fff",
    budget: "#4fe0a0",
    note: "#4fd6ff",
    pdf: "#ffb454",
  };

  function colorForType(t) {
    if (TYPE_COLORS[t]) return TYPE_COLORS[t];
    let h = 0;
    for (const c of t) h = (h * 31 + c.charCodeAt(0)) % 360;
    return `hsl(${h}, 70%, 65%)`;
  }

  const REPEL_CUTOFF = 170;
  const REPEL_STRENGTH = 2200;
  const SPRING_LENGTH = 95;
  const SPRING_STRENGTH = 0.02;
  const CENTER_STRENGTH = 0.0022;
  const DAMPING = 0.86;
  const BREATH_STRENGTH = 0.6;
  const CELL_SIZE = REPEL_CUTOFF;
  const PULSE_SPEED = 0.012; // fraction of edge per frame
  const PULSE_INTERVAL_MS = 2400;

  class Graph {
    constructor(canvas) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.nodes = [];
      this.nodesById = new Map();
      this.edges = [];
      this.adjacency = new Map();
      this.hiddenTypes = new Set();
      this.hoverNode = null;
      this.focusNodeId = null;
      this.pathSet = null;
      this.pathAnchor = null;
      this.pan = { x: 0, y: 0 };
      this.zoom = 1;
      this.dragNode = null;
      this.panning = false;
      this.lastMouse = { x: 0, y: 0 };
      this.moved = false;
      this.onNodeClick = null;
      this.pulses = [];
      this.tick0 = performance.now();

      this._resize();
      window.addEventListener("resize", () => this._resize());
      this._bindEvents();
      requestAnimationFrame((t) => this._tick(t));
      setInterval(() => this._spawnPulse(), PULSE_INTERVAL_MS);
    }

    _resize() {
      const dpr = window.devicePixelRatio || 1;
      this.canvas.width = window.innerWidth * dpr;
      this.canvas.height = window.innerHeight * dpr;
      this.canvas.style.width = window.innerWidth + "px";
      this.canvas.style.height = window.innerHeight + "px";
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      this.width = window.innerWidth;
      this.height = window.innerHeight;
    }

    loadData(data) {
      this.nodes = data.nodes.map((n, i) => {
        const angle = i * 2.399963; // golden angle spiral -> even initial spread
        const radius = 12 * Math.sqrt(i + 1);
        return {
          ...n,
          r: Math.min(26, 6 + n.connections * 1.7),
          x: Math.cos(angle) * radius,
          y: Math.sin(angle) * radius,
          vx: 0,
          vy: 0,
          fixed: false,
        };
      });
      this.nodesById = new Map(this.nodes.map((n) => [n.id, n]));
      this.edges = data.edges
        .map((e) => ({ source: this.nodesById.get(e.source), target: this.nodesById.get(e.target) }))
        .filter((e) => e.source && e.target);

      this.adjacency = new Map();
      for (const n of this.nodes) this.adjacency.set(n.id, new Set());
      for (const e of this.edges) {
        this.adjacency.get(e.source.id).add(e.target.id);
        this.adjacency.get(e.target.id).add(e.source.id);
      }
      this.focusNodeId = null;
      this.pathSet = null;
      this.pathAnchor = null;
    }

    setHiddenTypes(set) {
      this.hiddenTypes = set;
    }

    visible(n) {
      return !this.hiddenTypes.has(n.type);
    }

    focus(id) {
      this.focusNodeId = id;
      if (this.pathAnchor && this.pathAnchor !== id) {
        this.pathSet = this._shortestPath(this.pathAnchor, id);
        this.pathAnchor = null;
      }
    }

    shiftFocus(id) {
      if (!this.focusNodeId) {
        this.focus(id);
        return;
      }
      this.pathSet = this._shortestPath(this.focusNodeId, id);
      this.focusNodeId = id;
    }

    _shortestPath(fromId, toId) {
      if (fromId === toId) return new Set([fromId]);
      const prev = new Map();
      const queue = [fromId];
      const seen = new Set([fromId]);
      while (queue.length) {
        const cur = queue.shift();
        if (cur === toId) break;
        for (const next of this.adjacency.get(cur) || []) {
          if (!seen.has(next)) {
            seen.add(next);
            prev.set(next, cur);
            queue.push(next);
          }
        }
      }
      if (!seen.has(toId)) return null;
      const path = [toId];
      let cur = toId;
      while (cur !== fromId) {
        cur = prev.get(cur);
        path.push(cur);
      }
      return new Set(path);
    }

    _spawnPulse() {
      const visibleEdges = this.edges.filter((e) => this.visible(e.source) && this.visible(e.target));
      if (!visibleEdges.length) return;
      const e = visibleEdges[Math.floor(Math.random() * visibleEdges.length)];
      this.pulses.push({ edge: e, t: 0 });
    }

    // ---------------------------------------------------------- simulation

    _step() {
      const grid = new Map();
      const key = (x, y) => `${Math.floor(x / CELL_SIZE)}:${Math.floor(y / CELL_SIZE)}`;
      for (const n of this.nodes) {
        const k = key(n.x, n.y);
        if (!grid.has(k)) grid.set(k, []);
        grid.get(k).push(n);
      }

      for (const n of this.nodes) {
        if (n === this.dragNode) continue;
        let fx = 0, fy = 0;
        const cx = Math.floor(n.x / CELL_SIZE), cy = Math.floor(n.y / CELL_SIZE);
        for (let gx = cx - 1; gx <= cx + 1; gx++) {
          for (let gy = cy - 1; gy <= cy + 1; gy++) {
            const bucket = grid.get(`${gx}:${gy}`);
            if (!bucket) continue;
            for (const other of bucket) {
              if (other === n) continue;
              const dx = n.x - other.x, dy = n.y - other.y;
              const distSq = dx * dx + dy * dy || 0.01;
              const dist = Math.sqrt(distSq);
              if (dist > REPEL_CUTOFF) continue;
              const force = REPEL_STRENGTH / distSq;
              fx += (dx / dist) * force;
              fy += (dy / dist) * force;
            }
          }
        }
        // gentle centering so the graph doesn't drift off-screen
        fx += -n.x * CENTER_STRENGTH;
        fy += -n.y * CENTER_STRENGTH;
        // breathing: tiny per-node oscillation, keyed by id so it's stable
        const t = (performance.now() - this.tick0) / 1000;
        const seed = hash(n.id);
        fx += Math.sin(t * 0.6 + seed) * BREATH_STRENGTH;
        fy += Math.cos(t * 0.5 + seed) * BREATH_STRENGTH;

        n.vx = (n.vx + fx) * DAMPING;
        n.vy = (n.vy + fy) * DAMPING;
      }

      for (const e of this.edges) {
        const dx = e.target.x - e.source.x, dy = e.target.y - e.source.y;
        const dist = Math.sqrt(dx * dx + dy * dy) || 0.01;
        const stretch = dist - SPRING_LENGTH;
        const force = stretch * SPRING_STRENGTH;
        const fx = (dx / dist) * force, fy = (dy / dist) * force;
        if (e.source !== this.dragNode) { e.source.vx += fx; e.source.vy += fy; }
        if (e.target !== this.dragNode) { e.target.vx -= fx; e.target.vy -= fy; }
      }

      for (const n of this.nodes) {
        if (n === this.dragNode) continue;
        n.x += n.vx * 0.16;
        n.y += n.vy * 0.16;
      }
    }

    // ------------------------------------------------------------ drawing

    worldToScreen(x, y) {
      return {
        x: (x + this.pan.x) * this.zoom + this.width / 2,
        y: (y + this.pan.y) * this.zoom + this.height / 2,
      };
    }
    screenToWorld(x, y) {
      return {
        x: (x - this.width / 2) / this.zoom - this.pan.x,
        y: (y - this.height / 2) / this.zoom - this.pan.y,
      };
    }

    _draw() {
      const ctx = this.ctx;
      ctx.clearRect(0, 0, this.width, this.height);

      const focus = this.focusNodeId ? this.nodesById.get(this.focusNodeId) : null;
      const hoverAdj = this.hoverNode ? this.adjacency.get(this.hoverNode.id) : null;
      const dim = !!(this.hoverNode || focus);

      // edges
      for (const e of this.edges) {
        if (!this.visible(e.source) || !this.visible(e.target)) continue;
        const a = this.worldToScreen(e.source.x, e.source.y);
        const b = this.worldToScreen(e.target.x, e.target.y);
        const onPath = this.pathSet && this.pathSet.has(e.source.id) && this.pathSet.has(e.target.id);
        const lit =
          (this.hoverNode && (e.source === this.hoverNode || e.target === this.hoverNode)) ||
          (focus && (e.source === focus || e.target === focus)) ||
          onPath;
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        if (onPath) {
          ctx.strokeStyle = "rgba(79,214,255,0.9)";
          ctx.lineWidth = 2;
        } else if (lit) {
          ctx.strokeStyle = "rgba(220,233,247,0.55)";
          ctx.lineWidth = 1.4;
        } else {
          ctx.strokeStyle = dim ? "rgba(120,150,180,0.05)" : "rgba(120,150,180,0.14)";
          ctx.lineWidth = 1;
        }
        ctx.stroke();
      }

      // traveling pulses
      this.pulses = this.pulses.filter((p) => p.t < 1);
      for (const p of this.pulses) {
        const e = p.edge;
        if (!this.visible(e.source) || !this.visible(e.target)) { p.t = 1; continue; }
        const x = e.source.x + (e.target.x - e.source.x) * p.t;
        const y = e.source.y + (e.target.y - e.source.y) * p.t;
        const s = this.worldToScreen(x, y);
        ctx.beginPath();
        ctx.arc(s.x, s.y, 2.4, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(79,214,255,0.9)";
        ctx.fill();
        p.t += PULSE_SPEED;
      }

      // nodes
      const labelBoxes = [];
      const sorted = [...this.nodes].filter((n) => this.visible(n)).sort((a, b) => b.connections - a.connections);

      for (const n of sorted) {
        const s = this.worldToScreen(n.x, n.y);
        const isHover = this.hoverNode === n;
        const isFocus = focus === n;
        const onPath = this.pathSet && this.pathSet.has(n.id);
        const connected = hoverAdj && hoverAdj.has(n.id);
        const faded = dim && !isHover && !isFocus && !connected && !onPath;

        const r = s === undefined ? n.r : n.r * (isHover || isFocus ? 1.25 : 1);
        ctx.globalAlpha = faded ? 0.1 : 1;
        ctx.beginPath();
        ctx.arc(s.x, s.y, r * this.zoom, 0, Math.PI * 2);
        ctx.fillStyle = colorForType(n.type);
        ctx.fill();
        if (isFocus || onPath) {
          ctx.lineWidth = 2;
          ctx.strokeStyle = "#ffffff";
          ctx.stroke();
        }
        ctx.globalAlpha = 1;

        if (!faded) {
          const label = n.title;
          const textW = ctx.measureText(label).width;
          const box = { x1: s.x + r * this.zoom + 4, y1: s.y - 7, x2: s.x + r * this.zoom + 8 + textW, y2: s.y + 7 };
          const collides = labelBoxes.some(
            (b) => box.x1 < b.x2 && box.x2 > b.x1 && box.y1 < b.y2 && box.y2 > b.y1
          );
          if (!collides && this.zoom > 0.45) {
            labelBoxes.push(box);
            ctx.font = "11px monospace";
            ctx.fillStyle = isHover || isFocus ? "#dce9f7" : "rgba(220,233,247,0.65)";
            ctx.fillText(label, box.x1, s.y + 4);
          }
        }
      }
    }

    _tick(t) {
      this._step();
      this._draw();
      requestAnimationFrame((t2) => this._tick(t2));
    }

    // ------------------------------------------------------------ events

    _nodeAt(sx, sy) {
      for (let i = this.nodes.length - 1; i >= 0; i--) {
        const n = this.nodes[i];
        if (!this.visible(n)) continue;
        const s = this.worldToScreen(n.x, n.y);
        const r = n.r * this.zoom;
        if ((s.x - sx) ** 2 + (s.y - sy) ** 2 <= (r + 4) ** 2) return n;
      }
      return null;
    }

    _bindEvents() {
      const c = this.canvas;
      c.addEventListener("mousedown", (ev) => {
        const n = this._nodeAt(ev.clientX, ev.clientY);
        this.moved = false;
        if (n) {
          this.dragNode = n;
        } else {
          this.panning = true;
        }
        this.lastMouse = { x: ev.clientX, y: ev.clientY };
      });

      window.addEventListener("mousemove", (ev) => {
        const dx = ev.clientX - this.lastMouse.x, dy = ev.clientY - this.lastMouse.y;
        if (Math.abs(dx) > 2 || Math.abs(dy) > 2) this.moved = true;

        if (this.dragNode) {
          const w = this.screenToWorld(ev.clientX, ev.clientY);
          this.dragNode.x = w.x;
          this.dragNode.y = w.y;
          this.dragNode.vx = 0;
          this.dragNode.vy = 0;
        } else if (this.panning) {
          this.pan.x += dx / this.zoom;
          this.pan.y += dy / this.zoom;
        } else {
          this.hoverNode = this._nodeAt(ev.clientX, ev.clientY);
          c.style.cursor = this.hoverNode ? "pointer" : "grab";
        }
        this.lastMouse = { x: ev.clientX, y: ev.clientY };
      });

      window.addEventListener("mouseup", (ev) => {
        if (!this.moved) this._handleClick(ev);
        this.dragNode = null;
        this.panning = false;
      });

      c.addEventListener("wheel", (ev) => {
        ev.preventDefault();
        const before = this.screenToWorld(ev.clientX, ev.clientY);
        this.zoom = Math.max(0.2, Math.min(3, this.zoom * (ev.deltaY < 0 ? 1.08 : 0.92)));
        const after = this.screenToWorld(ev.clientX, ev.clientY);
        this.pan.x += after.x - before.x;
        this.pan.y += after.y - before.y;
      }, { passive: false });
    }

    _handleClick(ev) {
      const n = this._nodeAt(ev.clientX, ev.clientY);
      if (!n) return;
      if (ev.shiftKey) {
        this.shiftFocus(n.id);
      } else {
        this.pathSet = null;
        this.focus(n.id);
      }
      if (this.onNodeClick) this.onNodeClick(n);
    }
  }

  function hash(str) {
    let h = 0;
    for (const c of str) h = (h * 31 + c.charCodeAt(0)) % 1000;
    return h / 1000;
  }

  window.JarvisGraph = { Graph, colorForType };
})();
