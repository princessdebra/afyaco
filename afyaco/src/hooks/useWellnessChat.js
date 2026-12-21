import { useEffect, useRef, useState } from 'react';
import { api, wellnessChatWsUrl } from '../api/client';

// Same pattern as useOrderChat/useChatRoom, for the wellness assistant's
// conversation room. Tracks a persistent crisisFlagged flag once the server
// says any message in this conversation was flagged — the frontend banner
// stays up for the rest of the session even if later messages aren't.
export default function useWellnessChat(conversationId) {
  const [messages, setMessages] = useState([]);
  const [connected, setConnected] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [crisisFlagged, setCrisisFlagged] = useState(false);
  const wsRef = useRef(null);

  useEffect(() => {
    if (!conversationId) {
      setMessages([]);
      setCrisisFlagged(false);
      setConnected(false);
      return;
    }
    let cancelled = false;
    let ws;

    (async () => {
      try {
        const history = await api.getWellnessMessages(conversationId);
        if (cancelled) return;
        setMessages(history.map((m) => ({ id: m.id, role: m.role, text: m.content, actions: m.actions || null, time: new Date(m.created_at) })));
      } catch (err) {
        if (!cancelled) setError(err.message || 'Could not load this conversation.');
      }

      ws = new WebSocket(wellnessChatWsUrl(conversationId));
      wsRef.current = ws;
      ws.onopen = () => !cancelled && setConnected(true);
      ws.onclose = () => !cancelled && setConnected(false);
      ws.onerror = () => !cancelled && setError('Connection lost — messages may not send until this reconnects.');
      ws.onmessage = (evt) => {
        if (cancelled) return;
        const data = JSON.parse(evt.data);
        if (data.type === 'message') {
          setMessages((ms) => [...ms, { id: data.id, role: data.role, text: data.content, actions: data.actions || null, time: new Date(data.created_at) }]);
          if (data.role === 'assistant') setSending(false);
          if (data.crisis_flagged) setCrisisFlagged(true);
        }
      };
    })();

    return () => {
      cancelled = true;
      ws?.close();
    };
  }, [conversationId]);

  function send(text) {
    const body = text.trim();
    if (!body || wsRef.current?.readyState !== WebSocket.OPEN) return;
    setSending(true);
    wsRef.current.send(JSON.stringify({ type: 'message', body }));
  }

  return { messages, connected, sending, error, crisisFlagged, send };
}
