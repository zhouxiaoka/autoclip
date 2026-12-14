<!-- mcp-name: io.github.zhouxiaoka/autoclip-mcp -->

<div align="center">

<img src="../../src-tauri/icons/128x128.png" alt="AutoClip" width="76" height="76">

# AutoClip

### 放入链接、视频或直播回放，直接生成可发布成片。

开源、本机剪辑与渲染的 AI 切片工具，覆盖 **播客、访谈与游戏直播回放** —— 自动取景、烧录字幕、生成封面与标题文案。

<br>

<p>
  <a href="https://github.com/zhouxiaoka/autoclip/releases/latest"><img src="https://img.shields.io/github/v/release/zhouxiaoka/autoclip?style=flat-square&color=4F46E5" alt="GitHub release" height="20"></a>&nbsp;
  <a href="https://github.com/zhouxiaoka/autoclip/stargazers"><img src="https://img.shields.io/github/stars/zhouxiaoka/autoclip?style=flat-square&color=FFD700&logo=github&logoColor=white&label=Stars" alt="GitHub stars" height="20"></a>&nbsp;
  <a href="https://github.com/zhouxiaoka/autoclip/releases"><img src="https://img.shields.io/github/downloads/zhouxiaoka/autoclip/total?style=flat-square&color=10B981" alt="Downloads" height="20"></a>&nbsp;
  <img src="https://img.shields.io/badge/Languages-20-0EA5E9?style=flat-square" alt="20 Languages" height="20">&nbsp;
  <a href="../../LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue?style=flat-square" alt="License: MIT" height="20"></a>
</p>

<br>

<!-- hero-cta:start -->
<p>
  <a href="https://autoclip.tv/en/"><img src="../../docs/images/download-button.svg" alt="Download AutoClip" width="248" height="55"></a>&nbsp;&nbsp;
  <a href="https://trendshift.io/repositories/25801"><img src="https://trendshift.io/api/badge/repositories/25801" alt="AutoClip — GitHub Trending" width="250" height="55"></a>
</p>
<!-- hero-cta:end -->

<br>

<p>
  <a href="https://autoclip.tv/"><strong>官网</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://docs.autoclip.tv/cn/introduction"><strong>文档</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://autoclip.tv/features/style-cloner/"><strong>AI 风格克隆 (新)</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://autoclip.tv/templates/"><strong>模板库 (36)</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://github.com/zhouxiaoka/autoclip/releases/latest"><strong>下载桌面版</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://autoclip.tv/features/game-streams/"><strong>直播回放 (v1.6)</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://autoclip.tv/cases/"><strong>案例库</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="#quick-start"><strong>快速开始</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="#documentation"><strong>文档</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://github.com/zhouxiaoka/autoclip/issues/new/choose"><strong>问题反馈</strong></a>
</p>

<p>
  <a href="../../README.md">English</a> · <strong>简体中文</strong> · <a href="README-ZH-TW.md">繁體中文</a> · <a href="README-JA.md">日本語</a> · <a href="README-KO.md">한국어</a> · <a href="README-ES.md">Español</a> · <a href="README-PT.md">Português</a> · <a href="README-RU.md">Русский</a> · <a href="README-FR.md">Français</a> · <a href="README-ID.md">Bahasa Indonesia</a> · <a href="README-TR.md">Türkçe</a> · <a href="README-VI.md">Tiếng Việt</a> · <a href="README-DE.md">Deutsch</a> · <a href="README-IT.md">Italiano</a> · <a href="README-PL.md">Polski</a> · <a href="README-TH.md">ไทย</a> · <a href="README-NL.md">Nederlands</a> · <a href="README-UK.md">Українська</a> · <a href="README-HI.md">हिन्दी</a> · <a href="README-AR.md">العربية</a>
</p>

<br>

<p>
  ⭐ <em>免费开源（MIT）、无月费订阅 —— 剪辑与渲染全部在你的电脑上完成。觉得好用欢迎点一个 Star！</em>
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

## 产品概览

贴入链接、拖入本地视频，或接入 **直播回放** —— AutoClip 自动挑选高光片段、跟随说话人取景、烧录字幕、生成封面，直接输出适配抖音、小红书、TikTok、Shorts、Reels、B 站与 YouTube 的可发布成片。

**本机优先：** 剪辑与渲染全部在本机完成，无需上传原片排队，也没有订阅费。支持自带云端 API Key，或搭配 **Ollama / LM Studio + Whisper / SenseVoice** 实现 100% 离线运行。

![AutoClip v1.6 直播回放切片演示](../images/v1.6/autoclip-v1.6-demo.gif)

<p align="center"><em>首页 → 6 路直播回放入口 → OBS WebSocket 配置 → Twitch 导入 → 成片卡与一键发布。</em></p>

---

## v1.6 新特性

| 能力 | 说明 |
| :--- | :--- |
| **✦ AI 风格克隆 (`v1.6`)** | **克隆一次，永远复用** —— 拖入任意爆款短视频参考，约 60 秒自动拆解字体排版、配色、动效与 3D 景深，生成可分享的 `.zip` 模板包。支持用你自己的视频实时预览、保存 **Brand Kit 品牌色**、一键导入/卸载模板。**[了解 AI 风格克隆 →](https://autoclip.tv/features/style-cloner/)** |
| **36 款视觉模板 & GSAP 动效** | 5 款内置 + **31 款热更新爆款模板**（含 **14 款品牌变量旗舰模板**、**5 款本机 ONNX 3D 人像后置景深模板**，以及 **2 款 GSAP 重锤/流光动效旗舰** `重锤动效` 与 `流光卡片`）。在线浏览 **[模板库](https://autoclip.tv/templates/)**。 |
| **6 路直播回放** | 首页独立 **直播回放** 入口，覆盖 **OBS Studio、Twitch、YouTube、Kick、Discord 与其他本地录像**。 |
| **OBS 下播自动接管** | 页内配置 OBS WebSocket（`4455`），无损裁剪（`-c copy`）并自动衔接出片队列。 |
| **游戏高光引擎** | 泛化游戏高光识别，支持 **8 秒+** 独立短高光片段，视觉/OCR 预算更紧凑。 |
| **原位切换平台重做** | 统一可播放成片卡，一键切换目标平台重做且保留既有成片。 |
| **20 国语言** | 桌面 UI、系统托盘与 README 全面支持 20 种语言，支持阿拉伯语 RTL 字幕。 |

### ✦ AI 风格克隆与品牌变量模板

> **克隆一次，永远复用。** 把你刷到的任何爆款 Shorts / 抖音 / 小红书风格变成自己的本机永久模板，一键套用品牌色与字号，从此每条切片都是你的专属视觉风格。**[查看专题介绍与实测案例 →](https://autoclip.tv/features/style-cloner/)**

<table width="100%">
<tr>
<td align="center" valign="top" width="52%">
<img src="../images/v1.6/style-cloner-bar.png" alt="AutoClip 风格选择栏：品牌变量调节、AI 克隆风格与模板包导入"><br>
<em>36 款视觉模板 · 品牌色 / 字号 / 3D 景深实时微调 · ✦ 克隆风格 &amp; .zip 导入</em>
</td>
<td align="center" valign="top" width="48%">
<img src="../images/v1.6/style-cloner-modal.png" alt="AutoClip AI 风格克隆弹窗"><br>
<em>拖入参考视频 → 用当前视频实时预览 → 打包 .zip 永久复用与分享</em>
</td>
</tr>
</table>

<details>
<summary>📸 应用界面截图（5 张）</summary>

<table width="100%">
<tr>
<td align="center" valign="top" width="50%">
<img src="../images/v1.6/zh-01-home.jpg" alt="首页三大入口：链接导入、文件导入、直播回放"><br>
<em>首页 —— 链接导入、文件导入与直播回放</em>
</td>
<td align="center" valign="top" width="50%">
<img src="../images/v1.6/zh-02-replays-obs.jpg" alt="直播回放 6 路渠道选择"><br>
<em>直播回放 —— 6 路渠道选择</em>
</td>
</tr>
<tr>
<td align="center" valign="top" width="50%">
<img src="../images/v1.6/zh-03-replays-obs-settings.jpg" alt="OBS Studio WebSocket 页内连接设置"><br>
<em>OBS Studio WebSocket 页内设置</em>
</td>
<td align="center" valign="top" width="50%">
<img src="../images/v1.6/zh-04-replays-twitch.jpg" alt="Twitch 回放与本地录像导入"><br>
<em>Twitch 回放快捷入口与本地录像导入</em>
</td>
</tr>
<tr>
<td align="center" valign="top" colspan="2">
<img src="../images/v1.6/zh-05-result-card.jpg" width="75%" alt="统一成片卡与一键发布"><br>
<em>成片卡 —— 保留渠道来源归属、竖屏取景、字幕与一键下载 / 发布 / 重做</em>
</td>
</tr>
</table>

</details>

---

## 真实成片

点击截图或 **▶ 播放** 直接观看 AutoClip 渲染的完整成片；下方语言指成片烧录字幕语言。

### 竖版 · 访谈与播客

<table width="100%">
<tr>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/gates-ezra/01.mp4?v=2026-10-01g"><img src="../images/demos/gates-ezra-01.jpg" width="180" alt="Bill Gates"></a><br>
<strong>Bill Gates</strong><br>
访谈式 · 抖音 · 中文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/gates-ezra/01.mp4?v=2026-10-01g">▶ 播放 1:01</a> · <a href="https://www.youtube.com/watch?v=A_156w0aYtU">原片</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/ai-labs-debate/01.mp4?v=2026-10-01g"><img src="../images/demos/ai-labs-debate-01.jpg" width="180" alt="AI Experts Debate"></a><br>
<strong>AI Experts Debate</strong><br>
访谈式 · Shorts · 英文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/ai-labs-debate/01.mp4?v=2026-10-01g">▶ 播放 1:25</a> · <a href="https://www.youtube.com/watch?v=OhOmLqR5nN4">原片</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/robbins-36months/01.mp4?v=2026-10-01g"><img src="../images/demos/robbins-36months-01.jpg" width="180" alt="Tony Robbins"></a><br>
<strong>Tony Robbins</strong><br>
满屏播客 · 抖音 · 中文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/robbins-36months/01.mp4?v=2026-10-01g">▶ 播放 1:45</a> · <a href="https://www.youtube.com/watch?v=DuRcrbP3kag">原片</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/garfield-poehler/01.mp4?v=2026-10-01g"><img src="../images/demos/garfield-poehler-01.jpg" width="180" alt="Andrew Garfield × Amy Poehler"></a><br>
<strong>Garfield × Poehler</strong><br>
满屏播客 · Shorts · 英文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/garfield-poehler/01.mp4?v=2026-10-01g">▶ 播放 1:01</a> · <a href="https://www.youtube.com/watch?v=OJV8AaWCxQQ">原片</a>
</td>
</tr>
</table>

### 横版 · 保留原画幅

<table width="100%">
<tr>
<td align="center" valign="top" width="50%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/luyu-tongliya/01.mp4?v=2026-10-01g"><img src="../images/demos/luyu-tongliya-01.jpg" width="360" alt="佟丽娅 × 鲁豫"></a><br>
<strong>佟丽娅 × 鲁豫</strong> · 16:9 · B 站 · 中文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/luyu-tongliya/01.mp4?v=2026-10-01g">▶ 播放 1:41</a> · <a href="https://www.bilibili.com/video/BV1qheu6kEFV/">原片</a>
</td>
<td align="center" valign="top" width="50%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/altman-uses-ai/01.mp4?v=2026-10-01g"><img src="../images/demos/altman-uses-ai-01.jpg" width="360" alt="Sam Altman"></a><br>
<strong>Sam Altman</strong> · 16:9 · B 站 · 中文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/altman-uses-ai/01.mp4?v=2026-10-01g">▶ 播放 2:02</a> · <a href="https://www.youtube.com/watch?v=jZh55CQwSh8">原片</a>
</td>
</tr>
</table>

<details>
<summary>查看更多 10 条真实成片</summary>

<table width="100%">
<tr>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/neumann-doac/01.mp4?v=2026-10-01g"><img src="../images/demos/neumann-doac-01.jpg" width="180" alt="Adam Neumann"></a><br>
<strong>Adam Neumann</strong><br>
满屏播客 · TikTok · 英文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/neumann-doac/01.mp4?v=2026-10-01g">▶ 播放 0:59</a> · <a href="https://www.youtube.com/watch?v=IQ4JVWdj4Q0">原片</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/luyu-xiaoqi/02.mp4?v=2026-10-01g"><img src="../images/demos/luyu-xiaoqi-02.jpg" width="180" alt="小奇 × 鲁豫"></a><br>
<strong>小奇 × 鲁豫</strong><br>
访谈式 · 抖音 · 中文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/luyu-xiaoqi/02.mp4?v=2026-10-01g">▶ 播放 0:50</a> · <a href="https://www.bilibili.com/video/BV1ighy6AEPz/">原片</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/luyu-guokeyu/01.mp4?v=2026-10-01g"><img src="../images/demos/luyu-guokeyu-01.jpg" width="180" alt="郭柯宇 × 鲁豫"></a><br>
<strong>郭柯宇 × 鲁豫</strong><br>
访谈式 · 抖音 · 中文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/luyu-guokeyu/01.mp4?v=2026-10-01g">▶ 播放 1:11</a> · <a href="https://www.bilibili.com/video/BV1LDYV6HEXR/">原片</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/dafoe-hot-ones/01.mp4?v=2026-10-01g"><img src="../images/demos/dafoe-hot-ones-01.jpg" width="180" alt="Willem Dafoe"></a><br>
<strong>Willem Dafoe</strong><br>
满屏播客 · TikTok · 英文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/dafoe-hot-ones/01.mp4?v=2026-10-01g">▶ 播放 1:07</a> · <a href="https://www.youtube.com/watch?v=YqugY2zTIoI">原片</a>
</td>
</tr>
<tr>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/tim-luoyonghao/01.mp4?v=2026-10-01g"><img src="../images/demos/tim-luoyonghao-01.jpg" width="180" alt="TIM × 罗永浩"></a><br>
<strong>TIM × 罗永浩</strong><br>
访谈式 · 抖音 · 中文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/tim-luoyonghao/01.mp4?v=2026-10-01g">▶ 播放 1:05</a> · <a href="https://www.bilibili.com/video/BV1B5xkzPEhx/">原片</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/jensen-dwarkesh/01.mp4?v=2026-10-01g"><img src="../images/demos/jensen-dwarkesh-01.jpg" width="180" alt="Jensen Huang"></a><br>
<strong>Jensen Huang</strong><br>
访谈式 · 小红书 · 中文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/jensen-dwarkesh/01.mp4?v=2026-10-01g">▶ 播放 1:17</a> · <a href="https://www.youtube.com/watch?v=Hrbq66XqtCo">原片</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/karpathy-dwarkesh/01.mp4?v=2026-10-01g"><img src="../images/demos/karpathy-dwarkesh-01.jpg" width="180" alt="Andrej Karpathy"></a><br>
<strong>Andrej Karpathy</strong><br>
访谈式 · 抖音 · 中文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/karpathy-dwarkesh/01.mp4?v=2026-10-01g">▶ 播放 0:43</a> · <a href="https://www.youtube.com/watch?v=lXUZvyajciY">原片</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/apple-a20/01.mp4?v=2026-10-01g"><img src="../images/demos/apple-a20-01.jpg" width="180" alt="A20 Pro"></a><br>
<strong>A20 Pro</strong><br>
访谈式 · 小红书 · 中文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/apple-a20/01.mp4?v=2026-10-01g">▶ 播放 2:00</a> · <a href="https://www.bilibili.com/video/BV1e4Y96FEaJ/">原片</a>
</td>
</tr>
<tr>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/stallone-nyt/01.mp4?v=2026-10-01g"><img src="../images/demos/stallone-nyt-01.jpg" width="180" alt="Sylvester Stallone"></a><br>
<strong>Sylvester Stallone</strong><br>
访谈式 · 抖音 · 中文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/stallone-nyt/01.mp4?v=2026-10-01g">▶ 播放 1:39</a> · <a href="https://www.youtube.com/watch?v=ccs-B_nTfZs">原片</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/mrbeast-colin-samir/01.mp4?v=2026-10-01g"><img src="../images/demos/mrbeast-colin-samir-01.jpg" width="180" alt="MrBeast"></a><br>
<strong>MrBeast</strong><br>
满屏播客 · TikTok · 英文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/mrbeast-colin-samir/01.mp4?v=2026-10-01g">▶ 播放 1:42</a> · <a href="https://www.youtube.com/watch?v=9IQ_ldV9z_A">原片</a>
</td>
<td></td>
<td></td>
</tr>
</table>

</details>

更多 16+ 完整成片、封面与文案请见 **[官网案例库 →](https://autoclip.tv/cases/)**，欢迎[投稿你的成片](https://github.com/zhouxiaoka/autoclip/discussions/new?category=show-and-tell)。原片版权归原作者，仅作效果展示。

---

<a id="quick-start"></a>

## 快速开始

| 使用场景 | 推荐方式 | 环境要求 |
| :--- | :--- | :--- |
| **桌面端（最省心）** | 前往 [Releases](https://github.com/zhouxiaoka/autoclip/releases/latest) 下载 `.dmg` / `-setup.exe` | Apple Silicon macOS 或 Windows 10/11 x64（内置 Python 与 FFmpeg） |
| **AI Agent / CLI / MCP** | `uvx autoclip-mcp` 或 `npx skills add zhouxiaoka/autoclip` | Python 3.10+（推荐 3.11）与 FFmpeg |
| **自建 Web / Linux / Intel Mac** | `docker compose up -d --build` | Docker 与 Compose v2 |

### 1. 桌面端

1. 前往 **[GitHub Releases](https://github.com/zhouxiaoka/autoclip/releases/latest)** 下载最新安装包（Apple Silicon macOS 选 `aarch64.dmg`，Windows 选 `x64-setup.exe`），已内置便携 Python 与 FFmpeg。
2. 打开 **设置**，选择云端模型服务商（或启动 Ollama / LM Studio），测试连接后保存；也可以免 Key 直接点 **先看自带示例** 体验。
3. 贴入链接、拖入本地文件，或切到 **直播回放** 连接 OBS / 导入录像，选好发布平台点 **生成**。

> **第一次上手？** 直接看 **[2 分钟桌面版图文动图指南 →](../QUICKSTART.md)**（含安装防拦截、复制 Key 自动填入与出片操作动图，无需付费代配置）。

> 安装包均在公开 GitHub Actions（`Desktop Build`）构建，支持通过 `build-provenance.json` 校验 SHA-256。**macOS（Apple Silicon）**已通过 Apple Developer ID 签名与 Apple 公证，拖入「应用程序」后可直接双击打开；**Windows x64** 目前尚未签名，若弹出 SmartScreen 请点**更多信息 → 仍要运行**。详见 **[代码签名与校验说明](../../CODE_SIGNING.md)**（Windows 签名进度见 [#119](https://github.com/zhouxiaoka/autoclip/issues/119)）。

### 2. CLI 与 MCP（Claude Code、Codex、OpenCode 与脚本）

```bash
uvx autoclip-mcp
pip install autoclip-mcp
npx skills add zhouxiaoka/autoclip

autoclip --version
autoclip produce talk.mp4 --srt talk.srt --platform tiktok --portrait-style podcast --json
autoclip outputs PROJECT_ID --export-kits
```

<details>
<summary>离线 Wheel、源码安装与 MCPB 打包</summary>

```bash
# Install from a downloaded CLI/MCP release ZIP wheel
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install --force-reinstall --no-deps autoclip_mcp-*-py3-none-any.whl

# Or install from source
python -m pip install --no-deps .
```

离线安装 `.whl` 时请保留原始文件名（不要改短或重命名，否则 `pip` 会报 `Invalid wheel filename`）。

如需本地构建 MCPB 包而不发布，运行 `python scripts/pack_mcpb.py`（不自动执行 `smithery mcp publish`）。

</details>


### 3. Docker / Web

```bash
git clone https://github.com/zhouxiaoka/autoclip.git
cd autoclip
cp env.example .env
mkdir -p data logs uploads
docker compose up -d --build
```

浏览器打开 `http://localhost:3000`（后端 API 文档在 `http://localhost:8000/docs`）。绑定挂载权限与自定义域名配置见 [Docker 指南](../DOCKER.md)。

---

## 实测耗时与费用

在 Apple Silicon Mac 上实测（文本模型费用按 `qwen-plus` 用量估算，不含云端语音识别与 AI 生图，实际账单以服务商为准）：

| 输入条件 | 原片素材 | 耗时与产出 | 估算文本模型费用 |
| :--- | :--- | ---: | ---: |
| **自带作者字幕** | Jensen Huang · 1h 43m（英 → 小红书） | **7.5 分钟 / 10 条** | **¥0.09** |
| **无字幕（本地 Whisper）** | TIM × 罗永浩 · 2h 52m（中 → 抖音） | 29.5 分钟 / 10 条 | ¥0.20 |

---

## 特别感谢 ❤️

<p>
  <a href="https://modelgo.ai/?utm_source=autoclip&amp;utm_medium=sponsorship&amp;utm_content=readme&amp;campaign_id=autoclip&amp;ad_group_id=readme"><img src="../sponsors/modelgo-banner-zh.jpg" alt="ModelGo" width="100%"></a>
</p>

<p>感谢 <a href="https://modelgo.ai/?utm_source=autoclip&amp;utm_medium=sponsorship&amp;utm_content=readme&amp;campaign_id=autoclip&amp;ad_group_id=readme"><strong>ModelGo</strong></a> 对本项目的旗舰赞助！<strong>ModelGo</strong> 是面向开发者、团队和企业的一站式 AI 模型聚合平台，提供 Claude、GPT、Gemini、DeepSeek 等热门模型和图片、语音、视频最新多模态模型。兼容 OpenAI 和 Anthropic 协议，服务可用性 <strong>99.99%</strong>，并提供 7×24 小时技术支持。调用费用逐笔可查，提供可视化看板，支持预算与消费上限管理。</p>

<p>🎁 通过<a href="https://modelgo.ai/?utm_source=autoclip&amp;utm_medium=sponsorship&amp;utm_content=readme&amp;campaign_id=autoclip&amp;ad_group_id=readme"><strong>专属链接注册</strong></a>即享 <strong>6 折 DeepSeek V4.1 Flash</strong>，首次充值最高可享 <strong>25 美元奖励</strong> · <a href="../MODELGO_SETUP.md">接入教程</a></p>

<table>
  <tr>
    <td align="center" width="140">
      <a href="https://metaso.cn/minimax-h3/?s=autoclip"><img src="../sponsors/metaso.png" alt="秘塔科技 MetaSota" width="96"></a><br>
      <a href="https://metaso.cn/minimax-h3/?s=autoclip"><strong>秘塔科技</strong></a>
    </td>
    <td>
      <strong>视频生成 API｜秘塔科技</strong><br>
      <strong>【MiniMax H3】</strong>视频生成1分钱一秒，我们准备了8000张GPU支撑服务：<strong>768P 低至 0.01 元/秒</strong>，<strong>1080P 低至 0.016 元/秒</strong>。支持直出 30 秒视频、API 兼容 OpenAI 协议、ComfyUI，比本地部署还便宜。<br>
      <strong>【HappyWan】</strong>限时折扣：<strong>5.8折</strong>！<br>
      🎁 通过 <a href="https://metaso.cn/minimax-h3/?s=autoclip"><strong>autoclip专属链接注册</strong></a>，即可领取赠送额度及专属优惠。
    </td>
  </tr>
  <tr>
    <td align="center" width="140">
      <a href="https://cogfoundry.ai/?from=autoclip"><img src="../sponsors/cogfoundry.png" alt="CogFoundry" width="84"></a><br>
      <a href="https://cogfoundry.ai/?from=autoclip"><strong>CogFoundry</strong></a>
    </td>
    <td>
      <strong>CogFoundry</strong> 是一家位于新加坡的生产级 AI 执行平台，支持开发者与团队通过单一密钥，一站式接入主流文本、图像、视频与音频模型，并内置队列与限流调度能力，致力于将 AI 能力转化为可复用、可预期的稳定产出。<br>
      🎁 <strong>AutoClip 用户专属福利：</strong>点击<a href="https://cogfoundry.ai/?from=autoclip"><strong>专属链接注册</strong></a>即可获赠 <strong>$1 新人体验金</strong>；叠加限时首发优惠（Launch Offer），还可享<strong>首充加赠 5%</strong>、<strong>0% 平台费</strong>、<strong>无最低充值门槛</strong>。
    </td>
  </tr>
  <tr>
    <td align="center" width="140">
      <a href="https://go.apimart.ai/tw-autoclip"><img src="../sponsors/apimart.png" alt="APIMart" width="88"></a><br>
      <a href="https://go.apimart.ai/tw-autoclip"><strong>APIMart</strong></a>
    </td>
    <td>
      感谢 <strong>APIMart</strong> 赞助了本项目！<strong>APIMart</strong> 是专注 AI 图片/视频生成的低价 API 平台，GPT-Image-2 低至 <strong>$0.006/张</strong>，1 美元可出图 <strong>160+</strong> 张。图片、视频一套异步 API 通吃，提交任务拿 ID、回调取结果，跑批万张不超时、换模型不改代码。按量付费、无月费，通过此<a href="https://go.apimart.ai/tw-autoclip">注册链接</a>注册即可开用。
    </td>
  </tr>
  <tr>
    <td align="center" width="140">
      <a href="https://www.shengsuanyun.com/?from=AutoClip"><img src="../sponsors/shengsuanyun.png" alt="胜算云" width="88"></a><br>
      <a href="https://www.shengsuanyun.com/?from=AutoClip"><strong>胜算云</strong></a>
    </td>
    <td>
      感谢 <strong>胜算云（SSY Cloud）</strong> 赞助了本项目！<strong>胜算云</strong> 是一站式 AI 模型聚合路由平台，一个 API Key 即可调用主流语言、视觉、图像与视频大模型，完全兼容 OpenAI 接口，AutoClip 已内置预设地址，开箱即用。通过此 AutoClip 专属<a href="https://www.shengsuanyun.com/?from=AutoClip">注册链接</a>注册即可获得 <strong>5 元体验余额</strong>。
    </td>
  </tr>
</table>

### 开源基础设施与工具支持

感谢以下开源与初创支持计划为 AutoClip 提供研发、质量门禁、文档与全球化基础设施支持：

<table>
  <tr>
    <td align="center" width="166">
      <a href="https://sentry.io/for/open-source/"><img src="../sponsors/oss/sentry.svg" alt="Sentry" width="40" height="40"></a><br>
      <a href="https://sentry.io/for/open-source/"><strong>Sentry</strong></a><br>
      <sub>错误与崩溃监控</sub>
    </td>
    <td align="center" width="166">
      <a href="https://posthog.com/"><img src="../sponsors/oss/posthog.svg" alt="PostHog" width="40" height="40"></a><br>
      <a href="https://posthog.com/"><strong>PostHog</strong></a><br>
      <sub>产品遥测与分析</sub>
    </td>
    <td align="center" width="166">
      <a href="https://www.cloudflare.com/"><img src="../sponsors/oss/cloudflare.svg" alt="Cloudflare" width="40" height="40"></a><br>
      <a href="https://www.cloudflare.com/"><strong>Cloudflare</strong></a><br>
      <sub>网络、DNS 与 R2</sub>
    </td>
    <td align="center" width="166">
      <a href="https://mintlify.com/"><img src="../sponsors/oss/mintlify.svg" alt="Mintlify" width="40" height="40"></a><br>
      <a href="https://mintlify.com/"><strong>Mintlify</strong></a><br>
      <sub>多语言文档平台</sub>
    </td>
    <td align="center" width="166">
      <a href="https://docsearch.algolia.com/"><img src="../sponsors/oss/algolia.svg" alt="Algolia" width="40" height="40"></a><br>
      <a href="https://docsearch.algolia.com/"><strong>Algolia</strong></a><br>
      <sub>DocSearch 站内检索</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="166">
      <a href="https://crowdin.com/project/autoclip"><img src="../sponsors/oss/crowdin.svg" alt="Crowdin" width="40" height="40"></a><br>
      <a href="https://crowdin.com/project/autoclip"><strong>Crowdin</strong></a><br>
      <sub>20 语种本地化协作</sub>
    </td>
    <td align="center" width="166">
      <a href="https://www.coderabbit.ai/"><img src="../sponsors/oss/coderabbit.svg" alt="CodeRabbit" width="40" height="40"></a><br>
      <a href="https://www.coderabbit.ai/"><strong>CodeRabbit</strong></a><br>
      <sub>AI PR 代码审查</sub>
    </td>
    <td align="center" width="166">
      <a href="https://snyk.io/"><img src="../sponsors/oss/snyk.svg" alt="Snyk" width="40" height="40"></a><br>
      <a href="https://snyk.io/"><strong>Snyk</strong></a><br>
      <sub>CI 依赖与代码安全</sub>
    </td>
    <td align="center" width="166">
      <a href="https://about.codecov.io/"><img src="../sponsors/oss/codecov.svg" alt="Codecov" width="40" height="40"></a><br>
      <a href="https://about.codecov.io/"><strong>Codecov</strong></a><br>
      <sub>测试覆盖率守护</sub>
    </td>
    <td align="center" width="166">
      <a href="https://github.com/features/copilot"><img src="../sponsors/oss/githubcopilot.svg" alt="GitHub Copilot" width="40" height="40"></a><br>
      <a href="https://github.com/features/copilot"><strong>GitHub Copilot</strong></a><br>
      <sub>开源维护者研发支持</sub>
    </td>
  </tr>
</table>

---

## 常见问题

<details>
<summary>需要付费或 API Key 吗？</summary>

软件免费开源（MIT）。云端分析、云端转写与 AI 封面使用你自己的 API Key，按服务商计费（本地文字封面默认免费）；使用 Ollama / LM Studio 无需云端 Key。直发投稿使用你自己的 B 站或 [Upload-Post](https://www.upload-post.com) 账号。

</details>

<details>
<summary>我的视频会上传吗？</summary>

剪辑与渲染都在本机完成。云端分析仅发送字幕文本；视觉模型仅发送抽帧图片；云端转写会上传音频。搭配本地模型 + Whisper / SenseVoice 可全程离线。统计与崩溃报告可在设置中关闭，详见 [隐私说明](../PRIVACY.md)。

</details>

<details>
<summary>什么视频效果最好？</summary>

播客、访谈、讲座、课程与游戏直播回放（OBS / Twitch / YouTube / Kick / Discord）。带作者字幕的素材最快；无字幕可使用本地 Whisper / SenseVoice 或云端转写。游戏画面或少对话直播建议开启支持视觉的模型。

</details>

<details>
<summary>为什么没有生成片段？</summary>

先看失败阶段：字幕/转写、模型连通、FFmpeg、磁盘空间或平台时长要求（YouTube 长视频要求 ≥180 秒，短视频请选 Shorts / TikTok / 抖音 / B 站）。仍无法解决请附 `autoclip --version`、系统、模型与脱敏日志提 Issue，或先查看 [已知问题 (#96)](https://github.com/zhouxiaoka/autoclip/issues/96)。

</details>

[完整排错指南](../FAQ.md) · [已知问题](https://github.com/zhouxiaoka/autoclip/issues/96)

---

<a id="documentation"></a>

## 文档

| 主题 | 指南 |
| :--- | :--- |
| 安装与首次出片 | **[2 分钟动图快速上手](../QUICKSTART.md)** · [安装指南](../USER_INSTALLATION_GUIDE.md) |
| 自部署与 Agent | [Docker](../DOCKER.md) · [CLI 与 MCP](../CLI_AND_MCP.md) · [Agent Skill](../../skills/autoclip/SKILL.md) · [OpenCode](../OPENCODE.md) |
| 模型与排错 | [多模型配置](../MULTI_LLM_PROVIDER_GUIDE.md) · [常见问题](../FAQ.md) |
| 版本与隐私 | [更新日志](../../CHANGELOG.md) · [路线图](../ROADMAP.md) · [社区看板](../COMMUNITY_BOARD.md) · [隐私说明](../PRIVACY.md) |
| 专题研究 | [什么决定播放量](../research/2026-10-what-drives-views/article-zh.md) · [English](../research/2026-10-what-drives-views/article-en.md) |
| 参与贡献与翻译 | [贡献指南](../../CONTRIBUTING.md) · [多语言说明](../i18n.md) |

## 参与贡献

欢迎提交修复、出片样例、使用反馈和翻译改进。如果 AutoClip 帮到了你，欢迎给项目一个 ⭐ Star。

- **提问与交流：** [GitHub Discussions](https://github.com/zhouxiaoka/autoclip/discussions) · [第一次出片问答](https://github.com/zhouxiaoka/autoclip/discussions/128) · [分享想法](https://github.com/zhouxiaoka/autoclip/discussions/129)
- **报告故障：** 使用 [Issue 模板](https://github.com/zhouxiaoka/autoclip/issues/new/choose)，附上系统、版本、所选模型、复现步骤与已脱敏日志
- **合作联系：** [christine_zhouye@163.com](mailto:christine_zhouye@163.com)

个人维护，回复时间不固定，不提供即时客服或一对一部署服务。

![Star History](https://api.star-history.com/svg?repos=zhouxiaoka/autoclip&type=Date)

基于 FastAPI、React、Tauri、FFmpeg、yt-dlp、Whisper 与 FunASR 构建。[MIT License](../../LICENSE)。
