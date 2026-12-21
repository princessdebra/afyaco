import { useState } from 'react';
import Icon from './Icon';

// Full detail for one challenge before joining — what it is, what each day
// looks like, how completion is measured, and any badge. Members shouldn't
// have to join blind to find this out.
export default function ChallengeDetailModal({ challenge, onJoin, onClose, busy }) {
  const [error, setError] = useState('');
  const c = challenge;

  async function join() {
    setError('');
    try {
      await onJoin(c.code);
      onClose();
    } catch (err) {
      setError(err.message || 'Could not join this challenge.');
    }
  }

  return (
    <div
      role="dialog" aria-modal="true" aria-label={c.title}
      style={{ position: 'fixed', inset: 0, background: 'rgba(15, 30, 28, .45)', display: 'grid', placeItems: 'center', zIndex: 1000, padding: 16 }}
      onClick={onClose}
    >
      <div className="card" style={{ maxWidth: 480, width: '100%', maxHeight: '85vh', overflowY: 'auto', padding: 22 }} onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
          <h3 style={{ margin: 0, flex: 1, fontSize: 18 }}>{c.title}</h3>
          <button className="btn sm" style={{ borderRadius: '50%', width: 30, height: 30, padding: 0, flexShrink: 0 }} onClick={onClose} aria-label="Close">
            <Icon name="x" />
          </button>
        </div>

        {c.intro && <p style={{ fontSize: 14, margin: '10px 0', fontStyle: 'italic' }}>&ldquo;{c.intro}&rdquo;</p>}
        {!c.intro && <p style={{ fontSize: 14, margin: '10px 0' }}>{c.description}</p>}

        <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', margin: '14px 0', fontSize: 12.5 }} className="slate">
          <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}><Icon name="cal" style={{ width: 14, height: 14 }} /> {c.duration_days} days</span>
          <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}><Icon name="check" style={{ width: 14, height: 14 }} /> Complete at least {c.target_days} days to finish</span>
          {c.badge && <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}><Icon name="star" style={{ width: 14, height: 14 }} /> {c.badge} badge</span>}
        </div>

        {(c.daily_plan || []).length > 0 && (
          <div style={{ margin: '14px 0' }}>
            <b style={{ fontSize: 13 }}>What you'll do each day</b>
            <ol style={{ margin: '8px 0 0', paddingLeft: 20, fontSize: 13 }}>
              {c.daily_plan.map((d) => <li key={d.day} style={{ marginBottom: 4 }}>{d.activity}</li>)}
            </ol>
          </div>
        )}

        {(c.safety_notes || []).length > 0 && (
          <p className="slate" style={{ fontSize: 12.5, margin: '10px 0', padding: '8px 10px', background: 'var(--bg)', borderRadius: 8 }}>
            {c.safety_notes.join(' ')}
          </p>
        )}

        <p className="slate" style={{ fontSize: 12, margin: '10px 0 0' }}>
          Entirely optional — leave at any time, no pressure about a missed day.
        </p>

        {error && <p style={{ color: 'var(--red)', fontSize: 12.5, margin: '10px 0 0' }}>{error}</p>}

        <div style={{ display: 'flex', gap: 8, marginTop: 18 }}>
          <button className="btn primary block" disabled={busy} onClick={join}>{busy ? 'Joining…' : 'Join this challenge'}</button>
        </div>
      </div>
    </div>
  );
}
