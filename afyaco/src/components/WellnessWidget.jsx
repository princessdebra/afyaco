import { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import Icon from './Icon';
import WellnessPanel from './WellnessPanel';

export const OPEN_WELLNESS_EVENT = 'afyaco:open-wellness';

// Sticky, always-available assistant — mounted once in PortalLayout so it
// persists (and keeps its websocket connection) across every member page,
// instead of being its own destination tab a member has to navigate to.
export default function WellnessWidget() {
  const [open, setOpen] = useState(false);
  // Which thread to land on when something elsewhere opens the chat — trying
  // an activity opens it on the activity thread, so the question waiting there
  // is the first thing the member sees.
  const [openOn, setOpenOn] = useState(null);
  const location = useLocation();

  // Discreet notifications link to /portal?open=wellness
  useEffect(() => {
    if (new URLSearchParams(location.search).get('open') === 'wellness') setOpen(true);
  }, [location.search]);

  useEffect(() => {
    const openIt = (e) => {
      setOpenOn(e?.detail?.kind || null);
      setOpen(true);
    };
    window.addEventListener(OPEN_WELLNESS_EVENT, openIt);
    return () => window.removeEventListener(OPEN_WELLNESS_EVENT, openIt);
  }, []);

  return (
    <>
      <button
        className="btn primary"
        onClick={() => setOpen((v) => !v)}
        aria-label={open ? 'Close wellness assistant' : 'Open wellness assistant'}
        aria-expanded={open}
        style={{
          position: 'fixed', right: 16, bottom: 16, zIndex: 900,
          width: 42, height: 42, borderRadius: '50%', padding: 0,
          display: 'grid', placeItems: 'center', boxShadow: '0 4px 14px rgba(0,0,0,.18)',
        }}
      >
        <Icon name={open ? 'x' : 'heart'} style={{ width: 18, height: 18 }} />
      </button>

      {open && (
        <div
          role="dialog" aria-modal="false" aria-label="Wellness assistant"
          style={{
            position: 'fixed', right: 16, bottom: 66, zIndex: 900,
            width: 360, maxWidth: 'calc(100vw - 32px)', height: 520, maxHeight: 'calc(100vh - 120px)',
            background: '#fff', borderRadius: 16, border: '1px solid var(--border)',
            boxShadow: '0 12px 36px rgba(0,0,0,.22)', display: 'flex', flexDirection: 'column', overflow: 'hidden',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '12px 14px', borderBottom: '1px solid var(--border)', flexShrink: 0 }}>
            <Icon name="heart" />
            <div style={{ flex: 1 }}>
              <b style={{ fontSize: 13.5, display: 'block' }}>Wellness Assistant</b>
              <small className="slate" style={{ fontSize: 10.5 }}>Support & help using Afyaco — not a doctor</small>
            </div>
            <button className="btn sm" style={{ borderRadius: '50%', width: 28, height: 28, padding: 0 }} onClick={() => setOpen(false)} aria-label="Close">
              <Icon name="x" />
            </button>
          </div>
          <div style={{ flex: 1, minHeight: 0, padding: '0 10px' }}>
            <WellnessPanel active={open} compact openOn={openOn} onClose={() => setOpen(false)} />
          </div>
        </div>
      )}
    </>
  );
}
