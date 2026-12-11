import { useState } from "react";

/**
 * Иллюстрации праздников и дней рождения для окна «Праздники» (HolidaysModal): своя сцена на каждый праздник,
 * ключ — значок праздника с сервера (config/holidays.py ICONS). Анимация — CSS (.ha-*), без неё при «уменьшить движение».
 */
const Tree = () => (
  <svg viewBox="0 0 120 100">
    <rect x="54" y="78" width="12" height="14" rx="2" fill="#8b5a2b" />
    <path className="ha-sway" d="M60 8 34 44h12L28 66h14L22 84h76L78 66h14L74 44h12Z" fill="#22c55e" />
    {[[60, 30], [48, 54], [72, 52], [40, 74], [62, 70], [82, 76]].map(([x, y], i) => (
      <circle key={i} className="ha-twinkle" style={{ "--d": `${i * 0.3}s` }} cx={x} cy={y} r="3.6" fill={["#facc15", "#f43f5e", "#38bdf8"][i % 3]} />
    ))}
    <path className="ha-spin" d="m60 0 3 7 7 .5-5.5 4.5 2 7L60 15l-6.5 4 2-7L50 7.5l7-.5Z" fill="#fde047" />
  </svg>
);

const Shield = () => (
  <svg viewBox="0 0 120 100">
    <path className="ha-float" d="M60 8 92 20v24c0 22-14 38-32 46-18-8-32-24-32-46V20Z" fill="#0ea5e9" />
    <path d="M60 18 82 26v18c0 16-10 28-22 34-12-6-22-18-22-34V26Z" fill="#e0f2fe" opacity=".9" />
    <path className="ha-twinkle" d="m60 32 4 9 10 1-7.5 6.5 2.5 10L60 53l-9 5.5 2.5-10L46 42l10-1Z" fill="#16a34a" />
  </svg>
);

const Flowers = ({ petals = "#f472b6" }) => (
  <svg viewBox="0 0 120 100">
    {[[34, 0], [60, 1], [86, 2]].map(([x, i]) => (
      <g key={x} className="ha-sway" style={{ "--d": `${i * 0.4}s`, transformOrigin: `${x}px 96px` }}>
        <path d={`M${x} 96 C${x - 4} 76 ${x + 4} 60 ${x} 44`} stroke="#16a34a" strokeWidth="3" fill="none" />
        <path d={`M${x} 74 q-12 -4 -14 -14 q12 2 14 14`} fill="#22c55e" />
        <path d={`M${x - 10} 46 q0 -18 10 -22 q10 4 10 22 q-10 8 -20 0Z`} fill={petals} />
        <path d={`M${x - 4} 40 q4 -10 4 -16 q4 6 4 16`} fill="#fff" opacity=".35" />
      </g>
    ))}
  </svg>
);

const Blossom = () => (
  <svg viewBox="0 0 120 100">
    <path d="M14 92 C40 70 52 50 96 18" stroke="#92400e" strokeWidth="4" fill="none" strokeLinecap="round" />
    {[[40, 66], [62, 46], [86, 28], [52, 78], [76, 40]].map(([x, y], i) => (
      <g key={i} className="ha-bloom" style={{ "--d": `${i * 0.25}s`, transformOrigin: `${x}px ${y}px` }}>
        {[0, 72, 144, 216, 288].map((a) => <ellipse key={a} cx={x} cy={y - 6} rx="4.5" ry="7" fill="#fbcfe8" transform={`rotate(${a} ${x} ${y})`} />)}
        <circle cx={x} cy={y} r="3" fill="#f59e0b" />
      </g>
    ))}
    {[0, 1, 2].map((i) => <ellipse key={i} className="ha-fall" style={{ "--d": `${i * 1.1}s` }} cx={30 + i * 28} cy="10" rx="3" ry="4.5" fill="#f9a8d4" />)}
  </svg>
);

const Crescent = ({ mosque = false }) => (
  <svg viewBox="0 0 120 100">
    <path className="ha-glow" d="M78 10a30 30 0 1 0 22 50 26 26 0 1 1-22-50Z" fill="#fde68a" />
    {[[22, 18], [40, 8], [104, 30], [16, 44]].map(([x, y], i) => (
      <circle key={i} className="ha-twinkle" style={{ "--d": `${i * 0.5}s` }} cx={x} cy={y} r="2" fill="#fff" />
    ))}
    {mosque && (
      <g fill="#e0e7ff">
        <path d="M36 96V70a24 18 0 0 1 48 0v26Z" />
        <rect x="18" y="52" width="8" height="44" rx="2" />
        <rect x="94" y="52" width="8" height="44" rx="2" />
        <path d="M22 44l4 8h-8Z M98 44l4 8h-8Z M60 42l3 10h-6Z" />
        <path d="M54 96V82a6 6 0 0 1 12 0v14Z" fill="#6366f1" />
      </g>
    )}
  </svg>
);

const Dove = () => (
  <svg viewBox="0 0 120 100">
    <g className="ha-float">
      <path d="M30 56c14-2 26 4 34 14 10-2 22-10 28-22-10 4-18 4-24 0 6-6 10-16 8-28-12 8-20 20-22 32-8-6-16-6-24 4Z" fill="#fff" />
      <circle cx="78" cy="38" r="1.8" fill="#334155" />
      <path d="M86 38l8 2-8 3Z" fill="#f59e0b" />
      <path d="M44 78c6-4 14-4 18 0" stroke="#16a34a" strokeWidth="2.5" fill="none" />
    </g>
    <path className="ha-glow" d="M24 92h72" stroke="#fde68a" strokeWidth="3" strokeLinecap="round" />
  </svg>
);

const Fireworks = () => (
  <svg viewBox="0 0 120 100">
    {[[36, 34, "#facc15"], [80, 26, "#38bdf8"], [64, 60, "#4ade80"]].map(([x, y, c], i) => (
      <g key={i} className="ha-burst" style={{ "--d": `${i * 0.6}s`, transformOrigin: `${x}px ${y}px` }}>
        {Array.from({ length: 10 }, (_, k) => {
          const a = (k * Math.PI) / 5;
          return <line key={k} x1={x + Math.cos(a) * 5} y1={y + Math.sin(a) * 5} x2={x + Math.cos(a) * 16} y2={y + Math.sin(a) * 16} stroke={c} strokeWidth="2.5" strokeLinecap="round" />;
        })}
      </g>
    ))}
    <path d="M10 94h100" stroke="#1d4ed8" strokeWidth="5" />
    <path d="M10 89h100" stroke="#fff" strokeWidth="3" />
    <path d="M10 84h100" stroke="#16a34a" strokeWidth="5" />
  </svg>
);

const Books = () => (
  <svg viewBox="0 0 120 100">
    <rect x="22" y="70" width="76" height="12" rx="2" fill="#2563eb" />
    <rect x="28" y="58" width="68" height="12" rx="2" fill="#f59e0b" />
    <rect x="24" y="46" width="72" height="12" rx="2" fill="#16a34a" />
    <g className="ha-float">
      <path d="M60 10c-8 0-12 6-12 12 0 10 12 18 12 18s12-8 12-18c0-6-4-12-12-12Z" fill="#ef4444" />
      <path d="M60 10c0-4 3-7 7-8" stroke="#166534" strokeWidth="2.5" fill="none" />
    </g>
    <rect x="20" y="82" width="80" height="8" rx="2" fill="#7c3aed" />
  </svg>
);

const Scroll = () => (
  <svg viewBox="0 0 120 100">
    <g className="ha-float">
      <rect x="32" y="14" width="56" height="72" rx="4" fill="#fde7e7" />
      <rect x="26" y="8" width="68" height="10" rx="5" fill="#f9a8a8" />
      <rect x="26" y="82" width="68" height="10" rx="5" fill="#f9a8a8" />
      {[30, 40, 50, 60, 70].map((y, i) => <rect key={y} className="ha-write" style={{ "--d": `${i * 0.25}s` }} x="40" y={y} width={i === 4 ? 24 : 40} height="3" rx="1.5" fill="#e88" />)}
    </g>
  </svg>
);

const Cake = () => (
  <svg viewBox="0 0 120 100">
    <rect x="26" y="62" width="68" height="28" rx="6" fill="#f472b6" />
    <rect x="34" y="44" width="52" height="20" rx="6" fill="#fbcfe8" />
    <path d="M26 72c8 6 14 6 22 0s14-6 22 0 14 6 24 0" stroke="#fff" strokeWidth="4" fill="none" />
    {[46, 60, 74].map((x, i) => (
      <g key={x}>
        <rect x={x - 2} y="28" width="4" height="16" rx="2" fill={["#38bdf8", "#facc15", "#4ade80"][i]} />
        <path className="ha-flame" style={{ "--d": `${i * 0.2}s`, transformOrigin: `${x}px 26px` }} d={`M${x} 14c4 5 4 9 0 12-4-3-4-7 0-12Z`} fill="#fb923c" />
      </g>
    ))}
    {[0, 1, 2, 3].map((i) => <circle key={i} className="ha-fall" style={{ "--d": `${i * 0.8}s` }} cx={14 + i * 30} cy="8" r="2.4" fill={["#fde047", "#fff", "#a5f3fc", "#fda4af"][i]} />)}
  </svg>
);

const Party = () => (
  <svg viewBox="0 0 120 100">
    <g className="ha-float">
      <rect x="36" y="44" width="48" height="44" rx="4" fill="#a78bfa" />
      <rect x="32" y="34" width="56" height="12" rx="3" fill="#c4b5fd" />
      <rect x="56" y="34" width="8" height="54" fill="#fde047" />
      <path d="M60 34c-10-14-24-8-16 0Zm0 0c10-14 24-8 16 0Z" fill="#fde047" />
    </g>
    {[0, 1, 2].map((i) => <circle key={i} className="ha-fall" style={{ "--d": `${i * 0.9}s` }} cx={20 + i * 40} cy="6" r="2.5" fill="#fff" />)}
  </svg>
);

const SCENES = {
  "🎄": Tree, "🛡️": Shield, "🌷": () => <Flowers />, "🌸": Blossom, "🌙": () => <Crescent />, "🕌": () => <Crescent mosque />,
  "🐑": () => <Crescent mosque />, "🕊️": Dove, "🎆": Fireworks, "📚": Books, "📜": Scroll, "🎂": Cake,
};

export default function HolidayArt({ icon, className = "" }) {
  const Scene = SCENES[icon] || Party;
  return <span className={`ha ${className}`} aria-hidden="true"><Scene /></span>;
}
// ---------- фон шапки окна: тема по значку праздника, сцена во всю ширину (частицы + силуэт внизу)
const THEME = {
  "🎄": "winter", "🌷": "spring", "🌸": "spring", "🌙": "night", "🕌": "night", "🐑": "night", "🎆": "fireworks",
  "🕊️": "memory", "📚": "school", "📜": "state", "🛡️": "state", "🎂": "birthday",
};
export const themeOf = (icon) => THEME[icon] || "party";

// разброс без рядов: одинаковый при каждом показе (псевдослучайно от номера), чтобы фон не прыгал
const rnd = (i, k) => { const v = Math.sin(i * 12.9898 + k * 78.233) * 43758.5453; return v - Math.floor(v); };
const spread = (n, seed = 7) => Array.from({ length: n }, (_, i) => ({ i, x: rnd(i, seed) * 600, y: rnd(i, seed + 1) * 170, s: 0.6 + rnd(i, seed + 2) }));
// частица: внешняя g ставит место, внутренняя движется (CSS), чтобы transform анимации не затирал место
const Particles = ({ n, seed, cls, render }) => spread(n, seed).map((p) => (
  <g key={p.i} transform={`translate(${p.x} ${p.y - 40})`}>
    <g className={cls} style={{ "--d": `${-((p.i * 0.73) % 9)}s`, "--t": `${6 + (p.i % 5)}s` }}>{render(p)}</g>
  </g>
));

const Hills = ({ fill, opacity = 0.35 }) => <path className="bd-ground" d="M0 200V150q80-34 160-8t170-6q90-30 160 2t110 6V200Z" fill={fill} opacity={opacity} />;
const Skyline = () => (
  <path className="bd-ground" d="M0 200V168h30v-18h22v10h18v-26h26v34h20v-14h30v-22h18v30h24v-40h28v46h22v-18h30v26h26v-34h20v20h26v-28h30v40h24v-16h28v24h22v-12h30v32h26v-22h20V200Z" fill="#0b1033" opacity=".55" />
);
const Mosques = () => (
  <g className="bd-ground" fill="#0b1033" opacity=".55">
    <path d="M0 200V176q60-10 120 0t120-2 120 4 120-4 120 6V200Z" />
    <path d="M150 180v-26a26 20 0 0 1 52 0v26Z M138 182v-46h7v46Z M208 182v-46h7v46Z M141.5 128l3.5 8h-7Z M211.5 128l3.5 8h-7Z" />
    <path d="M400 184v-20a18 14 0 0 1 36 0v20Z M392 186v-34h6v34Z M395 146l3 6h-6Z" />
  </g>
);
const BALLOONS = ["#f472b6", "#facc15", "#38bdf8", "#a78bfa", "#4ade80"];
const LETTERS = ["A", "B", "+", "=", "π", "√", "5", "Ш", "?", "x"];

const SCENE = {
  winter: () => (
    <>
      <Particles n={46} seed={3} cls="bd-fall" render={(p) => <circle r={1.4 + p.s * 1.6} fill="#fff" opacity={0.55 + p.s * 0.3} />} />
      <Hills fill="#fff" opacity={0.28} />
      <path className="bd-ground" d="M0 200v-26q120-20 260 0t340-6V200Z" fill="#fff" opacity=".22" />
      {[60, 96, 470, 520, 556].map((x, i) => <path key={x} className="bd-ground" d={`M${x} ${178 - (i % 2) * 8}l12 -30 12 30Z`} fill="#14532d" opacity=".45" />)}
    </>
  ),
  spring: () => (
    <>
      <Particles n={30} seed={5} cls="bd-drift" render={(p) => <ellipse rx={3 * p.s + 1.5} ry={5 * p.s + 2} fill={p.i % 3 ? "#fbcfe8" : "#fff"} opacity=".75" />} />
      <Hills fill="#86efac" opacity={0.3} />
      {[40, 90, 150, 430, 500, 570].map((x, i) => <circle key={x} className="bd-pulse" style={{ "--d": `${i * 0.4}s` }} cx={x} cy={186 - (i % 2) * 6} r="4" fill={i % 2 ? "#f9a8d4" : "#fde047"} opacity=".7" />)}
    </>
  ),
  night: () => (
    <>
      <Particles n={40} seed={9} cls="bd-twinkle" render={(p) => <circle r={0.8 + p.s} fill="#fff" />} />
      <circle className="bd-pulse" cx="520" cy="46" r="26" fill="#fde68a" opacity=".35" />
      <Mosques />
    </>
  ),
  fireworks: () => (
    <>
      {[[90, 50, "#facc15"], [250, 36, "#38bdf8"], [420, 60, "#f472b6"], [540, 30, "#4ade80"]].map(([x, y, c], i) => (
        <g key={i} transform={`translate(${x} ${y})`}>
          <g className="bd-burst" style={{ "--d": `${i * 0.7}s` }}>
            {Array.from({ length: 14 }, (_, k) => {
              const a = (k * Math.PI) / 7;
              return <line key={k} x1={Math.cos(a) * 8} y1={Math.sin(a) * 8} x2={Math.cos(a) * 30} y2={Math.sin(a) * 30} stroke={c} strokeWidth="2" strokeLinecap="round" opacity=".8" />;
            })}
          </g>
        </g>
      ))}
      <Skyline />
    </>
  ),
  memory: () => (
    <>
      {[0, 1, 2, 3, 4].map((i) => <path key={i} className="bd-pulse" style={{ "--d": `${i * 0.6}s` }} d={`M520 -20 L${300 + i * 70} 220 L${330 + i * 70} 220Z`} fill="#fde68a" opacity=".12" />)}
      <Particles n={14} seed={2} cls="bd-rise" render={() => <circle r="2" fill="#fde68a" opacity=".6" />} />
      <Hills fill="#0f172a" opacity={0.3} />
    </>
  ),
  school: () => (
    <>
      <Particles n={22} seed={4} cls="bd-drift" render={(p) => <text fontSize={10 + p.s * 8} fill="#fff" opacity=".35" fontWeight="700">{LETTERS[p.i % 10]}</text>} />
      <Hills fill="#0f766e" opacity={0.3} />
    </>
  ),
  state: () => (
    <>
      <path className="bd-wave" d="M-40 40q160-30 320 0t340 0v26q-170 30-340 0t-320 0Z" fill="#38bdf8" opacity=".22" />
      <path className="bd-wave" style={{ "--d": "-1s" }} d="M-40 92q160-30 320 0t340 0v8q-170 30-340 0t-320 0Z" fill="#fff" opacity=".22" />
      <path className="bd-wave" style={{ "--d": "-2s" }} d="M-40 126q160-30 320 0t340 0v26q-170 30-340 0t-320 0Z" fill="#22c55e" opacity=".22" />
      <Particles n={12} seed={6} cls="bd-twinkle" render={() => <path d="m0-5 1.5 3.5 4 .3-3 2.6 1 4L0 3.2l-3.5 2.2 1-4-3-2.6 4-.3Z" fill="#fff" opacity=".7" />} />
    </>
  ),
  birthday: () => (
    <>
      <Particles n={12} seed={8} cls="bd-rise" render={(p) => (
        <>
          <ellipse rx={10 * p.s + 6} ry={13 * p.s + 8} fill={BALLOONS[p.i % 5]} opacity=".55" />
          <path d={`M0 ${13 * p.s + 8}q4 10 -2 22`} stroke="#fff" strokeWidth="1" fill="none" opacity=".5" />
        </>
      )} />
      <path d="M0 14q50 18 100 0t100 0 100 0 100 0 100 0 100 0" stroke="#fde047" strokeWidth="2" fill="none" opacity=".45" strokeDasharray="6 6" />
    </>
  ),
  party: () => <Particles n={36} seed={1} cls="bd-fall" render={(p) => <rect width="5" height="8" rx="1" fill={`hsl(${p.i * 47} 90% 70%)`} opacity=".6" />} />,
};

// фото фона по празднику: ключ — как у своих фото администратора (accounts.HOLIDAY_PHOTO_KEYS), встроенные — public/holidays
const PHOTO_KEY = {
  "🎄": "newyear", "🌸": "navruz", "🌷": "women", "🌙": "eid", "🕌": "eid", "🐑": "eid", "🎆": "independence",
  "🕊️": "memory", "📚": "teachers", "📜": "state", "🛡️": "state", "🎂": "birthday",
};
export const photoKey = (icon) => PHOTO_KEY[icon] || "other";

/** Фон шапки: фото праздника (своё или встроенное) под затемнением, сверху лёгкие частицы сцены; без фото — только сцена. */
export function HolidayBackdrop({ icon, photo = "" }) {
  const theme = themeOf(icon);
  const Scene = SCENE[theme];
  const [failed, setFailed] = useState(false);
  const shown = photo && !failed;
  return (
    <span className={`bd-wrap ${shown ? "has-photo" : ""}`} aria-hidden="true">
      {shown && <img className="bd-photo" src={photo} alt="" onError={() => setFailed(true)} />}
      <svg className={`bd bd-${theme}`} viewBox="0 0 600 200" preserveAspectRatio="xMidYMid slice">
        <Scene />
      </svg>
    </span>
  );
}
