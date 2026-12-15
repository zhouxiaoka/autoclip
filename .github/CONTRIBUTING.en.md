# Contributing Guide

AutoClip accepts bug fixes, documentation and translation improvements, and feature contributions with a confirmed scope. If this is your first contribution, start with the [README](../README.md), [repository layout](../docs/REPOSITORY_LAYOUT.md), and [roadmap](../docs/ROADMAP.md). This is maintained independently in personal spare time, so response times may vary.

## Choose a Feedback Channel

- Reproducible bugs: use [Bug Reports](https://github.com/zhouxiaoka/autoclip/issues/new/choose). Include the exact released version or source commit, platform, relevant model, reproduction steps, expected and actual results, and sanitized logs.
- Questions: use [Q&A](https://github.com/zhouxiaoka/autoclip/discussions/categories/q-a). Check the [FAQ](../docs/FAQ.md) and [known issues](https://github.com/zhouxiaoka/autoclip/issues/96) first.
- New ideas and feature proposals: use [Ideas](https://github.com/zhouxiaoka/autoclip/discussions/categories/ideas). Describe the use case and problem. Discuss the scope of a larger feature before beginning implementation.
- Security issues: follow [SECURITY.md](SECURITY.md) and contact maintainers privately. Do not disclose vulnerability details or credentials in public posts.

Ideas in Discussions do not represent a development commitment. Only confirmed work enters Issues and the roadmap; see the [community board](../docs/COMMUNITY_BOARD.md).

## Prepare the Development Environment

Fork this repository, clone your fork, and add the upstream remote:

```bash
cd autoclip
git remote add upstream https://github.com/zhouxiaoka/autoclip.git
git fetch upstream
git switch -c fix/your-change upstream/main
```

For the source Web environment, follow [STARTUP_GUIDE.md](../docs/STARTUP_GUIDE.md). The current CI validates Python 3.11 and Node.js 20. Keep Python dependencies in the root `requirements.txt`, keep Node dependencies in `frontend/`, and install locked dependencies:

```bash
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
(cd frontend && npm ci)
cp env.example .env
```

The commands above apply to macOS/Linux. Prepare Windows desktop development and packaging toolchains according to [BUILD_GUIDE.md](../docs/BUILD_GUIDE.md) and [scripts/README.md](../scripts/README.md); do not assume the POSIX Web startup scripts will work.

Web development requires Redis. After preparing it, run `bash scripts/ops/start_autoclip.sh` from the repository root. The launcher resolves paths relative to itself, so you can also call it from another directory using its path (for example, `bash /path/to/autoclip/scripts/ops/start_autoclip.sh`). See the startup guide for management commands and manual startup methods. The desktop backend is managed by Tauri, with `backend/desktop_main.py` as the entry point. See [DOCKER.md](../docs/DOCKER.md) for container deployment and [the corresponding guide](../docs/CLI_AND_MCP.md) for CLI/MCP usage.

## Make and Verify Changes

Keep changes focused and follow the structure and naming conventions of the relevant module. Explain what problem is solved and which conditions trigger it. Follow [DESIGN.md](../docs/DESIGN.md) for UI changes and include screenshots or operation instructions when behavior changes. Follow [translation maintenance](../docs/i18n.md) for translation changes.

See the [test and acceptance workflow](../docs/TESTING_ACCEPTANCE.md) for complete quality and package acceptance requirements. Before submitting, install `requirements-test.txt` and run the unified entry point from an isolated data directory. Write reports outside the repository so test records do not enter the source tree:

```bash
python scripts/quality_gate.py --report /absolute/local/evidence/quality.json
```

Replace `/absolute/local/evidence/quality.json` with a path to a writable location outside the repository.

Production bug regressions must demonstrate that the old code fails and the fix passes. A green CI run alone is not sufficient: final package acceptance must also pass before a build can be released. Common local validation commands are listed below.

`scripts/ci_guards.py` runs in the contracts group and can be run separately before committing. Do not name test files after review rounds. Comments and docstrings in both product code and tests should explain reasons, not review ticket or review round numbers. Error-code literals in product code must pass `event_catalog.json` and the existing `failure_codes.require_code` checks. The PR job summary separately lists line-count changes for product code, tests, and documentation; it reports them without blocking merge.

Run backend tests from the repository root:

```bash
python -m pytest backend/tests -q
# During development, you may run only the existing test file related to the change.
```

Use the real scripts in `frontend/package.json` for frontend validation:

```bash
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
```

Backend lint in CI uses Ruff and is currently non-blocking; tests and frontend checks must still pass. The project does not have a unified Black, isort, or Prettier configuration, so do not reformat the entire repository for an unrelated change. Add meaningful regression coverage for reproducible code defects. For documentation-only changes, verify commands, links, and the corresponding implementation.

When changes affect startup, Docker, desktop installation, or platform differences, validate all affected paths and record the platform and result. Passing CI does not replace UI or real video-export acceptance for the package: releases must follow [RELEASE_CHECKLIST.md](../docs/RELEASE_CHECKLIST.md).

## Submit a Pull Request

Review the changes before staging files. The example below uses `git add -p` to select modifications in existing files; add new files using their actual paths. Use a commit title prefixed with `fix:`, `feat:`, `docs:`, `refactor:`, `test:`, or `chore:`, and briefly describe the specific change. Push the branch and open a PR against `main` in this repository:

```bash
git add -p
git commit -m "fix: describe the problem being resolved"
git push -u origin fix/your-change
```

Use the [PR template](PULL_REQUEST_TEMPLATE.md) to explain the problem, final behavior, and validation results. Link related Issues where applicable. Clearly state any platform or step that validation did not cover, and do not mark unrun checks as passed. Do not commit `.env`, API keys, cookies, private assets, runtime databases, model caches, or build artifacts. Follow the [repository archive policy](../docs/REPOSITORY_ARCHIVE_POLICY.md).

After review feedback, update the same PR. For substantial design changes, explain them in the relevant discussion first and avoid mixing unrelated modifications. Merging source code and publishing an official package are separate steps; release information is published in [Releases](https://github.com/zhouxiaoka/autoclip/releases).

## Community and Contact

Respect other participants and discuss issues using evidence. Harassment, personal attacks, and public disclosure of another person's private information are not accepted. Prefer the community channels for general questions. For private contact, send an email to [christine_zhouye@163.com](mailto:christine_zhouye@163.com).
