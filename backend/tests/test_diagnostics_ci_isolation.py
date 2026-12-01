"""Regression tests ensuring pytest/CI never pollutes production Cloudflare Diagnostics storage."""
import os
import urllib.request

import pytest

from backend.services.diagnostics import upload


def test_conftest_disables_background_diagnostics_daemon_by_default():
    assert os.getenv("AUTOCLIP_DIAGNOSTICS_SYNC") == "1"


def test_urllib_transport_blocks_production_diagnostics_endpoint_during_pytest(monkeypatch):
    called = []

    def fail_if_network_called(*args, **kwargs):
        called.append((args, kwargs))
        raise AssertionError("Real network call to production diagnostics Worker must be blocked in pytest")

    monkeypatch.setattr(urllib.request, "urlopen", fail_if_network_called)
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "test_diagnostics_ci_isolation.py::test_block")
    monkeypatch.delenv("AUTOCLIP_DIAGNOSTICS_ALLOW_LIVE_IN_TESTS", raising=False)

    transport = upload.UrllibTransport()
    with pytest.raises(upload.PermanentUploadError, match="pytest|test"):
        transport.create_case(upload.DEFAULT_ENDPOINT, {"manifest": {}}, "idem-1")
    assert called == []


def test_urllib_transport_still_allows_loopback_endpoint_during_pytest(monkeypatch):
    called = []

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{"case_id": "c1"}'

    def fake_urlopen(req, timeout=None):
        called.append(req.full_url)
        return FakeResp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "test_diagnostics_ci_isolation.py::test_loopback")
    monkeypatch.delenv("AUTOCLIP_DIAGNOSTICS_ALLOW_LIVE_IN_TESTS", raising=False)

    transport = upload.UrllibTransport()
    res = transport.create_case("http://127.0.0.1:9999", {"manifest": {}}, "idem-2")
    assert res == {"case_id": "c1"}
    assert called == ["http://127.0.0.1:9999/v1/cases"]
