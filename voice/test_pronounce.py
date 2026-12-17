"""Run from the ELSA-full folder:  python3 -m voice.test_pronounce"""
from voice.tts.manager import TTSManager
from voice.tts.base import TTSEngine
from voice.tts.pronounce import pronounce_stream


def run(chunks, mapping):
    return "".join(pronounce_stream(chunks, mapping))


def test_whole_words_case_insensitive_and_across_chunks():
    m = {"Javad": "Jahvahd"}
    assert run(["Hey Javad, hi"], m) == "Hey Jahvahd, hi"
    assert run(["Hey Jav", "ad, how are you? Javadi and javad."], m) == "Hey Jahvahd, how are you? Javadi and Jahvahd."
    assert run(["Ja", "va", "d"], m) == "Jahvahd"                       # name arrives one piece at a time
    assert run(["سلام جواد جان"], {"جواد": "جَواد"}) == "سلام جَواد جان"
    assert run(["no names here"], {}) == "no names here"
    assert run(["x"], None) == "x"


def test_manager_applies_it_to_every_engine():
    spoken = []

    class Engine(TTSEngine):
        name = "fake"

        def speak(self, chunks, *, expression=None):   # TTSEngine contract
            spoken.append("".join(chunks))

    manager = TTSManager({"engine_order": ["fake"], "pronunciations": {"Javad": "Jahvahd"}}, {})
    manager._online = lambda: True
    manager._build = lambda name: Engine()
    manager.speak(iter(["Hey Jav", "ad!"]))
    assert spoken == ["Hey Jahvahd!"], spoken


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("pronunciation tests passed")
