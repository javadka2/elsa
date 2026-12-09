"""Offline multi-app workflow and approval contracts."""
import asyncio
import tempfile
import time
from pathlib import Path

from tools.mac import workflow, app_agent as agent
from test_app_agent import FakeLLM, FakeRunner, CATALOG

async def main():
    apps = CATALOG + [{"name":"New Editor","file_name":"New Editor","bundle_id":"test.editor",
                       "category":"productivity","scriptable":False}]
    assert workflow.exact_app("test.editor",apps)["name"] == "New Editor"
    assert workflow.exact_app("New",apps) is None
    assert "test.editor" in workflow.search_apps("editor",apps)
    assert [a["name"] for a in workflow.mentioned_apps("Use Notes then Spotify",apps)] == ["Notes","Spotify"]
    with tempfile.TemporaryDirectory() as d:
        path = Path(d)/"report.txt"
        path.write_text("test")
        request = f"Open {path} in New Editor after Notes"
        action = {"action":"open_document","app":"test.editor","path":str(path)}
        fingerprint = workflow.handoff_source(action,request,[])
        path.write_text("changed")
        assert workflow.fingerprint(str(path)) != fingerprint
        try:
            workflow.open_document(apps[-1], fingerprint, FakeRunner())
            raise AssertionError("changed document allowed")
        except RuntimeError:
            pass
        runner = FakeRunner()
        result = await agent.run_app_task(request, "Notes", "en", apps=apps, runner=runner, settle=0,
                    llm=FakeLLM([{"action":"activate"}, action]))
        assert result.data["needs_confirmation"] and not runner.shells
        resume = result.data["confirm_action"]["arguments"]["resume"]
        assert resume["app"] == "test.editor" and resume["step_limit"] == 12
        assert resume["history"][0]["bundle"] == "com.apple.Notes"
        runner2 = FakeRunner()
        result2 = await agent.run_app_task(request, "Notes", "en", resume=resume, confirm=True,
                   apps=apps, runner=runner2, settle=0,
                   llm=FakeLLM([{"action":"read"},{"action":"done","reply":"Observed document window.","evidence":[{"step":1,"quote":"now in front (verified)"},{"step":3,"quote":"Fixture document"}]}]))
        assert result2.ok
        assert runner2.shells[0][0] == "open"
        assert result2.data["visited_apps"] == ["com.apple.Notes", "test.editor"]
        again = await agent.run_app_task(request,"Notes","en",resume=resume,confirm=True,
                  apps=apps,runner=FakeRunner(),llm=FakeLLM([]),settle=0)
        assert not again.ok and again.error == "bad_approval"
        try:
            workflow.handoff_source(action,"Open an unspecified file",[])
            raise AssertionError("unobserved file accepted")
        except ValueError:
            pass
    assert not workflow.claim_approval("expired",time.monotonic()-301)
    print("Multi-app workflow contract checks passed")

if __name__ == "__main__":
    asyncio.run(main())
