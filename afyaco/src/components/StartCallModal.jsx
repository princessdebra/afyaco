import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import Icon from './Icon';
import { initials } from './Brand';
import { api, getCurrentMemberId } from '../api/client';

// Opened from the Consultations page's "Video Consultation"/"Chat
// Consultation" tiles — replaces the old behaviour of silently joining
// whichever upcoming appointment happened to exist. Lets the member pick
// WHICH doctor (from their panel, with prior-visit history) to call/chat
// with right now, and handles the unavailable-doctor case (chat instead, or
// ask for a callback) rather than dead-ending.
export default function StartCallModal({ intent, past, onClose }) {
  const [tab, setTab] = useState('doctors');
  const [doctors, setDoctors] = useState(null);
  const [error, setError] = useState('');
  const [busyId, setBusyId] = useState(null);
  const [expandedId, setExpandedId] = useState(null);
  const navigate = useNavigate();

  useEffect(() => {
    api.getEligibleDoctors().then(setDoctors).catch((err) => setError(err.message || 'Could not load your doctors.'));
  }, []);

  async function startWith(doctor, asChat) {
    setBusyId(doctor.id);
    setError('');
    try {
      const memberId = await getCurrentMemberId();
      const appointment = await api.createAppointment({
        member_id: memberId,
        provider_id: doctor.id,
        mode: 'telemedicine',
        scheduled_at: new Date().toISOString(),
        idempotency_key: `instant-${doctor.id}-${Date.now()}`,
        reason: 'Instant consultation',
      });
      onClose();
      navigate(asChat ? `/portal/chat/${appointment.id}` : `/portal/call/${appointment.id}`);
    } catch (err) {
      setError(err.message || 'Could not start this consultation.');
      setBusyId(null);
    }
  }

  function requestCallback(doctor) {
    setBusyId(doctor.id);
    setError('');
    (async () => {
      try {
        const memberId = await getCurrentMemberId();
        const appointment = await api.createAppointment({
          member_id: memberId,
          provider_id: doctor.id,
          mode: 'telemedicine',
          scheduled_at: new Date().toISOString(),
          idempotency_key: `callback-${doctor.id}-${Date.now()}`,
          reason: 'Callback request',
        });
        onClose();
        navigate(`/portal/chat/${appointment.id}?draft=callback`);
      } catch (err) {
        setError(err.message || 'Could not send this request.');
        setBusyId(null);
      }
    })();
  }

  return (
    <div role="dialog" aria-modal="true" aria-label="Start a consultation" style={{ position: 'fixed', inset: 0, background: 'rgba(15, 30, 28, .45)', display: 'grid', placeItems: 'center', zIndex: 1000, padding: 16 }} onClick={onClose}>
      <div className="card" style={{ maxWidth: 480, width: '100%', maxHeight: '85vh', overflowY: 'auto', padding: 0 }} onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '16px 20px', borderBottom: '1px solid var(--border)' }}>
          <h3 style={{ margin: 0 }}>{intent === 'chat' ? 'Chat with a doctor' : 'Call a doctor'}</h3>
          <button className="btn sm" style={{ borderRadius: '50%', width: 30, height: 30, padding: 0 }} onClick={onClose} aria-label="Close"><Icon name="x" /></button>
        </div>
        <div className="tabs" style={{ padding: '10px 16px 0' }}>
          <button className={tab === 'doctors' ? 'on' : ''} onClick={() => setTab('doctors')}>Call a Doctor</button>
          <button className={tab === 'past' ? 'on' : ''} onClick={() => setTab('past')}>Past Calls</button>
        </div>
        <div style={{ padding: 16 }}>
          {error && <p className="slate" style={{ color: 'var(--warn-orange, #c0392b)', fontSize: 12.5 }}>{error}</p>}

          {tab === 'doctors' && (
            doctors === null ? <p className="slate" style={{ padding: 20 }}>Loading…</p> :
            doctors.length === 0 ? (
              <p className="slate" style={{ padding: 20 }}>You haven't had a consultation with a doctor on your panel yet — book one from Find Care first.</p>
            ) : (
              <div style={{ display: 'grid', gap: 10 }}>
                {doctors.map((d) => {
                  const available = d.availability_status !== 'unavailable';
                  const expanded = expandedId === d.id;
                  return (
                    <div key={d.id} className="card" style={{ padding: 12 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                        <span className="avatar">{initials(d.name)}</span>
                        <div className="grow" style={{ flex: 1, minWidth: 0 }}>
                          <b style={{ fontSize: 13.5, display: 'block' }}>{d.name}</b>
                          <small className="slate">{d.specialties?.[0] || 'Clinician'} · {d.location || 'Teleconsultation'}</small>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 5, marginTop: 3 }}>
                            <i style={{ width: 7, height: 7, borderRadius: '50%', background: available ? '#2ecc71' : '#c3d0dc', display: 'inline-block' }} />
                            <small style={{ fontSize: 10.5, color: available ? '#16866a' : 'var(--muted)' }}>{available ? 'Available now' : 'Unavailable right now'}</small>
                          </div>
                        </div>
                        {available ? (
                          <button className="btn primary sm" disabled={busyId === d.id} onClick={() => startWith(d, intent === 'chat')}>
                            {busyId === d.id ? '…' : intent === 'chat' ? <><Icon name="chat" /> Chat</> : <><Icon name="video" /> Call</>}
                          </button>
                        ) : (
                          <button className="btn sm" onClick={() => setExpandedId(expanded ? null : d.id)}>Options</button>
                        )}
                      </div>
                      {!available && expanded && (
                        <div style={{ display: 'flex', gap: 8, marginTop: 10, paddingTop: 10, borderTop: '1px solid var(--border)' }}>
                          <button className="btn sm" style={{ flex: 1 }} disabled={busyId === d.id} onClick={() => startWith(d, true)}>
                            <Icon name="chat" /> Chat now
                          </button>
                          <button className="btn sm" style={{ flex: 1 }} disabled={busyId === d.id} onClick={() => requestCallback(d)}>
                            <Icon name="phone" /> Request callback
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )
          )}

          {tab === 'past' && (
            (!past || past.length === 0) ? (
              <p className="slate" style={{ padding: 20 }}>No past consultations yet.</p>
            ) : (
              <div style={{ display: 'grid', gap: 4 }}>
                {past.map((a) => (
                  <div className="list-row" key={a.id}>
                    <span className="avatar">{initials(a.doc)}</span>
                    <div className="grow"><b>{a.doc}</b><small>{a.spec} · {a.m} {a.d}</small></div>
                    <span className={`pill ${a.status === 'cancelled' ? 'red' : 'gray'}`}>{a.note}</span>
                  </div>
                ))}
              </div>
            )
          )}
        </div>
      </div>
    </div>
  );
}
