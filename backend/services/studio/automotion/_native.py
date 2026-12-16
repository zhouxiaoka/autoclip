"""Load only the native extension requested at a motion feature boundary."""

from backend.core.optional_deps import safe_import_optional

_MODULES = {"np": "numpy", "cv2": "cv2", "gl": "moderngl"}


def __getattr__(name: str):
    # Keep NumPy-only operations independent of OpenCV and the GPU driver.
    if name not in _MODULES:
        raise AttributeError(name)
    module = safe_import_optional(_MODULES[name], reason="AutoMotion")
    if module is None:
        # The caller can retain the original export. Never cache failed imports.
        raise ImportError(f"AutoMotion requires {_MODULES[name]}")
    return module
