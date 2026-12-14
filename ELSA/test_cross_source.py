"""Offline tests for consent-gated local/web evidence comparison."""
from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from search import cross_source


def test_excerpt_selection_is_bounded_and_topic_relevant():
    assert cross_source.MAX_LOCAL_DOCUMENTS <= 3
    assert cross_source.MAX_LOCAL_EXCERPT_CHARS <= 1000
    assert cross_source.MAX_WEB_SOURCES <= 3
    assert cross_source.MAX_WEB_EXCERPT_CHARS <= 900
    text = (
        "General introduction with unrelated background information.\n\n"
        "Project Atlas is scheduled to launch in 2027 after the final review.\n\n"
        "The office kitchen will be renovated next summer."
    )
    excerpt = cross_source.select_relevant_excerpt(text, "Project Atlas launch year", 120)
    assert len(excerpt) <= 120
    assert "Project Atlas" in excerpt
    assert "office kitchen" not in excerpt


def test_prepare_and_snapshot_are_local_and_bounded():
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "private-plan.txt"
        path.write_text(
            "Project Atlas is scheduled to launch in 2027 after the final review.\n\n"
            "This unrelated paragraph discusses office furniture.",
            encoding="utf-8",
        )
        prepared = asyncio.run(cross_source.prepare_cross_source(
            [{"path": str(path), "name": path.name}],
            [{
                "id": 1,
                "title": "Project Atlas release notice",
                "url": "https://example.org/atlas",
                "read": True,
                "text": "Project Atlas is scheduled to launch in 2028 after the final review.",
            }],
            "Project Atlas launch year",
        ))
        assert len(prepared["documents"]) == 1
        assert prepared["documents"][0]["name"] == path.name
        assert len(prepared["documents"][0]["excerpt"]) <= cross_source.MAX_LOCAL_EXCERPT_CHARS
        assert len(prepared["sources"]) == 1
        assert cross_source.prepared_snapshot_is_current(prepared)
        manifest = cross_source.make_consent_manifest(prepared)
        assert "excerpt" not in manifest["documents"][0]
        assert manifest["documents"][0]["excerpt_chars"] == len(prepared["documents"][0]["excerpt"])
        assert manifest["documents"][0]["excerpt_sha256"]
        rehydrated = asyncio.run(cross_source.rehydrate_local_excerpts(manifest, "Project Atlas launch year"))
        assert rehydrated["documents"][0]["excerpt"] == prepared["documents"][0]["excerpt"]
        path.write_text("Project Atlas is now scheduled for 2029.", encoding="utf-8")
        assert not cross_source.prepared_snapshot_is_current(prepared)
        try:
            asyncio.run(cross_source.rehydrate_local_excerpts(manifest, "Project Atlas launch year"))
        except RuntimeError as error:
            assert str(error) == "local_file_changed_after_consent"
        else:
            raise AssertionError("changed local file must not be rehydrated")



def test_sensitive_local_excerpt_is_excluded_before_consent():
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "private-credentials.txt"
        path.write_text(
            "Project Atlas launch plan. API_KEY=gsk_abcdefghijklmnop1234567890",
            encoding="utf-8",
        )
        prepared = asyncio.run(cross_source.prepare_cross_source(
            [{"path": str(path), "name": path.name}],
            [{
                "id": 1,
                "title": "Project Atlas public notice",
                "url": "https://example.org/atlas",
                "read": True,
                "text": "Project Atlas launch is planned for 2028.",
            }],
            "Project Atlas launch",
        ))
        assert prepared["documents"] == []
        assert prepared["blocked_documents"] == [path.name]


def test_global_upload_opt_in_is_required_before_model_access():
    prepared = {"documents": [], "sources": []}

    async def run():
        with patch.object(cross_source, "GROQ_ALLOW_FILE_CONTENT_UPLOAD", False), \
             patch.object(cross_source, "get_llm") as get_llm:
            try:
                await cross_source.compare_cross_source("topic", prepared, language="en", approved=True)
            except PermissionError:
                pass
            else:
                raise AssertionError("file upload must remain disabled")
            get_llm.assert_not_called()

        with patch.object(cross_source, "GROQ_ALLOW_FILE_CONTENT_UPLOAD", True), \
             patch.object(cross_source, "get_llm") as get_llm:
            try:
                await cross_source.compare_cross_source("topic", prepared, language="en")
            except PermissionError as error:
                assert str(error) == "one_time_consent_required"
            else:
                raise AssertionError("one-time approval must be mandatory")
            get_llm.assert_not_called()

    asyncio.run(run())



def test_payload_limits_are_enforced_before_model_access():
    prepared = {
        "documents": [
            {"id": index, "excerpt": "x" * (cross_source.MAX_LOCAL_EXCERPT_CHARS + 1)}
            for index in range(1, cross_source.MAX_LOCAL_DOCUMENTS + 1)
        ],
        "sources": [],
    }

    async def run():
        with patch.object(cross_source, "GROQ_ALLOW_FILE_CONTENT_UPLOAD", True), \
             patch.object(cross_source, "prepared_snapshot_is_current", return_value=True), \
             patch.object(cross_source, "get_llm") as get_llm:
            try:
                await cross_source.compare_cross_source(
                    "topic", prepared, language="en", approved=True
                )
            except ValueError as error:
                assert str(error) == "cross_source_payload_exceeds_limits"
            else:
                raise AssertionError("oversized local excerpts must be rejected")
            get_llm.assert_not_called()


    asyncio.run(run())


def test_model_payload_redacts_local_names_and_paths_and_validates_quotes():
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "confidential-plan.txt"
        local_quote = "Project Atlas is scheduled to launch in 2027."
        web_quote = "Project Atlas is scheduled to launch in 2028."
        path.write_text(local_quote, encoding="utf-8")
        stat = path.stat()
        prepared = {
            "documents": [{
                "id": 1,
                "name": path.name,
                "path": str(path.resolve()),
                "size": stat.st_size,
                "mtime_ns": stat.st_mtime_ns,
                "inode": getattr(stat, "st_ino", 0),
                "excerpt": local_quote,
            }],
            "sources": [{
                "id": 1,
                "title": "Project Atlas release notice",
                "url": "https://example.org/atlas",
                "content_type": "full_page_text",
                "excerpt": web_quote,
            }],
        }
        captured = {}

        class FakeLLM:
            async def chat(self, **kwargs):
                payload = json.loads(kwargs["messages"][1]["content"])
                captured["payload"] = payload
                return json.dumps({
                    "findings": [{
                        "kind": "contradiction",
                        "subject": "Project Atlas",
                        "relation_local": "launch_year",
                        "relation_web": "launch_year",
                        "scope_local": "global_release",
                        "scope_web": "global_release",
                        "local_document_id": 1,
                        "local_quote": local_quote,
                        "local_value": "2027",
                        "web_source_id": 1,
                        "web_quote": web_quote,
                        "web_value": "2028",
                        "explanation": "The two excerpts state different launch years.",
                    }]
                })

        async def run():
            with patch.object(cross_source, "GROQ_ALLOW_FILE_CONTENT_UPLOAD", True), \
                 patch.object(cross_source, "get_llm", return_value=FakeLLM()):
                return await cross_source.compare_cross_source(
                    "Project Atlas launch year", prepared, language="en", approved=True
                )

        result = asyncio.run(run())
        payload_text = json.dumps(captured["payload"], ensure_ascii=False)
        assert path.name not in payload_text
        assert str(path.resolve()) not in payload_text
        assert "/Users/" not in payload_text
        assert captured["payload"]["local_documents"] == [{"id": 1, "excerpt": local_quote}]
        assert result["model_verification"] == "quote_validated"
        assert len(result["findings"]) == 1
        assert result["findings"][0]["kind"] == "contradiction"


def main():
    test_excerpt_selection_is_bounded_and_topic_relevant()
    test_prepare_and_snapshot_are_local_and_bounded()
    test_sensitive_local_excerpt_is_excluded_before_consent()
    test_global_upload_opt_in_is_required_before_model_access()
    test_payload_limits_are_enforced_before_model_access()
    test_model_payload_redacts_local_names_and_paths_and_validates_quotes()
    print("Cross-source verification checks passed (6/6)")


if __name__ == "__main__":
    main()
