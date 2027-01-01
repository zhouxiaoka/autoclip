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
  <img src="https://img.shields.io/badge/Languages-21-0EA5E9?style=flat-square" alt="21 Languages" height="20">&nbsp;
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue?style=flat-square" alt="License: MIT" height="20"></a>
</p>

<br>

<!-- hero-cta:start -->
<p>
  <a href="https://autoclip.tv/en/"><img src="docs/images/download-button.svg" alt="Download AutoClip" width="248" height="55"></a>&nbsp;&nbsp;
  <a href="https://trendshift.io/repositories/25801"><img src="https://trendshift.io/api/badge/repositories/25801" alt="AutoClip — GitHub Trending" width="250" height="55"></a>
</p>
<p><sub>macOS (Homebrew): <code>brew install --cask autoclip</code></sub></p>
<!-- hero-cta:end -->

[Watch finished clips](#examples) · [100+ Free Styles](https://autoclip.tv/en/templates/) · [Quick start](#quick-start) · [Docs](https://docs.autoclip.tv) · [Releases](https://github.com/zhouxiaoka/autoclip/releases/latest)

<p>
  <strong>English</strong> · <a href="docs/i18n/README-ZH.md">简体中文</a> · <a href="docs/i18n/README-ZH-TW.md">繁體中文</a> · <a href="docs/i18n/README-JA.md">日本語</a> · <a href="docs/i18n/README-KO.md">한국어</a> · <a href="docs/i18n/README-ES.md">Español</a> · <a href="docs/i18n/README-PT.md">Português</a> · <a href="docs/i18n/README-RU.md">Русский</a> · <a href="docs/i18n/README-FR.md">Français</a> · <a href="docs/i18n/README-ID.md">Bahasa Indonesia</a> · <a href="docs/i18n/README-TR.md">Türkçe</a> · <a href="docs/i18n/README-VI.md">Tiếng Việt</a> · <a href="docs/i18n/README-DE.md">Deutsch</a> · <a href="docs/i18n/README-IT.md">Italiano</a> · <a href="docs/i18n/README-PL.md">Polski</a> · <a href="docs/i18n/README-TH.md">ไทย</a> · <a href="docs/i18n/README-NL.md">Nederlands</a> · <a href="docs/i18n/README-UK.md">Українська</a> · <a href="docs/i18n/README-HI.md">हिन्दी</a> · <a href="docs/i18n/README-AR.md">العربية</a>
</p>

</div>

---

## Overview

Drop in a link, local video, or **live stream replay** — AutoClip finds the best moments, tracks the speaker, burns in captions, generates covers, and exports ready-to-post clips for TikTok, Shorts, Reels, YouTube, Douyin, Xiaohongshu, and Bilibili.

**Local-first by design:** cutting and rendering run directly on your computer with no upload queues and no monthly fee. Bring your own API key or run 100% offline with **Ollama / LM Studio + Whisper / SenseVoice**.

![AutoClip walkthrough from import to finished clips and scheduling](docs/images/v1.7/overview.webp)

<p align="center"><em>Paste a link or drop in a file → Choose a platform and start a task → Track progress on the home screen → Open the finished clips → Edit captions in Studio → Schedule posts. Processing is sped up. Progress and dates are illustrative.</em></p>

**[Watch the film · 0:52](https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/readme-20261214-v7/AutoClip.mp4)** · See how a replay becomes a short. Compare three reference styles with the vertical clips AutoClip made from an interview, then see a sample publishing week.

Choose **Watch a sample** to explore the bundled project without a key. AutoClip is MIT-licensed. Cloud providers may charge for usage.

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

## Examples

Play each full AutoClip export or open the source for comparison. Vertical clips are reframed with English captions. Landscape clips keep the original Chinese subtitles.

### Vertical · Streams, interviews and podcasts

<table width="100%">
<tr>
<td align="center" valign="top" width="33%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/readme-20261214-v7/speed.mp4"><img src="docs/images/v1.7/speed.jpg" width="246" alt="The last minute"></a><br>
<strong>The last minute</strong><br>
Gaming · Split screen<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/readme-20261214-v7/speed.mp4">▶ Play 1:08</a> · <a href="https://www.youtube.com/watch?v=91c96JtcIFg&t=17195s">Source</a>
</td>
<td align="center" valign="top" width="33%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/readme-20261214-v7/math.mp4"><img src="docs/images/v1.7/math.jpg" width="246" alt="Can AI crack encryption?"></a><br>
<strong>Can AI crack encryption?</strong><br>
Interview · Kinetic captions<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/readme-20261214-v7/math.mp4">▶ Play 0:46</a> · <a href="https://www.youtube.com/watch?v=oXqDllZfe5g&t=94s">Source</a>
</td>
<td align="center" valign="top" width="33%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/readme-20261214-v7/software.mp4"><img src="docs/images/v1.7/software.jpg" width="246" alt="What’s a software factory?"></a><br>
<strong>What’s a software factory?</strong><br>
Podcast · Two speakers<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/readme-20261214-v7/software.mp4">▶ Play 0:52</a> · <a href="https://x.com/poteto/status/2130862011382947984">Source</a>
</td>
</tr>
</table>

### Landscape · Original aspect ratio

<table width="100%">
<tr>
<td align="center" valign="top" width="50%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/readme-20261214-v7/age.mp4"><img src="docs/images/v1.7/age.jpg" width="380" alt="What changes from 20 to 50?"></a><br>
<strong>What changes from 20 to 50?</strong><br>
Interview · Chinese<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/readme-20261214-v7/age.mp4">▶ Play 0:41</a> · <a href="https://www.bilibili.com/video/BV1gZkqz7EPB/?t=440">Source</a>
</td>
<td align="center" valign="top" width="50%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/readme-20261214-v7/running.mp4"><img src="docs/images/v1.7/running.jpg" width="380" alt="A choice for days you don’t want to run"></a><br>
<strong>A choice for days you don’t want to run</strong><br>
Podcast · Chinese<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/readme-20261214-v7/running.mp4">▶ Play 1:02</a> · <a href="https://www.bilibili.com/video/BV1xBTp6cE9L/?t=650">Source</a>
</td>
</tr>
</table>

<details>
<summary>See 16 more clips</summary>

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

---

## From recording to publishing calendar

| Step | What you can do |
| :--- | :--- |
| **Choose the passage** | Paste a timestamped link, pick a chapter when available or set a range manually. For a podcast, start with one question and its answer. |
| **Find the cut** | Use an SRT file or transcribe the audio. Review the highlights, adjust the cut points and reframe for 9:16 or keep the original aspect ratio. |
| **Reach a second audience** | Choose a translation language and keep the original line. Apply the same caption style across clips or export a clean version for another editor. |
| **Reuse your look** | Browse **[100+ Free Styles](https://autoclip.tv/en/templates/)** (continuously updated) in the **Styles** library with live hover previews, search, and category filters — or give [Style Cloner](https://autoclip.tv/en/features/style-cloner/) a reference clip and import/export portable `.autoclip-style.zip` packs. |

For [stream highlights](https://autoclip.tv/en/features/game-streams/), import a replay or connect OBS. For automated workflows, use the [CLI or MCP](#quick-start).

**Schedule the clips** · Select finished clips, choose posting days and review the queue in the publishing calendar. Scheduling requires a connected account and a supported platform.

## Inside AutoClip

<table>
<tr>
<td align="center" width="50%"><a href="docs/images/v1.7/en-home.webp"><img src="docs/images/v1.7/en-home.webp" width="400" alt="Import a link or a local file"></a><br><em>Import a link or a local file</em></td>
<td align="center" width="50%"><a href="docs/images/v1.7/en-replay.webp"><img src="docs/images/v1.7/en-replay.webp" width="400" alt="Choose a live replay source"></a><br><em>Choose a live replay source</em></td>
</tr>
<tr>
<td align="center" width="50%"><a href="docs/images/v1.7/en-card2.webp"><img src="docs/images/v1.7/en-card2.webp" width="400" alt="Track progress on the project card"></a><br><em>Track progress on the project card</em></td>
<td align="center" width="50%"><a href="docs/images/v1.7/en-results.webp"><img src="docs/images/v1.7/en-results.webp" width="400" alt="Review the finished vertical clips"></a><br><em>Review the finished vertical clips</em></td>
</tr>
<tr>
<td align="center" width="50%"><a href="docs/images/v1.7/en-studio.webp"><img src="docs/images/v1.7/en-studio.webp" width="400" alt="Adjust framing in Studio"></a><br><em>Adjust framing in Studio</em></td>
<td align="center" width="50%"><a href="docs/images/v1.7/en-clone2.webp"><img src="docs/images/v1.7/en-clone2.webp" width="400" alt="Add a reference video in Clone Style"></a><br><em>Add a reference video in Clone Style</em></td>
</tr>
<tr>
<td align="center" width="50%"><a href="docs/images/v1.7/en-publish.webp"><img src="docs/images/v1.7/en-publish.webp" width="400" alt="Review the cover and post copy"></a><br><em>Review the cover and post copy</em></td>
<td align="center" width="50%"><a href="docs/images/v1.7/en-week.webp"><img src="docs/images/v1.7/en-week.webp" width="400" alt="Check the weekly publishing schedule"></a><br><em>Check the weekly publishing schedule</em></td>
</tr>
</table>

---

## Quick Start

| Use case | Recommended setup | Requirements |
| :--- | :--- | :--- |
| **Desktop app (easiest)** | [Download AutoClip](https://autoclip.tv/en/) or `brew install --cask autoclip` (macOS) | Apple Silicon macOS or Windows 10/11 x64 (Python &amp; FFmpeg bundled) |
| **AI agents / CLI / MCP** | `uvx autoclip-mcp` or `npx skills add zhouxiaoka/autoclip` | Python 3.10+ (3.11 recommended) &amp; FFmpeg |
| **Self-hosted / Linux / Intel Mac** | `docker compose up -d --build` | Docker &amp; Compose v2 |

### 1. Desktop App

1. **macOS (Apple Silicon):** run `brew install --cask autoclip` (official Homebrew Cask), or visit the **[AutoClip website](https://autoclip.tv/en/)** to download the **macOS** or **Windows** installer. For previous versions or checksums, see [GitHub Releases](https://github.com/zhouxiaoka/autoclip/releases).
2. Open **Settings**, pick a cloud provider (or start Ollama / LM Studio), test the connection, and save — or click **Watch a sample** with no API key.
3. Paste a video link, drop a file, or switch to **Live Replay** to connect OBS or import a stream recording. Pick your platforms and click **Generate**.

> **New to AutoClip?** Follow the **[2-Minute Desktop Quickstart (with UI GIFs) →](docs/QUICKSTART.en.md)** — step-by-step setup with zero paid configuration needed.

> Installers are built publicly on GitHub Actions (`Desktop Build`) with `build-provenance.json` SHA-256 verification. **macOS (Apple Silicon)** is Apple Developer ID signed &amp; notarized — drag to Applications and double-click to open directly. **Windows x64** is currently unsigned: click **More info → Run anyway** on SmartScreen. See **[Code Signing &amp; Verification Guide](docs/CODE_SIGNING.md)** and **[Code Signing Policy](CODE_SIGNING_POLICY.md)** (Windows signing tracked in [#119](https://github.com/zhouxiaoka/autoclip/issues/119)).

### 2. CLI &amp; MCP (Claude Code, Cursor, Codex, OpenCode &amp; scripts)

Let AI coding agents clip videos directly from your terminal (`claude mcp add autoclip -- uvx autoclip-mcp`). Full MCP setup guides: **[English](docs/MCP.en.md)** · [简体中文](docs/CLI_AND_MCP.md) · [日本語](docs/MCP.ja.md) · [한국어](docs/MCP.ko.md) · [Español](docs/MCP.es.md) · [Deutsch](docs/MCP.de.md).

```bash
uvx autoclip-mcp --version
pip install autoclip-mcp
npx skills add zhouxiaoka/autoclip

# Zero-API-key 10-second flow (ingest → render with your own JSON plan)
autoclip ingest talk.mp4 --srt talk.srt
autoclip render PROJECT_ID --plan plan.json --platform tiktok --portrait-layout blur

# Full AI one-command produce (requires AUTOCLIP_API_KEY or Ollama/LM Studio)
autoclip produce talk.mp4 --srt talk.srt --platform tiktok --portrait-style podcast --json
autoclip outputs PROJECT_ID --export-kits
autoclip runtime install framing   # optional: install speaker-tracking runtime in CLI/uvx
```

The repository's [Claude Code plugin manifest](.claude-plugin/plugin.json) registers the [`autoclip`](skills/autoclip/SKILL.md) and [`template-cloner`](skills/template-cloner/SKILL.md) skills plus an [`.mcp.json`](.mcp.json) that starts `uvx autoclip-mcp` and forwards `AUTOCLIP_API_KEY` from the environment (leave it unset if the desktop app already has a model key or when using the zero-key split workflow). Claude Code: `/plugin marketplace add zhouxiaoka/autoclip`, then install the `autoclip` plugin.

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
  <a href="https://go.apimart.ai/tw-autoclip"><img src="docs/sponsors/apimart-banner-en.jpg" alt="APIMart" width="100%"></a>
</p>

<p>Thanks to <a href="https://go.apimart.ai/tw-autoclip"><strong>APIMart</strong></a> for sponsoring this project! <strong>APIMart</strong> is a low-cost API platform for AI image and video generation. GPT-Image-2 starts at <strong>$0.0085 per image</strong>, or <strong>115+</strong> images per dollar. Nano Banana 2 starts at <strong>$0.012 per image</strong>, or <strong>80+</strong> images per dollar, with fast generation and long-term stability. One async API covers both image and video: submit a task, get an ID, and fetch results via callback. Batch tens of thousands of images without timeouts, and switch models without changing code. Pay as you go, with no monthly fee — sign up through <a href="https://go.apimart.ai/tw-autoclip"><strong>this registration link</strong></a> to get started.</p>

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
| Releases &amp; privacy | [Changelog](docs/CHANGELOG.md) · [Code Signing](docs/CODE_SIGNING.md) · [Code Signing Policy](CODE_SIGNING_POLICY.md) · [Roadmap](docs/ROADMAP.md) (ZH) · [Community Board](docs/COMMUNITY_BOARD.md) (ZH) · [Privacy](docs/PRIVACY.en.md) |
| Research | [Pick the Moment, Not the Effect](docs/research/2026-10-what-drives-views/article-en.md) · [中文](docs/research/2026-10-what-drives-views/article-zh.md) |
| Contributing &amp; i18n | [Contributing](.github/CONTRIBUTING.md) (ZH) · [Translating AutoClip](docs/TRANSLATING.md) · [Translation Guide](docs/i18n.md) (ZH) |

## Contribute

PRs, bug reports, sample clips, and translations are welcome. If AutoClip saves you time, a ⭐ star helps!

- **Community:** [GitHub Discussions](https://github.com/zhouxiaoka/autoclip/discussions) · [First-Clip Q&amp;A](https://github.com/zhouxiaoka/autoclip/discussions/128) · [Feature Ideas](https://github.com/zhouxiaoka/autoclip/discussions/129)
- **Bug reports:** use the [issue template](https://github.com/zhouxiaoka/autoclip/issues/new/choose) with OS, version, model, repro steps, and redacted logs
- **Partnerships:** [christine_zhouye@163.com](mailto:christine_zhouye@163.com)

AutoClip is maintained solo — please expect async replies (no live or 1-on-1 setup support).

![Star History](https://api.star-history.com/svg?repos=zhouxiaoka/autoclip&type=Date)

Built with FastAPI, React, Tauri, FFmpeg, yt-dlp, Whisper, and FunASR. [MIT License](LICENSE).
