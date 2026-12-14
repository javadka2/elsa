"""Identity regression checks for the ELSA -> Alexa rename; old sleep aliases remain supported."""
import sqlite3
import tempfile
from pathlib import Path

from conversation.prompts import ELSA_PERSONALITY_PROMPT
from lifecycle import is_sleep_command
from database.identity_migration import preserve_legacy_database


assert "تو ALEXA هستی" in ELSA_PERSONALITY_PROMPT
assert "نام فارسی تو «الکسا» است" in ELSA_PERSONALITY_PROMPT
prompt_source = (Path(__file__).parent / "conversation" / "prompts.py").read_text(encoding="utf-8")
assert "__ALEXA_CODE_BLOCK_N__" in prompt_source
engine_source = (Path(__file__).parent / "conversation" / "engine.py").read_text(encoding="utf-8")
assert "__ALEXA_CODE_BLOCK_{index}__" in engine_source
assert is_sleep_command("الکسا خاموش شو")
assert is_sleep_command("السا خاموش شو")
assert is_sleep_command("السا برو بخواب")
assert is_sleep_command("Alexa shut down")
assert is_sleep_command("ELSA shut down")
assert is_sleep_command("ELSA go to sleep")

# Verify migration copies data and leaves the old database intact.
with tempfile.TemporaryDirectory() as temp:
    folder = Path(temp)
    old_db = folder / "edith.db"
    new_db = folder / "elsa.db"
    with sqlite3.connect(old_db) as connection:
        connection.execute("CREATE TABLE sample (value TEXT)")
        connection.execute("INSERT INTO sample VALUES ('preserve-me')")

    copied_from = preserve_legacy_database(new_db, (old_db,))
    with sqlite3.connect(new_db) as connection:
        copied = connection.execute("SELECT value FROM sample").fetchone()[0]
    with sqlite3.connect(old_db) as connection:
        original = connection.execute("SELECT value FROM sample").fetchone()[0]
    assert copied_from == old_db and copied == original == "preserve-me"

def main():
    print("Alexa identity tests passed ✅")


if __name__ == "__main__":
    main()
