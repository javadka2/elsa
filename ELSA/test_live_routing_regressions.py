"""Stage 2.8.3 safety regressions for real user failures.

Offline on any platform: simulates file tree and System Events; never calls
network, Xray, real macOS apps, user folders, Groq, or a persistent database.
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import types
from pathlib import Path
from unittest.mock import patch


async def _empty(*args, **kwargs):
    return []


async def _noop(*args, **kwargs):
    return None


# Mock database-backed services before importing the conversation engine.
mem = types.ModuleType('memory.service')
for name in ('get_memory_records', 'get_memory_embeddings', 'get_recent_messages',
             'get_recent_messages_timed', 'get_memories', 'search_messages'):
    setattr(mem, name, _empty)
for name in ('save_memory_embeddings', 'save_message', 'save_memory', 'delete_message'):
    setattr(mem, name, _noop)
sys.modules['memory.service'] = mem
reminders = types.ModuleType('reminders.service')
for name in ('create_recurring', 'delete_recurring', 'list_recurring', 'upcoming_today',
             'get_due_recurring', 'get_due_reminders', 'mark_recurring_fired',
             'mark_reminder_done', 'create_reminder'):
    setattr(reminders, name, _empty)
sys.modules['reminders.service'] = reminders

from conversation.router import Router
from conversation.engine import ConversationEngine
from search.service import list_directory, count_directory_items
from tools.mac.apps import app_action
from tools.file_query_tools import analyze_project
from tools.registry import execute_tool


class FailLLM:
    async def chat(self, **kwargs):
        raise AssertionError('Unexpected router LLM call')


def route(text: str, activity=None):
    return asyncio.run(Router(FailLLM()).route(text, [{'role': 'user', 'content': text}], activity or []))


def test_running_apps_list_and_status():
    variants = (
        'چه برنامه‌هایی الان روی مک من باز هستند؟',
        'چه برنامه هایی الان رو سیستم من باز هستن؟',
        'چه اپ هایی بازن؟',
        'what apps are running?',
        'list running apps',
    )
    for text in variants:
        action = route(text)
        assert action['tool'] == 'app_action', (text, action)
        assert action['arguments']['action'] == 'list', (text, action)
    for text, expected in (
        ('الان روی سیستم من برنامه iina باز هست؟', 'iina'),
        ('برنامه iina باز هست؟', 'iina'),
        ('Is Safari running?', 'safari'),
    ):
        action = route(text)
        assert action['tool'] == 'app_action' and action['arguments']['action'] == 'status', (text, action)
        assert action['arguments']['app_name'] == expected, (text, action)
    # app_action reads a structured live snapshot now (see test_app_runtime.py).
    snapshot = [
        {'name': 'IINA', 'bundle_id': 'com.colliderli.iina', 'frontmost': False,
         'visible': True, 'background_only': False},
        {'name': 'Finder', 'bundle_id': 'com.apple.finder', 'frontmost': True,
         'visible': True, 'background_only': False},
        {'name': 'Safari', 'bundle_id': 'com.apple.Safari', 'frontmost': False,
         'visible': True, 'background_only': False},
    ]
    catalog = [
        {'name': 'IINA', 'file_name': 'IINA.app', 'bundle_id': 'com.colliderli.iina'},
        {'name': 'Photoshop', 'file_name': 'Photoshop.app', 'bundle_id': 'com.adobe.Photoshop'},
    ]
    import tools.mac.apps as mac_apps
    with patch.object(mac_apps, 'running_processes', return_value=snapshot), \
         patch.object(mac_apps.app_catalog, 'load_catalog', return_value=catalog):
        assert 'IINA' in str(app_action('list'))
        assert 'آره' in str(app_action('status', 'iina'))
        assert 'نه' in str(app_action('status', 'Photoshop'))
        assert "isn't running" in str(app_action('status', 'Photoshop', language='en'))
    class OrdinaryChatLLM:
        async def chat(self, **kwargs):
            return '{"type":"message","intent":"conversation","confidence":0.99}'
    text = 'چه برنامه هایی نصب کنم؟'
    ordinary = asyncio.run(Router(OrdinaryChatLLM()).route(
        text, [{'role': 'user', 'content': text}], []))
    assert ordinary['type'] == 'message'


def test_project_routes_to_exact_nested_directory():
    requests = (
        'پوشه Desktop/python/bookstoreV2_api رو تحلیل کن و بگو پروژه چه کاری انجام می‌ده.',
        'توی دسکتاپ ، تو پوشه python و اونجا پوشه پروژه bookstoreV2_api ، این پوشه پروژه رو چک کن و تحلیلش کن',
        'Analyze project ~/Desktop/python/bookstoreV2_api',
    )
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        target = home / 'Desktop' / 'python' / 'bookstoreV2_api'
        target.mkdir(parents=True)
        (target / 'requirements.txt').write_text('fastapi\nuvicorn\n')
        (target / 'main.py').write_text('from fastapi import FastAPI\napp = FastAPI()\n')
        for text in requests:
            class SemanticProjectLLM:
                async def chat(self, **kwargs):
                    return json.dumps({
                        'type': 'tool', 'intent': 'execute', 'confidence': 0.98,
                        'tool': 'analyze_project',
                        'arguments': {'path': 'Desktop/python/bookstoreV2_api'},
                    }, ensure_ascii=False)
            with patch.object(Path, 'home', return_value=home):
                action = asyncio.run(Router(SemanticProjectLLM()).route(
                    text, [{'role': 'user', 'content': text}], tool_activity=[]
                ))
            assert action.get('tool') == 'analyze_project', (text, action)
            assert action['arguments']['path'] == str(target.resolve()), (text, action)

        import search.common as common
        with patch.object(common, 'HOME', home):
            response = asyncio.run(execute_tool(
                'analyze_project', {'path': 'Desktop/python/bookstoreV2_api'},
                'fa', structured=True,
            ))
            assert response.ok, response
            assert 'FastAPI' in response.text and 'main.py' in response.text, response.text
            missing = asyncio.run(analyze_project('Desktop/python/not_there'))
            assert not missing.ok, missing
            assert 'پوشه' in missing.text


def test_directory_followup_general_types_and_no_home_fallback():
    class SemanticResponseLLM:
        def __init__(self, response):
            self.response = response
            self.calls = []
        async def chat(self, **kwargs):
            self.calls.append(kwargs)
            return json.dumps(self.response, ensure_ascii=False)

    with tempfile.TemporaryDirectory() as tmp:
        parent = Path(tmp).resolve()
        (parent / 'x').mkdir()
        (parent / 'y').mkdir()
        for filename in ('a.pdf', 'b.pdf', 'c.docx', 'd.xlsx', 'e.zip', 'f.jpg', 'g.mp4', 'h.unknown'):
            (parent / filename).write_text('x')
        (parent / '.hidden').mkdir()
        (parent / 'link').symlink_to(parent, target_is_directory=True)
        result = list_directory(str(parent))
        assert 'x' in result and 'y' in result and 'h.unknown' in result
        assert '.hidden' not in result and 'link' not in result
        activity = [{'tool': 'list_directory', 'status': 'completed', 'arguments': {'path': str(parent)}}]
        cases = (
            ('خب چندتاشون پوشه یا فولدر هستن؟', 2, 'folder', ''),
            ('چند تا PDF داخلش هست؟', 2, 'file', 'pdf'),
            ('چند DOCX اینجا وجود داره؟', 1, 'file', 'docx'),
            ('چند تا XLSX داخلش هست؟', 1, 'file', 'xlsx'),
            ('چند ZIP توش هست؟', 1, 'file', 'zip'),
            ('چندتا عکس داخلش هست؟', 1, 'image', ''),
            ('چند فایل داخلش هست؟', 8, 'file', ''),
            ('تعدادشون رو بگو', 10, 'all', ''),
        )
        for text, number, kind, type_filter in cases:
            arguments = {'path': '.', 'kind': kind}
            if type_filter:
                arguments['types'] = type_filter
            response = {
                'type': 'tool', 'intent': 'execute', 'confidence': 0.98,
                'tool': 'count_directory_items',
                'arguments': arguments,
            }
            llm = SemanticResponseLLM(response)
            action = asyncio.run(Router(llm).route(
                text, [{'role': 'user', 'content': text}], tool_activity=activity
            ))
            assert action['tool'] == 'count_directory_items', (text, action)
            assert action['arguments']['path'] == str(parent), (text, action)
            assert action['arguments']['kind'] == kind, (text, action)
            answer = count_directory_items(**action['arguments'])
            assert answer.startswith(str(number) + ' '), (text, answer)
            assert '\n' not in answer, (text, answer)
        # A different session must not inherit the process-global last folder.
        action = route('چندتاشون پوشه هستن؟', [])
        assert action['type'] == 'clarify', action


def test_exact_search_total_uses_verified_tool_count():
    counted = route('تعدادشون رو بگو', [{
        'tool': 'ask_computer', 'status': 'completed',
        'arguments': {'question': 'چند PDF پیدا کردی؟'}, 'result_count': 12,
    }])
    assert counted == {'type': 'answer', 'response': '12 مورد.'}, counted
    # No count from the tool means no invented total, even if 10 cards exist.
    unknown = route('تعدادشون رو بگو', [{
        'tool': 'ask_computer', 'status': 'completed', 'arguments': {},
    }])
    assert unknown['type'] == 'clarify', unknown
    # A newer unrelated operation invalidates the previous search total.
    stale = route('تعدادشون رو بگو', [
        {'tool': 'ask_computer', 'status': 'completed', 'result_count': 12},
        {'tool': 'app_action', 'status': 'completed', 'arguments': {'action': 'list'}},
    ])
    assert stale['type'] == 'clarify', stale

    from tools.result import ToolResult
    import conversation.engine as engine_module

    async def check_event_recording():
        engine = ConversationEngine()
        async def simulated_query(**kwargs):
            return ToolResult(text='10 of 12 results', data={'count': 12, 'items': []})
        with patch.object(engine_module, 'execute_tool', simulated_query):
            text = await engine._run_tool({
                'type': 'tool', 'tool': 'ask_computer',
                'arguments': {'question': 'PDF files in my documents'},
            })
        assert text == '10 of 12 results'
        assert engine.recent_tool_activity[-1]['result_count'] == 12
        action = await engine.router.route('تعدادشون رو بگو',
                                           [{'role': 'user', 'content': 'تعدادشون رو بگو'}],
                                           tool_activity=engine.recent_tool_activity)
        assert action['response'] == '12 مورد.', action
    asyncio.run(check_event_recording())


def test_raw_tool_json_never_reaches_stream_or_chat_history():
    class FakeJSONLLM:
        async def chat_stream(self, **kwargs):
            for piece in ('  ', '{', '\n  "tool": "ask_computer",\n', '  "input": {}', '\n}'):
                yield piece

    async def scenario():
        e = ConversationEngine()
        e.llm = FakeJSONLLM()
        async def fake_context(*args, **kwargs):
            return [{'role': 'user', 'content': 'hi'}]
        e._build_context = fake_context
        async def force_message(*args, **kwargs):
            return {'type': 'message'}
        e.router.route = force_message
        output = []
        reply = await e.process('چه برنامه‌هایی بازن؟', on_chunk=output.append)
        assert not output, output
        assert 'ابزار' in reply and 'ask_computer' not in reply, reply
        assert not any('ask_computer' in m['content'] for m in e._history_for_model() if m['role'] == 'assistant')
        # Normal prose retains streaming behavior and message fidelity.
        class ProseLLM:
            async def chat_stream(self, **kwargs):
                for part in ('سلام', ' دوست من'):
                    yield part
        e.llm = ProseLLM()
        output.clear()
        reply = await e.process('سلام', on_chunk=output.append)
        assert reply == 'سلام دوست من'
        assert ''.join(output) == reply, output

    asyncio.run(scenario())


def test_engine_end_to_end_offline():
    """User turn -> semantic Router -> registry -> verified response -> context."""
    import search.common as common

    class ScriptedLLM:
        def __init__(self, responses):
            self.responses = list(responses)
        async def chat(self, **kwargs):
            if not self.responses:
                raise AssertionError('Unexpected semantic-router call')
            return json.dumps(self.responses.pop(0), ensure_ascii=False)

    async def scenario(home: Path):
        engine = ConversationEngine()
        scripted = ScriptedLLM([
            {'type': 'tool', 'intent': 'execute', 'confidence': 0.98,
             'tool': 'list_directory', 'arguments': {'path': '~/Downloads', 'limit': 100}},
            {'type': 'tool', 'intent': 'execute', 'confidence': 0.98,
             'tool': 'count_directory_items', 'arguments': {'path': '.', 'kind': 'folder'}},
            {'type': 'tool', 'intent': 'execute', 'confidence': 0.98,
             'tool': 'analyze_project',
             'arguments': {'path': 'Desktop/python/bookstoreV2_api'}},
            # The last operation was project analysis. The model explicitly
            # resolves the pronoun to that recent project rather than silently
            # assuming the still-active Downloads directory.
            {'type': 'tool', 'intent': 'execute', 'confidence': 0.98,
             'tool': 'count_directory_items',
             'arguments': {'path': 'Desktop/python/bookstoreV2_api', 'kind': 'folder'}},
        ])
        engine.llm = scripted
        engine.router.llm = scripted
        first = await engine.process('برو Downloads و بگو چه فایل هایی داخلش هست؟')
        # The paginated listing header is now «محتویات <dir> (N مورد؛ نمایش a–b):».
        assert 'محتویات' in first and 'Downloads' in first and '3 مورد' in first, first
        assert engine.active_directory == str((home / 'Downloads').resolve())
        second = await engine.process('خب چندتاشون پوشه یا فولدر هستن؟')
        assert second.startswith('2 پوشه'), second
        third = await engine.process('چه برنامه‌هایی الان روی مک من باز هستند؟')
        assert 'Finder' in third and 'IINA' in third, third
        fourth = await engine.process('پوشه Desktop/python/bookstoreV2_api رو تحلیل کن و بگو پروژه چه کاری انجام می‌ده.')
        assert 'FastAPI' in fourth and 'main.py' in fourth, fourth
        fifth = await engine.process('چندتاشون پوشه هستن؟')
        assert fifth.startswith('0 پوشه'), fifth
        assert engine.recent_tool_activity[-1]['tool'] == 'count_directory_items'
        assert engine.active_directory == str(project.resolve())
        assert not scripted.responses

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        downloads = home / 'Downloads'
        downloads.mkdir()
        (downloads / 'abc').mkdir()
        (downloads / 'def').mkdir()
        (downloads / 'a.pdf').write_text('data')
        project = home / 'Desktop' / 'python' / 'bookstoreV2_api'
        project.mkdir(parents=True)
        (project / 'requirements.txt').write_text('fastapi\n')
        (project / 'main.py').write_text('from fastapi import FastAPI\n')
        new_roots = {**common.ROOT_ALIASES,
                     'home': home, 'desktop': home/'Desktop',
                     'downloads': home/'Downloads', 'documents': home/'Documents'}
        with patch.object(Path, 'home', return_value=home), \
             patch.object(common, 'HOME', home), \
             patch.dict(common.ROOT_ALIASES, new_roots, clear=True), \
             patch('tools.mac.apps.running_processes', return_value=[
                 {'name': 'Finder', 'bundle_id': 'com.apple.finder', 'frontmost': True,
                  'visible': True, 'background_only': False},
                 {'name': 'IINA', 'bundle_id': 'com.colliderli.iina', 'frontmost': False,
                  'visible': True, 'background_only': False}]):
            asyncio.run(scenario(home))


def main():
    tests = (
        test_running_apps_list_and_status,
        test_project_routes_to_exact_nested_directory,
        test_directory_followup_general_types_and_no_home_fallback,
        test_raw_tool_json_never_reaches_stream_or_chat_history,
        test_exact_search_total_uses_verified_tool_count,
        test_engine_end_to_end_offline,
    )
    for test in tests:
        test()
        print('ok', test.__name__)
    print(f'ELSA live-request regressions passed ({len(tests)}/{len(tests)})')


if __name__ == '__main__':
    main()
