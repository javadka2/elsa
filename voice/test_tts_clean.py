"""Offline regression checks for speech-safe cleanup."""
from voice.tts.clean import clean_stream


def spoken(chunks, max_chars=0):
    return "".join(clean_stream(chunks, max_chars)).strip()


def test_urls_and_source_bibliography_are_not_spoken_across_chunks():
    text = spoken([
        "The latest game update is available [1].\n\nSou",
        "rces:\n[1] Steam — https://store.steampowered.com/news/",
    ])
    assert text == "The latest game update is available"


def test_markdown_links_keep_their_label_but_drop_the_url():
    text = spoken(["Read [the official release notes](https://example.com/release) [1]."])
    assert text == "Read the official release notes"


def test_raw_urls_and_citations_are_removed():
    text = spoken(["Visit https://example.com/page for details [1, 2]."])
    assert text == "Visit for details"


def test_slashes_dashes_punctuation_and_emojis_are_not_spoken():
    text = spoken(["Robert-Downey/Jr. is back — Avengers: Doomsday! 😀🔥"])
    assert text == "Robert Downey Jr is back Avengers Doomsday"


def test_sources_without_colon_and_numbered_source_lines_are_not_spoken():
    text = spoken(["Answer is ready.\n\nSources\n1. IMDb — https://imdb.com/title/tt1234567"])
    assert text == "Answer is ready"


def test_fenced_code_is_skipped_and_normal_text_remains():
    fence = chr(96) * 3
    text = spoken(["The answer is ready. " + fence + "python\nprint('secret')\n" + fence + " Done."])
    assert text == "The answer is ready Done"


def test_length_limit_stops_after_a_complete_sentence():
    text = spoken(["First sentence. Second sentence. Third sentence."], max_chars=14)
    assert text == "First sentence"


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("TTS cleanup tests passed")
