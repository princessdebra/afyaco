// Exercise analysis engine: turns pose landmarks into joint angles, a rep
// count and form feedback. Pure logic with no camera or DOM, so it can be
// tested with synthetic poses. Input is MediaPipe *world* landmarks (metres,
// y pointing down), which makes joint angles independent of camera angle.

const L = { shoulder: 11, elbow: 13, wrist: 15, hip: 23, knee: 25, ankle: 27 };
const R = { shoulder: 12, elbow: 14, wrist: 16, hip: 24, knee: 26, ankle: 28 };

const sub = (a, b) => ({ x: a.x - b.x, y: a.y - b.y, z: a.z - b.z });
const len = (v) => Math.hypot(v.x, v.y, v.z);
const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, z: (a.z + b.z) / 2 });
const deg = (rad) => (rad * 180) / Math.PI;

export function jointAngle(a, b, c) {
  const u = sub(a, b);
  const v = sub(c, b);
  const d = len(u) * len(v);
  if (!d) return 180;
  return deg(Math.acos(Math.min(1, Math.max(-1, (u.x * v.x + u.y * v.y + u.z * v.z) / d))));
}

// 0 = upright, 90 = horizontal.
function leanFromVertical(top, bottom) {
  const v = sub(top, bottom);
  return deg(Math.acos(Math.min(1, Math.abs(v.y) / (len(v) || 1))));
}

const vis = (p) => (p.visibility == null ? 1 : p.visibility);

function bodySide(lm) {
  const score = (s) => Object.values(s).reduce((t, i) => t + vis(lm[i]), 0);
  const side = score(L) >= score(R) ? L : R;
  return Object.fromEntries(Object.entries(side).map(([k, i]) => [k, lm[i]]));
}

function facingCamera(lm) {
  const s = sub(lm[L.shoulder], lm[R.shoulder]);
  return Math.abs(s.x) > Math.abs(s.z);
}

// Many exercises are one joint angle travelling from a rest value to a peak
// value and back. rom() maps that travel onto the scale the rep counter
// uses (170 = at rest, 90 = at the peak), so they all share one set of
// thresholds: a rep starts ~30% of the way, and counts at ~90%.
const ROM = { topAt: 160, startAt: 145, depthAt: 100 };
const rom = (raw, rest, peak) => 170 - 80 * Math.min(1.3, Math.max(-0.2, (raw - rest) / (peak - rest)));

// Rest positions differ between people and setups, so the first ~20 frames
// calibrate the member's own rest angle. If they were already moving, the
// textbook value is used instead.
function romCal(mem, raw, restDefault, peak) {
  if (mem.n == null) { mem.n = 0; mem.sum = 0; }
  if (mem.n < 20) { mem.n += 1; mem.sum += raw; mem.rest = mem.sum / mem.n; return 170; }
  const rest = Math.abs(peak - mem.rest) < 0.6 * Math.abs(peak - restDefault) ? restDefault : mem.rest;
  return rom(raw, rest, peak);
}

export const EXERCISES = {
  squat: {
    label: 'Squat',
    setup: 'Stand side-on or facing the camera, whole body in frame.',
    joints: ['shoulder', 'hip', 'knee', 'ankle'],
    topAt: 160, startAt: 145, depthAt: 105,
    shallowCue: "Lower your hips a little further — that one didn't count.",
    limits: 'Knee tracking is only checked when you face the camera.',
    measure(lm, b) {
      const primary = jointAngle(b.hip, b.knee, b.ankle);
      const checks = [];
      if (primary < 145) {
        const bothLegs = [L.knee, R.knee, L.ankle, R.ankle].every((i) => vis(lm[i]) > 0.6);
        if (facingCamera(lm) && bothLegs) {
          const knees = Math.abs(lm[L.knee].x - lm[R.knee].x);
          const ankles = Math.abs(lm[L.ankle].x - lm[R.ankle].x);
          checks.push({ key: 'knees_in', bad: ankles > 0.1 && knees < 0.7 * ankles, cue: 'Your knees are moving inward. Keep them in line with your toes.' });
        }
        const lean = leanFromVertical(mid(lm[L.shoulder], lm[R.shoulder]), mid(lm[L.hip], lm[R.hip]));
        checks.push({ key: 'forward_lean', bad: lean > 58, cue: 'Your torso is leaning too far forward. Brace your core and lift your chest.' });
      }
      return { primary, active: true, checks };
    },
  },
  pushup: {
    label: 'Push-up',
    setup: 'Place the camera side-on at floor level, whole body in frame.',
    joints: ['shoulder', 'elbow', 'wrist', 'hip', 'ankle'],
    topAt: 150, startAt: 135, depthAt: 100,
    shallowCue: "Lower your chest further — that one didn't count.",
    limits: 'Elbow flare cannot be judged from a side view.',
    measure(lm, b) {
      const primary = jointAngle(b.shoulder, b.elbow, b.wrist);
      const active = leanFromVertical(b.shoulder, b.ankle) > 60;
      const line = jointAngle(b.shoulder, b.hip, b.ankle);
      const sagging = b.hip.y > (b.shoulder.y + b.ankle.y) / 2;
      return {
        primary, active, idleCue: 'Get into a push-up position to start.',
        checks: [
          { key: 'hips_sagging', bad: line < 157 && sagging, cue: 'Your hips are dropping. Tighten your core and keep a straight line.' },
          { key: 'hips_high', bad: line < 157 && !sagging, cue: 'Your hips are too high. Lower them into a straight line.' },
        ],
      };
    },
  },
  deadlift: {
    label: 'Deadlift',
    setup: 'Place the camera side-on, whole body and the bar in frame.',
    joints: ['shoulder', 'wrist', 'hip', 'knee', 'ankle'],
    topAt: 160, startAt: 145, depthAt: 125,
    shallowCue: "Hinge further at the hips — that one didn't count.",
    needsOutline: true,
    limits: 'Back rounding is an estimate from your outline and joints. It needs a true side-on view and fitted clothing, and it is not a substitute for a trainer checking your back.',
    measure(lm, b, extra, mem) {
      const primary = jointAngle(b.shoulder, b.hip, b.knee);
      const checks = [];
      // Back rounding uses two independent signals that must agree:
      //  - joints: a flexed spine is shorter end to end, so the shoulder-hip
      //    distance drops below its standing length;
      //  - outline: the back edge of the silhouette bulges away from the
      //    shoulder-hip line more than it does when standing.
      // Both are compared with the member's own standing baseline, which
      // absorbs body shape and clothing.
      const torso = len(sub(b.shoulder, b.hip));
      if (primary > 160) {
        mem.torso = mem.torso ? 0.9 * mem.torso + 0.1 * torso : torso;
        if (extra?.bulge != null) mem.bulge = mem.bulge == null ? extra.bulge : 0.9 * mem.bulge + 0.1 * extra.bulge;
      }
      if (primary < 145 && mem.torso && mem.bulge != null && extra?.bulge != null) {
        const shortening = 1 - torso / mem.torso;
        const bulging = extra.bulge - mem.bulge;
        checks.push({ key: 'back_rounding', bad: bulging > 0.04 && shortening > 0.05, cue: 'Your back may be rounding. Lower the weight, brace your core and keep your chest up.' });
      }
      if (primary < 145) {
        checks.push({ key: 'squatting', bad: jointAngle(b.hip, b.knee, b.ankle) < 85, cue: 'Push your hips back — this is turning into a squat.' });
        const drift = Math.hypot(b.wrist.x - b.ankle.x, b.wrist.z - b.ankle.z);
        checks.push({ key: 'bar_away', bad: drift > 0.32, cue: 'Keep the bar close to your legs.' });
      }
      return { primary, active: true, checks };
    },
  },
  lunge: {
    label: 'Lunge',
    setup: 'Stand side-on to the camera, whole body in frame.',
    joints: ['shoulder', 'hip', 'knee', 'ankle'],
    topAt: 155, startAt: 140, depthAt: 112,
    shallowCue: "Drop your back knee lower — that one didn't count.",
    limits: 'Front-knee position over the toes is not checked.',
    measure(lm) {
      const primary = Math.min(jointAngle(lm[L.hip], lm[L.knee], lm[L.ankle]), jointAngle(lm[R.hip], lm[R.knee], lm[R.ankle]));
      const lean = leanFromVertical(mid(lm[L.shoulder], lm[R.shoulder]), mid(lm[L.hip], lm[R.hip]));
      return { primary, active: true, checks: [{ key: 'lunge_lean', bad: primary < 140 && lean > 35, cue: 'Keep your chest up and your torso upright.' }] };
    },
  },
  bench: {
    label: 'Bench press',
    setup: 'Place the camera side-on to the bench, body and arms in frame.',
    joints: ['shoulder', 'elbow', 'wrist', 'hip'],
    topAt: 155, startAt: 140, depthAt: 100,
    shallowCue: "Lower the bar closer to your chest — that one didn't count.",
    limits: 'Bar path and elbow flare cannot be judged reliably from one camera. Always use a spotter for heavy sets.',
    measure(lm, b) {
      const primary = jointAngle(b.shoulder, b.elbow, b.wrist);
      const active = leanFromVertical(b.shoulder, b.hip) > 55 && b.wrist.y < b.shoulder.y;
      const checks = [];
      if ([L.elbow, R.elbow, L.wrist, R.wrist].every((i) => vis(lm[i]) > 0.6)) {
        const left = jointAngle(lm[L.shoulder], lm[L.elbow], lm[L.wrist]);
        const right = jointAngle(lm[R.shoulder], lm[R.elbow], lm[R.wrist]);
        checks.push({ key: 'uneven_press', bad: Math.abs(left - right) > 25, cue: 'You are pressing unevenly. Keep the bar level.' });
      }
      return { primary, active, idleCue: 'Lie back and hold the bar above your chest to start.', checks };
    },
  },
  shoulder_press: {
    label: 'Shoulder press',
    setup: 'Stand or sit side-on or facing the camera, arms fully in frame overhead.',
    joints: ['shoulder', 'elbow', 'wrist', 'hip'],
    topAt: 155, startAt: 140, depthAt: 100,
    shallowCue: "Bring the weights down to shoulder height — that one didn't count.",
    limits: 'Wrist position is not checked.',
    measure(lm, b) {
      const lean = leanFromVertical(b.shoulder, b.hip);
      return {
        primary: jointAngle(b.shoulder, b.elbow, b.wrist), active: lean < 45,
        idleCue: 'Stand or sit upright to start.',
        checks: [{ key: 'press_lean', bad: lean > 20, cue: 'Avoid leaning back. Brace your core and keep your ribs down.' }],
      };
    },
  },
  curl: {
    label: 'Biceps curl',
    setup: 'Stand side-on to the camera, working arm nearest the camera.',
    joints: ['shoulder', 'elbow', 'wrist', 'hip'],
    topAt: 150, startAt: 135, depthAt: 65,
    shallowCue: "Curl all the way up — that one didn't count.",
    limits: 'Only the arm nearest the camera is tracked.',
    measure(lm, b) {
      const primary = jointAngle(b.shoulder, b.elbow, b.wrist);
      const lean = leanFromVertical(b.shoulder, b.hip);
      return {
        primary, active: lean < 45, idleCue: 'Stand upright to start.',
        checks: [
          { key: 'curl_swing', bad: primary < 135 && lean > 20, cue: "Don't swing your body. Use a lighter weight and stay still." },
          { key: 'elbow_drift', bad: primary < 135 && leanFromVertical(b.shoulder, b.elbow) > 35, cue: 'Keep your elbows tucked by your sides.' },
        ],
      };
    },
  },
  glute_bridge: {
    label: 'Glute bridge / hip thrust',
    setup: 'Lie side-on to the camera, whole body in frame. Hold still for a second before you start.',
    joints: ['shoulder', 'hip', 'knee'], ...ROM,
    shallowCue: "Lift your hips higher, in line with your knees and shoulders — that one didn't count.",
    limits: 'Lower-back arching is not checked.',
    measure(lm, b, extra, mem) {
      return { primary: romCal(mem, jointAngle(b.shoulder, b.hip, b.knee), 135, 168), active: leanFromVertical(b.shoulder, b.hip) > 45, idleCue: 'Lie on your back with your knees bent to start.', checks: [] };
    },
  },
  // Same hip-flexion-to-extension motion as glute_bridge, one leg at a time.
  // Previously refused entirely (trackerForExercise returned null for any
  // "single-leg" variant) because one leg working rather than two changes the
  // form, not because the angle math stopped applying — it doesn't need to.
  single_leg_glute_bridge: {
    label: 'Single-leg glute bridge / hip thrust',
    setup: 'Lie side-on to the camera with your working leg nearest it, knee bent and foot planted. Hold still for a second before you start.',
    joints: ['shoulder', 'hip', 'knee'], ...ROM,
    shallowCue: "Lift your hips higher, in line with your knee and shoulder — that one didn't count.",
    limits: 'Only the side nearest the camera is tracked, and lower-back arching is not checked.',
    measure(lm, b, extra, mem) {
      return { primary: romCal(mem, jointAngle(b.shoulder, b.hip, b.knee), 135, 168), active: leanFromVertical(b.shoulder, b.hip) > 45, idleCue: 'Lie on your back, working knee bent and foot planted, to start.', checks: [] };
    },
  },
  situp: {
    label: 'Sit-up',
    setup: 'Lie side-on to the camera, whole body in frame. Hold still for a second before you start.',
    joints: ['shoulder', 'hip', 'knee'], ...ROM,
    shallowCue: "Come all the way up — that one didn't count.",
    limits: 'Neck pulling is not checked. Crunches move too little to count reliably.',
    measure(lm, b, extra, mem) {
      return { primary: romCal(mem, leanFromVertical(b.shoulder, b.hip), 85, 35), active: true, checks: [] };
    },
  },
  leg_raise: {
    label: 'Leg raise',
    setup: 'Lie (or hang) side-on to the camera, whole body in frame. Hold still for a second before you start.',
    joints: ['shoulder', 'hip', 'knee', 'ankle'], ...ROM,
    shallowCue: "Raise your legs higher — that one didn't count.",
    limits: 'Lower-back lifting off the floor is not checked.',
    measure(lm, b, extra, mem) {
      const bent = jointAngle(b.hip, b.knee, b.ankle) < 140;
      return { primary: romCal(mem, jointAngle(b.shoulder, b.hip, b.knee), 170, 105), active: true, checks: [{ key: 'knees_bent', bad: bent, cue: 'Keep your legs straighter as you raise them.' }] };
    },
  },
  row: {
    label: 'Row',
    setup: 'Stand or sit side-on to the camera, working arm nearest the camera.',
    joints: ['shoulder', 'elbow', 'wrist', 'hip'], ...ROM,
    shallowCue: "Pull your elbow further back — that one didn't count.",
    limits: 'Back position and shoulder-blade movement are not checked.',
    measure(lm, b, extra, mem) {
      return { primary: romCal(mem, jointAngle(b.shoulder, b.elbow, b.wrist), 160, 85), active: true, checks: [] };
    },
  },
  pullup: {
    label: 'Pull-up / pulldown',
    setup: 'Face the camera or stand side-on, with your arms fully in frame overhead.',
    joints: ['shoulder', 'elbow', 'wrist'], ...ROM,
    shallowCue: "Pull until your hands reach shoulder height — that one didn't count.",
    limits: 'Swinging and shoulder position are not checked.',
    measure(lm, b, extra, mem) {
      return { primary: romCal(mem, jointAngle(b.shoulder, b.elbow, b.wrist), 160, 80), active: b.wrist.y < b.shoulder.y + 0.05, idleCue: 'Reach up and take hold of the bar to start.', checks: [] };
    },
  },
  dip: {
    label: 'Dip',
    setup: 'Place the camera side-on, with your upper body and arms in frame.',
    joints: ['shoulder', 'elbow', 'wrist'], ...ROM,
    shallowCue: "Lower until your elbows reach about 90° — that one didn't count.",
    limits: 'Shoulder position is not checked. Stop if your shoulders hurt.',
    measure(lm, b, extra, mem) {
      return { primary: romCal(mem, jointAngle(b.shoulder, b.elbow, b.wrist), 162, 95), active: b.wrist.y > b.shoulder.y, idleCue: 'Support yourself with straight arms to start.', checks: [] };
    },
  },
  tricep_extension: {
    label: 'Triceps extension / pushdown',
    setup: 'Stand side-on to the camera, working arm nearest the camera. Start with your elbows bent and hold still for a second.',
    joints: ['shoulder', 'elbow', 'wrist', 'hip'], ...ROM,
    shallowCue: "Straighten your arms fully — that one didn't count.",
    limits: 'Only the arm nearest the camera is tracked.',
    measure(lm, b, extra, mem) {
      return { primary: romCal(mem, jointAngle(b.shoulder, b.elbow, b.wrist), 85, 160), active: true, checks: [{ key: 'curl_swing', bad: leanFromVertical(b.shoulder, b.hip) > 30 && b.wrist.y > b.shoulder.y, cue: "Don't lean your body into it. Keep your torso still." }] };
    },
  },
  lateral_raise: {
    label: 'Lateral / front raise',
    setup: 'Face the camera for lateral raises, or stand side-on for front raises. Start with your arms down and hold still for a second.',
    joints: ['shoulder', 'elbow', 'hip'], ...ROM,
    shallowCue: "Raise your arms to shoulder height — that one didn't count.",
    limits: 'Shrugging is not checked.',
    measure(lm, b, extra, mem) {
      const raise = jointAngle(b.hip, b.shoulder, b.elbow);
      return {
        primary: romCal(mem, raise, 15, 80), active: leanFromVertical(b.shoulder, b.hip) < 45, idleCue: 'Stand upright to start.',
        checks: [
          { key: 'raise_high', bad: raise > 115, cue: 'Stop at shoulder height. Raising higher strains the shoulder.' },
          { key: 'curl_swing', bad: leanFromVertical(b.shoulder, b.hip) > 20, cue: "Don't swing your body. Use a lighter weight and stay still." },
        ],
      };
    },
  },
  jumping_jack: {
    label: 'Jumping jack',
    setup: 'Face the camera, whole body in frame with room for your arms overhead.',
    joints: ['shoulder', 'wrist', 'hip'], ...ROM,
    shallowCue: "Bring your arms all the way overhead — that one didn't count.",
    limits: 'Landing softness is not checked.',
    measure(lm, b, extra, mem) {
      return { primary: romCal(mem, jointAngle(b.hip, b.shoulder, b.wrist), 20, 140), active: true, checks: [] };
    },
  },
  leg_press: {
    label: 'Leg press',
    setup: 'Place the camera side-on to the machine, hips and legs in frame.',
    joints: ['hip', 'knee', 'ankle'], ...ROM,
    shallowCue: "Bring your knees further towards your chest — that one didn't count.",
    limits: 'Lower-back rounding at the bottom and knee lock-out are not checked.',
    measure(lm, b, extra, mem) {
      const knee = jointAngle(b.hip, b.knee, b.ankle);
      return { primary: romCal(mem, knee, 165, 100), active: true, checks: [] };
    },
  },
  plank: {
    label: 'Plank',
    hold: true,
    setup: 'Place the camera side-on at floor level, whole body in frame.',
    joints: ['shoulder', 'hip', 'ankle'], topAt: 0, startAt: 0, depthAt: 0,
    limits: 'Head position is not checked.',
    measure(lm, b) {
      const line = jointAngle(b.shoulder, b.hip, b.ankle);
      const sagging = b.hip.y > (b.shoulder.y + b.ankle.y) / 2;
      return {
        primary: line, active: leanFromVertical(b.shoulder, b.ankle) > 60, idleCue: 'Get into a plank to start the clock.',
        checks: [
          { key: 'hips_sagging', bad: line < 160 && sagging, cue: 'Your hips are dropping. Tighten your core and keep a straight line.' },
          { key: 'hips_high', bad: line < 160 && !sagging, cue: 'Your hips are too high. Lower them into a straight line.' },
        ],
      };
    },
  },
  wall_sit: {
    label: 'Wall sit',
    hold: true,
    setup: 'Stand side-on to the camera with your back against the wall, whole body in frame.',
    joints: ['shoulder', 'hip', 'knee', 'ankle'], topAt: 0, startAt: 0, depthAt: 0,
    limits: 'Knee position over the toes is not checked.',
    measure(lm, b) {
      const knee = jointAngle(b.hip, b.knee, b.ankle);
      return {
        primary: knee, active: knee < 135 && leanFromVertical(b.shoulder, b.hip) < 30, idleCue: 'Slide down the wall into a seated position to start the clock.',
        checks: [{ key: 'wall_sit_high', bad: knee > 112, cue: 'Slide down until your thighs are parallel to the floor.' }],
      };
    },
  },
  mountain_climber: {
    label: 'Mountain climber',
    setup: 'Place the camera side-on at floor level, in a plank position, whole body in frame.',
    joints: ['shoulder', 'hip', 'knee', 'ankle'],
    topAt: 155, startAt: 140, depthAt: 95,
    shallowCue: "Drive your knee further towards your chest — that one didn't count.",
    limits: 'Only one leg is followed at a time — whichever knee is more bent counts the rep.',
    measure(lm) {
      // The working leg alternates, so the rep is whichever knee is currently
      // most bent — same "min of two sides" pattern as lunge.
      const primary = Math.min(jointAngle(lm[L.hip], lm[L.knee], lm[L.ankle]), jointAngle(lm[R.hip], lm[R.knee], lm[R.ankle]));
      // Gated on shoulder-to-hip lean, not shoulder-to-ankle: the ankles are
      // exactly the part in motion here, so using them to judge "is this a
      // plank" would make the gate flicker with the rep itself.
      const active = leanFromVertical(mid(lm[L.shoulder], lm[R.shoulder]), mid(lm[L.hip], lm[R.hip])) > 55;
      return { primary, active, idleCue: 'Get into a plank position to start.', checks: [] };
    },
  },
  bird_dog: {
    label: 'Bird-dog',
    setup: 'Get on hands and knees, side-on to the camera, whole body in frame.',
    joints: ['shoulder', 'elbow', 'hip', 'knee'],
    topAt: 75, startAt: 60, depthAt: 20,
    shallowCue: "Extend your arm and leg further — that one didn't count.",
    limits: "Only whichever limb is extending furthest is followed, and the engine can't check that the opposite arm and leg move together.",
    measure(lm) {
      // At rest (hands and knees under the body) each hip and shoulder joint
      // sits near a right angle; the limb currently reaching out opens
      // toward a straight line. Taking the most-open of all four catches
      // whichever side is moving, whichever side that is.
      const hipL = jointAngle(lm[L.shoulder], lm[L.hip], lm[L.knee]);
      const hipR = jointAngle(lm[R.shoulder], lm[R.hip], lm[R.knee]);
      const armL = jointAngle(lm[L.hip], lm[L.shoulder], lm[L.elbow]);
      const armR = jointAngle(lm[R.hip], lm[R.shoulder], lm[R.elbow]);
      const extension = Math.max(hipL, hipR, armL, armR);
      return { primary: 180 - extension, active: true, idleCue: 'Get onto hands and knees to start.', checks: [] };
    },
  },
  superman: {
    label: 'Superman',
    setup: 'Lie face-down, side-on to the camera, whole body in frame.',
    joints: ['shoulder', 'hip', 'knee'],
    // The real range of motion here is small — a few degrees of arch — so the
    // thresholds sit close together rather than spanning a wide angle range.
    topAt: 178, startAt: 172, depthAt: 160,
    shallowCue: "Lift your chest and legs a little higher — that one didn't count.",
    limits: 'The lift is small by nature; only a clear, held lift is counted.',
    measure(lm, b) {
      return {
        primary: jointAngle(b.shoulder, b.hip, b.knee), active: leanFromVertical(b.shoulder, b.hip) > 55,
        idleCue: 'Lie face-down with arms and legs extended to start.', checks: [],
      };
    },
  },

  // ---- fallbacks for movements the engine has no specific rules for ------
  // Every exercise above is a hand-written rep detector: its thresholds and
  // form checks only hold for that one movement, which is why
  // trackerForExercise() refuses variants it would judge wrongly (a
  // single-leg hip thrust is not a hip thrust as far as those angles go).
  // These two keep such exercises on camera anyway — counted and timed, but
  // honestly NOT form-checked. `formChecked: false` is what the UI reads to
  // say so rather than implying a correctness judgement nobody made.
  generic: {
    label: 'Exercise',
    formChecked: false,
    setup: 'Keep your whole body in frame — side-on usually works best.',
    joints: ['shoulder', 'hip', 'knee'],
    topAt: 160, startAt: 145, depthAt: 105,
    shallowCue: "That one didn't travel as far as your others — not counted.",
    limits: "This movement isn't one the coach has specific rules for, so it counts your reps but can't judge your form.",
    measure(lm, b, extra, mem) {
      return genericRep(b, mem);
    },
  },
  generic_hold: {
    label: 'Hold (reps = seconds held)',
    formChecked: false,
    hold: true,
    setup: 'Get into position with your whole body in frame; the clock starts on its own.',
    joints: ['shoulder', 'hip', 'knee'],
    limits: "This hold isn't one the coach has specific rules for, so it times you but can't judge your position.",
    measure(lm, b, extra, mem) {
      // Same guard as the rep counter: a plank timed while standing around is
      // not a plank. active:false pauses the clock rather than banking it.
      const want = expectedPosture(mem.exerciseName);
      const got = observedPosture(b);
      if (want && got && got !== want) {
        mem.wrongFrames = (mem.wrongFrames || 0) + 1;
        if (mem.wrongFrames >= GENERIC_WRONG_FRAMES) {
          return {
            primary: 0, active: false, checks: [],
            idleCue: `That doesn't look like ${mem.exerciseName || 'the hold'} — the clock is paused until you're in position.`,
          };
        }
      } else {
        mem.wrongFrames = 0;
      }
      return { primary: 0, active: true, checks: [] };
    },
  },
};

// ---- the generic rep counter ----------------------------------------------
// Without knowing the exercise, the one thing that is still true is that a
// rep is a movement out and back. So: watch several body signals at once,
// learn which one actually swings during this member's first few seconds of
// work, and count that one's cycles. Everything downstream (the rep
// threshold, the shallow-rep rule) is unchanged — this only has to produce
// `primary` on the same 170-at-rest / 90-at-peak scale the others use.

const GENERIC_CAL_FRAMES = 45;   // ~1.5s at 30fps to see the shape of the movement
const GENERIC_MIN_RANGE = 16;    // below this the "movement" is just tracking noise
const GENERIC_WRONG_FRAMES = 24; // ~0.8s in the wrong posture before we say so

// The generic counter counts ANY repetitive movement, which means squats done
// during a hip-thrust step get counted as hip thrusts. It can't know what the
// movement is — but the exercise's NAME says which way up it should be done,
// and that single fact separates most wrong-exercise cases from right ones.
// Only clear-cut words are listed: an exercise this can't place is left
// ungated rather than guessed at and wrongly refused.
const FLOOR_EXERCISES = /thrust|bridge|sit[ -]?up|crunch|plank|push[ -]?up|press[ -]?up|bird[ -]?dog|mountain climber|dead ?bug|superman|clam|hip raise|floor press|leg raise|flutter|scissor|cobra|child'?s pose|glute kickback|donkey kick/;
const UPRIGHT_EXERCISES = /squat|lunge|dead ?lift|good morning|shoulder press|overhead press|military press|curl|lateral raise|front raise|upright row|calf raise|step[ -]?up|jumping jack|star jump|pull[ -]?up|chin[ -]?up|kettlebell swing|wall sit|thruster|clean|snatch|farmer/;

// Which way up an exercise is done, from its name. null = can't tell, so no gate.
export function expectedPosture(name) {
  const n = (name || '').toLowerCase();
  if (!n) return null;
  // Checked first: "hip thrust" contains neither, but "glute bridge march"
  // and "squat thrust" would both match if order were reversed.
  if (FLOOR_EXERCISES.test(n)) return 'floor';
  if (UPRIGHT_EXERCISES.test(n)) return 'upright';
  return null;
}

// Coarse, and deliberately so: upright vs lying/propped. The band between is
// reported as unknown so a transition never triggers a correction.
export function observedPosture(b) {
  const lean = leanFromVertical(b.shoulder, b.hip);
  if (lean < 40) return 'upright';
  if (lean > 62) return 'floor';
  return null;
}

function genericSignals(b) {
  const torso = len(sub(b.shoulder, b.hip)) || 1;
  // Angles in degrees; distances scaled by torso length so they land in a
  // comparable range and the pick isn't decided by units.
  return {
    knee: jointAngle(b.hip, b.knee, b.ankle),
    elbow: jointAngle(b.shoulder, b.elbow, b.wrist),
    hip: jointAngle(b.shoulder, b.hip, b.knee),
    lean: leanFromVertical(b.shoulder, b.hip),
    wrist_height: ((b.shoulder.y - b.wrist.y) / torso) * 90,
    hip_height: ((b.ankle.y - b.hip.y) / torso) * 90,
  };
}

export function genericRep(b, mem) {
  const now = genericSignals(b);
  if (!mem.seen) { mem.seen = {}; mem.frames = 0; mem.wrongFrames = 0; }

  // Doing the wrong exercise entirely? Say so, and count nothing. active:false
  // makes the tracker drop any rep in progress, so a set can't quietly fill up
  // with the wrong movement.
  const want = expectedPosture(mem.exerciseName);
  const got = observedPosture(b);
  if (want && got && got !== want) {
    mem.wrongFrames = (mem.wrongFrames || 0) + 1;
    if (mem.wrongFrames >= GENERIC_WRONG_FRAMES) {
      const name = mem.exerciseName || 'this exercise';
      return {
        primary: 170, active: false, checks: [],
        idleCue: want === 'floor'
          ? `That doesn't look like ${name} — it's done lying down or propped on the floor. Nothing is being counted.`
          : `That doesn't look like ${name} — it's done standing. Nothing is being counted.`,
      };
    }
  } else if (mem.wrongFrames) {
    mem.wrongFrames = 0;
  }

  mem.frames += 1;
  for (const [k, v] of Object.entries(now)) {
    if (!Number.isFinite(v)) continue;
    const seen = mem.seen[k] || (mem.seen[k] = { min: v, max: v, first: v });
    seen.min = Math.min(seen.min, v);
    seen.max = Math.max(seen.max, v);
  }

  // Still learning: report "at rest" so nothing is counted from a half-seen
  // movement, and say so rather than looking broken.
  if (mem.frames < GENERIC_CAL_FRAMES) {
    return { primary: 170, active: true, checks: [], idleCue: 'Start your reps — I’m learning this movement.' };
  }

  // The signal that swung the most is the one doing the exercise. Picked once
  // and then kept, so the count can't jump to a different joint mid-set.
  if (!mem.key) {
    let best = null;
    for (const [k, seen] of Object.entries(mem.seen)) {
      const range = seen.max - seen.min;
      if (!best || range > best.range) best = { key: k, range };
    }
    if (!best || best.range < GENERIC_MIN_RANGE) {
      // Keep watching: they may not have started yet.
      return { primary: 170, active: true, checks: [], idleCue: 'Start your reps — I’m learning this movement.' };
    }
    mem.key = best.key;
  }

  const seen = mem.seen[mem.key];
  // Rest is whichever end of the travel they began at; the far end is the peak.
  const rest = Math.abs(seen.first - seen.max) < Math.abs(seen.first - seen.min) ? seen.max : seen.min;
  const peak = rest === seen.max ? seen.min : seen.max;
  if (Math.abs(peak - rest) < GENERIC_MIN_RANGE) {
    return { primary: 170, active: true, checks: [], idleCue: 'Start your reps — I’m learning this movement.' };
  }
  return { primary: rom(now[mem.key], rest, peak), active: true, checks: [] };
}

// Only these are told apart by auto-detect; the rest are tracked when the
// member picks them or a plan names them.
export const AUTO_DETECTABLE = ['squat', 'pushup', 'deadlift', 'lunge', 'bench', 'shoulder_press', 'curl'];

export const ISSUE_LABELS = {
  knees_in: 'knees moving inward', forward_lean: 'leaning too far forward',
  hips_sagging: 'hips dropping', hips_high: 'hips too high',
  back_rounding: 'back possibly rounding', squatting: 'bending the knees instead of hinging', bar_away: 'bar drifting away from the legs',
  lunge_lean: 'torso leaning in the lunge', uneven_press: 'pressing unevenly', press_lean: 'leaning back while pressing',
  curl_swing: 'swinging the body', elbow_drift: 'elbows drifting forward',
  knees_bent: 'knees bending', raise_high: 'raising above shoulder height',
  wall_sit_high: 'sitting too high',
};

// Works out which exercise is being performed from ~4 s of movement: which
// joints are moving, whether the body is upright or horizontal, where the
// hands are, and whether the feet are split. Returns null when unsure.
export function createClassifier() {
  const win = [];
  const range = (k) => Math.max(...win.map((f) => f[k])) - Math.min(...win.map((f) => f[k]));
  return {
    push(world, t) {
      if (!world) return;
      const b = bodySide(world);
      win.push({
        t,
        knee: Math.min(jointAngle(world[L.hip], world[L.knee], world[L.ankle]), jointAngle(world[R.hip], world[R.knee], world[R.ankle])),
        hip: jointAngle(b.shoulder, b.hip, b.knee),
        elbow: jointAngle(b.shoulder, b.elbow, b.wrist),
        lean: leanFromVertical(mid(world[L.shoulder], world[R.shoulder]), mid(world[L.hip], world[R.hip])),
        hand: b.wrist.y - b.shoulder.y, // negative = hand above the shoulder
        split: Math.hypot(world[L.ankle].x - world[R.ankle].x, world[L.ankle].z - world[R.ankle].z),
      });
      while (win[0].t < t - 4000) win.shift();
    },
    decide() {
      if (win.length < 15) return null;
      const leans = win.map((f) => f.lean).sort((x, y) => x - y);
      const hand = win.reduce((s, f) => s + f.hand, 0) / win.length;
      if (leans[leans.length >> 1] > 55) {
        if (range('elbow') < 40) return null;
        if (hand > 0.08) return 'pushup';
        return hand < -0.08 ? 'bench' : null;
      }
      if (range('knee') > 45) {
        if (Math.max(...win.map((f) => f.split)) > 0.45) return 'lunge';
        return Math.min(...win.map((f) => f.knee)) < 105 ? 'squat' : 'deadlift';
      }
      if (range('hip') > 40) return 'deadlift';
      if (range('elbow') > 60) return Math.min(...win.map((f) => f.hand)) < -0.15 ? 'shoulder_press' : 'curl';
      return null;
    },
  };
}

// How far the back edge of the body outline bows away from the shoulder-hip
// line, as a fraction of that line's length. `mask` is the person
// segmentation mask (0..1 per pixel), `lm` the normalised image landmarks.
// Returns null when it cannot be measured (not side-on, body cut off).
export function backBulge(mask, width, height, lm) {
  const side = vis(lm[L.shoulder]) + vis(lm[L.hip]) >= vis(lm[R.shoulder]) + vis(lm[R.hip]) ? L : R;
  const px = (i) => ({ x: lm[i].x * width, y: lm[i].y * height });
  const S = px(side.shoulder);
  const H = px(side.hip);
  const c = { x: H.x - S.x, y: H.y - S.y };
  const length = Math.hypot(c.x, c.y);
  if (length < 20) return null;
  const across = Math.hypot(px(L.shoulder).x - px(R.shoulder).x, px(L.shoulder).y - px(R.shoulder).y);
  if (across / length > 0.35) return null; // facing the camera: no back edge to see
  const facing = Math.sign(px(0).x - S.x) || Math.sign(px(31).x - px(29).x);
  if (!facing) return null;
  // Unit normal to the torso line, pointing out of the back (away from the
  // way the body faces; upward once the torso is horizontal).
  let n = { x: -c.y / length, y: c.x / length };
  if (n.x * -facing + n.y * -0.5 < 0) n = { x: -n.x, y: -n.y };
  const inside = (x, y) => x >= 0 && y >= 0 && x < width && y < height && mask[Math.round(y) * width + Math.round(x)] > 0.5;
  const depth = [];
  for (let t = 0.15; t <= 0.851; t += 0.05) {
    const p = { x: S.x + c.x * t, y: S.y + c.y * t };
    if (!inside(p.x, p.y)) continue;
    let k = 0;
    while (k < 0.6 * length && inside(p.x + n.x * k, p.y + n.y * k)) k += 1;
    depth.push({ t, d: k });
  }
  if (depth.length < 10) return null;
  const a = depth[0];
  const z = depth[depth.length - 1];
  let bow = 0;
  for (const s of depth) bow = Math.max(bow, s.d - (a.d + ((z.d - a.d) * (s.t - a.t)) / (z.t - a.t)));
  return bow / length;
}

const WARN_AFTER_MS = 400; // an issue must persist this long before it is reported —
const STOP_AFTER_MS = 1800; // one noisy frame never triggers a correction
const MIN_VISIBILITY = 0.55;

// `name` is the exercise as the plan words it ("Single-Leg Hip Thrust"). The
// named trackers don't need it — they already know what they are — but the
// generic one does: it's the only clue it has to what it is supposed to see.
export function createTracker(exerciseId, { name } = {}) {
  const ex = EXERCISES[exerciseId];
  const s = { reps: 0, notCounted: 0, issues: {}, inRep: false, min: 180, smooth: null, last: null, since: {}, repIssues: new Set(), note: null, noteUntil: 0, mem: { exerciseName: name }, heldMs: 0, lastT: null, flagged: {} };

  function update(world, t, extra) {
    if (!world) return { status: 'uncertain', cue: 'Step into view of the camera.', reps: s.reps, phase: 'no one in view', confidence: 0 };
    const b = bodySide(world);
    const confidence = ex.joints.reduce((sum, j) => sum + vis(b[j]), 0) / ex.joints.length;
    if (confidence < MIN_VISIBILITY) {
      s.since = {};
      return { status: 'uncertain', cue: `I can't see your whole body clearly. ${ex.setup}`, reps: s.reps, phase: 'not tracking', confidence };
    }
    const m = ex.measure(world, b, extra, s.mem);
    if (!m.active) {
      s.since = {}; s.inRep = false; s.smooth = null; s.lastT = null;
      return { status: 'idle', cue: m.idleCue, reps: s.reps, phase: 'waiting', confidence };
    }
    if (ex.hold) {
      // The clock only runs while the position is held without a persisting fault.
      let fault = null;
      for (const c of m.checks) {
        if (!c.bad) { delete s.since[c.key]; delete s.flagged[c.key]; continue; }
        if (s.since[c.key] == null) s.since[c.key] = t;
        if (t - s.since[c.key] >= WARN_AFTER_MS && !fault) {
          fault = { ...c, held: t - s.since[c.key] };
          if (!s.flagged[c.key]) { s.flagged[c.key] = true; s.issues[c.key] = (s.issues[c.key] || 0) + 1; }
        }
      }
      const before = Math.floor(s.heldMs / 1000);
      if (!fault && s.lastT != null) s.heldMs += Math.min(250, t - s.lastT);
      s.lastT = t;
      s.reps = Math.floor(s.heldMs / 1000);
      const tick = s.reps !== before && s.reps % 10 === 0 ? 'tick' : null;
      return {
        status: fault ? (fault.held >= STOP_AFTER_MS ? 'bad' : 'warn') : 'good', cue: fault ? fault.cue : 'Holding well — keep breathing.',
        reps: s.reps, phase: fault ? 'clock paused' : 'holding', confidence, event: tick, issueKey: fault?.key,
      };
    }
    s.smooth = s.smooth == null ? m.primary : 0.5 * s.smooth + 0.5 * m.primary;
    const a = s.smooth;
    const falling = s.last != null && a < s.last - 0.3;
    s.last = a;

    let event = null;
    if (!s.inRep && a < ex.startAt) { s.inRep = true; s.min = a; s.repIssues = new Set(); }
    if (s.inRep) {
      s.min = Math.min(s.min, a);
      if (a >= ex.topAt) {
        s.inRep = false;
        if (s.min <= ex.depthAt) { s.reps += 1; event = 'rep'; } else { s.notCounted += 1; event = 'shallow'; s.note = ex.shallowCue; s.noteUntil = t + 2500; }
        s.repIssues.forEach((k) => { s.issues[k] = (s.issues[k] || 0) + 1; });
      }
    }

    // Report only the first (highest-priority) issue that has persisted.
    let issue = null;
    for (const c of m.checks) {
      if (!c.bad) { delete s.since[c.key]; continue; }
      if (s.since[c.key] == null) s.since[c.key] = t;
      const held = t - s.since[c.key];
      if (held >= WARN_AFTER_MS) {
        if (s.inRep) s.repIssues.add(c.key);
        if (!issue) issue = { ...c, held };
      }
    }

    const phase = !s.inRep ? 'top' : a <= ex.depthAt + 5 && !falling ? 'bottom' : falling ? 'lowering' : 'rising';
    let status = 'good';
    let cue = s.inRep || s.reps ? 'Good form — keep it controlled.' : 'Ready when you are.';
    if (issue) { status = issue.held >= STOP_AFTER_MS ? 'bad' : 'warn'; cue = issue.cue; }
    else if (s.note && t < s.noteUntil) { status = 'warn'; cue = s.note; }
    return { status, cue, reps: s.reps, phase, confidence, event, angle: Math.round(a), issueKey: issue?.key };
  }

  return { update, summary: () => ({ reps: s.reps, not_counted: s.notCounted, issues: { ...s.issues } }) };
}

// Which camera tracker (if any) can follow an exercise named in a plan.
// Anything not clearly one of the tracked movements returns null and is
// self-counted rather than tracked with the wrong rules.
export function trackerForExercise(name) {
  const n = (name || '').toLowerCase();
  const has = (re) => re.test(n);
  if (has(/pulse|isometric/)) return null;
  if (has(/plank/)) return has(/side|jack|tap|walk|up[ -]?down|reach|rotation|saw/) ? null : 'plank';
  if (has(/wall sit/)) return 'wall_sit';
  if (has(/hold/)) return null;
  if (has(/push[ -]?up|press[ -]?up/)) return has(/pike|handstand/) ? null : 'pushup';
  if (has(/dead ?lift|good morning/)) return 'deadlift';
  if (has(/lunge|split squat/)) return 'lunge';
  if (has(/squat/)) return has(/pistol|sissy/) ? null : 'squat';
  if (has(/leg press/)) return 'leg_press';
  if (has(/bench press|floor press/) || (has(/chest press/) && !has(/machine|seated|cable/))) return 'bench';
  if (has(/shoulder press|overhead press|military press/)) return 'shoulder_press';
  if (has(/lateral raise|side raise|front raise/)) return 'lateral_raise';
  if (has(/jumping jack|star jump/)) return 'jumping_jack';
  if (has(/pull[ -]?up|chin[ -]?up|pull[ -]?down/)) return 'pullup';
  if (has(/(^|[ -])rows?($| )/) && !has(/upright|rowing machine/)) return 'row';
  if (has(/(^| )dips?($| )/) && !has(/hip/)) return 'dip';
  if (has(/tricep.*(extension|push[ -]?down|kickback)|skull ?crusher|push[ -]?down/)) return 'tricep_extension';
  if (has(/glute bridge|hip thrust|hip bridge|(^| )bridge/)) {
    if (has(/march/)) return null; // marching bridge holds the hips up and only taps a foot — a different rep shape, not this one.
    return has(/single|one[ -]leg/) ? 'single_leg_glute_bridge' : 'glute_bridge';
  }
  if (has(/sit[ -]?up/)) return 'situp';
  if (has(/leg raise|leg lift/)) return has(/side|lateral|standing|donkey/) ? null : 'leg_raise';
  if (has(/curl/) && !has(/leg|hamstring|wrist|nordic/)) return 'curl';
  if (has(/mountain climber/)) return 'mountain_climber';
  if (has(/bird[ -]?dog/)) return 'bird_dog';
  if (has(/superman/)) return 'superman';
  return null;
}

// What to put an exercise on when trackerForExercise() has no specific rules
// for it. Nothing is left self-counted: a hold gets timed, everything else
// gets rep-counted generically. Neither judges form — see `formChecked`.
export function fallbackTracker(name) {
  const n = (name || '').toLowerCase();
  const timed = /hold|plank|isometric|wall sit|dead ?hang|carry|bird[ -]?dog hold/.test(n)
    // "45s" / "30 seconds" in the name means they're holding it, not repping it.
    || /\b\d+\s*(s|sec|secs|seconds)\b/.test(n);
  return timed ? 'generic_hold' : 'generic';
}

// True only for movements with real, hand-written form rules. Everything else
// is counted or timed but never told its form is fine.
export function isFormChecked(exerciseId) {
  return !!EXERCISES[exerciseId] && EXERCISES[exerciseId].formChecked !== false;
}
