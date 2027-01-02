import { useCallback, useEffect, useRef, useState } from 'react';
import { EndOfSpeech, TARGET_RATE, concatFloat32, encodeWav, resample } from './audioWav.js';

const WORKLET = `
class Capture extends AudioWorkletProcessor {
  constructor() { super(); this.buffer = []; this.count = 0; }
  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (channel) {
      this.buffer.push(new Float32Array(channel)); this.count += channel.length;
      if (this.count >= 2048) {
        const out = new Float32Array(this.count); let at = 0;
        for (const part of this.buffer) { out.set(part, at); at += part.length; }
        this.port.postMessage(out, [out.buffer]); this.buffer = []; this.count = 0;
      }
    }
    return true;
  }
}
registerProcessor('elsa-capture', Capture);`;

const MIC_SETTINGS = 'x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone';

/**
 * Click once to talk: records until you stop speaking, turns the speech into text through ELSA
 * (Groq Whisper) and hands the text to `onText`. Click again to finish early; Escape cancels.
 */
export function useVoiceInput({ transcribe, onText, onNotice, disabled = false }) {
  const [state, setState] = useState('idle');          // idle | listening | transcribing
  const [level, setLevel] = useState(0);
  const session = useRef(null);
  // Audio callbacks outlive a render: always call the latest handlers, never stale ones.
  const latest = useRef({ transcribe, onText, onNotice });
  latest.current = { transcribe, onText, onNotice };
  const supported = typeof navigator !== 'undefined' && !!navigator.mediaDevices?.getUserMedia && typeof AudioWorkletNode !== 'undefined';

  const cleanup = useCallback(() => {
    const current = session.current;
    session.current = null;
    if (!current) return;
    try { current.node?.port && (current.node.port.onmessage = null); } catch { /* already closed */ }
    try { current.source?.disconnect(); current.node?.disconnect(); } catch { /* already closed */ }
    current.stream?.getTracks().forEach((track) => track.stop());
    current.context?.close().catch(() => {});
  }, []);

  const finish = useCallback(async (send) => {
    const current = session.current;
    if (!current || current.finishing) return;
    current.finishing = true;
    const chunks = current.chunks;
    const rate = current.context.sampleRate;
    const heard = current.detector.heardSpeech;
    cleanup();
    setLevel(0);
    if (!send || !heard || !chunks.length) {
      setState('idle');
      if (send) latest.current.onNotice?.('I did not hear anything. Click the microphone and try again.');
      return;
    }
    setState('transcribing');
    try {
      const wav = encodeWav(resample(concatFloat32(chunks), rate, TARGET_RATE), TARGET_RATE);
      const text = (await latest.current.transcribe(wav)).trim();
      if (!text) latest.current.onNotice?.('I could not make out the words. Try again a little closer to the microphone.');
      else await latest.current.onText(text);
    } catch (error) {
      latest.current.onNotice?.(`Speech recognition is unavailable right now (${error?.message || 'error'}). You can type instead, or say «الکسا».`);
    } finally {
      setState('idle');
    }
  }, [cleanup]);

  const start = useCallback(async () => {
    const { onNotice } = latest.current;
    if (!supported) { onNotice?.('This window cannot use the microphone.'); return; }
    try {
      if (window.elsaDesktop?.requestMicrophone) {
        const access = await window.elsaDesktop.requestMicrophone();
        if (access !== 'granted') { onNotice?.('Microphone access is off for ALEXA.', MIC_SETTINGS); return; }
      }
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      const context = new AudioContext();
      const url = URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' }));
      await context.audioWorklet.addModule(url);
      URL.revokeObjectURL(url);
      const source = context.createMediaStreamSource(stream);
      const node = new AudioWorkletNode(context, 'elsa-capture');
      const detector = new EndOfSpeech({ sampleRate: context.sampleRate });
      const current = { stream, context, source, node, detector, chunks: [], finishing: false };
      session.current = current;
      node.port.onmessage = (event) => {
        if (session.current !== current) return;
        current.chunks.push(event.data);
        let sum = 0; for (let i = 0; i < event.data.length; i += 1) sum += event.data[i] * event.data[i];
        setLevel(Math.min(1, Math.sqrt(sum / event.data.length) * 6));
        const verdict = detector.push(event.data);
        if (verdict === 'stop') finish(true);
        else if (verdict === 'timeout') finish(detector.heardSpeech);
      };
      source.connect(node);
      setState('listening');
    } catch (error) {
      cleanup();
      setState('idle');
      const denied = error?.name === 'NotAllowedError' || error?.name === 'SecurityError';
      latest.current.onNotice?.(denied ? 'Microphone access is off for ALEXA.' : 'No microphone was found.', denied ? MIC_SETTINGS : undefined);
    }
  }, [cleanup, finish, supported]);

  const toggle = useCallback(() => {
    if (disabled) return;
    if (state === 'idle') start();
    else if (state === 'listening') finish(true);
  }, [disabled, finish, start, state]);

  const cancel = useCallback(() => { if (state === 'listening') { finish(false); } }, [finish, state]);

  useEffect(() => {
    const onKey = (event) => { if (event.key === 'Escape') cancel(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [cancel]);
  useEffect(() => cleanup, [cleanup]);

  return { state, level, toggle, cancel, supported };
}
