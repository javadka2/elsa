"""Build the speech-to-text engine from config.yaml."""
from __future__ import annotations

from .base import STTEngine
from .chain import ChainSTT


def build_stt(scfg: dict, ecfg: dict | None = None) -> STTEngine:
    """stt.engine_order: [cloud, local] (default [local]). Cloud failures fall back to local."""
    order = [str(name).lower() for name in (scfg.get("engine_order") or ["local"])]
    engines: list[STTEngine] = []
    for name in order:
        if name == "cloud":
            from .cloud_engine import ElsaCloudSTT
            cloud = dict(scfg.get("cloud") or {})
            if not cloud.get("url") and ecfg and ecfg.get("health_url"):
                cloud["url"] = str(ecfg["health_url"]).rsplit("/", 1)[0] + "/stt"
            cloud.setdefault("language", scfg.get("language"))
            engines.append(ElsaCloudSTT(cloud))
        elif name == "local":
            from .whisper_engine import WhisperSTT      # faster-whisper loads lazily, only if reached
            engines.append(WhisperSTT(scfg))
        else:
            raise ValueError(f"unknown STT engine '{name}' (use cloud or local)")
    if len(engines) == 1:
        return engines[0]
    return ChainSTT(engines, cooldown_seconds=float((scfg.get("cloud") or {}).get("cooldown_seconds", 60)))
