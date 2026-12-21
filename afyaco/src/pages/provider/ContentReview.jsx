import { useEffect, useState } from 'react';
import Icon from '../../components/Icon';
import { api } from '../../api/client';

const STATE_TABS = [
  ['pending', 'Awaiting review'],
  ['approved', 'Published'],
  ['retired', 'Retired'],
  ['all', 'All'],
];

const DECISION_STYLE = {
  approve: { bg: '#e6f4f1', fg: 'var(--teal-deep)', label: 'Approved' },
  amend: { bg: '#fff4e5', fg: '#9a5b00', label: 'Amendments' },
  reject: { bg: '#fdecea', fg: '#c0392b', label: 'Rejected' },
  return: { bg: '#eef2f7', fg: '#4a5568', label: 'Returned' },
};

function Chip({ children, bg, fg, title }) {
  return (
    <span title={title} style={{
      padding: '2px 8px', borderRadius: 12, fontSize: 11.5, whiteSpace: 'nowrap',
      background: bg || '#eef2f7', color: fg || '#4a5568', border: '1px solid var(--border)',
    }}>{children}</span>
  );
}

function AreaChip({ area, meta }) {
  const style = DECISION_STYLE[area.decision];
  const label = `${area.label}: ${style ? style.label : 'not yet reviewed'}`;
  return (
    <Chip bg={style?.bg} fg={style?.fg} title={area.comments ? `${label} — ${area.comments}` : label}>
      {area.label.split(' ')[0]} {style ? '✓'.replace('✓', area.decision === 'approve' ? '✓' : '!') : '·'}
    </Chip>
  );
}

// One reviewer's decision form for a single area they are authorised for.
function DecisionForm({ item, area, meta, onDone }) {
  const [decision, setDecision] = useState('approve');
  const [comments, setComments] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit() {
    setBusy(true);
    setError('');
    try {
      await api.reviewContentItem(item.item_type, item.id, { area, decision, comments });
      setComments('');
      await onDone();
    } catch (err) {
      setError(err.message || 'Could not save this decision.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ borderTop: '1px solid var(--border)', marginTop: 10, paddingTop: 10 }}>
      <b style={{ fontSize: 13 }}>Your decision — {meta.areas.find((a) => a.area === area)?.label}</b>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, margin: '6px 0' }}>
        {meta.decisions.map((d) => (
          <button
            key={d.decision}
            className={`btn sm${decision === d.decision ? ' primary' : ''}`}
            aria-pressed={decision === d.decision}
            onClick={() => setDecision(d.decision)}
          >{d.label.split(' - ')[0]}</button>
        ))}
      </div>
      <textarea
        rows={2}
        value={comments}
        onChange={(e) => setComments(e.target.value)}
        placeholder={decision === 'approve' ? 'Comments (optional)' : 'Required: what needs to change, and why'}
        style={{ width: '100%', fontFamily: 'inherit', fontSize: 13, padding: 8, borderRadius: 8, border: '1px solid var(--border)' }}
      />
      {error && <p style={{ color: '#c0392b', fontSize: 12.5, margin: '4px 0' }}>{error}</p>}
      <button className="btn sm primary" disabled={busy} onClick={submit} style={{ marginTop: 6 }}>
        {busy ? 'Saving…' : 'Record decision'}
      </button>
    </div>
  );
}

// When one account holds several of this item's review areas (common while
// testing, or for a small team), clicking through a separate form per area is
// easy to half-finish — someone can submit just the last form on the page and
// assume the item is done. This gives a single "approve everything I can sign
// off" action for that case, while a single-area reviewer still sees just
// their one plain form, unchanged.
function BulkApprove({ item, areas, onDone }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function approveAll() {
    setBusy(true);
    setError('');
    try {
      for (const area of areas) {
        // eslint-disable-next-line no-await-in-loop
        await api.reviewContentItem(item.item_type, item.id, { area, decision: 'approve', comments: '' });
      }
      await onDone();
    } catch (err) {
      setError(err.message || 'Could not record all of these decisions.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ background: '#f4f9f8', border: '1px solid var(--border)', borderRadius: 10, padding: 10, margin: '10px 0' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
        <span style={{ fontSize: 13, flex: 1, minWidth: 200 }}>
          You can sign off {areas.length} area{areas.length === 1 ? '' : 's'} on this item.
        </span>
        <button className="btn sm primary" disabled={busy} onClick={approveAll}>
          {busy ? 'Approving…' : `Approve all ${areas.length}`}
        </button>
      </div>
      {error && <p style={{ color: '#c0392b', fontSize: 12.5, margin: '6px 0 0' }}>{error}</p>}
      <small className="slate" style={{ display: 'block', marginTop: 6 }}>
        To give a different decision for one area — for example to reject just the nutrition content — use
        &quot;Review areas separately&quot; below instead.
      </small>
    </div>
  );
}

function ItemCard({ item, meta, onDone }) {
  const [open, setOpen] = useState(false);
  const [perArea, setPerArea] = useState(false);
  const mine = (meta.my_areas || []).filter((a) => item.areas.some((x) => x.area === a));
  const mineOutstanding = mine.filter((a) => item.areas.find((x) => x.area === a)?.decision !== 'approve');
  const published = item.approval_status === 'approved';

  return (
    <div className="card" style={{ padding: 14, marginBottom: 10 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <Chip>{item.code}</Chip>
        <b style={{ flex: 1, minWidth: 160 }}>{item.title}</b>
        <Chip
          bg={published ? '#e6f4f1' : undefined}
          fg={published ? 'var(--teal-deep)' : undefined}
        >{published ? 'Published' : item.approval_status === 'retired' ? 'Retired' : 'Draft'}</Chip>
        <Chip title="Approvals apply to this version only">v{item.version}</Chip>
        <button className="btn sm" onClick={() => setOpen((v) => !v)} aria-expanded={open}>{open ? 'Close' : 'Review'}</button>
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 8 }}>
        {item.areas.map((a) => <AreaChip key={a.area} area={a} />)}
      </div>

      {item.review_overdue && (
        <p style={{ color: '#9a5b00', fontSize: 12.5, margin: '6px 0 0' }}>Due for periodic re-review.</p>
      )}

      {open && (
        <div style={{ marginTop: 10, fontSize: 13 }}>
          <p style={{ margin: '0 0 6px' }}><b>Member sees:</b> {item.description}</p>
          {item.item_type === 'microstep' ? (
            <>
              <p className="slate" style={{ margin: '0 0 4px' }}>Duration: {item.duration}</p>
              {item.follow_up_question && <p className="slate" style={{ margin: '0 0 4px' }}>AI follow-up: “{item.follow_up_question}”</p>}
            </>
          ) : (
            <>
              {item.intro && <p style={{ margin: '0 0 6px', fontStyle: 'italic' }}>“{item.intro}”</p>}
              <p className="slate" style={{ margin: '0 0 4px' }}>
                {item.duration_days} days · complete at least {item.target_days} · {item.difficulty} · badge: {item.badge}
              </p>
              <ol style={{ margin: '6px 0', paddingLeft: 20 }}>
                {(item.daily_plan || []).map((d) => (
                  <li key={d.day} style={{ marginBottom: 2 }}>
                    {d.activity} {d.microstep && <small className="slate">({d.microstep})</small>}
                  </li>
                ))}
              </ol>
              {item.review_note && <p className="slate" style={{ margin: '4px 0' }}><b>Review note:</b> {item.review_note}</p>}
            </>
          )}
          {(item.safety_notes || []).length > 0 && (
            <p className="slate" style={{ margin: '4px 0' }}><b>Safety notes:</b> {item.safety_notes.join(' ')}</p>
          )}

          {item.areas.filter((a) => a.decision).map((a) => (
            <p key={a.area} style={{ margin: '4px 0', fontSize: 12.5 }}>
              <b>{a.label}:</b> {DECISION_STYLE[a.decision]?.label} — {a.reviewer}
              {a.comments ? ` — “${a.comments}”` : ''}
            </p>
          ))}

          {mine.length === 0 ? (
            <p className="slate" style={{ margin: '8px 0 0', fontSize: 12.5 }}>
              You are not assigned to any review area for this item, so you can read it but not sign it off.
            </p>
          ) : mine.length === 1 ? (
            // A reviewer with exactly one area assigned always just sees their one plain form — no bulk
            // button, nothing extra to misunderstand.
            <DecisionForm key={mine[0]} item={item} area={mine[0]} meta={meta} onDone={onDone} />
          ) : mineOutstanding.length === 1 && !perArea ? (
            // Only one of this reviewer's areas is still outstanding — no need for a bulk button or a
            // toggle, just show that one form directly.
            <DecisionForm key={mineOutstanding[0]} item={item} area={mineOutstanding[0]} meta={meta} onDone={onDone} />
          ) : (
            <>
              {mineOutstanding.length > 1 && !perArea && (
                <BulkApprove item={item} areas={mineOutstanding} onDone={onDone} />
              )}
              {mineOutstanding.length === 0 && !perArea && (
                <p className="slate" style={{ fontSize: 12.5, margin: '8px 0 0' }}>
                  All the areas you can sign off have a decision recorded.
                </p>
              )}
              <button className="btn sm" style={{ marginTop: 8 }} onClick={() => setPerArea((v) => !v)} aria-expanded={perArea}>
                {perArea ? 'Hide separate area forms' : 'Review areas separately'}
              </button>
              {perArea && mine.map((area) => (
                <DecisionForm key={area} item={item} area={area} meta={meta} onDone={onDone} />
              ))}
            </>
          )}
        </div>
      )}
    </div>
  );
}

function ReviewerAdmin({ meta, onDone }) {
  const [rows, setRows] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => { api.listContentReviewers().then(setRows).catch((e) => setError(e.message || '')); }, []);

  async function toggle(user, area) {
    const next = user.areas.includes(area) ? user.areas.filter((a) => a !== area) : [...user.areas, area];
    setBusy(user.user_id);
    try {
      await api.setContentReviewerAreas(user.user_id, next);
      setRows(await api.listContentReviewers());
      await onDone();
    } catch (err) {
      setError(err.message || 'Could not update this reviewer.');
    } finally {
      setBusy(null);
    }
  }

  if (error) return <div className="notice"><Icon name="alert" /><div>{error}</div></div>;
  if (!rows) return <p className="slate">Loading reviewers…</p>;

  return (
    <div className="card" style={{ padding: 14, marginBottom: 16 }}>
      <b>Who may sign off what</b>
      <p className="slate" style={{ margin: '4px 0 10px', fontSize: 12.5 }}>
        A reviewer can only record decisions in the areas you assign here. Content is published only when every
        required area has approved it.
      </p>
      {rows.map((u) => (
        <div key={u.user_id} style={{ borderTop: '1px solid var(--border)', padding: '8px 0' }}>
          <div style={{ fontSize: 13 }}><b>{u.full_name}</b> <small className="slate">{u.role.replace(/_/g, ' ')}</small></div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 6 }}>
            {meta.areas.map((a) => (
              <button
                key={a.area}
                className={`btn sm${u.areas.includes(a.area) ? ' primary' : ''}`}
                aria-pressed={u.areas.includes(a.area)}
                disabled={busy === u.user_id}
                onClick={() => toggle(u, a.area)}
              >{a.label}</button>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

// Reviewer workspace for the wellbeing content catalogue: read each Microstep
// and Challenge, record a decision in your own review area, and see what is
// still holding an item back from publication.
export default function ProviderContentReview() {
  const [meta, setMeta] = useState(null);
  const [summary, setSummary] = useState(null);
  const [items, setItems] = useState(null);
  const [state, setState] = useState('pending');
  const [type, setType] = useState('');
  const [error, setError] = useState('');
  const [showAdmin, setShowAdmin] = useState(false);

  async function load() {
    try {
      const [m, s, list] = await Promise.all([
        api.getContentMeta(),
        api.getContentSummary(),
        api.listContentItems({ state, item_type: type || undefined }),
      ]);
      setMeta(m);
      setSummary(s);
      setItems(list);
    } catch (err) {
      setError(err.message || 'Could not load the content catalogue.');
    }
  }
  useEffect(() => { load(); }, [state, type]);

  if (error) return <div className="notice"><Icon name="alert" /><div>{error}</div></div>;
  if (!meta || !items) return <p className="slate">Loading…</p>;

  const mineFirst = [...items].sort((a, b) => {
    const mine = (i) => ((meta.my_areas || []).some((x) => i.outstanding.includes(x)) ? 0 : 1);
    return mine(a) - mine(b);
  });

  return (
    <div style={{ maxWidth: 820 }}>
      <div className="page-title">
        <div>
          <h1>Wellbeing content review</h1>
          <p>Microsteps and challenges are shown to members only after every required review area approves them.</p>
        </div>
      </div>

      {summary && (
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 14 }}>
          <Chip>{summary.total} items</Chip>
          <Chip bg="#e6f4f1" fg="var(--teal-deep)">{summary.approved} published</Chip>
          <Chip>{summary.pending} awaiting review</Chip>
          {summary.blocked > 0 && <Chip bg="#fff4e5" fg="#9a5b00">{summary.blocked} with changes requested</Chip>}
          {summary.review_overdue > 0 && <Chip bg="#fdecea" fg="#c0392b">{summary.review_overdue} overdue re-review</Chip>}
        </div>
      )}

      {meta.my_areas.length > 0 ? (
        <p className="slate" style={{ fontSize: 12.5 }}>
          You can sign off: {meta.my_areas.map((a) => meta.areas.find((x) => x.area === a)?.label || a).join(', ')}.
        </p>
      ) : (
        <div className="notice"><Icon name="alert" />
          <div>You have no review areas assigned, so you can read this catalogue but not approve anything.
            {meta.can_assign_reviewers ? ' Use “Manage reviewers” to assign yourself an area.' : ' Ask a tenant admin to assign you one.'}
          </div>
        </div>
      )}

      {meta.can_assign_reviewers && (
        <button className="btn sm" style={{ margin: '8px 0 14px' }} onClick={() => setShowAdmin((v) => !v)} aria-expanded={showAdmin}>
          {showAdmin ? 'Hide reviewers' : 'Manage reviewers'}
        </button>
      )}
      {showAdmin && meta.can_assign_reviewers && <ReviewerAdmin meta={meta} onDone={load} />}

      <div className="tabs" style={{ marginBottom: 10 }}>
        {STATE_TABS.map(([id, label]) => (
          <button key={id} className={state === id ? 'on' : ''} onClick={() => setState(id)}>{label}</button>
        ))}
      </div>
      <div style={{ display: 'flex', gap: 6, marginBottom: 12 }}>
        {[['', 'Everything'], ['microstep', 'Microsteps'], ['challenge', 'Challenges']].map(([id, label]) => (
          <button key={id} className={`btn sm${type === id ? ' primary' : ''}`} onClick={() => setType(id)}>{label}</button>
        ))}
      </div>

      {mineFirst.length === 0 && <p className="slate">Nothing here.</p>}
      {mineFirst.map((item) => <ItemCard key={item.id} item={item} meta={meta} onDone={load} />)}
    </div>
  );
}
