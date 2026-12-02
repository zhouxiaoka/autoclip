<!-- mcp-name: io.github.zhouxiaoka/autoclip-mcp -->

<div align="center">

<img src="../../src-tauri/icons/128x128.png" alt="AutoClip" width="76" height="76">

# AutoClip

### 开源、本地优先的 AI 视频创作工作站 —— 从数小时原片到爆款成片，或一键无损直通剪映 / PR / 达芬奇。

**绝不锁死创作者的开源 OpusClip 替代品** —— 一键 **✦ 克隆爆款风格**、打磨 **黄金前 3 秒 Hook**、在 **三栏桌面精剪工作台** 微调切点与构图、**无损直写剪映 / CapCut 草稿或导出 Premiere / 达芬奇 / Final Cut Pro 工程**，还能让 **Claude Code &amp; Cursor** 用一句话帮你剪片。零订阅费，素材不离本机，MIT 开源。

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
  <a href="https://autoclip.tv/#download"><img src="../images/download-button.svg" alt="下载 AutoClip" width="248" height="55"></a>&nbsp;&nbsp;
  <a href="https://trendshift.io/repositories/25801"><img src="https://trendshift.io/api/badge/repositories/25801" alt="AutoClip — GitHub Trending" width="250" height="55"></a>
</p>
<!-- hero-cta:end -->

<br>

<p>
  <a href="https://autoclip.tv/"><strong>官网</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://docs.autoclip.tv/cn/introduction"><strong>文档站</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://autoclip.tv/features/studio-nle/"><strong>精剪工作台 &amp; 剪映/NLE 导出（新）</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://autoclip.tv/features/style-cloner/"><strong>AI 克隆风格</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://autoclip.tv/templates/"><strong>36 套模板画廊</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://autoclip.tv/features/game-streams/"><strong>直播回放</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://autoclip.tv/cases/"><strong>成片案例</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="#quick-start"><strong>快速上手</strong></a>
  &nbsp;&middot;&nbsp;
  <a href="https://github.com/zhouxiaoka/autoclip/issues/new/choose"><strong>反馈 Issues</strong></a>
</p>

<p>
  <a href="../../README.md">English</a> · <strong>简体中文</strong> · <a href="README-ZH-TW.md">繁體中文</a> · <a href="README-JA.md">日本語</a> · <a href="README-KO.md">한국어</a> · <a href="README-ES.md">Español</a> · <a href="README-PT.md">Português</a> · <a href="README-RU.md">Русский</a> · <a href="README-FR.md">Français</a> · <a href="README-ID.md">Bahasa Indonesia</a> · <a href="README-TR.md">Türkçe</a> · <a href="README-VI.md">Tiếng Việt</a> · <a href="README-DE.md">Deutsch</a> · <a href="README-IT.md">Italiano</a> · <a href="README-PL.md">Polski</a> · <a href="README-TH.md">ไทย</a> · <a href="README-NL.md">Nederlands</a> · <a href="README-UK.md">Українська</a> · <a href="README-HI.md">हिन्दी</a> · <a href="README-AR.md">العربية</a>
</p>

<br>

<p>
  ⭐ <em>完全免费、MIT 开源、零订阅月费 —— 支持 <strong>Sign in with ChatGPT 免 Key 登录</strong>、<strong>Ollama 100% 离线免费</strong> 或自带云端密钥。如果帮你省下大量剪片时间，欢迎点个 Star！</em>
</p>

<!-- top-sponsors:start -->
<table width="100%">
  <tr>
    <td align="center" width="50%">
      <a href="https://go.apimart.ai/tw-autoclip"><img src="../sponsors/apimart.png" alt="APIMart" width="64"></a><br>
      <a href="https://go.apimart.ai/tw-autoclip"><strong>APIMart</strong></a><br>
      <sub>低成本 AI 生图与视频 API · GPT-Image-2 低至 $0.006/张</sub>
    </td>
    <td align="center" width="50%">
      <a href="mailto:christine_zhouye@163.com?subject=AutoClip%20Sponsor%20%2F%20Provider%20Partnership"><strong>赞助 / 模型商合作</strong></a><br>
      <sub>将你的 AI API 或创作者工具展示给全球 AutoClip 用户（支持云端动态接入，无需等客户端发版）。<br><a href="mailto:christine_zhouye@163.com">christine_zhouye@163.com</a></sub>
    </td>
  </tr>
</table>
<!-- top-sponsors:end -->

</div>

---

## 全景产品演示

<p align="center">
  <a href="https://autoclip.tv/assets/video/autoclip-v1.6-tour.mp4">
    <img src="../images/v1.6/autoclip-v1.6-tour-poster.jpg" alt="观看 AutoClip 全景功能演示" width="100%">
  </a><br>
  <em>▶ <a href="https://autoclip.tv/assets/video/autoclip-v1.6-tour.mp4"><strong>点击播放 1080p 完整演示（47 秒）</strong></a> — 三栏精剪工作台 · Hook Studio 黄金前 3 秒 · 剪映/PR/达芬奇/FCPX 无损导出 · 原片时间线 · MCP Agent 一句话出片</em>
</p>

## 工作流一览

AI 在本机自动完成 80% 粗活，你随时接管并掌控最后 20%，全程无云端锁定。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="../images/v1.6/creator-flow-zh-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="../images/v1.6/creator-flow-zh-light.png">
    <img src="../images/v1.6/creator-flow-zh-light.png" alt="AutoClip 四步本地创作闭环：任意素材导入 → AI 挑片与克隆风格 → Studio 桌面精剪 → 多端直出无锁定" width="100%">
  </picture>
</p>

---

## 核心功能实机 Showcase（2026 最新高热原片真跑）

### 1. 三栏 Studio 精剪工作台 &amp; 项目结果页「原片时间线」

> **AI 做粗剪，你来定精修。** 左侧可折叠草稿栏、底部连续多镜头虚拟时间轴（拖拽修剪、`S` 键分割、一键去停顿、撤销/重做、1.5s 自动保存）、舞台直拖水平取景与右侧五合一检查器。**[查看工作台文档 →](https://docs.autoclip.tv/cn/workflows/studio-workbench)**

<p align="center">
  <img src="../images/v1.6/workbench-dario-en.gif" alt="AutoClip 三栏 Studio 精剪工作台实操动图" width="100%"><br>
  <em>实拍案例：Anthropic CEO Dario &amp; Daniela Amodei（42 分钟访谈）— 12 条 AI 挑片、36 套旗舰风格、连续多镜头时间轴与实时预览。</em>
</p>

<table width="100%">
<tr>
<td align="center" valign="top" width="50%">
<img src="../images/v1.6/source-timeline-dario-zh.jpg" alt="项目结果页原片时间线"><br>
<em><strong>原片时间线</strong> — 按 42:05 原片等比例尺纵览每条切片位置，点击秒跳毫秒切入点核对上下文。</em>
</td>
<td align="center" valign="top" width="50%">
<img src="../images/v1.6/workbench-dario-zh.jpg" alt="三栏精剪工作台中文界面"><br>
<em><strong>完整 20 语本地化界面</strong> — 中文/英文/日韩/阿语 RTL 无缝切换，右侧单栏掌控画面、字幕、开场与包装。</em>
</td>
</tr>
</table>

---

### 2.「开场 · 黄金前 3 秒」Hook Studio

> **黄金前 3 秒留住每一位观众。** 一键生成 3 种不同切入角度的开场大字（**反常识 / 数据结果 / 悬念提问**），多选即可批量存为 A/B 测试草稿；独立打开 **高光原声前置** 开关，试听并把片中最炸金句前置到 `0:00` 做冷开场（导出 NLE 自动写入 `[HOOK]` 标记）。

<p align="center">
  <img src="../images/v1.6/hook-studio-musk-en.gif" alt="Hook Studio 黄金前 3 秒动态演示（Elon Musk 访谈）" width="100%"><br>
  <em>实拍案例：Elon Musk 最新访谈 — 基于真实台词生成 3 角度开场大字、多选批量创建版本 + 0:00 前置 4.3 秒高能原声冷开场。</em>
</p>

---

### 3. 原生剪辑工程无损导出（剪映 · CapCut · Premiere · 达芬奇 · Final Cut Pro · EDL）

> **告别云端黑盒锁死。** 在导出弹窗切换 **导出剪辑工程**，无损保留全部切点、画幅构图、同步 SRT 字幕与 `[HOOK]` 标记 —— 桌面端支持**一键直写本机剪映专业版 / CapCut 草稿目录**，零手动导入！**[查看 NLE 导出指南 →](https://docs.autoclip.tv/cn/workflows/nle-export)**

<p align="center">
  <img src="../images/v1.6/nle-export-garry-en.gif" alt="原生 NLE 无损工程导出动图（Garry Tan YC 访谈）" width="100%"><br>
  <em>实拍案例：YC CEO Garry Tan 访谈 — 秒级无损导出剪映专业版、CapCut、Premiere Pro / 达芬奇（XML）、Final Cut Pro（FCPXML 1.10）与 EDL。</em>
</p>

---

### 4. ✦ AI 克隆风格、品牌色记忆（Brand Kit）与 36 套旗舰模板

> **克隆一次，永远复用。** 丢入任意喜欢的爆款参考视频，~60 秒提取字体、配色、动效与 3D 景深生成本地 `.zip` 模板包 —— 直接用**你自己的视频渲染 3 秒实拍预览**、自然语言多轮微调、一键保存 **Brand Kit 品牌色**；内置 **36 套旗舰模板**（含 **5 套本地 ONNX 3D 穿人景深模板** 与 **2 套 GSAP 动效标杆** `kinetic_slam_pro` / `cinema_card_motion`）。**[体验 AI 克隆风格 →](https://autoclip.tv/features/style-cloner/)** · **[浏览 36 套模板画廊 →](https://autoclip.tv/templates/)**

<table width="100%">
<tr>
<td align="center" valign="top" width="52%">
<img src="../images/v1.6/style-cloner-bar.png" alt="AutoClip 模板选择栏与品牌变量"><br>
<em>36 套模板 · 单行实时调节品牌色 / 字号 / 3D 景深 · 一键 ✦ 克隆风格与 .zip 导入</em>
</td>
<td align="center" valign="top" width="48%">
<img src="../images/v1.6/style-cloner-modal.png" alt="AI 克隆风格弹窗"><br>
<em>丢入参考片 → 自有素材 3 秒实拍预览 → 自然语言微调并导出 .zip</em>
</td>
</tr>
</table>

---

### 5. 直播回放 6 大渠道 &amp; OBS 下播自动剪

> 专属 **直播回放** 入口支持 **OBS Studio、Twitch、YouTube、Kick、Discord 与本地录像**。连接 OBS WebSocket（`4455`）优先无损裁剪（`-c copy`）、下播自动排队出片，搭配 YuNet 主播摄像头 ROI 自动分屏/画中画模板。**[查看直播回放指南 →](https://autoclip.tv/features/game-streams/)**

<p align="center">
  <img src="../images/v1.6/autoclip-v1.6-demo.gif" alt="AutoClip 直播回放与 OBS 自动出片演示" width="100%"><br>
  <em>首页 → 6 大直播回放源 → OBS WebSocket 设置 → Twitch 导入 → 带字幕成片与一键发布。</em>
</p>

<details>
<summary>📸 更多直播回放中文界面截图（5 张）</summary>

<table width="100%">
<tr>
<td align="center" valign="top" width="50%">
<img src="../images/v1.6/zh-01-home.jpg" alt="首页：链接导入、文件批量队列与直播回放"><br>
<em>首页 — 链接、批量文件队列与直播回放</em>
</td>
<td align="center" valign="top" width="50%">
<img src="../images/v1.6/zh-02-replays-obs.jpg" alt="直播回放 6 大渠道"><br>
<em>直播回放 — 6 大直播渠道</em>
</td>
</tr>
<tr>
<td align="center" valign="top" width="50%">
<img src="../images/v1.6/zh-03-replays-obs-settings.jpg" alt="OBS Studio WebSocket 内联配置"><br>
<em>OBS Studio WebSocket 内联配置</em>
</td>
<td align="center" valign="top" width="50%">
<img src="../images/v1.6/zh-04-replays-twitch.jpg" alt="Twitch 回放导入"><br>
<em>Twitch 回放与本地录像导入</em>
</td>
</tr>
<tr>
<td align="center" valign="top" colspan="2">
<img src="../images/v1.6/zh-05-result-card.jpg" width="75%" alt="带来源记录的成片结果卡片"><br>
<em>成片结果卡 — 9:16 构图、字幕与一键下载 / 发布 / 重做</em>
</td>
</tr>
</table>

</details>

---

### 6. 零门槛 AI 接入 &amp; 开箱即用的 MCP Agent 生态

> **没有 API Key 也能立刻用！** 支持 **ChatGPT 订阅（Beta）** 一键免 Key 登录（系统钥匙串 / Windows DPAPI 加密）、**Ollama 100% 离线免费**，也支持用 **Claude Code / Cursor / Codex** 一句话扫描 3 小时 OBS 录屏出 5 条 Shorts（支持**零 API Key 拆步出片** `prepare_media` + `render_from_plan`、`list_recordings` 与 5 套内置配方）。**[AI 接入文档 →](https://docs.autoclip.tv/cn/providers)** · **[MCP &amp; Agent 文档 →](https://docs.autoclip.tv/cn/mcp)**

<table width="100%">
<tr>
<td align="center" valign="top" width="50%">
<img src="../images/v1.6/mcp-agent-terminal.jpg" alt="Claude Code 一句话调用 autoclip-mcp 剪辑 OBS 录屏"><br>
<em><strong>开箱即用 MCP Agent</strong> — 在 Claude Code / Cursor / Codex 中一句话完成 OBS 录屏高光剪辑。</em>
</td>
<td align="center" valign="top" width="50%">
<img src="../images/v1.6/siwc-chatgpt-zh.jpg" alt="AutoClip 设置页 Sign in with ChatGPT 免 Key 登录"><br>
<em><strong>ChatGPT 订阅免 Key 登录</strong> — 直接用现有订阅，或切换 Ollama 离线 / 20+ 云端服务商。</em>
</td>
</tr>
</table>

---

## 真实成片播放墙

点击任意缩略图或 **▶ 播放** 查看 AutoClip 真实导出的完整成片。

<table width="100%">
<tr>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/jensen-dwarkesh/01.mp4?v=2026-10-01g"><img src="../images/demos/jensen-dwarkesh-01.jpg" width="180" alt="黄仁勋"></a><br>
<strong>黄仁勋（Jensen Huang）</strong><br>
访谈 · 小红书 · 中文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/jensen-dwarkesh/01.mp4?v=2026-10-01g">▶ 播放 1:17</a> · <a href="https://www.youtube.com/watch?v=Hrbq66XqtCo">原片</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/tim-luoyonghao/01.mp4?v=2026-10-01g"><img src="../images/demos/tim-luoyonghao-01.jpg" width="180" alt="影视飓风 TIM × 罗永浩"></a><br>
<strong>TIM × 罗永浩</strong><br>
访谈 · 抖音 · 中文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/tim-luoyonghao/01.mp4?v=2026-10-01g">▶ 播放 1:05</a> · <a href="https://www.bilibili.com/video/BV1B5xkzPEhx/">原片</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/karpathy-dwarkesh/01.mp4?v=2026-10-01g"><img src="../images/demos/karpathy-dwarkesh-01.jpg" width="180" alt="Andrej Karpathy"></a><br>
<strong>Andrej Karpathy</strong><br>
访谈 · 抖音 · 中文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/karpathy-dwarkesh/01.mp4?v=2026-10-01g">▶ 播放 0:43</a> · <a href="https://www.youtube.com/watch?v=lXUZvyajciY">原片</a>
</td>
<td align="center" valign="top" width="25%">
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/mrbeast-colin-samir/01.mp4?v=2026-10-01g"><img src="../images/demos/mrbeast-colin-samir-01.jpg" width="180" alt="MrBeast"></a><br>
<strong>MrBeast</strong><br>
播客 · TikTok · 英文<br>
<a href="https://pub-3fb92949b9c2480b89feec5ec03f3540.r2.dev/cases/mrbeast-colin-samir/01.mp4?v=2026-10-01g">▶ 播放 1:42</a> · <a href="https://www.youtube.com/watch?v=9IQ_ldV9z_A">原片</a>
</td>
</tr>
</table>

前往 **[成片案例库 →](https://autoclip.tv/cases/)** 浏览全部 25+ 完整有声成片、封面与发布文案。原片版权归原作者所有。

---

<a id="quick-start"></a>

## 快速上手

| 使用方式 | 推荐安装命令 | 环境要求 |
| :--- | :--- | :--- |
| **桌面客户端（最省心）** | 前往 [autoclip.tv/#download](https://autoclip.tv/#download) 或 [Releases](https://github.com/zhouxiaoka/autoclip/releases/latest) 下载 `.dmg` / `-setup.exe` | Apple Silicon macOS 或 Windows 10/11 x64（已内置 Python 与 FFmpeg，20 语界面） |
| **AI Agent / CLI / MCP** | `/plugin marketplace add zhouxiaoka/autoclip` 或 `uvx autoclip-mcp` | Python 3.10+ 与 FFmpeg |
| **Docker / 私有部署** | `docker compose up -d --build` | Docker &amp; Compose v2 |

### 1. 桌面端 2 分钟出片

1. 从 **[autoclip.tv/#download](https://autoclip.tv/#download)** 下载最新安装包（macOS Apple Silicon 选 `aarch64.dmg`，Windows 选 `x64-setup.exe`）。
2. 打开 **设置 → 模型与供应商**，任选一种方式接入：
   - **ChatGPT 订阅（Beta）**：无需申请 API Key，一键登录
   - **Ollama / LM Studio**：100% 离线免费（自动兼容 `qwen3`/`qwen3.5` 思考标签）
   - **云端 API Key**：百炼、DeepSeek、Gemini、OpenAI 等 20+ 服务商
3. 贴入链接、批量拖入视频或切到 **直播回放**，点击 **开始制作**；出片后随时进 **三栏工作台** 精剪或一键直写 **剪映 / CapCut / PR / 达芬奇 / FCPX**。

> **第一次用？** 查看 **[2 分钟图文动图快速上手指南 →](https://docs.autoclip.tv/cn/quickstart)**（[GitHub 版](../QUICKSTART.md)）。

### 2. CLI &amp; MCP（Claude Code、Cursor、Codex、OpenCode）

```bash
# Claude Code — install skills + MCP server in one step
/plugin marketplace add zhouxiaoka/autoclip

# OpenAI Codex — install skills + MCP server
codex plugin marketplace add zhouxiaoka/autoclip && codex plugin add autoclip@autoclip

# Standalone MCP server / CLI
uvx autoclip-mcp
pip install autoclip-mcp
npx skills add zhouxiaoka/autoclip

# Zero-API-key split workflow (let Claude Code / Cursor / Codex select clips directly)
autoclip ingest talk.mp4 --srt talk.srt --json
autoclip render PROJECT_ID --plan plan.json
```

<details>
<summary>离线 Wheel 包、源码安装与 MCPB 打包</summary>

```bash
# Install from a downloaded CLI/MCP release ZIP wheel
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install --force-reinstall --no-deps autoclip_mcp-*-py3-none-any.whl

# Or install from source
python -m pip install --no-deps .
```

离线安装请保留原始 `.whl` 文件名（勿改名，否则 `pip` 会报 `Invalid wheel filename`）。

如需本地构建 MCPB 包但不自动发布，请运行 `python scripts/pack_mcpb.py`（切勿自动执行 `smithery mcp publish`）。

</details>
完整配置与 5 套内置配方见 **[在线 MCP 指南](https://docs.autoclip.tv/cn/mcp)**（[GitHub 中文指南](../CLI_AND_MCP.md)）。

### 3. Docker 私有部署

```bash
git clone https://github.com/zhouxiaoka/autoclip.git
cd autoclip
cp env.example .env
mkdir -p data logs uploads
docker compose up -d --build
```
浏览器访问 `http://localhost:3000` 即可使用（详见 [Docker 部署文档](https://docs.autoclip.tv/cn/docker)）。

---

## 实测参考

Apple Silicon Mac 实测（LLM 费用按 `qwen-plus` 估算，不含云端转写与 AI 生图）：

| 素材类型 | 原片 | 耗时与产出 | 预估 LLM 成本 |
| :--- | :--- | ---: | ---: |
| **自带字幕** | 黄仁勋访谈 · 1 小时 43 分（英 → 小红书） | **7.5 分钟 / 10 条成片** | **¥0.09** |
| **无字幕（本地 Whisper）** | 影视飓风 TIM × 罗永浩 · 2 小时 52 分（中 → 抖音） | 29.5 分钟 / 10 条成片 | ¥0.20 |

---

## 赞助商 ❤️

<table>
  <tr>
    <td align="center" width="140">
      <a href="https://go.apimart.ai/tw-autoclip"><img src="../sponsors/apimart.png" alt="APIMart" width="88"></a><br>
      <a href="https://go.apimart.ai/tw-autoclip"><strong>APIMart</strong></a>
    </td>
    <td>
      感谢 <strong>APIMart</strong> 赞助 AutoClip！<strong>APIMart</strong> 提供低成本 AI 生图与视频生成 API，GPT-Image-2 低至 <strong>$0.006/张</strong>，按量计费无月费 —— <a href="https://go.apimart.ai/tw-autoclip">立即注册体验</a>。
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

---

## 文档与社区

- **在线文档站（8 语）**：[https://docs.autoclip.tv/cn/introduction](https://docs.autoclip.tv/cn/introduction)
- **核心指南**：[三栏精剪与黄金前 3 秒](https://docs.autoclip.tv/cn/workflows/studio-workbench) · [剪映/PR/达芬奇无损导出](https://docs.autoclip.tv/cn/workflows/nle-export) · [✦ 克隆风格与 36 模板](https://docs.autoclip.tv/cn/workflows/style-cloner) · [ChatGPT 登录与模型接入](https://docs.autoclip.tv/cn/providers) · [MCP &amp; Agent 生态](https://docs.autoclip.tv/cn/mcp)
- **社区讨论**：[GitHub Discussions](https://github.com/zhouxiaoka/autoclip/discussions) · [提交 Issue](https://github.com/zhouxiaoka/autoclip/issues/new/choose) · [Crowdin 协助翻译](https://crowdin.com/project/autoclip)

![Star History](https://api.star-history.com/svg?repos=zhouxiaoka/autoclip&type=Date)

基于 FastAPI、React、Tauri、FFmpeg、yt-dlp、Whisper 与 FunASR 构建。[MIT 开源协议](../../LICENSE)。
