"""Offline contracts for install provenance, approval and package verification."""
import asyncio
from unittest.mock import patch
from tools.mac import app_agent as agent, install, app_control as ac
from test_app_agent import FakeLLM, FakeRunner, CATALOG

TERMINAL={"name":"Terminal","file_name":"Terminal","bundle_id":"com.apple.Terminal","category":"utilities"}
PLAN={"kind":"cask","token":"example-editor","tap":"homebrew/cask","version":"1.0",
      "homepage":"https://example.invalid","installed":False,"argv":["/opt/homebrew/bin/brew","install","--cask","example-editor"]}

class Backend:
    def __init__(self):
        self.calls=[]
    def info(self,kind,token):
        return dict(PLAN)
    def install(self,plan):
        self.calls.append(plan)
        return {"status":"installed","package":plan,"apps":[]}
    def check_app(self,name):
        return {"status":"not_verified","query":name}

async def main():
    assert install.valid_package("cask","example-editor")
    for value in ["--force","evil/tap/pkg","x; id","x y","https://example.invalid"]:
        assert not install.valid_package("cask",value)
    meta={"casks":[{"token":"example-editor","tap":"homebrew/cask","version":"1","artifacts":[{"app":["Example.app"]}]}]}
    assert install._metadata(meta,"cask","example-editor")["artifacts"] == ["Example.app"]
    try:
        install._metadata(meta,"cask","wrong")
        raise AssertionError("incorrect package accepted")
    except ValueError:
        pass
    assert ac.classify_action({"action":"press","label":"Get"},{"bundle_id":"com.apple.AppStore"}).level == ac.CONFIRM
    assert ac.classify_action({"action":"package_install"},TERMINAL).level == ac.CONFIRM
    apps=CATALOG+[TERMINAL]
    backend=Backend()
    task="Install example-editor with Homebrew"
    info={"action":"package_info","kind":"cask","token":"example-editor"}
    install_action={"action":"package_install","kind":"cask","token":"example-editor","source_step":1}
    runner=FakeRunner()
    result=await agent.run_app_task(task,"Terminal","en",apps=apps,runner=runner,settle=0,
                 install_backend=backend,llm=FakeLLM([info,install_action]))
    assert result.data["needs_confirmation"] and backend.calls == []
    resume=result.data["confirm_action"]["arguments"]["resume"]
    assert resume["install_plan"] == PLAN and "brew install --cask example-editor" in result.text
    result=await agent.run_app_task(task,"Terminal","en",apps=apps,runner=runner,settle=0,
                 install_backend=backend,resume=resume,confirm=True,llm=FakeLLM([{"action":"done","reply":"Package installed","evidence":[{"step":2,"quote":"\"status\": \"installed\""}]}]))
    assert result.ok and backend.calls == [PLAN]
    result=await agent.run_app_task(task,"Terminal","en",apps=apps,runner=runner,settle=0,
                 install_backend=backend,resume=resume,confirm=True,llm=FakeLLM([]))
    assert result.error == "bad_approval" and len(backend.calls)==1
    result=await agent.run_app_task(task,"Terminal","en",apps=apps,runner=runner,settle=0,
                 install_backend=backend,llm=FakeLLM([install_action,{"action":"give_up","reply":"Missing source"}]))
    assert not result.ok and len(backend.calls)==1
    result=await agent.run_app_task(task,"Terminal","en",apps=apps,runner=runner,settle=0,
                 install_backend=backend,llm=FakeLLM([{"action":"type","text":"brew install example-editor"},{"action":"give_up","reply":"Refused"}]))
    assert not result.ok and not runner.scripts
    print("Installation intelligence contract checks passed")

if __name__=="__main__":
    asyncio.run(main())
