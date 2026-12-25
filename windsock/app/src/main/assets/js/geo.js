// Distances and directions on the ground. Points are [lat, lon]; distances are in metres.
const R = 6371008.8, rad = Math.PI / 180;

export function distance(a, b) {
  const dLat = (b[0] - a[0]) * rad, dLon = (b[1] - a[1]) * rad;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a[0] * rad) * Math.cos(b[0] * rad) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

export function bearing(a, b) {
  const dLon = (b[1] - a[1]) * rad;
  const y = Math.sin(dLon) * Math.cos(b[0] * rad);
  const x = Math.cos(a[0] * rad) * Math.sin(b[0] * rad) - Math.sin(a[0] * rad) * Math.cos(b[0] * rad) * Math.cos(dLon);
  return (Math.atan2(y, x) / rad + 360) % 360;
}

const POINTS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];
export const compass = deg => POINTS[Math.round(((deg % 360) + 360) % 360 / 22.5) % 16];

const SIDES = ["ahead of you", "ahead, to your right", "your right", "behind, to your right", "behind you", "behind, to your left", "your left", "ahead, to your left"];
/** A direction in words, for someone who faces `heading`. */
export const side = (deg, heading) => SIDES[Math.round((((deg - heading) % 360) + 360) % 360 / 45) % 8];

// Metres east and north of p: flat, which is accurate enough within a few tens of kilometres.
const local = (p, q) => [(q[1] - p[1]) * rad * R * Math.cos(p[0] * rad), (q[0] - p[0]) * rad * R];

/** Nearest place on a line of points; returns { d, at }. Null points (clipped by the server) break the line. */
export function nearestOnLine(p, line) {
  let best = { d: Infinity, at: null };
  const keep = (x, y) => {
    const d = Math.hypot(x, y);
    if (d < best.d) best = { d, at: [p[0] + y / (rad * R), p[1] + x / (rad * R * Math.cos(p[0] * rad))] };
  };
  let last = null;
  for (const q of line) {
    if (!q) { last = null; continue; }
    const b = local(p, q);
    if (last) {
      const [ax, ay] = last, dx = b[0] - ax, dy = b[1] - ay, len = dx * dx + dy * dy;
      const t = len ? Math.max(0, Math.min(1, -(ax * dx + ay * dy) / len)) : 0;
      keep(ax + t * dx, ay + t * dy);
    } else keep(b[0], b[1]);
    last = b;
  }
  return best;
}

export function inRing(p, ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [ay, ax] = ring[i], [by, bx] = ring[j];
    if ((ay > p[0]) !== (by > p[0]) && p[1] < (bx - ax) * (p[0] - ay) / (by - ay) + ax) inside = !inside;
  }
  return inside;
}
