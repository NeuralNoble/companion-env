// An illustrated city map (no tiles, no third-party data): South/Central Delhi drawn from the simulated place book's
// coordinates (1 unit ≈ 1 km, x east, y north). Shows pickup/drop pins, the route, nearby cars and the assigned car.
import React, { useLayoutEffect, useRef, useState } from "react";

export type Pt = { x: number; y: number };
type Car = Pt & { h?: number };
type Area = { name: string; x: number; y: number };
export type MapData = { areas: Area[]; pois: Area[]; cars: Car[] };

type Props = {
  data?: MapData | null;
  pickup?: (Pt & { title?: string; note?: string }) | null;
  drop?: (Pt & { title?: string; note?: string }) | null;
  car?: Car | null; // the assigned driver
  carFrom?: Pt | null; // where the assigned driver started (draws their approach)
  progress?: { leg: string; f: number } | null;
  searching?: boolean;
  showCars?: boolean;
  label?: string;
  className?: string;
  padBottom?: number; // fraction of the height covered by a bottom sheet
  padLeft?: number;
  center?: Pt;
};

const S = 100; // world unit -> svg unit
const X = (x: number) => x * S;
const Y = (y: number) => -y * S;

// a few landmarks of the real geography, in world units
const PARKS: { d: string; name?: string; at?: Pt }[] = [
  { d: "M-260 20 C-300 -40 -230 -110 -150 -90 C-90 -70 -110 20 -170 50 C-210 70 -240 60 -260 20Z", name: "Deer Park", at: { x: -1.9, y: -0.2 } },
  { d: "M170 -680 L290 -700 L300 -600 L180 -585Z", name: "Lodhi Garden", at: { x: 2.35, y: 6.45 } },
  { d: "M-430 300 C-520 250 -500 380 -420 420 C-330 460 -300 360 -340 320Z", name: "Sanjay Van", at: { x: -3.9, y: -3.6 } },
  { d: "M150 160 C230 120 360 170 380 250 C390 330 280 360 210 320 C160 290 120 220 150 160Z", name: "Jahanpanah Forest", at: { x: 2.7, y: -2.4 } },
  { d: "M-280 -820 C-200 -860 -110 -840 -100 -780 C-90 -720 -190 -700 -250 -720 C-300 -740 -320 -790 -280 -820Z", name: "Nehru Park", at: { x: -2, y: 7.8 } },
  { d: "M-1000 450 C-1100 380 -1050 600 -950 640 C-850 680 -820 560 -880 500Z", name: "Aravalli Park", at: { x: -9.4, y: -5.3 } },
  { d: "M-180 600 C-110 560 -20 590 -20 660 C-30 730 -140 740 -190 700Z" },
  { d: "M480 -260 C540 -300 620 -270 620 -210 C610 -160 530 -150 490 -180Z" },
];
// [casing, fill, width, path]
const ROADS: [string, string, number, string][] = [
  // Outer Ring Road (south) and Ring Road
  ["#f1c76a", "#fde9b0", 30, "M-1700 -150 C-900 -140 -500 -130 -100 -150 C300 -170 600 -60 900 120"],
  ["#d6dade", "#ffffff", 26, "M-650 -150 C-650 -500 -380 -900 50 -950 C450 -990 760 -760 820 -420 C860 -120 760 80 520 150 C240 230 -100 220 -380 160 C-560 120 -650 0 -650 -150Z"],
  // Aurobindo Marg (north-south through Green Park and Hauz Khas)
  ["#d6dade", "#ffffff", 24, "M150 -1000 C110 -700 60 -400 30 -100 C10 120 0 300 20 560 C30 700 40 900 60 1100"],
  // NH48 to the airport and Gurugram
  ["#f1c76a", "#fde9b0", 34, "M-300 -400 C-500 -250 -800 -120 -1050 -40 C-1250 40 -1400 400 -1500 900"],
  // Mehrauli-Gurugram Road
  ["#d6dade", "#ffffff", 24, "M20 560 C-300 640 -700 760 -1000 820 C-1200 860 -1350 880 -1500 900"],
  // Lala Lajpat Rai Marg / Lodhi Road
  ["#d6dade", "#ffffff", 22, "M-200 -650 C100 -640 400 -560 700 -440 C850 -380 950 -300 1050 -220"],
  // Press Enclave Marg / Saket
  ["#d6dade", "#ffffff", 20, "M-500 420 C-200 430 100 440 400 380 C600 340 750 260 900 200"],
  // Nelson Mandela Marg
  ["#d6dade", "#ffffff", 20, "M-650 -150 C-700 50 -720 250 -700 450"],
  // Mathura Road
  ["#f1c76a", "#fde9b0", 26, "M200 -1000 C350 -700 500 -350 650 -50 C750 150 820 400 900 800"],
];
const RIVER = "M900 -1500 C980 -1100 960 -800 1010 -500 C1060 -200 1000 100 1080 400 C1140 650 1100 900 1180 1300";
const METRO: [string, string][] = [
  ["#f2c200", "M120 -1100 C90 -800 60 -500 40 -150 C25 150 20 400 30 700"],
  ["#c2187f", "M-1100 -100 C-700 -20 -300 0 0 -10 C300 -20 600 40 900 -100"],
];

function routePoints(a: Pt, b: Pt): Pt[] {
  const my = a.y + (b.y - a.y) * 0.55;
  const bend = a.x + (b.x - a.x) * 0.12;
  return [a, { x: bend, y: a.y + (my - a.y) * 0.25 }, { x: bend, y: my }, { x: b.x, y: my }, b];
}

function along(pts: Pt[], f: number): Car {
  const segs = pts.slice(1).map((p, i) => Math.hypot(p.x - pts[i].x, p.y - pts[i].y));
  const total = segs.reduce((s, x) => s + x, 0) || 1;
  let d = Math.min(1, Math.max(0, f)) * total;
  for (let i = 0; i < segs.length; i++) {
    if (d <= segs[i] || i === segs.length - 1) {
      const t = segs[i] ? d / segs[i] : 0;
      const p0 = pts[i], p1 = pts[i + 1];
      const h = (Math.atan2(-(p1.y - p0.y), p1.x - p0.x) * 180) / Math.PI + 90;
      return { x: p0.x + (p1.x - p0.x) * t, y: p0.y + (p1.y - p0.y) * t, h };
    }
    d -= segs[i];
  }
  return { ...pts[pts.length - 1], h: 0 };
}

function path(pts: Pt[], r = 0.35) {
  // a polyline with rounded corners, like a route along streets
  let d = `M${X(pts[0].x).toFixed(1)} ${Y(pts[0].y).toFixed(1)}`;
  for (let i = 1; i < pts.length; i++) {
    const p = pts[i];
    if (i === pts.length - 1) {
      d += ` L${X(p.x).toFixed(1)} ${Y(p.y).toFixed(1)}`;
      break;
    }
    const a = pts[i - 1], b = pts[i + 1];
    const l1 = Math.hypot(p.x - a.x, p.y - a.y), l2 = Math.hypot(b.x - p.x, b.y - p.y);
    const k = Math.min(r, l1 / 2, l2 / 2);
    const p1 = { x: p.x - ((p.x - a.x) / (l1 || 1)) * k, y: p.y - ((p.y - a.y) / (l1 || 1)) * k };
    const p2 = { x: p.x + ((b.x - p.x) / (l2 || 1)) * k, y: p.y + ((b.y - p.y) / (l2 || 1)) * k };
    d += ` L${X(p1.x).toFixed(1)} ${Y(p1.y).toFixed(1)} Q${X(p.x).toFixed(1)} ${Y(p.y).toFixed(1)} ${X(p2.x).toFixed(1)} ${Y(p2.y).toFixed(1)}`;
  }
  return d;
}

function CarIcon({ c, size, dark = false }: { c: Car; size: number; dark?: boolean }) {
  const k = size / 26;
  return (
    <g transform={`translate(${X(c.x)} ${Y(c.y)}) rotate(${c.h || 0}) scale(${k})`}>
      <rect x="-8" y="-13" width="16" height="26" rx="5" fill={dark ? "#000" : "#3a3f45"} stroke="#fff" strokeWidth="1.6" />
      <rect x="-6" y="-8" width="12" height="6" rx="1.5" fill="#b9d3ea" />
      <rect x="-6" y="5" width="12" height="4" rx="1.5" fill="#9bb7cf" />
    </g>
  );
}

export function RideMap({ data, pickup, drop, car, carFrom, progress, searching, showCars = true, label, className = "", padBottom = 0, padLeft = 0, center }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 400, h: 400 });
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const on = () => setSize({ w: el.clientWidth || 400, h: el.clientHeight || 400 });
    on();
    const ro = new ResizeObserver(on);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const route = pickup && drop ? routePoints(pickup, drop) : null;
  let carPt: Car | null = null;
  let approach: Pt[] | null = null;
  if (car && pickup && progress) {
    if (progress.leg === "trip" && route) carPt = along(route, progress.f);
    else {
      approach = carFrom ? [carFrom, { x: carFrom.x, y: pickup.y }, pickup] : null;
      carPt = approach ? along(approach, progress.f) : { ...pickup, h: 0 };
    }
  } else if (car) carPt = car;

  // the view: fit the interesting points inside the visible part (pixel margins leave room for the pin labels)
  const pts: Pt[] = [pickup, drop, carPt, approach && progress && progress.f < 1 ? approach[0] : null].filter(Boolean) as Pt[];
  if (!pts.length) pts.push(center || { x: 0, y: 0 });
  const minX = Math.min(...pts.map((p) => p.x)), maxX = Math.max(...pts.map((p) => p.x));
  const minY = Math.min(...pts.map((p) => p.y)), maxY = Math.max(...pts.map((p) => p.y));
  const visW = size.w * (1 - padLeft), visH = size.h * (1 - padBottom);
  const mx = Math.min(105, visW * 0.27), my = Math.min(60, visH * 0.15);
  const upp = Math.max((maxX - minX) / Math.max(40, visW - 2 * mx), (maxY - minY) / Math.max(40, visH - 2 * my), 6 / Math.max(80, Math.min(visW, visH)));
  const w = visW * upp, h = visH * upp;
  const cx = (minX + maxX) / 2, cy = (minY + maxY) / 2;
  // extend the view under the sheet / side panel so the points sit in the visible part
  const fullW = size.w * upp, fullH = size.h * upp;
  const vb = { x: X(cx - w / 2) - (fullW - w) * S, y: Y(cy + h / 2), w: fullW * S, h: fullH * S };
  const px = vb.w / size.w; // one screen pixel in svg units
  const fs = 15 * px;
  const inView = (p: Pt) => X(p.x) > vb.x && X(p.x) < vb.x + vb.w && Y(p.y) > vb.y && Y(p.y) < vb.y + vb.h;

  // labels: pins first, then areas, parks and places, skipping any that would overlap one already placed
  type Box = [number, number, number, number];
  const placed: Box[] = [];
  const free = (b: Box) => !placed.some((o) => b[0] < o[2] && b[2] > o[0] && b[1] < o[3] && b[3] > o[1]);
  const take = (b: Box) => (free(b) ? (placed.push(b), true) : false);
  const pinBox = (p: Pt & { title?: string; note?: string }, above: boolean): Box | null => {
    if (!p.title) return null;
    const text = p.title.length > 26 ? p.title.slice(0, 25) + "…" : p.title;
    const tw = (text.length * 7.6 + (p.note ? p.note.length * 6.8 + 16 : 0) + 22) * px, th = 30 * px;
    const bx = X(p.x) - tw / 2, by = Y(p.y) + (above ? -th - 16 * px : 14 * px);
    return [bx, by, bx + tw, by + th];
  };
  const pickAbove = pickup ? !drop || pickup.y >= drop.y : true;
  const dropAbove = drop && pickup ? drop.y > pickup.y : true;
  for (const [p, above] of [[pickup, pickAbove], [drop, dropAbove]] as const) {
    if (!p) continue;
    placed.push([X(p.x) - 12 * px, Y(p.y) - 12 * px, X(p.x) + 12 * px, Y(p.y) + 12 * px]);
    const b = pinBox(p, above);
    if (b) placed.push(b);
  }
  // keep labels off the route line, the driver's approach, the car and the place dots
  const reserveLine = (line: Pt[], half: number) => {
    for (let i = 1; i < line.length; i++) {
      const ax = X(line[i - 1].x), ay = Y(line[i - 1].y), bx = X(line[i].x), by = Y(line[i].y);
      const n = Math.max(1, Math.ceil(Math.hypot(bx - ax, by - ay) / (8 * px)));
      for (let k = 0; k <= n; k++) {
        const x = ax + ((bx - ax) * k) / n, y = ay + ((by - ay) * k) / n;
        placed.push([x - half * px, y - half * px, x + half * px, y + half * px]);
      }
    }
  };
  if (route) reserveLine(route, 7);
  if (approach && progress && progress.f < 1) reserveLine(approach, 6);
  if (carPt) placed.push([X(carPt.x) - 18 * px, Y(carPt.y) - 18 * px, X(carPt.x) + 18 * px, Y(carPt.y) + 18 * px]);
  for (const p of (data?.pois || []).filter(inView)) placed.push([X(p.x) - 5 * px, Y(p.y) - 5 * px, X(p.x) + 5 * px, Y(p.y) + 5 * px]);
  if (showCars && !car) for (const c of (data?.cars || []).filter(inView)) placed.push([X(c.x) - 13 * px, Y(c.y) - 13 * px, X(c.x) + 13 * px, Y(c.y) + 13 * px]);
  const taken = new Set([pickup?.title, drop?.title].filter(Boolean));
  const areaLabels = (data?.areas || []).filter(inView).filter((a) => {
    const t = a.name.toUpperCase();
    const wd = t.length * fs * 0.78 * 0.92;
    return take([X(a.x) - wd / 2, Y(a.y) - fs * 0.8, X(a.x) + wd / 2, Y(a.y) + fs * 0.3]);
  });
  const parkLabels = PARKS.filter((p) => p.name && p.at && inView(p.at)).filter((p) => {
    const wd = p.name!.length * fs * 0.62 * 0.55;
    return take([X(p.at!.x) - wd, Y(p.at!.y) - fs * 0.7, X(p.at!.x) + wd, Y(p.at!.y) + fs * 0.25]);
  });
  const poiLabels = (data?.pois || []).filter(inView).map((p) => {
    const wd = p.name.length * fs * 0.42 + 10 * px;
    // the text starts right of the dot (whose own box is already reserved)
    const show = !taken.has(p.name) && take([X(p.x) + 6 * px, Y(p.y) - fs * 0.6, X(p.x) + 8 * px + wd, Y(p.y) + fs * 0.4]);
    return { ...p, show };
  });
  const bubble = (p: Pt & { title?: string; note?: string }, dark: boolean, above = true) => {
    const b = pinBox(p, above);
    if (!b || !p.title) return null;
    const text = p.title.length > 26 ? p.title.slice(0, 25) + "…" : p.title;
    const [bx, by] = b;
    const tw = b[2] - b[0], th = b[3] - b[1];
    return (
      <g>
        <rect x={bx} y={by} width={tw} height={th} rx={6 * px} fill={dark ? "#000" : "#fff"} stroke={dark ? "none" : "#d9d9d9"} strokeWidth={px} />
        <text x={bx + 11 * px} y={by + 20 * px} fontSize={13.5 * px} fontWeight={600} fill={dark ? "#fff" : "#000"}>
          {text}
          {p.note && (
            <tspan dx={8 * px} fill={dark ? "#bdbdbd" : "#5e5e5e"} fontWeight={500} fontSize={12.5 * px}>
              {p.note}
            </tspan>
          )}
        </text>
      </g>
    );
  };

  return (
    <div ref={box} className={`rmap ${className}`} role={label ? "img" : undefined} aria-label={label} aria-hidden={label ? undefined : true}>
      <svg viewBox={`${vb.x} ${vb.y} ${vb.w} ${vb.h}`} preserveAspectRatio="xMidYMid slice" aria-hidden="true">
        <defs>
          <pattern id="blocks" width="62" height="62" patternUnits="userSpaceOnUse" patternTransform="rotate(9)">
            <rect x="4" y="4" width="27" height="22" rx="2" fill="#e7e9ec" />
            <rect x="35" y="4" width="23" height="22" rx="2" fill="#e9ebee" />
            <rect x="4" y="30" width="15" height="28" rx="2" fill="#e9ebee" />
            <rect x="23" y="30" width="35" height="28" rx="2" fill="#e5e8eb" />
          </pattern>
          <radialGradient id="pulse">
            <stop offset="0" stopColor="#000" stopOpacity=".18" />
            <stop offset="1" stopColor="#000" stopOpacity="0" />
          </radialGradient>
        </defs>
        <rect x={vb.x} y={vb.y} width={vb.w} height={vb.h} fill="#f8f8f9" />
        <rect x={vb.x} y={vb.y} width={vb.w} height={vb.h} fill="url(#blocks)" />
        {PARKS.map((p, i) => (
          <path key={i} d={p.d} fill="#cfe9d3" />
        ))}
        <path d={RIVER} fill="none" stroke="#aacdf0" strokeWidth={120} strokeLinecap="round" />
        {ROADS.map(([casing, fill, wd, d], i) => (
          <g key={i}>
            <path d={d} fill="none" stroke={casing} strokeWidth={Math.max(wd, 7 * px) + 4} strokeLinecap="round" />
            <path d={d} fill="none" stroke={fill} strokeWidth={Math.max(wd, 7 * px)} strokeLinecap="round" />
          </g>
        ))}
        {METRO.map(([c, d], i) => (
          <path key={i} d={d} fill="none" stroke={c} strokeWidth={Math.max(5, 2.2 * px)} strokeDasharray={`${14 * px} ${8 * px}`} opacity={0.55} />
        ))}
        {parkLabels.map((p) => (
          <text key={p.name} x={X(p.at!.x)} y={Y(p.at!.y)} fontSize={fs * 0.82} fill="#3c8a4d" textAnchor="middle" fontWeight={500}>
            {p.name}
          </text>
        ))}
        {areaLabels.map((a) => (
          <text key={a.name} x={X(a.x)} y={Y(a.y)} fontSize={fs * 0.78} fill="#6f757c" textAnchor="middle" fontWeight={700} letterSpacing={fs * 0.1}>
            {a.name.toUpperCase()}
          </text>
        ))}
        {poiLabels.filter((p) => !taken.has(p.name)).map((p) => (
          <g key={p.name}>
            <circle cx={X(p.x)} cy={Y(p.y)} r={4 * px} fill="#8a9099" stroke="#fff" strokeWidth={1.5 * px} />
            {p.show && (
              <text x={X(p.x) + 8 * px} y={Y(p.y) + 4 * px} fontSize={fs * 0.72} fill="#5d636b">
                {p.name}
              </text>
            )}
          </g>
        ))}
        {showCars && !car && data?.cars.filter(inView).map((c, i) => <CarIcon key={i} c={c} size={22 * px} />)}
        {route && (
          <>
            <path d={path(route)} fill="none" stroke="#fff" strokeWidth={9 * px} strokeLinejoin="round" strokeLinecap="round" />
            <path d={path(route)} fill="none" stroke="#000" strokeWidth={4.5 * px} strokeLinejoin="round" strokeLinecap="round" />
          </>
        )}
        {approach && progress && progress.f < 1 && (
          <path d={path(approach)} fill="none" stroke="#000" strokeWidth={3 * px} strokeDasharray={`${6 * px} ${6 * px}`} strokeLinejoin="round" opacity={0.6} />
        )}
        {searching && pickup && (
          <g className="rmap-pulse">
            <circle cx={X(pickup.x)} cy={Y(pickup.y)} r={150 * px} fill="url(#pulse)" />
            <circle cx={X(pickup.x)} cy={Y(pickup.y)} r={70 * px} fill="none" stroke="#000" strokeOpacity={0.15} strokeWidth={2 * px} />
          </g>
        )}
        {pickup && (
          <g>
            <circle cx={X(pickup.x)} cy={Y(pickup.y)} r={9 * px} fill="#000" />
            <circle cx={X(pickup.x)} cy={Y(pickup.y)} r={3.6 * px} fill="#fff" />
          </g>
        )}
        {drop && (
          <g>
            <rect x={X(drop.x) - 9 * px} y={Y(drop.y) - 9 * px} width={18 * px} height={18 * px} fill="#000" />
            <rect x={X(drop.x) - 3.4 * px} y={Y(drop.y) - 3.4 * px} width={6.8 * px} height={6.8 * px} fill="#fff" />
          </g>
        )}
        {carPt && <CarIcon c={carPt} size={30 * px} dark />}
        {pickup && bubble(pickup, true, pickAbove)}
        {drop && bubble(drop, false, dropAbove)}
      </svg>
    </div>
  );
}
