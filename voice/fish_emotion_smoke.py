"""Generate real Fish Audio samples to validate ELSA's emotion-to-voice mapping.

Run from the repository root:
    voice/venv/bin/python -m voice.fish_emotion_smoke

Tests the configured Fish voice ID with S3 Pro and Persian (fa) by default.
Writes WAV files and a manifest without changing the production TTS settings.
"""
from __future__ import annotations

import argparse
import json
import os
import time
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from emotion.voice import derive_voice_expression, fish_direction_stream

HERE = Path(__file__).resolve().parent
TEXTS = {
    "fa": "من اینجام. می‌خوام درکت کنم، پس راحت و صادقانه بهم بگو چه احساسی داری.",
    "en": "I am here. I want to understand you, so tell me honestly how you feel.",
}

# Controlled snapshots keep the spoken text identical while changing only delivery.
# They exercise the real emotion-to-voice mapper; they are not appraisals of a user.
CASES: tuple[tuple[str, dict[str, Any] | None], ...] = (
    ("baseline", None),
    ("upbeat", {
        "relational_mode": "open",
        "values": {"joy": 84, "excitement": 88, "motivation": 65},
        "response_profile": {"tone": "upbeat", "relational_mode": "open",
                             "warmth": 70, "playfulness": 68, "engagement": 82},
    }),
    ("gentle", {
        "relational_mode": "open",
        "values": {"sadness": 74, "contentment": 35},
        "response_profile": {"tone": "gentle", "relational_mode": "open",
                             "warmth": 82, "playfulness": 25, "engagement": 65},
    }),
    ("affectionate", {
        "relational_mode": "affectionate",
        "values": {"affection": 88, "trust": 82, "contentment": 70},
        "response_profile": {"tone": "warm", "relational_mode": "affectionate",
                             "warmth": 88, "playfulness": 55, "engagement": 82},
    }),
    ("sulking", {
        "relational_mode": "sulking",
        "values": {"hurt": 72, "disappointment": 54, "resentment": 30},
        "response_profile": {"tone": "reserved", "relational_mode": "sulking",
                             "warmth": 42, "playfulness": 10, "directness": 55},
    }),
    ("firm", {
        "relational_mode": "angry",
        "values": {"anger": 84, "irritation": 60},
        "response_profile": {"tone": "firm", "relational_mode": "angry",
                             "warmth": 45, "playfulness": 10, "directness": 88},
    }),
)


def load_env() -> None:
    env_path = HERE / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def write_wav(path: Path, pcm: bytearray, sample_rate: int) -> None:
    # Fish PCM is 16-bit mono. Remove a trailing partial sample if one is returned.
    if len(pcm) % 2:
        del pcm[-1:]
    if not pcm:
        raise RuntimeError("Fish Audio returned no PCM audio.")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)


def generate(client: Any, text: str, profile: Any, voice_id: str, model: str,
             language: str, fish_cfg: dict, sample_rate: int,
             output_path: Path) -> dict[str, Any]:
    from fishaudio.types import TTSConfig

    speed = profile.speed if profile is not None else 1.0
    stream = None
    pcm = bytearray()
    started = time.perf_counter()
    first_audio_ms = None
    try:
        stream_kwargs = {
            "reference_id": voice_id,
            "model": model,
            "language": language,
            "format": "pcm",
            "speed": speed,
            # sample_rate belongs to TTSConfig, not a stream_websocket keyword.
            "config": TTSConfig(sample_rate=sample_rate),
        }
        # Fish's free S3 Pro test tier asks clients to omit latency.
        if model != "s3-pro-free":
            stream_kwargs["latency"] = fish_cfg.get("latency", "balanced")
        stream = client.tts.stream_websocket(
            fish_direction_stream([text], profile),
            **stream_kwargs,
        )
        for chunk in stream:
            if first_audio_ms is None:
                first_audio_ms = (time.perf_counter() - started) * 1000
            pcm.extend(chunk)
    finally:
        close = getattr(stream, "close", None)
        if callable(close):
            close()

    total_ms = (time.perf_counter() - started) * 1000
    write_wav(output_path, pcm, sample_rate)
    return {
        "file": output_path.name,
        "direction": profile.direction if profile is not None else "untagged baseline",
        "model": model,
        "language": language,
        "voice_id": voice_id,
        "speed": speed,
        "first_audio_ms": round(first_audio_ms, 1) if first_audio_ms is not None else None,
        "total_ms": round(total_ms, 1),
        "pcm_bytes": len(pcm),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=("fa", "en", "both"), default="fa")
    parser.add_argument("--model", choices=("s3-pro-free", "s3-pro", "s2.1-pro"),
                        default="s3-pro-free",
                        help="Defaults to Fish's free S3 Pro test tier; use s3-pro for production.")
    parser.add_argument("--voice-id", default=None,
                        help="Optional Fish voice ID override; defaults to voice/config.yaml.")
    parser.add_argument("--output", type=Path, default=HERE / "emotion_samples")
    parser.add_argument("--yes", action="store_true", help="Skip the API-request confirmation.")
    args = parser.parse_args()

    load_env()
    api_key = os.getenv("FISH_API_KEY")
    if not api_key or api_key == "put_your_key_here":
        parser.error("FISH_API_KEY is missing. Set it in voice/.env; do not paste it into chat.")

    cfg = yaml.safe_load((HERE / "config.yaml").read_text(encoding="utf-8"))
    fish_cfg = (cfg.get("tts") or {}).get("fish") or {}
    voice_id = args.voice_id or fish_cfg.get("voice_id")
    if not voice_id:
        parser.error("voice/config.yaml is missing tts.fish.voice_id.")

    sample_rate = int(fish_cfg.get("sample_rate", 44100))
    languages = ("fa", "en") if args.language == "both" else (args.language,)
    request_count = len(languages) * len(CASES)
    print(f"This will make {request_count} short Fish Audio streaming requests "
          f"using voice {voice_id}, model {args.model}, language(s) {'/'.join(languages)}.")
    if not args.yes:
        try:
            confirmed = input("Continue? [y/N] ").strip().lower() in {"y", "yes"}
        except EOFError:
            confirmed = False
        if not confirmed:
            print("Cancelled; no Fish Audio requests were sent.")
            return 0

    run_dir = args.output.expanduser() / datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-utc")
    run_dir.mkdir(parents=True, exist_ok=False)

    from fishaudio import FishAudio

    client = FishAudio(api_key=api_key)
    results = []
    try:
        for language in languages:
            text = TEXTS[language]
            for index, (case_name, snapshot) in enumerate(CASES, start=1):
                profile = derive_voice_expression(snapshot) if snapshot is not None else None
                filename = f"{language}_{index:02d}_{case_name}.wav"
                print(f"[{language}] {case_name}: generating {filename} ...", flush=True)
                result = generate(client, text, profile, voice_id, args.model,
                                  language, fish_cfg, sample_rate, run_dir / filename)
                results.append({"language": language, "case": case_name, "text": text, **result})
                print(f"  first audio: {result['first_audio_ms']} ms | "
                      f"total: {result['total_ms']} ms", flush=True)
    finally:
        client.close()

    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": args.model,
        "voice_id": voice_id,
        "languages": list(languages),
        "latency": None if args.model == "s3-pro-free" else fish_cfg.get("latency", "balanced"),
        "sample_rate": sample_rate,
        "format": "16-bit mono PCM in WAV containers",
        "results": results,
    }
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"\nDone. Listen to the samples in: {run_dir}")
    print("Compare each language's baseline with its five emotional versions.")
    print("The production voice/config.yaml model and voice routing were not changed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
