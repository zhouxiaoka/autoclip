"""Wave 5 (W5-5): Windows ProactorEventLoop._make_self_pipe startup resilience (PYTHON-FASTAPI-97)."""

import asyncio
import logging

import pytest

from backend import desktop_main


def test_w5_5_run_uvicorn_retries_and_switches_to_selector_policy_on_self_pipe_error(monkeypatch) -> None:
    attempts = 0
    policy_calls: list[object] = []

    class FakeConfig:
        def get_loop_factory(self):
            return object

    class FakeServer:
        def __init__(self):
            self.config = FakeConfig()

        def run(self, sockets=None):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise ConnectionRefusedError("[WinError 10061] No connection could be made because the target machine actively refused it")

    class FakeSelectorPolicy:
        pass

    class FakeSelectorLoop:
        pass

    monkeypatch.setattr(asyncio, "WindowsSelectorEventLoopPolicy", FakeSelectorPolicy, raising=False)
    monkeypatch.setattr(asyncio, "SelectorEventLoop", FakeSelectorLoop, raising=False)
    monkeypatch.setattr(asyncio, "set_event_loop_policy", lambda p: policy_calls.append(p))
    monkeypatch.setattr(desktop_main.time, "sleep", lambda _s: None)

    server = FakeServer()
    desktop_main._run_uvicorn_with_loop_fallback(server, [], logging.getLogger("test"))
    assert attempts == 2
    assert len(policy_calls) == 1
    assert isinstance(policy_calls[0], FakeSelectorPolicy)
    assert server.config.get_loop_factory() is FakeSelectorLoop


def test_w5_5_run_uvicorn_does_not_swallow_unrelated_oserror(monkeypatch) -> None:
    attempts = 0

    class FakeServer:
        def run(self, sockets=None):
            nonlocal attempts
            attempts += 1
            raise OSError("unrelated fatal bind error")

    monkeypatch.setattr(desktop_main.time, "sleep", lambda _s: None)
    with pytest.raises(OSError, match="unrelated fatal bind error"):
        desktop_main._run_uvicorn_with_loop_fallback(FakeServer(), [], logging.getLogger("test"))
    assert attempts == 1
