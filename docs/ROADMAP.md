# AutoClip Roadmap

> **Last updated:** December 2026 · **License:** MIT Open Source · **Architecture:** Local-first desktop app (macOS & Windows), BYOK / local models, zero cloud lock-in.

AutoClip is an open-source, local-first AI video repurposing engine for creators worldwide. This roadmap tracks what has shipped, what is actively landing next, and where we are investing next. Community ideas are collected in [GitHub Discussions](https://github.com/zhouxiaoka/autoclip/discussions) and tracked on the [Community Board](COMMUNITY_BOARD.md).

---

## Shipped (`v1.6.0 – v1.6.8`)

- **Local-First Studio & Fast Output**: Drop a URL, local video, or SRT and generate publish-ready vertical/horizontal clips locally on macOS and Windows with zero cloud rendering fees.
- **Live Stream Replay Import (`v1.6.0+`)**: Dedicated Live Replay workflow supporting OBS Studio (WebSocket), Twitch, YouTube, Kick, Discord, and local recordings.
- **AI Style Cloner & Template Ecosystem (`v1.6.x`)**: Clone visual styles from reference clips, customize brand variables, and share/import template bundles across 20 UI languages.
- **44+ Model Providers & Local Runtimes**: Native BYOK support across OpenAI, Gemini, DeepSeek, DashScope, Ollama, LM Studio, ChatGPT Subscription OAuth, plus local Whisper and SenseVoice ASR.
- **NLE Timeline Export (`v1.6.8`)**: Export clips cleanly into CapCut / Jianying, Premiere Pro, DaVinci Resolve, and Final Cut Pro so creators are never locked into a flat MP4.
- **CLI & MCP Integration (`autoclip-mcp`)**: Headless CLI and Model Context Protocol server published on PyPI for agentic workflows and automation.

---

## Landing Now (`v1.6.9`)

- **Unified 13-Platform Publishing Hub**:
  - **Direct API Publishing (9 platforms)**: Native free direct publishing for **Bilibili** (QR login + multi-part) and **Bluesky** (ATProto App Password); one-key multi-platform publishing & scheduling for **TikTok, YouTube, YouTube Shorts, Instagram Reels, X, LinkedIn, and Threads** via peer gateways (**Zernio** and **Upload-Post**).
  - **Zero-Risk Domestic Launcher (4 platforms)**: One-click copy title/tags + open official creator studio + locate local MP4 for **Douyin, Xiaohongshu, WeChat Channels, and Kuaishou** (no RPA/scraping, zero account-ban risk).
  - **Global-First Picker**: Automatically prioritizes global platforms for international locales and a balanced 3+3 set for Simplified Chinese.
- **Pipeline & Reliability Hardening**:
  - Source framerate preservation up to 60fps with proportional bitrate scaling.
  - Adaptive job budget with progress heartbeats for long-form videos (no false timeouts).
  - Explicit output-language override respect, structured-output self-repair, SenseVoice auto-fallback when Whisper is missing, and one-click full subtitle copy.
- **Scheduled Provider Promotion (`v3`)**: Time-windowed partner launches and automatic contract expiry without affecting existing saved user connections.

---

## Up Next (`v1.7.0`)

- **AI Auto Edit (Dead-Air & Filler Removal)**: Automatic local silence trimming and tight speech pacing before rendering, keeping dialogue snappy without manual timeline scrubbing.
- **Motion Engine v3 (Editorial Motion & Local 3D Depth)**:
  - **3 Editorial Visual Styles**: Frameless Kinetic, Warm Paper Cards, and Swiss Editorial—rendered deterministically on your own machine with face-safe placement so graphics never cover the speaker's face.
  - **On-Demand Local 3D Behind-Head Type**: Local ONNX portrait matting places bold kinetic typography behind the speaker's head/shoulders with zero cloud GPU costs.
  - **Lab Opt-In — Speech-Driven Animated Diagrams**: Sandboxed zero-JS SVG+CSS diagrams generated directly from what the speaker is explaining (opt-in Lab feature in `v1.7.0`).

---

## Mid-Term Direction (`v1.8+`)

- **Creator Workflow Depth**:
  - Faster local hardware acceleration and memory efficiency on 6–8 GB RAM Windows machines.
  - Deeper multi-speaker / podcast framing and richer NLE round-trip fidelity (captions, cuts, and motion layers preserved into CapCut / Premiere / DaVinci).
- **Open Ecosystem & Global Accessibility**:
  - Expanded multi-language documentation, platform guides, and community template sharing.
  - Stronger CLI / MCP / agent-native video pipelines for automated creator workflows.
- **Sustainable Open-Source Economics**:
  - Keep AutoClip core **free and MIT open source** with BYOK and local models forever; sustain development through transparent, optional partner integrations and community sponsorships—never by paywalling local editing.

---

## Guiding Principles

1. **Local-First & Privacy-Preserving**: Raw footage and API keys stay on the user's machine; no forced cloud upload or monthly rendering queue.
2. **Real-World Success Rate Over Demos**: Every release is gated by dual-platform (macOS arm64 & Windows x64) installed-package acceptance and live production success-rate monitoring (`docs/TESTING_ACCEPTANCE.md`).
3. **Zero Lock-In**: Creators always keep both finished MP4s and native NLE project exports.
