import { useEffect, useState } from 'react';

// Animated side-view demonstrations of correct form. Each exercise is two
// hand-set key poses (start and end of the movement) on a 200x200 canvas;
// the figure eases back and forth between them.
const STAND = { ankle: [100, 180], toe: [120, 180], knee: [100, 145], hip: [100, 112], shoulder: [100, 70], head: [100, 54] };
const DEMOS = {
  squat: {
    a: { ankle: [100, 180], toe: [120, 180], knee: [102, 135], hip: [98, 92], shoulder: [100, 45], head: [100, 29], elbow: [112, 62], wrist: [126, 50] },
    b: { ankle: [100, 180], toe: [120, 180], knee: [126, 140], hip: [82, 132], shoulder: [108, 88], head: [113, 72], elbow: [125, 98], wrist: [142, 88] },
    points: ['Feet shoulder-width, toes slightly out.', 'Sit your hips back and down; knees follow your toes.', 'Chest up, heels down; thighs at least parallel.', 'Breathe in going down, out as you stand.'],
  },
  pushup: {
    a: { toe: [34, 180], ankle: [40, 174], knee: [70, 164], hip: [100, 152], shoulder: [140, 136], head: [158, 128], elbow: [140, 158], wrist: [140, 180] },
    b: { toe: [34, 180], ankle: [40, 175], knee: [70, 170], hip: [100, 166], shoulder: [140, 162], head: [158, 157], elbow: [120, 152], wrist: [140, 180] },
    points: ['Hands under shoulders, body in one straight line.', 'Lower until your chest is just above the floor.', "Don't let your hips sag or pike up.", 'Breathe in going down, out as you push.'],
  },
  deadlift: {
    bar: true,
    a: { ankle: [100, 180], toe: [120, 180], knee: [101, 135], hip: [99, 92], shoulder: [100, 45], head: [100, 29], elbow: [102, 72], wrist: [104, 98] },
    b: { ankle: [100, 180], toe: [120, 180], knee: [113, 140], hip: [78, 112], shoulder: [120, 84], head: [134, 72], elbow: [116, 114], wrist: [112, 146] },
    points: ['Bar over mid-foot, shoulders just in front of it.', 'Push your hips back; keep your back flat and braced.', 'Keep the bar touching your legs the whole way.', 'Stand tall at the top; do not lean back.'],
  },
  lunge: {
    a: { ankle: [125, 180], toe: [143, 180], knee: [123, 135], hip: [105, 92], shoulder: [105, 45], head: [105, 29], elbow: [108, 70], wrist: [108, 95], knee2: [95, 137], ankle2: [80, 180] },
    b: { ankle: [125, 180], toe: [143, 180], knee: [128, 138], hip: [100, 128], shoulder: [100, 82], head: [100, 66], elbow: [103, 107], wrist: [103, 130], knee2: [86, 170], ankle2: [55, 172] },
    points: ['Take a long step; both knees bend to about 90°.', 'Back knee drops straight down, just above the floor.', 'Keep your torso upright and chest up.', 'Push through the front heel to stand.'],
  },
  bench: {
    bar: true, bench: true,
    a: { head: [58, 130], shoulder: [80, 138], hip: [130, 140], knee: [156, 140], ankle: [158, 180], toe: [176, 180], elbow: [80, 112], wrist: [80, 86] },
    b: { head: [58, 130], shoulder: [80, 138], hip: [130, 140], knee: [156, 140], ankle: [158, 180], toe: [176, 180], elbow: [97, 150], wrist: [84, 124] },
    points: ['Eyes under the bar, feet flat, shoulder blades squeezed.', 'Lower the bar under control to mid-chest.', 'Press up and slightly back to lockout.', 'Use a spotter or safety bars for heavy sets.'],
  },
  shoulder_press: {
    bar: true,
    a: { ...STAND, elbow: [104, 45], wrist: [104, 20] },
    b: { ...STAND, elbow: [116, 92], wrist: [112, 66] },
    points: ['Start with the weights at shoulder height.', 'Press straight up until your arms are locked out.', 'Brace your core; do not lean back.', 'Breathe out as you press.'],
  },
  curl: {
    bar: true,
    a: { ...STAND, elbow: [100, 96], wrist: [103, 122] },
    b: { ...STAND, elbow: [100, 96], wrist: [112, 74] },
    points: ['Stand tall, elbows tucked by your sides.', 'Curl up without moving your upper arm.', 'Lower slowly; no swinging.', 'Breathe out as you curl up.'],
  },
};

const reducedMotion = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

export default function ExerciseDemo({ exercise }) {
  const demo = DEMOS[exercise];
  const [t, setT] = useState(0);

  useEffect(() => {
    if (!demo || reducedMotion()) { setT(0); return undefined; }
    let raf;
    const start = performance.now();
    const tick = (now) => { setT((1 - Math.cos(((now - start) / 2600) * 2 * Math.PI)) / 2); raf = requestAnimationFrame(tick); };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [demo]);

  if (!demo) return null;
  const p = (k) => (demo.a[k] ? demo.a[k].map((v, i) => v + (demo.b[k][i] - v) * t) : null);
  const line = (a, b, key) => (p(a) && p(b) ? <line key={key || a + b} x1={p(a)[0]} y1={p(a)[1]} x2={p(b)[0]} y2={p(b)[1]} /> : null);
  const head = p('head');
  const wrist = p('wrist');

  return (
    <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', alignItems: 'center', marginTop: 12 }}>
      <svg viewBox="0 0 200 200" role="img" aria-label={`Animated demonstration of correct ${exercise.replace('_', ' ')} form`} style={{ width: 170, height: 170, flex: '0 0 auto', background: 'var(--bg-soft, #f5f8f8)', borderRadius: 12 }}>
        <line x1="10" y1="183" x2="190" y2="183" stroke="var(--line, #cfd8d8)" strokeWidth="2" />
        {demo.bench && <rect x="50" y="143" width="95" height="7" rx="3" fill="var(--line, #cfd8d8)" />}
        <g stroke="var(--teal-primary, #0f8a7a)" strokeWidth="6" strokeLinecap="round">
          {line('ankle2', 'knee2')}{line('knee2', 'hip')}
          {line('toe', 'ankle')}{line('ankle', 'knee')}{line('knee', 'hip')}{line('hip', 'shoulder')}
          {line('shoulder', 'elbow')}{line('elbow', 'wrist')}
        </g>
        <circle cx={head[0]} cy={head[1]} r="11" fill="var(--teal-primary, #0f8a7a)" />
        {demo.bar && <circle cx={wrist[0]} cy={wrist[1]} r="8" fill="none" stroke="#5b6670" strokeWidth="4" />}
      </svg>
      <ul style={{ fontSize: 12.5, paddingLeft: 18, margin: 0, flex: '1 1 220px' }}>{demo.points.map((x) => <li key={x} style={{ marginBottom: 3 }}>{x}</li>)}</ul>
    </div>
  );
}
