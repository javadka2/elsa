// Pure helpers for the HUD microphone (no browser APIs, so node can test them).

export const TARGET_RATE = 16000;

/** Linear resample of a mono Float32Array. */
export function resample(samples, fromRate, toRate = TARGET_RATE) {
  if (fromRate === toRate || samples.length === 0) return samples;
  const ratio = fromRate / toRate;
  const length = Math.max(1, Math.floor(samples.length / ratio));
  const out = new Float32Array(length);
  for (let i = 0; i < length; i += 1) {
    const position = i * ratio;
    const left = Math.floor(position);
    const right = Math.min(left + 1, samples.length - 1);
    const fraction = position - left;
    out[i] = samples[left] * (1 - fraction) + samples[right] * fraction;
  }
  return out;
}

export function concatFloat32(chunks) {
  const total = chunks.reduce((sum, chunk) => sum + chunk.length, 0);
  const out = new Float32Array(total);
  let offset = 0;
  for (const chunk of chunks) { out.set(chunk, offset); offset += chunk.length; }
  return out;
}

/** 16-bit PCM mono WAV. */
export function encodeWav(samples, sampleRate = TARGET_RATE) {
  const bytes = new Uint8Array(44 + samples.length * 2);
  const view = new DataView(bytes.buffer);
  const text = (offset, value) => { for (let i = 0; i < value.length; i += 1) view.setUint8(offset + i, value.charCodeAt(i)); };
  text(0, 'RIFF'); view.setUint32(4, 36 + samples.length * 2, true); text(8, 'WAVE');
  text(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true); view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  text(36, 'data'); view.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i += 1) {
    const clipped = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(44 + i * 2, clipped < 0 ? clipped * 0x8000 : clipped * 0x7fff, true);
  }
  return bytes;
}

/** base64 of bytes without blowing the call stack on large arrays. */
export function toBase64(bytes) {
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

export function rms(samples) {
  if (!samples.length) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i += 1) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}

/**
 * Ends the recording when speech has been heard and then stopped.
 * Adapts to the room: the first ~300 ms set the noise floor.
 */
export class EndOfSpeech {
  constructor({ sampleRate, silenceMs = 1300, maxMs = 20000, minSpeechMs = 250, noMatchMs = 7000 } = {}) {
    Object.assign(this, { sampleRate, silenceMs, maxMs, minSpeechMs, noMatchMs });
    this.elapsed = 0; this.speech = 0; this.quiet = 0; this.floor = null; this.calibrated = 0;
  }

  /** Returns 'continue', 'stop' (speech finished) or 'timeout' (nothing said / too long). */
  push(samples) {
    const ms = (samples.length / this.sampleRate) * 1000;
    const level = rms(samples);
    this.elapsed += ms;
    if (this.calibrated < 300) {            // measure the room before judging speech
      this.floor = this.floor === null ? level : Math.min(this.floor, level);
      this.calibrated += ms;
      return this.elapsed >= this.maxMs ? 'timeout' : 'continue';
    }
    const threshold = Math.max(0.012, (this.floor ?? 0) * 3);
    if (level > threshold) { this.speech += ms; this.quiet = 0; } else if (this.speech > 0) { this.quiet += ms; }
    if (this.speech >= this.minSpeechMs && this.quiet >= this.silenceMs) return 'stop';
    if (this.speech < this.minSpeechMs && this.elapsed >= this.noMatchMs) return 'timeout';
    return this.elapsed >= this.maxMs ? 'timeout' : 'continue';
  }

  get heardSpeech() { return this.speech >= this.minSpeechMs; }
}
