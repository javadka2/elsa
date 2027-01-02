import assert from 'node:assert/strict';
import { EndOfSpeech, concatFloat32, encodeWav, resample, rms, toBase64 } from './audioWav.js';

const tone = (ms, amp, rate = 16000) => Float32Array.from({ length: Math.round((rate * ms) / 1000) }, (_, i) => amp * Math.sin(i / 7));

// WAV container is what the bridge validates and Groq accepts
const wav = encodeWav(tone(100, 0.5));
assert.equal(String.fromCharCode(...wav.slice(0, 4)), 'RIFF');
assert.equal(String.fromCharCode(...wav.slice(8, 12)), 'WAVE');
const view = new DataView(wav.buffer);
assert.equal(view.getUint32(24, true), 16000);                       // sample rate
assert.equal(view.getUint32(40, true), 1600 * 2);                    // data bytes
assert.equal(wav.length, 44 + 1600 * 2);
assert.ok(view.getInt16(44 + 2 * 50, true) !== 0);                   // not silence
assert.equal(encodeWav(Float32Array.of(2, -2)).length, 48);          // clipping does not throw

// resampling keeps duration
assert.equal(resample(new Float32Array(48000), 48000).length, 16000);
assert.equal(resample(new Float32Array(44100), 44100).length, 16000);
assert.equal(resample(Float32Array.of(0, 1), 16000).length, 2);      // already 16 kHz: untouched

// base64 of a large buffer works (no stack overflow) and round-trips
const big = new Uint8Array(500000).map((_, i) => i % 251);
assert.deepEqual(Uint8Array.from(Buffer.from(toBase64(big), 'base64')), big);

assert.equal(concatFloat32([Float32Array.of(1, 2), Float32Array.of(3)]).join(), '1,2,3');
assert.ok(rms(tone(50, 0.5)) > 0.3 && rms(new Float32Array(10)) === 0);

// End of speech: quiet 300 ms, talk 800 ms, silence -> stop
function run(parts, options = {}) {
  const detector = new EndOfSpeech({ sampleRate: 16000, ...options });
  for (const [ms, amp] of parts) {
    for (let t = 0; t < ms; t += 64) {
      const verdict = detector.push(tone(64, amp));
      if (verdict !== 'continue') return { verdict, detector, at: t };
    }
  }
  return { verdict: 'continue', detector };
}
assert.equal(run([[400, 0.002], [800, 0.3], [2000, 0.002]]).verdict, 'stop');
assert.equal(run([[400, 0.002], [800, 0.3], [600, 0.002], [500, 0.3], [1500, 0.002]]).verdict, 'stop');   // a pause inside a sentence
assert.equal(run([[400, 0.002], [800, 0.3], [600, 0.002], [200, 0.3]]).verdict, 'continue');              // does not stop mid sentence
assert.equal(run([[400, 0.002], [8000, 0.002]]).verdict, 'timeout');                                     // nobody spoke
assert.equal(run([[400, 0.002], [30000, 0.3]]).verdict, 'timeout');                                      // capped at 20 s
// a noisy room (steady fan) is not mistaken for speech forever
assert.equal(run([[400, 0.02], [800, 0.3], [2500, 0.02]]).verdict, 'stop');
console.log('audioWav ok');
