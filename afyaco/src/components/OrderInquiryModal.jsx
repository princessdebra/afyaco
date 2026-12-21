import { useEffect, useRef, useState } from 'react';
import Icon from './Icon';
import GoogleMapEmbed from './GoogleMapEmbed';
import useOrderChat from '../hooks/useOrderChat';

function fmtTime(d) {
  return d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' });
}

// Opened from Prescriptions/LabTests once an order has been placed — lets
// the member ask the pharmacy/lab about progress, and shows a map of the
// two fixed points involved (the pharmacy/lab's location, and the member's
// own delivery/pickup address if one was given). No live courier position
// exists anywhere in this system, so this deliberately doesn't animate or
// imply real-time movement — it's the honest version of "where is this".
export default function OrderInquiryModal({ order, myRole, onClose }) {
  const [draft, setDraft] = useState('');
  const { messages, connected, error, send, markRead } = useOrderChat(order.id, myRole);
  const listEndRef = useRef(null);

  useEffect(() => { listEndRef.current?.scrollIntoView({ behavior: 'smooth' }); }, [messages]);
  useEffect(() => {
    if (messages.some((m) => m.from !== myRole)) markRead();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [messages.length]);

  function handleSend() {
    send(draft);
    setDraft('');
  }

  return (
    <div role="dialog" aria-modal="true" aria-label="Order inquiry" style={{ position: 'fixed', inset: 0, background: 'rgba(15, 30, 28, .45)', display: 'grid', placeItems: 'center', zIndex: 2000, padding: 16 }} onClick={onClose}>
      <div className="card" style={{ maxWidth: 480, width: '100%', maxHeight: '88vh', overflowY: 'auto', padding: 0 }} onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '16px 20px', borderBottom: '1px solid var(--border)' }}>
          <div>
            <h3 style={{ margin: 0 }}>{order.provider_name || (order.kind === 'pharmacy' ? 'Pharmacy' : 'Lab')}</h3>
            <small className="slate" style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
              <i style={{ width: 7, height: 7, borderRadius: '50%', background: connected ? '#2ecc71' : '#c3d0dc', display: 'inline-block' }} />
              {connected ? 'Connected' : 'Connecting…'} · Order status: {order.status.replace('_', ' ')}
            </small>
          </div>
          <button className="btn sm" style={{ borderRadius: '50%', width: 30, height: 30, padding: 0 }} onClick={onClose} aria-label="Close"><Icon name="x" /></button>
        </div>

        {(order.provider_location || order.delivery_address) && (
          <div style={{ padding: '12px 16px 0' }}>
            <small className="slate" style={{ display: 'block', marginBottom: 6 }}>
              Fixed locations only — not a live courier position.
            </small>
            <div style={{ display: 'grid', gridTemplateColumns: order.provider_location && order.delivery_address ? '1fr 1fr' : '1fr', gap: 8 }}>
              {order.provider_location && <div><small className="muted">{order.kind === 'pharmacy' ? 'Pharmacy' : 'Lab'}</small><GoogleMapEmbed query={order.provider_location} height={140} title="Pharmacy/lab location" /></div>}
              {order.delivery_address && <div><small className="muted">Your address</small><GoogleMapEmbed query={order.delivery_address} height={140} title="Delivery/pickup address" /></div>}
            </div>
          </div>
        )}

        <div style={{ padding: '12px 16px', minHeight: 160, maxHeight: 320, overflowY: 'auto' }}>
          {error && <div className="notice"><Icon name="alert" /><div>{error}</div></div>}
          {messages.length === 0 && !error && <p className="slate" style={{ fontSize: 12, textAlign: 'center', margin: '20px 0' }}>Ask about your order's progress — {order.provider_name || 'they'}'ll see it right away.</p>}
          {messages.map((m) => (
            <div key={m.id} style={{ display: 'flex', flexDirection: 'column', alignItems: m.from === myRole ? 'flex-end' : 'flex-start', margin: '8px 0' }}>
              <div style={{
                maxWidth: '75%',
                background: m.from === myRole ? 'var(--teal-deep)' : '#fff',
                color: m.from === myRole ? '#fff' : 'inherit',
                border: m.from === myRole ? 'none' : '1px solid var(--border)',
                borderRadius: 14,
                padding: '8px 12px',
                fontSize: 13,
              }}>{m.text}</div>
              <small className="muted" style={{ fontSize: 9.5, marginTop: 2 }}>{fmtTime(m.time)}</small>
            </div>
          ))}
          <div ref={listEndRef} />
        </div>

        <div style={{ borderTop: '1px solid var(--border)', padding: '10px 16px', display: 'flex', gap: 8 }}>
          <input
            className="sel"
            style={{ flex: 1 }}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') handleSend(); }}
            placeholder="Ask about your order…"
            disabled={!connected}
          />
          <button className="btn primary sm" onClick={handleSend} disabled={!connected || !draft.trim()}><Icon name="send" /></button>
        </div>
      </div>
    </div>
  );
}
