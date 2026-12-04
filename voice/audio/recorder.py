"""Record one utterance from the Mic: waits for speech, stops after silence."""
import numpy as np


def _rms(frame) -> float:
    return float(np.sqrt(np.mean(np.square(frame.astype(np.float32)))))


def record_until_silence(mic, silence_ms=900, max_seconds=15, no_speech_timeout=5,
                         min_rms=350, frame_ms=80):
    """Returns float32 audio (16 kHz mono) or None if nobody spoke."""
    frames, noise = [], []
    started, quiet_ms, waited_ms, total_ms = False, 0, 0, 0
    threshold = min_rms

    while total_ms < max_seconds * 1000:
        f = mic.read(timeout=1.0)
        if f is None:
            continue
        total_ms += frame_ms
        level = _rms(f)

        if not started:
            noise.append(level)
            if len(noise) >= 4:                       # adapt to room noise
                threshold = max(min_rms, float(np.mean(noise[-6:])) * 2.5)
            if level > threshold:
                started = True
                frames.append(f)
            else:
                waited_ms += frame_ms
                if waited_ms >= no_speech_timeout * 1000:
                    return None
            continue

        frames.append(f)
        quiet_ms = quiet_ms + frame_ms if level < threshold else 0
        if quiet_ms >= silence_ms:
            break

    if not frames:
        return None
    audio = np.concatenate(frames).astype(np.float32) / 32768.0
    return audio
