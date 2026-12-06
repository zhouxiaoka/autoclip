# AutoClip Roadmap

> **Last updated:** December 2026 · **License:** MIT Open Source · **Architecture:** Local-first desktop app (macOS & Windows), BYOK / local models, zero cloud lock-in.

AutoClip is an open-source, local-first AI video repurposing engine for creators worldwide. This roadmap tracks what has shipped, what is actively landing next, and where we are investing next. Community ideas are collected in [GitHub Discussions](https://github.com/zhouxiaoka/autoclip/discussions) and tracked on the [Community Board](COMMUNITY_BOARD.md).

---

## Shipped (`v1.6.0 – v1.6.9`)

- **Local-First Studio & Fast Output**: Drop a URL, local video, or SRT and generate publish-ready vertical/horizontal clips locally on macOS and Windows with zero cloud rendering fees.
- **Live Stream Replay Import (`v1.6.0+`)**: Dedicated Live Replay workflow supporting OBS Studio (WebSocket), Twitch, YouTube, Kick, Discord, and local recordings.
- **AI Style Cloner & Template Ecosystem (`v1.6.x`)**: Clone visual styles from reference clips, customize brand variables, and share/import template bundles across 20 UI languages.
- **44+ Model Providers & Local Runtimes**: Native BYOK support across OpenAI, Gemini, DeepSeek, DashScope, Ollama, LM Studio, ChatGPT Subscription OAuth, plus local Whisper and SenseVoice ASR.
- **NLE Timeline Export (`v1.6.8`)**: Export clips cleanly into CapCut / Jianying, Premiere Pro, DaVinci Resolve, and Final Cut Pro so creators are never locked into a flat MP4.
- **Unified 13-Platform Publishing Hub & Crash Isolation (`v1.6.9`)**: Direct API publishing (Bilibili, Bluesky, plus Zernio/Upload-Post multi-platform gateways), zero-risk domestic launcher, isolated subprocess workers for local ASR/matting/framing, 60fps preservation, and independent `yt-dlp` hot updates.
- **CLI & MCP Integration (`autoclip-mcp`)**: Headless CLI and Model Context Protocol server published on PyPI for agentic workflows and automation.

---

## Landing Now (`v1.7.0` — Reliability & 95%+ Certified Setup Release)

- **Multi-Layer Provider Failover & Self-Healing**:
  - Bounded same-provider multi-candidate failover on transient 400/429/5xx/timeout/invalid responses, plus 2-hop cross-provider auto-escape across verified backup connections.
  - 401/402/429 pause-and-resume checkpoints preserving SRT and Step 1–4 progress across provider switches, plus durable post-analysis checkpoints and local LLM budget rescue.
- **2-Second Save-Time Verification & Certified Setup UX**:
  - Save-time real structured JSON & vision probes with one-click autofix to verified models, eliminating "test passed, run failed 10 minutes later" traps.
  - Highlighted **Recommended · Proven** presets with transparent sponsor disclosures across all 20 UI locales and gentle hints on tiny/unstable models.
- **"Never Come Home Empty-Handed" Fallback Chain & Dual-Track ASR**:
  - Platform auto-caption recovery, bidirectional cloud↔local ASR mutual fallback, visual↔subtitle multimodal degradation, and a deterministic local quick-cut fallback slicer (explicitly badged and tracked separately via `fallback_origin`).
- **Desktop Environment, Download & Per-Clip Render Resilience**:
  - OS wake locks, non-ASCII/long-path safe staging, `<2 GB` disk prechecks, 5-tier YouTube client ladder with rate-limited `yt-dlp` hot updates & rollback, cached hardware-encoder probing, per-clip plain-safe retry with partial delivery, and a 30-scenario Hell Matrix release gate.

---

## Up Next (`v1.8+`)

- **AI Auto Edit (Dead-Air & Filler Removal)**: Automatic local silence trimming and tight speech pacing before rendering, keeping dialogue snappy without manual timeline scrubbing.
- **Motion Engine v3 (Editorial Motion & Local 3D Depth)**:
  - **3 Editorial Visual Styles**: Frameless Kinetic, Warm Paper Cards, and Swiss Editorial—rendered deterministically on your own machine with face-safe placement so graphics never cover the speaker's face.
  - **On-Demand Local 3D Behind-Head Type**: Local ONNX portrait matting places bold kinetic typography behind the speaker's head/shoulders with zero cloud GPU costs.
  - **Lab Opt-In — Speech-Driven Animated Diagrams**: Sandboxed zero-JS SVG+CSS diagrams generated directly from what the speaker is explaining.
- **Creator Workflow Depth & Open Ecosystem**:
  - Faster local hardware acceleration and memory efficiency on 6–8 GB RAM Windows machines, plus deeper multi-speaker / podcast framing and richer NLE round-trip fidelity.
  - Expanded multi-language documentation (including community languages like Farsi), platform guides, community template sharing, and stronger CLI / MCP agentic pipelines.
- **Sustainable Open-Source Economics**:
  - Keep AutoClip core **free and MIT open source** with BYOK and local models forever; sustain development through transparent, clearly disclosed optional sponsor/partner integrations—never hosted credit lock-in or paywalling local editing.

---

## Guiding Principles

1. **Local-First & Privacy-Preserving**: Raw footage and API keys stay on the user's machine; no forced cloud upload or monthly rendering queue.
2. **Real-World Success Rate Over Demos**: Every release is gated by dual-platform (macOS arm64 & Windows x64) installed-package acceptance and live production success-rate monitoring (`docs/TESTING_ACCEPTANCE.md`).
3. **Zero Lock-In**: Creators always keep both finished MP4s and native NLE project exports.
