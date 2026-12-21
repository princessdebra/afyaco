import { useEffect, useState } from 'react';
import { NavLink, Outlet, Link } from 'react-router-dom';
import Icon from './Icon';
import { Brand } from './Brand';
import UserMenu from './UserMenu';
import NotificationBell from './NotificationBell';
import ToastStack from './ToastStack';
import useNotifications from '../hooks/useNotifications';
import { api, session } from '../api/client';

const STATUS_ROLES = ['clinician', 'provider_participant'];

function AvailabilityToggle() {
  const [status, setStatus] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!STATUS_ROLES.includes(session.role)) return;
    api.getMyProvider().then((p) => setStatus(p.availability_status)).catch(() => setStatus('available'));
  }, []);

  async function toggle() {
    const next = status === 'available' ? 'unavailable' : 'available';
    setSaving(true);
    try {
      const provider = await api.setMyStatus(next);
      setStatus(provider.availability_status);
    } catch {
      // leave status as-is — the toggle just won't visibly move
    } finally {
      setSaving(false);
    }
  }

  if (!STATUS_ROLES.includes(session.role)) return null;
  const available = status === 'available';
  return (
    <button
      className="btn sm"
      onClick={toggle}
      disabled={saving || status === null}
      style={{ display: 'flex', alignItems: 'center', gap: 6, background: available ? 'var(--teal-pale)' : '#fdeceb', borderColor: available ? 'var(--teal-primary)' : '#e8365d', color: available ? 'var(--teal-deep)' : '#e8365d' }}
      title="Toggle whether members can call you right now"
    >
      <i style={{ width: 7, height: 7, borderRadius: '50%', background: available ? '#2ecc71' : '#e8365d', display: 'inline-block' }} />
      {available ? 'Available' : 'Unavailable'}
    </button>
  );
}

// Separate shell from the member PortalLayout — distinct nav, distinct top
// bar (no member identity shown here), and gated by role via RequireAuth.
const CLINICIAN_NAV = [
  ['/provider', 'Home', 'home', true],
  ['/provider/notifications', 'Notifications', 'bell', false, 'all'],
  ['/provider/appointments', 'Appointments', 'cal', false, 'chat'],
  ['/provider/claims', 'Claims', 'file'],
  ['/provider/hospital/encounter', 'Hospital Check-in', 'hospital'],
  ['/provider/wellness-support', 'Member Support', 'heart'],
  ['/provider/content-review', 'Content Review', 'file'],
  ['/provider/support', 'Support', 'help'],
];

// Pharmacy/lab staff don't have appointments, claims or hospital check-in —
// their whole job here is replying to order inquiries.
const ORDER_STAFF_NAV = [
  ['/provider/orders', 'Orders', 'chat', true],
  ['/provider/notifications', 'Notifications', 'bell', false, 'all'],
  ['/provider/support', 'Support', 'help'],
];

export default function ProviderLayout() {
  const { notifications, unreadCount, unreadChatCount, toasts, markRead, markAllRead, dismissToast } = useNotifications();
  const NAV = session.role === 'pharmacy' || session.role === 'laboratory' ? ORDER_STAFF_NAV : CLINICIAN_NAV;

  return (
    <div className="portal">
      <header className="topbar">
        <Link to="/provider"><Brand tagline={false} /><small style={{ marginLeft: 8, color: 'var(--muted)' }}>Provider Portal</small></Link>
        <div style={{ flex: 1 }} />
        <div className="tb-right">
          <AvailabilityToggle />
          <NotificationBell notifications={notifications} unreadCount={unreadCount} markRead={markRead} markAllRead={markAllRead} />
          <UserMenu fallbackIcon="hospital" />
        </div>
      </header>
      <nav className="sidebar" aria-label="Provider">
        {NAV.map(([to, label, icon, end, badgeKey]) => (
          <NavLink key={to} to={to} end={end} className={({ isActive }) => (isActive ? 'active' : '')}>
            <Icon name={icon} />{label}
            {badgeKey === 'chat' && unreadChatCount > 0 && <span className="badge-count">{unreadChatCount}</span>}
            {badgeKey === 'all' && unreadCount > 0 && <span className="badge-count">{unreadCount}</span>}
          </NavLink>
        ))}
      </nav>
      <main className="main"><Outlet /></main>
      <ToastStack toasts={toasts} dismissToast={dismissToast} />
    </div>
  );
}
