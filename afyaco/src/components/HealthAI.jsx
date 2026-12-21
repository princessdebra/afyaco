import { useCallback, useEffect, useRef, useState } from 'react';
import WellbeingHub from './WellbeingHub';
import Icon from './Icon';
import { api } from '../api/client';
import { OPEN_WELLNESS_EVENT } from './WellnessWidget';
import FormCoach from './FormCoach';
import PlanView from './PlanView';

const GROUPS = [
  ['nutrition', 'Nutrition', [['food', 'Food & Calories'], ['cook', 'What Can I Cook?']]],
  ['fitness', 'Fitness', [['coach', 'Home Plan'], ['gym', 'Gym Plan'], ['form', 'Live Form Coach'], ['progress', 'Progress']]],
  ['wellness', 'Wellness', [['wellbeing', 'My Wellbeing'], ['chat', 'Wellness Chat']]],
];
const field = { width: '100%', padding: '9px 10px', border: '1px solid var(--line, #dfe6e6)', borderRadius: 8, font: 'inherit', fontSize: 13 };
const label = { display: 'block', fontSize: 12, fontWeight: 600, marginBottom: 4 };
const errorStyle = { color: 'var(--warn-orange, #c0392b)', fontSize: 12.5, marginTop: 8 };
const fine = { fontSize: 11, marginTop: 10 };

// Phone photos are several MB; the vision model doesn't need more than ~1024px.
function downscale(file, max = 1024) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    const url = URL.createObjectURL(file);
    img.onload = () => {
      const scale = Math.min(1, max / Math.max(img.width, img.height));
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(img.width * scale);
      canvas.height = Math.round(img.height * scale);
      canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
      URL.revokeObjectURL(url);
      resolve(canvas.toDataURL('image/jpeg', 0.85));
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('Could not read that image.')); };
    img.src = url;
  });
}

function useEntries(kind) {
  const [entries, setEntries] = useState([]);
  const reload = useCallback(() => api.listHealthEntries(kind).then(setEntries).catch(() => {}), [kind]);
  useEffect(() => { reload(); }, [reload]);
  const remove = async (id) => {
    if (!window.confirm('Delete this saved entry?')) return;
    try { await api.deleteHealthEntry(id); } catch { /* reload shows the truth either way */ }
    reload();
  };
  return { entries, reload, remove };
}

const fmtWhen = (iso) => new Date(iso).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
const list = (xs) => (xs || []).filter(Boolean);

function History({ title, entries, onOpen, onDelete, right, activeId, summary }) {
  if (!entries.length) return null;
  return (
    <div style={{ marginTop: 16, borderTop: '1px solid var(--line, #dfe6e6)', paddingTop: 12 }}>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginBottom: 4 }}><b style={{ fontSize: 13 }}>{title}</b>{summary && <small className="slate" style={{ marginLeft: 'auto' }}>{summary}</small>}</div>
      {entries.map((e) => (
        <div className="list-row" key={e.id} style={{ padding: '7px 0', background: activeId === e.id ? 'var(--teal-soft, #eef8f6)' : undefined }}>
          <button onClick={() => onOpen(e)} className="grow" style={{ textAlign: 'left', background: 'none', border: 0, padding: 0, cursor: 'pointer', font: 'inherit', minWidth: 0 }}>
            <b style={{ display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{e.title}</b><small className="slate">{fmtWhen(e.created_at)}{e.result?.corrected ? ' · corrected by you' : ''}</small>
          </button>
          {right && <span style={{ whiteSpace: 'nowrap', fontSize: 12.5 }}>{right(e)}</span>}
          <button className="btn sm" onClick={() => onDelete(e.id)} aria-label={`Delete ${e.title}`}>Delete</button>
        </div>
      ))}
    </div>
  );
}

function PhotoPicker({ image, onPick, pickLabel, alt }) {
  return (
    <>
      <label className="btn" style={{ cursor: 'pointer' }}>
        <Icon name="file" /> {image ? 'Choose another photo' : pickLabel}
        <input type="file" accept="image/*" capture="environment" onChange={onPick} style={{ display: 'none' }} />
      </label>
      {image && <img src={image} alt={alt} style={{ display: 'block', width: '100%', maxHeight: 220, objectFit: 'cover', borderRadius: 10, marginTop: 10 }} />}
    </>
  );
}

function HealthNote({ considered }) {
  const c = list(considered?.conditions);
  const a = list(considered?.allergies);
  if (!c.length && !a.length) return null;
  return <p className="slate" style={{ fontSize: 12, marginBottom: 10 }}><Icon name="shield" /> Adapted to your health record{c.length ? ` — conditions: ${c.join(', ')}` : ''}{a.length ? ` — allergies: ${a.join(', ')}` : ''}.</p>;
}

function MealCorrection({ items, busy, onSave, onCancel }) {
  const [rows, setRows] = useState(() => items.map((i) => ({ name: i.name, grams: String(i.grams ?? '') })));
  const set = (idx, k, v) => setRows((r) => r.map((row, i) => (i === idx ? { ...row, [k]: v } : row)));
  const valid = rows.length > 0 && rows.every((r) => r.name.trim() && Number(r.grams) > 0);
  return (
    <div style={{ marginTop: 8 }}>
      <p className="slate" style={{ fontSize: 12, marginBottom: 6 }}>Fix anything the scan got wrong — the food, or how much of it there was.</p>
      {rows.map((r, i) => (
        <div key={i} style={{ display: 'flex', gap: 6, marginBottom: 6 }}>
          <input style={{ ...field, flex: 2, minWidth: 0 }} aria-label="Food" placeholder="Food" maxLength={120} value={r.name} onChange={(e) => set(i, 'name', e.target.value)} />
          <input style={{ ...field, flex: 1, minWidth: 0 }} aria-label="Grams" type="number" min="1" max="5000" placeholder="grams" value={r.grams} onChange={(e) => set(i, 'grams', e.target.value)} />
          <button className="btn sm" onClick={() => setRows((x) => x.filter((_, j) => j !== i))} aria-label={`Remove ${r.name || 'item'}`}>✕</button>
        </div>
      ))}
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
        <button className="btn sm" onClick={() => setRows((x) => [...x, { name: '', grams: '' }])}>+ Add food</button>
        <button className="btn primary sm" disabled={!valid || busy} onClick={() => onSave(rows.map((r) => ({ name: r.name.trim(), grams: Number(r.grams) })))}>{busy ? 'Recalculating…' : 'Save correction'}</button>
        <button className="btn sm" disabled={busy} onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}

function FoodScan() {
  const { entries, reload, remove } = useEntries('meal');
  const [activeId, setActiveId] = useState(null);
  const [image, setImage] = useState(null);
  const [note, setNote] = useState('');
  const [result, setResult] = useState(null);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function pick(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    setError(''); setResult(null); setActiveId(null); setEditing(false);
    try { setImage(await downscale(file)); } catch (err) { setError(err.message); }
  }

  async function analyse() {
    setBusy(true); setError(''); setResult(null); setEditing(false);
    try {
      const res = await api.scanFood(image, note);
      setResult(res.result); setActiveId(res.entry?.id || null);
      if (res.entry) reload();
    } catch (err) { setError(err.message || 'Could not analyse this photo.'); } finally { setBusy(false); }
  }

  async function saveCorrection(items) {
    setBusy(true); setError('');
    try {
      const entry = await api.correctMeal(activeId, items);
      setResult(entry.result); setEditing(false); reload();
    } catch (err) { setError(err.message || 'Could not save the correction.'); } finally { setBusy(false); }
  }

  const today = new Date().toDateString();
  const todayKcal = entries.filter((e) => new Date(e.created_at).toDateString() === today).reduce((s, e) => s + (Number(e.result?.total_calories) || 0), 0);
  const items = result?.items || [];

  return (
    <div>
      <p className="slate" style={{ fontSize: 12.5, marginBottom: 10 }}>Take or upload a photo of your meal. The AI identifies the foods and portions; calories come from a verified nutrition database.</p>
      <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', alignItems: 'flex-start' }}>
        <div style={{ flex: '1 1 220px', minWidth: 0 }}>
          <PhotoPicker image={image} onPick={pick} pickLabel="Choose meal photo" alt="Your meal" />
          {image && (
            <>
              <input style={{ ...field, marginTop: 10 }} placeholder="Optional: anything the photo can't show (e.g. fried in oil)" value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} />
              <button className="btn primary" style={{ marginTop: 10 }} disabled={busy} onClick={analyse}>{busy && !editing ? 'Analysing…' : 'Estimate calories'}</button>
            </>
          )}
        </div>
        {result && (
          <div style={{ flex: '2 1 280px', minWidth: 0 }}>
            {result.is_food === false ? <p className="slate">No food found in this photo. {result.notes}</p> : (
              <>
                <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginBottom: 6, flexWrap: 'wrap' }}>
                  <b style={{ fontSize: 26 }}>{Math.round(result.total_calories || 0)}</b><span className="slate">kcal</span>
                  <span className="pill gray" style={{ marginLeft: 'auto' }}>{result.corrected ? 'corrected by you' : 'AI reading — check the foods'}</span>
                </div>
                {editing ? <MealCorrection items={items} busy={busy} onSave={saveCorrection} onCancel={() => setEditing(false)} /> : (
                  <>
                    {items.map((it, i) => (
                      <div className="list-row" key={i} style={{ padding: '8px 0' }}>
                        <div className="grow" style={{ minWidth: 0 }}>
                          <b>{it.name}</b>
                          <small>{it.portion}{it.grams ? ` (~${it.grams} g)` : ''}{it.protein_g != null ? ` · P ${it.protein_g}g · C ${it.carbs_g}g · F ${it.fat_g}g` : ''}</small>
                          <small className="slate">{!it.source || it.source === 'AI estimate' ? 'Estimated' : `${it.source}: ${it.matched}`}</small>
                        </div>
                        <span style={{ whiteSpace: 'nowrap' }}>{it.calories != null ? `${Math.round(it.calories)} kcal` : '—'}</span>
                      </div>
                    ))}
                    {result.notes && !result.corrected && <p className="slate" style={{ fontSize: 12, marginTop: 6 }}>{result.notes}</p>}
                    {activeId && <button className="btn sm" style={{ marginTop: 8 }} onClick={() => setEditing(true)}>Not quite right? Correct it</button>}
                  </>
                )}
              </>
            )}
          </div>
        )}
      </div>
      {error && <p style={errorStyle}>{error}</p>}
      <History title="Meal log" entries={entries} activeId={activeId} summary={`Today: ${Math.round(todayKcal)} kcal`}
        right={(e) => `${Math.round(e.result?.total_calories || 0)} kcal`}
        onOpen={(e) => { setResult(e.result); setActiveId(e.id); setEditing(false); setError(''); }}
        onDelete={(id) => { if (id === activeId) { setResult(null); setActiveId(null); setEditing(false); } remove(id); }} />
      <p className="slate" style={fine}>Meals are saved to your log automatically; the photo itself is not stored. Portion sizes are judged from a photo, so totals are approximate and are not dietary or medical advice.</p>
    </div>
  );
}

function CookIdeas() {
  const { entries, reload, remove } = useEntries('recipes');
  const [activeId, setActiveId] = useState(null);
  const [image, setImage] = useState(null);
  const [note, setNote] = useState('');
  const [extra, setExtra] = useState('');
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function pick(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    setError(''); setResult(null); setActiveId(null);
    try { setImage(await downscale(file)); } catch (err) { setError(err.message); }
  }

  // `ingredients` given = the member corrected what the photo found, so the
  // photo isn't looked at again — their own kitchen beats the model's reading.
  async function suggest(ingredients) {
    setBusy(true); setError('');
    if (!ingredients) setResult(null);
    try {
      const res = await api.getRecipeIdeas(image, note, ingredients);
      setResult(res.result); setActiveId(res.entry?.id || null);
      if (res.entry) reload();
    } catch (err) { setError(err.message || 'Could not suggest recipes right now.'); } finally { setBusy(false); }
  }

  function removeIngredient(name) {
    const kept = result.ingredients.map((i) => i.name).filter((n) => n !== name);
    if (!kept.length) { setError('Keep at least one ingredient to get recipe ideas.'); return; }
    suggest(kept);
  }

  function addIngredient(e) {
    e.preventDefault();
    const name = extra.trim();
    if (!name) return;
    const names = result.ingredients.map((i) => i.name);
    if (names.some((n) => n.toLowerCase() === name.toLowerCase())) { setExtra(''); return; }
    setExtra('');
    suggest([...names, name]);
  }

  return (
    <div>
      <p className="slate" style={{ fontSize: 12.5, marginBottom: 10 }}>Photograph your fridge, pantry shelf or dry ingredients and get three dishes you can make from what you already have.</p>
      <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', alignItems: 'flex-start' }}>
        <div style={{ flex: '1 1 220px', minWidth: 0 }}>
          <PhotoPicker image={image} onPick={pick} pickLabel="Choose fridge or pantry photo" alt="Your ingredients" />
          {image && (
            <>
              <input style={{ ...field, marginTop: 10 }} placeholder="Optional: e.g. vegetarian, quick dinner, for 4 people" value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} />
              {/* Not onClick={suggest}: React passes the click event itself as
                  the handler's first argument, which would become the
                  "ingredients" sent to the server — a circular object that
                  fails to serialize before the request ever goes out. */}
              <button className="btn primary" style={{ marginTop: 10 }} disabled={busy} onClick={() => suggest()}>{busy ? 'Looking at your ingredients…' : 'Suggest what to cook'}</button>
            </>
          )}
        </div>
        {result && (
          <div style={{ flex: '2 1 300px', minWidth: 0 }}>
            {!list(result.ingredients).length ? <p className="slate">No ingredients could be identified in this photo. {result.notes}</p> : (
              <>
                <div style={{ marginBottom: 10 }}>
                  <p style={{ fontSize: 12.5, margin: '0 0 6px' }}>
                    <b>Found in your photo</b> — tap to remove anything that isn't really there, or add what it missed.
                  </p>
                  <div className="chips">
                    {result.ingredients.map((i) => (
                      <button key={i.name} disabled={busy} onClick={() => removeIngredient(i.name)} title={`Remove ${i.name}`}>
                        {i.name} <span aria-hidden="true" style={{ opacity: 0.6 }}>×</span>
                      </button>
                    ))}
                  </div>
                  <form onSubmit={addIngredient} style={{ display: 'flex', gap: 6, marginTop: 8 }}>
                    <input
                      style={{ ...field, flex: 1 }} placeholder="Add an ingredient you have" value={extra}
                      maxLength={60} onChange={(e) => setExtra(e.target.value)}
                    />
                    <button className="btn sm" type="submit" disabled={busy || !extra.trim()}>Add</button>
                  </form>
                </div>
                <HealthNote considered={result.considered} />
                {!list(result.recipes).length && <p className="slate">No recipe ideas came back — try again.</p>}
                {list(result.recipes).map((r, i) => (
                  <details key={i} open={i === 0} className="card" style={{ padding: 12, marginBottom: 8 }}>
                    <summary style={{ cursor: 'pointer', fontWeight: 700, fontSize: 13 }}>{r.name}<span className="slate" style={{ fontWeight: 400 }}>{r.time_minutes ? ` · ${r.time_minutes} min` : ''}{r.servings ? ` · serves ${r.servings}` : ''}{r.est_calories_per_serving ? ` · ~${Math.round(r.est_calories_per_serving)} kcal/serving (AI estimate)` : ''}</span></summary>
                    {r.why && <p className="slate" style={{ fontSize: 12, margin: '8px 0 4px' }}>{r.why}</p>}
                    {list(r.uses).length > 0 && <p style={{ fontSize: 12.5 }}><b>Uses:</b> {list(r.uses).join(', ')}</p>}
                    {list(r.missing).length > 0 && <p style={{ fontSize: 12.5 }}><b>You'd also need:</b> {list(r.missing).join(', ')}</p>}
                    <ol style={{ fontSize: 12.5, paddingLeft: 18, marginTop: 6 }}>{list(r.steps).map((s, j) => <li key={j} style={{ marginBottom: 3 }}>{s}</li>)}</ol>
                  </details>
                ))}
                {list(result.tips).length > 0 && <ul style={{ fontSize: 12.5, paddingLeft: 18, marginTop: 8 }}>{list(result.tips).map((t, i) => <li key={i}>{t}</li>)}</ul>}
              </>
            )}
          </div>
        )}
      </div>
      {error && <p style={errorStyle}>{error}</p>}
      <History title="Saved recipe ideas" entries={entries} activeId={activeId}
        onOpen={(e) => { setResult(e.result); setActiveId(e.id); setError(''); }}
        onDelete={(id) => { if (id === activeId) { setResult(null); setActiveId(null); } remove(id); }} />
      <p className="slate" style={fine}>Ideas are saved automatically; the photo itself is not stored. Always check ingredients yourself if you have a food allergy.</p>
    </div>
  );
}

function FormCoachTab() {
  const { entries, reload, remove } = useEntries('workout');
  const [open, setOpen] = useState(null);
  return (
    <div>
      <FormCoach onSaved={reload} />
      {open && (
        <div className="card" style={{ padding: 12, marginTop: 12 }}>
          <b style={{ fontSize: 13 }}>{open.title}</b>
          {(open.request?.sets || []).map((s, i) => <p key={i} style={{ fontSize: 12.5 }}>Set {i + 1}: {s.reps} / {s.target_reps} reps in {s.duration_s}s{s.not_counted ? `, ${s.not_counted} not counted` : ''}</p>)}
          {list(open.result?.work_on).length > 0 && <p style={{ fontSize: 12.5 }}><b>Work on:</b> {list(open.result.work_on).join(' ')}</p>}
          {open.result?.next_session && <p style={{ fontSize: 12.5 }}><b>Next session:</b> {open.result.next_session}</p>}
        </div>
      )}
      <History title="Workout history" entries={entries} activeId={open?.id}
        summary={`${entries.filter((e) => Date.now() - new Date(e.created_at) < 7 * 864e5).length} this week`}
        onOpen={setOpen} onDelete={(id) => { if (id === open?.id) setOpen(null); remove(id); }} />
    </div>
  );
}

const FOCUS_AREAS = ['Full body', 'Chest', 'Arms', 'Shoulders', 'Back', 'Abs / core', 'Glutes', 'Legs'];

function PlanBuilder({ kind }) {
  const { entries, reload, remove } = useEntries(kind);
  const [activeId, setActiveId] = useState(null);
  const [form, setForm] = useState({ goal: 'Lose weight', focus: ['Full body'], level: 'beginner', days_per_week: 3, minutes_per_session: 40, equipment: '', limitations: '' });
  const [plan, setPlan] = useState(null);
  const [planTitle, setPlanTitle] = useState('');
  const [editing, setEditing] = useState(true);
  const planRef = useRef(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  // "Full body" stands alone; choosing a specific area replaces it, and
  // clearing the last specific area falls back to it.
  const toggleFocus = (area) => setForm((f) => {
    if (area === 'Full body') return { ...f, focus: ['Full body'] };
    const picked = f.focus.filter((a) => a !== 'Full body');
    const next = picked.includes(area) ? picked.filter((a) => a !== area) : [...picked, area];
    return { ...f, focus: next.length ? next : ['Full body'] };
  });

  async function submit(e) {
    e.preventDefault();
    setBusy(true); setError(''); setPlan(null);
    try {
      const res = await api.getFitnessPlan({ ...form, focus: form.focus.join(', '), kind, days_per_week: Number(form.days_per_week), minutes_per_session: Number(form.minutes_per_session), equipment: form.equipment || null, limitations: form.limitations || null });
      show(res.result, res.entry?.title || `${form.goal} · ${form.level} · ${form.days_per_week}×/week`, res.entry?.id || null);
      if (res.entry) reload();
    } catch (err) { setError(err.message || 'Could not build a plan right now.'); } finally { setBusy(false); }
  }

  function show(result, title, id) {
    setPlan(result); setPlanTitle(title); setActiveId(id); setEditing(false); setError('');
    const calm = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    setTimeout(() => planRef.current?.scrollIntoView({ behavior: calm ? 'auto' : 'smooth', block: 'start' }), 50);
  }

  return (
    <div>
      <p className="slate" style={{ fontSize: 12.5, marginBottom: 10 }}>{kind === 'gym' ? 'Get a gym programme built around the equipment you have access to.' : 'Get a personal weekly routine you can do at home or outdoors.'} Conditions on your health record are taken into account automatically.</p>
      {editing ? (
      <form onSubmit={submit} className="plan-form" style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 10 }}>
        <div><label style={label}>Goal</label><select style={field} value={form.goal} onChange={set('goal')}>{['Lose weight', 'Build muscle', 'Body recomposition', 'Build strength', 'Improve endurance', 'General fitness', 'Muscle toning', 'Flexibility & mobility'].map((g) => <option key={g}>{g}</option>)}</select></div>
        <div><label style={label}>Level</label><select style={field} value={form.level} onChange={set('level')}>{['beginner', 'intermediate', 'advanced'].map((g) => <option key={g}>{g}</option>)}</select></div>
        <div><label style={label}>Days per week</label><input style={field} type="number" min="1" max="7" value={form.days_per_week} onChange={set('days_per_week')} /></div>
        <div><label style={label}>Minutes per session</label><input style={field} type="number" min="10" max="120" value={form.minutes_per_session} onChange={set('minutes_per_session')} /></div>
        <fieldset style={{ gridColumn: '1 / -1', border: 0, padding: 0, margin: 0, minWidth: 0 }}>
          <legend style={{ ...label, padding: 0 }}>Focus areas <span className="slate" style={{ fontWeight: 400 }}>— pick one or more</span></legend>
          <div className="chips">{FOCUS_AREAS.map((a) => <button type="button" key={a} aria-pressed={form.focus.includes(a)} className={form.focus.includes(a) ? 'on' : ''} onClick={() => toggleFocus(a)}>{a}</button>)}</div>
        </fieldset>
        <div style={{ gridColumn: '1 / -1' }}><label style={label}>{kind === 'gym' ? 'Gym equipment available (optional)' : 'Equipment at home (optional)'}</label><input style={field} maxLength={300} placeholder={kind === 'gym' ? 'e.g. full gym, no squat rack' : 'e.g. skipping rope, resistance bands'} value={form.equipment} onChange={set('equipment')} /></div>
        <div style={{ gridColumn: '1 / -1' }}><label style={label}>Injuries or anything not on your record (optional)</label><input style={field} maxLength={500} placeholder="e.g. lower back pain, recovering from a sprain" value={form.limitations} onChange={set('limitations')} /></div>
        <div style={{ gridColumn: '1 / -1' }}><button className="btn primary" disabled={busy}>{busy ? 'Building your plan… (up to a minute)' : 'Build my plan'}</button></div>
      </form>
      ) : (
        <div className="plan-inputs">
          <span><b>{form.goal}</b> · {form.focus.join(' + ')} · {form.level} · {form.days_per_week} days × {form.minutes_per_session} min</span>
          <button className="btn sm" onClick={() => setEditing(true)}>Change inputs</button>
          <button className="btn primary sm" disabled={busy} onClick={submit}>{busy ? 'Building…' : 'Rebuild'}</button>
        </div>
      )}
      {error && <p style={errorStyle}>{error}</p>}
      <div ref={planRef} style={{ scrollMarginTop: 12 }}>{plan && <PlanView plan={plan} title={planTitle} />}</div>
      <History title="Saved plans" entries={entries} activeId={activeId}
        onOpen={(e) => show(e.result, e.title, e.id)}
        onDelete={(id) => { if (id === activeId) { setPlan(null); setActiveId(null); setEditing(true); } remove(id); }} />
      <p className="slate" style={fine}>Plans are saved automatically. AI-generated guidance, not medical advice. Check with a clinician before starting if you have a health condition.</p>
    </div>
  );
}

const MEASURE_FIELDS = [['weight_kg', 'Weight (kg)'], ['waist_cm', 'Waist (cm)'], ['hips_cm', 'Hips (cm)'], ['chest_cm', 'Chest (cm)'], ['arm_cm', 'Arm (cm)'], ['thigh_cm', 'Thigh (cm)']];
const num = (v) => (v === '' || v == null ? null : Number(v));
const signed = (n) => `${n > 0 ? '+' : ''}${n}`;

function ReportView({ report }) {
  const st = report.stats || {};
  if (report.empty) return <p className="slate" style={{ fontSize: 12.5 }}>Nothing was logged in this period yet. Track a workout, scan a meal or add a check-in first.</p>;
  const reps = Object.entries(st.workouts?.reps_by_exercise || {});
  const issues = Object.entries(st.workouts?.reps_with_form_issues || {});
  const body = Object.entries(st.body || {});
  return (
    <div className="card" style={{ padding: 12, marginTop: 10 }}>
      <b style={{ fontSize: 14 }}>{report.headline || `Last ${st.days} days`}</b>
      <p style={{ fontSize: 12.5, marginTop: 6 }}><b>Training:</b> {st.workouts?.sessions || 0} tracked session{st.workouts?.sessions === 1 ? '' : 's'} on {st.workouts?.active_days || 0} day{st.workouts?.active_days === 1 ? '' : 's'}, {st.workouts?.total_reps || 0} reps{reps.length ? ` (${reps.map(([k, v]) => `${k} ${v}`).join(', ')})` : ''}.{issues.length ? ` Form issues: ${issues.map(([k, v]) => `${k} on ${v} rep${v === 1 ? '' : 's'}`).join(', ')}.` : ''}</p>
      <p style={{ fontSize: 12.5 }}><b>Nutrition:</b> {st.nutrition?.meals_logged ? `${st.nutrition.meals_logged} meals logged on ${st.nutrition.days_logged} day${st.nutrition.days_logged === 1 ? '' : 's'}, averaging ${st.nutrition.avg_kcal_per_logged_day} kcal per logged day.` : 'no meals logged.'}</p>
      <p style={{ fontSize: 12.5 }}><b>Body:</b> {body.length ? body.map(([k, v]) => `${k} ${v.latest}${v.change != null ? ` (${signed(v.change)})` : ''}`).join(' · ') : 'no check-ins.'}{st.target_weight_kg ? ` Target weight: ${st.target_weight_kg} kg.` : ''}</p>
      {list(report.highlights).length > 0 && <p style={{ fontSize: 12.5, marginTop: 6 }}><b>Highlights:</b> {list(report.highlights).join(' ')}</p>}
      {list(report.needs_attention).length > 0 && <p style={{ fontSize: 12.5 }}><b>Needs attention:</b> {list(report.needs_attention).join(' ')}</p>}
      {list(report.next_steps).length > 0 && <p style={{ fontSize: 12.5 }}><b>Next steps:</b> {list(report.next_steps).join(' ')}</p>}
    </div>
  );
}

const BMI_BANDS = [['Underweight', 15, 18.5, 'var(--info-blue)', 'below 18.5'], ['Healthy', 18.5, 25, 'var(--green)', '18.5 – 24.9'], ['Overweight', 25, 30, 'var(--warn-orange)', '25 – 29.9'], ['Obese', 30, 40, 'var(--red)', '30 and above']];
const bmiBand = (b) => BMI_BANDS.find(([, , hi], i) => b < hi || i === BMI_BANDS.length - 1);

// WHO adult BMI bands on one scale (15–40). Every band is labelled, so the
// category never depends on colour alone.
function BmiMeter({ bmi }) {
  const at = ((Math.min(40, Math.max(15, bmi)) - 15) / 25) * 100;
  const current = bmiBand(bmi)[0];
  return (
    <div className="bmi" role="img" aria-label={`BMI ${bmi.toFixed(1)}, in the ${current.toLowerCase()} range`}>
      <div className="bmi-track">
        {BMI_BANDS.map(([name, lo, hi, color, range]) => <i key={name} title={`${name}: ${range}`} style={{ flexGrow: hi - lo, background: color }} />)}
        <span className="bmi-marker" style={{ left: `${at}%` }}><em>{bmi.toFixed(1)}</em></span>
      </div>
      <div className="bmi-labels">
        {BMI_BANDS.map(([name, lo, hi, , range]) => <span key={name} className={name === current ? 'on' : ''} style={{ flexGrow: hi - lo }}>{name}<small>{range}</small></span>)}
      </div>
    </div>
  );
}

function ProgressTab() {
  const checkins = useEntries('metrics');
  const reports = useEntries('report');
  const [profile, setProfile] = useState({ height_cm: '', target_weight_kg: '' });
  const [profileMsg, setProfileMsg] = useState('');
  const [form, setForm] = useState({});
  const [photo, setPhoto] = useState(null);
  const [viewer, setViewer] = useState(null); // { title, photo }
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    api.getFitnessProfile().then((p) => setProfile({ height_cm: p.height_cm ?? '', target_weight_kg: p.target_weight_kg ?? '' })).catch(() => {});
  }, []);

  async function act(name, fn) {
    setBusy(name); setError('');
    try { await fn(); } catch (err) { setError(err.message || 'Something went wrong.'); } finally { setBusy(''); }
  }

  const saveProfile = () => act('profile', async () => {
    await api.saveFitnessProfile({ height_cm: num(profile.height_cm), target_weight_kg: num(profile.target_weight_kg) });
    setProfileMsg('Saved — your plans will use this.');
  });

  const saveCheckin = (e) => {
    e.preventDefault();
    act('checkin', async () => {
      const payload = Object.fromEntries(MEASURE_FIELDS.map(([k]) => [k, num(form[k])]));
      await api.addBodyMetrics({ ...payload, note: form.note || null, photo_data_url: photo });
      setForm({}); setPhoto(null); checkins.reload();
    });
  };

  async function pickPhoto(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    try { setPhoto(await downscale(file, 640)); } catch (err) { setError(err.message); }
  }

  const openPhoto = (entry) => act('photo', async () => setViewer({ title: `${entry.title} · ${fmtWhen(entry.created_at)}`, photo: (await api.getEntryPhoto(entry.id)).photo }));
  const runReport = (period) => act(period, async () => { setReport((await api.getProgressReport(period)).result); reports.reload(); });

  const weights = checkins.entries.filter((e) => e.request?.weight_kg != null);
  const latest = weights[0]?.request.weight_kg;
  const first = weights[weights.length - 1];
  const target = num(profile.target_weight_kg);
  const height = num(profile.height_cm);
  const canSave = MEASURE_FIELDS.some(([k]) => num(form[k]) != null) || photo;

  const round1 = (n) => Math.round(n * 10) / 10;
  const bmiOf = (kg) => (kg && height ? kg / ((height / 100) ** 2) : null);
  const bmi = bmiOf(latest);
  const draftBmi = bmiOf(num(form.weight_kg));
  const change = weights.length > 1 ? round1(latest - first.request.weight_kg) : null;
  const toTarget = latest != null && target ? round1(latest - target) : null;

  return (
    <div>
      <p className="slate" style={{ fontSize: 12.5, marginBottom: 12 }}>Log your weight, measurements and optional progress photos, and get weekly or monthly reports that combine them with your tracked workouts and meal log.</p>

      <div className="kpi-row">
        <div className="kpi"><small>Current weight</small><b>{latest != null ? latest : '—'}<span>{latest != null ? ' kg' : ''}</span></b><small>{latest != null ? `Logged ${fmtWhen(weights[0].created_at)}` : 'Add a check-in below'}</small></div>
        <div className="kpi"><small>Change</small><b>{change != null ? signed(change) : '—'}<span>{change != null ? ' kg' : ''}</span></b><small>{change != null ? `Since ${fmtWhen(first.created_at)}` : 'Needs two weigh-ins'}</small></div>
        <div className="kpi"><small>To target</small><b>{toTarget != null ? Math.abs(toTarget) : '—'}<span>{toTarget != null ? ' kg' : ''}</span></b><small>{toTarget == null ? 'Set a target weight' : toTarget === 0 ? 'Target reached' : `${toTarget > 0 ? 'Above' : 'Below'} your ${target} kg target`}</small></div>
        <div className="kpi"><small>BMI</small><b>{bmi ? bmi.toFixed(1) : '—'}</b><small>{bmi ? <><i className="bmi-dot" style={{ background: bmiBand(bmi)[3] }} />{bmiBand(bmi)[0]} range</> : height ? 'Add a weigh-in' : 'Add your height'}</small></div>
      </div>
      {bmi && <BmiMeter bmi={bmi} />}

      <div className="progress-forms">
        <div className="plan-form">
          <b style={{ fontSize: 13 }}>Your details</b>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, margin: '8px 0' }}>
            <div><label style={label}>Height (cm)</label><input style={field} type="number" min="80" max="250" value={profile.height_cm} onChange={(e) => { setProfile((p) => ({ ...p, height_cm: e.target.value })); setProfileMsg(''); }} /></div>
            <div><label style={label}>Target weight (kg)</label><input style={field} type="number" min="20" max="400" step="0.1" value={profile.target_weight_kg} onChange={(e) => { setProfile((p) => ({ ...p, target_weight_kg: e.target.value })); setProfileMsg(''); }} /></div>
          </div>
          <button className="btn sm" disabled={busy === 'profile'} onClick={saveProfile}>{busy === 'profile' ? 'Saving…' : 'Save details'}</button>
          <small className="slate" style={{ display: 'block', marginTop: 6 }}>{profileMsg || 'Height is used for your BMI; both are used in your plans.'}</small>
        </div>

        <form onSubmit={saveCheckin} className="plan-form">
          <b style={{ fontSize: 13 }}>New check-in</b> <small className="slate">Fill in whichever you measured.</small>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(105px, 1fr))', gap: 8, marginTop: 8 }}>
            {MEASURE_FIELDS.map(([k, l]) => <div key={k}><label style={label}>{l}</label><input style={field} type="number" min="1" step="0.1" value={form[k] ?? ''} onChange={(e) => setForm((f) => ({ ...f, [k]: e.target.value }))} /></div>)}
          </div>
          {draftBmi && <small className="slate" style={{ display: 'block', marginTop: 6 }}>At {num(form.weight_kg)} kg your BMI would be <b>{draftBmi.toFixed(1)}</b> ({bmiBand(draftBmi)[0].toLowerCase()} range).</small>}
          <input style={{ ...field, marginTop: 8 }} placeholder="Note (optional)" maxLength={300} value={form.note ?? ''} onChange={(e) => setForm((f) => ({ ...f, note: e.target.value }))} />
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', marginTop: 8 }}>
            <button className="btn primary sm" disabled={!canSave || busy === 'checkin'}>{busy === 'checkin' ? 'Saving…' : 'Save check-in'}</button>
            <label className="btn sm" style={{ cursor: 'pointer' }}>{photo ? 'Change photo' : 'Add progress photo'}<input type="file" accept="image/*" onChange={pickPhoto} style={{ display: 'none' }} /></label>
            {photo && <><img src={photo} alt="Progress photo to upload" style={{ height: 40, borderRadius: 6 }} /><button type="button" className="btn sm" onClick={() => setPhoto(null)}>Remove</button></>}
          </div>
          <small className="slate" style={{ display: 'block', marginTop: 6 }}>Photos are optional, visible only to you, and deleted with the check-in.</small>
        </form>
      </div>

      <div className="plan-form" style={{ marginTop: 12, display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
        <div className="grow" style={{ minWidth: 200 }}><b style={{ fontSize: 13, display: 'block' }}>Progress reports</b><small className="slate">Workouts, form, meals and body changes in one summary.</small></div>
        <button className="btn primary sm" disabled={!!busy} onClick={() => runReport('week')}>{busy === 'week' ? 'Preparing…' : 'This week'}</button>
        <button className="btn sm" disabled={!!busy} onClick={() => runReport('month')}>{busy === 'month' ? 'Preparing…' : 'This month'}</button>
      </div>
      {report && <ReportView report={report} />}

      {error && <p style={errorStyle}>{error}</p>}
      {viewer && (
        <div className="card" style={{ padding: 12, marginTop: 12 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}><b style={{ fontSize: 13 }} className="grow">{viewer.title}</b><button className="btn sm" onClick={() => setViewer(null)}>Close</button></div>
          <img src={viewer.photo} alt={`Progress photo, ${viewer.title}`} style={{ maxWidth: '100%', maxHeight: 420, borderRadius: 10 }} />
        </div>
      )}
      <History title="Check-ins" entries={checkins.entries}
        right={(e) => [bmiOf(e.request?.weight_kg) ? `BMI ${bmiOf(e.request.weight_kg).toFixed(1)}` : '', MEASURE_FIELDS.filter(([k]) => k !== 'weight_kg' && e.request?.[k] != null).map(([k, l]) => `${l.split(' ')[0]} ${e.request[k]}`).join(' · '), e.has_photo ? 'photo' : ''].filter(Boolean).join(' · ')}
        onOpen={(e) => (e.has_photo ? openPhoto(e) : setViewer(null))}
        onDelete={(id) => { setViewer(null); checkins.remove(id); }} />
      <History title="Past reports" entries={reports.entries} onOpen={(e) => setReport(e.result)} onDelete={reports.remove} />
      <p className="slate" style={fine}>BMI is a screening measure for adults: it does not distinguish muscle from fat and is not a diagnosis. Weight is only one measure of progress. Not medical advice.</p>
    </div>
  );
}

export default function HealthAI() {
  // ?tab=wellbeing deep-links here from the wellness chat's check-in nudge.
  const [tab, setTab] = useState(() => {
    const wanted = new URLSearchParams(window.location.search).get('tab');
    return GROUPS.some(([, , tools]) => tools.some(([k]) => k === wanted)) ? wanted : 'food';
  });
  const group = GROUPS.find(([, , tools]) => tools.some(([k]) => k === tab));
  return (
    <section className="card ai-tools">
      <div className="card-head" style={{ flexWrap: 'wrap', gap: 8 }}>
        <div><h3>AI Health Tools</h3><small className="slate">Nutrition, cooking, fitness and wellness support</small></div>
        <div className="chips" role="tablist" aria-label="Health tool areas">{GROUPS.map(([k, t, tools]) => <button key={k} role="tab" aria-selected={group[0] === k} className={group[0] === k ? 'on' : ''} onClick={() => setTab(tools[0][0])}>{t}</button>)}</div>
      </div>
      {group[2].length > 1 && (
        <div role="tablist" aria-label={`${group[1]} tools`} style={{ display: 'flex', gap: 18, overflowX: 'auto', borderBottom: '1px solid var(--line, #dfe6e6)', marginBottom: 14 }}>
          {group[2].map(([k, t]) => (
            <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
              style={{ background: 'none', border: 0, borderBottom: `2px solid ${tab === k ? 'var(--teal-primary)' : 'transparent'}`, padding: '8px 0', font: 'inherit', fontSize: 13, fontWeight: tab === k ? 700 : 500, color: tab === k ? 'var(--teal-primary)' : 'inherit', cursor: 'pointer', whiteSpace: 'nowrap' }}>{t}</button>
          ))}
        </div>
      )}
      {tab === 'food' && <FoodScan />}
      {tab === 'cook' && <CookIdeas />}
      {tab === 'coach' && <PlanBuilder key="coach" kind="coach" />}
      {tab === 'gym' && <PlanBuilder key="gym" kind="gym" />}
      {tab === 'form' && <FormCoachTab />}
      {tab === 'progress' && <ProgressTab />}
      {tab === 'wellbeing' && <WellbeingHub />}
      {tab === 'chat' && (
        <div>
          <p className="slate" style={{ fontSize: 12.5, marginBottom: 10 }}>Talk to the wellness assistant about stress, sleep, healthy habits, or anything on the platform — it can also book a consultation for you.</p>
          <button className="btn primary" onClick={() => window.dispatchEvent(new Event(OPEN_WELLNESS_EVENT))}><Icon name="heart" /> Open Wellness Assistant</button>
        </div>
      )}
    </section>
  );
}
