import { useEffect, useRef, useState } from 'react';
import { api, orderChatWsUrl } from '../api/client';

// Same pattern as useChatRoom (consultation chat), scoped to a fulfilment
// order instead — a member asking a pharmacy/lab about progress. No typing
// indicator here; the extra signal isn't worth it for a lightweight inquiry
// thread the way it is for a live consultation.
export default function useOrderChat(orderId, myRole) {
  const [messages, setMessages] = useState([]);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState('');
  const wsRef = useRef(null);

  useEffect(() => {
    if (!orderId) return;
    let cancelled = false;
    let ws;

    (async () => {
      try {
        const history = await api.getOrderMessages(orderId);
        if (cancelled) return;
        setMessages(history.map((m) => ({ id: m.id, from: m.sender_role, text: m.body, time: new Date(m.created_at), read: Boolean(m.read_at) })));
      } catch (err) {
        if (!cancelled) setError(err.message || 'Could not load message history.');
      }

      ws = new WebSocket(orderChatWsUrl(orderId));
      wsRef.current = ws;
      ws.onopen = () => !cancelled && setConnected(true);
      ws.onclose = () => !cancelled && setConnected(false);
      ws.onerror = () => !cancelled && setError('Connection lost — messages may not send until this reconnects.');
      ws.onmessage = (evt) => {
        if (cancelled) return;
        const data = JSON.parse(evt.data);
        if (data.type === 'message') {
          setMessages((ms) => [...ms, { id: data.id, from: data.sender_role, text: data.body, time: new Date(data.created_at), read: false }]);
        } else if (data.type === 'read') {
          if (data.reader_role === myRole) return;
          setMessages((ms) => ms.map((m) => (m.from === myRole ? { ...m, read: true } : m)));
        }
      };
    })();

    return () => {
      cancelled = true;
      ws?.close();
    };
  }, [orderId, myRole]);

  function send(text) {
    const body = text.trim();
    if (!body || wsRef.current?.readyState !== WebSocket.OPEN) return;
    wsRef.current.send(JSON.stringify({ type: 'message', body }));
  }

  function markRead() {
    if (wsRef.current?.readyState === WebSocket.OPEN) wsRef.current.send(JSON.stringify({ type: 'read' }));
  }

  return { messages, connected, error, send, markRead };
}
