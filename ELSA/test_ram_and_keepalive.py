"""RAM report grouping and short Ollama keep_alive for embeddings (offline)."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ram_report
from search import semantic

GB = 1024 ** 3


def test_report_groups_processes_and_ranks_them():
    groups = ram_report.summarize([
        ("ollama", "/Applications/Ollama.app/ollama serve", int(1.8 * GB)),
        ("ollama", "ollama runner", int(1.2 * GB)),
        ("Electron", "/ELSA-full/ui/node_modules/electron/Electron", int(0.6 * GB)),
        ("python", "/ELSA-full/ELSA/.venv/bin/python /ELSA-full/ELSA/main.py", int(0.4 * GB)),
        ("python", "python -m voice.server", int(0.9 * GB)),
        ("xray", ".tools/xray/xray run", int(0.05 * GB)),
        ("Slack", "Slack", int(0.7 * GB)),
        ("bash", "vim ollama_low_memory.sh", int(0.01 * GB)),
    ])
    assert groups["Ollama (local embeddings)"]["count"] == 2
    assert round(groups["Ollama (local embeddings)"]["bytes"] / GB, 1) == 3.0
    for label in ("HUD (Electron)", "ELSA engine (python)", "Voice service (python)", "VPN (xray)", "Other"):
        assert label in groups, label
    assert groups["Other"]["top"][0][0] == "Slack" and groups["Other"]["count"] == 2   # an editor is not Ollama


def test_embedding_requests_ask_ollama_to_unload_soon():
    sent = []

    class Client:
        async def post(self, url, json):
            sent.append((url, json))
            class R:
                def raise_for_status(self): pass
                def json(self): return {"embeddings": [[0.1, 0.2]]}
            return R()
        async def aclose(self): pass

    embedder = semantic.OllamaEmbedder("bge-m3")
    embedder.client = Client()
    asyncio.run(embedder.embed(["سلام"]))
    assert sent[0][1]["keep_alive"] == semantic.EMBED_KEEP_ALIVE == "60s", sent


if __name__ == "__main__":
    test_report_groups_processes_and_ranks_them()
    test_embedding_requests_ask_ollama_to_unload_soon()
    print("RAM report and embedding keep_alive checks passed.")
