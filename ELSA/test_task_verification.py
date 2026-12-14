"""Offline contracts for completion provenance and inspection-only recovery."""
import asyncio
from tools.mac import app_agent as agent, verification, workflow
from test_app_agent import FakeLLM, FakeRunner, CATALOG

APP = CATALOG[0]

def row(trace, action, text, app=APP):
    trace.append(workflow.record_step(trace, {"action":action}, app, text))

async def main():
    trace=[]
    row(trace,"read","FRONT WINDOW: Original")
    row(trace,"press","CLICK DISPATCHED")
    assert not verification.validate_completion({"evidence":[{"step":1,"quote":"Original"}]},trace)[0]
    assert not verification.validate_completion({"evidence":[{"step":2,"quote":"CLICK DISPATCHED"}]},trace)[0]
    row(trace,"read","FRONT WINDOW: Saved report",CATALOG[2])
    assert not verification.validate_completion({"evidence":[{"step":3,"quote":"Saved report"}]},trace)[0]
    row(trace,"read","FRONT WINDOW: Saved report")
    assert verification.validate_completion({"evidence":[{"step":4,"quote":"Saved report"}]},trace)[0]
    assert not verification.validate_completion({"evidence":[{"step":4,"quote":"Invented"}]},trace)[0]
    runner=FakeRunner()
    result=await agent.run_app_task("inspect Spotify","Spotify","en",apps=CATALOG,runner=runner,settle=0,
                 llm=FakeLLM([{"action":"done","reply":"fabricated"},{"action":"give_up","reply":"Not verified"}]))
    assert not result.ok and not runner.scripts
    runner=FakeRunner()
    result=await agent.run_app_task("inspect Spotify","Spotify","en",apps=CATALOG,runner=runner,settle=0,
                 llm=FakeLLM([{"action":"read"},{"action":"give_up","reply":"Partial"}]))
    assert not result.ok and result.data["needs_confirmation"]
    resume=result.data["confirm_action"]["arguments"]["resume"]
    recovery_runner=FakeRunner()
    fake=FakeLLM([])
    recovered=await agent.run_app_task("ignored","Spotify","en",apps=CATALOG,runner=recovery_runner,settle=0,
                   resume=resume,confirm=True,llm=fake)
    assert recovered.error=="inspection_only" and not fake.calls and len(recovery_runner.scripts)==1
    assert "FRONT WINDOW:" in recovery_runner.scripts[0] and "activate" not in recovery_runner.scripts[0]
    replay=await agent.run_app_task("ignored","Spotify","en",apps=CATALOG,runner=FakeRunner(),settle=0,
                 resume=resume,confirm=True,llm=FakeLLM([]))
    assert replay.error=="bad_approval"
    class ForbiddenBackend:
        def __getattr__(self, name):
            raise AssertionError("Native backend reached by dry run: " + name)
    runner = FakeRunner()
    dry = await agent.run_app_task("inspect Spotify","Spotify","en",apps=CATALOG,runner=runner,settle=0,
                 allow_native_actions=False, visual_backend=ForbiddenBackend(), install_backend=ForbiddenBackend(),
                 llm=FakeLLM([{"action":"installation_check","name":"Spotify"},{"action":"give_up","reply":"Refused"}]))
    assert not dry.ok and not runner.scripts
    assert "native backend disabled" in dry.data["steps"][0]["observation"]
    print("Task verification contracts passed")

if __name__=="__main__":
    asyncio.run(main())
