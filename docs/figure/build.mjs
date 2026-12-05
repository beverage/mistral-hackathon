// The battery figure: one real held-back day of German day-ahead prices as 96 columns on a bench, the forecast
// band over them, and a 10 MWh battery cabinet that charges and sells in the windows the forecast picked.
//
//   node docs/figure/build.mjs        # writes docs/figure/battery-day.html
//
// The kit is the anatomy skill's (~/.claude/skills/anatomy, or ANATOMY_KIT). The day is docs/figure/day.json,
// exported from ClickHouse with hack.battery and hack.price_forecast (see that file's day and action).
import { readFileSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const KIT = process.env.ANATOMY_KIT ?? join(homedir(), ".claude", "skills", "anatomy");
const k = await import(pathToFileURL(join(KIT, "kit", "iso-kit.mjs")).href);
const { kitScript } = await import(pathToFileURL(join(KIT, "scripts", "inline-kit.mjs")).href);

const HERE = dirname(fileURLToPath(import.meta.url));
const day = JSON.parse(readFileSync(join(HERE, "day.json"), "utf8"));
const B = day.battery;
const N = day.prices.length; // 96 quarter-hours, Berlin time
const QH_MWH = B.power_mw / 4; // energy moved in one quarter-hour
const slot = (hhmm) => { const [h, m] = hhmm.split(":").map(Number); return h * 4 + m / 15; };
const WIN = Math.round(B.energy_mwh / B.power_mw * 4);
const CHARGE = slot(day.charge), SELL = slot(day.discharge);

// The money and the charge, quarter-hour by quarter-hour, as hack/battery.py counts them.
const cash = [0], soc = [0];
day.prices.forEach(([price], i) => {
  const buying = i >= CHARGE && i < CHARGE + WIN, selling = i >= SELL && i < SELL + WIN;
  cash.push(cash[i] + (selling ? price * QH_MWH * B.round_trip_efficiency : 0) - (buying ? price * QH_MWH : 0));
  soc.push(soc[i] + (buying ? QH_MWH : 0) - (selling ? QH_MWH : 0));
});
if (Math.abs(cash[N] - day.euros) > 0.01) throw new Error(`the figure counts ${cash[N]}, hack.battery ${day.euros}`);

const WIDTH = 680, HEIGHT = 420;
const X0 = -128, PITCH = 256 / N, BAR_W = PITCH * 0.74;
const BAR = { y: 6, d: 9 };
const ZS = 0.055; // world units per EUR/MWh
const PLATE = { x: -186, y: -34, w: 340, d: 78, r: 8 };
const PLATE_H = 10, FOOT_H = 5;
const STRIP = { x: X0 - 4, y: 20, w: 264, d: 9, r: 1 };
const STRIP_H = 2;
const CAB = { x: -178, y: -24, w: 36, d: 40, r: 2 };
const CAB_H = 66;
const GAUGE = { x0: -170, x1: -150, z0: 10, z1: 52 }; // the level window on the cabinet's front face
const FRONT = CAB.y + CAB.d;
const bx = (i) => X0 + i * PITCH + (PITCH - BAR_W) / 2;
const mid = (i) => X0 + (i + 0.5) * PITCH;

const P = k.fitProjection(
  [...k.boxCorners(PLATE, -PLATE_H - FOOT_H, 0), ...k.boxCorners(CAB, 0, CAB_H + 6), [X0 + 256, BAR.y, 56]],
  WIDTH, HEIGHT, { pad: 30, azimuth: 58 },
);
const at = (p) => k.iso(p, P);
const S = (paths, style) => k.solidSvg(paths, style);
const L = (d, style) => k.lineSvg(d, style);
const D = (points, style) => k.dotsSvg(points, style);
const poly = (points) => `M${points.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join("L")}Z`;
const byDepth = (points) => [...points].sort((a, b) => k.depthOf([a[0], a[1], 0], P) - k.depthOf([b[0], b[1], 0], P));

// Five steps from cheap to dear, on this day's own range (brand-ui: the known-prices ramp).
const prices = day.prices.map((r) => r[0]);
const lo = Math.min(...prices), hi = Math.max(...prices);
const step = (p) => Math.min(4, Math.floor(((p - lo) / (hi - lo)) * 5));

function plate() {
  const out = [`<path class="iso-halo" d="${k.haloOf(PLATE, -PLATE_H - FOOT_H, PLATE_H, P)}"/>`];
  for (const [x, y] of byDepth(k.corners(PLATE, 20))) {
    out.push(S(k.cylinder(x, y, 7, -PLATE_H - FOOT_H, 1.6, P, 28), { tone: "lo" }));
    out.push(S(k.cylinder(x, y, 5.4, -PLATE_H - FOOT_H + 1.6, FOOT_H - 1.6, P, 28), { tone: "mid" }));
  }
  out.push(S(k.slabOf(PLATE, -PLATE_H, PLATE_H, P, 8, 1.6), { tone: "mid" }));
  out.push(L(k.planOutline(k.insetPlan(PLATE, 5), 0, P), { tone: "lo" }));
  const screws = k.corners(PLATE, 10);
  out.push(L(screws.map(([x, y]) => k.ring(x, y, 2.2, 0, P, 16)).join(""), { tone: "lo" }));
  out.push(D(screws.map(([x, y]) => at([x, y, 0])), { size: 0.5 }));
  // The bed the columns stand on, and its two end stops.
  out.push(S(k.slabOf({ x: X0 - 4, y: BAR.y - 3, w: 264, d: BAR.d + 6, r: 1 }, 0, 1.2, P, 3), { tone: "lo", crease: "none" }));
  for (const x of [X0 - 9, X0 + 261]) {
    out.push(S(k.slabOf({ x, y: BAR.y - 4, w: 4, d: 34, r: 1 }, 0, 6, P, 3, 0.4), { tone: "mid" }));
    out.push(D([at([x + 2, BAR.y, 6]), at([x + 2, BAR.y + 24, 6])], { size: 0.45 }));
  }
  return out.join("");
}

function cabinet() {
  const out = [`<path class="iso-halo" d="${k.haloOf(k.insetPlan(CAB, -2), 0, 0.1, P)}" style="filter:blur(3px)"/>`];
  out.push(S(k.slabOf({ x: CAB.x - 2, y: CAB.y - 2, w: CAB.w + 4, d: CAB.d + 4, r: 3 }, 0, 4, P, 4, 0.5), { tone: "lo" }));
  out.push(S(k.slabOf(CAB, 4, CAB_H - 4, P, 4, 1), { tone: "hi", crease: "lo", inner: L(k.sideSeam(CAB, 36, P, 4), { tone: "faint" }) }));
  const top = CAB_H;
  out.push(L(k.planOutline(k.insetPlan(CAB, 4), top, P, 4), { tone: "faint" }));
  // Terminals on top: plus and minus, each a post with a nut.
  for (const [x, y] of [[CAB.x + 10, CAB.y + 12], [CAB.x + 26, CAB.y + 12]]) {
    out.push(S(k.cylinder(x, y, 3.2, top, 2, P, 24), { tone: "mid" }));
    out.push(S(k.cylinder(x, y, 1.6, top + 2, 4, P, 16), { tone: "mid" }));
  }
  // Vent slots on the side that faces the bench: closed slots, each ends on its own outline.
  const side = CAB.x + CAB.w;
  for (let n = 0; n < 6; n++) {
    const z = 44 + n * 3;
    out.push(L(k.pathOf([at([side, CAB.y + 8, z]), at([side, CAB.y + 30, z]), at([side, CAB.y + 30, z + 1.4]), at([side, CAB.y + 8, z + 1.4])], true), { tone: "lo" }));
  }
  // The level window on the front face, its frame and its scale.
  const face = (x, z) => at([x, FRONT, z]);
  const { x0, x1, z0, z1 } = GAUGE;
  out.push(`<path class="gauge-well" d="${poly([face(x0, z0), face(x1, z0), face(x1, z1), face(x0, z1)])}"/>`);
  out.push(L(poly([face(x0 - 1.5, z0 - 1.5), face(x1 + 1.5, z0 - 1.5), face(x1 + 1.5, z1 + 1.5), face(x0 - 1.5, z1 + 1.5)]), { tone: "mid" }));
  out.push(`<path data-part="level" class="gauge-fill" d=""/>`);
  for (let n = 1; n < 10; n++) {
    const z = z0 + ((z1 - z0) * n) / 10;
    out.push(L(k.pathOf([face(x1, z), face(x1 - (n === 5 ? 4 : 2.2), z)]), { tone: n === 5 ? "mid" : "lo" }));
  }
  out.push(L(poly([face(x0, z0), face(x1, z0), face(x1, z1), face(x0, z1)]), { tone: "lo" }));
  // The label plate under it: three rule lines, four screws.
  const lp = { x0: CAB.x + 7, x1: CAB.x + CAB.w - 7, z0: 4.5, z1: 7.8 };
  out.push(L(poly([face(lp.x0, lp.z0), face(lp.x1, lp.z0), face(lp.x1, lp.z1), face(lp.x0, lp.z1)]), { tone: "mid" }));
  out.push(D([face(lp.x0 + 1, lp.z0 + 0.8), face(lp.x1 - 1, lp.z0 + 0.8), face(lp.x0 + 1, lp.z1 - 0.8), face(lp.x1 - 1, lp.z1 - 0.8)], { size: 0.35 }));
  out.push(k.faceTextSvg(k.sideMatrix([CAB.x + CAB.w / 2, FRONT], lp.z0 + 0.9, P, "y"), "10 MWh · 5 MW", { size: 2.2, tone: "mid", anchor: "middle" }));
  // The door handle beside the window.
  out.push(L(k.pathOf([face(x1 + 4, 24), face(x1 + 4, 38)]), { tone: "mid" }));
  out.push(D([face(x1 + 4, 24), face(x1 + 4, 38)], { size: 0.6, tone: "mid" }));
  return out.join("");
}

function columns() {
  const order = [...Array(N).keys()].sort((a, b) => k.depthOf([mid(a), BAR.y, 0], P) - k.depthOf([mid(b), BAR.y, 0], P));
  return order.map((i) => {
    const h = Math.max(0.6, day.prices[i][0] * ZS);
    return `<g class="bar s${step(day.prices[i][0])}" data-i="${i}">${S(k.slabOf({ x: bx(i), y: BAR.y, w: BAR_W, d: BAR.d, r: 0.2 }, 1.2, h, P, 1), { tone: "lo", crease: "none" })}</g>`;
  }).join("");
}

function forecast() {
  // The forecast stands in the plane of the columns' front faces: the band from q10 to q90, the median over it.
  const y = BAR.y + BAR.d + 0.4;
  const up = day.prices.map((r, i) => at([mid(i), y, Math.max(1.2, r[3] * ZS)]));
  const down = day.prices.map((r, i) => at([mid(i), y, Math.max(1.2, r[2] * ZS)])).reverse();
  const median = day.prices.map((r, i) => at([mid(i), y, Math.max(1.2, r[1] * ZS)]));
  return `<path class="band" d="${poly([...up, ...down])}"/><path class="median" d="${k.pathOf(median)}"/>`;
}

function strip() {
  const out = [S(k.slabOf(STRIP, 0, STRIP_H, P, 3, 0.3), { tone: "mid" })];
  // The two windows as inlays: charge on the accent, sell on the text colour.
  for (const [from, name] of [[CHARGE, "inlay-charge"], [SELL, "inlay-sell"]]) {
    const x0 = X0 + from * PITCH, x1 = X0 + (from + WIN) * PITCH;
    out.push(`<path class="${name}" d="${poly([at([x0, STRIP.y + 1, STRIP_H]), at([x1, STRIP.y + 1, STRIP_H]), at([x1, STRIP.y + 4, STRIP_H]), at([x0, STRIP.y + 4, STRIP_H])])}"/>`);
  }
  const ticks = k.topTicks(X0, X0 + 256, PITCH * 4, 6, STRIP.y + STRIP.d - 0.6, STRIP_H, [1.8, 3.6], P);
  out.push(L(ticks.minor, { tone: "lo" }), L(ticks.major, { tone: "mid" }));
  for (const h of [0, 6, 12, 18, 24]) {
    out.push(k.faceTextSvg(k.topMatrix([X0 + h * 4 * PITCH, STRIP.y + STRIP.d + 3.4], 0, P, "x"), String(h).padStart(2, "0") + ":00", { size: 4.2, tone: "hi", anchor: "middle" }));
  }
  out.push(D([at([STRIP.x + 2, STRIP.y + 4.5, STRIP_H]), at([STRIP.x + STRIP.w - 2, STRIP.y + 4.5, STRIP_H])], { size: 0.45 }));
  return out.join("");
}

function slider() {
  // The reading head: a block in the strip's groove and a mast that rises to the quarter-hour's price.
  const out = [];
  out.push(S(k.slabOf({ x: -3, y: STRIP.y - 0.5, w: 6, d: STRIP.d + 1, r: 1 }, STRIP_H, 3, P, 3, 0.4), { tone: "hi", crease: "lo" }));
  out.push(D([at([0, STRIP.y + STRIP.d / 2, STRIP_H + 3])], { size: 0.6, tone: "lo" }));
  return out.join("");
}

const svg = k.figureSvg({
  width: WIDTH, height: HEIGHT,
  label: `A 10 MWh battery cabinet on a bench beside 96 columns, one per quarter-hour of ${day.day} in Germany-Luxembourg, each as tall as its day-ahead price. The forecast's band and median stand over them. A head slides along the day: the battery charges from ${day.charge} and sells from ${day.discharge}, and earns ${Math.round(day.euros)} euros.`,
  body: [
    plate(), cabinet(), columns(), forecast(), strip(),
    `<path data-part="mast" class="mast" d=""/>`,
    `<g data-part="slider">${slider()}</g>`,
    `<circle data-part="tip" class="tip" r="1.6" cx="0" cy="0"/>`,
  ],
});

const live = `
const P = ${JSON.stringify(P)};
const N = ${N}, X0 = ${X0}, PITCH = ${PITCH}, ZS = ${ZS}, YF = ${STRIP.y + STRIP.d / 2}, YM = ${BAR.y + BAR.d + 0.4}, TOPZ = ${STRIP_H + 3};
const prices = ${JSON.stringify(prices)}, cash = ${JSON.stringify(cash.map((c) => Math.round(c)))}, soc = ${JSON.stringify(soc)};
const CHARGE = ${CHARGE}, SELL = ${SELL}, WIN = ${WIN}, CAP = ${B.energy_mwh};
const G = ${JSON.stringify(GAUGE)}, FRONT = ${FRONT};
const stage = document.querySelector(".iso-stage"), svg = stage.querySelector("svg");
const slider = svg.querySelector('[data-part="slider"]'), mast = svg.querySelector('[data-part="mast"]');
const tip = svg.querySelector('[data-part="tip"]'), level = svg.querySelector('[data-part="level"]');
const bars = [...svg.querySelectorAll(".bar")];
const readout = document.querySelector("[data-readout]");
const still = matchMedia("(prefers-reduced-motion: reduce)");
const at = (p) => iso(p, P);
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const hhmm = (i) => String(Math.floor(i / 4)).padStart(2, "0") + ":" + String((i % 4) * 15).padStart(2, "0");
const euro = (v) => (v < 0 ? "−€" : "€") + Math.abs(v).toLocaleString("en-GB");
let t = 0, target = 0, frame = 0, last = 0, clock = 0, touring = !still.matches, visible = false, idle = 0, shown = -1;
const TOUR = 16, REST = 2.5;
function draw() {
  const x = X0 + t * PITCH;
  const i = clamp(Math.floor(t), 0, N - 1);
  slider.setAttribute("transform", translateAlong(P, [x, 0, 0]));
  const z = Math.max(1.2, prices[i] * ZS) + 2;
  const [bx, by] = at([x, YF, TOPZ]), [tx, ty] = at([x, YM, z]);
  mast.setAttribute("d", "M" + bx.toFixed(1) + " " + by.toFixed(1) + "L" + tx.toFixed(1) + " " + ty.toFixed(1));
  tip.setAttribute("cx", tx.toFixed(1)); tip.setAttribute("cy", ty.toFixed(1));
  const done = clamp(Math.round(t), 0, N);
  const fill = G.z0 + (G.z1 - G.z0) * soc[done] / CAP;
  const p = (xx, zz) => at([xx, FRONT, zz]).map((v) => v.toFixed(1)).join(" ");
  level.setAttribute("d", soc[done] > 0 ? "M" + p(G.x0, G.z0) + "L" + p(G.x1, G.z0) + "L" + p(G.x1, fill) + "L" + p(G.x0, fill) + "Z" : "");
  const buying = i >= CHARGE && i < CHARGE + WIN, selling = i >= SELL && i < SELL + WIN;
  level.dataset.mode = buying ? "charge" : selling ? "sell" : "";
  if (shown !== i) { bars.forEach((b) => b.toggleAttribute("data-now", +b.dataset.i === i)); shown = i; }
  const text = hhmm(i) + " · €" + Math.round(prices[i]) + "/MWh · " + (buying ? "charging" : selling ? "selling" : "waiting") + " · " + Math.round(soc[done] / CAP * 100) + "% · " + euro(cash[done]);
  if (readout.textContent !== text) readout.textContent = text;
  stage.setAttribute("aria-valuenow", String(i)); stage.setAttribute("aria-valuetext", text);
}
function tick(now) {
  const dt = last ? Math.min((now - last) / 1000, 1 / 30) : 1 / 60;
  last = now;
  if (touring) { clock = (clock + dt) % (TOUR + REST); target = Math.min(N, clock / TOUR * N); }
  t = still.matches ? target : t + (target - t) * (1 - Math.exp(-dt / (touring ? 0.05 : 0.18)));
  if (Math.abs(target - t) < 0.002) t = target;
  draw();
  frame = visible && (touring || t !== target) ? requestAnimationFrame(tick) : 0;
}
const run = () => { if (!frame && visible) { last = 0; frame = requestAnimationFrame(tick); } };
const steer = (next) => { touring = false; target = clamp(next, 0, N); clearTimeout(idle); idle = setTimeout(() => { touring = !still.matches; clock = t / N * TOUR; run(); }, 4000); run(); };
new IntersectionObserver((e) => { visible = e[e.length - 1].isIntersecting; if (visible) run(); }, { rootMargin: "120px 0px" }).observe(stage);
stage.addEventListener("pointermove", (e) => {
  const box = svg.getBoundingClientRect();
  const a = at([X0, YF, 0])[0] / ${WIDTH}, b = at([X0 + 256, YF, 0])[0] / ${WIDTH};
  steer(((e.clientX - box.left) / box.width - a) / (b - a) * N);
});
stage.addEventListener("keydown", (e) => {
  const moves = { ArrowRight: 4, ArrowUp: 4, ArrowLeft: -4, ArrowDown: -4, PageUp: 16, PageDown: -16 };
  let to = e.key in moves ? Math.floor(target) + moves[e.key] : e.key === "Home" ? 0 : e.key === "End" ? N : null;
  if (to === null) return;
  e.preventDefault(); steer(to);
});
if (still.matches) t = target = N;
draw();
`;

const CSS = `
body.iso{--anatomy-page:var(--brand-bg);--anatomy-card:var(--brand-surface);--anatomy-paper:var(--brand-surface);font-family:var(--brand-font)}
.iso-plate,.iso-legend{font-family:var(--brand-font)}
[data-readout]{font-variant-numeric:tabular-nums}
.bar .iso-fill,.bar .iso-top{fill:var(--c)}
.bar .iso-shade{fill:color-mix(in srgb,var(--c) 55%,var(--brand-bg))}
.bar .iso-edge{stroke:color-mix(in srgb,var(--c) 40%,var(--brand-bg))}
.bar[data-now] .iso-top,.bar[data-now] .iso-fill{fill:var(--brand-text)}
.s0{--c:var(--brand-accent)}.s1{--c:var(--brand-good)}.s2{--c:color-mix(in srgb,var(--brand-good),var(--brand-warn))}.s3{--c:var(--brand-warn)}.s4{--c:var(--brand-bad)}
.band{fill:var(--brand-band);stroke:none}
.median{fill:none;stroke:var(--brand-accent);stroke-width:1.4;stroke-linejoin:round}
.inlay-charge{fill:var(--brand-accent)}
.inlay-sell{fill:var(--brand-text)}
.gauge-well{fill:var(--brand-bg)}
.gauge-fill{fill:var(--brand-muted)}
.gauge-fill[data-mode="charge"]{fill:var(--brand-accent)}
.gauge-fill[data-mode="sell"]{fill:var(--brand-text)}
.mast{fill:none;stroke:var(--brand-text);stroke-width:0.8}
.tip{fill:var(--brand-text)}
.src{margin-top:10px;color:var(--brand-muted);font-size:12px}
`;

const body = k.plateHtml({
  fig: "Fig 1",
  title: `One day of a 10 MWh battery · ${day.day}`,
  hint: "Hover or use the arrow keys to move through the day",
  readout: "",
  keys: [
    { mark: "raised", label: "Day-ahead price of each quarter-hour, cheap to dear" },
    { mark: "line", label: "Timestral's forecast: median and q10–q90 band" },
  ],
  caption: `Germany-Luxembourg, ${day.day}, a held-back day. The forecast's medians ranked ${day.action} first (€${day.forecast[day.action].toLocaleString("en-GB")}); it was also the best action in hindsight. Charge ${day.charge}–${hhmm(CHARGE + WIN)}, sell ${day.discharge}–${hhmm(SELL + WIN)}, Berlin time: 10 MWh bought, 9 sold, €${Math.round(day.euros).toLocaleString("en-GB")} earned. Prices: Energy-Charts, Bundesnetzagentur | SMARD.de, CC BY 4.0.`,
  body: `<div class="iso-stage" tabindex="0" role="slider" aria-label="Time of day: arrow keys move by an hour" aria-valuemin="0" aria-valuemax="${N}" aria-valuenow="0">${svg}</div>`,
});
function hhmm(i) { return String(Math.floor(i / 4)).padStart(2, "0") + ":" + String((i % 4) * 15).padStart(2, "0"); }

const head = `<link rel="stylesheet" href="../../brand/fonts.css"><link rel="stylesheet" href="../../brand/tokens.css"><style>${CSS}</style>`;
const html = k.pageHtml({ title: "One day of a 10 MWh battery", theme: "dark", body, script: kitScript() + live, width: 760 }).replace("</head>", `${head}</head>`);
writeFileSync(join(HERE, "battery-day.html"), html);
console.log("wrote battery-day.html", Math.round(cash[N]), "EUR");
