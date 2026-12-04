import {
  edgePairKey,
  findScenarioEdge,
  getEdgePolylineWorld,
  getOrientedLegPoints
} from './builder.js';
import { VEHICLE_COLORS, getActiveMapModel, getPal, state } from './state.js';

export const mapCanvas = document.getElementById('mapCanvas');
export const mapCtx = mapCanvas.getContext('2d');

export function worldToScreen(wx, wy) {
  const rect = mapCanvas.getBoundingClientRect();
  return {
    x: rect.width / 2 + (wx - state.cam.offsetX) * state.cam.scale,
    y: rect.height / 2 - (wy - state.cam.offsetY) * state.cam.scale
  };
}

export function screenToWorld(sx, sy) {
  const rect = mapCanvas.getBoundingClientRect();
  return {
    x: (sx - rect.width / 2) / state.cam.scale + state.cam.offsetX,
    y: (rect.height / 2 - sy) / state.cam.scale + state.cam.offsetY
  };
}

export function fitView() {
  const model = getActiveMapModel();
  if (!model || !model.nodes.length) return;
  const xs = model.nodes.map(n => n.x);
  const ys = model.nodes.map(n => n.y);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  const minY = Math.min(...ys), maxY = Math.max(...ys);
  const rect = mapCanvas.getBoundingClientRect();
  const padW = Math.max(120, rect.width - 150);
  const padH = Math.max(120, rect.height - 130);
  const spanX = Math.max(1.5, maxX - minX);
  const spanY = Math.max(1.5, maxY - minY);
  state.cam.scale = Math.max(16, Math.min(95, Math.min(padW / spanX, padH / spanY)));
  state.cam.offsetX = (minX + maxX) / 2;
  state.cam.offsetY = (minY + maxY) / 2;
}

export function findNodeAtScreen(sx, sy, model = null) {
  const sc = model || getActiveMapModel();
  if (!sc) return null;
  for (const n of sc.nodes) {
    const p = worldToScreen(n.x, n.y);
    if (Math.hypot(p.x - sx, p.y - sy) <= 13) return n;
  }
  return null;
}

export function distToSegment(px, py, x1, y1, x2, y2) {
  const dx = x2 - x1, dy = y2 - y1;
  const lenSq = dx * dx + dy * dy;
  if (lenSq === 0) return Math.hypot(px - x1, py - y1);
  const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / lenSq));
  return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
}

export function findEdgeAtScreen(sx, sy, model = null) {
  const sc = model || getActiveMapModel();
  if (!sc || !sc.edges) return null;
  const nodeMap = Object.fromEntries(sc.nodes.map(n => [n.id, n]));
  let best = null, bestD = 12;
  for (const e of sc.edges) {
    const pts = getEdgePolylineWorld(e, nodeMap).map(pt => worldToScreen(pt[0], pt[1]));
    for (let i = 0; i < pts.length - 1; i++) {
      const d = distToSegment(sx, sy, pts[i].x, pts[i].y, pts[i + 1].x, pts[i + 1].y);
      if (d < bestD) { bestD = d; best = e; }
    }
  }
  return best;
}

export function findFeatureAtScreen(sx, sy, model) {
  const feats = model?.city_features || [];
  for (let i = feats.length - 1; i >= 0; i--) {
    const f = feats[i];
    if (f.type === 'park' || f.type === 'district') {
      const tl = worldToScreen(f.x, f.y + f.h);
      const br = worldToScreen(f.x + f.w, f.y);
      if (sx >= tl.x && sx <= br.x && sy >= tl.y && sy <= br.y) return i;
    } else if (f.type === 'pond') {
      const c = worldToScreen(f.x, f.y);
      const rxPx = Math.max(10, (f.rx || 1) * state.cam.scale);
      const ryPx = Math.max(10, (f.ry || 1) * state.cam.scale);
      const norm = ((sx - c.x) ** 2) / (rxPx ** 2) + ((sy - c.y) ** 2) / (ryPx ** 2);
      if (norm <= 1.1) return i;
    } else if (f.type === 'river' && f.points && f.points.length > 1) {
      const sPts = f.points.map(pt => worldToScreen(pt[0], pt[1]));
      const tol = Math.max(10, ((f.width || 1) * state.cam.scale) / 2);
      for (let j = 0; j < sPts.length - 1; j++) {
        if (distToSegment(sx, sy, sPts[j].x, sPts[j].y, sPts[j + 1].x, sPts[j + 1].y) <= tol) return i;
      }
    }
  }
  return -1;
}

function drawArrowCurve(ctx, x1, y1, x2, y2, color, width, glow = false, dashed = false) {
  const pal = getPal();
  const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
  const dx = x2 - x1, dy = y2 - y1;
  const len = Math.hypot(dx, dy) || 1;
  const curve = Math.min(22, len * 0.10);
  const cx = mx - (dy / len) * curve, cy = my + (dx / len) * curve;

  ctx.save();
  if (glow) { ctx.shadowColor = pal.routeGlow; ctx.shadowBlur = 10; }
  if (dashed) ctx.setLineDash([5, 5]);
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.quadraticCurveTo(cx, cy, x2, y2);
  ctx.stroke();

  const t = 0.84;
  const px = (1 - t) * (1 - t) * x1 + 2 * (1 - t) * t * cx + t * t * x2;
  const py = (1 - t) * (1 - t) * y1 + 2 * (1 - t) * t * cy + t * t * y2;
  const tx = 2 * (1 - t) * (cx - x1) + 2 * t * (x2 - cx);
  const ty = 2 * (1 - t) * (cy - y1) + 2 * t * (y2 - cy);
  const ang = Math.atan2(ty, tx);

  ctx.fillStyle = glow ? pal.routeCore : color;
  ctx.beginPath();
  ctx.moveTo(px + Math.cos(ang) * 6.5, py + Math.sin(ang) * 6.5);
  ctx.lineTo(px + Math.cos(ang + 2.55) * 5, py + Math.sin(ang + 2.55) * 5);
  ctx.lineTo(px + Math.cos(ang - 2.55) * 5, py + Math.sin(ang - 2.55) * 5);
  ctx.closePath();
  ctx.fill();
  ctx.restore();
  return { kind: 'curve', x1, y1, cx, cy, x2, y2 };
}

function drawRoadRouteLeg(ctx, worldPts, color, width, glow = false, dashed = false) {
  const pal = getPal();
  const sPts = worldPts.map(pt => worldToScreen(pt[0], pt[1]));
  if (sPts.length < 2) return null;

  ctx.save();
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';
  if (glow) { ctx.shadowColor = pal.routeGlow; ctx.shadowBlur = 10; }
  if (dashed) ctx.setLineDash([6, 5]);
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.beginPath();
  ctx.moveTo(sPts[0].x, sPts[0].y);
  for (let i = 1; i < sPts.length; i++) ctx.lineTo(sPts[i].x, sPts[i].y);
  ctx.stroke();

  if (glow) {
    ctx.shadowBlur = 0;
    ctx.strokeStyle = pal.routeCore;
    ctx.lineWidth = 1.3;
    ctx.stroke();

    const pA = sPts[sPts.length - 2], pB = sPts[sPts.length - 1];
    const mx = pA.x + (pB.x - pA.x) * 0.68, my = pA.y + (pB.y - pA.y) * 0.68;
    const ang = Math.atan2(pB.y - pA.y, pB.x - pA.x);
    ctx.fillStyle = '#ffffff';
    ctx.beginPath();
    ctx.moveTo(mx + Math.cos(ang) * 6, my + Math.sin(ang) * 6);
    ctx.lineTo(mx + Math.cos(ang + 2.55) * 4.5, my + Math.sin(ang + 2.55) * 4.5);
    ctx.lineTo(mx + Math.cos(ang - 2.55) * 4.5, my + Math.sin(ang - 2.55) * 4.5);
    ctx.closePath();
    ctx.fill();
  }
  ctx.restore();
  return { kind: 'poly', pts: sPts };
}

export function sampleSegment(seg, t) {
  if (seg.kind === 'curve') {
    return {
      x: (1 - t) * (1 - t) * seg.x1 + 2 * (1 - t) * t * seg.cx + t * t * seg.x2,
      y: (1 - t) * (1 - t) * seg.y1 + 2 * (1 - t) * t * seg.cy + t * t * seg.y2
    };
  }
  const pts = seg.pts;
  let totalLen = 0;
  const lens = [];
  for (let i = 0; i < pts.length - 1; i++) {
    const d = Math.hypot(pts[i + 1].x - pts[i].x, pts[i + 1].y - pts[i].y);
    lens.push(d);
    totalLen += d;
  }
  let target = t * totalLen;
  for (let i = 0; i < lens.length; i++) {
    if (target <= lens[i] || i === lens.length - 1) {
      const lt = lens[i] > 0 ? target / lens[i] : 0;
      return {
        x: pts[i].x + (pts[i + 1].x - pts[i].x) * lt,
        y: pts[i].y + (pts[i + 1].y - pts[i].y) * lt
      };
    }
    target -= lens[i];
  }
  return pts[pts.length - 1];
}

function drawCityFeatures(ctx, model) {
  const features = model?.city_features;
  if (!features || !features.length) return;
  const pal = getPal();

  features.forEach((f, idx) => {
    const isSel = state.workspace === 'builder' && state.builder.selected?.kind === 'feature' && state.builder.selected?.index === idx;
    if (f.type === 'district') {
      const tl = worldToScreen(f.x, f.y + f.h);
      const br = worldToScreen(f.x + f.w, f.y);
      ctx.save();
      ctx.fillStyle = pal.districtFill;
      ctx.strokeStyle = isSel ? '#f59e0b' : pal.districtStroke;
      ctx.setLineDash([4, 4]);
      ctx.lineWidth = isSel ? 2 : 1;
      ctx.fillRect(tl.x, tl.y, br.x - tl.x, br.y - tl.y);
      ctx.strokeRect(tl.x, tl.y, br.x - tl.x, br.y - tl.y);
      ctx.fillStyle = pal.districtText;
      ctx.font = '600 9.5px "JetBrains Mono", monospace';
      ctx.fillText((f.name || 'DISTRICT').toUpperCase(), tl.x + 8, tl.y + 15);
      ctx.restore();
    } else if (f.type === 'park') {
      const tl = worldToScreen(f.x, f.y + f.h);
      const br = worldToScreen(f.x + f.w, f.y);
      const bw = br.x - tl.x, bh = br.y - tl.y;
      ctx.save();
      ctx.fillStyle = pal.parkFill;
      ctx.strokeStyle = isSel ? '#f59e0b' : pal.parkStroke;
      ctx.lineWidth = isSel ? 2 : 1;
      ctx.fillRect(tl.x, tl.y, bw, bh);
      ctx.strokeRect(tl.x, tl.y, bw, bh);
      ctx.fillStyle = pal.parkText;
      ctx.font = '600 10px "JetBrains Mono", monospace';
      ctx.fillText((f.name || 'PARK').toUpperCase(), tl.x + 10, tl.y + bh / 2 + 3);
      ctx.restore();
    } else if (f.type === 'river' && f.points && f.points.length > 1) {
      const sPts = f.points.map(pt => worldToScreen(pt[0], pt[1]));
      const pxWidth = (f.width || 1.0) * state.cam.scale;
      ctx.save();
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      ctx.strokeStyle = isSel ? 'rgba(245, 158, 11, 0.45)' : pal.riverOuter;
      ctx.lineWidth = pxWidth * 1.15;
      ctx.beginPath();
      ctx.moveTo(sPts[0].x, sPts[0].y);
      for (let i = 1; i < sPts.length; i++) ctx.lineTo(sPts[i].x, sPts[i].y);
      ctx.stroke();

      ctx.strokeStyle = pal.riverInner;
      ctx.lineWidth = pxWidth * 0.72;
      ctx.stroke();

      const mid = sPts[Math.floor(sPts.length / 2)];
      ctx.fillStyle = pal.riverText;
      ctx.font = '600 9.5px "JetBrains Mono", monospace';
      ctx.fillText((f.name || 'RIVER').toUpperCase(), mid.x - 30, mid.y + 3);
      ctx.restore();
    } else if (f.type === 'pond') {
      const c = worldToScreen(f.x, f.y);
      const rx = Math.max(8, (f.rx || 1) * state.cam.scale);
      const ry = Math.max(6, (f.ry || 0.7) * state.cam.scale);
      ctx.save();
      ctx.fillStyle = pal.pondFill;
      ctx.strokeStyle = isSel ? '#f59e0b' : pal.pondStroke;
      ctx.lineWidth = isSel ? 2 : 1.2;
      ctx.beginPath();
      ctx.ellipse(c.x, c.y, rx, ry, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = pal.riverText;
      ctx.font = '600 9px "JetBrains Mono", monospace';
      ctx.fillText((f.name || 'POND').toUpperCase(), c.x - 24, c.y + 3);
      ctx.restore();
    }
  });
}

function drawObstacleMarker(ctx, mx, my, label) {
  ctx.save();
  ctx.fillStyle = '#991b1b';
  ctx.strokeStyle = '#fecaca';
  ctx.lineWidth = 1.6;
  ctx.beginPath();
  ctx.arc(mx, my, 8.5, 0, Math.PI * 2);
  ctx.fill();
  ctx.stroke();

  ctx.strokeStyle = '#ffffff';
  ctx.lineWidth = 1.8;
  ctx.beginPath();
  ctx.moveTo(mx - 3.2, my - 3.2); ctx.lineTo(mx + 3.2, my + 3.2);
  ctx.moveTo(mx + 3.2, my - 3.2); ctx.lineTo(mx - 3.2, my + 3.2);
  ctx.stroke();

  if (label && state.cam.scale >= 22) {
    const text = label.toUpperCase();
    ctx.font = '600 8.5px "JetBrains Mono", monospace';
    const tw = ctx.measureText(text).width + 8;
    ctx.fillStyle = 'rgba(153, 27, 27, 0.92)';
    ctx.strokeStyle = 'rgba(254, 202, 202, 0.6)';
    ctx.lineWidth = 1;
    ctx.fillRect(mx - tw / 2, my - 23, tw, 12);
    ctx.strokeRect(mx - tw / 2, my - 23, tw, 12);
    ctx.fillStyle = '#ffffff';
    ctx.fillText(text, mx - tw / 2 + 4, my - 14);
  }
  ctx.restore();
}

export function drawMap(ts) {
  const rect = mapCanvas.parentElement.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  if (mapCanvas.width !== Math.floor(rect.width * dpr) || mapCanvas.height !== Math.floor(rect.height * dpr)) {
    mapCanvas.width = Math.floor(rect.width * dpr);
    mapCanvas.height = Math.floor(rect.height * dpr);
  }
  mapCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const w = rect.width, h = rect.height;
  const pal = getPal();

  mapCtx.fillStyle = pal.bg;
  mapCtx.fillRect(0, 0, w, h);

  // Tactical Grid
  const gridStep = state.cam.scale;
  if (gridStep >= 14) {
    const startX = (w / 2 - state.cam.offsetX * state.cam.scale) % gridStep;
    const startY = (h / 2 + state.cam.offsetY * state.cam.scale) % gridStep;
    mapCtx.strokeStyle = pal.gridMinor;
    mapCtx.lineWidth = 1;
    for (let x = startX; x < w; x += gridStep) { mapCtx.beginPath(); mapCtx.moveTo(x, 0); mapCtx.lineTo(x, h); mapCtx.stroke(); }
    for (let y = startY; y < h; y += gridStep) { mapCtx.beginPath(); mapCtx.moveTo(0, y); mapCtx.lineTo(w, y); mapCtx.stroke(); }

    const majorStep = gridStep * 5;
    const mStartX = (w / 2 - state.cam.offsetX * state.cam.scale) % majorStep;
    const mStartY = (h / 2 + state.cam.offsetY * state.cam.scale) % majorStep;
    mapCtx.strokeStyle = pal.gridMajor;
    for (let x = mStartX; x < w; x += majorStep) { mapCtx.beginPath(); mapCtx.moveTo(x, 0); mapCtx.lineTo(x, h); mapCtx.stroke(); }
    for (let y = mStartY; y < h; y += majorStep) { mapCtx.beginPath(); mapCtx.moveTo(0, y); mapCtx.lineTo(w, y); mapCtx.stroke(); }
  }

  const model = getActiveMapModel();
  if (!model) return;
  const nodeMap = Object.fromEntries(model.nodes.map(n => [n.id, n]));

  drawCityFeatures(mapCtx, model);

  // Hospital Isochrone Coverage Halos (Tier 2 Coverage Layer)
  if (state.workspace !== 'builder' && state.coverageAnalysis && state.coverageAnalysis.node_statuses) {
    state.coverageAnalysis.node_statuses.forEach(ns => {
      const p = worldToScreen(ns.x, ns.y);
      const rad = Math.max(16, state.cam.scale * 0.85);
      mapCtx.save();
      mapCtx.beginPath();
      mapCtx.arc(p.x, p.y, rad, 0, Math.PI * 2);
      mapCtx.fillStyle = ns.band === 'fast'
        ? 'rgba(16, 185, 129, 0.16)'
        : (ns.band === 'within_sla' ? 'rgba(245, 158, 11, 0.14)' : 'rgba(239, 68, 68, 0.20)');
      mapCtx.fill();
      mapCtx.strokeStyle = ns.band === 'exceeds_sla' ? 'rgba(239, 68, 68, 0.55)' : 'rgba(16, 185, 129, 0.30)';
      mapCtx.setLineDash([3, 3]);
      mapCtx.lineWidth = 1;
      mapCtx.stroke();
      mapCtx.restore();
    });
  }

  // Risk Field Heatmap
  if (document.getElementById('chkHeatmap').checked) {
    model.nodes.forEach(n => {
      if (n.risk <= 0) return;
      const p = worldToScreen(n.x, n.y);
      const rad = Math.max(28, n.risk * state.cam.scale * 0.24);
      const grad = mapCtx.createRadialGradient(p.x, p.y, 2, p.x, p.y, rad);
      grad.addColorStop(0, `rgba(239, 68, 68, ${Math.min(0.22, n.risk * 0.022)})`);
      grad.addColorStop(1, 'rgba(239, 68, 68, 0)');
      mapCtx.fillStyle = grad;
      mapCtx.beginPath();
      mapCtx.arc(p.x, p.y, rad, 0, Math.PI * 2);
      mapCtx.fill();
    });
  }

  const showTraffic = document.getElementById('chkTraffic').checked;
  const showLabels = document.getElementById('chkLabels').checked;
  const blockedSet = state.workspace !== 'builder'
    ? new Set(state.blockedEdges.map(p => edgePairKey(p[0], p[1])))
    : new Set();

  const bprMap = {};
  if (state.congestionSim && state.congestionSim.edge_stats) {
    state.congestionSim.edge_stats.forEach(es => {
      bprMap[edgePairKey(es.source_id, es.target_id)] = es;
    });
  }

  // Roads / Bridges / Tunnels
  if (model.edges && model.edges.length) {
    model.edges.forEach((e, idx) => {
      const pts = getEdgePolylineWorld(e, nodeMap).map(pt => worldToScreen(pt[0], pt[1]));
      if (pts.length < 2) return;
      const eKey = edgePairKey(e.source, e.target);
      const isHovered = state.hoveredEdgeKey === eKey;
      const isBlocked = e.blocked || blockedSet.has(eKey);
      const isSel = state.workspace === 'builder' && state.builder.selected?.kind === 'edge' && state.builder.selected?.index === idx;

      mapCtx.save();
      mapCtx.lineJoin = 'round';
      mapCtx.lineCap = 'round';

      let roadWidth = 2.1;
      let roadColor = pal.roadLocal;
      if (e.road_type === 'highway') { roadWidth = 4.4; roadColor = pal.roadHighway; }
      else if (e.road_type === 'bridge') { roadWidth = 4.8; roadColor = pal.roadBridge; }
      else if (e.road_type === 'tunnel') { roadWidth = 4.0; roadColor = pal.roadTunnel; mapCtx.setLineDash([5, 4]); }
      else if (e.road_type === 'arterial') { roadWidth = 3.0; roadColor = pal.roadArterial; }

      const bpr = bprMap[eKey];
      if (bpr && !isBlocked) {
        if (bpr.selfish_vc_ratio >= 1.1) { roadColor = '#ef4444'; roadWidth = Math.max(roadWidth, 5.2); }
        else if (bpr.selfish_vc_ratio >= 0.75) { roadColor = '#f59e0b'; roadWidth = Math.max(roadWidth, 4.2); }
      } else if (showTraffic && !isBlocked && (e.traffic_factor || 1) >= 1.35) {
        roadColor = pal.roadTraffic;
      }

      if (isSel) { roadWidth += 2.2; roadColor = '#f59e0b'; }
      if (isHovered && state.workspace !== 'builder' && state.tool === 'block') {
        roadWidth += 2.5;
        roadColor = isBlocked ? '#10b981' : '#f59e0b';
      }

      mapCtx.strokeStyle = roadColor;
      mapCtx.lineWidth = roadWidth;
      mapCtx.beginPath();
      mapCtx.moveTo(pts[0].x, pts[0].y);
      for (let i = 1; i < pts.length; i++) mapCtx.lineTo(pts[i].x, pts[i].y);
      mapCtx.stroke();

      if (e.one_way && state.cam.scale >= 16) {
        const segIdx = Math.floor((pts.length - 1) / 2);
        const a = pts[segIdx], b = pts[segIdx + 1];
        const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
        const ang = Math.atan2(b.y - a.y, b.x - a.x);
        mapCtx.setLineDash([]);
        mapCtx.fillStyle = isBlocked ? '#ef4444' : '#38bdf8';
        mapCtx.beginPath();
        mapCtx.moveTo(mx + Math.cos(ang) * 5.5, my + Math.sin(ang) * 5.5);
        mapCtx.lineTo(mx + Math.cos(ang + 2.45) * 4.5, my + Math.sin(ang + 2.45) * 4.5);
        mapCtx.lineTo(mx + Math.cos(ang - 2.45) * 4.5, my + Math.sin(ang - 2.45) * 4.5);
        mapCtx.closePath();
        mapCtx.fill();
      }

      if (showLabels && e.name && (e.road_type === 'bridge' || e.road_type === 'tunnel' || e.road_type === 'highway') && state.cam.scale >= 25) {
        const p0 = pts[0], p1 = pts[pts.length - 1];
        const mx = (p0.x + p1.x) / 2, my = (p0.y + p1.y) / 2;
        mapCtx.fillStyle = (e.road_type === 'bridge' || e.road_type === 'tunnel') ? pal.riverText : pal.labelSub;
        mapCtx.font = '500 8.5px "JetBrains Mono", monospace';
        mapCtx.fillText(bpr ? `${e.name} [V/C:${bpr.selfish_vc_ratio}]` : e.name, mx + 4, my - 4);
      }
      mapCtx.restore();
    });
  }

  // Builder previews
  if (state.workspace === 'builder') {
    if (state.builder.tool === 'road' && state.builder.roadStartNodeId && nodeMap[state.builder.roadStartNodeId]) {
      const sn = nodeMap[state.builder.roadStartNodeId];
      const pts = [[sn.x, sn.y], ...state.builder.roadWaypoints].map(p => worldToScreen(p[0], p[1]));
      if (state.cursorScreen) pts.push(state.cursorScreen);
      mapCtx.save();
      mapCtx.strokeStyle = '#f59e0b';
      mapCtx.lineWidth = 2.5;
      mapCtx.setLineDash([5, 4]);
      mapCtx.beginPath();
      mapCtx.moveTo(pts[0].x, pts[0].y);
      for (let i = 1; i < pts.length; i++) mapCtx.lineTo(pts[i].x, pts[i].y);
      mapCtx.stroke();
      mapCtx.restore();
    }
    if (state.builder.tool === 'river' && state.builder.riverPoints.length) {
      const pts = state.builder.riverPoints.map(p => worldToScreen(p[0], p[1]));
      if (state.cursorScreen) pts.push(state.cursorScreen);
      mapCtx.save();
      mapCtx.strokeStyle = pal.riverInner;
      mapCtx.lineWidth = (parseFloat(document.getElementById('bldRiverWidth').value) || 1.1) * state.cam.scale * 0.72;
      mapCtx.lineCap = 'round';
      mapCtx.lineJoin = 'round';
      mapCtx.beginPath();
      mapCtx.moveTo(pts[0].x, pts[0].y);
      for (let i = 1; i < pts.length; i++) mapCtx.lineTo(pts[i].x, pts[i].y);
      mapCtx.stroke();
      mapCtx.restore();
    }
    if (state.builder.dragBoxStart && state.builder.dragBoxEnd) {
      const p1 = worldToScreen(state.builder.dragBoxStart.x, state.builder.dragBoxStart.y);
      const p2 = worldToScreen(state.builder.dragBoxEnd.x, state.builder.dragBoxEnd.y);
      mapCtx.save();
      mapCtx.strokeStyle = '#38bdf8';
      mapCtx.fillStyle = 'rgba(56, 189, 248, 0.16)';
      mapCtx.setLineDash([4, 4]);
      mapCtx.lineWidth = 1.5;
      if (state.builder.tool === 'pond') {
        mapCtx.beginPath();
        mapCtx.ellipse((p1.x + p2.x) / 2, (p1.y + p2.y) / 2, Math.abs(p2.x - p1.x) / 2, Math.abs(p2.y - p1.y) / 2, 0, 0, Math.PI * 2);
        mapCtx.fill();
        mapCtx.stroke();
      } else {
        const x = Math.min(p1.x, p2.x), y = Math.min(p1.y, p2.y);
        mapCtx.fillRect(x, y, Math.abs(p2.x - p1.x), Math.abs(p2.y - p1.y));
        mapCtx.strokeRect(x, y, Math.abs(p2.x - p1.x), Math.abs(p2.y - p1.y));
      }
      mapCtx.restore();
    }
  }

  // Dispatch overlays
  const routeSegments = [];
  const vehicleSegmentGroups = [];
  if (state.workspace !== 'builder') {
    if (document.getElementById('chkMST').checked && state.mstSolution && state.mstSolution.mst_edges) {
      state.mstSolution.mst_edges.forEach(e => {
        const u = nodeMap[e.source_id], v = nodeMap[e.target_id];
        if (!u || !v) return;
        const pu = worldToScreen(u.x, u.y), pv = worldToScreen(v.x, v.y);
        mapCtx.save();
        mapCtx.strokeStyle = 'rgba(16, 185, 129, 0.55)';
        mapCtx.lineWidth = 1.4;
        mapCtx.setLineDash([4, 4]);
        mapCtx.beginPath(); mapCtx.moveTo(pu.x, pu.y); mapCtx.lineTo(pv.x, pv.y); mapCtx.stroke();
        mapCtx.restore();
      });
    }

    const useRoadGeometry = !model.allow_implicit_edges && (model.edges || []).length > 0;

    // Yen K-shortest alternative ghost paths
    if (state.alternatives && state.alternatives.length > 1) {
      state.alternatives.slice(1).forEach((alt, aIdx) => {
        const ids = alt.path_ids || [];
        const clr = aIdx === 0 ? 'rgba(168, 85, 247, 0.35)' : 'rgba(20, 184, 166, 0.32)';
        for (let i = 0; i < ids.length - 1; i++) {
          if (useRoadGeometry) drawRoadRouteLeg(mapCtx, getOrientedLegPoints(ids[i], ids[i + 1], nodeMap), clr, 2.2, false, true);
        }
      });
    }

    if (state.hoveredSolution && state.hoveredSolution !== state.activeSolution && state.hoveredSolution.path_ids.length > 1) {
      const hIds = state.hoveredSolution.path_ids;
      for (let i = 0; i < hIds.length - 1; i++) {
        if (useRoadGeometry) {
          drawRoadRouteLeg(mapCtx, getOrientedLegPoints(hIds[i], hIds[i + 1], nodeMap), 'rgba(99, 102, 241, 0.45)', 2.4, false, true);
        } else {
          const u = nodeMap[hIds[i]], v = nodeMap[hIds[i + 1]];
          if (u && v) {
            const pu = worldToScreen(u.x, u.y), pv = worldToScreen(v.x, v.y);
            drawArrowCurve(mapCtx, pu.x, pu.y, pv.x, pv.y, 'rgba(99, 102, 241, 0.45)', 1.5, false, true);
          }
        }
      }
    }

    const vColors = VEHICLE_COLORS;
    if (state.obstacleDiff && state.obstacleDiff.prevSolution && state.obstacleDiff.prevSolution.path_ids.length > 1) {
      const pIds = state.obstacleDiff.prevSolution.path_ids;
      for (let i = 0; i < pIds.length - 1; i++) {
        if (useRoadGeometry) {
          drawRoadRouteLeg(mapCtx, getOrientedLegPoints(pIds[i], pIds[i + 1], nodeMap), 'rgba(245, 158, 11, 0.55)', 2.4, false, true);
        } else {
          const u = nodeMap[pIds[i]], v = nodeMap[pIds[i + 1]];
          if (u && v) {
            const pu = worldToScreen(u.x, u.y), pv = worldToScreen(v.x, v.y);
            drawArrowCurve(mapCtx, pu.x, pu.y, pv.x, pv.y, 'rgba(245, 158, 11, 0.55)', 1.7, false, true);
          }
        }
      }
    }

    if (state.activeSolution && state.activeSolution.vehicle_routes && state.activeSolution.vehicle_routes.length > 1) {
      state.activeSolution.vehicle_routes.forEach((vr, vIdx) => {
        const vColor = vColors[vIdx % vColors.length];
        const vIds = vr.path_ids || [];
        const vSegs = [];
        for (let i = 0; i < vIds.length - 1; i++) {
          if (useRoadGeometry) {
            const seg = drawRoadRouteLeg(mapCtx, getOrientedLegPoints(vIds[i], vIds[i + 1], nodeMap), vColor, 3.6, true, false);
            if (seg) { vSegs.push(seg); routeSegments.push(seg); }
          } else {
            const u = nodeMap[vIds[i]], v = nodeMap[vIds[i + 1]];
            if (u && v) {
              const pu = worldToScreen(u.x, u.y), pv = worldToScreen(v.x, v.y);
              const seg = drawArrowCurve(mapCtx, pu.x, pu.y, pv.x, pv.y, vColor, 2.4, true, false);
              vSegs.push(seg); routeSegments.push(seg);
            }
          }
        }
        if (vSegs.length) vehicleSegmentGroups.push({ color: vColor, id: vr.vehicle_id, segs: vSegs });
      });
    } else if (state.activeSolution && state.activeSolution.path_ids.length > 1) {
      const ids = state.activeSolution.path_ids;
      for (let i = 0; i < ids.length - 1; i++) {
        if (useRoadGeometry) {
          const seg = drawRoadRouteLeg(mapCtx, getOrientedLegPoints(ids[i], ids[i + 1], nodeMap), pal.routeColor, 3.8, true, false);
          if (seg) routeSegments.push(seg);
        } else {
          const u = nodeMap[ids[i]], v = nodeMap[ids[i + 1]];
          if (u && v) {
            const pu = worldToScreen(u.x, u.y), pv = worldToScreen(v.x, v.y);
            routeSegments.push(drawArrowCurve(mapCtx, pu.x, pu.y, pv.x, pv.y, pal.routeColor, 2.4, true, false));
          }
        }
      }
    }

    // Obstacles
    state.blockedEdges.forEach(pair => {
      const edge = findScenarioEdge(pair[0], pair[1], model);
      const pts = edge
        ? getEdgePolylineWorld(edge, nodeMap).map(pt => worldToScreen(pt[0], pt[1]))
        : (() => {
            const u = nodeMap[pair[0]], v = nodeMap[pair[1]];
            return u && v ? [worldToScreen(u.x, u.y), worldToScreen(v.x, v.y)] : [];
          })();
      if (pts.length < 2) return;

      mapCtx.save();
      mapCtx.strokeStyle = '#ef4444';
      mapCtx.lineWidth = 3.0;
      mapCtx.setLineDash([5, 5]);
      mapCtx.beginPath();
      mapCtx.moveTo(pts[0].x, pts[0].y);
      for (let i = 1; i < pts.length; i++) mapCtx.lineTo(pts[i].x, pts[i].y);
      mapCtx.stroke();
      mapCtx.restore();

      const midIdx = Math.floor((pts.length - 1) / 2);
      const mx = (pts[midIdx].x + pts[midIdx + 1].x) / 2;
      const my = (pts[midIdx].y + pts[midIdx + 1].y) / 2;
      drawObstacleMarker(mapCtx, mx, my, edge?.obstacle_type || 'Blocked');
    });

    if (state.tool === 'block' && state.blockPendingNodeId && state.cursorScreen && nodeMap[state.blockPendingNodeId]) {
      const pn = worldToScreen(nodeMap[state.blockPendingNodeId].x, nodeMap[state.blockPendingNodeId].y);
      mapCtx.save();
      mapCtx.strokeStyle = '#f59e0b';
      mapCtx.lineWidth = 1.8;
      mapCtx.setLineDash([4, 4]);
      mapCtx.beginPath(); mapCtx.moveTo(pn.x, pn.y); mapCtx.lineTo(state.cursorScreen.x, state.cursorScreen.y); mapCtx.stroke();
      mapCtx.restore();
    }

    // Dynamic Simulation Vehicle Pin
    if (state.dynamicSim && state.dynamicSim.frames && state.dynamicSim.frames.length) {
      const fr = state.dynamicSim.frames[Math.min(state.dynamicFrameIdx, state.dynamicSim.frames.length - 1)];
      if (fr) {
        const sp = worldToScreen(fr.x, fr.y);
        mapCtx.save();
        mapCtx.beginPath();
        mapCtx.arc(sp.x, sp.y, fr.replan_triggered ? 15 : 11, 0, Math.PI * 2);
        mapCtx.fillStyle = fr.replan_triggered ? 'rgba(245, 158, 11, 0.35)' : 'rgba(56, 189, 248, 0.30)';
        mapCtx.fill();
        mapCtx.beginPath();
        mapCtx.arc(sp.x, sp.y, 6, 0, Math.PI * 2);
        mapCtx.fillStyle = fr.replan_triggered ? '#f59e0b' : '#38bdf8';
        mapCtx.fill();
        mapCtx.strokeStyle = '#ffffff';
        mapCtx.lineWidth = 2;
        mapCtx.stroke();
        mapCtx.restore();
      }
    }

    // Coverage New Recommended Ambulance Station Markers
    if (state.coverageAnalysis && state.coverageAnalysis.recommended_stations) {
      state.coverageAnalysis.recommended_stations.forEach((st, idx) => {
        const sp = worldToScreen(st.x, st.y);
        mapCtx.save();
        mapCtx.strokeStyle = '#10b981';
        mapCtx.lineWidth = 2;
        mapCtx.beginPath();
        mapCtx.arc(sp.x, sp.y, 13, 0, Math.PI * 2);
        mapCtx.stroke();
        mapCtx.fillStyle = '#10b981';
        mapCtx.font = '700 9px "JetBrains Mono", monospace';
        mapCtx.fillText(`+EMS${idx + 1}`, sp.x + 12, sp.y - 8);
        mapCtx.restore();
      });
    }
  }

  // Nodes
  const pulsePhase = (ts % 2400) / 2400;
  const originId = state.workspace === 'builder' ? model.origin_id : document.getElementById('originSelect').value;
  const destId = state.workspace === 'builder' ? model.destination_id : document.getElementById('destSelect').value;
  const showDest = state.workspace === 'builder' || state.mode === 'point_to_point';

  model.nodes.forEach(n => {
    const p = worldToScreen(n.x, n.y);
    const isOrigin = n.id === originId;
    const isDest = showDest && n.id === destId;
    const isPending = n.id === state.blockPendingNodeId || n.id === state.builder.roadStartNodeId;
    const isSel = state.workspace === 'builder' && state.builder.selected?.kind === 'node' && state.builder.selected?.id === n.id;

    let fill = '#3b82f6';
    if (n.node_type === 'critical') fill = '#ef4444';
    else if (n.node_type === 'priority') fill = '#f59e0b';
    else if (n.node_type === 'hub') fill = '#60a5fa';
    if (isOrigin) fill = '#10b981';
    if (isDest) fill = '#a855f7';

    if (isOrigin) {
      mapCtx.beginPath();
      mapCtx.arc(p.x, p.y, 7 + pulsePhase * 12, 0, Math.PI * 2);
      mapCtx.fillStyle = `rgba(16, 185, 129, ${0.28 * (1 - pulsePhase)})`;
      mapCtx.fill();
    }
    if (isDest) {
      mapCtx.beginPath();
      mapCtx.arc(p.x, p.y, 12, 0, Math.PI * 2);
      mapCtx.fillStyle = 'rgba(168, 85, 247, 0.18)';
      mapCtx.fill();
    }

    mapCtx.beginPath();
    mapCtx.arc(p.x, p.y, isOrigin || isDest ? 6.8 : 5.0, 0, Math.PI * 2);
    mapCtx.fillStyle = fill;
    mapCtx.fill();
    mapCtx.lineWidth = isSel ? 2.5 : 1.8;
    mapCtx.strokeStyle = isPending || isSel ? '#f59e0b' : pal.nodeStroke;
    mapCtx.stroke();

    if (n.id === state.hoveredNodeId) {
      mapCtx.beginPath();
      mapCtx.arc(p.x, p.y, 10, 0, Math.PI * 2);
      mapCtx.strokeStyle = pal.labelMain;
      mapCtx.lineWidth = 1.2;
      mapCtx.stroke();
    }

    if (showLabels) {
      mapCtx.fillStyle = isOrigin || isDest ? pal.labelMain : pal.labelSub;
      mapCtx.font = isOrigin || isDest ? '600 10.5px "JetBrains Mono", monospace' : '500 9.5px "JetBrains Mono", monospace';
      mapCtx.fillText(n.name, p.x + 9, p.y + 3);
    }
  });

  // Playback markers
  const pbEl = document.getElementById('hudPlayback');
  const pbSep = document.getElementById('hudPlaybackSep');
  if (state.workspace !== 'builder' && state.animating && vehicleSegmentGroups.length > 1) {
    const totalMaxLegs = Math.max(1, routeSegments.length);
    const norm = state.animProgress / totalMaxLegs;
    vehicleSegmentGroups.forEach(vg => {
      const vProg = Math.min(vg.segs.length - 1e-4, norm * vg.segs.length);
      const legIdx = Math.min(vg.segs.length - 1, Math.floor(vProg));
      const pos = sampleSegment(vg.segs[legIdx], vProg - legIdx);
      mapCtx.beginPath(); mapCtx.arc(pos.x, pos.y, 11, 0, Math.PI * 2); mapCtx.fillStyle = `${vg.color}40`; mapCtx.fill();
      mapCtx.beginPath(); mapCtx.arc(pos.x, pos.y, 5.5, 0, Math.PI * 2); mapCtx.fillStyle = vg.color; mapCtx.fill();
      mapCtx.strokeStyle = '#ffffff'; mapCtx.lineWidth = 1.5; mapCtx.stroke();
    });
    pbEl.classList.remove('hidden'); pbSep.classList.remove('hidden');
    pbEl.textContent = `FLEET PLAYBACK · ${vehicleSegmentGroups.length} VEHICLES ACTIVE`;
  } else if (state.workspace !== 'builder' && state.animating && routeSegments.length) {
    const legIdx = Math.min(routeSegments.length - 1, Math.floor(state.animProgress));
    const t = state.animProgress - legIdx;
    const pos = sampleSegment(routeSegments[legIdx], t);

    mapCtx.beginPath(); mapCtx.arc(pos.x, pos.y, 12, 0, Math.PI * 2); mapCtx.fillStyle = 'rgba(16, 185, 129, 0.25)'; mapCtx.fill();
    mapCtx.beginPath(); mapCtx.arc(pos.x, pos.y, 5.5, 0, Math.PI * 2); mapCtx.fillStyle = '#10b981'; mapCtx.fill();
    mapCtx.strokeStyle = '#ffffff'; mapCtx.lineWidth = 1.5; mapCtx.stroke();

    const ids = state.activeSolution.path_ids;
    const edge = findScenarioEdge(ids[legIdx], ids[legIdx + 1], model);
    const legLabel = edge && edge.name ? edge.name : `${nodeMap[ids[legIdx]]?.name} → ${nodeMap[ids[legIdx + 1]]?.name}`;
    pbEl.classList.remove('hidden'); pbSep.classList.remove('hidden');
    pbEl.textContent = `LEG ${legIdx + 1}/${routeSegments.length} · ${legLabel}`;
  } else {
    pbEl.classList.add('hidden'); pbSep.classList.add('hidden');
  }
}

export function renderLoop(ts) {
  const dt = state.lastFrameTs ? (ts - state.lastFrameTs) / 1000 : 0.016;
  state.lastFrameTs = ts;

  if (state.workspace !== 'builder' && state.animating && state.activeSolution && state.activeSolution.path_ids.length > 1) {
    const legs = state.activeSolution.path_ids.length - 1;
    state.animProgress += dt * state.animSpeed * Math.max(1, legs * 0.28);
    if (state.animProgress >= legs) state.animProgress = 0;
  }

  drawMap(ts);
  requestAnimationFrame(renderLoop);
}
