<!-- mcp-name: io.github.zhouxiaoka/autoclip-mcp -->

<div align="center">

<img src="src-tauri/icons/128x128.png" alt="AutoClip" width="76" height="76">

# AutoClip

### Turn any video, link, or live stream into ready-to-post clips.

**The open-source OpusClip alternative** — local-first AI clipping for **podcasts, interviews, and gaming streams** with smart reframing, captions, covers, titles, and built-in **MCP for AI agents**. Zero subscriptions, no paywall.

<br>

<p>
  <a href="https://github.com/zhouxiaoka/autoclip/releases/latest"><img src="https://img.shields.io/github/v/release/zhouxiaoka/autoclip?style=flat-square&color=4F46E5" alt="GitHub release" height="20"></a>&nbsp;
  <a href="https://github.com/zhouxiaoka/autoclip/stargazers"><img src="https://img.shields.io/github/stars/zhouxiaoka/autoclip?style=flat-square&color=FFD700&logo=github&logoColor=white&label=Stars" alt="GitHub stars" height="20"></a>&nbsp;
  <a href="https://github.com/zhouxiaoka/autoclip/releases"><img src="https://img.shields.io/github/downloads/zhouxiaoka/autoclip/total?style=flat-square&color=10B981" alt="Downloads" height="20"></a>&nbsp;
  <img src="https://img.shields.io/badge/Languages-20-0EA5E9?style=flat-square" alt="20 Languages" height="20">&nbsp;
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue?style=flat-square" alt="License: MIT" height="20"></a>
</p>

<br>

<!-- hero-cta:start -->
<p>
  <a href="https://autoclip.tv/en/"><img src="docs/images/download-button.svg" alt="Download AutoClip" width="248" height="55"></a>&nbsp;&nbsp;
  <a href="https://trendshift.io/repositories/25801"><img src="https://trendshift.io/api/badge/repositories/25801" alt="AutoClip — GitHub Trending" width="250" height="55"></a>
</p>
<!-- hero-cta:end -->

<br>

<p>
  <a href="https://autoclip.tv/en/"><strong>Website</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://docs.autoclip.tv"><strong>Docs</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://autoclip.tv/en/features/style-cloner/"><strong>AI Style Cloner (New)</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://autoclip.tv/en/templates/"><strong>Template Gallery (36)</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://github.com/zhouxiaoka/autoclip/releases/latest"><strong>Download</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://autoclip.tv/en/features/game-streams/"><strong>Live Replays (v1.6)</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://autoclip.tv/en/cases/"><strong>Showcase</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="#quick-start"><strong>Quick Start</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="#documentation"><strong>Docs</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://github.com/zhouxiaoka/autoclip/issues/new/choose"><strong>Issues</strong></a>
</p>

<p>
  <strong>English</strong> · <a href="docs/i18n/README-ZH.md">简体中文</a> · <a href="docs/i18n/README-ZH-TW.md">繁體中文</a> · <a href="docs/i18n/README-JA.md">日本語</a> · <a href="docs/i18n/README-KO.md">한국어</a> · <a href="docs/i18n/README-ES.md">Español</a> · <a href="docs/i18n/README-PT.md">Português</a> · <a href="docs/i18n/README-RU.md">Русский</a> · <a href="docs/i18n/README-FR.md">Français</a> · <a href="docs/i18n/README-ID.md">Bahasa Indonesia</a> · <a href="docs/i18n/README-TR.md">Türkçe</a> · <a href="docs/i18n/README-VI.md">Tiếng Việt</a> · <a href="docs/i18n/README-DE.md">Deutsch</a> · <a href="docs/i18n/README-IT.md">Italiano</a> · <a href="docs/i18n/README-PL.md">Polski</a> · <a href="docs/i18n/README-TH.md">ไทย</a> · <a href="docs/i18n/README-NL.md">Nederlands</a> · <a href="docs/i18n/README-UK.md">Українська</a> · <a href="docs/i18n/README-HI.md">हिन्दी</a> · <a href="docs/i18n/README-AR.md">العربية</a>
</p>

<br>

<p>
  ⭐ <em>Free, MIT-licensed, zero subscriptions — everything cuts and renders on your machine. Star the repo if you find it useful!</em>
</p>

<!-- top-sponsors:start -->
<table width="100%">
  <tr>
    <td align="center">
      <a href="mailto:christine_zhouye@163.com?subject=AutoClip%20Sponsor%20%2F%20Provider%20Partnership"><strong>🤝 Sponsor / Partner with AutoClip</strong></a><br>
      <sub>Put your AI API or creator tool in front of AutoClip users worldwide (cloud dynamic provider listing supported, zero client release needed) · <a href="mailto:christine_zhouye@163.com?subject=AutoClip%20Sponsor%20%2F%20Provider%20Partnership">christine_zhouye@163.com</a></sub>
    </td>
  </tr>
</table>
<!-- top-sponsors:end -->

</div>

---

## Overview

Drop in a link, local video, or **live stream replay** — AutoClip finds the best moments, tracks the speaker, burns in captions, generates covers, and exports ready-to-post clips for TikTok, Shorts, Reels, YouTube, Douyin, Xiaohongshu, and Bilibili.

**Local-first by design:** cutting and rendering run directly on your computer with no upload queues and no monthly fee. Bring your own API key or run 100% offline with **Ollama / LM Studio + Whisper / SenseVoice**.

![AutoClip v1.6 Live Stream Replays Walkthrough](docs/images/v1.6/autoclip-v1.6-demo.gif)

<p align="center"><em>Home → 6 Live Replay sources → OBS WebSocket setup → Twitch import → Finished clip with captions &amp; one-click publish.</em></p>

---

## What's New in v1.6

| Feature | Details |
| :--- | :--- |
| **✦ AI Style Cloner (`v1.6`)** | **Clone once, Clip forever** — drop any viral Short/Reel reference clip into the app to extract its typography, palette, motion, and 3D depth into a reusable `.zip` template pack in ~60s. Preview on your own footage, tweak brand colors/scale live, save your **Brand Kit**, and share `.zip` packs in one click. **[Explore AI Style Cloner →](https://autoclip.tv/en/features/style-cloner/)** |
| **36-Template Studio & GSAP Motion** | 5 built-in + **31 hot-updatable viral templates** (including **14 Brand-Variable flagships**, **5 local ONNX 3-layer 3D depth templates** where giant typography passes behind the speaker at 119 FPS on CPU, and **2 GSAP motion flagships** `kinetic_slam_pro` & `cinema_card_motion`). Browse the live **[Template Gallery](https://autoclip.tv/en/templates/)**. |
| **6 Live Replay Sources** | Dedicated **Live Replay** tab supporting **OBS Studio, Twitch, YouTube, Kick, Discord, and local recordings**. |
| **OBS Auto-Capture** | Connect OBS WebSocket (`4455`), trim losslessly (`-c copy`), and auto-queue clips right after you end stream. |
| **Game Highlights** | Generalized highlight detection supporting **8s+** standalone plays with tighter vision/OCR budgets. |
| **One-Click Repurpose** | Unified playable clip cards — switch target platforms in one click without losing previous exports. |
| **20 Languages** | Full desktop UI, tray menus, and docs in 20 languages (`+ it, pl, th, nl, uk, hi, ar`) with Arabic RTL support. |

### ✦ AI Style Cloner & Brand-Variable Studio

> **Clone once, Clip forever.** Turn any viral Short or Reel you love into your own reusable local template — then apply your brand color and typography across every future clip automatically. **[See live showcase & Golden Cases →](https://autoclip.tv/en/features/style-cloner/)**

<table width="100%">
<tr>
<td align="center" valign="top" width="52%">
<img src="docs/images/v1.6/style-cloner-bar.png" alt="AutoClip Style Picker with Brand Variables, Clone Style, and Zip Import"><br>
<em>36 Templates · Live Brand Color / Scale / 3D Depth · One-click ✦ Clone Style &amp; .zip Import</em>
</td>
<td align="center" valign="top" width="48%">
<img src="docs/images/v1.6/style-cloner-modal.png" alt="AutoClip AI Style Cloner Modal"><br>
<em>Drop any reference clip → Preview on your own footage → Save &amp; share as .zip</em>
</td>
</tr>
</table>

<details>
<summary>📸 Inside the App (5 screenshots)</summary>

<table width="100%">
<tr>
<td align="center" valign="top" width="50%">
<img src="docs/images/v1.6/en-01-home.jpg" alt="Home screen with Link, File, and Live Replay tabs"><br>
<em>Home screen — Link, File, and Live Replay</em>
</td>
<td align="center" valign="top" width="50%">
<img src="docs/images/v1.6/en-02-replays-obs.jpg" alt="Live Replay 6-source picker"><br>
<em>Live Replay — 6 replay sources</em>
</td>
</tr>
<tr>
<td align="center" valign="top" width="50%">
<img src="docs/images/v1.6/en-03-replays-obs-settings.jpg" alt="Inline OBS Studio WebSocket connection settings"><br>
<em>Inline OBS Studio WebSocket settings</em>
</td>
<td align="center" valign="top" width="50%">
<img src="docs/images/v1.6/en-04-replays-twitch.jpg" alt="Twitch replay import"><br>
<em>Twitch import &amp; local recording picker</em>
</td>
</tr>
<tr>
<td align="center" valign="top" colspan="2">
<img src="docs/images/v1.6/en-05-result-card.jpg" width="75%" alt="Finished clip with Twitch source attribution"><br>
<em>Finished clip — source attribution, 9:16 crop, captions, and one-click Download / Publish / Redo</em>
</td>
</tr>
</table>

</details>

---

## Examples

Click any thumbnail or **▶ Play** to watch full clips rendered by AutoClip. Language labels indicate burned-in subtitle language.

### Vertical · Interview &amp; Podcast

<table width="100%">
<tr>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/gates-ezra/01.mp4?v=2026-10-01g"><img src="docs/images/demos/gates-ezra-01.jpg" width="180" alt="Bill Gates"></a><br>
<strong>Bill Gates</strong><br>
Interview · Douyin · ZH<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/gates-ezra/01.mp4?v=2026-10-01g">▶ Play 1:01</a> · <a href="https://www.youtube.com/watch?v=A_156w0aYtU">Source</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/ai-labs-debate/01.mp4?v=2026-10-01g"><img src="docs/images/demos/ai-labs-debate-01.jpg" width="180" alt="AI Experts Debate"></a><br>
<strong>AI Experts Debate</strong><br>
Interview · Shorts · EN<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/ai-labs-debate/01.mp4?v=2026-10-01g">▶ Play 1:25</a> · <a href="https://www.youtube.com/watch?v=OhOmLqR5nN4">Source</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/robbins-36months/01.mp4?v=2026-10-01g"><img src="docs/images/demos/robbins-36months-01.jpg" width="180" alt="Tony Robbins"></a><br>
<strong>Tony Robbins</strong><br>
Podcast · Douyin · ZH<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/robbins-36months/01.mp4?v=2026-10-01g">▶ Play 1:45</a> · <a href="https://www.youtube.com/watch?v=DuRcrbP3kag">Source</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/garfield-poehler/01.mp4?v=2026-10-01g"><img src="docs/images/demos/garfield-poehler-01.jpg" width="180" alt="Andrew Garfield × Amy Poehler"></a><br>
<strong>Garfield × Poehler</strong><br>
Podcast · Shorts · EN<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/garfield-poehler/01.mp4?v=2026-10-01g">▶ Play 1:01</a> · <a href="https://www.youtube.com/watch?v=OJV8AaWCxQQ">Source</a>
</td>
</tr>
</table>

### Landscape · Original Aspect Ratio

<table width="100%">
<tr>
<td align="center" valign="top" width="50%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/luyu-tongliya/01.mp4?v=2026-10-01g"><img src="docs/images/demos/luyu-tongliya-01.jpg" width="360" alt="Tong Liya × Lu Yu"></a><br>
<strong>佟丽娅 × 鲁豫</strong> · 16:9 · Bilibili · ZH<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/luyu-tongliya/01.mp4?v=2026-10-01g">▶ Play 1:41</a> · <a href="https://www.bilibili.com/video/BV1qheu6kEFV/">Source</a>
</td>
<td align="center" valign="top" width="50%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/altman-uses-ai/01.mp4?v=2026-10-01g"><img src="docs/images/demos/altman-uses-ai-01.jpg" width="360" alt="Sam Altman"></a><br>
<strong>Sam Altman</strong> · 16:9 · Bilibili · ZH<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/altman-uses-ai/01.mp4?v=2026-10-01g">▶ Play 2:02</a> · <a href="https://www.youtube.com/watch?v=jZh55CQwSh8">Source</a>
</td>
</tr>
</table>

<details>
<summary>See 10 more clips</summary>

<table width="100%">
<tr>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/neumann-doac/01.mp4?v=2026-10-01g"><img src="docs/images/demos/neumann-doac-01.jpg" width="180" alt="Adam Neumann"></a><br>
<strong>Adam Neumann</strong><br>
Podcast · TikTok · EN<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/neumann-doac/01.mp4?v=2026-10-01g">▶ Play 0:59</a> · <a href="https://www.youtube.com/watch?v=IQ4JVWdj4Q0">Source</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/luyu-xiaoqi/02.mp4?v=2026-10-01g"><img src="docs/images/demos/luyu-xiaoqi-02.jpg" width="180" alt="Xiao Qi × Lu Yu"></a><br>
<strong>小奇 × 鲁豫</strong><br>
Interview · Douyin · ZH<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/luyu-xiaoqi/02.mp4?v=2026-10-01g">▶ Play 0:50</a> · <a href="https://www.bilibili.com/video/BV1ighy6AEPz/">Source</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/luyu-guokeyu/01.mp4?v=2026-10-01g"><img src="docs/images/demos/luyu-guokeyu-01.jpg" width="180" alt="Guo Keyu × Lu Yu"></a><br>
<strong>郭柯宇 × 鲁豫</strong><br>
Interview · Douyin · ZH<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/luyu-guokeyu/01.mp4?v=2026-10-01g">▶ Play 1:11</a> · <a href="https://www.bilibili.com/video/BV1LDYV6HEXR/">Source</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/dafoe-hot-ones/01.mp4?v=2026-10-01g"><img src="docs/images/demos/dafoe-hot-ones-01.jpg" width="180" alt="Willem Dafoe"></a><br>
<strong>Willem Dafoe</strong><br>
Podcast · TikTok · EN<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/dafoe-hot-ones/01.mp4?v=2026-10-01g">▶ Play 1:07</a> · <a href="https://www.youtube.com/watch?v=YqugY2zTIoI">Source</a>
</td>
</tr>
<tr>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/tim-luoyonghao/01.mp4?v=2026-10-01g"><img src="docs/images/demos/tim-luoyonghao-01.jpg" width="180" alt="TIM × Luo Yonghao"></a><br>
<strong>TIM × 罗永浩</strong><br>
Interview · Douyin · ZH<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/tim-luoyonghao/01.mp4?v=2026-10-01g">▶ Play 1:05</a> · <a href="https://www.bilibili.com/video/BV1B5xkzPEhx/">Source</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/jensen-dwarkesh/01.mp4?v=2026-10-01g"><img src="docs/images/demos/jensen-dwarkesh-01.jpg" width="180" alt="Jensen Huang"></a><br>
<strong>Jensen Huang</strong><br>
Interview · Xiaohongshu · ZH<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/jensen-dwarkesh/01.mp4?v=2026-10-01g">▶ Play 1:17</a> · <a href="https://www.youtube.com/watch?v=Hrbq66XqtCo">Source</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/karpathy-dwarkesh/01.mp4?v=2026-10-01g"><img src="docs/images/demos/karpathy-dwarkesh-01.jpg" width="180" alt="Andrej Karpathy"></a><br>
<strong>Andrej Karpathy</strong><br>
Interview · Douyin · ZH<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/karpathy-dwarkesh/01.mp4?v=2026-10-01g">▶ Play 0:43</a> · <a href="https://www.youtube.com/watch?v=lXUZvyajciY">Source</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/apple-a20/01.mp4?v=2026-10-01g"><img src="docs/images/demos/apple-a20-01.jpg" width="180" alt="A20 Pro"></a><br>
<strong>A20 Pro</strong><br>
Interview · Xiaohongshu · ZH<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/apple-a20/01.mp4?v=2026-10-01g">▶ Play 2:00</a> · <a href="https://www.bilibili.com/video/BV1e4Y96FEaJ/">Source</a>
</td>
</tr>
<tr>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/stallone-nyt/01.mp4?v=2026-10-01g"><img src="docs/images/demos/stallone-nyt-01.jpg" width="180" alt="Sylvester Stallone"></a><br>
<strong>Sylvester Stallone</strong><br>
Interview · Douyin · ZH<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/stallone-nyt/01.mp4?v=2026-10-01g">▶ Play 1:39</a> · <a href="https://www.youtube.com/watch?v=ccs-B_nTfZs">Source</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/mrbeast-colin-samir/01.mp4?v=2026-10-01g"><img src="docs/images/demos/mrbeast-colin-samir-01.jpg" width="180" alt="MrBeast"></a><br>
<strong>MrBeast</strong><br>
Podcast · TikTok · EN<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/mrbeast-colin-samir/01.mp4?v=2026-10-01g">▶ Play 1:42</a> · <a href="https://www.youtube.com/watch?v=9IQ_ldV9z_A">Source</a>
</td>
<td></td>
<td></td>
</tr>
</table>

</details>

Browse 16+ clips, covers, and post copy in the **[Showcase →](https://autoclip.tv/en/cases/)**, or [share your own clips](https://github.com/zhouxiaoka/autoclip/discussions/new?category=show-and-tell). Source copyrights remain with their original creators.

---

<a id="quick-start"></a>

## Quick Start

| Use case | Recommended setup | Requirements |
| :--- | :--- | :--- |
| **Desktop app (easiest)** | Download `.dmg` / `-setup.exe` from [Releases](https://github.com/zhouxiaoka/autoclip/releases/latest) | Apple Silicon macOS or Windows 10/11 x64 (Python &amp; FFmpeg bundled) |
| **AI agents / CLI / MCP** | `uvx autoclip-mcp` or `npx skills add zhouxiaoka/autoclip` | Python 3.10+ (3.11 recommended) &amp; FFmpeg |
| **Self-hosted / Linux / Intel Mac** | `docker compose up -d --build` | Docker &amp; Compose v2 |

### 1. Desktop App

1. Download the latest installer from **[GitHub Releases](https://github.com/zhouxiaoka/autoclip/releases/latest)** (`aarch64.dmg` for Apple Silicon macOS, `x64-setup.exe` for Windows). Portable Python and FFmpeg are bundled.
2. Open **Settings**, pick a cloud provider (or start Ollama / LM Studio), test the connection, and save — or click **Try the built-in example** with no API key.
3. Paste a video link, drop a file, or switch to **Live Replay** to connect OBS or import a stream recording. Pick your platforms and click **Generate**.

> **New to AutoClip?** Follow the **[2-Minute Desktop Quickstart (with UI GIFs) →](docs/QUICKSTART.en.md)** — step-by-step setup with zero paid configuration needed.

> Installers are built publicly on GitHub Actions (`Desktop Build`) with `build-provenance.json` SHA-256 verification. **macOS (Apple Silicon)** is Apple Developer ID signed &amp; notarized — drag to Applications and double-click to open directly. **Windows x64** is currently unsigned: click **More info → Run anyway** on SmartScreen. See **[Code Signing &amp; Verification Policy](CODE_SIGNING.md)** (Windows signing tracked in [#119](https://github.com/zhouxiaoka/autoclip/issues/119)).

### 2. CLI &amp; MCP (Claude Code, Cursor, Codex, OpenCode &amp; scripts)

Let AI coding agents clip videos directly from your terminal (`claude mcp add autoclip -- uvx autoclip-mcp`). Full MCP setup guides: **[English](docs/MCP.en.md)** · [简体中文](docs/CLI_AND_MCP.md) · [日本語](docs/MCP.ja.md) · [한국어](docs/MCP.ko.md) · [Español](docs/MCP.es.md) · [Deutsch](docs/MCP.de.md).

```bash
uvx autoclip-mcp
pip install autoclip-mcp
npx skills add zhouxiaoka/autoclip

autoclip --version
autoclip produce talk.mp4 --srt talk.srt --platform tiktok --portrait-style podcast --json
autoclip outputs PROJECT_ID --export-kits
```

An agent-agnostic [plugin marketplace](.agents/plugins/marketplace.json) registers the [`autoclip`](skills/autoclip/SKILL.md) and [`template-cloner`](skills/template-cloner/SKILL.md) skills plus an [`.mcp.json`](.mcp.json) that starts `uvx autoclip-mcp` and forwards `AUTOCLIP_API_KEY` from the environment (leave it unset if the desktop app already has a model key or when using the zero-key split workflow). Codex and Claude Code manifests live at the repository root. Codex: `codex plugin marketplace add zhouxiaoka/autoclip`, then `codex plugin add autoclip@autoclip` (first `uvx` startup can exceed the default 10s timeout; the bundled config sets `startup_timeout_sec` to 120). Claude Code: `/plugin marketplace add zhouxiaoka/autoclip`, then install the `autoclip` plugin.

<details>
<summary>Offline wheel, source install &amp; MCPB packaging</summary>

```bash
# Install from a downloaded CLI/MCP release ZIP wheel
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install --force-reinstall --no-deps autoclip_mcp-*-py3-none-any.whl

# Or install from source
python -m pip install --no-deps .
```

Keep the original `.whl` filename when installing offline (do not shorten or rename it, or `pip` will report `Invalid wheel filename`).

To build a local MCPB bundle without publishing, run `python scripts/pack_mcpb.py` (never run `smithery mcp publish` automatically).

</details>


### 3. Docker / Web

```bash
git clone https://github.com/zhouxiaoka/autoclip.git
cd autoclip
cp env.example .env
mkdir -p data logs uploads
docker compose up -d --build
```

Open the web UI at `http://localhost:3000` (API docs at `http://localhost:8000/docs`). See [Docker Guide](docs/DOCKER.en.md) for bind-mount permissions and custom origins.

---

## Benchmarks

Measured on an Apple Silicon Mac (LLM cost estimated with `qwen-plus`; excludes cloud ASR and AI image generation; check your provider bill for exact usage):

| Input | Source | Time &amp; Output | Est. LLM Cost |
| :--- | :--- | ---: | ---: |
| **With existing subtitles** | Jensen Huang · 1h 43m (EN → Xiaohongshu) | **7.5 min / 10 clips** | **¥0.09** |
| **No subtitles (local Whisper)** | TIM × Luo Yonghao · 2h 52m (ZH → Douyin) | 29.5 min / 10 clips | ¥0.20 |

---

## Sponsor ❤️

<p>
  <a href="https://modelgo.ai/?utm_source=autoclip&amp;utm_medium=sponsorship&amp;utm_content=readme&amp;campaign_id=autoclip&amp;ad_group_id=readme"><img src="docs/sponsors/modelgo-banner-en.jpg" alt="ModelGo" width="100%"></a>
</p>

<p>Thanks to <a href="https://modelgo.ai/?utm_source=autoclip&amp;utm_medium=sponsorship&amp;utm_content=readme&amp;campaign_id=autoclip&amp;ad_group_id=readme"><strong>ModelGo</strong></a> for flagship sponsoring AutoClip! <strong>ModelGo</strong> is an all-in-one AI model gateway for developers, teams, and enterprises — offering Claude, GPT, Gemini, DeepSeek, and the latest image, audio, and video multimodal models. Compatible with both OpenAI and Anthropic protocols with <strong>99.99% uptime</strong>, 24/7 engineering support, per-call billing visibility, and budget spend caps.</p>

<p>🎁 Sign up via this <a href="https://modelgo.ai/?utm_source=autoclip&amp;utm_medium=sponsorship&amp;utm_content=readme&amp;campaign_id=autoclip&amp;ad_group_id=readme"><strong>exclusive AutoClip link</strong></a> for <strong>40% off DeepSeek V4.1 Flash</strong> and up to <strong>$25 bonus credit</strong> on your first top-up · <a href="docs/MODELGO_SETUP.en.md">Setup Guide</a></p>

<table>
  <tr>
    <td align="center" width="140">
      <a href="https://metaso.cn/minimax-h3/?s=autoclip"><img src="docs/sponsors/metaso.png" alt="MetaSota" width="96"></a><br>
      <a href="https://metaso.cn/minimax-h3/?s=autoclip"><strong>MetaSota</strong></a>
    </td>
    <td>
      <strong>Video Generation API · MetaSota (秘塔科技)</strong><br>
      <strong>[MiniMax H3]</strong> High-value video generation backed by <strong>8,000 GPUs</strong>: from <strong>¥0.01/sec (768P)</strong> and <strong>¥0.016/sec (1080P)</strong>. Supports direct <strong>30-second</strong> video output with OpenAI-compatible API and ComfyUI integration — cheaper than self-hosting.<br>
      <strong>[HappyWan]</strong> Limited-time offer: <strong>42% off</strong>!<br>
      🎁 Sign up via this <a href="https://metaso.cn/minimax-h3/?s=autoclip"><strong>exclusive AutoClip link</strong></a> to claim free starter credits and exclusive discounts.
    </td>
  </tr>
  <tr>
    <td align="center" width="140">
      <a href="https://cogfoundry.ai/?from=autoclip"><img src="docs/sponsors/cogfoundry.png" alt="CogFoundry" width="84"></a><br>
      <a href="https://cogfoundry.ai/?from=autoclip"><strong>CogFoundry</strong></a>
    </td>
    <td>
      <strong>CogFoundry</strong> is a Singapore-based, production-grade AI execution platform that gives developers and teams single-key access to leading text, image, video, and audio models, with built-in queue and rate-limit scheduling. We are building the foundation to turn AI capabilities into repeatable, predictable outcomes.<br>
      🎁 <strong>Exclusive perk for AutoClip users:</strong> Sign up via this <a href="https://cogfoundry.ai/?from=autoclip"><strong>exclusive link</strong></a> to claim a <strong>$1 welcome bonus</strong> and unlock our limited-time Launch Offer — <strong>5% bonus credit</strong> on your first top-up, <strong>0% platform fee</strong>, and <strong>no top-up minimum</strong>.
    </td>
  </tr>
  <tr>
    <td align="center" width="140">
      <a href="https://go.apimart.ai/tw-autoclip"><img src="docs/sponsors/apimart.png" alt="APIMart" width="88"></a><br>
      <a href="https://go.apimart.ai/tw-autoclip"><strong>APIMart</strong></a>
    </td>
    <td>
      Thanks to <strong>APIMart</strong> for sponsoring AutoClip! <strong>APIMart</strong> is a low-cost API platform for AI image &amp; video generation — GPT-Image-2 from <strong>$0.006/image</strong> (<strong>160+</strong> images per dollar). One async API covers both image and video: submit a task, get an ID, fetch results via polling or callback. Batch tens of thousands of images without timeouts and switch models without changing code. Pay-as-you-go with no monthly fee — <a href="https://go.apimart.ai/tw-autoclip">sign up here</a>.
    </td>
  </tr>
  <tr>
    <td align="center" width="140">
      <a href="https://www.shengsuanyun.com/?from=AutoClip"><img src="docs/sponsors/shengsuanyun.png" alt="SSY Cloud" width="88"></a><br>
      <a href="https://www.shengsuanyun.com/?from=AutoClip"><strong>SSY Cloud</strong></a>
    </td>
    <td>
      Thanks to <strong>SSY Cloud (胜算云)</strong> for sponsoring AutoClip! <strong>SSY Cloud</strong> is an all-in-one OpenAI-compatible AI model router gateway — one API key unlocks leading language, vision, image, and video models, with the endpoint pre-configured in AutoClip. Sign up via this <a href="https://www.shengsuanyun.com/?from=AutoClip">AutoClip referral link</a> to receive <strong>¥5 free credit</strong>.
    </td>
  </tr>
</table>

### Open-Source Infrastructure & Supporters

Grateful to the open-source and startup programs powering AutoClip's engineering, CI security, documentation, and global localization:

<table>
  <tr>
    <td align="center" width="166">
      <a href="https://sentry.io/for/open-source/"><img src="docs/sponsors/oss/sentry.svg" alt="Sentry" width="40" height="40"></a><br>
      <a href="https://sentry.io/for/open-source/"><strong>Sentry</strong></a><br>
      <sub>Error Monitoring</sub>
    </td>
    <td align="center" width="166">
      <a href="https://posthog.com/"><img src="docs/sponsors/oss/posthog.svg" alt="PostHog" width="40" height="40"></a><br>
      <a href="https://posthog.com/"><strong>PostHog</strong></a><br>
      <sub>Product Analytics</sub>
    </td>
    <td align="center" width="166">
      <a href="https://www.cloudflare.com/"><img src="docs/sponsors/oss/cloudflare.svg" alt="Cloudflare" width="40" height="40"></a><br>
      <a href="https://www.cloudflare.com/"><strong>Cloudflare</strong></a><br>
      <sub>Edge, DNS &amp; R2</sub>
    </td>
    <td align="center" width="166">
      <a href="https://mintlify.com/"><img src="docs/sponsors/oss/mintlify.svg" alt="Mintlify" width="40" height="40"></a><br>
      <a href="https://mintlify.com/"><strong>Mintlify</strong></a><br>
      <sub>Docs Platform</sub>
    </td>
    <td align="center" width="166">
      <a href="https://docsearch.algolia.com/"><img src="docs/sponsors/oss/algolia.svg" alt="Algolia" width="40" height="40"></a><br>
      <a href="https://docsearch.algolia.com/"><strong>Algolia</strong></a><br>
      <sub>DocSearch</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="166">
      <a href="https://crowdin.com/project/autoclip"><img src="docs/sponsors/oss/crowdin.svg" alt="Crowdin" width="40" height="40"></a><br>
      <a href="https://crowdin.com/project/autoclip"><strong>Crowdin</strong></a><br>
      <sub>Localization</sub>
    </td>
    <td align="center" width="166">
      <a href="https://www.coderabbit.ai/"><img src="docs/sponsors/oss/coderabbit.svg" alt="CodeRabbit" width="40" height="40"></a><br>
      <a href="https://www.coderabbit.ai/"><strong>CodeRabbit</strong></a><br>
      <sub>AI PR Reviews</sub>
    </td>
    <td align="center" width="166">
      <a href="https://snyk.io/"><img src="docs/sponsors/oss/snyk.svg" alt="Snyk" width="40" height="40"></a><br>
      <a href="https://snyk.io/"><strong>Snyk</strong></a><br>
      <sub>Security CI</sub>
    </td>
    <td align="center" width="166">
      <a href="https://about.codecov.io/"><img src="docs/sponsors/oss/codecov.svg" alt="Codecov" width="40" height="40"></a><br>
      <a href="https://about.codecov.io/"><strong>Codecov</strong></a><br>
      <sub>Test Coverage</sub>
    </td>
    <td align="center" width="166">
      <a href="https://github.com/features/copilot"><img src="docs/sponsors/oss/githubcopilot.svg" alt="GitHub Copilot" width="40" height="40"></a><br>
      <a href="https://github.com/features/copilot"><strong>GitHub Copilot</strong></a><br>
      <sub>OSS Maintainer AI</sub>
    </td>
  </tr>
</table>

---

## FAQ

<details>
<summary>Is AutoClip free? Do I need an API key?</summary>

Yes — AutoClip is free and MIT-licensed. Cloud analysis, transcription, and AI covers use your own API keys at provider rates (local cover layout is free by default). Ollama and LM Studio require no cloud key. Direct publishing uses your own Bilibili or [Upload-Post](https://www.upload-post.com) account.

</details>

<details>
<summary>Does my video get uploaded to the cloud?</summary>

Cutting and rendering run locally. Cloud analysis only sends transcript text; vision models only receive sampled frames; cloud ASR uploads audio. Running local LLMs + Whisper / SenseVoice keeps everything offline. Analytics and crash reports can be turned off in Settings. See [Privacy](docs/PRIVACY.en.md).

</details>

<details>
<summary>What kind of videos work best?</summary>

Podcasts, interviews, talks, courses, and gaming live stream replays (OBS / Twitch / YouTube / Kick / Discord). Sources with existing subtitles are fastest; otherwise use local Whisper / SenseVoice or cloud ASR. For gameplay or low-dialogue streams, enable a vision-capable model.

</details>

<details>
<summary>Why weren't any clips generated?</summary>

Check the failed stage: subtitles/transcription, model connection, FFmpeg, disk space, or platform length limits (YouTube long-form requires ≥180s; use Shorts, TikTok, or Bilibili for shorter clips). If it still fails, open an issue with `autoclip --version`, OS, model, and redacted logs, or check [Known Issues (#96)](https://github.com/zhouxiaoka/autoclip/issues/96).

</details>

[Troubleshooting](docs/FAQ.en.md) · [Known Issues](https://github.com/zhouxiaoka/autoclip/issues/96)

---

<a id="documentation"></a>

## Documentation

| Topic | Guide |
| :--- | :--- |
| Install &amp; first clips | **[2-Minute Quickstart (with GIFs)](docs/QUICKSTART.en.md)** · [Installation Guide](docs/USER_INSTALLATION_GUIDE.en.md) |
| Self-hosting &amp; agents | [Docker](docs/DOCKER.en.md) · [MCP &amp; AI Agents](docs/MCP.en.md) ([ZH](docs/CLI_AND_MCP.md) · [JA](docs/MCP.ja.md) · [KO](docs/MCP.ko.md) · [ES](docs/MCP.es.md) · [DE](docs/MCP.de.md)) · [Agent Skill](skills/autoclip/SKILL.md) (ZH) · [OpenCode](docs/OPENCODE.en.md) |
| Models &amp; troubleshooting | [Multi-LLM Setup](docs/MULTI_LLM_PROVIDER_GUIDE.md) (ZH) · [FAQ](docs/FAQ.en.md) |
| Releases &amp; privacy | [Changelog](CHANGELOG.md) · [Code Signing](CODE_SIGNING.md) · [Roadmap](docs/ROADMAP.md) (ZH) · [Community Board](docs/COMMUNITY_BOARD.md) (ZH) · [Privacy](docs/PRIVACY.en.md) |
| Research | [Pick the Moment, Not the Effect](docs/research/2026-10-what-drives-views/article-en.md) · [中文](docs/research/2026-10-what-drives-views/article-zh.md) |
| Contributing &amp; i18n | [Contributing](CONTRIBUTING.md) (ZH) · [Translating AutoClip](TRANSLATING.md) · [Translation Guide](docs/i18n.md) (ZH) |

## Contribute

PRs, bug reports, sample clips, and translations are welcome. If AutoClip saves you time, a ⭐ star helps!

- **Community:** [GitHub Discussions](https://github.com/zhouxiaoka/autoclip/discussions) · [First-Clip Q&amp;A](https://github.com/zhouxiaoka/autoclip/discussions/128) · [Feature Ideas](https://github.com/zhouxiaoka/autoclip/discussions/129)
- **Bug reports:** use the [issue template](https://github.com/zhouxiaoka/autoclip/issues/new/choose) with OS, version, model, repro steps, and redacted logs
- **Partnerships:** [christine_zhouye@163.com](mailto:christine_zhouye@163.com)

AutoClip is maintained solo — please expect async replies (no live or 1-on-1 setup support).

![Star History](https://api.star-history.com/svg?repos=zhouxiaoka/autoclip&type=Date)

Built with FastAPI, React, Tauri, FFmpeg, yt-dlp, Whisper, and FunASR. [MIT License](LICENSE).
