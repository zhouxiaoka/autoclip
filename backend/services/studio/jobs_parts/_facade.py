"""Runtime facade accessor so monkeypatches on `backend.services.studio.jobs` propagate."""

import sys


def jobs_facade():
    mod = sys.modules.get("backend.services.studio.jobs")
    if mod is None:
        from backend.services.studio import jobs as mod
    return mod
