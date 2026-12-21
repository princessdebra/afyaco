import { useEffect, useState } from 'react';
import Icon from './Icon';
import ExerciseVideo from './ExerciseVideo';

const list = (xs) => (xs || []).filter(Boolean);
const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);

function ExerciseCard({ n, x }) {
  const [demo, setDemo] = useState(false);
  return (
    <article className="plan-ex">
      <header>
        <span className="plan-num">{n}</span>
        <b className="grow">{x.name}</b>
        {x.muscle && <span className="pill gray">{cap(x.muscle)}</span>}
      </header>
      <div className="plan-dose">
        <b>{x.sets} × {x.reps}</b>
        {x.rest_seconds ? <span>{x.rest_seconds}s rest</span> : null}
        {x.load && <span>{cap(x.load)}</span>}
      </div>
      {x.tip && <p><b>Do:</b> {x.tip}</p>}
      {x.mistake && <p><b>Avoid:</b> {x.mistake}</p>}
      <footer>
        <button className="plan-link" aria-expanded={demo} onClick={() => setDemo((v) => !v)}><Icon name="video" /> {demo ? 'Hide demo' : 'Watch demo'}</button>
        {x.alternative && <small className="slate">Swap: {x.alternative}</small>}
      </footer>
      {demo && <ExerciseVideo name={x.name} />}
    </article>
  );
}

export default function PlanView({ plan, title }) {
  const days = plan.weekly_plan || [];
  const [day, setDay] = useState(0);
  useEffect(() => { setDay(0); }, [plan]);
  const d = days[Math.min(day, days.length - 1)];
  const adapted = [...list(plan.considered?.conditions), ...list(plan.considered?.allergies).map((a) => `${a} allergy`)];
  const notes = [
    ['Progression', plan.progression ? [plan.progression] : []],
    ['Nutrition and recovery', list(plan.nutrition)],
    ['Coach tips', list(plan.coach_tips)],
  ].filter(([, items]) => items.length);

  return (
    <div className="plan">
      <div className="plan-head">
        <small className="plan-eyebrow">Your plan</small>
        <h4>{title}</h4>
        {plan.summary && <p>{plan.summary}</p>}
        {adapted.length > 0 && <div className="plan-adapted"><small className="slate"><Icon name="shield" /> Adapted to your health record:</small>{adapted.map((a) => <span className="pill" key={a}>{a}</span>)}</div>}
      </div>
      {list(plan.safety_notes).length > 0 && <div className="notice info"><Icon name="alert" /><div>{list(plan.safety_notes).join(' ')}</div></div>}

      {d && (
        <>
          <div className="plan-days" role="tablist" aria-label="Training days">
            {days.map((x, i) => (
              <button key={i} role="tab" aria-selected={i === day} className={i === day ? 'on' : ''} onClick={() => setDay(i)}>
                <b>{x.day || `Day ${i + 1}`}</b><small>{x.focus}</small>
              </button>
            ))}
          </div>
          {d.warmup && <p className="plan-bookend"><b>Warm-up</b>{d.warmup}</p>}
          <div className="plan-grid">{(d.exercises || []).map((x, i) => <ExerciseCard key={`${day}-${i}`} n={i + 1} x={x} />)}</div>
          {d.cooldown && <p className="plan-bookend"><b>Cool-down</b>{d.cooldown}</p>}
        </>
      )}

      {notes.length > 0 && (
        <div className="plan-notes">
          {notes.map(([heading, items]) => (
            <div key={heading}><b>{heading}</b>{items.length === 1 ? <p>{items[0]}</p> : <ul>{items.map((t) => <li key={t}>{t}</li>)}</ul>}</div>
          ))}
        </div>
      )}
    </div>
  );
}
