import { useEffect, useState } from 'react';
import Icon from '../../components/Icon';
import { api } from '../../api/client';

// Queue of members who asked to speak to a person. Visible only to staff
// designated as wellness responders. Shows the reason the member gave -
// never the chat transcript.
export default function ProviderWellnessSupport() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');
  const [busyId, setBusyId] = useState(null);

  async function load() {
    try {
      setRows(await api.listSupportRequests());
    } catch (err) {
      setError(err.message || 'Could not load support requests.');
    }
  }
  useEffect(() => { load(); }, []);

  async function act(fn, id) {
    setBusyId(id);
    try {
      await fn(id);
      await load();
    } catch (err) {
      setError(err.message || 'Could not update this request.');
    } finally {
      setBusyId(null);
    }
  }

  if (error && !rows) return <div className="notice"><Icon name="alert" /><div>{error}</div></div>;
  if (!rows) return <p className="slate">Loading…</p>;

  return (
    <div style={{ maxWidth: 720 }}>
      <h2 style={{ display: 'flex', alignItems: 'center', gap: 8 }}><Icon name="heart" /> Member support requests</h2>
      {error && <div className="notice"><Icon name="alert" /><div>{error}</div></div>}
      {rows.length === 0 && <p className="slate">No requests yet.</p>}
      <div style={{ display: 'grid', gap: 10 }}>
        {rows.map((r) => (
          <div key={r.id} className="card" style={{ padding: 14, background: r.overdue ? '#fdecea' : undefined }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
              <b>{r.member_name || 'Member'}{r.urgency === 'urgent' ? ' · URGENT' : ''}</b>
              <small className="slate">{r.status}{r.overdue ? ' · OVERDUE' : ''}</small>
            </div>
            <p style={{ margin: '6px 0', fontSize: 13 }}>{r.reason}</p>
            <small className="slate">
              Asked {new Date(r.created_at).toLocaleString()} · respond by {new Date(r.respond_by).toLocaleString()}
            </small>
            <div style={{ display: 'flex', gap: 6, marginTop: 8 }}>
              {r.status === 'open' && (
                <button className="btn sm primary" disabled={busyId === r.id} onClick={() => act(api.acceptSupportRequest, r.id)}>I'll take this</button>
              )}
              {r.status !== 'resolved' && (
                <button className="btn sm" disabled={busyId === r.id} onClick={() => act(api.resolveSupportRequest, r.id)}>Mark resolved</button>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
