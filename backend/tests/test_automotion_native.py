import pytest

from backend.services.studio.automotion import _native


@pytest.mark.parametrize("alias,module", [("np", "numpy"), ("cv2", "cv2"), ("gl", "moderngl")])
def test_native_failure_is_isolated_and_recoverable(monkeypatch, alias, module):
    loaded = object()
    calls = []

    def load(name, **kwargs):
        calls.append(name)
        return None if len(calls) == 1 else loaded

    monkeypatch.setattr(_native, "safe_import_optional", load)
    with pytest.raises(ImportError, match=module):
        getattr(_native, alias)
    assert getattr(_native, alias) is loaded
    assert calls == [module, module]
