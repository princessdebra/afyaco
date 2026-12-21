import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import Icon from './Icon';
import { api } from '../api/client';
import useWellnessChat from '../hooks/useWellnessChat';

function fmtTime(d) {
  return d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' });
}

// Three separate threads so a check-in or the weekly reflection doesn't land
// in the middle of whatever the member was asking about (see the backend's
// WellnessConversation.kind).
const THREADS = [
  { kind: 'general', label: 'Chat', hint: 'Ask the assistant anything', empty: "Hi, I'm here to help — how are you doing today?" },
  { kind: 'activity', label: 'Activities', hint: 'How the things you tried went', empty: 'When you try an activity or log a challenge day, I’ll check in here.' },
  { kind: 'reflection', label: 'Weekly', hint: 'Your weekly reflection', empty: 'Your weekly reflection happens here — say hello whenever you’re ready.' },
];

const QUICK_REPLIES = [
  { label: 'Book a consultation', text: "I'd like to book a consultation with a doctor." },
  { label: 'Talk to a human', human: true },
  { label: 'Emergency help', text: 'I need emergency help right now.' },
];

// First-use consent gate — same modal shape as HealthRecordsModal. Shown
// once per member (User.wellness_consent_at), not per conversation.
function ConsentModal({ onAccept, accepting, error }) {
  return (
    <div role="dialog" aria-modal="true" aria-label="Wellness assistant consent" style={{ position: 'absolute', inset: 0, background: 'rgba(15, 30, 28, .45)', display: 'grid', placeItems: 'center', zIndex: 1000, padding: 16, borderRadius: 'inherit' }}>
      <div className="card" style={{ maxWidth: 380, width: '100%', padding: 20 }}>
        <h3 style={{ marginTop: 0, fontSize: 16 }}>Before we start</h3>
        <p className="slate" style={{ fontSize: 12.5 }}>
          This is an AI wellness assistant — it can offer general support and help you use Afyaco (booking,
          prescriptions, lab results, claims), but it is <b>not a doctor</b> and does not diagnose or prescribe.
        </p>
        <p className="slate" style={{ fontSize: 12.5 }}>
          If you're in a crisis or it's a medical emergency, it will share Kenya Red Cross's helpline
          (<a href="tel:1199">1199</a>) and encourage you to reach real help right away. Your conversation is
          stored securely as part of your Afyaco account, the same way your other health records are.
        </p>
        {error && <p style={{ color: 'var(--warn-orange, #c0392b)', fontSize: 12 }}>{error}</p>}
        <button className="btn primary block" onClick={onAccept} disabled={accepting} style={{ marginTop: 8 }}>
          {accepting ? 'Starting…' : 'I understand, start chatting'}
        </button>
      </div>
    </div>
  );
}

// Shared chat UI — used by the always-available floating widget
// (WellnessWidget) and anywhere else that wants the full assistant. Consent
// is checked lazily (only once `active` is true) so mounting this behind a
// closed launcher button doesn't open a websocket or show "Connecting…"
// before the member has actually opened the panel.
export default function WellnessPanel({ active = true, compact = false, openOn = null, onClose }) {
  const [consentStatus, setConsentStatus] = useState(null); // null = loading
  const [accepting, setAccepting] = useState(false);
  const [consentError, setConsentError] = useState('');
  const [kind, setKind] = useState(openOn || 'general');
  const [threads, setThreads] = useState({}); // kind -> conversation id, so switching back is instant
  const [conversationId, setConversationId] = useState(null);
  const [setupError, setSetupError] = useState('');
  const [draft, setDraft] = useState('');
  const listEndRef = useRef(null);
  const [humanAck, setHumanAck] = useState(null); // real hand-off acknowledgement
  const [humanBusy, setHumanBusy] = useState(false);
  const [checkInDue, setCheckInDue] = useState(false);
  const navigate = useNavigate();

  const { messages, connected, sending, error, crisisFlagged, send } = useWellnessChat(conversationId);

  useEffect(() => {
    if (!active || consentStatus !== null) return;
    api.getWellnessConsent().then((r) => setConsentStatus(r.wellness_consent_at ? 'given' : 'needed')).catch(() => setConsentStatus('needed'));
  }, [active, consentStatus]);

  // Whoever opened the panel can say which thread to land on.
  useEffect(() => {
    if (openOn) setKind(openOn);
  }, [openOn]);

  // One live thread per kind. The POST is idempotent per kind server-side, so
  // this reuses the member's open thread rather than piling up new ones.
  useEffect(() => {
    if (consentStatus !== 'given') return;
    if (threads[kind]) { setConversationId(threads[kind]); return; }
    setConversationId(null);
    let cancelled = false;
    (async () => {
      try {
        const conversation = await api.createWellnessConversation(kind);
        if (cancelled) return;
        setThreads((t) => ({ ...t, [kind]: conversation.id }));
        setConversationId(conversation.id);
      } catch (err) {
        if (!cancelled) setSetupError(err.message || 'Could not start the wellness chat.');
      }
    })();
    return () => { cancelled = true; };
  }, [consentStatus, kind, threads]);

  useEffect(() => {
    listEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  // One-line nudge only — everything you manage yourself lives in My Health.
  useEffect(() => {
    if (consentStatus !== 'given') return;
    api.getWellbeingProfile()
      .then((p) => setCheckInDue(Boolean(p.consent) && !p.checked_in_today))
      .catch(() => setCheckInDue(false));
  }, [consentStatus]);

  async function acceptConsent() {
    setAccepting(true);
    setConsentError('');
    try {
      await api.giveWellnessConsent();
      setConsentStatus('given');
    } catch (err) {
      setConsentError(err.message || 'Could not save your consent — please try again.');
    } finally {
      setAccepting(false);
    }
  }

  function handleSend(text) {
    const body = (text ?? draft).trim();
    if (!body) return;
    send(body);
    setDraft('');
  }

  async function talkToHuman() {
    setHumanBusy(true);
    try {
      const r = await api.requestHumanSupport({ reason: 'Member asked to speak to a person from the wellness chat', urgency: 'routine', conversation_id: conversationId });
      setHumanAck(r);
    } catch (err) {
      setHumanAck({ error: err.message || 'Could not send your request - please try again.' });
    } finally {
      setHumanBusy(false);
    }
  }

  const starting = consentStatus === 'given' && !conversationId && !setupError;

  return (
    <div style={{ position: 'relative', display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
      {consentStatus === 'needed' && <ConsentModal onAccept={acceptConsent} accepting={accepting} error={consentError} />}

      {!compact && (
        <div style={{ padding: '16px 0 8px', flexShrink: 0 }}>
          <h2 style={{ display: 'flex', alignItems: 'center', gap: 8, margin: 0 }}><Icon name="heart" /> Wellness Assistant</h2>
          <small className="slate">Not a substitute for a doctor — here for support and for helping you use Afyaco.</small>
        </div>
      )}

      <div role="tablist" aria-label="Chats" style={{ display: 'flex', gap: 4, flexShrink: 0, padding: compact ? '10px 0 2px' : '4px 0 2px' }}>
        {THREADS.map((t) => (
          <button
            key={t.kind}
            role="tab"
            aria-selected={kind === t.kind}
            onClick={() => setKind(t.kind)}
            title={t.hint}
            style={{
              flex: 1, cursor: 'pointer', fontSize: 11.5, fontWeight: kind === t.kind ? 700 : 500,
              padding: '6px 4px', borderRadius: 'var(--r-pill, 999px)', fontFamily: 'inherit',
              border: `1px solid ${kind === t.kind ? 'var(--teal-primary)' : 'var(--border)'}`,
              background: kind === t.kind ? 'var(--teal-soft)' : '#fff',
              color: kind === t.kind ? 'var(--teal-deep)' : 'var(--slate)',
            }}
          >{t.label}</button>
        ))}
      </div>

      {crisisFlagged && (
        <div className="notice" style={{ flexShrink: 0, background: '#fdecea', border: '1px solid #e8365d', borderRadius: 10, padding: '10px 14px', margin: '8px 0 0', display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <Icon name="alert" />
          <div style={{ flex: 1, fontSize: 12.5, minWidth: 180 }}>
            If you're in crisis, please reach out now: <a href="tel:1199" style={{ fontWeight: 700 }}>Call Kenya Red Cross — 1199</a>.
            If this is a medical emergency, go to your nearest emergency room.
          </div>
          <button className="btn sm primary" onClick={() => handleSend("I'd like to request an urgent consultation.")}>Request urgent consultation</button>
        </div>
      )}

      {checkInDue && (
        <div style={{ flexShrink: 0, display: 'flex', alignItems: 'center', gap: 8, margin: '6px 4px 0',
          padding: '8px 12px', border: '1px solid var(--border)', borderRadius: 10, background: '#fff', fontSize: 12.5 }}>
          <span style={{ flex: 1 }}>Your daily check-in is ready.</span>
          <button className="btn sm" onClick={() => { onClose?.(); navigate('/portal/my-health?tab=wellbeing'); }}>Open</button>
          <button className="btn sm" onClick={() => setCheckInDue(false)} aria-label="Dismiss">Not now</button>
        </div>
      )}

      <div style={{ flex: '1 1 0', overflowY: 'auto', padding: '8px 4px', minHeight: 0 }}>
        {humanAck && (
          <div className="notice" style={{ margin: '8px 0' }}>
            <Icon name={humanAck.error ? 'alert' : 'heart'} />
            <div style={{ fontSize: 12.5 }}>
              {humanAck.error ? humanAck.error : (
                <>A person on the support team has been notified. They will respond by <b>{new Date(humanAck.respond_by).toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' })}</b>.
                If this is an emergency, call <a href="tel:1199">1199</a> or go to your nearest emergency room - don't wait for a reply.</>
              )}
            </div>
          </div>
        )}
        {(setupError || error) && <div className="notice"><Icon name="alert" /><div>{setupError || error}</div></div>}
        {conversationId && messages.length === 0 && !setupError && (
          <div style={{ textAlign: 'center', fontSize: 12, color: 'var(--slate)', margin: '20px 0' }}>
            {connected ? (THREADS.find((t) => t.kind === kind)?.empty) : 'Connecting…'}
          </div>
        )}
        {starting && <div style={{ textAlign: 'center', fontSize: 12, color: 'var(--slate)', margin: '20px 0' }}>Starting…</div>}
        {messages.map((m) => (
          <div key={m.id} style={{ display: 'flex', flexDirection: 'column', alignItems: m.role === 'member' ? 'flex-end' : 'flex-start', margin: '8px 0' }}>
            <div style={{
              maxWidth: '80%',
              background: m.role === 'member' ? 'var(--teal-deep)' : '#fff',
              color: m.role === 'member' ? '#fff' : 'inherit',
              border: m.role === 'member' ? 'none' : '1px solid var(--border)',
              borderRadius: 14, padding: '10px 14px', fontSize: 13.5, whiteSpace: 'pre-wrap',
            }}>{m.text}</div>
            {/* Buttons the server attached to this message - a workout
                reminder pointing at the Live Form Coach, for instance. */}
            {(m.actions || []).length > 0 && (
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 6, maxWidth: '80%' }}>
                {m.actions.map((a) => (
                  <button key={a.href} className="btn sm primary" onClick={() => { onClose?.(); navigate(a.href); }}>{a.label}</button>
                ))}
              </div>
            )}
            <small className="muted" style={{ fontSize: 10, marginTop: 2 }}>{fmtTime(m.time)}</small>
          </div>
        ))}
        {sending && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, margin: '6px 0' }}>
            <div style={{ background: '#fff', border: '1px solid var(--border)', borderRadius: 14, padding: '10px 14px', display: 'flex', gap: 4 }}>
              <i className="typing-dot" /><i className="typing-dot" /><i className="typing-dot" />
            </div>
          </div>
        )}
        <div ref={listEndRef} />
      </div>

      <div style={{ padding: '8px 4px', flexShrink: 0 }}>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 8 }}>
          {(kind === 'general' ? QUICK_REPLIES : []).map((q) => (
            <button key={q.label} className="btn sm" onClick={() => (q.human ? talkToHuman() : handleSend(q.text))} disabled={q.human ? (humanBusy || !conversationId) : !connected}>{q.human && humanBusy ? 'Sending…' : q.label}</button>
          ))}
        </div>
        <div style={{ display: 'flex', alignItems: 'flex-end', gap: 8 }}>
          <div style={{ flex: 1, display: 'flex', border: '1px solid var(--border)', borderRadius: 18, padding: '6px 10px 6px 16px', background: 'var(--bg, #f8fafb)' }}>
            <textarea
              rows={2}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); handleSend(); } }}
              placeholder="Type how you're feeling, or ask about the platform…"
              disabled={!connected}
              style={{ flex: 1, resize: 'none', border: 'none', background: 'transparent', outline: 'none', fontSize: 15, lineHeight: 1.4, padding: '8px 0', fontFamily: 'inherit', maxHeight: 140 }}
            />
          </div>
          <button className="btn primary" style={{ borderRadius: '50%', width: 42, height: 42, padding: 0, flexShrink: 0 }} onClick={() => handleSend()} disabled={!connected || !draft.trim()} aria-label="Send">
            <Icon name="send" />
          </button>
        </div>
      </div>
    </div>
  );
}
