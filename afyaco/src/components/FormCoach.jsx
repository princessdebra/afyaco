import { useEffect, useRef, useState } from 'react';
import Icon from './Icon';
import { api } from '../api/client';
import { AUTO_DETECTABLE, EXERCISES, ISSUE_LABELS, backBulge, createClassifier, createTracker, fallbackTracker, isFormChecked, trackerForExercise } from '../lib/formEngine';
import ExerciseDemo from './ExerciseDemo';
import ExerciseVideo from './ExerciseVideo';

const VIDEO_IDS = { squat: 'drv-squat', pushup: 'drv-push-ups', deadlift: '0300', lunge: '0336', bench: '0025', shoulder_press: '0553', curl: '0031' };

// Must match the installed @mediapipe/tasks-vision version.
const WASM_URL = 'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.2.2/wasm';
const MODEL_URL = 'https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task';
const BONES = [[11, 12], [11, 13], [13, 15], [12, 14], [14, 16], [11, 23], [12, 24], [23, 24], [23, 25], [25, 27], [24, 26], [26, 28], [27, 31], [28, 32]];
const COLORS = { good: '#1fa97a', warn: '#e0a100', bad: '#d93025', uncertain: '#8a949e', idle: '#8a949e' };
const STATUS_TEXT = { good: 'Good form', warn: 'Adjust', bad: 'Stop and reset', uncertain: 'Not tracking', idle: 'Waiting' };
const REST_SECONDS = 60;
// Safari exposes only the prefixed constructor. Detected once here so the mic
// button is never offered in a browser that can't honour it.
const SpeechRec = typeof window !== 'undefined' && (window.SpeechRecognition || window.webkitSpeechRecognition);
const SELF_COUNT_CUE = 'This exercise is not camera-tracked. Count your own reps, then tap “Set done”.';
const field = { padding: '9px 10px', border: '1px solid var(--border)', borderRadius: 8, font: 'inherit', fontSize: 13, background: '#fff' };
const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));
const fmtDate = (iso) => new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });

function speak(text) {
  try {
    const synth = window.speechSynthesis;
    synth.cancel();
    // Safari can leave the queue paused after a cancel; without this the
    // utterance is accepted and then never spoken.
    synth.resume();
    synth.speak(new SpeechSynthesisUtterance(text));
  } catch { /* speech is optional */ }
}

// iOS Safari only lets a page speak if its FIRST utterance is started inside
// a user gesture, and refuses everything afterwards if that didn't happen.
// start() does its first real speaking after awaiting the camera and the pose
// model, which is far outside that window - so an inaudible utterance is
// queued here, synchronously, straight from the tap that begins the session.
// Harmless on every other browser.
function primeSpeech() {
  try {
    const synth = window.speechSynthesis;
    synth.resume();
    synth.speak(new SpeechSynthesisUtterance(' '));
  } catch { /* speech is optional */ }
}

function drawSkeleton(canvas, video, points, color) {
  if (canvas.width !== video.videoWidth) { canvas.width = video.videoWidth; canvas.height = video.videoHeight; }
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!points) return;
  const at = (i) => [points[i].x * canvas.width, points[i].y * canvas.height];
  const seen = (i) => (points[i].visibility ?? 1) > 0.5;
  ctx.lineWidth = Math.max(3, canvas.width / 200);
  ctx.strokeStyle = color;
  ctx.fillStyle = '#fff';
  BONES.forEach(([a, b]) => {
    if (!seen(a) || !seen(b)) return;
    ctx.beginPath(); ctx.moveTo(...at(a)); ctx.lineTo(...at(b)); ctx.stroke();
  });
  [11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28].forEach((i) => {
    if (!seen(i)) return;
    ctx.beginPath(); ctx.arc(...at(i), ctx.lineWidth * 1.3, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
  });
}

// One training day of a saved plan as a queue of steps. Exercises the camera
// can follow get a tracker; the rest are self-counted but keep their place,
// sets and rest so the session still follows the plan.
function planSteps(entry, dayIdx) {
  const day = entry?.result?.weekly_plan?.[dayIdx];
  return (day?.exercises || []).filter((x) => x?.name).map((x) => {
    const nums = String(x.reps ?? '').match(/\d+/g);
    return {
      name: x.name, sets: clamp(parseInt(x.sets, 10) || 3, 1, 10), reps: clamp(nums ? Number(nums[nums.length - 1]) : 10, 1, 100),
      repsLabel: String(x.reps ?? ''), rest: clamp(Number(x.rest_seconds) || REST_SECONDS, 10, 300),
      load: x.load, tip: x.tip,
      // Never null now: a movement with no rules of its own still gets
      // counted (or timed), just not form-checked.
      tracker: trackerForExercise(x.name) || fallbackTracker(x.name),
      formChecked: !!trackerForExercise(x.name),
    };
  });
}

// The Live Form Coach's own agent. It greets the member, offers the plans
// they already built, and hands back a validated action to start one. The
// manual setup form underneath is untouched and still the whole flow for
// anyone who'd rather pick for themselves - this only fronts it.
function CoachAgent({ onStartPlan, onFreeSession, session = null, onSkipExercise, onEndWorkout, speakReplies = false }) {
  const [turns, setTurns] = useState([]);           // {role: 'coach'|'member', content}
  const [options, setOptions] = useState([]);
  const [draft, setDraft] = useState('');
  const [thinking, setThinking] = useState(true);
  const [error, setError] = useState('');
  const endRef = useRef(null);
  const sessionRef = useRef(session);
  sessionRef.current = session;
  const [listening, setListening] = useState(false);
  const [micError, setMicError] = useState('');
  const recRef = useRef(null);
  const heardRef = useRef('');
  const speakRef = useRef(speakReplies);
  speakRef.current = speakReplies;

  useEffect(() => {
    let cancelled = false;
    api.coachChat([], session)
      .then((r) => { if (cancelled) return; setTurns([{ role: 'coach', content: r.reply }]); setOptions(r.options || []); })
      .catch((e) => { if (!cancelled) setError(e.message || 'The coach is unavailable right now.'); })
      .finally(() => { if (!cancelled) setThinking(false); });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => { endRef.current?.scrollIntoView({ block: 'nearest' }); }, [turns, thinking]);
  useEffect(() => () => { try { recRef.current?.abort(); } catch { /* already gone */ } }, []);

  // Push to talk. Deliberately NOT continuous: on iOS a continuous recogniser
  // often fails to end when the member stops speaking, leaving the mic open.
  // One utterance, then it sends itself.
  function toggleMic() {
    if (listening) { try { recRef.current?.stop(); } catch { /* ignore */ } return; }
    setMicError('');
    heardRef.current = '';
    try {
      const rec = new SpeechRec();
      rec.lang = navigator.language || 'en-GB';
      rec.interimResults = true;
      rec.continuous = false;
      rec.maxAlternatives = 1;
      rec.onresult = (e) => {
        let text = '';
        for (let i = 0; i < e.results.length; i += 1) text += e.results[i][0].transcript;
        heardRef.current = text;
        setDraft(text);   // shown as it is heard, so a misheard word is visible
      };
      rec.onerror = (e) => {
        setMicError(
          e.error === 'not-allowed' || e.error === 'service-not-allowed'
            ? 'Microphone access was blocked. Allow it in your browser settings, or type instead.'
            : e.error === 'no-speech' ? "I didn't catch that — tap the mic and try again."
              : 'Voice input failed — you can still type.',
        );
        setListening(false);
      };
      rec.onend = () => {
        setListening(false);
        const heard = heardRef.current.trim();
        heardRef.current = '';
        if (heard) say(heard);
      };
      recRef.current = rec;
      // Don't let the coach's own voice talk over them into the mic.
      try { window.speechSynthesis.cancel(); } catch { /* optional */ }
      rec.start();
      setListening(true);
    } catch {
      setMicError('Voice input is not available in this browser.');
      setListening(false);
    }
  }

  async function say(text) {
    const body = (text ?? draft).trim();
    if (!body || thinking) return;
    const next = [...turns, { role: 'member', content: body }];
    // This tap may be the one that starts a session, and it is the last user
    // gesture before that happens - see primeSpeech().
    primeSpeech();
    setTurns(next); setDraft(''); setOptions([]); setThinking(true); setError('');
    try {
      const r = await api.coachChat(next.map(({ role, content }) => ({ role, content })), sessionRef.current);
      setTurns([...next, { role: 'coach', content: r.reply }]);
      if (speakRef.current) speak(r.reply);
      setOptions(r.options || []);
      // The server has already checked the action against this member's own
      // plans (and refuses the mid-workout ones outside a session), so it is
      // safe to act on directly.
      if (r.action?.type === 'start_plan') onStartPlan?.(r.action.plan_id, r.action.day_index);
      else if (r.action?.type === 'free_session') onFreeSession?.(r.action.exercise);
      else if (r.action?.type === 'skip_exercise') onSkipExercise?.();
      else if (r.action?.type === 'end_workout') onEndWorkout?.();
    } catch (e) {
      setError(e.message || 'Could not reach the coach.');
    } finally {
      setThinking(false);
    }
  }

  return (
    <div className="card" style={{ padding: 14, marginBottom: 14 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
        <Icon name="heart" style={{ color: 'var(--teal-deep)' }} />
        <b style={{ fontSize: 13 }}>Your coach</b>
        <small className="slate" style={{ fontSize: 11 }}>{session ? 'Ask while you train' : 'Tell it what you want to train'}</small>
      </div>
      <div style={{ maxHeight: 220, overflowY: 'auto', display: 'grid', gap: 8 }}>
        {turns.map((t, i) => (
          <div key={i} style={{ display: 'flex', justifyContent: t.role === 'member' ? 'flex-end' : 'flex-start' }}>
            <div style={{
              maxWidth: '85%', fontSize: 13.5, borderRadius: 14, padding: '9px 13px', whiteSpace: 'pre-wrap',
              background: t.role === 'member' ? 'var(--teal-deep)' : 'var(--bg)',
              color: t.role === 'member' ? '#fff' : 'inherit',
              border: t.role === 'member' ? 'none' : '1px solid var(--border)',
            }}>{t.content}</div>
          </div>
        ))}
        {thinking && <small className="slate">Thinking…</small>}
        <div ref={endRef} />
      </div>
      {options.length > 0 && (
        <div className="chips" style={{ marginTop: 10 }}>
          {options.map((o) => <button type="button" key={o} onClick={() => say(o)} disabled={thinking}>{o}</button>)}
        </div>
      )}
      <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
        <input
          style={{ ...field, flex: 1 }} value={draft} placeholder={session ? 'e.g. where should I feel this?' : 'e.g. legs today, or something light'}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); say(); } }}
          disabled={thinking}
        />
        {SpeechRec && (
          <button
            className={`btn sm${listening ? ' primary' : ''}`}
            onClick={toggleMic}
            disabled={thinking}
            aria-pressed={listening}
            aria-label={listening ? 'Stop listening' : 'Speak to your coach'}
            title={listening ? 'Listening — tap to stop' : 'Speak to your coach'}
            style={{ flexShrink: 0 }}
          ><Icon name={listening ? 'micOff' : 'mic'} /></button>
        )}
        <button className="btn primary sm" onClick={() => say()} disabled={thinking || !draft.trim()} style={{ flexShrink: 0 }}>Send</button>
      </div>
      {listening && <small style={{ color: 'var(--teal-deep)', fontWeight: 600, display: 'block', marginTop: 6 }}>Listening… speak now, then pause.</small>}
      {micError && <small style={{ color: 'var(--warn-orange, #c0392b)', display: 'block', marginTop: 6 }}>{micError}</small>}
      {error && <small style={{ color: 'var(--warn-orange, #c0392b)', display: 'block', marginTop: 8 }}>{error}</small>}
    </div>
  );
}

function SetLines({ sets }) {
  return sets.map((s, i) => {
    const issues = Object.entries(s.issues || {}).filter(([k, v]) => v && ISSUE_LABELS[k]).map(([k, v]) => `${ISSUE_LABELS[k]} (${v} rep${v > 1 ? 's' : ''})`);
    const detail = s.self ? 'self-counted' : `${s.not_counted ? `${s.not_counted} incomplete rep${s.not_counted > 1 ? 's' : ''} not counted · ` : ''}${issues.length ? issues.join(', ') : 'no form issues detected'}`;
    return <div className="list-row" key={i} style={{ padding: '6px 0' }}><div className="grow"><b>Set {i + 1}: {s.reps} / {s.target_reps} reps</b><small>{s.duration_s}s · {detail}</small></div></div>;
  });
}

export default function FormCoach({ onSaved }) {
  const [choice, setChoice] = useState('auto'); // 'auto' or an exercise id
  // The manual setup form: still the full original flow, just folded away
  // behind the coach agent until someone asks for it.
  const [manual, setManual] = useState(false);
  const [exercise, setExercise] = useState(null); // resolved exercise; null until auto-detect decides
  const [target, setTarget] = useState(10);
  const [voice, setVoice] = useState(true);
  const [stage, setStage] = useState('setup'); // setup | loading | live | rest | saving | done
  const [live, setLive] = useState({ status: 'idle', cue: '', reps: 0, phase: '', confidence: 0 });
  const [sets, setSets] = useState([]);
  const [rest, setRest] = useState(0);
  const [debrief, setDebrief] = useState(null);
  const [error, setError] = useState('');
  // Plan mode
  const [plans, setPlans] = useState([]);
  const [planId, setPlanId] = useState('');
  const [dayIdx, setDayIdx] = useState(0);
  const [queue, setQueue] = useState(null); // steps of the plan day being followed
  const [stepIdx, setStepIdx] = useState(0);
  const [results, setResults] = useState([]);
  const [demoFor, setDemoFor] = useState(null);   // plan preview: which exercise's demo is open
  const [liveDemo, setLiveDemo] = useState(false); // mid-session demo for the current exercise
  const [askCoach, setAskCoach] = useState(false); // coach chat open during a set

  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const run = useRef({ landmarker: null, stream: null, raf: 0, tracker: null, candidates: null, classifier: null, setStart: 0, paused: false, lastCue: '', lastSpoke: 0, lastKey: '' });
  const setsRef = useRef([]);
  const actions = useRef({});
  const voiceRef = useRef(voice);
  voiceRef.current = voice;
  const say = (text) => { if (voiceRef.current) speak(text); };
  const commitSets = (next) => { setsRef.current = next; setSets(next); };

  useEffect(() => {
    Promise.all([api.listHealthEntries('gym'), api.listHealthEntries('coach')])
      .then(([gym, home]) => setPlans([...gym, ...home].filter((e) => e.result?.weekly_plan?.length).sort((a, b) => new Date(b.created_at) - new Date(a.created_at))))
      .catch(() => {});
  }, []);

  function stopCamera() {
    const r = run.current;
    cancelAnimationFrame(r.raf);
    r.stream?.getTracks().forEach((t) => t.stop());
    r.landmarker?.close();
    r.stream = null; r.landmarker = null;
    try { window.speechSynthesis.cancel(); } catch { /* optional */ }
  }
  useEffect(() => stopCamera, []);

  useEffect(() => {
    if (stage !== 'rest') return undefined;
    if (rest <= 0) { resumeSet(); return undefined; }
    const id = setTimeout(() => setRest((s) => s - 1), 1000);
    return () => clearTimeout(id);
  }, [stage, rest]);

  function loop() {
    const r = run.current;
    const video = videoRef.current;
    if (!r.landmarker || !video) return;
    if (video.readyState >= 2 && video.videoWidth) {
      const now = performance.now();
      const res = r.landmarker.detectForVideo(video, now);
      const world = res.worldLandmarks?.[0];
      let out = { status: 'idle', cue: 'Resting…', reps: 0, phase: 'rest', confidence: 0 };
      // The outline is only read for exercises that use it, and only every
      // third frame: copying the mask off the GPU is the costly step.
      const maskObj = res.segmentationMasks?.[0];
      if (maskObj) {
        r.frame = (r.frame || 0) + 1;
        if (!r.paused && r.wantsOutline && res.landmarks?.[0] && r.frame % 3 === 0) {
          r.bulge = backBulge(maskObj.getAsFloat32Array(), maskObj.width, maskObj.height, res.landmarks[0]);
        }
        maskObj.close();
      }
      if (!r.paused && r.manual) out = { status: 'idle', cue: SELF_COUNT_CUE, reps: 0, phase: 'self-counted', confidence: 0 };
      else if (!r.paused && r.tracker) out = r.tracker.update(world, now, { bulge: r.wantsOutline ? r.bulge : null });
      else if (!r.paused) {
        // Auto-detect: every exercise's tracker follows along, so the first rep
        // is not lost; once a movement completes, the classifier names it.
        r.classifier.push(world, now);
        const finished = Object.values(r.candidates).map((c) => c.update(world, now)).some((o) => o.event);
        const id = finished ? r.classifier.decide() : null;
        if (id) { r.tracker = r.candidates[id]; r.candidates = null; r.wantsOutline = !!EXERCISES[id].needsOutline; setExercise(id); say(EXERCISES[id].label); }
        out = { status: world ? 'idle' : 'uncertain', cue: world ? "Start your exercise — I'll work out which one it is." : 'Step into view of the camera, whole body in frame.', reps: 0, phase: 'detecting exercise', confidence: 0 };
      }
      drawSkeleton(canvasRef.current, video, res.landmarks?.[0], COLORS[out.status]);
      if (!r.paused) {
        if (voiceRef.current) {
          if (out.event === 'rep') speak(String(out.reps));
          else if (out.event === 'tick') speak(`${out.reps} seconds`);
          else if (out.cue !== r.lastCue && out.status !== 'good' && out.status !== 'idle' && now - r.lastSpoke > 3500) { speak(out.cue); r.lastSpoke = now; }
        }
        r.lastCue = out.cue;
        const key = `${out.status}|${out.cue}|${out.reps}|${out.phase}|${Math.round(out.confidence * 10)}`;
        if (key !== r.lastKey) { r.lastKey = key; setLive(out); }
        // Following a plan: the set ends itself when the planned reps are done.
        if (r.planStep && r.tracker && !r.autoDone && out.reps >= r.targetReps) {
          r.autoDone = true;
          setTimeout(() => actions.current.finishSet(), 700);
        }
      }
    }
    r.raf = requestAnimationFrame(loop);
  }

  function beginStep(i) {
    const r = run.current;
    const st = r.steps[i];
    Object.assign(r, {
      planStep: st, stepIdx: i, pendingStep: null, manual: !st.tracker, tracker: st.tracker ? createTracker(st.tracker, { name: st.name }) : null, candidates: null,
      wantsOutline: !!(st.tracker && EXERCISES[st.tracker].needsOutline), bulge: null, targetReps: st.reps, autoDone: false,
      setStart: performance.now(), paused: false, lastKey: '',
    });
    setStepIdx(i); setExercise(st.tracker); commitSets([]);
    setLive({ status: 'idle', cue: st.tracker ? EXERCISES[st.tracker].setup : SELF_COUNT_CUE, reps: 0, phase: '', confidence: 0 });
    setStage('live');
    say(`${st.name}. ${st.sets} sets of ${st.reps}${st.tracker && EXERCISES[st.tracker].hold ? ' seconds' : ''}.`);
  }

  // `override` lets the coach agent start a session straight from its own
  // choice, without waiting a render for planId/dayIdx/choice state to land.
  async function start(override = {}) {
    if (voiceRef.current) primeSpeech();  // must happen before the first await
    const usePlanId = override.planId !== undefined ? override.planId : planId;
    const useDayIdx = override.dayIdx !== undefined ? override.dayIdx : dayIdx;
    const useChoice = override.choice !== undefined ? override.choice : choice;
    const steps = usePlanId ? planSteps(plans.find((p) => p.id === usePlanId), useDayIdx) : null;
    if (usePlanId && !steps) { setError('That plan could not be found — pick one below.'); return; }
    if (steps && !steps.length) { setError('That day of the plan has no exercises.'); return; }
    setError(''); setDebrief(null); commitSets([]); setResults([]); setQueue(steps); setStage('loading');
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error('This browser cannot open the camera here. Use HTTPS or localhost.');
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user', width: { ideal: 960 }, height: { ideal: 720 } }, audio: false });
      run.current.stream = stream;
      const { FilesetResolver, PoseLandmarker } = await import('@mediapipe/tasks-vision');
      const fileset = await FilesetResolver.forVisionTasks(WASM_URL);
      const outline = steps ? steps.some((s) => s.tracker && EXERCISES[s.tracker].needsOutline) : useChoice === 'auto' || !!EXERCISES[useChoice].needsOutline;
      run.current.landmarker = await PoseLandmarker.createFromOptions(fileset, {
        baseOptions: { modelAssetPath: MODEL_URL, delegate: 'GPU' }, runningMode: 'VIDEO', numPoses: 1, outputSegmentationMasks: outline,
      });
      videoRef.current.srcObject = stream;
      await videoRef.current.play();
      const r = run.current;
      Object.assign(r, { steps, planStep: null, pendingStep: null, manual: false, autoDone: false, bulge: null, classifier: createClassifier() });
      if (steps) beginStep(0);
      else {
        const fixed = useChoice === 'auto' ? null : useChoice;
        setExercise(fixed);
        r.tracker = fixed ? createTracker(fixed) : null;
        r.wantsOutline = !!(fixed && EXERCISES[fixed].needsOutline);
        r.candidates = fixed ? null : Object.fromEntries(AUTO_DETECTABLE.map((k) => [k, createTracker(k)]));
        r.setStart = performance.now();
        r.paused = false;
        setLive({ status: 'idle', cue: fixed ? EXERCISES[fixed].setup : 'Detecting your exercise…', reps: 0, phase: '', confidence: 0 });
        setStage('live');
      }
      loop();
    } catch (err) {
      stopCamera();
      setStage('setup');
      setError(err.name === 'NotAllowedError' ? 'Camera permission was denied. Allow camera access and try again.' : (err.message || 'Could not start the camera.'));
    }
  }

  function closeSet() {
    const r = run.current;
    r.paused = true;
    const prev = setsRef.current;
    const duration_s = Math.round((performance.now() - r.setStart) / 1000);
    if (r.manual) return [...prev, { reps: r.targetReps, not_counted: 0, issues: {}, target_reps: r.targetReps, duration_s, self: true }];
    if (!r.tracker) return prev;
    const done = { ...r.tracker.summary(), target_reps: r.planStep ? r.targetReps : Number(target) || 10, duration_s };
    return done.reps || done.not_counted ? [...prev, done] : prev;
  }

  // Plan mode: keep the finished exercise for the summary and, when it was
  // camera-tracked, save it to workout history with its debrief.
  function recordStep(st, done) {
    if (!done.length) return;
    const entry = { name: st.name, tracker: st.tracker, formChecked: st.formChecked, sets: done, debrief: null };
    setResults((prev) => [...prev, entry]);
    if (!st.tracker) return;
    // `label` carries the plan's own wording, so a generically-counted
    // exercise still lands in history as "Bird-Dog", not "Exercise".
    api.saveWorkoutSession({ exercise: st.tracker, label: st.name, sets: done.map(({ self, ...s }) => s) })
      .then((res) => { setResults((prev) => prev.map((e) => (e === entry ? { ...entry, debrief: res.result } : e))); onSaved?.(); })
      .catch(() => {});
  }

  function completeStep(done) {
    const r = run.current;
    recordStep(r.planStep, done);
    const next = r.stepIdx + 1;
    if (next >= r.steps.length) { stopCamera(); setStage('done'); if (voiceRef.current) speak('Workout complete. Well done.'); return; }
    r.pendingStep = next;
    setRest(r.planStep.rest);
    setStage('rest');
    say(`Exercise complete. Next: ${r.steps[next].name}.`);
  }

  function finishSet() {
    const r = run.current;
    if (r.paused) return;
    const next = closeSet();
    commitSets(next);
    if (r.planStep && next.length >= r.planStep.sets) { completeStep(next); return; }
    setRest(r.planStep ? r.planStep.rest : REST_SECONDS);
    setStage('rest');
    say('Set complete. Rest.');
  }
  actions.current.finishSet = finishSet;

  function skipExercise() {
    const r = run.current;
    if (r.paused) return;
    // A self-counted set in progress is not credited when the exercise is skipped.
    let done = setsRef.current;
    if (r.manual) r.paused = true; else done = closeSet();
    commitSets(done);
    completeStep(done);
  }

  function resumeSet() {
    const r = run.current;
    if (r.planStep && r.pendingStep != null) { beginStep(r.pendingStep); return; }
    const id = r.planStep ? r.planStep.tracker : exercise;
    r.tracker = id ? createTracker(id, { name: r.planStep ? r.planStep.name : undefined }) : null;
    r.autoDone = false;
    if (!id && !r.planStep) { r.candidates = Object.fromEntries(AUTO_DETECTABLE.map((k) => [k, createTracker(k)])); r.classifier = createClassifier(); }
    r.setStart = performance.now();
    r.paused = false; r.lastKey = '';
    setLive({ status: 'idle', cue: r.manual ? SELF_COUNT_CUE : 'Ready when you are.', reps: 0, phase: '', confidence: 0 });
    setStage('live');
    say('Go.');
  }

  async function endWorkout() {
    const r = run.current;
    if (r.planStep) {
      // Between exercises the finished one is already recorded.
      if (r.pendingStep == null) recordStep(r.planStep, stage === 'live' && !r.manual ? closeSet() : setsRef.current);
      stopCamera();
      setStage('done');
      return;
    }
    const all = stage === 'live' ? closeSet() : setsRef.current;
    stopCamera();
    commitSets(all);
    if (!all.length || !exercise) { setStage('setup'); return; }
    setStage('saving');
    try {
      const res = await api.saveWorkoutSession({ exercise, sets: all });
      setDebrief(res.result || {});
      onSaved?.();
      setStage('done');
    } catch (err) {
      setError(err.message || 'Could not save this workout.');
      setStage('done');
    }
  }

  const ex = EXERCISES[exercise] || { label: 'Detecting exercise', setup: 'Keep your whole body in frame, side-on works best.', limits: '' };
  const picked = planId ? null : EXERCISES[choice];
  const plan = plans.find((p) => p.id === planId);
  const days = plan?.result?.weekly_plan || [];
  const preview = plan ? planSteps(plan, dayIdx) : [];
  const step = queue?.[stepIdx];
  const formChecked = step ? step.formChecked : isFormChecked(exercise);
  const upNext = queue?.[stepIdx + 1];
  const camOn = stage === 'live' || stage === 'rest' || stage === 'loading';
  const color = COLORS[live.status];

  return (
    <div>
      {stage === 'setup' && (
        <>
          <p className="slate" style={{ fontSize: 12.5, marginBottom: 10 }}>Your camera tracks your joints while you train: it counts reps, checks your form and tells you what to fix. The video is analysed on your device and never uploaded.</p>
          <CoachAgent
            onStartPlan={(id, day) => { setPlanId(id); setDayIdx(day); setManual(true); start({ planId: id, dayIdx: day }); }}
            onFreeSession={(exId) => { setPlanId(''); setChoice(exId); setManual(true); start({ planId: '', choice: exId }); }}
          />
          <button className="btn sm" style={{ marginBottom: 12 }} aria-expanded={manual} onClick={() => setManual((v) => !v)}>
            {manual ? 'Hide manual setup' : 'Or set it up yourself'}
          </button>
          <div className="coach-setup" style={{ display: manual ? undefined : 'none' }}>
            <div className="plan-form">
              <label style={{ fontSize: 12, fontWeight: 600, display: 'block' }}>Session
                <select style={{ ...field, display: 'block', width: '100%', marginTop: 4 }} value={planId} onChange={(e) => { setPlanId(e.target.value); setDayIdx(0); }}>
                  <option value="">Free session — no plan</option>
                  {plans.map((p) => <option key={p.id} value={p.id}>Follow {p.kind === 'gym' ? 'gym' : 'home'} plan: {p.title} ({fmtDate(p.created_at)})</option>)}
                </select>
              </label>
              {!plans.length && <small className="slate" style={{ display: 'block', marginTop: 6 }}>Build a Home or Gym plan first and you can follow it here.</small>}

              {plan ? (
                <>
                  <div className="chips" style={{ margin: '12px 0 8px' }}>{days.map((d, i) => <button type="button" key={i} aria-pressed={dayIdx === i} className={dayIdx === i ? 'on' : ''} onClick={() => setDayIdx(i)}>{d.day || `Day ${i + 1}`}</button>)}</div>
                  <b style={{ fontSize: 13 }}>{days[dayIdx]?.focus}</b>
                  <ol className="coach-queue">{preview.map((s, i) => (
                    <li key={i} style={{ flexWrap: 'wrap' }}>
                      <div className="grow"><b>{s.name}</b><small>{s.sets} × {s.repsLabel || s.reps} · {s.rest}s rest</small></div>
                      <span className={`pill${s.formChecked ? '' : ' gray'}`}>{s.formChecked ? 'Form-checked' : (s.tracker === 'generic_hold' ? 'Timed' : 'Rep-counted')}</span>
                      <button type="button" className="plan-link" aria-expanded={demoFor === s.name} onClick={() => setDemoFor(demoFor === s.name ? null : s.name)}>
                        <Icon name="video" /> {demoFor === s.name ? 'Hide demo' : 'Watch demo'}
                      </button>
                      {demoFor === s.name && <div style={{ flexBasis: '100%' }}><ExerciseVideo name={s.name} /></div>}
                    </li>
                  ))}</ol>
                  <small className="slate" style={{ display: 'block', margin: '6px 0 12px' }}>The coach takes you through these in order with the plan's sets, reps and rest. Every exercise is followed on camera: <b>Form-checked</b> ones are also corrected as you go, <b>Rep-counted</b> and <b>Timed</b> ones are counted but not judged.</small>
                </>
              ) : (
                <>
                  <fieldset style={{ border: 0, padding: 0, margin: '12px 0 0', minWidth: 0 }}>
                    <legend style={{ fontSize: 12, fontWeight: 600, padding: 0, marginBottom: 6 }}>Exercise</legend>
                    <div className="chips">{[['auto', 'Auto-detect'], ...Object.entries(EXERCISES).filter(([, v]) => v.formChecked !== false).map(([k, v]) => [k, v.label])].map(([k, l]) => (
                      <button type="button" key={k} aria-pressed={choice === k} className={choice === k ? 'on' : ''} onClick={() => setChoice(k)}>{l}</button>
                    ))}</div>
                  </fieldset>
                  <small className="slate" style={{ display: 'block', margin: '8px 0 12px' }}>{picked ? `Tracking ${picked.label.toLowerCase()} only.` : 'Auto-detect recognises squats, push-ups, deadlifts, lunges, bench press, shoulder press and curls after your first rep. For anything else, pick the exercise.'}</small>
                </>
              )}
              <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', alignItems: 'flex-end' }}>
                {!plan && (
                  <label style={{ fontSize: 12, fontWeight: 600 }}>{picked?.hold ? 'Seconds per set' : 'Reps per set'}<br />
                    <input style={{ ...field, marginTop: 4, width: 90 }} type="number" min="1" max="100" value={target} onChange={(e) => setTarget(e.target.value)} />
                  </label>
                )}
                <label style={{ fontSize: 12.5, display: 'flex', alignItems: 'center', gap: 6, paddingBottom: 10 }}><input type="checkbox" checked={voice} onChange={(e) => setVoice(e.target.checked)} /> Voice coach</label>
                <button className="btn primary" style={{ marginLeft: 'auto' }} onClick={start}><Icon name="video" /> {plan ? `Start ${days[dayIdx]?.day || 'session'}` : 'Start camera'}</button>
              </div>
            </div>
            <ol className="coach-steps">
              <li><div><b>Frame yourself</b><span>{picked ? picked.setup : 'Keep your whole body in frame; side-on works best.'}</span></div></li>
              <li><div><b>Set the distance</b><span>Prop your device 2–3 metres away, at about hip height.</span></div></li>
              <li><div><b>Light and clothing</b><span>Use good light and wear fitted clothing so your joints are visible.</span></div></li>
            </ol>
          </div>
          {manual && picked?.limits && <div className="notice info" style={{ marginTop: 12 }}><Icon name="alert" /><div><b>What the camera can't judge:</b> {picked.limits}</div></div>}
          {manual && picked && (
            <div className="card" style={{ padding: 14, marginTop: 12 }}>
              <b style={{ fontSize: 13 }}>How to do it: {picked.label}</b>
              <ExerciseVideo name={picked.label} id={VIDEO_IDS[choice]} details fallback={<ExerciseDemo exercise={choice} />} />
            </div>
          )}
        </>
      )}

      {stage === 'loading' && <p className="slate">Starting camera and loading the pose model…</p>}

      <div style={{ display: camOn ? 'flex' : 'none', gap: 14, flexWrap: 'wrap', alignItems: 'flex-start' }}>
        <div style={{ position: 'relative', flex: '2 1 320px', minWidth: 0, borderRadius: 12, overflow: 'hidden', background: '#111', outline: `4px solid ${color}` }}>
          <video ref={videoRef} playsInline muted style={{ display: 'block', width: '100%', transform: 'scaleX(-1)' }} />
          <canvas ref={canvasRef} style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', transform: 'scaleX(-1)' }} />

          {/* Count and correction live ON the video. Mid-rep nobody is going
              to find small text in a column beside it — especially on a phone,
              and especially when the voice is muted. */}
          {stage === 'live' && (
            <div style={{ position: 'absolute', top: 10, left: 10, background: 'rgba(0,0,0,.55)', color: '#fff', borderRadius: 10, padding: '6px 12px', fontSize: 24, fontWeight: 800, lineHeight: 1 }}>
              {live.reps}<span style={{ fontSize: 13, fontWeight: 500, opacity: .85 }}> / {step ? step.reps : target}</span>
            </div>
          )}
          {stage === 'live' && (live.status === 'warn' || live.status === 'bad' || live.status === 'uncertain') && (
            <div role="status" aria-live="polite" style={{
              position: 'absolute', left: 0, right: 0, bottom: 0, padding: '12px 14px',
              background: live.status === 'bad' ? 'rgba(217,48,37,.93)' : live.status === 'warn' ? 'rgba(224,161,0,.95)' : 'rgba(0,0,0,.72)',
              color: '#fff', fontSize: 16, fontWeight: 700, lineHeight: 1.25,
            }}>{live.cue}</div>
          )}

          {stage === 'rest' && <div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', background: 'rgba(0,0,0,.55)', color: '#fff', textAlign: 'center' }}><div><div style={{ fontSize: 13 }}>Rest</div><div style={{ fontSize: 44, fontWeight: 800 }}>{rest}s</div>{step && run.current.pendingStep != null && upNext && <div style={{ fontSize: 13 }}>Next: {upNext.name}</div>}</div></div>}
        </div>
        <div style={{ flex: '1 1 220px', minWidth: 0 }}>
          {step ? (
            <>
              <small className="slate">Exercise {stepIdx + 1} of {queue.length}</small>
              <b style={{ display: 'block', fontSize: 16 }}>{step.name}</b>
              <small className="slate">Set {Math.min(sets.length + 1, step.sets)} of {step.sets}{step.load ? ` · ${step.load}` : ''}</small>
            </>
          ) : <small className="slate">{ex.label} · Set {sets.length + 1}</small>}
          <div style={{ fontSize: 40, fontWeight: 800, lineHeight: 1.1 }}>{stage === 'rest' ? '—' : live.reps}<span className="slate" style={{ fontSize: 16, fontWeight: 500 }}> / {step ? step.reps : target} {EXERCISES[exercise]?.hold ? 'seconds' : 'reps'}</span></div>
          <div role="status" aria-live="polite" style={{ margin: '10px 0', padding: '10px 12px', borderRadius: 10, borderLeft: `5px solid ${color}`, background: 'var(--bg)' }}>
            <b style={{ color, fontSize: 12.5, display: 'block' }}>{formChecked ? STATUS_TEXT[live.status] : (EXERCISES[exercise]?.hold ? 'Timing your hold' : 'Counting your reps')}</b>
            <span style={{ fontSize: 13.5 }}>{stage === 'rest' ? 'Recover, then go again.' : live.cue}</span>
          </div>
          {step?.tip && stage === 'live' && <small style={{ display: 'block', marginBottom: 8 }}><b>Plan tip:</b> {step.tip}</small>}
          {/* Not sure how the movement goes? The demo is right here rather
              than back on the setup screen, which they have already left. */}
          {(stage === 'live' || stage === 'rest') && (
            <div style={{ marginBottom: 8 }}>
              <button type="button" className="plan-link" aria-expanded={liveDemo} onClick={() => setLiveDemo((v) => !v)}>
                <Icon name="video" /> {liveDemo ? 'Hide demo' : `How to do ${step ? step.name : ex.label}`}
              </button>
              {liveDemo && <ExerciseVideo name={step ? step.name : ex.label} fallback={!step && exercise ? <ExerciseDemo exercise={exercise} /> : null} />}
            </div>
          )}
          <small className="slate" style={{ display: 'block', marginBottom: 10 }}>{formChecked
            ? `Phase: ${live.phase || '—'} · Tracking confidence: ${Math.round((live.confidence || 0) * 100)}%`
            : "The coach has no form rules for this movement, so it's counting only — judge your own technique."}</small>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            {stage === 'live' && <button className="btn primary sm" onClick={finishSet}>Finish set</button>}
            {stage === 'rest' && <button className="btn primary sm" onClick={resumeSet}>Skip rest</button>}
            {step && stage === 'live' && <button className="btn sm" onClick={skipExercise}>Skip exercise</button>}
            <button className="btn sm" onClick={endWorkout}>End workout</button>
            <button className="btn sm" onClick={() => setVoice((v) => !v)} aria-pressed={voice}>Voice {voice ? 'on' : 'off'}</button>
            {/* The coach was only reachable on the setup screen, which is
                exactly where you are NOT when a question comes up. */}
            <button className="btn sm" aria-expanded={askCoach} onClick={() => setAskCoach((v) => !v)}>
              <Icon name="heart" /> {askCoach ? 'Hide coach' : 'Ask coach'}
            </button>
          </div>
          {askCoach && (
            <div style={{ marginTop: 10 }}>
              <CoachAgent
                key={`live-${stepIdx}`}
                session={{
                  exercise: step ? step.name : ex.label,
                  set_number: Math.min(sets.length + 1, step ? step.sets : 99),
                  total_sets: step ? step.sets : 1,
                  reps_target: step ? step.reps : Number(target) || null,
                  form_checked: !!formChecked,
                  plan_day: plan ? `${plan.title} · ${days[dayIdx]?.day || ''}`.trim() : null,
                }}
                speakReplies={voice}
                onSkipExercise={() => { setAskCoach(false); if (step) skipExercise(); }}
                onEndWorkout={() => { setAskCoach(false); endWorkout(); }}
              />
            </div>
          )}
          {sets.length > 0 && <p className="slate" style={{ fontSize: 12, marginTop: 10 }}>Done: {sets.map((s, i) => `set ${i + 1} — ${s.reps} reps`).join(', ')}</p>}
          {step && upNext && stage === 'live' && <p className="slate" style={{ fontSize: 12, marginTop: 6 }}>Up next: {upNext.name}</p>}
        </div>
      </div>

      {stage === 'saving' && <p className="slate">Saving your workout and preparing your debrief…</p>}

      {stage === 'done' && queue && (
        <div>
          <b style={{ fontSize: 14 }}>{results.length ? `Session complete — ${results.length} of ${queue.length} exercises done` : 'Session ended before any exercise was completed'}</b>
          {results.map((r, i) => (
            <div className="card" key={i} style={{ padding: 12, marginTop: 10 }}>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}><b className="grow" style={{ fontSize: 13 }}>{r.name}</b><span className={`pill${r.formChecked ? '' : ' gray'}`}>{r.formChecked ? 'Form-checked' : 'Rep-counted'}</span></div>
              <SetLines sets={r.sets} />
              {(r.debrief?.work_on || []).filter(Boolean).length > 0 && <p style={{ fontSize: 12.5, marginTop: 6 }}><b>Work on:</b> {r.debrief.work_on.filter(Boolean).join(' ')}</p>}
              {r.debrief?.next_session && <p style={{ fontSize: 12.5 }}><b>Next session:</b> {r.debrief.next_session}</p>}
              {r.tracker && !r.debrief && <small className="slate">Preparing feedback…</small>}
            </div>
          ))}
          <small className="slate" style={{ display: 'block', marginTop: 8 }}>Every exercise here is saved to your workout history. Form feedback is only given for movements the coach has specific rules for.</small>
          <button className="btn primary sm" style={{ marginTop: 8 }} onClick={() => { setQueue(null); setStage('setup'); }}>New workout</button>
        </div>
      )}

      {stage === 'done' && !queue && (
        <div>
          <b style={{ fontSize: 14 }}>{debrief?.headline || `${ex.label} workout saved`}</b>
          <SetLines sets={sets} />
          {(debrief?.went_well || []).filter(Boolean).length > 0 && <p style={{ fontSize: 12.5, marginTop: 8 }}><b>Went well:</b> {debrief.went_well.filter(Boolean).join(' ')}</p>}
          {(debrief?.work_on || []).filter(Boolean).length > 0 && <p style={{ fontSize: 12.5 }}><b>Work on:</b> {debrief.work_on.filter(Boolean).join(' ')}</p>}
          {debrief?.next_session && <p style={{ fontSize: 12.5 }}><b>Next session:</b> {debrief.next_session}</p>}
          <button className="btn primary sm" style={{ marginTop: 8 }} onClick={() => setStage('setup')}>New workout</button>
        </div>
      )}

      {error && <p style={{ color: 'var(--warn-orange, #c0392b)', fontSize: 12.5, marginTop: 8 }}>{error}</p>}
      <p className="slate" style={{ fontSize: 11, marginTop: 10 }}>Camera feedback is an estimate, not a substitute for an in-person trainer. Stop if you feel pain, dizziness, chest discomfort or unusual shortness of breath, and seek medical advice.</p>
    </div>
  );
}
