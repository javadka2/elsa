from voice.tts.clean import clean_stream


def spoken(chunks, max_chars=0):
    return "".join(clean_stream(chunks, max_chars))


def test_source_links_and_citations_are_not_spoken():
    chunks = [
        "Here is the answer [1].\n\nSou",
        "rces:\n[1] Article title — https://example.com/article\n",
        "[2] Another source — https://example.org/page",
    ]
    result = spoken(chunks)
    assert "Here is the answer." in result
    assert "https://" not in result
    assert "Sources" not in result
    assert "[1]" not in result


def test_markdown_links_keep_their_readable_label():
    result = spoken(["Read [the article](https://example.com/story) for details."])
    assert result.strip() == "Read the article for details."
    assert "https://" not in result


def test_sources_heading_in_persian_stops_the_stream():
    result = spoken(["جواب اصلی اینجاست.\n\nمنابع:\n[1] عنوان — https://example.com"])
    assert "جواب اصلی اینجاست." in result
    assert "منابع" not in result
    assert "https://" not in result


def test_plain_www_link_is_removed():
    result = spoken(["Visit www.example.com today."])
    assert "www.example.com" not in result


def test_source_word_in_normal_sentence_is_not_a_heading():
    result = spoken(["Source code is easy to read."])
    assert result.strip() == "Source code is easy to read."


def test_code_blocks_remain_silent():
    fence = chr(96) * 3
    result = spoken(["Answer.\n" + fence + "python\nprint('secret')\n" + fence + "\nDone."])
    assert "Answer." in result and "Done." in result
    assert "print" not in result


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("TTS clean tests passed")
