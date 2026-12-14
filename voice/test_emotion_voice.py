"""Tests for emotion-to-voice transport and TTS adapter behaviour."""
import json
import os
import sys
import types
import unittest
from unittest.mock import patch

from emotion.voice import LiveVoiceExpression
from voice.bridge.listener import ChatSpeaker
from voice.bridge.elsa_client import Reply
from voice.tts.manager import TTSManager
from voice.tts.fish import FishTTS
from voice.tts.local_say import SayTTS
from voice.tts.pronounce import pronounce_stream


class FakeEngine:
    name = "fake"

    def __init__(self):
        self.text = ""
        self.expression = None

    def speak(self, chunks, *, expression=None):
        self.text = "".join(chunks)
        self.expression = expression

    def stop(self):
        pass


class FakeSocket:
    def __init__(self, frames):
        self.frames = list(frames)

    def recv(self):
        if self.frames:
            return self.frames.pop(0)
        raise TimeoutError("no more frames")

    def settimeout(self, timeout):
        pass


class FakePlayer:
    instances = []

    def __init__(self, sample_rate, device):
        self.sample_rate = sample_rate
        self.device = device
        self.stopped = False
        self.started = False
        self.audio = []
        self.__class__.instances.append(self)

    def start(self):
        self.started = True

    def write(self, audio):
        self.audio.append(audio)

    def close(self):
        pass

    def stop(self):
        self.stopped = True


class FakeTTS:
    def __init__(self):
        self.kwargs = None
        self.text = None

    def stream_websocket(self, chunks, **kwargs):
        self.text = list(chunks)
        self.kwargs = kwargs
        return [b"\x00\x00"]


class FakeFishAudio:
    instances = []

    def __init__(self, api_key):
        self.api_key = api_key
        self.tts = FakeTTS()
        self.closed = False
        self.__class__.instances.append(self)

    def close(self):
        self.closed = True


class EmotionVoiceIntegrationTests(unittest.TestCase):
    def setUp(self):
        FakePlayer.instances.clear()
        FakeFishAudio.instances.clear()

    def test_chat_speaker_attaches_correlated_emotion_to_stream(self):
        speaker = ChatSpeaker(
            "ws://localhost", lambda chunks, expression=None: None,
            lambda: None, {},
        )
        profile = {
            "tone": "reserved",
            "relational_mode": "sulking",
            "direction": "slightly hurt and reserved",
            "speed": 0.97,
        }
        speaker.handle({"type": "emotion", "id": "turn-1", "voice_expression": profile})
        speaker.handle({"type": "chunk", "id": "turn-1", "text": "Hello."})
        stream = speaker._sessions["turn-1"]
        self.assertEqual(stream.voice_expression.to_dict(), profile)
        speaker.handle({"type": "done", "id": "turn-1", "text": "Hello."})
        self.assertTrue(stream.closed)
        self.assertEqual(stream.voice_expression.to_dict(), profile)

    def test_late_emotion_event_updates_a_reply_that_is_still_speaking(self):
        speaker = ChatSpeaker(
            "ws://localhost", lambda chunks, expression=None: None,
            lambda: None, {},
        )
        updated = {"tone": "gentle", "relational_mode": "open", "direction": "soft and gentle", "speed": 0.97}
        speaker.handle({"type": "chunk", "id": "turn-2", "text": "First sentence. "})
        stream = speaker._sessions["turn-2"]
        speaker.handle({"type": "done", "id": "turn-2", "text": "First sentence. "})
        speaker._current = stream
        speaker.handle({"type": "emotion", "id": "turn-2", "voice_expression": updated})
        self.assertEqual(stream.voice_expression.to_dict(), updated)

    def test_pending_emotion_is_cleared_by_an_unchanged_appraisal(self):
        speaker = ChatSpeaker(
            "ws://localhost", lambda chunks, expression=None: None,
            lambda: None, {},
        )
        speaker.handle({"type": "chunk", "id": "turn-pending", "text": "First sentence. "})
        stream = speaker._sessions["turn-pending"]
        unchanged = stream.voice_expression.to_dict()
        speaker.handle({"type": "emotion_pending", "id": "turn-pending", "pending": True})
        speaker.handle({
            "type": "done",
            "id": "turn-pending",
            "text": "First sentence. ",
            "voice_expression": unchanged,
        })
        speaker._current = stream
        self.assertTrue(stream.voice_expression.is_pending())
        speaker.handle({
            "type": "emotion",
            "id": "turn-pending",
            "voice_expression": unchanged,
        })
        self.assertFalse(stream.voice_expression.is_pending())

    def test_own_voice_turn_updates_default_without_leaking_turn_state(self):
        speaker = ChatSpeaker(
            "ws://localhost", lambda chunks, expression=None: None,
            lambda: None, {},
        )
        profile = {"tone": "gentle", "relational_mode": "open", "direction": "soft and caring", "speed": 0.98}
        speaker.handle({"type": "emotion", "id": "voice-42", "voice_expression": profile})
        self.assertEqual(speaker._default_expression.to_dict(), profile)
        self.assertNotIn("voice-42", speaker._expressions)

    def test_hello_seeds_expression_for_announcements(self):
        speaker = ChatSpeaker(
            "ws://localhost", lambda chunks, expression=None: None,
            lambda: None, {},
        )
        profile = {"tone": "warm", "relational_mode": "affectionate", "direction": "warm", "speed": 1.02}
        speaker.handle({"type": "hello", "voice_expression": profile, "emotion": None})
        speaker.handle({"type": "notice", "text": "Good morning"})
        queued = speaker._jobs.get_nowait()
        self.assertEqual(queued.voice_expression.to_dict(), profile)

    def test_voice_reply_captures_expression_before_streaming_text(self):
        profile = {
            "tone": "reserved",
            "relational_mode": "sulking",
            "direction": "slightly hurt and reserved",
            "speed": 0.97,
        }
        frames = [
            {"type": "emotion", "id": "voice-turn", "voice_expression": profile},
            {"type": "chunk", "id": "voice-turn", "text": "I am here."},
            {"type": "done", "id": "voice-turn", "text": "I am here.", "voice_expression": profile},
        ]
        socket_module = types.ModuleType("websocket")
        socket_module.WebSocketTimeoutException = type("WebSocketTimeoutException", (Exception,), {})
        reply = Reply(FakeSocket([json.dumps(frame) for frame in frames]), "voice-turn")
        with patch.dict(sys.modules, {"websocket": socket_module}):
            self.assertEqual(list(reply.chunks()), ["I am here."])
        self.assertEqual(reply.voice_expression.to_dict(), profile)

    def test_voice_reply_accepts_late_emotion_update_after_done(self):
        initial = {"tone": "balanced", "direction": "natural", "speed": 1.0}
        updated = {"tone": "reserved", "relational_mode": "open", "direction": "slightly hurt and reserved", "speed": 0.97}
        frames = [
            {"type": "hello", "voice_expression": initial},
            {"type": "chunk", "id": "voice-late", "text": "I am here. "},
            {"type": "done", "id": "voice-late", "text": "I am here. "},
            {"type": "emotion", "id": "voice-late", "voice_expression": updated},
        ]
        socket_module = types.ModuleType("websocket")
        socket_module.WebSocketTimeoutException = type("WebSocketTimeoutException", (Exception,), {})
        reply = Reply(FakeSocket([json.dumps(frame) for frame in frames]), "voice-late")
        with patch.dict(sys.modules, {"websocket": socket_module}):
            self.assertEqual(list(reply.chunks()), ["I am here. "])
        self.assertEqual(reply.voice_expression.to_dict(), updated)

    def test_tts_manager_passes_turn_expression_without_losing_first_chunk(self):
        engine = FakeEngine()
        manager = TTSManager({"engine_order": ["fake"]}, {})
        manager._build = lambda name: engine
        profile = {"tone": "upbeat", "direction": "bright and lively", "speed": 1.04}
        used = manager.speak(["Hello, ", "world."], expression=profile)
        self.assertEqual(used, "fake")
        self.assertEqual(engine.text, "Hello, world.")
        self.assertEqual(engine.expression, profile)

    def test_pronunciation_repair_keeps_live_sentence_boundaries(self):
        chunks = pronounce_stream(
            ["Javad, first sentence ", "second sentence "],
            {"Javad": "Javadka"},
            preserve_chunks=True,
        )
        self.assertEqual(list(chunks), ["Javadka, first sentence ", "second sentence "])

    def test_tts_manager_preserves_the_shared_live_expression_object(self):
        engine = FakeEngine()
        manager = TTSManager({"engine_order": ["fake"]}, {})
        manager._build = lambda name: engine
        live = LiveVoiceExpression({"tone": "upbeat", "direction": "bright", "speed": 1.04})
        manager.speak(["Hello, ", "world."], expression=live)
        self.assertIs(engine.expression, live)

    def test_local_say_uses_updated_speed_for_the_next_sentence(self):
        live = LiveVoiceExpression({"tone": "balanced", "direction": "natural", "speed": 1.0})
        tts = SayTTS({"say_rate": 175, "say_voice_en": "Samantha"})
        spoken = []
        tts._say = lambda sentence, rate: spoken.append((sentence, rate))

        def chunks():
            yield "First sentence "
            live.update({"tone": "gentle", "direction": "soft", "speed": 0.95})
            yield "Second sentence "

        tts.speak(chunks(), expression=live)
        self.assertEqual(spoken, [("First sentence", 175), ("Second sentence", 166)])

    def test_fish_audio_selects_free_s3_pro_and_persian_language_for_persian_text(self):
        fake_sdk = types.ModuleType("fishaudio")
        fake_sdk.FishAudio = FakeFishAudio
        fake_player_module = types.ModuleType("voice.audio.player")
        fake_player_module.PCMPlayer = FakePlayer
        with patch.dict(os.environ, {"FISH_API_KEY": "test-key"}):
            with patch.dict(sys.modules, {
                "fishaudio": fake_sdk,
                "voice.audio.player": fake_player_module,
            }):
                tts = FishTTS(
                    {
                        "voice_id": "shared-voice-id",
                        "model": "s2.1-pro",
                        "model_fa": "s3-pro-free",
                        "language_fa": "fa",
                    },
                    {"output_device": None},
                )
                tts.speak(["سلام، حالت چطوره؟"])

        client = FakeFishAudio.instances[-1]
        self.assertEqual(client.tts.kwargs["reference_id"], "shared-voice-id")
        self.assertEqual(client.tts.kwargs["model"], "s3-pro-free")
        self.assertEqual(client.tts.kwargs["language"], "fa")
        self.assertNotIn("latency", client.tts.kwargs)
        self.assertIn("سلام", client.tts.text[0])

    def test_fish_audio_keeps_existing_english_model_and_auto_language(self):
        fake_sdk = types.ModuleType("fishaudio")
        fake_sdk.FishAudio = FakeFishAudio
        fake_player_module = types.ModuleType("voice.audio.player")
        fake_player_module.PCMPlayer = FakePlayer
        with patch.dict(os.environ, {"FISH_API_KEY": "test-key"}):
            with patch.dict(sys.modules, {
                "fishaudio": fake_sdk,
                "voice.audio.player": fake_player_module,
            }):
                tts = FishTTS(
                    {
                        "voice_id": "shared-voice-id",
                        "model": "s2.1-pro",
                        "model_fa": "s3-pro-free",
                        "language_fa": "fa",
                    },
                    {"output_device": None},
                )
                tts.speak(["Hello, how are you?"])

        client = FakeFishAudio.instances[-1]
        self.assertEqual(client.tts.kwargs["reference_id"], "shared-voice-id")
        self.assertEqual(client.tts.kwargs["model"], "s2.1-pro")
        self.assertNotIn("language", client.tts.kwargs)

    def test_fish_audio_applies_live_direction_to_the_next_sentence(self):
        fake_sdk = types.ModuleType("fishaudio")
        fake_sdk.FishAudio = FakeFishAudio
        fake_player_module = types.ModuleType("voice.audio.player")
        fake_player_module.PCMPlayer = FakePlayer
        live = LiveVoiceExpression({"tone": "upbeat", "direction": "bright and upbeat", "speed": 1.02})

        def chunks():
            yield "The first sentence. "
            live.update({"tone": "gentle", "direction": "soft and gentle", "speed": 0.98})
            yield "The next sentence. "

        with patch.dict(os.environ, {"FISH_API_KEY": "test-key"}):
            with patch.dict(sys.modules, {
                "fishaudio": fake_sdk,
                "voice.audio.player": fake_player_module,
            }):
                tts = FishTTS(
                    {"voice_id": "shared-voice-id", "model": "s2.1-pro"},
                    {"output_device": None},
                )
                tts.speak(chunks(), expression=live)

        client = FakeFishAudio.instances[-1]
        self.assertEqual(client.tts.text, [
            "[bright and upbeat] The first sentence. ",
            "[soft and gentle, with slightly slower pacing] The next sentence. ",
        ])

    def test_fish_audio_applies_live_direction_to_persian_free_stream(self):
        fake_sdk = types.ModuleType("fishaudio")
        fake_sdk.FishAudio = FakeFishAudio
        fake_player_module = types.ModuleType("voice.audio.player")
        fake_player_module.PCMPlayer = FakePlayer
        live = LiveVoiceExpression({"tone": "upbeat", "direction": "warm and lively", "speed": 1.02})

        def chunks():
            yield "سلام، خیلی خوشحالم. "
            live.update({"tone": "gentle", "direction": "soft and caring", "speed": 0.98})
            yield "آروم با هم صحبت کنیم. "

        with patch.dict(os.environ, {"FISH_API_KEY": "test-key"}):
            with patch.dict(sys.modules, {
                "fishaudio": fake_sdk,
                "voice.audio.player": fake_player_module,
            }):
                tts = FishTTS(
                    {
                        "voice_id": "shared-voice-id",
                        "model": "s2.1-pro",
                        "model_fa": "s3-pro-free",
                        "language_fa": "fa",
                    },
                    {"output_device": None},
                )
                tts.speak(chunks(), expression=live)

        client = FakeFishAudio.instances[-1]
        self.assertEqual(client.tts.kwargs["model"], "s3-pro-free")
        self.assertEqual(client.tts.kwargs["language"], "fa")
        self.assertEqual(client.tts.text, [
            "[warm and lively] سلام، خیلی خوشحالم. ",
            "[soft and caring, with slightly slower pacing] آروم با هم صحبت کنیم. ",
        ])

    def test_fish_audio_receives_private_direction_tag_and_speed(self):
        FakePlayer.instances.clear()
        FakeFishAudio.instances.clear()
        fake_sdk = types.ModuleType("fishaudio")
        fake_sdk.FishAudio = FakeFishAudio
        fake_player_module = types.ModuleType("voice.audio.player")
        fake_player_module.PCMPlayer = FakePlayer
        profile = {
            "tone": "reserved",
            "relational_mode": "sulking",
            "direction": "slightly hurt and reserved, never hostile",
            "speed": 0.97,
        }
        with patch.dict(os.environ, {"FISH_API_KEY": "test-key"}):
            with patch.dict(sys.modules, {
                "fishaudio": fake_sdk,
                "voice.audio.player": fake_player_module,
            }):
                tts = FishTTS(
                    {"voice_id": "existing-voice-id", "model": "s2.1-pro"},
                    {"output_device": None},
                )
                tts.speak(["I am still a little upset."], expression=profile)

        client = FakeFishAudio.instances[-1]
        self.assertEqual(client.tts.text, ["[slightly hurt and reserved, never hostile] I am still a little upset."])
        self.assertEqual(client.tts.kwargs["reference_id"], "existing-voice-id")
        self.assertEqual(client.tts.kwargs["model"], "s2.1-pro")
        self.assertEqual(client.tts.kwargs["speed"], 0.97)
        self.assertTrue(client.closed)
        self.assertEqual(FakePlayer.instances[-1].audio, [b"\x00\x00"])


if __name__ == "__main__":
    unittest.main()
