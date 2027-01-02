"""Groq Whisper transcription and the local /stt route (offline: mocked HTTP)."""
import asyncio
import io
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import bridge
from llm.groq_provider import GroqProvider, GroqRateLimitError
from llm.multi_provider import MultiProvider


def wav_bytes(seconds=1.0, rate=16000):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x01\x00" * int(seconds * rate))
    return buffer.getvalue()


async def test_provider_posts_multipart_and_returns_text():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["type"], seen["body"] = str(request.url), request.headers["content-type"], request.content
        return httpx.Response(200, json={"text": " سلام، حالت چطوره؟ ", "usage": {"type": "duration", "seconds": 3}})

    provider = GroqProvider(api_key="k", transport=httpx.MockTransport(handler))
    text = await provider.transcribe(wav_bytes(), language="fa")
    await provider.close()
    assert text == "سلام، حالت چطوره؟"
    assert seen["url"] == "https://api.groq.com/openai/v1/audio/transcriptions"
    assert seen["type"].startswith("multipart/form-data; boundary=")
    body = seen["body"]
    for needle in (b'name="model"', b"whisper-large-v3-turbo", b'name="language"', b"\r\n\r\nfa\r\n",
                   b'filename="speech.wav"', b"RIFF"):
        assert needle in body, needle


async def test_provider_maps_limits_and_multi_provider_delegates():
    def limited(request):
        return httpx.Response(429, json={"error": {"message": "audio seconds per hour limit", "code": "rate_limit_exceeded"}},
                              headers={"retry-after": "30"})

    provider = GroqProvider(api_key="k", transport=httpx.MockTransport(limited))
    try:
        await provider.transcribe(wav_bytes())
        raise AssertionError("must raise")
    except GroqRateLimitError:
        pass
    await provider.close()

    class Backend:
        async def transcribe(self, audio, **kw):
            return f"delegated:{kw.get('language')}"
    multi = MultiProvider({}, backends={"groq": Backend()})
    assert await multi.transcribe(b"x", language="en") == "delegated:en"


class FakeElsa:
    def __init__(self, behaviour):
        self.llm = type("L", (), {"transcribe": staticmethod(behaviour)})()


async def client_for(elsa):
    app = web.Application(client_max_size=bridge.STT_MAX_BYTES + 4096)

    async def stt(request):
        return await bridge.handle_stt(elsa, request)
    app.router.add_post("/stt", stt)
    client = TestClient(TestServer(app))
    await client.start_server()
    return client


async def test_route_contract():
    calls = []

    async def ok(audio, language=None):
        calls.append(language)
        return "روشن کن"
    client = await client_for(FakeElsa(ok))
    try:
        reply = await client.post("/stt?lang=fa", data=wav_bytes())
        assert reply.status == 200 and (await reply.json()) == {"text": "روشن کن", "engine": "groq-whisper"}
        assert calls == ["fa"]
        assert (await client.post("/stt", data=wav_bytes(), headers={"Origin": "https://evil.example"})).status == 403
        assert (await client.post("/stt", data=b"not audio at all, just text" * 5)).status == 400
        assert (await client.post("/stt?lang=../x", data=wav_bytes())).status == 400
        assert (await client.post("/stt", data=wav_bytes(seconds=140))).status == 413
    finally:
        await client.close()


async def test_route_error_mapping_and_missing_support():
    async def limited(audio, language=None):
        raise GroqRateLimitError("audio limit")

    async def broken(audio, language=None):
        raise RuntimeError("boom")
    for behaviour, status in ((limited, 429), (broken, 502)):
        client = await client_for(FakeElsa(behaviour))
        try:
            assert (await client.post("/stt", data=wav_bytes())).status == status
        finally:
            await client.close()
    client = await client_for(type("E", (), {"llm": object()})())
    try:
        assert (await client.post("/stt", data=wav_bytes())).status == 501
    finally:
        await client.close()


async def test_hud_microphone_over_the_websocket():
    """Real run_bridge server: the HUD sends base64 WAV and gets its own stt_result back."""
    import base64
    import socket
    from unittest.mock import MagicMock
    import aiohttp

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    bridge.PORT = port

    async def transcribe(audio, language=None):
        if language == "xx":
            raise GroqRateLimitError("audio limit")
        return f"سلام {len(audio)} {language}"

    async def no_history(limit=12):
        return []
    bridge.get_recent_messages_timed = no_history
    elsa = MagicMock()
    elsa.llm = MagicMock()
    elsa.llm.transcribe = transcribe
    elsa.emotion_snapshot.return_value = None
    elsa.last_language = "en"              # hello() serialises this
    stop = asyncio.Event()
    server = asyncio.create_task(bridge.run_bridge(elsa, stop_event=stop))
    await asyncio.sleep(0.6)
    async def next_result(ws):
        while True:                                  # stats and other broadcasts arrive in between
            message = await asyncio.wait_for(ws.receive_json(), 5)
            if message.get("type") == "stt_result":
                return message

    try:
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(f"http://127.0.0.1:{port}/ws") as ws:
                await ws.receive_json()                                     # hello
                audio = base64.b64encode(wav_bytes()).decode()
                await ws.send_json({"type": "stt", "id": "a1", "audio": audio, "lang": "fa"})
                reply = await next_result(ws)
                assert reply["type"] == "stt_result" and reply["id"] == "a1" and reply["ok"] is True, reply
                assert reply["text"].startswith("سلام 32044") and reply["text"].endswith("fa")
                await ws.send_json({"type": "stt", "id": "a2", "audio": "***not base64***"})
                bad = await next_result(ws)
                assert bad["ok"] is False and bad["status"] == 400 and bad["id"] == "a2", bad
                await ws.send_json({"type": "stt", "id": "a3", "audio": audio, "lang": "xx"})
                limited = await next_result(ws)
                assert limited["ok"] is False and limited["status"] == 429, limited
    finally:
        stop.set()
        await asyncio.wait_for(server, 5)


async def main():
    for test in (test_provider_posts_multipart_and_returns_text, test_provider_maps_limits_and_multi_provider_delegates,
                 test_route_contract, test_route_error_mapping_and_missing_support,
                 test_hud_microphone_over_the_websocket):
        await test()
        print("ok", test.__name__)
    print("Cloud STT route checks passed.")


if __name__ == "__main__":
    asyncio.run(main())
