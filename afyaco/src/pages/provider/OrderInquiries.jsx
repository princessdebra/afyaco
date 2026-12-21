import { useEffect, useState } from 'react';
import Icon from '../../components/Icon';
import { initials } from '../../components/Brand';
import { api, session } from '../../api/client';
import OrderInquiryModal from '../../components/OrderInquiryModal';

// Home page for pharmacy/lab staff logins — every order placed with them,
// so members' "ask about my order" messages have someone real to answer.
export default function ProviderOrderInquiries() {
  const [orders, setOrders] = useState(null);
  const [error, setError] = useState('');
  const [openOrder, setOpenOrder] = useState(null);

  async function load() {
    try {
      setOrders(await api.getMyOrders());
    } catch (err) {
      setError(err.message || 'Could not load orders.');
    }
  }

  useEffect(() => { load(); }, []);

  return (
    <>
      <div className="page-title">
        <div><h1>Orders</h1><p>{session.tenantName || 'Your pharmacy/lab'} — reply to members asking about their order.</p></div>
      </div>
      {error && <p className="slate" style={{ color: 'var(--warn-orange, #c0392b)' }}>{error}</p>}
      {!error && !orders && <p className="slate">Loading orders…</p>}
      {orders && orders.length === 0 && <p className="slate" style={{ padding: 20 }}>No orders placed with you yet.</p>}
      {orders && orders.length > 0 && (
        <section className="card">
          {orders.map((o) => (
            <button key={o.id} className="list-row" style={{ width: '100%', textAlign: 'left', border: 0, background: 'transparent', cursor: 'pointer' }} onClick={() => setOpenOrder(o)}>
              <span className="avatar">{initials(o.member_name || 'Member')}</span>
              <div className="grow">
                <b>{o.item_name || (o.kind === 'pharmacy' ? 'Prescription' : 'Lab test')}</b>
                <small>{o.member_name || 'Member'}{o.delivery_address ? ` · ${o.delivery_address}` : ''}</small>
              </div>
              <span className="pill gray" style={{ textTransform: 'capitalize' }}>{o.status.replace('_', ' ')}</span>
              {o.unread_count > 0 && <span className="badge-count">{o.unread_count}</span>}
              <Icon name="chat" className="muted" />
            </button>
          ))}
        </section>
      )}
      {openOrder && (
        <OrderInquiryModal order={openOrder} myRole="provider_staff" onClose={() => { setOpenOrder(null); load(); }} />
      )}
    </>
  );
}
