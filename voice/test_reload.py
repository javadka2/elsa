"""Run from the ELSA-full folder:  python3 -m voice.test_reload"""
import os
import tempfile
import time
from pathlib import Path

import yaml

from voice.reload import ConfigWatcher


def test_edits_are_picked_up_once_and_broken_files_are_ignored():
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "config.yaml"
        path.write_text("tts:\n  fish:\n    voice_id: aaa\n")
        watcher = ConfigWatcher([path], lambda: yaml.safe_load(path.read_text()))
        assert watcher.check() is None                                   # nothing changed yet
        time.sleep(0.01)
        path.write_text("tts:\n  fish:\n    voice_id: bbb\n")
        os.utime(path, None)
        assert watcher.check()["tts"]["fish"]["voice_id"] == "bbb"
        assert watcher.check() is None                                   # reported only once
        time.sleep(0.01)
        path.write_text("tts: [unclosed\n  fish: {\n")
        os.utime(path, None)
        assert watcher.check() is None and watcher.last_error            # broken save keeps old settings
        time.sleep(0.01)
        path.write_text("tts:\n  fish:\n    voice_id: ccc\n")
        os.utime(path, None)
        assert watcher.check()["tts"]["fish"]["voice_id"] == "ccc"       # a fixed save is picked up


if __name__ == "__main__":
    test_edits_are_picked_up_once_and_broken_files_are_ignored()
    print("ok test_edits_are_picked_up_once_and_broken_files_are_ignored")
    print("voice reload tests passed")
