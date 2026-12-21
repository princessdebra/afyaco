import { useEffect, useState } from 'react';
import Icon from './Icon';
import { initials } from './Brand';
import { api } from '../api/client';

// Shared by Prescriptions ("choose a pharmacy") and Lab Tests ("choose a
// lab") — same shape of problem: list providers of one type, pick one.
// requireAddress adds a delivery/pickup address field that must be filled
// before a provider can be confirmed (pharmacy delivery, lab home pickup) —
// this is the only place that address is ever captured, so the order-status
// map later has something real to show for "your address".
export default function ProviderPickerModal({ title, providerType, onConfirm, onClose, busy, requireAddress }) {
  const [providers, setProviders] = useState(null);
  const [error, setError] = useState('');
  const [address, setAddress] = useState('');
  const [pendingProviderId, setPendingProviderId] = useState(null);

  useEffect(() => {
    api.listProviders({ type: providerType }).then(setProviders).catch((err) => setError(err.message || 'Could not load options.'));
  }, [providerType]);

  function pick(providerId) {
    if (requireAddress) {
      setPendingProviderId(providerId);
    } else {
      onConfirm(providerId, null);
    }
  }

  return (
    <div role="dialog" aria-modal="true" aria-label={title} style={{ position: 'fixed', inset: 0, background: 'rgba(15, 30, 28, .45)', display: 'grid', placeItems: 'center', zIndex: 1000, padding: 16 }} onClick={() => !busy && onClose()}>
      <div className="card" style={{ maxWidth: 420, width: '100%', maxHeight: '80vh', overflowY: 'auto', padding: 0 }} onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '16px 20px', borderBottom: '1px solid var(--border)' }}>
          <h3 style={{ margin: 0 }}>{pendingProviderId ? 'Delivery address' : title}</h3>
          <button className="btn sm" style={{ borderRadius: '50%', width: 30, height: 30, padding: 0 }} onClick={() => (pendingProviderId ? setPendingProviderId(null) : onClose())} disabled={busy} aria-label="Close"><Icon name="x" /></button>
        </div>
        <div style={{ padding: 16 }}>
          {error && <p className="slate" style={{ color: 'var(--warn-orange, #c0392b)', fontSize: 12.5 }}>{error}</p>}
          {pendingProviderId ? (
            <form className="stack" style={{ gap: 10 }} onSubmit={(e) => { e.preventDefault(); onConfirm(pendingProviderId, address.trim()); }}>
              <label className="field" style={{ marginTop: 0 }}>Where should this go?
                <input className="sel" required value={address} onChange={(e) => setAddress(e.target.value)} placeholder="e.g. 14 Riverside Drive, Nairobi" />
              </label>
              <button className="btn primary" type="submit" disabled={busy || !address.trim()}>{busy ? 'Placing order…' : 'Confirm'}</button>
            </form>
          ) : providers === null ? <p className="slate" style={{ padding: 20 }}>Loading…</p> :
            providers.length === 0 ? <p className="slate" style={{ padding: 20 }}>None available on your panel.</p> : (
              <div style={{ display: 'grid', gap: 8 }}>
                {providers.map((p) => (
                  <button key={p.id} className="list-row" style={{ width: '100%', textAlign: 'left', border: '1px solid var(--border)', borderRadius: 12, background: '#fff', cursor: busy ? 'default' : 'pointer' }} disabled={busy} onClick={() => pick(p.id)}>
                    <span className="avatar">{initials(p.name)}</span>
                    <div className="grow"><b>{p.name}</b><small>{p.location || 'Location on file'}</small></div>
                  </button>
                ))}
              </div>
            )}
        </div>
      </div>
    </div>
  );
}
