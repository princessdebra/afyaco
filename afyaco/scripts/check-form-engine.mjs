// Does the generic rep counter actually count? Synthetic world-landmark
// poses, no camera. A rep tracker that silently miscounts is worse than
// honest self-counting, so this has to be checked before it ships.
import { createTracker, expectedPosture, fallbackTracker, isFormChecked, observedPosture, trackerForExercise } from
  '../src/lib/formEngine.js';

const L = { shoulder: 11, elbow: 13, wrist: 15, hip: 23, knee: 25, ankle: 27 };
const R = { shoulder: 12, elbow: 14, wrist: 16, hip: 24, knee: 26, ankle: 28 };

// A standing body, then bent by `k` (0 = upright, 1 = deepest) at the knees,
// which is what a squat-ish movement looks like to the engine.
function pose({ knee = 0, elbow = 0, hipHinge = 0 } = {}) {
  const lm = Array.from({ length: 33 }, () => ({ x: 0, y: 0, z: 0, visibility: 1 }));
  const put = (i, x, y, z = 0) => { lm[i] = { x, y, z, visibility: 1 }; };
  const drop = 0.45 * knee;                       // hips sink as the knees bend
  const kneeFwd = 0.30 * knee;
  for (const [s, side] of [[L, -0.18], [R, 0.18]]) {
    put(s.shoulder, side, -0.55 + drop + 0.25 * hipHinge);
    put(s.hip, side, 0 + drop);
    put(s.knee, side, 0.45, kneeFwd);
    put(s.ankle, side, 0.90, 0);
    put(s.elbow, side, -0.30 + drop - 0.12 * elbow, 0.10 * elbow);
    put(s.wrist, side, -0.05 + drop - 0.34 * elbow, 0.02);
  }
  return lm;
}

// Drive a tracker through `reps` full cycles and report what it counted.
function run(trackerId, build, reps, { framesPerRep = 30, warmup = 0, name } = {}) {
  const tr = createTracker(trackerId, { name });
  let t = 0;
  let out;
  for (let i = 0; i < warmup; i++) { out = tr.update(build(0), t); t += 33; }
  for (let r = 0; r < reps; r++) {
    for (let f = 0; f < framesPerRep; f++) {
      // 0 -> 1 -> 0, a smooth out-and-back.
      const k = (1 - Math.cos((2 * Math.PI * f) / framesPerRep)) / 2;
      out = tr.update(build(k), t);
      t += 33;
    }
  }
  return { ...tr.summary(), status: out.status };
}

let failures = 0;
const check = (name, got, want) => {
  const ok = got === want;
  if (!ok) failures++;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}: got ${got}, expected ${want}`);
};

// --- the generic counter ---------------------------------------------------
// 10 deep knee-bend reps. The first ~1.5s is spent learning the movement, so
// a rep or two of the calibration window is expected to be missed.
const squatish = run('generic', (k) => pose({ knee: k }), 10);
console.log('generic / knee movement ->', JSON.stringify(squatish));
check('counts most of 10 knee reps (>=7)', squatish.reps >= 7, true);
check('does not over-count 10 knee reps (<=10)', squatish.reps <= 10, true);
check('claims no form issues', Object.keys(squatish.issues).length, 0);

// An arm-led movement: a different signal has to win the pick.
const armish = run('generic', (k) => pose({ elbow: k }), 10);
console.log('generic / arm movement  ->', JSON.stringify(armish));
check('counts most of 10 arm reps (>=7)', armish.reps >= 7, true);
check('does not over-count 10 arm reps (<=10)', armish.reps <= 10, true);

// Standing still must never produce reps out of tracking noise.
const still = run('generic', () => pose({ knee: 0 }), 10);
console.log('generic / no movement   ->', JSON.stringify(still));
check('standing still counts nothing', still.reps, 0);

// A tiny fidget is not a rep either.
const fidget = run('generic', (k) => pose({ knee: 0.06 * k }), 10);
console.log('generic / tiny fidget   ->', JSON.stringify(fidget));
check('a small fidget counts nothing', fidget.reps, 0);

// --- the generic hold ------------------------------------------------------
const hold = run('generic_hold', () => pose({ knee: 0.5 }), 1, { framesPerRep: 300 });
console.log('generic_hold / 10s      ->', JSON.stringify(hold));
check('times a ~10s hold (8-11s)', hold.reps >= 8 && hold.reps <= 11, true);

// --- routing ---------------------------------------------------------------
const route = (n) => trackerForExercise(n) || fallbackTracker(n);
check('Goblet Squat keeps its own tracker', route('Goblet Squat'), 'squat');
// These two now have real trackers (see below) - no longer generic.
check('Single-Leg Hip Thrust is form-checked', route('Single-Leg Hip Thrust'), 'single_leg_glute_bridge');
check('Bird-Dog is form-checked', route('Bird-Dog'), 'bird_dog');
check('Glute Bridge March is rep-counted', route('Glute Bridge March'), 'generic');
check('Side Plank is timed', route('Side Plank'), 'generic_hold');
check('Plank keeps its own tracker', route('Plank'), 'plank');
check('"Dead Hang 30s" is timed', route('Dead Hang 30s'), 'generic_hold');
check('squat is form-checked', isFormChecked('squat'), true);
check('generic is NOT form-checked', isFormChecked('generic'), false);
check('generic_hold is NOT form-checked', isFormChecked('generic_hold'), false);

// --- wrong-exercise guard --------------------------------------------------
// The reported bug: a hip-thrust step counted squats as hip thrusts. The
// generic counter cannot know the movement, but the exercise's NAME says
// which way up it should be done, and standing is not lying down.
check('hip thrust expects the floor', expectedPosture('Single-Leg Hip Thrust'), 'floor');
check('squat expects standing', expectedPosture('Goblet Squat'), 'upright');
check('glute bridge march expects the floor', expectedPosture('Glute Bridge March'), 'floor');
check('bird-dog expects the floor', expectedPosture('Bird-Dog'), 'floor');
check('a truly unknown name is ungated', expectedPosture('Zottman Thingummy'), null);
// observedPosture takes a resolved body side, not the raw landmark array.
const side = (lm) => ({ shoulder: lm[L.shoulder], elbow: lm[L.elbow], wrist: lm[L.wrist], hip: lm[L.hip], knee: lm[L.knee], ankle: lm[L.ankle] });
check('standing reads as upright', observedPosture(side(pose({ knee: 0 }))), 'upright');
check('a deep squat still reads as upright', observedPosture(side(pose({ knee: 1 }))), 'upright');

// Standing squats, while the step says hip thrust: must count NOTHING.
const wrong = run('generic', (k) => pose({ knee: k }), 10, { name: 'Single-Leg Hip Thrust' });
console.log('squats during a hip-thrust step ->', JSON.stringify(wrong));
check('wrong exercise counts no reps', wrong.reps, 0);

// The same squats, correctly named: still counted, so the guard has not just
// broken the counter.
const right = run('generic', (k) => pose({ knee: k }), 10, { name: 'Goblet Squat Variation' });
console.log('squats during a squat step    ->', JSON.stringify(right));
check('right exercise still counts (>=7)', right.reps >= 7, true);

// An exercise the name can't place must not be refused.
const ungated = run('generic', (k) => pose({ knee: k }), 10, { name: 'Zottman Thingummy' });
check('ungated exercise still counts (>=7)', ungated.reps >= 7, true);

// A plank "held" while standing must not bank seconds either.
const standingPlank = run('generic_hold', () => pose({ knee: 0 }), 1, { framesPerRep: 300, name: 'Side Plank' });
console.log('standing during a plank hold  ->', JSON.stringify(standingPlank));
check('wrong posture times nothing', standingPlank.reps, 0);

// --- new exercises: single_leg_glute_bridge, mountain_climber, bird_dog, superman
// Not meant to look anatomically real - just to drive the chosen joint angle
// through the exact value this test wants, so the pure counting math (not
// the geometry) is what gets checked.
const vsub = (a, b) => ({ x: a.x - b.x, y: a.y - b.y, z: a.z - b.z });
const vlen = (v) => Math.hypot(v.x, v.y, v.z);
const unit = (v) => { const l = vlen(v) || 1; return { x: v.x / l, y: v.y / l, z: v.z / l }; };

// Given two already-placed points (a, vertex), returns where `c` must go so
// jointAngle(a, vertex, c) === angleDeg exactly.
function solveThirdPoint(a, vertex, angleDeg) {
  const u = unit(vsub(a, vertex));
  const arbitrary = Math.abs(u.y) < 0.9 ? { x: 0, y: 1, z: 0 } : { x: 1, y: 0, z: 0 };
  const dot = arbitrary.x * u.x + arbitrary.y * u.y + arbitrary.z * u.z;
  const raw = { x: arbitrary.x - dot * u.x, y: arbitrary.y - dot * u.y, z: arbitrary.z - dot * u.z };
  const perp = unit(raw);
  const rad = (angleDeg * Math.PI) / 180;
  return {
    x: vertex.x + Math.cos(rad) * u.x + Math.sin(rad) * perp.x,
    y: vertex.y + Math.cos(rad) * u.y + Math.sin(rad) * perp.y,
    z: vertex.z + Math.cos(rad) * u.z + Math.sin(rad) * perp.z,
  };
}
function blankBody() { return Array.from({ length: 33 }, () => ({ x: 0, y: 0, z: 0, visibility: 1 })); }

// Single-leg bridge: identical math to glute_bridge (same rest-to-peak hip
// angle sweep), so if glute_bridge is trusted in production, this is too.
function bridgePose(angleDeg) {
  // Lying down: shoulder and hip at the same height, separated along x, so
  // the torso line reads as horizontal (lean ~90) rather than standing (~0).
  const lm = blankBody();
  const hip = { x: 0, y: 0, z: 0 };
  const shoulder = { x: -1, y: 0, z: 0 };
  lm[L.hip] = { ...hip, visibility: 1 };
  lm[L.shoulder] = { ...shoulder, visibility: 1 };
  lm[L.knee] = { ...solveThirdPoint(shoulder, hip, angleDeg), visibility: 1 };
  return lm;
}
// 20+ frames flat at rest first, matching the real "hold still before you
// start" instruction this tracker's setup text gives - romCal calibrates off
// exactly those frames.
const bridgeSweep = run('single_leg_glute_bridge', (k) => bridgePose(135 + 33 * k), 10, { warmup: 25 });
console.log('single-leg bridge, 10 clean reps ->', JSON.stringify(bridgeSweep));
check('single-leg bridge counts most of 10 (>=7)', bridgeSweep.reps >= 7, true);

// Mountain climber: one knee driven in while the other stays extended, in a
// plank. min(L,R) is the production formula; built here by hand instead of
// going through createTracker so both knees are visible at once.
function climberPose(activeDeg) {
  const lm = blankBody();
  lm[L.shoulder] = { x: -0.18, y: 0, z: 0, visibility: 1 };
  lm[R.shoulder] = { x: 0.18, y: 0, z: 0, visibility: 1 };
  lm[L.hip] = { x: -0.18, y: 0, z: -0.8, visibility: 1 };
  lm[R.hip] = { x: 0.18, y: 0, z: -0.8, visibility: 1 };
  const restKnee = { x: -0.18, y: 0, z: -1.2 };
  lm[L.knee] = { ...restKnee, visibility: 1 };
  lm[L.ankle] = { ...solveThirdPoint(lm[L.hip], restKnee, 175), visibility: 1 }; // static leg, extended
  const workKnee = { x: 0.18, y: 0, z: -1.2 };
  lm[R.knee] = { ...workKnee, visibility: 1 };
  lm[R.ankle] = { ...solveThirdPoint(lm[R.hip], workKnee, activeDeg), visibility: 1 };
  return lm;
}
const climberTr = createTracker('mountain_climber');
let ct = 0, climberOut;
for (let r = 0; r < 10; r++) {
  for (let f = 0; f < 30; f++) {
    const k = (1 - Math.cos((2 * Math.PI * f) / 30)) / 2;
    climberOut = climberTr.update(climberPose(175 - 90 * k), ct);
    ct += 33;
  }
}
const climber = { ...climberTr.summary(), status: climberOut.status };
console.log('mountain climber, 10 clean reps  ->', JSON.stringify(climber));
check('mountain climber counts most of 10 (>=7)', climber.reps >= 7, true);

// Bird-dog: one hip opening from ~95 (tabletop) to ~170 (leg extended back)
// while the other three limbs stay at rest, so the max() in production code
// is unambiguously this one.
function birdDogPose(hipDeg) {
  const lm = blankBody();
  const restAngle = 95;
  const hipR = { x: 0.18, y: 0, z: -0.8 };
  const shoulderR = { x: 0.18, y: -1, z: -0.8 };
  lm[R.hip] = { ...hipR, visibility: 1 }; lm[R.shoulder] = { ...shoulderR, visibility: 1 };
  const hipL = { x: -0.18, y: 0, z: -0.8 };
  const shoulderL = { x: -0.18, y: -1, z: -0.8 };
  lm[L.hip] = { ...hipL, visibility: 1 }; lm[L.shoulder] = { ...shoulderL, visibility: 1 };
  lm[L.elbow] = { ...solveThirdPoint(hipL, shoulderL, restAngle), visibility: 1 };
  lm[R.elbow] = { ...solveThirdPoint(hipR, shoulderR, restAngle), visibility: 1 };
  lm[L.knee] = { ...solveThirdPoint(shoulderL, hipL, restAngle), visibility: 1 };
  // The active one: right hip, opening from tabletop toward extended.
  lm[R.knee] = { ...solveThirdPoint(shoulderR, hipR, hipDeg), visibility: 1 };
  return lm;
}
const dogTr = createTracker('bird_dog');
let dt = 0, dogOut;
for (let r = 0; r < 10; r++) {
  for (let f = 0; f < 30; f++) {
    const k = (1 - Math.cos((2 * Math.PI * f) / 30)) / 2;
    dogOut = dogTr.update(birdDogPose(95 + 75 * k), dt);
    dt += 33;
  }
}
const dog = { ...dogTr.summary(), status: dogOut.status };
console.log('bird-dog, 10 clean reps          ->', JSON.stringify(dog));
check('bird-dog counts most of 10 (>=7)', dog.reps >= 7, true);

// Superman: shoulder-hip-knee opening from flat (~180) through a small arch
// (~160) and back - a much shorter sweep than the others, matching its
// genuinely small range of motion.
function supermanPose(angleDeg) {
  // Lying face-down: same height correction as bridgePose, see above.
  const lm = blankBody();
  const hip = { x: 0, y: 0, z: 0 };
  const shoulder = { x: -1, y: 0, z: 0 };
  lm[L.hip] = { ...hip, visibility: 1 };
  lm[L.shoulder] = { ...shoulder, visibility: 1 };
  lm[L.knee] = { ...solveThirdPoint(shoulder, hip, angleDeg), visibility: 1 };
  return lm;
}
const supermanTr = createTracker('superman');
let st = 0, supermanOut;
for (let r = 0; r < 10; r++) {
  for (let f = 0; f < 30; f++) {
    const k = (1 - Math.cos((2 * Math.PI * f) / 30)) / 2;
    supermanOut = supermanTr.update(supermanPose(180 - 25 * k), st);  // overshoots depthAt(160) with margin
    st += 33;
  }
}
const superman = { ...supermanTr.summary(), status: supermanOut.status };
console.log('superman, 10 clean reps          ->', JSON.stringify(superman));
check('superman counts most of 10 (>=7)', superman.reps >= 7, true);

// Routing: each new name reaches its new tracker, and existing names are untouched.
check('"Single-Leg Hip Thrust" routes to the new tracker', route('Single-Leg Hip Thrust'), 'single_leg_glute_bridge');
check('"One-Leg Glute Bridge" routes to the new tracker', route('One-Leg Glute Bridge'), 'single_leg_glute_bridge');
check('a two-leg hip thrust is unaffected', route('Barbell Hip Thrust'), 'glute_bridge');
check('marching bridge stays a fallback (different rep shape)', route('Marching Glute Bridge'), 'generic');
check('"Mountain Climbers" routes to the new tracker', route('Mountain Climbers'), 'mountain_climber');
check('"Bird-Dog" routes to the new tracker', route('Bird-Dog'), 'bird_dog');
check('"Superman" routes to the new tracker', route('Superman'), 'superman');
check('mountain climber is form-checked', isFormChecked('mountain_climber'), true);
check('bird-dog is form-checked', isFormChecked('bird_dog'), true);
check('superman is form-checked', isFormChecked('superman'), true);
check('single-leg bridge is form-checked', isFormChecked('single_leg_glute_bridge'), true);

console.log(failures ? `\n${failures} FAILED` : '\nall passed');
process.exit(failures ? 1 : 0);
