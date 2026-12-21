import { useState } from 'react';
import Icon from './Icon';

const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1).replace(/_/g, ' ') : s);

// What a recommended activity actually involves, shown BEFORE it counts as
// tried. "Try this activity" used to mark it done on the spot, which meant
// the member was recording something they hadn't read yet, let alone done.
// Now this opens first and "I've done this" is a separate, deliberate action.
export default function MicrostepModal({ step, onDone, onClose, busy }) {
  const [error, setError] = useState('');
  const notes = (step.safety_notes || []).filter(Boolean);

  async function done() {
    setError('');
    try {
      await onDone();
      onClose();
    } catch (err) {
      setError(err.message || 'Could not save this — please try again.');
    }
  }

  return (
    <div
      role="dialog" aria-modal="true" aria-label={step.title}
      style={{ position: 'fixed', inset: 0, background: 'rgba(15, 30, 28, .45)', display: 'grid', placeItems: 'center', zIndex: 1000, padding: 16 }}
      onClick={onClose}
    >
      <div className="card" style={{ maxWidth: 460, width: '100%', maxHeight: '85vh', overflowY: 'auto', padding: 22 }} onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
          <div style={{ width: 38, height: 38, borderRadius: 10, background: 'var(--teal-soft)', display: 'grid', placeItems: 'center', flexShrink: 0 }}>
            <Icon name="wind" style={{ color: 'var(--teal-deep)', width: 18, height: 18 }} />
          </div>
          <h3 style={{ margin: 0, flex: 1, fontSize: 17 }}>{step.title}</h3>
          <button className="btn sm" style={{ borderRadius: '50%', width: 30, height: 30, padding: 0, flexShrink: 0 }} onClick={onClose} aria-label="Close">
            <Icon name="x" />
          </button>
        </div>

        <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', margin: '14px 0 12px', fontSize: 12.5 }} className="slate">
          <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}><Icon name="clock" style={{ width: 14, height: 14 }} /> {step.duration}</span>
          {step.category && <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}><Icon name="star" style={{ width: 14, height: 14 }} /> {cap(step.category)}</span>}
          {step.difficulty && <span style={{ display: 'flex', alignItems: 'center', gap: 5 }}><Icon name="activity" style={{ width: 14, height: 14 }} /> {cap(step.difficulty)}</span>}
        </div>

        <b style={{ fontSize: 13 }}>What to do</b>
        <p style={{ fontSize: 14, margin: '4px 0 14px' }}>{step.description}</p>

        {notes.length > 0 && (
          <div className="notice" style={{ marginBottom: 14 }}>
            <Icon name="alert" />
            <div style={{ fontSize: 12.5 }}>{notes.join(' ')}</div>
          </div>
        )}

        <div style={{ background: 'var(--bg)', borderRadius: 10, padding: '10px 12px', fontSize: 12.5, marginBottom: 16 }}>
          Mark this done when you&apos;ve actually done it — that&apos;s <b>+5 points</b>, yours whether it helped or
          not. The assistant will then ask how it went in your <b>Activities</b> chat. Answering is optional.
        </div>

        {error && <p style={{ color: 'var(--warn-orange, #c0392b)', fontSize: 12.5 }}>{error}</p>}

        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button className="btn primary" style={{ flex: '1 1 180px' }} disabled={busy} onClick={done}>
            <Icon name="check" /> I&apos;ve done this
          </button>
          <button className="btn" onClick={onClose} disabled={busy}>Not yet</button>
        </div>
      </div>
    </div>
  );
}
