import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import Icon from '../components/Icon';
import { initials } from '../components/Brand';
import { api, session } from '../api/client';
import { FACILITY_ROLES } from '../constants/roles';

function convTimeAgo(iso) {
  if (!iso) return '';
  const sec = Math.floor((Date.now() - new Date(iso)) / 1000);
  if (sec < 60) return 'now';
  if (sec < 3600) return `${Math.floor(sec / 60)}m`;
  if (sec < 86400) return `${Math.floor(sec / 3600)}h`;
  return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

function timeAgo(iso) {
  const sec = Math.floor((Date.now() - new Date(iso)) / 1000);
  if (sec < 60) return 'just now';
  if (sec < 3600) return `${Math.floor(sec / 60)}m ago`;
  if (sec < 86400) return `${Math.floor(sec / 3600)}h ago`;
  return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

export default function Notifications() {
  const [list, setList] = useState(null);
  const [conversations, setConversations] = useState(null);
  const [tab, setTab] = useState('calls');
  const [error, setError] = useState('');
  const navigate = useNavigate();
  const basePath = FACILITY_ROLES.includes(session.role) ? '/provider/chat' : '/portal/chat';

  useEffect(() => {
    api.listNotifications().then(setList).catch((err) => setError(err.message || 'Could not load notifications.'));
    api.listMyConversations().then(setConversations).catch(() => setConversations([]));
  }, []);

  const calls = (list || []).filter((n) => n.type === 'incoming_call');

  async function open(n) {
    if (!n.read_at) await api.markNotificationRead(n.id).catch(() => {});
    if (n.link) navigate(n.link);
  }

  return (
    <>
      <div className="page-title"><div><h1>Notifications</h1><p>Missed calls and messages, in one place.</p></div></div>
      {error && <p className="slate" style={{ color: 'var(--warn-orange, #c0392b)' }}>{error}</p>}
      <div className="tabs">
        <button className={tab === 'calls' ? 'on' : ''} onClick={() => setTab('calls')}><Icon name="video" /> Video Calls {calls.length ? `(${calls.length})` : ''}</button>
        <button className={tab === 'chats' ? 'on' : ''} onClick={() => setTab('chats')}><Icon name="chat" /> Chats {conversations?.length ? `(${conversations.length})` : ''}</button>
      </div>
      <section className="card">
        {tab === 'calls' && (
          <>
            {!list && !error && <p className="slate" style={{ padding: 20 }}>Loading…</p>}
            {list && calls.length === 0 && <p className="slate" style={{ padding: 20 }}>Nothing here yet.</p>}
            {calls.map((n) => (
              <button key={n.id} className="list-row" style={{ width: '100%', textAlign: 'left', border: 0, background: n.read_at ? 'transparent' : 'var(--teal-pale)', cursor: 'pointer' }} onClick={() => open(n)}>
                <span className="tile-icon violet"><Icon name="video" /></span>
                <div className="grow"><b>{n.title}</b><small>{n.body}</small></div>
                <small className="muted">{timeAgo(n.created_at)}</small>
              </button>
            ))}
          </>
        )}
        {tab === 'chats' && (
          <>
            {conversations === null && <p className="slate" style={{ padding: 20 }}>Loading…</p>}
            {conversations && conversations.length === 0 && <p className="slate" style={{ padding: 20 }}>No conversations yet — chats start from an appointment or an instant call.</p>}
            {conversations && conversations.map((c) => (
              <button key={c.consultation_id} className="list-row" style={{ width: '100%', textAlign: 'left', border: 0, background: c.unread_count > 0 ? 'var(--teal-pale)' : 'transparent', cursor: 'pointer' }} onClick={() => navigate(`${basePath}/${c.appointment_id}`)}>
                <span className="avatar green">{initials(c.counterpart_name)}</span>
                <div className="grow"><b>{c.counterpart_name}</b><small>{c.last_message || (c.mode === 'telemedicine' ? 'Video consultation' : 'In-person')}</small></div>
                {c.unread_count > 0 && <span className="badge-count">{c.unread_count}</span>}
                <small className="muted">{convTimeAgo(c.last_message_at)}</small>
              </button>
            ))}
          </>
        )}
      </section>
    </>
  );
}
