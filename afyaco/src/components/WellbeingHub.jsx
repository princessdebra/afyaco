import { useEffect, useRef, useState } from 'react';
import Icon from './Icon';
import ChallengeDetailModal from './ChallengeDetailModal';
import MicrostepModal from './MicrostepModal';
import { api } from '../api/client';
import { OPEN_WELLNESS_EVENT } from './WellnessWidget';

// Opens the floating assistant on a particular thread (general | activity |
// reflection) so a check-in doesn't land in the middle of another chat.
function openWellness(kind = 'general') {
  window.dispatchEvent(new CustomEvent(OPEN_WELLNESS_EVENT, { detail: { kind } }));
}

const GOALS = [
  { id: 'sleep', label: 'Better sleep', icon: 'moon' },
  { id: 'stress', label: 'Manage stress', icon: 'wind' },
  { id: 'physical_activity', label: 'Be more active', icon: 'activity' },
  { id: 'nutrition', label: 'Healthy eating', icon: 'leaf' },
  { id: 'mental_wellbeing', label: 'Mental wellbeing', icon: 'heart' },
  { id: 'social_wellbeing', label: 'Social wellbeing', icon: 'users' },
  { id: 'workplace_wellbeing', label: 'Wellbeing at work', icon: 'briefcase' },
  { id: 'condition_management', label: 'Manage a condition', icon: 'shield' },
  { id: 'general_wellbeing', label: 'General wellbeing', icon: 'star' },
];

const SCALES = [
  { key: 'mood', label: 'How are you feeling?', low: 'Low', high: 'Great' },
  { key: 'energy', label: 'Energy today', low: 'Very low', high: 'Very high' },
  { key: 'sleep', label: 'How did you sleep?', low: 'Poor', high: 'Good' },
];

const goalMeta = (area) => GOALS.find((g) => g.id === area) || { label: area.replace(/_/g, ' '), icon: 'star' };

const inputStyle = { width: '100%', fontFamily: 'inherit', fontSize: 13, padding: '8px 10px', borderRadius: 8, border: '1px solid var(--border)' };

function Section({ title, hint, right, children, style }) {
  return (
    <div className="card" style={{ marginBottom: 14, ...style }}>
      <div className="card-head" style={{ marginBottom: hint ? 6 : 14 }}>
        <h3 style={{ margin: 0 }}>{title}</h3>
        {right}
      </div>
      {hint && <p className="slate" style={{ fontSize: 12.5, margin: '0 0 14px' }}>{hint}</p>}
      {children}
    </div>
  );
}

// A small, quiet confirmation that sits where the action happened and clears
// itself after a few seconds — replaces the full-width orange banner that
// used to sit at the top of the page and had to be scrolled up to see.
function Toast({ scope, toast }) {
  if (!toast || toast.scope !== scope) return null;
  return (
    <div className="notice ok" style={{ margin: '0 0 12px', padding: '8px 12px', fontSize: 12.5 }}>
      <Icon name="check" style={{ width: 14, height: 14 }} />
      <div>{toast.text}</div>
    </div>
  );
}

// The member's own wellbeing space: a daily check-in, goals, a personalised
// suggestion, challenges and journeys, and privacy controls. Deliberately a
// full page rather than a panel inside the chat — the assistant is for
// conversation, this is for the structured things you manage yourself.
//
// Layout follows "how am I doing / what should I do today / what can I join
// next": the check-in is the primary daily interaction up top, points and
// streaks are compact supporting numbers underneath it (not competing for
// attention), and challenges are split into what's active versus what's
// available so the two don't look like the same kind of thing.
// One question at a time. Three 5-point scales side by side read as a form to
// fill in; asked one at a time it reads as three taps, which is what it
// actually is. Answering advances automatically, and the dots go back.
function CheckInWizard({ scores, setScores, busy, onSave }) {
  const [step, setStep] = useState(0);
  const advance = useRef(null);
  useEffect(() => () => clearTimeout(advance.current), []);

  const s = SCALES[step];
  const answered = SCALES.filter((x) => scores[x.key]).length;
  const last = step === SCALES.length - 1;

  function choose(n) {
    setScores((v) => ({ ...v, [s.key]: n }));
    // A beat before moving on, so the member sees their answer register
    // rather than the question vanishing under their finger.
    if (!last) {
      clearTimeout(advance.current);
      advance.current = setTimeout(() => setStep((i) => Math.min(i + 1, SCALES.length - 1)), 220);
    }
  }

  return (
    <>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 12, flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', gap: 6 }} role="tablist" aria-label="Check-in questions">
          {SCALES.map((x, i) => (
            <button
              key={x.key}
              role="tab"
              aria-selected={i === step}
              aria-label={`${x.label}${scores[x.key] ? ` — answered ${scores[x.key]} of 5` : ''}`}
              onClick={() => setStep(i)}
              style={{
                width: 26, height: 6, padding: 0, borderRadius: 99, cursor: 'pointer', border: 0,
                background: i === step ? 'var(--teal-primary)' : scores[x.key] ? 'var(--teal-soft)' : 'var(--border)',
              }}
            />
          ))}
        </div>
        <small className="slate">Question {step + 1} of {SCALES.length} · optional, skip any day you like</small>
      </div>

      <div style={{ fontSize: 15, fontWeight: 700 }}>{s.label}</div>
      <small className="slate" style={{ display: 'block', margin: '2px 0 10px' }}>{s.low} → {s.high}</small>
      <div style={{ display: 'flex', gap: 8, maxWidth: 420 }}>
        {[1, 2, 3, 4, 5].map((n) => (
          <button
            key={n}
            className={`btn${scores[s.key] === n ? ' primary' : ''}`}
            style={{ flex: 1, height: 46, padding: 0, fontSize: 15 }}
            aria-label={`${s.label}: ${n} of 5`}
            aria-pressed={scores[s.key] === n}
            onClick={() => choose(n)}
          >{n}</button>
        ))}
      </div>

      <div style={{ display: 'flex', gap: 8, marginTop: 16, flexWrap: 'wrap', alignItems: 'center' }}>
        {step > 0 && <button className="btn sm" onClick={() => { clearTimeout(advance.current); setStep((i) => i - 1); }}>Back</button>}
        {!last && scores[s.key] ? <button className="btn sm" onClick={() => { clearTimeout(advance.current); setStep((i) => i + 1); }}>Next</button> : null}
        {last && (
          <button className="btn primary" disabled={busy || answered < SCALES.length} onClick={onSave}>
            Save check-in
          </button>
        )}
        {last && answered < SCALES.length && <small className="slate">Answer all three to save.</small>}
      </div>
    </>
  );
}

export default function WellbeingHub() {
  const [profile, setProfile] = useState(null);
  const [rewards, setRewards] = useState(null);
  const [chal, setChal] = useState({ available: [], mine: [] });
  const [catalogue, setCatalogue] = useState([]);
  const [recommended, setRecommended] = useState(null); // null = not loaded yet
  const [intentions, setIntentions] = useState([]);
  const [reflection, setReflection] = useState(null); // { week_start, due, existing }
  const [picked, setPicked] = useState([]);
  const [editGoals, setEditGoals] = useState(false);
  const [scores, setScores] = useState({ mood: 0, energy: 0, sleep: 0 });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [toast, setToast] = useState(null); // { scope: 'checkin'|'challenges'|'data'|'recommended'|'reflection', text }
  const [detailChallenge, setDetailChallenge] = useState(null);
  const [openStep, setOpenStep] = useState(null); // activity whose instructions are open

  // Recommended-for-you's own small flow: try -> optional plan. Reflection on
  // how it went happens conversationally in the wellness chat, not here.
  const [justTried, setJustTried] = useState(null); // { title } of the step just tried
  const [planOpen, setPlanOpen] = useState(false);
  const [planFreq, setPlanFreq] = useState('');
  const [planTime, setPlanTime] = useState('');

  useEffect(() => {
    if (!toast) return undefined;
    const t = setTimeout(() => setToast(null), 5000);
    return () => clearTimeout(t);
  }, [toast]);

  // Trying a step immediately drops it down the ranking (its cooldown kicks
  // in), so the reload right afterwards hands back a DIFFERENT recommendation.
  // The acknowledgement therefore can't hang off the current recommendation -
  // it holds its own copy of what was just tried, and clears on a timer. That
  // is what previously made the follow-up vanish the instant it appeared.
  const recommendedId = recommended && recommended.length > 0 ? recommended[0].id : null;
  useEffect(() => {
    setPlanOpen(false);
    setPlanFreq('');
    setPlanTime('');
  }, [recommendedId]);

  // No timer here on purpose: this used to clear itself after a few seconds,
  // which swapped the card out from under the member mid-read. It stays until
  // they ask for another suggestion.

  async function load() {
    try {
      const p = await api.getWellbeingProfile();
      setProfile(p);
      if (p.consent) {
        const [r, c, j, rec, intents, refl] = await Promise.all([
          api.getWellbeingRewards().catch(() => null),
          api.listChallenges().catch(() => ({ available: [], mine: [] })),
          api.getJourneyCatalogue().catch(() => []),
          api.getRecommendedMicrosteps().catch(() => []),
          api.listIntentions().catch(() => []),
          api.getCurrentReflection().catch(() => null),
        ]);
        setRewards(r);
        setChal(c);
        setCatalogue(j);
        setRecommended(rec);
        setIntentions(intents);
        setReflection(refl);
      }
    } catch (err) {
      setError(err.message || 'Could not load your wellbeing information.');
    }
  }
  useEffect(() => { load(); }, []);

  async function run(fn) {
    setBusy(true);
    setError('');
    try {
      await fn();
      await load();
    } catch (err) {
      setError(err.message || 'Something went wrong — please try again.');
    } finally {
      setBusy(false);
    }
  }

  if (error && !profile) return <div className="notice"><Icon name="alert" /><div>{error}</div></div>;
  if (!profile) return <p className="slate">Loading…</p>;

  // ---- not opted in yet -------------------------------------------------
  if (!profile.consent) {
    return (
      <Section title="Personalised wellbeing support" hint="Optional, and separate from using the wellness chat.">
        <p style={{ fontSize: 13.5, marginTop: 0 }}>
          Set a few wellbeing goals and do a short daily check-in, and Afyaco can suggest small steps that fit you,
          and show your progress over time. You choose what to share, and you can view, change or delete it at any time.
        </p>
        <p className="slate" style={{ fontSize: 12.5 }}>
          Check-ins are your own view of how you are doing. They are not a medical assessment, and nothing here is
          shared with your insurer.
        </p>
        {error && <p style={{ color: 'var(--red)', fontSize: 12.5 }}>{error}</p>}
        <button className="btn primary" disabled={busy} onClick={() => run(() => api.giveProfilingConsent())}>
          Turn on personalised support
        </button>
      </Section>
    );
  }

  const goals = profile.goals.map((g) => g.area);
  const showGoalPicker = editGoals || goals.length === 0;
  const recommendedItem = recommended && recommended.length > 0 ? recommended[0] : null;

  return (
    <div>
      {error && <div className="notice"><Icon name="alert" /><div>{error}</div></div>}

      {/* ---- 1. today's check-in — the primary daily interaction ---- */}
      <Section title="Today's wellbeing check-in">
        {profile.checked_in_today ? (
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <div style={{ width: 40, height: 40, borderRadius: '50%', background: 'var(--teal-soft)', display: 'grid', placeItems: 'center', flexShrink: 0 }}>
              <Icon name="check" style={{ color: 'var(--teal-deep)' }} />
            </div>
            <div style={{ flex: 1, minWidth: 0 }}>
              <p style={{ margin: 0, fontSize: 13.5 }}>
                {toast && toast.scope === 'checkin' ? toast.text : "You've checked in today. Great job making time for yourself."}
              </p>
              <small style={{ color: 'var(--teal-deep)', fontWeight: 600 }}>Next check-in: tomorrow</small>
            </div>
          </div>
        ) : (
          <CheckInWizard
            scores={scores}
            setScores={setScores}
            busy={busy}
            onSave={() => run(async () => {
              const low = scores.mood <= 2;
              await api.postWellbeingCheckin(scores);
              setScores({ mood: 0, energy: 0, sleep: 0 });
              setToast({ scope: 'checkin', text: low ? 'Saved. If today feels heavy, the wellness assistant is there whenever you want to talk.' : 'Check-in saved.' });
            })}
          />
        )}
      </Section>

      {/* ---- 2. compact supporting numbers — not competing with the check-in ---- */}
      <div className="kpi-row" style={{ marginBottom: 14 }}>
        <div className="kpi"><small>Points</small><b>{rewards?.points ?? 0}</b></div>
        <div className="kpi"><small>Current streak</small><b>{rewards?.streak_days ?? 0}<span style={{ fontSize: 13, fontWeight: 500 }}> days</span></b></div>
        <div className="kpi"><small>Best streak</small><b>{rewards?.best_streak_days ?? 0}<span style={{ fontSize: 13, fontWeight: 500 }}> days</span></b></div>
      </div>

      {/* ---- 3. goals ---- */}
      <Section
        title="What would you like to improve?"
        hint="Choose the areas that matter most to you — your suggestions below follow these. You can change them at any time."
        right={goals.length > 0 && !editGoals && (
          <button className="btn sm" onClick={() => { setPicked(goals); setEditGoals(true); }}>Edit goals</button>
        )}
      >
        {showGoalPicker ? (
          <>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))', gap: 10, marginBottom: 14 }}>
              {GOALS.map((g) => {
                const selected = picked.includes(g.id);
                return (
                  <button
                    key={g.id}
                    aria-pressed={selected}
                    onClick={() => setPicked((p) => (p.includes(g.id) ? p.filter((x) => x !== g.id) : [...p, g.id]))}
                    style={{
                      display: 'flex', alignItems: 'center', gap: 10, textAlign: 'left', padding: '12px 14px',
                      borderRadius: 12, border: `1.5px solid ${selected ? 'var(--teal-deep)' : 'var(--border)'}`,
                      background: selected ? 'var(--teal-pale)' : '#fff', cursor: 'pointer', font: 'inherit',
                    }}
                  >
                    <Icon name={g.icon} style={{ color: selected ? 'var(--teal-deep)' : 'var(--slate)', flexShrink: 0 }} />
                    <span style={{ fontSize: 13, fontWeight: 600 }}>{g.label}</span>
                  </button>
                );
              })}
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <button className="btn primary" disabled={busy || picked.length === 0}
                onClick={() => run(async () => { await api.setWellbeingGoals(picked); setEditGoals(false); })}>Save goals</button>
              {goals.length > 0 && <button className="btn" onClick={() => setEditGoals(false)}>Cancel</button>}
            </div>
          </>
        ) : (
          <div className="chips">
            {goals.map((a) => {
              const g = goalMeta(a);
              return (
                <button key={a} className="on" aria-disabled="true" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <Icon name={g.icon} style={{ width: 14, height: 14 }} /> {g.label}
                </button>
              );
            })}
          </div>
        )}
      </Section>

      {/* ---- 4. recommended for you — one real, live suggestion ---- */}
      {justTried ? (
        <Section title="Recommended for you" right={<span className="chips"><button className="on" aria-disabled="true" style={{ fontSize: 11 }}>Tried</button></span>}>
          <div style={{ display: 'flex', gap: 12, alignItems: 'flex-start' }}>
            <div style={{ width: 38, height: 38, borderRadius: 10, background: 'var(--teal-soft)', display: 'grid', placeItems: 'center', flexShrink: 0 }}>
              <Icon name="check" style={{ color: 'var(--teal-deep)', width: 18, height: 18 }} />
            </div>
            <div style={{ flex: 1, minWidth: 0 }}>
              <b style={{ fontSize: 14 }}>{justTried.title}</b>
              <p className="slate" style={{ margin: '2px 0 0', fontSize: 13 }}>Marked as tried — nice work. That's +5 points, yours either way.</p>
            </div>
          </div>
          <div style={{ marginTop: 14, display: 'flex', alignItems: 'center', gap: 10, padding: '10px 12px', background: 'var(--bg)', borderRadius: 10, flexWrap: 'wrap' }}>
            <Icon name="chat" style={{ color: 'var(--teal-deep)', flexShrink: 0 }} />
            <div style={{ flex: 1, minWidth: 160, fontSize: 12.5 }}>
              The assistant has asked how it went under <b>Activities</b> in your chat — reply in your own words, or don't. Either way the points are yours.
            </div>
            <button className="btn sm" onClick={() => openWellness('activity')}>Open chat</button>
          </div>
          <button className="btn sm" style={{ marginTop: 10 }} onClick={() => setJustTried(null)}>Show another suggestion</button>
        </Section>
      ) : recommendedItem && (
        <Section title="Recommended for you" right={<span className="chips"><button className="on" aria-disabled="true" style={{ fontSize: 11 }}>Based on your goals</button></span>}>
          <Toast scope="recommended" toast={toast} />
          <div style={{ display: 'flex', gap: 12, alignItems: 'flex-start' }}>
            <div style={{ width: 38, height: 38, borderRadius: 10, background: 'var(--teal-soft)', display: 'grid', placeItems: 'center', flexShrink: 0 }}>
              <Icon name="wind" style={{ color: 'var(--teal-deep)', width: 18, height: 18 }} />
            </div>
            <div style={{ flex: 1, minWidth: 0 }}>
              <b style={{ fontSize: 14 }}>{recommendedItem.title}</b>
              <p className="slate" style={{ margin: '2px 0 6px', fontSize: 13 }}>{recommendedItem.description}</p>
              <small style={{ color: 'var(--teal-deep)', fontWeight: 600 }}>{recommendedItem.duration}</small>
            </div>
          </div>

          {/* Side by side: the primary action keeps the weight by growing to
              fill the row, while planning stays a secondary choice next to it
              rather than a second full-width button stacked underneath. */}
          <div style={{ display: 'flex', gap: 8, marginTop: 14, flexWrap: 'wrap' }}>
            {/* Opens the instructions first. Nothing is recorded until they
                say they've done it, inside the modal. */}
            <button
              className="btn primary" style={{ flex: '1 1 220px' }} disabled={busy}
              onClick={() => setOpenStep(recommendedItem)}
            >Try this activity</button>
            <button className="btn" style={{ flex: '0 1 auto' }} onClick={() => setPlanOpen((v) => !v)} aria-expanded={planOpen}>
              {planOpen ? 'Cancel' : 'Plan when to do this'}
            </button>
          </div>
          {planOpen && (
            <div style={{ marginTop: 10, padding: 12, border: '1px solid var(--border)', borderRadius: 10 }}>
              <small className="slate" style={{ display: 'block', marginBottom: 8 }}>
                How often, and when? Your own words — this is just a note to yourself, nothing is scheduled or sent automatically.
              </small>
              <input placeholder="How often, e.g. Mon, Wed, Fri" value={planFreq} onChange={(e) => setPlanFreq(e.target.value)} style={{ ...inputStyle, marginBottom: 6 }} />
              <input placeholder="When (optional), e.g. After lunch" value={planTime} onChange={(e) => setPlanTime(e.target.value)} style={{ ...inputStyle, marginBottom: 8 }} />
              <button
                className="btn sm primary" disabled={busy || !planFreq.trim()}
                onClick={() => run(async () => {
                  await api.setIntention(recommendedItem.id, planFreq.trim(), planTime.trim() || null);
                  setPlanFreq(''); setPlanTime(''); setPlanOpen(false);
                  setToast({ scope: 'recommended', text: 'Saved your plan — see it under "Your plans" below.' });
                })}
              >Save plan</button>
            </div>
          )}
        </Section>
      )}

      {/* ---- your plans (personal action plans) ---- */}
      {intentions.length > 0 && (
        <Section title="Your plans" hint="What you've told yourself you'll do. Nothing here is scheduled or sent automatically — it's just a note to yourself.">
          <div style={{ display: 'grid', gap: 2 }}>
            {intentions.map((p) => (
              <div key={p.id} style={{ display: 'flex', gap: 10, alignItems: 'center', padding: '10px 0', borderBottom: '1px solid var(--border)' }}>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <b style={{ fontSize: 13 }}>{p.microstep_title}</b>
                  <p className="slate" style={{ margin: '2px 0 0', fontSize: 12.5 }}>{p.frequency}{p.preferred_time ? ` · ${p.preferred_time}` : ''}</p>
                </div>
                <button className="btn sm" disabled={busy} onClick={() => run(() => api.deleteIntention(p.id))}>Remove</button>
              </div>
            ))}
          </div>
        </Section>
      )}

      {/* ---- weekly reflection — asked conversationally in chat, not a form ---- */}
      {reflection?.due && (
        <section className="card" style={{ padding: 22, marginBottom: 14 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 14 }}>
            <Icon name="chat" style={{ color: 'var(--teal-deep)', flexShrink: 0 }} />
            <b style={{ flex: 1, fontSize: 15 }}>Your weekly reflection</b>
            <span className="pill" style={{ flexShrink: 0 }}>Optional</span>
          </div>
          <p style={{ margin: '0 0 10px', fontSize: 15, fontWeight: 700 }}>Take a moment to reflect on your week.</p>
          <p style={{ margin: '0 0 6px', fontSize: 14.5 }}>
            What went well? What felt challenging? What would you like to focus on next week?
          </p>
          <small className="slate" style={{ display: 'block', marginBottom: 16 }}>
            About 3 minutes · You can do this whenever you&apos;re ready.
          </small>
          <button className="btn primary block" onClick={() => openWellness('reflection')}>Start my reflection</button>
        </section>
      )}

      {/* ---- 5. active challenges ---- */}
      {chal.mine.length > 0 && (
        <Section title="Your active challenges">
          <Toast scope="challenges" toast={toast} />
          {chal.mine.map((c) => (
            <div key={c.id} style={{ border: '1px solid var(--border)', borderRadius: 14, padding: 16, marginBottom: 12 }}>
              <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start', flexWrap: 'wrap' }}>
                <b style={{ flex: 1, minWidth: 140 }}>{c.title}</b>
                <span className="chips"><button className="on" aria-disabled="true" style={{ fontSize: 11 }}>{c.status === 'paused' ? 'Paused' : 'In progress'}</button></span>
              </div>
              <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', margin: '4px 0 10px' }}>
                <small className="slate">Day {c.day} of {c.duration_days}</small>
                <small style={{ color: 'var(--teal-deep)', fontWeight: 600 }}>{c.logged_days} of {c.target_days} activities completed</small>
              </div>
              <div style={{ height: 8, background: 'var(--border)', borderRadius: 4, marginBottom: 10 }} aria-hidden="true">
                <div style={{ width: `${Math.min(100, (c.logged_days / c.target_days) * 100)}%`, height: '100%', background: 'var(--teal-deep)', borderRadius: 4 }} />
              </div>
              {c.status === 'paused' ? (
                <p className="slate" style={{ margin: '0 0 12px', fontSize: 13 }}>
                  It's okay to pause — wellbeing isn't about being perfect. You can pick up where you left off whenever you're ready.
                </p>
              ) : c.today_activity && (
                <div style={{ margin: '0 0 12px' }}>
                  <small className="slate" style={{ textTransform: 'uppercase', letterSpacing: '.03em', fontSize: 10.5 }}>Today's activity</small>
                  <p style={{ margin: '2px 0 0', fontSize: 13.5, fontWeight: 600 }}>{c.today_activity}</p>
                </div>
              )}
              <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                {c.status === 'paused' ? (
                  <button className="btn sm primary" disabled={busy} onClick={() => run(async () => {
                    await api.resumeChallenge(c.id);
                    setToast({ scope: 'challenges', text: 'Welcome back — continuing right where you left off.' });
                  })}>Continue your challenge</button>
                ) : c.tracking === 'self_report' ? (
                  <button className="btn sm primary" disabled={busy || c.logged_today} onClick={() => run(async () => {
                    const r = await api.logChallengeDay(c.id);
                    setToast({
                      scope: 'challenges',
                      text: r.completed
                        ? `Challenge complete — well done! +${r.points} points. Look out for a message in your wellness chat shortly.`
                        : `Logged for today. +${r.points} points.`,
                    });
                  })}>{c.logged_today ? 'Completed ✓' : 'I did it today'}</button>
                ) : (
                  <small className="slate">Counts automatically when you save a daily check-in.</small>
                )}
                <span style={{ flex: 1 }} />
                {c.status !== 'paused' && (
                  <button className="btn sm" disabled={busy} onClick={() => run(() => api.pauseChallenge(c.id))}>Pause</button>
                )}
                <button className="btn sm" disabled={busy} onClick={() => run(() => api.leaveChallenge(c.id))}>Leave</button>
              </div>
            </div>
          ))}
        </Section>
      )}

      {/* ---- 6. challenges you can join — a card grid, not a wall of text ---- */}
      <Section
        title={chal.mine.length > 0 ? 'More challenges you can join' : 'Challenges'}
        hint="Short, gentle programmes — join one at a time or two at most, and leave whenever you like. No pressure about a missed day."
      >
        {chal.mine.length === 0 && <Toast scope="challenges" toast={toast} />}
        {chal.available.length === 0 ? (
          <p className="slate" style={{ margin: 0, fontSize: 13 }}>
            No challenges are open to join right now. New ones are added once they've been checked by our clinical
            reviewers — we'll show them here as soon as they're ready.
          </p>
        ) : (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(230px, 1fr))', gap: 12 }}>
            {chal.available.map((c) => (
              <button
                key={c.code}
                onClick={() => setDetailChallenge(c)}
                style={{
                  textAlign: 'left', border: '1px solid var(--border)', borderRadius: 14, padding: 16,
                  background: '#fff', cursor: 'pointer', font: 'inherit', display: 'flex', flexDirection: 'column', gap: 8,
                }}
              >
                <b style={{ fontSize: 14 }}>{c.title}</b>
                <p className="slate" style={{ margin: 0, fontSize: 12.5, flex: 1 }}>{c.intro || c.description}</p>
                <div style={{ display: 'flex', gap: 10, fontSize: 11.5 }} className="slate">
                  <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}><Icon name="cal" style={{ width: 13, height: 13 }} /> {c.duration_days} days</span>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}><Icon name="check" style={{ width: 13, height: 13 }} /> {c.target_days} activities</span>
                </div>
                <span style={{ color: 'var(--teal-deep)', fontSize: 12.5, fontWeight: 600 }}>View challenge →</span>
              </button>
            ))}
          </div>
        )}
      </Section>

      {openStep && (
        <MicrostepModal
          step={openStep}
          busy={busy}
          onClose={() => setOpenStep(null)}
          // Deliberately not run(): that swallows the error into the page
          // notice behind the modal. Letting it propagate keeps the modal
          // open and tells the member there, where they are looking.
          onDone={async () => {
            setBusy(true);
            setError('');
            try {
              const title = openStep.title;
              await api.tryMicrostep(openStep.id);
              setJustTried({ title });
              // The question is already waiting in the activity thread by the
              // time this resolves, so open straight onto it.
              openWellness('activity');
              await load();
            } finally {
              setBusy(false);
            }
          }}
        />
      )}

      {detailChallenge && (
        <ChallengeDetailModal
          challenge={detailChallenge}
          busy={busy}
          onClose={() => setDetailChallenge(null)}
          onJoin={(code) => run(async () => {
            await api.joinChallenge(code);
            setToast({ scope: 'challenges', text: `You've joined "${detailChallenge.title}".` });
          })}
        />
      )}

      {/* ---- 7. guided journeys ---- */}
      <Section title="Guided journeys" hint="A week of one small step a day, delivered in your wellness chat.">
        {profile.journey ? (
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
            <b style={{ flex: 1, minWidth: 160 }}>{profile.journey.title}</b>
            <small className="slate">Day {profile.journey.day} of {profile.journey.days}</small>
            <button className="btn sm" disabled={busy} onClick={() => run(() => api.stopJourney(profile.journey.id))}>Stop</button>
          </div>
        ) : catalogue.length === 0 ? (
          <p className="slate" style={{ margin: 0, fontSize: 13 }}>No journeys are available right now.</p>
        ) : catalogue.map((j) => (
          <div key={j.code} style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', borderTop: '1px solid var(--border)', padding: '12px 0' }}>
            <span style={{ flex: 1, minWidth: 180 }}><b>{j.title}</b><br /><small className="slate">{j.blurb}</small></span>
            <button className="btn sm primary" disabled={busy} onClick={() => run(() => api.startJourney(j.code))}>Start</button>
          </div>
        ))}
      </Section>

      {/* ---- 8. recognition ---- */}
      {rewards && (
        <Section title="Recognition" hint="Small acknowledgements of the effort you've recorded. They can't be exchanged for prizes, discounts or anything else — and there's no leaderboard.">
          <div className="chips">
            {rewards.badges.map((b) => (
              <button key={b.code} className={b.earned ? 'on' : ''} aria-disabled="true" title={b.description}
                style={{ opacity: b.earned ? 1 : 0.5, cursor: 'default' }}>
                {b.earned ? '✓ ' : ''}{b.title}
              </button>
            ))}
          </div>
        </Section>
      )}

      {/* ---- 9. settings & privacy ---- */}
      <Section title="Reminders and privacy">
        <div style={{ marginBottom: 16 }}>
          <b style={{ fontSize: 13.5 }}>Daily check-in reminder</b>
          <p className="slate" style={{ margin: '2px 0 8px', fontSize: 12.5 }}>
            An in-app notification with no details in it. Off unless you turn it on.
          </p>
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
            <label style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 13 }}>
              <input type="checkbox" checked={profile.reminders?.enabled || false} disabled={busy}
                onChange={(e) => run(() => api.setWellbeingReminders(e.target.checked, profile.reminders?.hour ?? 8))} />
              Remind me
            </label>
            <label style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 13 }}>
              at
              <select value={profile.reminders?.hour ?? 8} disabled={busy}
                onChange={(e) => run(() => api.setWellbeingReminders(profile.reminders?.enabled || false, Number(e.target.value)))}>
                {Array.from({ length: 17 }, (_, i) => i + 5).map((h) => (
                  <option key={h} value={h}>{String(h).padStart(2, '0')}:00</option>
                ))}
              </select>
              <small className="slate">East Africa Time</small>
            </label>
          </div>
        </div>

        <div style={{ borderTop: '1px solid var(--border)', paddingTop: 14 }}>
          <b style={{ fontSize: 13.5 }}>Your data</b>
          <p className="slate" style={{ margin: '2px 0 10px', fontSize: 12.5 }}>
            Turn personalised support off, or delete everything you've shared. If a chat was flagged for your safety it
            is kept for a limited time and then removed automatically.
          </p>
          <Toast scope="data" toast={toast} />
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button className="btn sm" disabled={busy} onClick={() => run(async () => {
              const r = await api.deleteChatHistory();
              setToast({ scope: 'data', text: `Deleted ${r.deleted} chat${r.deleted === 1 ? '' : 's'}.${r.retained ? ` ${r.retained} safety-flagged chat${r.retained === 1 ? '' : 's'} kept for up to ${r.retention_days} days.` : ''}` });
            })}>Delete my chat history</button>
            <button className="btn sm" disabled={busy} onClick={() => run(() => api.withdrawProfilingConsent(false))}>Turn off personalised support</button>
            <button className="btn sm" disabled={busy} onClick={() => {
              if (window.confirm('Delete your goals, check-ins, challenges and activity history? This cannot be undone.')) {
                run(() => api.withdrawProfilingConsent(true));
              }
            }}>Delete my wellbeing data</button>
          </div>
        </div>
      </Section>

      <p className="slate" style={{ fontSize: 12.5 }}>
        Want to talk something through?{' '}
        <button className="btn sm" onClick={() => openWellness('general')}>
          <Icon name="heart" /> Open the wellness assistant
        </button>
      </p>
    </div>
  );
}
