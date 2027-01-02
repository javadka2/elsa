import { toBase64 } from './audioWav.js';
import { useCallback, useEffect, useRef, useState } from 'react';

/* Connects the HUD to the ELSA Python engine (python main.py --ui).
   Protocol: see ELSA/bridge.py. Reconnects automatically, so you can start
   the HUD and the engine in any order. */
const WS_URL = import.meta.env.VITE_ELSA_WS || import.meta.env.VITE_EDITH_WS || 'ws://127.0.0.1:8765/ws';
const RETRY_MS = [500, 1000, 2000, 4000, 8000];
const OFFLINE_MESSAGE = 'ELSA is offline. Start the engine with: python main.py --ui';
const WEB_ACTIVE = new Set(['starting', 'searching', 'reading', 'analyzing']);

const toMessage = (item, index) => ({
  id: 'history-' + index,
  role: item.role === 'user' ? 'user' : 'assistant',
  content: String(item.content ?? ''),
  timestamp: item.ts ?? null,
});

function normaliseEmotionSnapshot(payload) {
  if (!payload || typeof payload !== 'object') return null;
  const snapshot = payload.snapshot ?? payload.state ?? payload;
  if (!snapshot || typeof snapshot !== 'object') return null;
  const values = snapshot.values ?? snapshot.emotions;
  if (!values || typeof values !== 'object' || Array.isArray(values)) return null;
  return { ...snapshot, values, live: payload.type === 'emotion' || Boolean(snapshot.live) };
}

export function useElsaBridge({ enabled = true } = {}) {
  const [connection, setConnection] = useState(enabled ? 'connecting' : 'offline');
  const [messages, setMessages] = useState([]);
  const [stats, setStats] = useState(null);
  const [isProcessing, setIsProcessing] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [audioLevel, setAudioLevel] = useState(0);
  const [pendingConfirm, setPendingConfirm] = useState(null);
  const [activeTool, setActiveTool] = useState(null);
  const [permissionNotice, setPermissionNotice] = useState(null);
  const [webState, setWebState] = useState(null);
  const [emotionState, setEmotionState] = useState(null);
  const pendingFilesRef = useRef([]);
  const toolTimerRef = useRef(null);
  const socketRef = useRef(null);
  const pendingRef = useRef(new Map());
  const sttRef = useRef(new Map());

  useEffect(() => {
    if (!enabled) return undefined;
    let closed = false;
    let attempt = 0;
    let retryTimer = null;

    const settleAll = (error) => {
      pendingRef.current.forEach(({ reject }) => reject(error));
      pendingRef.current.clear();
    };

    const upsertAssistant = (id, updater) => {
      const key = 'assistant-' + id;
      setMessages((previous) => {
        const index = previous.findIndex((message) => message.id === key);
        if (index === -1) {
          return [...previous, updater({ id: key, role: 'assistant', content: '', timestamp: new Date(), streaming: true })];
        }
        const copy = previous.slice();
        copy[index] = updater(copy[index]);
        return copy;
      });
    };

    const handle = (event) => {
      let data;
      try { data = JSON.parse(event.data); } catch { return; }

      switch (data.type) {
        case 'hello': {
          setMessages((data.history ?? []).map(toMessage));
          if (data.stats) { const { type, ...rest } = data.stats; setStats(rest); }
          setEmotionState(normaliseEmotionSnapshot(data.emotion ?? data.emotionState));
          setIsSpeaking(false);
          setConnection('online');
          break;
        }
        case 'stats': {
          const { type, ...rest } = data;
          setStats((previous) => ({ ...previous, ...rest }));
          break;
        }
        case 'stt_result': {
          const waiting = sttRef.current.get(data.id);
          sttRef.current.delete(data.id);
          if (waiting) {
            window.clearTimeout(waiting.timer);
            if (data.ok) waiting.resolve(String(data.text ?? ''));
            else waiting.reject(new Error(data.status === 429 ? 'the speech limit was reached, try again in a minute' : (data.error || 'failed')));
          }
          break;
        }
        case 'emotion': {
          const snapshot = normaliseEmotionSnapshot(data);
          if (snapshot) setEmotionState(snapshot);
          break;
        }
        case 'chunk':
          setIsProcessing(true);
          upsertAssistant(data.id, (message) => ({ ...message, content: message.content + data.text }));
          break;
        case 'done': {
          const files = Array.isArray(data.files) ? data.files : pendingFilesRef.current;
          pendingFilesRef.current = [];
          upsertAssistant(data.id, (message) => ({
            ...message, content: data.text ?? message.content, streaming: false,
            ...(files.length ? { files } : {}),
          }));
          setIsProcessing(false);
          setWebState((previous) => previous && WEB_ACTIVE.has(previous.stage) ? { ...previous, stage: 'error', code: 'not_dispatched' } : previous);
          pendingRef.current.get(data.id)?.resolve(data.text);
          pendingRef.current.delete(data.id);
          break;
        }
        case 'error': {
          setMessages((previous) => previous.filter((message) => !(message.id === 'assistant-' + data.id && !message.content)));
          setIsProcessing(false);
          setActiveTool(null);
          setWebState((previous) => previous && WEB_ACTIVE.has(previous.stage) ? { ...previous, stage: 'error', code: 'turn_failed' } : previous);
          const pending = pendingRef.current.get(data.id);
          if (pending) pending.reject(new Error(data.message || 'ELSA could not answer.'));
          pendingRef.current.delete(data.id);
          break;
        }
        case 'speaking':
          setIsSpeaking(Boolean(data.value));
          break;
        case 'cancelled': {
          setMessages((previous) => previous.flatMap((message) => {
            if (message.id !== 'assistant-' + data.id) return [message];
            return message.content ? [{ ...message, streaming: false }] : [];
          }));
          setIsProcessing(false);
          setActiveTool(null);
          setPendingConfirm(null);
          setWebState((previous) => previous && WEB_ACTIVE.has(previous.stage) ? { ...previous, stage: 'cancelled' } : previous);
          pendingRef.current.get(data.id)?.resolve('');
          pendingRef.current.delete(data.id);
          break;
        }
        case 'confirm':
          setPendingConfirm({ id: data.id, confirmText: data.confirmText, cancelText: data.cancelText });
          break;
        case 'files':
          pendingFilesRef.current = Array.isArray(data.items) ? data.items : [];
          break;
        case 'permission':
          setPermissionNotice({ message: data.message, url: data.url });
          break;
        case 'web':
          setWebState((previous) => data.stage === 'starting' ? data : { ...previous, ...data });
          break;
        case 'tool': {
          setActiveTool({ name: data.name, status: data.status, safety: data.safety });
          window.clearTimeout(toolTimerRef.current);
          if (data.status !== 'running') {
            toolTimerRef.current = window.setTimeout(() => setActiveTool(null), 1600);
          }
          break;
        }
        case 'notice':
          // ELSA speaks first (the morning brief).
          setMessages((previous) => [...previous, { id: 'notice-' + Date.now(), role: 'assistant', content: data.text, timestamp: new Date() }]);
          break;
        case 'shutdown':
          // The user told ELSA to shut down: close the HUD window as well.
          window.elsaDesktop?.close?.();
          break;
        default:
          break;
      }
    };

    const connect = () => {
      if (closed) return;
      setConnection('connecting');
      const socket = new WebSocket(WS_URL);
      socketRef.current = socket;
      socket.onopen = () => { attempt = 0; };
      socket.onmessage = handle;
      socket.onclose = () => {
        if (socketRef.current === socket) socketRef.current = null;
        setIsProcessing(false);
        setIsSpeaking(false);
        setActiveTool(null);
        setPendingConfirm(null);
        setWebState(null);
        setEmotionState(null);
        settleAll(new Error(OFFLINE_MESSAGE));
        if (closed) return;
        setConnection('offline');
        retryTimer = window.setTimeout(connect, RETRY_MS[Math.min(attempt, RETRY_MS.length - 1)]);
        attempt += 1;
      };
      socket.onerror = () => socket.close();
    };

    connect();
    return () => {
      closed = true;
      window.clearTimeout(retryTimer);
      socketRef.current?.close();
    };
  }, [enabled]);

  // The engine does not expose the real audio waveform, so the orb gets a soft
  // speech-like pulse while ELSA is speaking.
  useEffect(() => {
    if (!isSpeaking) { setAudioLevel(0); return undefined; }
    const timer = window.setInterval(() => {
      setAudioLevel((previous) => previous * 0.5 + (0.25 + Math.random() * 0.65) * 0.5);
    }, 90);
    return () => window.clearInterval(timer);
  }, [isSpeaking]);

  const sendMessage = useCallback((text) => {
    const socket = socketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      return Promise.reject(new Error(OFFLINE_MESSAGE));
    }
    const id = String(Date.now());
    setPendingConfirm(null);
    setPermissionNotice(null);
    pendingFilesRef.current = [];
    setMessages((previous) => [...previous, { id: 'user-' + id, role: 'user', content: text, timestamp: new Date() }]);
    setIsProcessing(true);
    if (/^search the web:/i.test(text)) setWebState({ stage: 'starting', query: text.slice(0, 180), sources: [] });
    return new Promise((resolve, reject) => {
      pendingRef.current.set(id, { resolve, reject });
      socket.send(JSON.stringify({ type: 'chat', id, text }));
    });
  }, []);

  const transcribe = useCallback((wavBytes, language) => {
    const socket = socketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN) return Promise.reject(new Error(OFFLINE_MESSAGE));
    const id = `stt-${Date.now()}`;
    return new Promise((resolve, reject) => {
      const timer = window.setTimeout(() => { sttRef.current.delete(id); reject(new Error('timed out')); }, 25000);
      sttRef.current.set(id, { resolve, reject, timer });
      socket.send(JSON.stringify({ type: 'stt', id, audio: toBase64(wavBytes), ...(language ? { lang: language } : {}) }));
    });
  }, []);

  const interrupt = useCallback(() => {
    const socket = socketRef.current;
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: 'interrupt' }));
  }, []);

  const cancel = useCallback(() => {
    const socket = socketRef.current;
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: 'cancel' }));
  }, []);
  const send = useCallback((payload) => {
    const socket = socketRef.current;
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(payload));
  }, []);
  const fileAction = useCallback((action, path) => send({ type: 'file_action', action, path }), [send]);
  const openSettings = useCallback((url) => send({ type: 'open_settings', url }), [send]);
  const openWebSource = useCallback((url) => send({ type: 'open_web_source', url }), [send]);

  return {
    connection, messages, stats, isProcessing, isSpeaking, audioLevel,
    pendingConfirm, activeTool, permissionNotice, sendMessage, transcribe, interrupt, cancel,
    fileAction, openSettings, webState, openWebSource, emotionState,
  };
}
