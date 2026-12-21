import { useEffect, useState } from 'react';
import Icon from './Icon';
import { api } from '../api/client';

const SEVERITIES = ['mild', 'moderate', 'severe'];

// Backs the "Allergies" and "Medical History" tiles on My Health — member
// self-reported, shown to a clinician during Clinical Actions so they have
// something real to check before prescribing, not a full chart.
export default function HealthRecordsModal({ initialTab = 'allergies', onClose }) {
  const [tab, setTab] = useState(initialTab);
  const [allergies, setAllergies] = useState(null);
  const [conditions, setConditions] = useState(null);
  const [error, setError] = useState('');
  const [adding, setAdding] = useState(false);

  const [substance, setSubstance] = useState('');
  const [reaction, setReaction] = useState('');
  const [severity, setSeverity] = useState('mild');
  const [conditionName, setConditionName] = useState('');

  async function load() {
    try {
      const [a, c] = await Promise.all([api.listMyAllergies(), api.listMyConditions()]);
      setAllergies(a);
      setConditions(c);
    } catch (err) {
      setError(err.message || 'Could not load your health records.');
    }
  }

  useEffect(() => { load(); }, []);

  async function addAllergy(e) {
    e.preventDefault();
    setAdding(true);
    try {
      await api.addMyAllergy({ substance, reaction: reaction || null, severity });
      setSubstance(''); setReaction(''); setSeverity('mild');
      await load();
    } catch (err) {
      setError(err.message || 'Could not add this allergy.');
    } finally {
      setAdding(false);
    }
  }

  async function addCondition(e) {
    e.preventDefault();
    setAdding(true);
    try {
      await api.addMyCondition({ name: conditionName, status: 'active' });
      setConditionName('');
      await load();
    } catch (err) {
      setError(err.message || 'Could not add this condition.');
    } finally {
      setAdding(false);
    }
  }

  return (
    <div role="dialog" aria-modal="true" aria-label="Health records" style={{ position: 'fixed', inset: 0, background: 'rgba(15, 30, 28, .45)', display: 'grid', placeItems: 'center', zIndex: 1000, padding: 16 }} onClick={onClose}>
      <div className="card" style={{ maxWidth: 440, width: '100%', maxHeight: '85vh', overflowY: 'auto', padding: 0 }} onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '16px 20px', borderBottom: '1px solid var(--border)' }}>
          <h3 style={{ margin: 0 }}>Health records</h3>
          <button className="btn sm" style={{ borderRadius: '50%', width: 30, height: 30, padding: 0 }} onClick={onClose} aria-label="Close"><Icon name="x" /></button>
        </div>
        <div className="tabs" style={{ padding: '10px 16px 0' }}>
          <button className={tab === 'allergies' ? 'on' : ''} onClick={() => setTab('allergies')}>Allergies</button>
          <button className={tab === 'conditions' ? 'on' : ''} onClick={() => setTab('conditions')}>Medical History</button>
        </div>
        <div style={{ padding: 16 }}>
          {error && <p className="slate" style={{ color: 'var(--warn-orange, #c0392b)', fontSize: 12.5 }}>{error}</p>}

          {tab === 'allergies' && (
            <>
              {allergies === null ? <p className="slate">Loading…</p> : allergies.length === 0 ? (
                <p className="slate" style={{ fontSize: 12.5 }}>No allergies on file yet.</p>
              ) : (
                <div style={{ display: 'grid', gap: 8, marginBottom: 14 }}>
                  {allergies.map((a) => (
                    <div key={a.id} className="list-row" style={{ padding: '8px 0' }}>
                      <span className="tile-icon orange"><Icon name="alert" /></span>
                      <div className="grow"><b>{a.substance}</b><small>{a.reaction || 'No reaction noted'}</small></div>
                      <span className="pill gray" style={{ textTransform: 'capitalize' }}>{a.severity}{!a.confirmed && ' · unverified'}</span>
                    </div>
                  ))}
                </div>
              )}
              <form className="stack" style={{ gap: 8 }} onSubmit={addAllergy}>
                <label className="field" style={{ marginTop: 0 }}>Substance
                  <input className="sel" required value={substance} onChange={(e) => setSubstance(e.target.value)} placeholder="e.g. Penicillin" />
                </label>
                <label className="field">Reaction (optional)
                  <input className="sel" value={reaction} onChange={(e) => setReaction(e.target.value)} placeholder="e.g. Hives" />
                </label>
                <label className="field">Severity
                  <select className="sel" value={severity} onChange={(e) => setSeverity(e.target.value)}>
                    {SEVERITIES.map((s) => <option key={s} value={s}>{s}</option>)}
                  </select>
                </label>
                <button className="btn sm primary" type="submit" disabled={adding || !substance.trim()}>{adding ? 'Adding…' : '+ Add allergy'}</button>
              </form>
            </>
          )}

          {tab === 'conditions' && (
            <>
              {conditions === null ? <p className="slate">Loading…</p> : conditions.length === 0 ? (
                <p className="slate" style={{ fontSize: 12.5 }}>No conditions on file yet.</p>
              ) : (
                <div style={{ display: 'grid', gap: 8, marginBottom: 14 }}>
                  {conditions.map((c) => (
                    <div key={c.id} className="list-row" style={{ padding: '8px 0' }}>
                      <span className="tile-icon"><Icon name="file" /></span>
                      <div className="grow"><b>{c.name}</b></div>
                      <span className={`pill ${c.status === 'active' ? '' : 'gray'}`}>{c.status}</span>
                    </div>
                  ))}
                </div>
              )}
              <form className="stack" style={{ gap: 8 }} onSubmit={addCondition}>
                <label className="field" style={{ marginTop: 0 }}>Condition
                  <input className="sel" required value={conditionName} onChange={(e) => setConditionName(e.target.value)} placeholder="e.g. Hypertension" />
                </label>
                <button className="btn sm primary" type="submit" disabled={adding || !conditionName.trim()}>{adding ? 'Adding…' : '+ Add condition'}</button>
              </form>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
