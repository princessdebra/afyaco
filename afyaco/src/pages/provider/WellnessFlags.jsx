import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import Icon from '../../components/Icon';
import { api, session } from '../../api/client';

// Minimal read-only review page reached via the notification bell when a
// WELLNESS_CRISIS notification fires — not a new dashboard, just enough to
// see the flagged transcript and mark it acknowledged.
export default function ProviderWellnessFlags() {
  const { conversationId } = useParams();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [acking, setAcking] = useState(false);
  const [holdReason, setHoldReason] = useState('');
  const [holdBusy, setHoldBusy] = useState(false);

  async function load() {
    try {
      setData(await api.getCrisisFlag(conversationId));
    } catch (err) {
      setError(err.message || 'Could not load this flagged conversation.');
    }
  }

  useEffect(() => { load(); }, [conversationId]);

  async function acknowledge() {
    setAcking(true);
    try {
      await api.acknowledgeCrisisFlag(conversationId);
      await load();
    } catch (err) {
      setError(err.message || 'Could not acknowledge this flag.');
    } finally {
      setAcking(false);
    }
  }

  async function toggleHold(hold) {
    setHoldBusy(true);
    try {
      await api.setLegalHold(conversationId, hold, holdReason);
      setHoldReason('');
      await load();
    } catch (err) {
      setError(err.message || 'Could not change the legal hold.');
    } finally {
      setHoldBusy(false);
    }
  }

  if (error) return <div className="notice"><Icon name="alert" /><div>{error}</div></div>;
  if (!data) return <p className="slate">Loading…</p>;

  return (
    <div style={{ maxWidth: 640 }}>
      <h2 style={{ display: 'flex', alignItems: 'center', gap: 8 }}><Icon name="alert" /> Wellness crisis flag</h2>
      <p className="slate">Member: <b>{data.member_name || 'Unknown'}</b></p>

      {data.flag && (
        <div className="card" style={{ padding: 14, marginBottom: 16, background: data.flag.acknowledged_at ? undefined : '#fdecea' }}>
          <p style={{ margin: 0, fontSize: 13 }}><b>Reason:</b> {data.flag.reason}</p>
          <p style={{ margin: '4px 0 0', fontSize: 12 }} className="slate">Flagged at {new Date(data.flag.flagged_at).toLocaleString()}</p>
          {data.flag.acknowledged_at ? (
            <p style={{ margin: '4px 0 0', fontSize: 12, color: 'var(--teal-deep)' }}>Acknowledged {new Date(data.flag.acknowledged_at).toLocaleString()}</p>
          ) : (
            <button className="btn sm primary" style={{ marginTop: 8 }} onClick={acknowledge} disabled={acking}>
              {acking ? 'Acknowledging…' : 'Mark acknowledged'}
            </button>
          )}
        </div>
      )}

      {data.retention && (
        <div className="card" style={{ padding: 14, marginBottom: 16, fontSize: 13 }}>
          <b>Retention</b>
          <p style={{ margin: '4px 0 0' }} className="slate">
            {data.retention.purged_at
              ? `Transcript removed under the retention policy on ${new Date(data.retention.purged_at).toLocaleDateString()}.`
              : data.retention.legal_hold
                ? `On legal hold${data.retention.legal_hold_reason ? `: ${data.retention.legal_hold_reason}` : ''}. It will not be removed.`
                : data.retention.purge_after
                  ? `Eligible for removal on ${new Date(data.retention.purge_after).toLocaleDateString()} (${data.retention.days} days after review)${data.retention.purge_enforced ? '.' : ' - automatic removal is currently switched off.'}`
                  : 'Kept until this case is acknowledged.'}
          </p>
          {session.role === 'tenant_admin' && !data.retention.purged_at && (
            <div style={{ display: 'flex', gap: 6, marginTop: 8, flexWrap: 'wrap' }}>
              {data.retention.legal_hold ? (
                <button className="btn sm" disabled={holdBusy} onClick={() => toggleHold(false)}>Release legal hold</button>
              ) : (
                <>
                  <input value={holdReason} onChange={(e) => setHoldReason(e.target.value)} placeholder="Reason for legal hold" style={{ flex: 1, minWidth: 180 }} aria-label="Reason for legal hold" />
                  <button className="btn sm" disabled={holdBusy || !holdReason.trim()} onClick={() => toggleHold(true)}>Place legal hold</button>
                </>
              )}
            </div>
          )}
        </div>
      )}

      <h3>Transcript</h3>
      {data.messages.length === 0 && data.retention?.purged_at && <p className="slate">No transcript is retained for this case.</p>}
      <div style={{ display: 'grid', gap: 8 }}>
        {data.messages.map((m, i) => (
          <div key={i} style={{
            background: m.role === 'member' ? '#fff' : 'var(--bg, #f4f8f7)',
            border: '1px solid var(--border)', borderRadius: 10, padding: '8px 12px', fontSize: 13,
          }}>
            <small className="slate" style={{ textTransform: 'capitalize' }}>{m.role} · {new Date(m.created_at).toLocaleTimeString()}</small>
            <div>{m.content}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
