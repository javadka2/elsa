"""Natural-language file questions: name filters must be real names."""
from __future__ import annotations

from datetime import datetime

from search.nlquery import _name_filter, parse_file_question

NOW = datetime(2026, 11, 10, 12, 0).astimezone()


def test_trailing_punctuation_is_not_part_of_the_name():
    assert _name_filter("do I have any spreadsheets named budget?") == "budget"
    assert _name_filter("pdf files containing invoice.") == "invoice"
    parsed = parse_file_question("do I have any spreadsheets named budget?", NOW)
    assert parsed and parsed.query.name_contains == "budget"


def test_asking_for_the_names_of_files_is_not_a_name_filter():
    for question in ("اسم فایل‌های دسکتاپ رو بگو", "اسم عکس‌های دانلودها چیه؟", "tell me the name of my files"):
        assert _name_filter(question) == "", question
    parsed = parse_file_question("اسم عکس‌های دانلودها چیه؟", NOW)
    assert parsed is None or parsed.query.name_contains == ""


def test_real_name_filters_still_work():
    assert _name_filter('find files named "tax 2024"') == "tax 2024"
    assert _name_filter("فایل‌هایی که اسمشون report هست") == "report"
    assert _name_filter("فایل‌هایی به اسم گزارش_فروش") == "گزارش_فروش"


def test_a_bare_type_word_in_an_ordinary_sentence_is_not_a_file_question():
    for question in (
        "you said The Groq service returned an error. Please try again shortly. what is the source of the problem",
        "what is the source of the problem",
        "what is the code for this error",
        "which script should I run",
        "what is a python script",
        "where is the deployment guide for my project?",
    ):
        assert parse_file_question(question, NOW) is None, question


def test_real_file_questions_are_still_parsed_directly():
    for question in (
        "show me my python scripts",
        "how many code files do I have",
        "list the source files in downloads",
        "how many photos do I have on my desktop?",
        "what are the 5 biggest videos this month",
        "show me pdf files I downloaded yesterday",
        "چندتا عکس روی دسکتاپم دارم؟",
        "بزرگ‌ترین ویدیوهام کدومان؟",
        "فایل‌های پی دی اف که دیروز دانلود کردم رو نشون بده",
        "any PDFs on my desktop?",
        "which documents did I edit in the last 3 days?",
    ):
        assert parse_file_question(question, NOW) is not None, question


def test_ordinary_words_do_not_turn_a_sentence_into_a_file_search():
    # "word" is also a document type and "whole" also means "the whole computer".
    for sentence in (
        "cause i want you to have a wake word , when i call you then you wake up and whole elsa and ui will appear",
        "do you have a wake word?",
        "the whole idea is a better word processor",
        "I want an entire redesign of the ui",
    ):
        assert parse_file_question(sentence, NOW) is None, sentence
    for sentence in (
        "how many word documents do I have on my laptop",
        "show me my word files",
        "چندتا عکس تو کل لپ‌تاپم دارم؟",
    ):
        assert parse_file_question(sentence, NOW) is not None, sentence


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"NL file-question fixes passed ({len(tests)}/{len(tests)})")
