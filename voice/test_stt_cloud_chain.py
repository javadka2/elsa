"""Cloud STT engine, fallback chain and factory (offline, real local HTTP server)."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np

from voice.stt.chain import ChainSTT
from voice.stt.cloud_engine import ElsaCloudSTT, STTError, clean_transcript, to_wav_bytes
from voice.stt.factory import build_stt


class Server:
    def __init__(self, status=200, payload=None):
        outer = self
        outer.requests, outer.status, outer.payload = [], status, payload or {"text": "روشن کن"}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                outer.requests.append((self.path, self.headers["Content-Type"], body[:4]))
                data = json.dumps(outer.payload, ensure_ascii=False).encode()
                self.send_response(outer.status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass
        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/stt"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()


AUDIO = np.zeros(16000, dtype=np.float32)


class CloudEngineTests(unittest.TestCase):
    def test_posts_a_real_wav_and_returns_the_text(self):
        server = Server()
        try:
            text = ElsaCloudSTT({"url": server.url, "language": "fa"}).transcribe(AUDIO)
        finally:
            server.close()
        self.assertEqual(text, "روشن کن")
        self.assertEqual(server.requests[0], ("/stt?lang=fa", "audio/wav", b"RIFF"))
        self.assertEqual(to_wav_bytes(AUDIO)[:4], b"RIFF")

    def test_errors_become_sttError_and_hallucinations_are_dropped(self):
        server = Server(status=429, payload={"error": "GroqRateLimitError"})
        try:
            with self.assertRaises(STTError):
                ElsaCloudSTT({"url": server.url}).transcribe(AUDIO)
        finally:
            server.close()
        with self.assertRaises(STTError):
            ElsaCloudSTT({"url": "http://127.0.0.1:9/stt", "timeout_seconds": 1}).transcribe(AUDIO)
        for ghost in ("Thanks for watching!", "ممنون که تماشا کردید.", "you", "", " . "):
            self.assertEqual(clean_transcript(ghost), "", ghost)
        self.assertEqual(clean_transcript("  play   some music "), "play some music")


class Fake:
    def __init__(self, name, result=None, error=None):
        self.name, self.result, self.error, self.calls = name, result, error, 0

    def transcribe(self, audio, sample_rate=16000):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


class ChainTests(unittest.TestCase):
    def test_falls_back_and_skips_the_failing_engine_during_cooldown(self):
        tick = [0.0]
        cloud, local = Fake("cloud", error=STTError("down")), Fake("local", result="hello")
        chain = ChainSTT([cloud, local], cooldown_seconds=60, clock=lambda: tick[0])
        self.assertEqual(chain.transcribe(AUDIO), "hello")
        self.assertEqual(chain.transcribe(AUDIO), "hello")
        self.assertEqual(cloud.calls, 1)                    # not retried while cooling down
        tick[0] += 61
        chain.transcribe(AUDIO)
        self.assertEqual(cloud.calls, 2)

    def test_cloud_success_never_touches_local_and_all_failing_raises(self):
        cloud, local = Fake("cloud", result="سلام"), Fake("local", result="x")
        self.assertEqual(ChainSTT([cloud, local]).transcribe(AUDIO), "سلام")
        self.assertEqual(local.calls, 0)                    # local model never even loads
        with self.assertRaises(RuntimeError):
            ChainSTT([Fake("a", error=RuntimeError("1")), Fake("b", error=RuntimeError("2"))]).transcribe(AUDIO)


class FactoryTests(unittest.TestCase):
    def test_order_and_url_come_from_config(self):
        engine = build_stt({"engine_order": ["cloud", "local"], "language": "fa", "model": "small"},
                           {"health_url": "http://127.0.0.1:9999/health"})
        self.assertIsInstance(engine, ChainSTT)
        self.assertEqual(engine.engines[0].url, "http://127.0.0.1:9999/stt")
        self.assertEqual(engine.engines[0].language, "fa")
        self.assertEqual(build_stt({"model": "small"}).name, "faster-whisper")     # old config: local only
        with self.assertRaises(ValueError):
            build_stt({"engine_order": ["magic"]})


if __name__ == "__main__":
    unittest.main()
