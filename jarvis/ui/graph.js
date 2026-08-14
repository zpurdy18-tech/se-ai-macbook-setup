"use strict";

/**
 * Canvas knowledge graph: force-directed layout with a spatial grid so
 * repulsion stays roughly O(n) instead of O(n^2), pan/zoom/drag, hover
 * highlighting, shortest-path on shift-click, collision-avoiding labels,
 * and a subtle idle edge pulse.
 */
class JarvisGraph {
  constructor(canvas, opts = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.onFocus = opts.onFocus || function () {};

    this.nodes = [];
    this.edges = [];
    this.byId = new Map();
    this.adjacency = new Map();

    this.camera = { x: 0, y: 0, scale: 1 };
    this.hoverNode = null;
    this.focusNode = null;
    this.pathSourceNode = null;
    this.pathEdgeSet = new Set();
    this.pathNodeSet = new Set();

    this.dragNode = null;
    this.dragOffset = { x: 0, y: 0 };
    this.panning = false;
    this.panStart = { x: 0, y: 0 };
    this.cameraStart = { x: 0, y: 0 };
    this.lastMouse = { x: 0, y: 0 };

    this.repulsionCutoff = 160;
    this.gridCellSize = this.repulsionCutoff;

    this._resize = this._resize.bind(this);
    window.addEventListener("resize", this._resize);
    this._resize();

    this._bindEvents();
    this._tick = this._tick.bind(this);
    requestAnimationFrame(this._tick);

    this._idlePulseLoop();
  }

  setData(nodes, edges) {
    const prev = this.byId;
    this.nodes = nodes.map((n) => {
      const old = prev.get(n.id);
      return {
        ...n,
        x: old ? old.x : (Math.random() - 0.5) * 400,
        y: old ? old.y : (Math.random() - 0.5) * 400,
        vx: 0,
        vy: 0,
        fixed: false,
      };
    });
    this.byId = new Map(this.nodes.map((n) => [n.id, n]));
    this.edges = edges
      .map((e) => ({ source: e.source, target: e.target }))
      .filter((e) => this.byId.has(e.source) && this.byId.has(e.target));

    this.adjacency = new Map();
    for (const n of this.nodes) this.adjacency.set(n.id, new Set());
    for (const e of this.edges) {
      this.adjacency.get(e.source).add(e.target);
      this.adjacency.get(e.target).add(e.source);
    }
  }

  _resize() {
    const rect = this.canvas.parentElement.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    this.canvas.width = rect.width * dpr;
    this.canvas.height = rect.height * dpr;
    this.canvas.style.width = rect.width + "px";
    this.canvas.style.height = rect.height + "px";
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.width = rect.width;
    this.height = rect.height;
  }

  _screenToWorld(sx, sy) {
    return {
      x: (sx - this.width / 2 - this.camera.x) / this.camera.scale,
      y: (sy - this.height / 2 - this.camera.y) / this.camera.scale,
    };
  }

  _worldToScreen(wx, wy) {
    return {
      x: wx * this.camera.scale + this.width / 2 + this.camera.x,
      y: wy * this.camera.scale + this.height / 2 + this.camera.y,
    };
  }

  _nodeRadius(n) {
    return 5 + Math.min(18, Math.sqrt(n.degree || 0) * 3.2);
  }

  _hitTest(sx, sy) {
    const world = this._screenToWorld(sx, sy);
    let best = null;
    let bestDist = Infinity;
    for (const n of this.nodes) {
      const r = this._nodeRadius(n);
      const dx = n.x - world.x;
      const dy = n.y - world.y;
      const d = Math.sqrt(dx * dx + dy * dy);
      if (d <= r + 3 && d < bestDist) {
        best = n;
        bestDist = d;
      }
    }
    return best;
  }

  _bindEvents() {
    const c = this.canvas;

    c.addEventListener("mousedown", (e) => {
      const rect = c.getBoundingClientRect();
      const sx = e.clientX - rect.left;
      const sy = e.clientY - rect.top;
      const hit = this._hitTest(sx, sy);
      if (hit) {
        this.dragNode = hit;
        hit.fixed = true;
        const world = this._screenToWorld(sx, sy);
        this.dragOffset = { x: hit.x - world.x, y: hit.y - world.y };
      } else {
        this.panning = true;
        this.panStart = { x: e.clientX, y: e.clientY };
        this.cameraStart = { x: this.camera.x, y: this.camera.y };
      }
    });

    window.addEventListener("mousemove", (e) => {
      const rect = c.getBoundingClientRect();
      const sx = e.clientX - rect.left;
      const sy = e.clientY - rect.top;
      this.lastMouse = { x: sx, y: sy };

      if (this.dragNode) {
        const world = this._screenToWorld(sx, sy);
        this.dragNode.x = world.x + this.dragOffset.x;
        this.dragNode.y = world.y + this.dragOffset.y;
      } else if (this.panning) {
        this.camera.x = this.cameraStart.x + (e.clientX - this.panStart.x);
        this.camera.y = this.cameraStart.y + (e.clientY - this.panStart.y);
      } else {
        this.hoverNode = this._hitTest(sx, sy);
      }
    });

    window.addEventListener("mouseup", (e) => {
      if (this.dragNode) {
        this.dragNode.fixed = false;
        this.dragNode = null;
      }
      this.panning = false;
    });

    c.addEventListener("click", (e) => {
      if (this.panning) return;
      const rect = c.getBoundingClientRect();
      const hit = this._hitTest(e.clientX - rect.left, e.clientY - rect.top);
      if (!hit) return;

      if (e.shiftKey && this.pathSourceNode && this.pathSourceNode.id !== hit.id) {
        this._computeShortestPath(this.pathSourceNode.id, hit.id);
        this.pathSourceNode = null;
      } else if (e.shiftKey) {
        this.pathSourceNode = hit;
        this.pathEdgeSet = new Set();
        this.pathNodeSet = new Set();
      } else {
        this.focusNode = hit;
        this.pathSourceNode = hit;
        this.pathEdgeSet = new Set();
        this.pathNodeSet = new Set();
        this.onFocus(hit);
      }
    });

    c.addEventListener("wheel", (e) => {
      e.preventDefault();
      const factor = e.deltaY < 0 ? 1.08 : 1 / 1.08;
      this.camera.scale = Math.max(0.15, Math.min(4, this.camera.scale * factor));
    }, { passive: false });
  }

  _computeShortestPath(sourceId, targetId) {
    const visited = new Set([sourceId]);
    const queue = [[sourceId, [sourceId]]];
    let path = null;
    while (queue.length) {
      const [current, p] = queue.shift();
      if (current === targetId) { path = p; break; }
      for (const neighbor of this.adjacency.get(current) || []) {
        if (visited.has(neighbor)) continue;
        visited.add(neighbor);
        queue.push([neighbor, [...p, neighbor]]);
      }
    }
    this.pathNodeSet = new Set(path || []);
    this.pathEdgeSet = new Set();
    if (path) {
      for (let i = 0; i < path.length - 1; i++) {
        this.pathEdgeSet.add(path[i] + "->" + path[i + 1]);
        this.pathEdgeSet.add(path[i + 1] + "->" + path[i]);
      }
    }
  }

  _idlePulseLoop() {
    this.pulses = [];
    const spawn = () => {
      if (this.edges.length) {
        const e = this.edges[Math.floor(Math.random() * this.edges.length)];
        this.pulses.push({ edge: e, t: 0 });
      }
      const delay = 2500 + Math.random() * 2500;
      setTimeout(spawn, delay);
    };
    setTimeout(spawn, 1500);
  }

  // -- physics -------------------------------------------------------------

  _step() {
    const n = this.nodes.length;
    if (n === 0) return;

    const grid = new Map();
    const cell = (x, y) => Math.floor(x / this.gridCellSize) + "," + Math.floor(y / this.gridCellSize);
    for (const node of this.nodes) {
      const key = cell(node.x, node.y);
      if (!grid.has(key)) grid.set(key, []);
      grid.get(key).push(node);
    }

    const repulsionStrength = 1800;
    for (const node of this.nodes) {
      if (node.fixed) continue;
      let fx = 0, fy = 0;
      const cx = Math.floor(node.x / this.gridCellSize);
      const cy = Math.floor(node.y / this.gridCellSize);
      for (let gx = cx - 1; gx <= cx + 1; gx++) {
        for (let gy = cy - 1; gy <= cy + 1; gy++) {
          const bucket = grid.get(gx + "," + gy);
          if (!bucket) continue;
          for (const other of bucket) {
            if (other === node) continue;
            let dx = node.x - other.x;
            let dy = node.y - other.y;
            let distSq = dx * dx + dy * dy;
            if (distSq > this.repulsionCutoff * this.repulsionCutoff) continue;
            if (distSq < 1) distSq = 1;
            const dist = Math.sqrt(distSq);
            const force = repulsionStrength / distSq;
            fx += (dx / dist) * force;
            fy += (dy / dist) * force;
          }
        }
      }
      // centering pull
      fx += -node.x * 0.004;
      fy += -node.y * 0.004;

      node.vx = (node.vx + fx * 0.02) * 0.82;
      node.vy = (node.vy + fy * 0.02) * 0.82;
    }

    const attraction = 0.02;
    for (const e of this.edges) {
      const a = this.byId.get(e.source);
      const b = this.byId.get(e.target);
      if (!a || !b) continue;
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const dist = Math.sqrt(dx * dx + dy * dy) || 1;
      const target = 120;
      const force = (dist - target) * attraction;
      const fx = (dx / dist) * force;
      const fy = (dy / dist) * force;
      if (!a.fixed) { a.vx += fx * 0.02; a.vy += fy * 0.02; }
      if (!b.fixed) { b.vx -= fx * 0.02; b.vy -= fy * 0.02; }
    }

    for (const node of this.nodes) {
      if (node.fixed) continue;
      node.x += node.vx;
      node.y += node.vy;
    }
  }

  // -- render ---------------------------------------------------------------

  _tick() {
    this._step();
    this._draw();
    requestAnimationFrame(this._tick);
  }

  _draw() {
    const ctx = this.ctx;
    ctx.clearRect(0, 0, this.width, this.height);

    const dimAll = !!(this.hoverNode || this.focusNode);
    const highlightSet = this.hoverNode
      ? new Set([this.hoverNode.id, ...(this.adjacency.get(this.hoverNode.id) || [])])
      : null;

    // edges
    for (const e of this.edges) {
      const a = this.byId.get(e.source);
      const b = this.byId.get(e.target);
      if (!a || !b) continue;
      const pa = this._worldToScreen(a.x, a.y);
      const pb = this._worldToScreen(b.x, b.y);

      const onPath = this.pathEdgeSet.has(e.source + "->" + e.target);
      let alpha = 0.18;
      if (onPath) alpha = 0.9;
      else if (highlightSet && highlightSet.has(a.id) && highlightSet.has(b.id)) alpha = 0.7;
      else if (dimAll) alpha = 0.04;

      ctx.strokeStyle = onPath ? "rgba(95,227,255," + alpha + ")" : "rgba(120,190,220," + alpha + ")";
      ctx.lineWidth = onPath ? 2 : 1;
      ctx.beginPath();
      ctx.moveTo(pa.x, pa.y);
      ctx.lineTo(pb.x, pb.y);
      ctx.stroke();
    }

    // idle pulses
    if (this.pulses && this.pulses.length) {
      const remaining = [];
      for (const pulse of this.pulses) {
        pulse.t += 0.02;
        if (pulse.t >= 1) continue;
        const a = this.byId.get(pulse.edge.source);
        const b = this.byId.get(pulse.edge.target);
        if (a && b) {
          const x = a.x + (b.x - a.x) * pulse.t;
          const y = a.y + (b.y - a.y) * pulse.t;
          const p = this._worldToScreen(x, y);
          ctx.fillStyle = "rgba(95,227,255,0.8)";
          ctx.beginPath();
          ctx.arc(p.x, p.y, 2.2, 0, Math.PI * 2);
          ctx.fill();
        }
        remaining.push(pulse);
      }
      this.pulses = remaining;
    }

    // nodes
    const sorted = [...this.nodes].sort((a, b) => (a.degree || 0) - (b.degree || 0));
    for (const node of sorted) {
      const p = this._worldToScreen(node.x, node.y);
      let r = this._nodeRadius(node);
      let alpha = 1;

      const isHover = this.hoverNode && this.hoverNode.id === node.id;
      const isFocus = this.focusNode && this.focusNode.id === node.id;
      const onPath = this.pathNodeSet.has(node.id);

      if (highlightSet && !highlightSet.has(node.id) && !onPath) alpha = 0.1;
      else if (dimAll && !onPath && !isFocus && !highlightSet) alpha = 1;

      if (isHover) r *= 1.25;

      const color = onPath ? "95,227,255" : node.ext === ".pdf" ? "200,150,255" : node.ext === ".txt" ? "150,200,150" : "95,227,255";

      ctx.beginPath();
      ctx.arc(p.x, p.y, r, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(${color},${0.22 * alpha})`;
      ctx.fill();
      ctx.lineWidth = isFocus ? 2 : 1;
      ctx.strokeStyle = `rgba(${color},${0.85 * alpha})`;
      ctx.stroke();

      if (isHover || isFocus) {
        ctx.shadowColor = "rgba(95,227,255,0.6)";
        ctx.shadowBlur = 14;
        ctx.stroke();
        ctx.shadowBlur = 0;
      }
    }

    this._drawLabels(sorted, highlightSet, dimAll);
  }

  _drawLabels(sortedByDegreeAsc, highlightSet, dimAll) {
    const ctx = this.ctx;
    ctx.font = "11px -apple-system, sans-serif";
    ctx.textBaseline = "middle";

    const byDegreeDesc = [...sortedByDegreeAsc].reverse();
    const placedBoxes = [];

    for (const node of byDegreeDesc) {
      if (this.camera.scale < 0.4 && (node.degree || 0) < 3) continue;
      const p = this._worldToScreen(node.x, node.y);
      const r = this._nodeRadius(node);
      const label = node.title || node.filename;
      const width = ctx.measureText(label).width;
      const box = { x: p.x + r + 4, y: p.y - 7, w: width + 4, h: 14 };

      let overlaps = false;
      for (const other of placedBoxes) {
        if (box.x < other.x + other.w && box.x + box.w > other.x &&
            box.y < other.y + other.h && box.y + box.h > other.y) {
          overlaps = true;
          break;
        }
      }
      if (overlaps) continue;
      placedBoxes.push(box);

      let alpha = 0.85;
      if (highlightSet && !highlightSet.has(node.id) && !this.pathNodeSet.has(node.id)) alpha = 0.08;

      ctx.fillStyle = `rgba(217,236,244,${alpha})`;
      ctx.fillText(label, box.x, p.y);
    }
  }

  focusOnNode(id) {
    const node = this.byId.get(id);
    if (node) {
      this.focusNode = node;
      this.pathSourceNode = node;
      this.pathEdgeSet = new Set();
      this.pathNodeSet = new Set();
      this.onFocus(node);
    }
  }
}

window.JarvisGraph = JarvisGraph;
