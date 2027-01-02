# 更新日志

本文档记录了AutoClip项目的所有重要变更。

格式基于 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.0.0/)，
项目遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [未发布]

_（本周尚无改动）_

## [1.8.6] - 2027-01-03

### 要点

#### English
- **AutoMotion Mode 2 & Zero-Drift `smart_concat`**: Adds transparent in-frame overlays inheriting V3 palette tokens with gesture avoidance, plus `0.0ms` A/V-drift `smart_concat` preserving `brand_outro` on Apple Silicon and Windows (24/30fps, zero DTS errors).
- **ChatGPT OAuth Rescue & Desktop UX**: Splits initial OAuth failures from session expiry (with Plus/Pro hints and one-click provider alternatives), adds a card brand-outro pill toggle, project Chromium install banner, and local Zernio/Upload-Post key precedence.
- **Zero-Pip CLI/MCP & Rendering**: Falls back to `uv pip` in `uvx`, adds `autoclip runtime install`, `autoclip-mcp --version`, and expanded `autoclip doctor`, and fixes ASS highlight tags plus portrait hook offsets.

#### 中文
- **AutoMotion Mode 2 浮层与零漂移极速拼接**：上线继承 V3 色板的画内透明图文浮层与手势避让，并在 Apple Silicon 与 Windows 实现带片尾 24/30fps 0.0ms 音画零漂移 `smart_concat`。
- **ChatGPT OAuth 救援与桌面交互**：区分首次失败与会话过期（Plus/Pro 标注与一键平替），新增卡片片尾开关、项目级渲染引擎横幅，并让本地发布密钥优先于环境变量。
- **CLI/MCP 免 pip 与渲染修复**：支持 `uvx` 回退 `uv pip`、新增 `autoclip runtime install`、`autoclip-mcp --version` 与 `doctor` 诊断，并修复 ASS 字幕标签与竖屏标题偏移。

### Fixes & Improvements

- **AutoMotion Phase 2 & Zero-Drift `smart_concat` (PR #1531, #1532, #1534, #1535, #1538)**:
  - Added AutoMotion Phase 2 Mode 2 (`overlay_transparent`) with V3 palette token inheritance, safe-zone projection, gesture/face avoidance, native V3 template passthrough, and tightened Tier-1 calibration (`#1532`, `#1534`, `#1535`, `#1538`).
  - Achieved Apple Silicon `h264_videotoolbox` `-bf 0` CFR parity and `24/30fps` `0.0ms` `av_diff` / zero non-monotonic DTS in `smart_concat` with `brand_outro` enabled (`#1531`, `#1534`, `#1535`, `#1538`).
- **ChatGPT OAuth, Result Cards & Publishing Key Precedence (PR #1528, #1529, #1541, #1542)**:
  - Clarified ChatGPT Plus/Pro eligibility, separated initial OAuth failures from session-expired prompts with alternative setup links, cleared stale pending `client_id` drafts, and added zero-PII OAuth diagnostics (`#1528`, `#1529`).
  - Added an inline brand-outro pill toggle on studio result cards (default enabled), surfaced a project-level `ChromiumMissingBanner`, added `WinError 5` settings retry, and ensured saved local Zernio/Upload-Post API keys override stale environment variables with UI override notices (`#1529`, `#1531`, `#1541`, `#1542`).
- **CLI / MCP, Rendering & Community Fixes (PR #1514, #1515, #1523, #1530, #1533, #1535)**:
  - Added `uv pip` fallback when `pip` is absent in `uvx`, exposed `autoclip-mcp --version` / `--help` and `autoclip runtime install`, enriched headless CLI defaults and `autoclip doctor --json` packaging/zero-key diagnostics, and expanded MCP telemetry (`#1530`, `#1533`, `#1535`).
  - Fixed plain portrait hook `y` offset (`#1514`), ASS override tag and line-break corruption in caption highlight coloring (`#1515`), and stale `init_database.py` startup docs (`#1523`).

## [1.8.5] - 2026-12-30

### 要点

#### English
- **V3 Bilingual Subtitles & Layout Architecture**: Adds symmetric bilingual semantic pagination (`fill.screens[]`), co-terminal SRT last-screen protection, mixed-script brand recognition, universal `9:16` / `16:9` layout collision solving (`ac-layout-solver.js`), and the `<3KB` `ac-template-v3.js` visual SDK backed by a 6-scenario real-render gate.
- **6–9× Faster AutoMotion (`smart_concat`) & 16:9 Support**: Replaces full re-encodes with native-FPS keyframe-aligned `smart_concat` (19–34s vs. ~191s), adds two-tier `schema_invalid` self-healing, preserves the 1.8s brand outro, wires CLI `trigger=auto` draining, and enforces remote kill-switch stops.
- **Zero-Downgrade Reliability, ASR & Editor Controls**: Fixes `chromium_missing` via Playwright `chrome-headless-shell` path detection plus one-click install/re-export cards, enables captions by default on `full_frame` and speech `visual-promo` (`tags_enabled=false`, zero double captions), adds an inline `brand_outro` card toggle, restores `#1463` editor controls, accelerates Apple Silicon Whisper MPS (`#1471`), adds ModelScope fallbacks (`#1492`, `#1499`) and SenseVoice punctuation fixes (`#1500`), improves Hindi title shaping (`#1411`), and adds viewer-timezone Creator Wrapped (`#1474`) plus anonymous PyPI MCP telemetry (`#1497`).

#### 中文
- **V3 语义双语字幕与模板统一架构**：上线对称语义双语分页引擎（`fill.screens[]` + 重叠 SRT 末屏保护 + 混排品牌词识别）、通用 `9:16` / `16:9` 避让求解器（`ac-layout-solver.js`）与 `<3KB` 纯视觉 SDK（`ac-template-v3.js`），并通过 6 场景真渲染门禁彻底消除双语堆叠、漏译、碎句与遮脸问题。
- **AutoMotion Phase 1 提速 6–9 倍并解锁 16:9 横屏**：升级无损关键帧对齐拼接引擎（`smart_concat`，9:16/16:9 实测 19–34s 对比此前 ~191s），新增双层 `schema_invalid` 自愈、完整保留 1.8s 品牌片尾、支持 CLI 自动排空、远程熔断开关真实停控后端及规范 `aspect` 埋点。
- **零降级出片、编辑器与多语种 ASR 跃升**：根治 `chromium_missing`（识别 Playwright `chrome-headless-shell` 并支持成片卡片原地一键安装重出）、`full_frame` 与口播 `visual-promo` 默认开启字幕且零蓝字冲突/零双层硬字幕、新增成片卡片内联 `brand_outro` 快捷开关、消除草稿保存 `422` 与预览解码失败、恢复 `#1463` 编辑器去停顿/标题开关并防空标题锁死；同步合入 Apple Silicon Whisper MPS 加速（`#1471`）、ModelScope 断网回退（`#1492`、`#1499`）、SenseVoice 句末标点修复（`#1500`）、印地语连写标题渲染（`#1411`）、Creator Wrapped 观者时区（`#1474`）及 PyPI MCP 匿名遥测（`#1497`）。

### Fixes & Improvements

- **V3 Subtitles & Template SDK (PR #1494, #1495, #1496, #1503, #1506)**:
  - Implemented symmetric bilingual semantic pager (`fill.screens[]`), `scene_geometry`, unified `build_overlay_fill`, co-terminal overlapping SRT protection, and mixed-script brand recognition (`#1494`, `#1503`, `#1506`).
  - Added universal `9:16` / `16:9` layout collision solver (`ac-layout-solver.js`), `ACTemplateV3` SDK (`ac-template-v3.js`), 6-scenario `verify-render` A1–A6 gate, and catalog V3 audit (`#1495`, `#1496`, `#1503`).
- **AutoMotion Phase 1 Performance & Reliability (PR #1441, #1481, #1486, #1488, #1489, #1491, #1504, #1507, #1512)**:
  - Added native-FPS GOP `smart_concat` splice engine, window-scoped captions, two-tier `schema_invalid` self-healing, `no_window` & `16:9` landscape support, `brand_outro` preservation, CLI `trigger=auto` drain before exit, remote kill-switch backend enforcement, and canonical `aspect` telemetry (`#1481`, `#1486`, `#1488`, `#1489`, `#1491`, `#1501`, `#1504`, `#1507`, `#1512`).
- **Zero-Downgrade Desktop, Editor & ASR Fixes (PR #1471, #1476, #1477, #1478, #1479, #1480, #1490, #1492, #1493, #1499, #1500, #1501, #1502, #1411, #1474, #1497)**:
  - Fixed `chromium_missing` by detecting Playwright ≥1.49 `chrome-headless-shell`, forwarding `executable_path`, and exposing an inline install & re-export CTA (`#1501`, `#1502`).
  - Enabled captions by default on `full_frame` and speech `visual-promo` with `tags_enabled=false`, fixed burned-caption double-layer regression, added inline `brand_outro` card toggle, eliminated 7ms draft save `422`s and preview decode errors, restored `#1463` editor controls with title-clear protection, and defaulted zero-key non-ZH previews to `youtube_shorts` (`#1477`, `#1480`, `#1490`, `#1501`, `#1502`, `#1504`, `#1512`).
  - Added Apple Silicon Whisper MPS + P-core threading (`#1471`), ModelScope fallback on Whisper/SenseVoice (`#1492`, `#1499`), SenseVoice trailing punctuation fix (`#1500`), Hindi title shaping (`#1411`), viewer-timezone Creator Wrapped (`#1474`), and build-stamped anonymous PyPI MCP PostHog telemetry (`#1497`).
  - Hardened backend reliability, Sentry F9/FB/FG/FE fixes, `#1470` MCP `stdin=DEVNULL`, proxy IPv6/fake-IP handling, `X-AutoClip-Token` non-Tauri blob auth, and thread-safe `sanitized_yt_env` (`#1442`, `#1446`, `#1449`, `#1458`, `#1460`, `#1476`, `#1478`, `#1481`).

## [1.8.4] - 2026-12-28

### 要点

#### English
- **Unified Dual-Aspect Style System**: Independent `9:16` portrait and `16:9` landscape style slots across the launcher, styles library, and editor—complete with aspect-scoped filtering, side-by-side platform thumbnails, a dual-direction showcase strip, and cloud 16:9 landscape templates.
- **Editor Draft & Export Sync Guard**: Clearly warns when `Export preview` is outdated after draft edits and offers one-click re-render before exporting or publishing so edits are always reflected in the final MP4.
- **Higher Render Reliability & Smarter Style Picks**: Prioritizes lightweight, high-reliability styles by default, tightens subject-matte & secondary-track timeouts, and hides AutoMotion controls on conflicting styles.

#### 中文
- **统一双画幅风格体系（`9:16` + `16:9`）**：首页启动器、风格库与编辑器全面支持竖屏与横屏独立风格槽位、按画幅联动的风格计数、并排双缩略图胶囊、双向单行展示带及云端 16:9 横屏模板。
- **编辑草稿与导出一致性保护**：在修改草稿后切换到「成片预览」时展示明确过期提示与一键应用重渲染，并在发布前防止直接使用未刷新渲染的旧成片导出。
- **更稳的推荐与 AutoMotion 出片体验**：默认推荐优先命中轻量高质感模板并降低高风险模板降级率，收敛抠像与副轨超时上限，并在冲突风格中自动屏蔽动态增强开关。

### Fixes & Improvements

- **Unified Dual-Aspect (`9:16` / `16:9`) Style System (PR #1403, #1416, #1417, #1421, #1425)**:
  - Passed normalized shot layout evidence on the edit clock to landscape HTML overlays (`#1403`).
  - Added independent `landscape_template` + `html_template` dual-aspect dispatch, aspect-aware `POST /template-recommend`, and safe incremental template catalog merging (`#1416`).
  - Unified portrait & landscape style selection across Home Launcher, Styles Library, and Studio Editor—featuring isolated `9:16`/`16:9` remembered templates, compact launcher platform pill with side-by-side dual thumbnails, dual-direction single-row showcase marquee, dual-tab dialog for mixed platforms, non-wrapping top-right `↓ Get` pill, and distinct 16:9 covers for built-in `editorial_landscape` / `classic_landscape` (`#1417`, `#1421`, `#1425`).
- **Stale Export Guard & AutoMotion Conflict Shield (Issue #1418; PR #1453)**:
  - Added stale-preview detection (`dirty` / `revision` mismatch) with a non-blocking **Apply edits** banner in `Export preview` and a guarded re-render modal before **Publish** (Fixes `#1418`).
  - Hid unsupported AutoMotion toggles in editor & output cards on conflicting styles.
- **T+24h Quality, Matte Timeouts & Telemetry Accuracy (PR #1452)**:
  - Down-weighted heavy matte styles in `template_matcher_v2` default picks, tightened `subject_matte` and secondary `back_entry` overlay timeouts, reported 6 fine-grained `downgrade_reason` values and accurate `automotion_beta_finished` telemetry, and resolved `PYTHON-FASTAPI-F3` / `PYTHON-FASTAPI-F6`.

### 修复与改进

- **统一双画幅（`9:16` / `16:9`）风格体系（PR #1403、#1416、#1417、#1421、#1425）**：
  - 向横屏 HTML 覆盖层在剪辑时钟上传递归一化构图/人物位置证据（`#1403`）。
  - 后端支持 `landscape_template` + `html_template` 双画幅无冲突派发、按画幅推荐 `POST /template-recommend` 及云端模板目录安全增量合并（`#1416`）。
  - 全面落地首页启动器、风格库与编辑器双画幅风格体验：独立横竖屏风格记忆、折叠平台胶囊并排双缩略图、双向单行作品展示带、混合画幅顶部双 Tab 弹窗、右上角单行不折行 `↓ 获取` 胶囊及内置 `editorial_landscape` / `classic_landscape` 真 16:9 封面（`#1417`、`#1421`、`#1425`）。
- **导出过期保护与冲突模板屏蔽（Issue #1418；PR #1453）**：
  - 在草稿修改未重渲染时于「成片预览」提示过期并提供一键重渲染入口，点击「发布」前弹窗确认或先刷新渲染，避免导出未包含最新编辑的旧成片（修复 `#1418`）。
  - 在冲突模板上自动隐藏不可用的 AutoMotion 增强按钮。
- **推荐降权、抠像超时隔离与遥测准确性修复（PR #1452）**：
  - 降低重度抠像模板自动推荐权重、收敛 `subject_matte` 与副轨超时保护、完善 6 类 `downgrade_reason` 与 `automotion_beta_finished` 真实遥测口径，并根治 `PYTHON-FASTAPI-F3` / `PYTHON-FASTAPI-F6`。

## [1.8.3] - 2026-12-25

### 要点

#### English
- **AutoMotion Beta**: Automatically enhances your top pick in the background (`Top 1 / All / Off` in Preferences), adds one-click optional component install on cards & Settings, keeps your original clip untouched, and always publishes/exports your selected variant.
- **Chinese & Multilingual Publishability**: Chinese projects now default to clean full-bleed `classic`/`interview_zh` styling with accurate `1080×1920` subtitles and Simplified punctuation; adds instant deduplicated **Refresh Batch** & 5 angle quick-picks plus stronger Editorial v2 hooks & `cinema` pacing.
- **Editor & Import Fixes**: Fixes headline space deletion, prevents wrapped quote truncation, clearly separates link blocking from AI errors with 1-click local upload fallback, and includes recent failure context in feedback.

#### 中文
- **AutoMotion Beta 首版**：默认自动为首推片段做动态视觉增强（偏好设置支持切换 `Top 1 / All / Off`），支持卡片与设置页原地一键安装可选增强组件，保留片尾且原片零改写，发布/导出严格所见即所发。
- **中文与多语言成片质量跃升**：中文默认切为干净 `classic`/`interview_zh` 满屏构图、`blur` 精确 `1080×1920` 硬字幕与 Whisper 自动简体标点；新增复用字幕秒级「换一批」与 5 视角快捷切入，强化 Editorial v2 开场抓手与 `cinema` 英文断句。
- **实用修复**：修复标题输入框空格吞字、防折行引语截断；清晰区分 YouTube 链接风控并提供一键本地上传入口及 30 分钟最近失败反馈上下文。

### Fixes & Improvements

- **AutoMotion Beta (First Release) (PR #1343, #1360, #1363–#1369, #1371, #1377–#1379, #1384, #1385, #1387, #1391, #1396, #1397, #1406, #1407, #1409, #1410)**:
  - Enabled default `top1` background auto-enhancement (configurable via `Top 1 / All / Off` in Preferences), luminous 3-layer Apple Intelligence aura + 4-act sweep reveal, continuous polling while queued (`pending_ids`) without UI gaps, and direct variant switcher.
  - Added sanitized optional enhancement runtime status, one-click in-place `framing/packaging` installation with auto-resume (`#1409`, `#1410`), permanent **Optional Enhancement Components** entry in Settings, faithful WYSIWYG export/ZIP/publish for active enhanced MP4, preserved 1.8s brand outro, untouched source clip, and previous enhanced version retention when re-runs fail.
- **Publishability P0/P1 Quality & Speed (PR #1380, #1392–#1395, #1398, #1402, #1405)**:
  - Switched Chinese default produce styling to clean `classic`/`interview_zh` full-bleed `crop` (`SAR 1:1`, exact `1080×1920` blurred portrait hard-subtitled clips), prioritized Shanghai COS mirrors, set `editorial` 10–12 char rhythm, and added Whisper `auto` Simplified Chinese punctuation injection.
  - Added subtitle-reusing `POST /rescreen` with instant deduplicated **Refresh Batch** and 5 angle quick-picks (eliminating `409/422` conflicts), Editorial v2 2–3s Hook-first ranking + Chinese natural headline polish, and `cinema` English phrase splitting + safe duo wide-shot zoom.
  - Added publish-intent, AutoMotion win-rate, watch-completion, and rescreen telemetry; stopped unsolicited browser clipboard reads on focus (`#1376`).
- **User Feedback Fixes (Issues #1375, #1388, #1399; PR #1386, #1389, #1410)**:
  - Fixed spaces being stripped while typing in `EditorInspector` headline input (Fixes `#1375`, PR `#1386`).
  - Prevented wrapped multi-row `payoff_quote` from truncating the final word in Editorial v2 (Fixes `#1388`, PR `#1389`).
  - Distinguished `source_blocked` (YouTube anti-bot) from AI provider failures with one-click local upload fallback (`/?source=file`) and attached 30-minute recent failure context in Settings feedback (Fixes `#1399`, PR `#1410`).

### 修复与改进

- **AutoMotion Beta 首版上线（PR #1343、#1360、#1363–#1369、#1371、#1377–#1379、#1384、#1385、#1387、#1391、#1396、#1397、#1406、#1407、#1409、#1410）**：
  - 默认启用 `top1` 后台自动增强（偏好设置支持 `Top 1 / All / Off`），上线 3 层 Apple Intelligence 光晕与四幕扫光揭晓、防轮询断档机制与版本切换器。
  - 卡片原地一键安装缺失 `framing/packaging` 组件并自动续跑、设置页常驻「可选增强组件」、发布与 ZIP 导出严格所见即所发、保留 1.8s 品牌片尾、原片零改写，且重跑失败时保留旧增强版。
- **Publishability P0/P1 成片质量与效率提升（PR #1380、#1392–#1395、#1398、#1402、#1405）**：
  - 中文默认推荐切换为干净 `classic`/`interview_zh` 满屏 `crop`（精确 `1080×1920 / SAR 1:1` 与 `blur` 硬字幕校准）、上海 COS 镜像优先、`editorial` 10–12 字节奏及 Whisper `auto` 简体标点注入。
  - 新增复用字幕秒级排重 `POST /rescreen`（「换一批」+ 5 视角快捷切入，根治 `409/422` 冲突）、Editorial v2 开场 2–3s Hook-First 排序与中文自然标题打磨、`cinema` 英文短语切句与双人远景安全放大，并新增发布意愿 / 胜率 / 播完率 / 重筛遥测与聚焦剪贴板静默修复（`#1376`）。
- **用户反馈修复（Issue #1375、#1388、#1399；PR #1386、#1389、#1410）**：
  - 修复 `EditorInspector` 标题输入框空格被吞问题（修复 `#1375`，PR `#1386`）。
  - 修复 Editorial v2 跨行 `payoff_quote` 截断最后一个词的问题（修复 `#1388`，PR `#1389`）。
  - 明确区分 YouTube `source_blocked` 与 AI 服务商故障，提供一键上传本地视频（`/?source=file`）及设置页反馈自动携带 30 分钟最近失败上下文（修复 `#1399`，PR `#1410`）。

## [1.8.2] - 2026-12-23

### 要点

#### English
- **Single-Core Output Quality Architecture (`ShotFramingSolver`, `SpeechUnit`, `SelectionBudget`)**: introduces unified single-core shot framing (auto `fit` for two-shot, extreme close-up, Chinese slide, and corner PiP screencast demos; `crop` for solo close-ups without stale cross-shot position drift), sentence-level `SpeechUnit` subtitle boundaries (pre-cut dangling-word cleanup, English phrase-level paging, `[music]`/`[laughter]` noise-tag stripping), explicit multi-platform `SelectionBudget` scheduling, and unified `FrameCompositionProtocol`
- **3x–8x Faster Dense-Animation Rendering & Packaging Parity**: adds adaptive dense-animation frame quantization (`podcast_dark` and continuous animated overlays speed up 3x–8x at SSIM `1.000000` with zero concurrency downgrade), dual top/bottom face + caption avoidance on `classic` opening hook cards, CLI standalone `title`/`hook` passthrough + fresh-data-dir catalog auto-sync, `editorial_landscape` English word spacing, and measured layered cutaway hooks (`#1329`, `#1332`, `#1333`, `#1336`, `#1338`–`#1340`, `#1342`, `#1346`, `#1355`, `#1356`)
- **Welcome Conversion & Setup UX**: adds cached `setupNeeded` route state, a 24-poster deduplicated dual-row style curtain wall on the welcome screen, and fixes Gemini 409 / `reason=provider` / LM Studio setup blockers (`#1331`, `#1334`)
- **Windows Stability & Issue Fixes (`#1330`, `#1341`, `PYTHON-FASTAPI-5Z` / `EG`)**: prevents false Rust watchdog kills across active `analyze/screening/subtitle/download/render` stages, caps `load_cv2` threads, offloads 18 sync DB routes off the event loop to keep `/health` responsive, persists `shutdown_kind`/`crash_diag`, retries Windows reserved-port `WinError 10013` binds (`#1357`), repairs Windows external browser login launch via Tauri ACL + native `open_external_url` fallback + WebView2 `window.open` fix (`#1330` / `#1354`), and replaces retired OpenAI/Gemini presets (`gpt-6-luna`, `gpt-image-2.5-flare`, `gpt-transcribe`, `gemini-3.5-flash-lite`) (`#1341` / `#1353`)

#### 中文
- **成片质量底座重构（`ShotFramingSolver` / `SpeechUnit` / `SelectionBudget`）**：落地单核取景求解器（双人全景、超近景、中文幻灯片与录屏角落画中画自动 `fit`，单人特写 `crop`，彻底消除跨镜头位置记忆误裁）、`SpeechUnit` 单核字幕边界协议（清理切口前孤词与 `[music]`/`[laughter]` 舞台噪声标签、英文短语级分页与句子级收口）、`SelectionBudget` 多平台并发选段调度及 `FrameCompositionProtocol` 统一几何协议
- **模板包装对齐与密集动画渲染提速 3×–8×**：自适应密集动画帧量化将 `podcast_dark` 等连续动画模板耗时压降 3×–8×（`314.5s → 38.4s`、4 并发 zero 降级、SSIM `1.000000`）；新增 `classic` 开场钩子卡避额头/下巴与字幕的上下双避让；CLI 独立渲染透传 `title`/`hook` 并支持新数据目录自动同步 372 套远程目录；修复英文 `editorial_landscape` 单词粘连与角标断句（`#1329`、`#1332`、`#1333`、`#1336`、`#1338`–`#1340`、`#1342`、`#1346`、`#1355`、`#1356`）
- **首屏转化与配置引导优化**：首页缓存 `setupNeeded` 状态并上线 24 张离线不重复海报的双排风格墙种草，消除 Gemini 409 / `reason=provider` / LM Studio 报错阻断（`#1331`、`#1334`）
- **Windows 稳定性根治与公开 Issue 修复（`#1330`、`#1341`、`PYTHON-FASTAPI-5Z` / `EG`）**：Rust 看门狗放行全活跃阶段心跳、`load_cv2` 线程封顶、18 条同步 DB 路由改线程池防止 `/health` 饿死、透传 `shutdown_kind`/`crash_diag` 并重试 `WinError 10013` 保留端口冲突（`#1357`）；修复 Windows 桌面端外部浏览器拉起（Tauri ACL + 原生 `open_external_url` 兜底 + WebView2 `window.open()` 修复 + 21 语言复制登录链接，`#1330` / `#1354`）；替换已下线 OpenAI/Gemini 模型预设为 `gpt-6-luna` / `gpt-image-2.5-flare` / `gpt-transcribe` / `gemini-3.5-flash-lite`（`#1341` / `#1353`）；豁免与本仓零关联的 `Pillow 13.0.0` `ImageMath` CVE（`CVE-2026-137940`）

### Fixes & Improvements

- **Output Quality Engine & Render Speed (PR #1328, #1329, #1332, #1333, #1336, #1338, #1339, #1340, #1342, #1346, #1355, #1356)**:
  - Unified framing (`ShotFramingSolver` with corner PiP demo detection), `SpeechUnit` sentence/phrase boundaries, `SelectionBudget`, `FrameCompositionProtocol`, measured layered cutaway hooks, per-PNG framerate/timebase declarations, and adaptive dense-animation quantization (`podcast_dark` up to 8.2x faster at SSIM 1.000000).
  - Forwarded CLI standalone `title`/`hook` to HTML templates, auto-synced remote template catalogs on clean data dirs, fixed `classic` dual face/caption avoidance, and resolved `editorial_landscape` English word gluing & subtitle pacing.
- **Home Conversion & Onboarding UX (PR #1331, #1334)**:
  - Cached `setupNeeded` across route transitions, added a 24-card deduplicated welcome template curtain wall, and cleared Gemini 409 / `reason=provider` / LM Studio probe issues.
- **Windows Resilience, External Auth & Model Presets (PR #1353, #1354, #1357; Issues #1330, #1341)**:
  - Fixed `PYTHON-FASTAPI-5Z` watchdog kills and `PYTHON-FASTAPI-EG` `WinError 10013` port bind failures by tracking active pipeline stage heartbeats, capping `load_cv2` threads, moving 18 sync DB handlers to threadpools, persisting `shutdown_kind`/`crash_diag`, and retrying transient Windows port collisions (`#1357`).
  - Repaired external browser OAuth/login opening on Windows desktop with Tauri ACL permissions, native `open_external_url`, WebView2 `window.open` handling, and 21-locale copy-link fallback (Fixes `#1330`, PR `#1354`).
  - Upgraded deprecated OpenAI/Gemini model presets to `gpt-6-luna`, `gpt-image-2.5-flare`, `gpt-transcribe`, and `gemini-3.5-flash-lite` (Fixes `#1341`, PR `#1353`).
  - Added scoped `pip-audit` ignore for `Pillow 13.0.0` `CVE-2026-137940` (`PIL.ImageMath` integer overflow, zero `ImageMath` usage across codebase) until upstream patched Pillow ships.

### 修复与改进

- **单核质量底座、包装一致性与渲染提速（PR #1328、#1329、#1332、#1333、#1336、#1338–#1340、#1342、#1346、#1355、#1356）**：
  - 统一 `ShotFramingSolver`（含角落画中画识别）、`SpeechUnit` 字幕边界、`SelectionBudget` 预算调度、`FrameCompositionProtocol` 协议、多帧覆盖时基声明及密集动画自适应量化提速。
  - 打通 CLI `title`/`hook` 透传与新数据目录自动同步、修复 `classic` 开场卡双避让与英文 `editorial_landscape` 粘连。
- **首屏转化与配置流程（PR #1331、#1334）**：
  - 上线双排 24 海报模板墙与 `setupNeeded` 路由缓存，解决 Gemini 409 / LM Studio 错误码映射问题。
- **Windows 稳定性、外部浏览器拉起与模型预设升级（PR #1353、#1354、#1357；Issue #1330、#1341）**：
  - 修复 Windows 看门狗误杀（`PYTHON-FASTAPI-5Z`）与保留端口绑定冲突（`PYTHON-FASTAPI-EG` / `WinError 10013`），加固 `/health` 心跳并发与 `crash_diag` 诊断留存（`#1357`）。
  - 修复 Windows 外部浏览器拉起与 WebView2 `window.open()` 失效并补齐 21 语言复制链接兜底（修复 `#1330` / `#1354`）；替换已下线模型预设为 `gpt-6-luna`、`gpt-image-2.5-flare`、`gpt-transcribe`、`gemini-3.5-flash-lite`（修复 `#1341` / `#1353`）；为暂无上游修复版本的 `Pillow 13.0.0` `CVE-2026-137940` 添加定向 `pip-audit` 豁免。

## [1.8.1] - 2026-12-21

### 要点

#### English
- **Live Remote Style Previews & Reliable Smart Recommendations**: proxies and caches remote style preview videos locally for smooth playback without opening `/styles`, suppresses cold-start empty-source recommendation timeouts, and restores unified `v2` template recommendations & 4 flywheel telemetry attributes
- **16:9 Landscape HTML Rendering & 9/9 Typography / Framing Fixes**: unlocks the 16:9 HTML template engine (`editorial_landscape`), keeps plain-hook text crisp without face overlap or opening-subtitle duplication, auto-fits extreme close-ups, trims cross-cut boundary words, and tightens English/landscape caption paging
- **Security Hardening & Dependency CVE Cleanup**: blocks DNS rebinding via strict Host allowlist across all modes, enforces opaque API key masking (`••••••••`), adds catalog SHA-256 & zip-slip guards, locks yt-dlp index allowlists, pins Actions SHAs, and clears High/Critical production CVEs
- **Resilient LLM Failover, Windows Stability & Multi-Platform UX Polish**: adds per-stage LLM circuit breakers, job call caps, and 404 endpoint failovers; retries transient Windows file locks (`WinError` 5/32/33); filters noise in Sentry; and polishes multi-platform hint bars & copy across 21 locales

#### 中文
- **远程风格预览直出与稳定智能选款**：本地代理并缓存远程模板预览视频，无需安装或进入 `/styles` 即可流畅悬停播放；消除首页空源冷启动 `/studio/template-recommend` 超时，并打通 `subscribeStyle` 选款联动与 4 项飞轮埋点
- **16:9 横屏 HTML 模板引擎与 9/9 排版/构图/字幕修复**：解锁横屏 HTML 渲染链路与 `editorial_landscape` 基准模板，修复大标题遮脸、片头重复字幕、特写过近裁切、切口前孤词越界与英文/横屏长字幕换行分页，并与零 Key CLI 主引擎对齐降级告警
- **安全边界加固与高危依赖清零**：全模式强制严格 `Host` 白名单拦截 DNS 重绑定攻击，设置页密钥读回强制不透明掩码（`"••••••••"`），补齐模板目录 SHA-256 / Zip-Slip 防护、yt-dlp 更新源白名单与 Actions SHA 锁定，清理生产依赖 High/Critical CVE 并启用阻断式审计
- **LLM 熔断容错、Windows 锁重试与多端体验打磨**：新增阶段级熔断器、单任务调用上限与 404 坏端点快速故障切换；加固 Windows 瞬态文件锁（`WinError` 5/32/33）重试与 `source_unreadable` 降噪过滤；优化详情页多平台提示条排版并清理 21 种语言中的内部术语

### Fixes & Improvements

- **Remote Preview Proxy, V2 Recommendation & Flywheel Fixes (PR #1323, #1324)**:
  - Proxied and cached remote `preview.mp4` style assets via `GET /api/v1/studio/templates/{slug}/assets/preview.mp4`, retried transient Windows file locks (`WinError` 5/32/33), and filtered `source_unreadable` noise in Sentry (`#1323`).
  - Stopped empty-source cold-start `v2` recommendation requests/timeouts on Home, applied `v2` recommendations cleanly via `subscribeStyle`, and synced 4 flywheel telemetry attributes (`#1324`).
- **16:9 Landscape Templates, Typography, Framing & Subtitles (PR #1309, #1310, #1311, #1314, #1321)**:
  - Unlocked the 16:9 landscape HTML template engine (`editorial_landscape`), aligned zero-key CLI render parity with the main engine, fixed plain-hook typography & opening-subtitle duplication, and surfaced `template_downgrade` / `framing_runtime_missing` warnings (`#1309`, `#1310`, `#1311`, `#1321`).
  - Auto-fit extreme close-up framing (`#1321`), trimmed cross-cut boundary words in `slice_srt` and `draft_lines` while preserving tiny fallback cues (`#1314`), and fixed English/landscape caption line-width paging (`#1311`).
- **Security Hardening, Dependency Audit & LLM Resilience (PR #1313, #1318, #1319, #1320)**:
  - Enforced strict Host allowlist across all modes to block DNS rebinding (`403 host_not_allowed`) (`#1313`); enforced opaque API key masking (`"••••••••"`), catalog SHA-256 / zip-slip validation, yt-dlp index allowlists, and Actions SHA pins (`#1318`).
  - Cleared production High/Critical CVEs (upgrading `mcp`/`aiohttp`, migrating JWT to PyJWT/native `cryptography`), dropped unused deps, and made prod dependency audits blocking (`#1319`); added per-stage LLM circuit breakers, job call caps, and 404 bad-endpoint failover (`#1320`).
- **UI & 21-Locale Polish (PR #1315)**:
  - Refined multi-platform hint bar spacing/width on project detail views and removed internal terminology across all 21 UI locales (`#1315`).

### 修复与改进

- **远程预览代理、V2 智能选款与 Windows 重试（PR #1323、#1324）**：
  - 为未安装远程风格提供 `GET /api/v1/studio/templates/{slug}/assets/preview.mp4` 本地代理与缓存，补充 Windows 瞬态文件锁（`WinError` 5/32/33）重试及 Sentry `source_unreadable` 过滤（`#1323`）。
  - 修复冷启动空源触发 `/studio/template-recommend` 超时问题，通过 `subscribeStyle` 落地 V2 选款应用并同步 4 项飞轮埋点属性（`#1324`）。
- **16:9 横屏 HTML 模板、字幕与构图修复（PR #1309、#1310、#1311、#1314、#1321）**：
  - 解锁 16:9 横屏 HTML 模板引擎与 `editorial_landscape` 基准模板（`#1310`）；对齐零 Key 与主引擎渲染，修复纯字幕钩子排版、片头重复字幕并透出模板降级与构图运行时告警（`#1309`、`#1311`、`#1321`）。
  - 修复极端特写自动适配防遮挡（`#1321`）、`slice_srt`/`draft_lines` 切口边缘孤词越界（`#1314`）及英文/横屏长字幕折行分页问题（`#1311`）。
- **安全加固、生产依赖清零与 LLM 熔断容错（PR #1313、#1318、#1319、#1320）**：
  - 全模式强制严格 `Host` 白名单防 DNS 重绑定（`403 host_not_allowed`）（`#1313`）；配置读取强制不透明掩码（`"••••••••"`）、目录包 SHA-256 / Zip-Slip 防护、yt-dlp 更新源白名单与 Actions SHA 固定（`#1318`）。
  - 清理生产环境 High/Critical 依赖漏洞并启用阻断式审计 CI（`#1319`）；新增阶段级 LLM 熔断、单任务调用上限与 404 坏端点快速故障切换（`#1320`）。
- **多平台提示条与 21 语种文案打磨（PR #1315）**：
  - 优化项目详情页多平台提示条间距与宽度，并清理全部 21 种语言中的内部预览术语（`#1315`）。

## [1.8.0] - 2026-12-20

### 要点

#### English
- **Zero-Key 30s Own-Video Style Preview & Landscape Screening Room**: try any style on the first 30 seconds of your own local video before configuring an API key, with face-aware landscape framing and an optical screening room preview
- **Framed Luxury Share Cards, Creator Wrapped & Style Deep-Links**: share framed monochrome summary cards with QR codes, explore your Creator Wrapped milestones, and open shared styles directly via `autoclip://style/...` deep-links
- **300+ Weekly-Updated Style Library & Smart V2 Matching**: browse an architecture built to scale across 300+ continuously updated styles with smart beat-level matching (`narrative_beats`), discovery slots, full 64-char style recommendation routing, and progressive catalog loading
- **99%+ Pipeline Reliability, Style Clone Resilience & Smooth Windows Previews**: recovers automatically from missing preset models, encoder timeouts, and unreadable inputs (`source_unreadable`), adds local visual fallback + one-click local CTA for Style Clone, and prioritizes MP4 previews on Windows WebView2
- **Strict Opt-In Privacy, Local Fonts & Locale-Aware Defaults**: keeps both analytics and failure diagnostics strictly opt-in (off by default with zero outbound media or logs), removes external Google Fonts links in favor of bundled local fonts, hardens local auth/file boundaries, and adapts default publish targets by locale

#### 中文
- **免 Key 试出自己视频前 30 秒与横屏防裁切放映厅**：无需先配 API Key，即可用自己的本地视频前 30 秒真实试用任意风格效果，支持横屏防裁脸保留与 V4 光学放映厅沉浸预览
- **静谧奢华装裱分享卡、创作年度总结与直达链接**：全新装裱感单色分享卡与扫码卡片、Creator Wrapped 创作统计总览，以及支持冷启动缓存的 `autoclip://style/...` 风格直达 Deep-Link
- **300+ 持续周更风格库与 V2 智能选款引擎**：面向千级规模重构的云端风格目录与渐进加载体验，升级 V2 本地风格匹配、`narrative_beats` 叙事节拍协议、完整 64 字符动态选款与 12.5% 冷启动探索推荐位
- **99%+ 出片稳定性、Style Clone 韧性与 Windows 流畅预览**：自动修复预设模型 404、补齐编码兜底超时与 2GB 磁盘保护、`source_unreadable` 坏源精准归因；Style Clone 新增本地视觉规则兜底与一键切换本地视频；Windows WebView2 优先加载 MP4 预览
- **严格 Opt-In 诊断隐私、本地化字体与安全边界加固**：默认双关诊断与遥测（零外发日志或视频片段），彻底移除 Google Fonts 外链改用本地字体，加固文件/鉴权边界，并按界面语言智能适配海外默认发布平台

### Fixes & Improvements

- **Zero-Key Own-Video Trial & V4 Screening Room (PR #1294)**:
  - Enabled zero-key <=30s local preview on user videos (`Scheme A`) with face-preserving landscape framing and an optical V4 screening room modal before entering full AI workflows (`#1294`).
- **Quiet-Luxury Share Cards, Creator Wrapped & `autoclip://` Deep-Links (PR #1279, #1280, #1285)**:
  - Added the V4 monochrome framed share UI, Creator Wrapped analytics summary, and SVG QR share cards (`#1279`, `#1280`).
  - Added the `autoclip://style/...` deep-link router with Tauri cold-start URI buffering, 15s sidecar readiness retry, and `X-AutoClip-Token` auth headers (`#1279`, `#1280`, `#1285`).
- **Scalable 300+ Weekly-Updated Style Library & V2 Matcher (PR #1284, #1286, #1287, #1291, #1292, #1298, #1305)**:
  - Scaled the style catalog & registry with sharded COS fallback, gzipped manifest support, 60-card progressive `/styles` rendering, mtime caches, per-slug write locks, and Wrapped SQL projections (`#1284`, `#1287`).
  - Added the `PackagingPlanResolver` render arbiter, V2 local template matcher aligned with `narrative_beats`, flywheel telemetry contracts, deterministic 12.5% cold-start exploration slots, and restored full dynamic-slug `recommended_template` / `picker_shown` / `preview_played` / `overridden` telemetry across the Home style stream, `/styles` tab, and import flow (`#1286`, `#1291`, `#1292`, `#1298`, `#1305`).
- **99%+ Pipeline Reliability, Style Clone & Windows WebView2 Previews (PR #1288, #1289, #1290, #1297, #1300)**:
  - Added automatic recovery for missing preset models, deferred `seq=1` auto-resume terminal checks, extended render watchdogs, text-only routing fast-tracks, `TimeoutExpired` handling in Tier-2 encoder fallback, 2GB disk guard, and 1x relaxed retry on `timeline_empty` (`#1288`, `#1289`).
  - Added local visual rule fallback, frame calibration hardening, and one-click local video CTA on link failure in Style Clone Beta (`#1290`); prioritized MP4 template previews with one-shot WebM fallback for Windows WebView2 (`#1297`); classified unreadable media cleanly as `source_unreadable` and retried Windows atomic `.tmp` writes (`#1300`).
- **Strict Opt-In Privacy, Local Fonts & Security Hardening (PR #1295, #1296)**:
  - Enforced strict opt-in failure diagnostics & telemetry (both disabled by default, zero outbound logs/clips), removed external Google Fonts links in favor of bundled local fonts, hardened local API auth & file path boundaries, synced distribution manifests, and aligned locale default publish platforms (`#1295`, `#1296`).

### 修复与改进

- **免 Key 30 秒本地试剪与 V4 光学放映厅（PR #1294）**：
  - 新增免 Key 本地视频前 30 秒试出片（方案 A），内置横屏防裁脸保护与 V4 光学放映厅预览体验（`#1294`）。
- **静谧奢华分享卡、Creator Wrapped 与 `autoclip://` 直达链接（PR #1279、#1280、#1285）**：
  - 上线 V4 装裱单色分享卡片、Creator Wrapped 创作总结与 SVG 二维码分享卡片（`#1279`、`#1280`）。
  - 上线 `autoclip://style/...` Deep-Link 路由及 Tauri 冷启动缓存队列、15 秒 Sidecar 就绪重试与 `X-AutoClip-Token` 鉴权头传递（`#1279`、`#1280`、`#1285`）。
- **300+ 持续周更风格架构与 V2 智能选款引擎（PR #1284、#1286、#1287、#1291、#1292、#1298、#1305）**：
  - 落地千级规模模板目录架构与性能优化：分片 COS 回退、gzip 压缩清单、`/styles` 60 张渐进加载、mtime 缓存、slug 写锁与 Wrapped SQL 投影优化（`#1284`、`#1287`）。
  - 落地 `PackagingPlanResolver` 渲染仲裁器、对齐 `narrative_beats` 协议的 V2 本地模板匹配引擎、飞轮契约、12.5% 确定性冷启动探索推荐位，并恢复首页风格流、`/styles` 风格库与导入流程的动态 64 字符 `recommended_template` 及 `picker_shown` / `preview_played` / `overridden` 全链路埋点（`#1286`、`#1291`、`#1292`、`#1298`、`#1305`）。
- **99%+ 出片稳定性、Style Clone 与 Windows 预览体验（PR #1288、#1289、#1290、#1297、#1300）**：
  - 自动自愈预设 `model_not_found`、延迟 `seq=1` 续跑终态判定、延长渲染看门狗并加速纯文本路由；补全 Tier-2 编码超时捕获、2GB 磁盘保护与 `timeline_empty` 1 次宽松重试（`#1288`、`#1289`）。
  - Style Clone 补齐视觉失败本地规则兜底、抽帧/校准加固与链接失败一键转本地视频入口（`#1290`）；Windows WebView2 优先加载 MP4 预览并保留单次 WebM 回退（`#1297`）；坏源精准归因 `source_unreadable` 并加固 Windows `.tmp` 原子写重试（`#1300`）。
- **严格 Opt-In 诊断隐私、本地字体与安全加固（PR #1295、#1296）**：
  - 强制诊断上传与遥测默认双关（严格 Opt-in，零外发日志或视频片段），去除 Google Fonts 外链改用本地字体，加固文件与接口鉴权边界、同步分发清单并修复海外语言默认发布平台适配（`#1295`、`#1296`）。

## [1.7.9] - 2026-12-19

### 要点

#### English
- **100+ Free Cloud Styles & Apple Liquid Glass Gallery**: browse a continuously updated library of 100+ open-source video styles right from the Home dual-row gallery or the dedicated **Styles** tab, with hover-download micro-preview chips in the composer that remember your last selection and `.autoclip-style.zip` portable style packs for one-click import and sharing
- **Higher End-to-End Video Success & Auto-Recovery**: stronger segment selection and multi-stage model fallback lift real-world production success rates, paired with 1x automatic sidecar recovery for active desktop jobs and smoother post-upgrade What's New preview
- **Cross-Host API Key Protection & Media Reliability**: automatically clears stored keys in the UI and rejects stale-key reuse across different provider hosts, while hardening Hugging Face / download recovery, speaker scan timeouts, and database session lifetimes

#### 中文
- **100+ 款开源云端风格库与全新画廊体验**：首页全新 Apple Liquid Glass 双排风格流与顶部「风格库」频道同步上线 100+ 款持续更新的开源视频风格；输入框内新增可悬停放大预览并记忆选择的微胶囊卡片，并支持 `.autoclip-style.zip` 风格包一键导出、导入与分享
- **端到端出片成功率跃升与后台自愈恢复**：全面升级原生选段与跨能力兜底链路，配合桌面端队列/独立任务 1 次 Sidecar 异常自动续跑自愈，并新增升级后非阻塞首开幕布预览与圆角弹窗内嵌滚动条细节打磨
- **跨主机 API Key 防泄漏与运行时全面加固**：切换不同模型服务商主机地址时前端自动清空旧密钥且后端严格拦截跨主机复用；同步加固依赖下载稳定性、说话人扫描超时控制、数据库长连接释放与校验类错误归因

### Fixes & Improvements

- **100+ Open-Source Style Library & Gallery UX (PR #1266, #1267, #1271, #1273, #1274, #1275, #1276, #1277, #1278)**:
  - Upgraded the Home page to an Apple Liquid Glass dual-row style stream and fixed share modal dismissal (`#1273`), added the dedicated `/styles` Library tab, hover-download UX, and in-place Composer micro-thumbnail chip (`#1274`, `#1277`), and added persistent last-used template/platform memory plus the non-blocking post-upgrade `ReleaseCinemaCurtain` (`#1266`).
  - Added declarative `.autoclip-style.zip` style pack export/import and share staging (`#1267`), contained `.ac-dialog` scrollbars cleanly inside rounded corners (`#1277`), shipped 100+ continuously updated curated cloud templates with dual GitHub Release + COS mirror sync & auto-publish pipeline (`#1271`, `#1275`, `#1278`), and updated multi-language README highlights (`#1276`).
- **End-to-End Pipeline Success & Sidecar Self-Healing (PR #1256, #1257, #1265)**:
  - Shipped native segment-selection breakthroughs with bounded local retry caps, vision-to-text LLM fallback, and soft-threshold Top-K selection (`#1256`); disabled `hf_xet` unconditionally, muted spurious `WinError 10022`, populated `local_quick_cut` `degrade_reason`, and hardened Zernio publish (`#1257`); added 1x automatic sidecar crash recovery for queue & standalone jobs plus exact Windows NTSTATUS exit code diagnostics (`#1265`).
- **Security & Diagnostics Hardening (PR #1269, #1270)**:
  - Prevented accidental API key leakage when changing provider `base_url` across hosts—clearing the key field in UI on host change and failing closed with HTTP 422 on cross-host saved-key reuse (`#1269`).
  - Caught `InvalidURL` in Style Clone URL probes (`PYTHON-FASTAPI-DJ`), released intake DB sessions before long I/O (`intake.py` / `import_receipts.py`), wrapped speaker scan with bounded timeout protection, and routed `UserFacingError` validation issues cleanly to telemetry without Sentry noise (`#1270`).

### 修复与改进

- **100+ 开源风格库与画廊体验重构（PR #1266、#1267、#1271、#1273、#1274、#1275、#1276、#1277、#1278）**：
  - 首页升级为 Apple Liquid Glass 双排风格流并修复分享弹窗关闭逻辑（`#1273`）；上线顶部 `/styles`「风格库」Tab、悬停下载微交互与输入框内原地停留的缩略图微胶囊（`#1274`、`#1277`）；记忆上次所选模板与平台并上线非阻塞升级首开幕布（`#1266`）。
  - 新增声明式 `.autoclip-style.zip` 风格包导入/导出与分享舞台（`#1267`），修复全局 `.ac-dialog` 圆角内嵌滚动条溢出（`#1277`），同步上线 100+ 款持续更新的云端精选风格模板与双源（GitHub Release + 腾讯云 COS 镜像）自动发布流水线（`#1271`、`#1275`、`#1278`），并同步更新多语种 README 亮点说明（`#1276`）。
- **端到端出片成功率突破与 Sidecar 自动自愈（PR #1256、#1257、#1265）**：
  - 落地原生选段 90%+ 成功率突破（本地重试上限保护、视觉→文字 LLM 回退与软阈值 Top-K 选段，`#1256`）；无条件禁用 `hf_xet`、静默 `WinError 10022`、补齐 `local_quick_cut` 的 `degrade_reason` 并加固 Zernio 发布（`#1257`）；上线队列/独立任务 1 次 Sidecar 崩溃自动续跑自愈与 Windows NTSTATUS 精确退出码定位（`#1265`）。
- **跨主机安全守卫与运行时稳定性加固（PR #1269、#1270）**：
  - 新增跨主机 `base_url` 变更防 API Key 泄露守卫：前端切换主机时自动清空密钥，后端对跨主机复用已存密钥返回 HTTP 422 拦截（`#1269`）。
  - 捕获风格克隆地址探测中的 `InvalidURL`（`PYTHON-FASTAPI-DJ`），在耗时 I/O 前提前释放 `intake.py` / `import_receipts.py` 数据库会话，为说话人扫描增加超时保护，并将 `UserFacingError` 校验类错误过滤出 Sentry 噪声（`#1270`）。

## [1.7.8] - 2026-12-17

### 要点

#### English
- **Four Security Pillars (`#1243`, `#1244`, `#1248`, `#1249`, `#1250`)**: encrypted API keys at rest via OS secret stores (Windows DPAPI / macOS Keychain / Linux `0600` file fallback with transparent migration, `#1249`); masked keys in settings responses with token/loopback auth enforcement and loopback-bound Docker (`#1243`); hardened project file path containment, SSRF defense, non-loopback API auth, and proxy host trust (`#1244`); added Studio Chromium rendering sandbox and split `settings.py` (`#1250`); made `sponsor_promo` schema forward-compatible and added CI dependency audit (`#1248`)
- **Zero-Config 4-Layer Smart Model Routing (`#1245`, `#1213`)**: automatically resolves optimal analysis/vision/ASR connections when pasting an API key with zero manual setup, fixes `compatible` provider attribution (`#1245`), and surfaces Get API Key / docs links on dynamic cloud provider cards (`#1213`)
- **2-Tier Deterministic Render Fallback & Template / Orientation Fixes (`#1239`, `#1237`, `#1235`, `#1108`)**: introduced a 2-tier deterministic software render fallback ladder (`#1239`), honored explicit `landscape` override (`#1005`), fixed `podcast_en` overlap (`#1103`) and `streamer_pip`/`gta_wasted` framing (`#1155`/`#1158`) (`#1237`), standardized canonical `StyleDocument` across Style Clone & synthesis (`#1235`), and validated zero-key render plans before output generation (`#1108`)
- **Pipeline, Runtime & CI Hardening (`#1255`, `#1238`, `#1234`, `#1236`, `#1233`, `#1104`, `#1241`, `#1242`)**: hardened `srt_acoustics` against `numpy` import/OOM (`CQ`/`D6`) and `download_recovery` against yt-dlp `RequestError` `UnicodeEncodeError` (`D8`) (`#1255`); tagged cloner `download_failed` (`D3`), guarded `formatDateTime` (`FRONTEND-Z`), and enforced UTF-8 subprocess I/O (`J`) (`#1238`); enforced subprocess timeouts and SQLite `busy_timeout`/WAL via AST contract (`#1234`); modularized `pipeline_adapter_parts/` (`#1236`); added Persian (`fa`) tray/quit labels (`#1104`) and official Homebrew Cask install docs across all 20 READMEs (`#1233`)

#### 中文
- **四大安全支柱全面加固（`#1243`、`#1244`、`#1248`、`#1249`、`#1250`）**：上线 OS 原生加密密钥存储（Windows DPAPI / macOS Keychain / Linux `0600` 文件回退并无感迁移，`#1249`）；设置接口密钥脱敏 + 非回环 Token 鉴权守卫 + Docker 回环绑定（`#1243`）；加固项目文件路径隔离、SSRF 防护、非回环 API 认证与代理可信主机校验（`#1244`）；落地 Studio Chromium 沙箱渲染与 `settings.py` 模块化拆分（`#1250`）；支持 `sponsor_promo` 前向兼容未知字段并接入 CI 依赖安全审计（`#1248`）
- **贴 Key 零配置四层智能模型路由（`#1245`、`#1213`）**：粘贴密钥即自动完成四层能力匹配与零配置最优模型装配，修复 `compatible` 自定义接入归因口径（`#1245`），并在动态云服务商详情页直出「获取 API Key」与文档入口（`#1213`）
- **渲染双层确定性自愈兜底与横屏/模板修复（`#1239`、`#1237`、`#1235`、`#1108`）**：新增两级确定性软件渲染自愈回退阶梯（`#1239`）；尊重点选 `landscape` 横屏覆盖（`#1005`）、修复 `podcast_en` 字幕重叠（`#1103`）及 `streamer_pip`/`gta_wasted` 构图（`#1155`/`#1158`）（`#1237`）；统一 Style Clone 与合成链路规范 `StyleDocument`（`#1235`）；落地零密钥渲染计划前置校验（`#1108`）
- **稳定性根修与国际化/文档治理（`#1255`、`#1238`、`#1234`、`#1236`、`#1233`、`#1104`、`#1241`、`#1242`）**：加固 `srt_acoustics` 应对 `numpy` 导入/OOM 异常（`CQ`/`D6`）及 `download_recovery` 处理 yt-dlp `RequestError` 编码异常（`D8`）（`#1255`）；标记克隆器 `download_failed`（`D3`）、防护 `formatDateTime`（`FRONTEND-Z`）并强制子进程 UTF-8（`J`）（`#1238`）；通过 AST 契约强制子进程超时与 SQLite `busy_timeout`/WAL（`#1234`）；拆分 `pipeline_adapter_parts/`（`#1236`）；补齐波斯语（`fa`）托盘菜单与 macOS 退出文案（`#1104`）并在 20 语种 README 新增 Homebrew Cask 安装指引（`#1233`）

### Fixes & Improvements

- **Security Architecture (PR #1243, #1244, #1248, #1249, #1250)**: Implemented OS-level encrypted secret store (DPAPI / Keychain / `0600` file) with transparent migration (`#1249`), Studio Chromium rendering sandbox (`#1250`), masked settings API keys & loopback/Docker guards (`#1243`), project file containment / SSRF / proxy host trust (`#1244`), and forward-compatible `sponsor_promo` + CI dependency audit (`#1248`).
- **Zero-Config Model Routing & Provider UX (PR #1245, #1213)**: Added 4-layer dynamic sponsor model routing on key paste and fixed `compatible` provider attribution (`#1245`); surfaced Get API Key & docs links on dynamic cloud provider cards (`#1213`).
- **Deterministic Rendering & Template Fixes (PR #1239, #1237, #1235, #1108)**: Added 2-tier deterministic software render fallback (`#1239`), fixed `landscape` override, `podcast_en` overlap, and `streamer_pip`/`gta_wasted` framing (`#1237`), canonicalized `StyleDocument` across synthesis & clone jobs (`#1235`), and validated zero-key render plans before writing outputs (`#1108`).
- **Reliability, Telemetry & Packaging Docs (PR #1255, #1238, #1234, #1236, #1104, #1233, #1241, #1242)**: Hardened `srt_acoustics` (`CQ`/`D6`) & `download_recovery` (`D8`) (`#1255`), tagged cloner `download_failed` (`D3`), guarded `formatDateTime` (`FRONTEND-Z`), and forced UTF-8 subprocesses (`J`) (`#1238`), enforced subprocess timeouts & SQLite `busy_timeout`/WAL (`#1234`), split `pipeline_adapter_parts/` (`#1236`), added `fa` tray/quit labels (`#1104`), added Homebrew Cask docs (`#1233`), restored root `CODE_SIGNING_POLICY.md` (`#1242`), and added CI caches (`#1241`).

### 修复与改进

- **安全体系升级（PR #1243、#1244、#1248、#1249、#1250）**：落地 OS 原生加密密钥存储与无感迁移（`#1249`）、Studio Chromium 渲染沙箱（`#1250`）、设置脱敏与回环/Docker 安全守卫（`#1243`）、路径越界/SSRF/可信代理防御（`#1244`）以及 `sponsor_promo` 前向兼容和依赖审计（`#1248`）。
- **零配置智能路由与服务商体验（PR #1245、#1213）**：实现贴 Key 即用的四层动态模型路由并修复 `compatible` 归因（`#1245`），在动态服务商详情页增加密钥与文档快捷入口（`#1213`）。
- **渲染兜底与模板构图修复（PR #1239、#1237、#1235、#1108）**：落地双层确定性软件渲染自愈（`#1239`），修复横屏覆盖、`podcast_en` 字幕重叠与 `streamer_pip`/`gta_wasted` 构图（`#1237`），统一规范 `StyleDocument`（`#1235`）并校验零密钥渲染计划（`#1108`）。
- **稳定性、编码守卫与工程基建（PR #1255、#1238、#1234、#1236、#1104、#1233、#1241、#1242）**：加固 `srt_acoustics`（`CQ`/`D6`）与 `download_recovery`（`D8`）（`#1255`），修复 `D3`/`FRONTEND-Z`/子进程 UTF-8（`#1238`），以 AST 契约强制子进程超时与 SQLite `busy_timeout`/WAL（`#1234`），拆分 `pipeline_adapter_parts/`（`#1236`），补齐 `fa` 托盘文案（`#1104`），全 README 增补 Homebrew Cask 安装命令（`#1233`），恢复根目录 `CODE_SIGNING_POLICY.md`（`#1242`）并启用 CI 缓存（`#1241`）。

## [1.7.7] - 2026-12-16

### 要点

#### English
- **Windows Render Watchdog & Crash Diagnostics (`#1177`)**: eliminated false-positive watchdog kills on Windows during active FFmpeg/AI rendering and added structured Windows crash diagnostics collection
- **Unified Live `/models` 404 Self-Healing Across Providers (`#1178`, `#1198`)**: replaced static hardcoded Gemini fallback tables with a unified live `/models` 404 recovery flow across all providers, plus frame-extract tolerance, download cleanup guards, and export disk prechecks
- **Optional Native-Extension Safety & Deterministic `timeline_empty` Fallback (`#1167`, `#1192`, `#1230`)**: unified lazy native-extension loading with an AST CI guard blocking bare C-extension imports (`numpy` / `cv2` / `onnxruntime`), closed `srt_acoustics` & `editorial_v2` optional-dependency crash paths, and hardened `timeline_empty` deterministic fallback and `CV`/`CY`/`CT` runtime resilience
- **Style Clone Beta & Externalized JS Renderers (`#1161`, `#1193`)**: added Style Clone Beta observability, text-only routing, and preview fallbacks (`#1161`), and externalized caption/layer JS renderers under a `node --check` verification gate (`#1193`)
- **Commerce 402 Recharge UX, PoYo Delisting & Repo Declutter (`#1171`, `#1172`, `#1176`, `#1179`, `#1224`, `#1225`)**: added amber HTTP 402 recharge UX with dynamic sponsor `rechargeTarget` and attributed APIMart `topup_url` recovery backed by a single provider/sponsor policy SoT, delisted PoYo AI cleanly with legacy compatibility preserved, added conversion/sponsor link contracts, and decluttered the repository root (`docs/CHANGELOG.md`, `packaging/mcpb/`)

#### 中文
- **Windows 渲染期看门狗防误杀与崩溃诊断（`#1177`）**：根治 Windows 活跃渲染（FFmpeg/AI）阶段看门狗误杀进程问题，并新增结构化 Windows 崩溃诊断采集
- **全 Provider 统一实时 `/models` 404 自愈（`#1178`、`#1198`）**：淘汰硬编码 Gemini 模型回退表，在全部模型服务商统一落地基于实时 `/models` 探测的 404 自动切换自愈链路，并补齐抽帧容错、下载守卫与导出磁盘预检
- **全仓原生 C 扩展安全守卫与 `timeline_empty` 确定性兜底（`#1167`、`#1192`、`#1230`）**：收敛可选原生 C 扩展加载器并接入全仓 AST 门禁防裸导入，修复 `srt_acoustics` / `editorial_v2` 异常绕过，补全 `timeline_empty` 确定性兜底与 `CV`/`CY`/`CT` 稳定性修复
- **Style Clone Beta 可观测性与外置 JS 渲染器（`#1161`、`#1193`）**：新增 Style Clone Beta 可观测性埋点、纯文本路由与预览回退（`#1161`），并将字幕/图层 JS 渲染模板外置纳入 `node --check` 语法门禁（`#1193`）
- **赞助商 402 充值承接、PoYo 下架与仓库规范整理（`#1171`、`#1172`、`#1176`、`#1179`、`#1224`、`#1225`）**：落地琥珀色 HTTP 402 充值引导 UX、动态赞助商 `rechargeTarget` 与归因 `topup_url` 统一策略源，平稳下架 PoYo AI（保留老配置兼容），补全配置转换埋点与 CI 契约校验，并完成仓库根目录精简重构

### Fixes & Improvements

- **Windows Watchdog & Crash Diagnostics (PR #1177)**: Prevented false watchdog restarts during active renders on Windows and captured crash diagnostic context.
- **Unified Provider 404 Model Recovery & Preflights (PR #1178, #1198)**: Unified live `/models` 404 recovery across providers, retired static Gemini fallback tables (`#1198`), and hardened frame-extract tolerance, download cleanup guards, and export disk prechecks (`#1178`).
- **Native-Extension Loader Guard & `timeline_empty` Resilience (PR #1167, #1192, #1230)**: Guarded broken `numpy` init in `srt_acoustics` with `editorial_v2` fallback (`#1167`), unified optional native-extension loading with an AST bare-import CI contract (`#1192`), and closed remaining bare native imports, `production`/`timeline_empty` bypasses, and `CV`/`CY`/`CT` edge failures (`#1230`).
- **Style Clone Beta Reliability (PR #1161, #1193)**: Added Style Clone Beta observability, text-only model routing, and preview fallbacks (`#1161`); externalized caption/layer JS renderers with a `node --check` gate (`#1193`).
- **Provider Commerce, Delisting & Repo Hygiene (PR #1152, #1171, #1172, #1176, #1179, #1224, #1225)**: Added amber 402 recharge UX, dynamic sponsor `rechargeTarget`, and unified `topup_url` policy SoT (`#1176`, `#1179`); delisted PoYo AI cleanly while keeping legacy configs functional (`#1172`); added provider save conversion telemetry & sponsor link CI contract (`#1171`); decluttered repository root (`#1225`) and updated README showcase (`#1152`) & ops triage routing (`#1224`).

### 修复与改进

- **Windows 看门狗防误杀与崩溃诊断（PR #1177）**：消除 Windows 活跃渲染期间看门狗误杀并补全崩溃诊断采集。
- **全服务商实时 `/models` 404 自愈与前置守卫（PR #1178、#1198）**：统一各 Provider 实时 `/models` 404 自愈并退役硬编码 Gemini 回退表（`#1198`），加固抽帧容错、下载清理守卫与导出磁盘预检（`#1178`）。
- **原生扩展安全加载与 `timeline_empty` 兜底（PR #1167、#1192、#1230）**：保护 `srt_acoustics` 残缺 `numpy` 环境并允许 `editorial_v2` 安全回退（`#1167`），统一可选原生 C 扩展加载并接入 AST 门禁（`#1192`），补全裸导入清理、`timeline_empty` 确定性兜底与 `CV`/`CY`/`CT` 修复（`#1230`）。
- **Style Clone Beta 稳定性升级（PR #1161、#1193）**：补齐可观测性、纯文本路由与预览回退（`#1161`），并外置字幕/图层 JS 渲染器接入 `node --check` 门禁（`#1193`）。
- **商业化 402 承接、PoYo 下架与仓库整洁度治理（PR #1152、#1171、#1172、#1176、#1179、#1224、#1225）**：上线 402 充值提示 UX、动态赞助商充值目标与统一 `topup_url` 策略源（`#1176`、`#1179`）；下架 PoYo AI 入口并兼容历史配置（`#1172`）；落地服务商配置保存埋点与赞助链接契约（`#1171`）；完成根目录整洁度治理（`#1225`）及文档/反馈分流优化（`#1152`、`#1224`）。

## [1.7.6] - 2026-12-14

### 要点

#### English
- **Wave 7 & 7.5 Reliability Hardening (`#1135`, `#1148`)**: expanded SQLite `QueuePool` capacity and released media streaming connections early to eliminate pool starvation; tightened chapter bounds and rescue paths for `timeline_empty` and `vision`/`provider_error` (`#1135`); added dynamic disk headroom thresholds with HTTP 507 intake guard and automatic batch-queue pause on low disk, `ModelResponseInvalid` rescue, and dynamic HTTP 504 timeout handling for clean source exports (`#1148`)
- **Style Clone Beta (`#1138`, `#1140`, `#1141`, `#1143`, `#1147`, `#1151`)**: upgraded Style Clone (Beta) with the 7-axis orthogonal `CaptionStyleSpec` IR & `StyleDocument v2` source, offline glyph font fitting with bundled OFL CJK/Latin fonts, pixel color calibration, dual-aspect (landscape/portrait) rendering, face & source-text avoidance cues for portrait layouts, natural-language refinement with undo & editable copy workflow, independent Labs toggle handling, and a subtle `Beta` badge pill
- **Zero-Modal Text-Based Quote Remix (`#1079`, `#1139`)**: remix quotes across drafts in the same Studio project inline (`Segments | Transcript | Remix`) reusing the main player, with audition preview, optional AI quote picks on the selected text connection, duration-capped copy saving, and FCPXML line-break & playback-order subtitle fixes (integrated from `#1099`, thanks `@Deeeeex`)
- **Highlight Ordering, Multilingual Covers & Packaging (`#1131`, `#1136`, `#1137`, `#1145`)**: validated ordered highlight quotes across rolling subtitles (`#1131`); unified Hangul + Latin-Extended cover font fallback and added `portrait_layout` option for zero-key flows (`#1136`, integrated from `#1109`, thanks `@neeunbox`); synced Homebrew Cask (`autoclip.tv` homepage, macOS Ventura+) & WinGet 1.6.0 manifests (`#1137`), and updated MetaSota sponsor copy (`#1145`)

#### 中文
- **Wave 7 & 7.5 稳定性冲刺（`#1135`、`#1148`）**：扩容 SQLite `QueuePool` 并提前释放流媒体查询连接以根治连接池耗尽，修复章节边界、`timeline_empty` 与 `vision`/`provider_error` 救援绕过（`#1135`）；上线动态磁盘余量阈值、导入满盘 HTTP 507 拦截与批量队列自动暂停、`ModelResponseInvalid` 兜底挽救，以及无包装纯净原片导出的动态超时 504 保护（`#1148`）
- **Style Clone Beta 风格克隆体系（`#1138`、`#1140`、`#1141`、`#1143`、`#1147`、`#1151`）**：升级 Style Clone（Beta）至 7 维正交 `CaptionStyleSpec` 与 `StyleDocument v2` 样式源，内置离线字形拟合与打包 OFL 中英文字体、像素级配色校准、横竖屏双画幅渲染、竖屏人脸与原片文字避让输入、自然语言微调/撤销/副本编辑、独立 Labs 开关修复以及 `Beta` 标签徽章
- **Studio 零弹窗「文本剪辑」跨草稿混剪（`#1079`、`#1139`）**：原地支持 `分段 | 全文 | 剪辑` 并复用主播放器，可跨草稿挑选原话、调整顺序、锁定必留片段、试听、调用当前文字模型可选 AI 选句并另存限时副本，同时修复工程包字幕按成片顺序排列与 FCPXML 换行问题（集成自 `#1099`，感谢 `@Deeeeex`）
- **高光排序、多语种封面与分发同步（`#1131`、`#1136`、`#1137`、`#1145`）**：修复省略引文与滚动字幕下的高光顺序校验与决胜排序（`#1131`）；统一韩文与拉丁扩展封面字体回退并新增零密钥 `portrait_layout` 选项（`#1136`，集成自 `#1109`，感谢 `@neeunbox`）；同步 Homebrew Cask（`autoclip.tv` 主页与 macOS Ventura 最低版本）与 WinGet 1.6.0 分发清单（`#1137`），并更新秘塔科技赞助文案（`#1145`）

### Fixes & Improvements

- **Wave 7 & 7.5 Reliability (PR #1135, #1148)**: Fixed chapter boundary edge cases, expanded SQLite `QueuePool` & released streaming DB sessions early, closed `timeline_empty` & `vision`/`provider_error` rescue bypasses (`#1135`); introduced dynamic disk-headroom guard with HTTP 507 intake rejection and batch-queue auto-pause, `ModelResponseInvalid` rescue, and clean-export dynamic 504 timeout (`#1148`).
- **Style Clone Beta (PR #1138, #1140, #1141, #1143, #1147, #1151)**: Expanded blueprint geometry/paint schema, fixed animation cache digest, and failed fast on vision errors (`#1138`); added offline glyph font fitting, bundled OFL fonts, glow/angles/emoji, and Latin word-wrap fix (`#1140`); shipped 7-axis orthogonal `CaptionStyleSpec` IR, bilingual CJK fitting, pixel color calibration, and dual-aspect rendering (`#1141`); added `StyleDocument v2`, dynamic measurement, semantic bindings, multi-layer layout, and edit-copy workflow (`#1143`); improved fidelity and portrait face/source-text avoidance (`#1147`); added subtle `Beta` badge pill (`#1151`).
- **Cross-Draft Text Quote Remix (PR #1139, #1079)**: Added zero-modal quote remix across drafts in the same Studio project with audition, optional AI picks on the active text connection, duration-capped copy saving, and playback-ordered subtitles / FCPXML line breaks (thanks `@Deeeeex`).
- **Highlights, Multilingual Covers & Packaging (PR #1131, #1136, #1137, #1145)**: Validated ordered highlight quotes across rolling subtitles (`#1131`); unified Hangul + Latin-Extended cover font fallback and `portrait_layout` option (`#1136`, thanks `@neeunbox`); synced Homebrew Cask (`autoclip.tv` / `macos: :ventura`) & WinGet 1.6.0 manifests (`#1137`); updated MetaSota sponsor copy (`#1145`).

### 修复与改进

- **Wave 7 & 7.5 稳定性修复（PR #1135、#1148）**：修复章节边界、扩容 SQLite `QueuePool` 并提前释放流媒体会话、补齐 `timeline_empty` 与 `vision`/`provider_error` 救援路径（`#1135`）；落地动态磁盘阈值 + 507 导入拦截 + 批量队列满盘暂停、`ModelResponseInvalid` 兜底及纯净原片导出动态超时 504（`#1148`）。
- **Style Clone Beta（PR #1138、#1140、#1141、#1143、#1147、#1151）**：扩展蓝图几何/绘制 schema 并修复动画缓存摘要与视觉快速失败（`#1138`）；新增离线字形拟合、打包 OFL 字体、发光/角度/Emoji 与拉丁换行修复（`#1140`）；落地 7 维正交 `CaptionStyleSpec`、双语 CJK 拟合、像素配色校准与横竖屏双画幅渲染（`#1141`）；上线 `StyleDocument v2`、动态测量、语义绑定、多层布局与副本编辑（`#1143`）；优化克隆还原度与竖屏人脸/原片文字避让（`#1147`）；新增轻量 `Beta` 徽章（`#1151`）。
- **Studio 跨草稿文本剪辑（PR #1139、#1079）**：支持同项目跨草稿原地选句混剪、试听、可选当前文字模型 AI 选句、限时副本保存及按成片顺序排列字幕与 FCPXML 换行修复（感谢 `@Deeeeex`）。
- **高光排序、多语种封面与分发清单（PR #1131、#1136、#1137、#1145）**：修复省略引文与滚动字幕决胜排序（`#1131`）；统一韩文与拉丁扩展封面字体回退并新增 `portrait_layout`（`#1136`，感谢 `@neeunbox`）；同步 Homebrew Cask 与 WinGet 1.6.0 清单（`#1137`）；更新秘塔科技赞助文案（`#1145`）。

## [1.7.5] - 2026-12-13

### 要点

#### English
- **Unified Publish Studio, Global Calendar & Smart Batch Scheduler (`#1116`, `#1118`, `#1120`–`#1122`, `#1125`, `#1127`–`#1129`)**: launched the unified 55/45 Publish Composer, global interactive Publish Calendar with detail drawer, `PlatformCapabilityContract` / `PublishJobRunner`, smart batch scheduling (`/publish/records` & `/batch-schedule`), fail-closed private-publish guard blocking private Upload-Post submissions to X (`#1116`), segmented top header navigation, fixed Export MP4 CTA, Calm Premium AntD selects, reauth shortcut, and equal-height redesigned Home project cards with live cancel action
- **Wave 6 Reliability Hardening & Live Bug Fixes (`#1097`, `#1100`, `#1105`, `#1110`, `#1113`–`#1115`)**: isolated Windows Whisper worker with priority/OMP thread cap, heartbeat, and stderr capture plus bounded SQLite `QueuePool` WAL (`#1115`); landed Wave 6 P0 4-shot fixes (Windows watchdog/exit marker, `timeline_empty`, vision/analyze rescue, ASR/SenseVoice, `#1113`) and P1 live fixes (`#1111` Latin cover glyphs, download 404 UX, SQLite AM retry, render disk guard, `#1103`/`#1098` captions, `#1114`); packaged `gsap.min.js` + Windows Chrome/Edge discovery (`#1110`), fixed Japanese caption overlap on Douyin (`#1091`/`#1097`), and cleaned up Sentry noise & screening disk preflight (`#1100`, `#1105`)
- **Global LLM Concurrency, Resumable Shard Cache & Persian (`fa`) UI (`#979`, `#1048`)**: added provider-scoped admission control across text and vision inference without blocking validation probes, safe caps for Gemini and local models, live 1–8 cloud concurrency settings, resumable transcript window caching (`#1048`), and full Persian (`fa`) UI translation (`#979`)
- **Architecture Slimming, Package Distribution & Labs Polish (`#1090`, `#1106`, `#1117`, `#1119`)**: retired legacy AutoMotion v8/v10 engines (net `-29,054` lines) with packaged offline asset integrity guard (`#1117`), converged `AnalysisRecoveryPolicy` & shared LLM/vision retry helpers (`#1119`), added Homebrew Cask & WinGet 1.6.0 distribution manifests (`#1106`), and landed Sprint 1 AutoMotion blind-test fixes behind Labs (`#1090`)

#### 中文
- **全新统一发布台、全局发布日历、智能批量排期与首页卡片重设计（`#1116`、`#1118`、`#1120`–`#1122`、`#1125`、`#1127`–`#1129`）**：上线 55/45 统一发布编排台、全局交互式发布日历与详情抽屉、统一平台能力契约（`PlatformCapabilityContract`）与 `PublishJobRunner`、批量排期接口（`/publish/records` & `/batch-schedule`）、针对 X 平台的私密发布 Fail-Closed 拦截（`#1116`）、顶部分段导航、固定「导出 MP4」主按钮、Calm Premium 下拉控件与重新授权快捷入口，并重设计首页等高处理中项目卡片与取消操作
- **Wave 6 稳定性冲刺与线上 P0/P1 修复（`#1097`、`#1100`、`#1105`、`#1110`、`#1113`–`#1115`）**：落地 Windows Whisper 子进程隔离（优先级/OMP 线程封顶/心跳/stderr 采集）与有界 SQLite `QueuePool` WAL（`#1115`）；交付 Wave 6 P0 四连修（Windows 看门狗与退出标记、`timeline_empty`、视觉/分析救援、ASR/SenseVoice，`#1113`）及 5 项线上 P1 修复（`#1111` 封面拉丁字形、下载 404 引导、SQLite 重试、渲染磁盘预检、`#1103`/`#1098` 字幕，`#1114`）；打包 `gsap.min.js` 与 Windows Chrome/Edge 自动探测（`#1110`）、修复抖音日语字幕重叠（`#1091`/`#1097`）并完成 Sentry 降噪与筛选前磁盘预检（`#1100`、`#1105`）
- **全局 LLM 并发闸门、分片断点缓存与波斯语（`fa`）界面（`#979`、`#1048`）**：新增按 provider 隔离的文字与视觉推理并发准入控制（不阻塞验证探针），对 Gemini 和本地模型实施安全封顶，支持 1–8 云端并发热生效与中断后已验证字幕窗口续跑（`#1048`），并新增完整波斯语（`fa`）界面翻译（`#979`）
- **架构大瘦身、包管理器分发清单与 Labs 打磨（`#1090`、`#1106`、`#1117`、`#1119`）**：彻底退役废弃 AutoMotion v8/v10 引擎（净删 29,054 行）并新增打包离线资产完整性校验（`#1117`）；收敛 `AnalysisRecoveryPolicy` 与统一 LLM/视觉重试助手（`#1119`）；新增 Homebrew Cask 与 WinGet 1.6.0 分发清单及自动化测试（`#1106`），并在默认关闭的 Labs 下合入 AutoMotion 盲测修复（`#1090`）

### Fixes & Improvements

- **Unified Publish Studio, Calendar & Batch Scheduler (PR #1116, #1118, #1120–#1122, #1125, #1127–#1129)**: Added `PlatformCapabilityContract`, `PublishJobRunner`, `/publish/records`, and `/batch-schedule` (`#1118`); interactive global Publish Calendar & detail drawer (`#1120`); unified 55/45 Publish Composer & Studio batch scheduler (`#1121`); fail-closed private Upload-Post guard for X (`#1116`); Calm Premium AntD selects, segmented header nav, fixed Export MP4 CTA, responsive batch footer, 2×2 domestic grid, equal-height processing Home cards with cancel action, first-time-user copy polish, reauth shortcut, and `toFixed` crash guard (`#1122`, `#1125`, `#1127`–`#1129`).
- **Wave 6 Reliability & Live Bug Fixes (PR #1097, #1100, #1105, #1110, #1113–#1115)**: Hardened isolated Windows Whisper worker (priority/OMP cap/heartbeat/stderr) & bounded SQLite `QueuePool` (`#1115`); fixed Windows watchdog/exit marker, `timeline_empty`, vision/analyze rescue, and ASR/SenseVoice fallback (`#1113`); fixed `#1111` Latin cover glyphs, download 404 UX, SQLite AM retry, render disk guard, and `#1103`/`#1098` captions (`#1114`); packaged `gsap.min.js` + Windows Chrome/Edge discovery (`#1110`); fixed Japanese caption overlap on Douyin (`#1091`/`#1097`); silenced expected Bilibili SSL, model download network, and SenseVoice fallback Sentry noise with screening disk preflight (`#1100`, `#1105`).
- **Global LLM Concurrency, Shard Cache & Persian (`fa`) Locale (PR #979, #1048)**: Added provider-scoped admission control across text & vision inference with 1–8 live cloud concurrency and resumable transcript shard cache (`#1048`), plus Persian (`fa`) UI localization (`#979`).
- **Slim Architecture, Package Managers & Labs AutoMotion (PR #1090, #1106, #1117, #1119)**: Retired legacy AutoMotion v8/v10 engines (`-29,054` lines) with packaged offline asset integrity guard (`#1117`); converged `AnalysisRecoveryPolicy` and shared LLM/vision retry helpers (`#1119`); added Homebrew Cask & WinGet 1.6.0 manifests (`#1106`); landed Sprint 1 PiP 9:16 split & burned-caption guard behind Labs (`#1090`).

### 修复与改进

- **统一发布台、全局发布日历与批量排期（PR #1116、#1118、#1120–#1122、#1125、#1127–#1129）**：新增统一平台能力契约、`PublishJobRunner`、`/publish/records` 与 `/batch-schedule`（`#1118`）、全局交互式发布日历与详情抽屉（`#1120`）、55/45 统一发布编排台与批量排期（`#1121`）、针对 X 的私密发布 Fail-Closed 拦截（`#1116`）；全面打磨 Calm Premium 选择器、顶部分段导航、固定导出 MP4 主按钮、国内 2×2 网格、首页等高处理中项目卡片与取消按钮、新手文案、重新授权快捷入口及 `toFixed` 防崩保护（`#1122`、`#1125`、`#1127`–`#1129`）。
- **Wave 6 稳定性加固与线上修复（PR #1097、#1100、#1105、#1110、#1113–#1115）**：加固 Windows Whisper 隔离工作进程（优先级/OMP 封顶/心跳/stderr）与有界 SQLite `QueuePool`（`#1115`）；修复 Windows 看门狗与退出标记、`timeline_empty`、视觉/分析救援与 ASR/SenseVoice（`#1113`）；修复 `#1111` 封面拉丁字形、下载 404 引导、SQLite 重试、渲染磁盘守卫与 `#1103`/`#1098` 字幕（`#1114`）；打包 `gsap.min.js` 与 Windows Chrome/Edge 自动探测（`#1110`）；修复抖音日语字幕重叠（`#1091`/`#1097`）；清理 B 站 SSL、模型下载网络与 SenseVoice 回退 Sentry 噪音并新增筛选前磁盘预检（`#1100`、`#1105`）。
- **全局 LLM 并发、分片断点缓存与波斯语界面（PR #979、#1048）**：落地按 provider 隔离的文字/视觉推理并发闸门、1–8 云端并发热生效与分片断点续跑缓存（`#1048`），新增波斯语（`fa`）UI 翻译（`#979`）。
- **架构瘦身、包管理器清单与 Labs 优化（PR #1090、#1106、#1117、#1119）**：退役废弃 AutoMotion v8/v10 引擎（净减 29,054 行）并新增打包离线资产校验（`#1117`）；收敛 `AnalysisRecoveryPolicy` 与统一重试助手（`#1119`）；新增 Homebrew Cask 与 WinGet 1.6.0 分发清单（`#1106`）；在 Labs 下合入 AutoMotion PiP 9:16 分屏与防重烧字幕修复（`#1090`）。

## [1.7.4] - 2026-12-11

### 要点

#### English
- **99% Success Rate Waves 4 & 5 Hardening (`#1051`, `#1052`, `#1055`, `#1056`, `#1058`, `#1080`–`#1084`)**: offloaded blocking sync calls in async routes to keep `/health` responsive (`PYTHON-FASTAPI-5Z`, `#1058`); added intake `disk_full` HTTP 507, cloner guards, ETA overflow root fix (`#1051`), visual-first & transient subtitle `local_quick_cut` rescue (`#1052`, `#1080`), HTTP 413 oversized-window halving (`#1055`), `yt-dlp` MKV/single-stream remux recovery & macOS `Resources` ffmpeg path fix (`#1081`), `ffmpeg` progress-heartbeat timeout extension & render-phase auto-resume (`#1082`), SenseVoice `RuntimeError` fallback to `whisper_local` (`#1083`), Windows self-pipe loopback startup retry (`#1084`), and `editorial_serif` CJK / subtitle burn recovery (`#1039`, `#1056`)
- **Zero-Modal Smart Range Picker & Live Home Progress (`#1061`, `#1062`, `#1074`)**: added an inline Smart Range Picker supporting URL `?t=` timestamps, video chapters, 12-frame filmstrip thumbnails, aspect-ratio bubbles, and URL preview range deduplication; surfaced live progress bars, current stages, and ETAs directly on in-progress Home project cards
- **Calm Premium UI Craft & 1-Click Settings (`#1045`, `#1063`, `#1069`, `#1070`, `#1076`, `#1077`)**: rolled out page-level loading skeletons, shared-axis transitions, unified `Dialog` migration, top-right Calm Stacked Toast (`acToast`) with inline copy micro-feedback, 2-line provider choice card clamping with tooltips (`#1076`), and 1-click AI provider switching in Settings
- **Community Fixes, MiniMax M4, AutoMotion v11 Labs & Slim Waves 21–31 (`#1020`, `#1040`, `#1043`, `#1050`, `#1053`, `#1054`, `#1059`, `#1060`, `#1064`, `#1067`, `#1068`, `#1071`, `#1073`, `#1075`, `#1078`, `#1085`–`#1088`)**: added MiniMax M4 transcript & vision support (`#1020` by `@octo-patch`), preserved wrapped lines in single-language SRT cues (`#1043` by `@agerescue`), skipped zero-length (`start == end`) ASR cues (`#1087` by `@myml`), enabled `.ts` / `.mts` / `.m2ts` MPEG-TS uploads on project import (`#1088` by `@myml`); integrated fail-closed AutoMotion v11 behind Labs (`#1040`), upgraded macOS notarization to `notarytool submit --no-wait` with resilient status polling (`#1054`), updated macOS notarized release docs (`#1050`) and CogFoundry sponsor listing (`#1067`), and modularized core pipelines across Slim Waves 21–31

#### 中文
- **99% 成功率 Wave 4 & Wave 5 全链路加固（`#1051`、`#1052`、`#1055`、`#1056`、`#1058`、`#1080`–`#1084`）**：将异步路由中的阻塞同步调用卸载到线程池以保持 `/health` 持续响应（`PYTHON-FASTAPI-5Z`，`#1058`）；落地导入磁盘不足 507 预检、克隆器并发保护与 ETA 溢出根治（`#1051`）、视觉优先与字幕分析瞬断 `local_quick_cut` 草稿挽救（`#1052`、`#1080`）、HTTP 413 大窗口递归对半切分（`#1055`）、`yt-dlp` 混流失败 MKV/单流恢复与 macOS `Resources` 路径修复（`#1081`）、`ffmpeg` 进度心跳续时与渲染阶段断点续跑（`#1082`）、SenseVoice 异常自动回退 `whisper_local`（`#1083`）、Windows 自管道回环启动重试（`#1084`）以及 `editorial_serif` 中文字体与字幕烧录一致性修复（`#1039`、`#1056`）
- **零弹窗内联 Smart Range Picker 与首页实时进度卡（`#1061`、`#1062`、`#1074`）**：新增三态零弹窗内联片段区间选择器，原生支持 URL `?t=` 时间戳、章节、12 帧胶片缩略图条、比例气泡与重复区间去重；首页进行中的项目卡片直接内联展示实时进度条、当前阶段与预计剩余时间
- **全站 Calm Premium 视觉动效打磨与设置页一键切服务商（`#1045`、`#1063`、`#1069`、`#1070`、`#1076`、`#1077`）**：统一全站页面级骨架屏、共享轴切换动效、原生 `Dialog` 迁移、右上角 Calm Stacked Toast（`acToast`）与内联复制微反馈、服务商选择卡片描述 2 行截断 + Tooltip（`#1076`），并在设置页支持一键切换 AI 服务商与浅色模式表单优化
- **社区贡献修复、MiniMax M4、AutoMotion v11 实验室与 Slim Waves 21–31（`#1020`、`#1040`、`#1043`、`#1050`、`#1053`、`#1054`、`#1059`、`#1060`、`#1064`、`#1067`、`#1068`、`#1071`、`#1073`、`#1075`、`#1078`、`#1085`–`#1088`）**：新增 MiniMax M4 文本与视觉模型支持（`#1020`，`@octo-patch`）、修复单语换行 SRT 被误拆双语导致丢第二行（`#1043`，`@agerescue`）、跳过 `start == end` 零长 ASR 字幕防整块转写失败（`#1087`，`@myml`）、项目导入接口支持 `.ts` / `.mts` / `.m2ts` MPEG-TS 视频上传（`#1088`，`@myml`）；在默认关闭的 Labs 下集成 AutoMotion v11 主链路（`#1040`），macOS 公证升级为 `notarytool submit --no-wait` + 抗 `-1001` 状态轮询（`#1054`），更新 macOS 公证发布说明（`#1050`）与 CogFoundry 赞助位（`#1067`），并完成 Slim Waves 21–31 后端核心引擎模块化拆分

### Fixes & Improvements

- **99% Reliability Wave 4 (PR #1051, #1052, #1055, #1056, #1058)**: Added intake `disk_full` HTTP 507 guard, cloner guards, and ETA overflow fix (`#1051`); Visual-First `local_quick_cut` rescue and `cover_frame` 429 circuit breaker (`#1052`); prevented retrying HTTP 413 as `rate_limited` with deep oversized-window halving (`#1055`); fixed cover title, explicit subtitle burn recovery, and `editorial_serif` CJK parity (`#1039`, `#1056`); offloaded blocking sync calls in async routes to eliminate `/health` watchdog stalls (`PYTHON-FASTAPI-5Z`, `#1058`).
- **99% Reliability Wave 5 (PR #1080–#1084)**: Salvaged `local_quick_cut` drafts on transient subtitle ANALYZE failures (`#1080`); recovered `yt-dlp` remux failures via MKV/single-stream and fixed macOS `Resources` ffmpeg path (`#1081`); added `ffmpeg` progress-heartbeat timeout extension and render-phase auto-resume (`#1082`); fell back SenseVoice `RuntimeError` to `whisper_local` and classified network model download errors (`#1083`); retried Windows self-pipe loopback startup with `SelectorEventLoopPolicy` fallback (`#1084`).
- **Community Contributions & Model Expansion (PR #1020, #1043, #1076, #1087, #1088)**: Added MiniMax M4 transcript and frame analysis support (`#1020`, thanks `@octo-patch`); kept wrapped lines of single-language SRT cues instead of dropping the second line (`#1043`, thanks `@agerescue`); clamped provider choice card descriptions to 2 lines with ellipsis and tooltip (`#1076`); skipped zero-length (`start == end`) ASR cues instead of failing the chunk (`#1087`, thanks `@myml`); accepted `.ts` / `.mts` / `.m2ts` MPEG-TS uploads on the project import route (`#1088`, thanks `@myml`).
- **Smart Range Picker, Live Home Progress & Calm UI Craft (PR #1045, #1061–#1063, #1069, #1070, #1074, #1077)**: Delivered zero-modal Smart Range Picker with 12-frame filmstrip thumbnails, chapters, `?t=`, aspect-ratio bubble, and UrlPreview range deduplication (`#1062`, `#1074`); inline live progress bar, stage & ETA on Home cards (`#1061`); Calm Premium skeletons, shared-axis motion, Dialog migration, and top-right `acToast` (`#1063`, `#1069`, `#1070`, `#1077`); Settings 1-click provider switching and OBS/light-mode cleanup (`#1045`).
- **AutoMotion v11 Labs, macOS Notarization & Slim Waves 21–31 (PR #1040, #1050, #1053, #1054, #1059, #1060, #1064, #1067, #1068, #1071, #1073, #1075, #1078, #1085, #1086)**: Integrated AutoMotion v11 behind fail-closed Labs (`#1040`); upgraded macOS notarization to `--no-wait` with resilient status polling (`#1054`); documented macOS Apple Developer ID notarization (`#1050`) and CogFoundry sponsor (`#1067`); modularized `chatgpt_siwc`, `llm_manager`, `sentry_setup`, `llm_emit`, `nle_export`, `llm_stream`, `legacy_migration`, `discourse_index`, `cover_brief`, `image_providers`, `cli`, `mcp_server`, `overlay_fill`, `render`, `cloner`, `stage4_compositor`, `stage1_profiler`, `pipeline`, `closure_verifier`, `game_highlights`, `import_queue`, and `intelligence`.

### 修复与改进

- **99% 成功率 Wave 4（PR #1051、#1052、#1055、#1056、#1058）**：新增导入 `disk_full` HTTP 507、克隆器防错与 ETA 溢出根治（`#1051`）；视觉优先 `local_quick_cut` 救援与封面 429 熔断（`#1052`）；HTTP 413 停止误判限流并递归对半切窗（`#1055`）；修复封面标题、显式字幕烧录恢复与 `editorial_serif` 中文字体一致性（`#1039`、`#1056`）；卸载异步路由中的同步阻塞调用以根治 `/health` 看门狗超时（`PYTHON-FASTAPI-5Z`，`#1058`）。
- **99% 成功率 Wave 5（PR #1080–#1084）**：字幕分析瞬时失败时挽救 `local_quick_cut` 草稿（`#1080`）；`yt-dlp` 混流失败改走 MKV/单流恢复并修复 macOS `Resources` 下 `ffmpeg` 路径（`#1081`）；新增 `ffmpeg` 进度心跳续时与渲染阶段自动续跑（`#1082`）；SenseVoice `RuntimeError` 自动回退 `whisper_local` 并细化模型下载网络错误分类（`#1083`）；Windows 自管道回环启动重试与 `SelectorEventLoopPolicy` 兜底（`#1084`）。
- **社区贡献修复与模型扩展（PR #1020、#1043、#1076、#1087、#1088）**：新增 MiniMax M4 文本与视觉模型支持（`#1020`，感谢 `@octo-patch`）；修复单语换行 SRT 被误拆双语导致丢第二行（`#1043`，感谢 `@agerescue`）；服务商选择卡片描述 2 行截断并支持 Tooltip（`#1076`）；跳过 `start == end` 零长 ASR 字幕防整块转写失败（`#1087`，感谢 `@myml`）；项目导入接口支持 `.ts` / `.mts` / `.m2ts` MPEG-TS 视频上传（`#1088`，感谢 `@myml`）。
- **Smart Range Picker、首页实时进度与 Calm UI 打磨（PR #1045、#1061–#1063、#1069、#1070、#1074、#1077）**：上线零弹窗 Smart Range Picker（URL `?t=`、章节、12 帧胶片缩略图条、比例气泡与预览区间去重，`#1062`、`#1074`）、首页卡片实时进度条/阶段/ETA（`#1061`）、全站骨架屏/共享轴动效/`Dialog` 统一与右上角 `acToast`（`#1063`、`#1069`、`#1070`、`#1077`）以及设置页一键切服务商与表单优化（`#1045`）。
- **AutoMotion v11 Labs、macOS 公证抗断联与 Slim Waves 21–31（PR #1040、#1050、#1053、#1054、#1059、#1060、#1064、#1067、#1068、#1071、#1073、#1075、#1078、#1085、#1086）**：在默认关闭的 Labs 下接入 AutoMotion v11 主链路（`#1040`）；macOS 公证升级为 `--no-wait` 抗网络抖动轮询（`#1054`）；更新 macOS 公证发版说明（`#1050`）与 CogFoundry 赞助位（`#1067`）；完成 11 批核心后端与 Studio 模块拆分。

## [1.7.3] - 2026-12-10

### 要点

#### English
- **Official Apple Developer ID Signing & Notarization for macOS (`#1028`, `#1036`)**: signed the macOS arm64 desktop app, nested Mach-O binaries inside bundled `.whl` archives (with PEP 427 `RECORD` re-hashing), and DMG with an Apple Developer ID certificate, Hardened Runtime, `xcrun notarytool` notarization, stapled ticket, and `spctl -a -vvv` release verification so macOS users can open AutoClip Desktop without Gatekeeper warnings
- **Bilingual Subtitles, Unified `CaptionAppearance` & Clean-Source Export (`#1025`, `#1027`)**: added end-to-end bilingual subtitles (`D#855`), unified `CaptionAppearance` presets with batch sync, full-transcript copy, clean-source (subtitle-free) export (`#999`), and `editorial` vertical safe-zone alignment (`#1026`)
- **1-Key AI Capability Router & Calm Overview Card (`#1022`, `#1029`)**: configure one API key and automatically route analysis, vision, and transcription with runtime fallback and friendly built-in provider brand names on a calm AI overview card
- **99% Reliability Waves 1–3, `PYTHON-FASTAPI-BA` Fix & Modular Slim Waves 16–20 (`#1009`–`#1021`, `#1024`, `#1030`–`#1037`)**: added pre-submit disk guards, completed MP4 render reuse, low-RAM dual-load protection, dirty/truncated JSON salvage, `timeline_empty` rescue, `capabilities` 500 guard, analysis auto-bind, and `PYTHON-FASTAPI-BA` confirmed-preferences sanitization (`#1034`); expanded fail-closed Labs AutoMotion v10–v11.4 (20 Style Kits, Semantic B-Roll Director & pluggable `VideoGenProvider` kernel, `#1024`, `#1030`, `#1032`, `#1033`, `#1035`, `#1037`), added MetaSota sponsor (`#1031`), and modularized core backend/frontend engines (`#1009`, `#1012`, `#1013`, `#1016`, `#1017`)

#### 中文
- **macOS 官方 Apple Developer ID 正式签名与苹果公证（`#1028`、`#1036`）**：首次为 macOS arm64 安装包、内置 `.whl` 嵌套 Mach-O 二进制（按 PEP 427 更新 `RECORD` 哈希）与 DMG 接入个人 Apple Developer ID 证书签名、Hardened Runtime、`xcrun notarytool` 官方公证、`stapler` 钉票与 `spctl -a -vvv` 硬校验，双击打开彻底告别 Gatekeeper 未验证弹窗
- **双语字幕全链路、统一字幕外观预设与纯净原片导出（`#1025`、`#1027`）**：端到端支持双语字幕（`D#855`），上线统一 `CaptionAppearance` 字幕样式预设与批量同步、整篇文稿复制、无字幕纯净原片导出（`#999`）以及 `editorial` 竖屏安全区对齐（`#1026`）
- **单 Key 全能力智能路由与清爽 AI 总览卡（`#1022`、`#1029`）**：填写单个 API Key 即可自动分派分析/视觉/转写能力并具备运行期兜底回退，总览卡以友好品牌名称清晰呈现已连接服务商
- **99% 成功率三波加固、`PYTHON-FASTAPI-BA` 修复与 Slim Waves 16–20 模块化（`#1009`–`#1021`、`#1024`、`#1030`–`#1037`）**：新增提交前磁盘守卫、已完成 MP4 渲染复用、低内存双加载防崩、脏/截断 JSON 挽救、`timeline_empty` 救援、`capabilities` 500 防护、分析模型自动绑定与确认偏好字段清洗（`PYTHON-FASTAPI-BA`，`#1034`）；实验室（默认关闭）升级 AutoMotion v10–v11.4（20 款 Style Kits、语义 B-Roll 导演与可插拔视频生成内核，`#1024`、`#1030`、`#1032`、`#1033`、`#1035`、`#1037`），新增秘塔科技赞助位（`#1031`），并完成后端/前端核心模块拆分（`#1009`、`#1012`、`#1013`、`#1016`、`#1017`）

### Fixes & Improvements

- **macOS Developer ID Signing & Apple Notarization (PR #1028, #1036)**: Enabled Apple Developer ID codesigning, Hardened Runtime entitlements, nested Mach-O signing + PEP 427 `RECORD` re-hashing inside bundled `.whl` archives (`scripts/sign_macos_wheels.py`), `xcrun notarytool` notarization, `stapler` ticketing, and `spctl -a -vvv` verification.
- **Bilingual Subtitles, CaptionAppearance & Clean-Source Export (PR #1025, #1027)**: Delivered end-to-end bilingual subtitle generation/rendering (`D#855`), unified `CaptionAppearance` style presets with batch sync across clips, full-transcript copy, clean-source video export (`#999`), and `editorial` vertical safe-zone protection (`#1026`).
- **1-Key Capability Router & Calm Overview Card (PR #1022, #1029)**: Routed analysis, vision, and ASR automatically from a single verified API key with runtime fallback execution and friendly built-in provider brand names on the overview card.
- **99% Reliability Waves 1–3 & Pre-RC Feedback Fixes (PR #1011, #1014, #1019, #1021, #1034)**: Added pre-submit disk guards, model/vision fallback, SQLite/boot/Zernio hardening, `transcription_empty` diagnosis (`#1011`); added completed MP4 render reuse, low-RAM dual-load guard, dirty/truncated JSON salvage, and `timeline_empty` rescue (`#1014`); fixed `capabilities` 500 guard, telemetry blind spots, analysis auto-bind (`#1019`), pre-RC quick wins `B9/B3/#1005/D#1004` (`#1021`), and stripped extra `target_languages` / `ui_locale` fields from confirmed `Preferences` (`PYTHON-FASTAPI-BA`, `#1034`).
- **Labs AutoMotion v10–v11.4, VideoGenProvider Kernel & Sponsors (PR #1024, #1030, #1031, #1032, #1033, #1035, #1037)**: Added AutoMotion v10.1 4-layer plugin kernel & cinema blocks (`#1024`), pluggable `VideoGenProvider` (Metaso + Dreamina CLI, `#1030`), Semantic B-Roll Director (`#1032`), HTML/GSAP Style Kit engine & face auto-flip (`#1033`), high-info-gain mechanism beats & face-safe 9:16 split (`#1035`), and 20 distinct extract-taste Style Kits (`#1037`, all fail-closed behind Labs), plus MetaSota sponsor documentation (`#1031`).
- **Slim Waves 16–20 Modularization & Observability (PR #1009, #1012, #1013, #1016, #1017)**: Added `RunLogContext` filter, project-isolated `run_heartbeat`, and silent fallback logging (`#1009`); modularized `quick-output.css`, `useModelSettings`, `EditingStylePicker` (`#1012`), `store_parts/`, `framing_parts/` (`#1013`), `llm_providers_parts/`, `provider_validation_parts/` (`#1016`), and `speech_parts/` (`#1017`).

### 修复与改进

- **macOS Apple Developer ID 正式签名与公证（PR #1028、#1036）**：接入个人 Developer ID 正式签名、Hardened Runtime、`scripts/sign_macos_wheels.py`（签 `.whl` 内嵌 Mach-O 并按 PEP 427 重算 `RECORD`）、`xcrun notarytool` 苹果公证、`stapler` 钉票与 `spctl -a -vvv` 硬校验。
- **双语字幕、统一字幕外观预设与纯净原片导出（PR #1025、#1027）**：端到端打通双语字幕生成与渲染（`D#855`）；新增统一 `CaptionAppearance` 样式预设、多切片批量同步、全文复制、无字幕纯净原片导出（`#999`）及 `editorial` 竖屏安全区校准（`#1026`）。
- **单 Key 能力路由与清爽总览卡（PR #1022、#1029）**：支持单 Key 自动路由分析/视觉/转写与运行期兜底回退，并将已连接总览卡中的内置服务商标识映射为友好品牌名称。
- **99% 成功率三波加固与 `PYTHON-FASTAPI-BA` 修复（PR #1011、#1014、#1019、#1021、#1034）**：补齐提交前磁盘预检、模型/视觉兜底、SQLite/启动/Zernio 加固与 `transcription_empty` 诊断（`#1011`）；新增已完成 MP4 渲染复用、低内存双加载防崩、脏/截断 JSON 挽救与 `timeline_empty` 救援（`#1014`）；修复 `capabilities` 500 防护、遥测盲区、分析模型自动绑定（`#1019`）、`B9/B3/#1005/D#1004` 反馈项（`#1021`），以及确认偏好清洗 `target_languages` / `ui_locale`（`PYTHON-FASTAPI-BA`，`#1034`）。
- **Labs AutoMotion v10–v11.4、视频生成内核与赞助更新（PR #1024、#1030、#1031、#1032、#1033、#1035、#1037）**：在默认关闭的 Labs 下落地 AutoMotion v10.1 四层插件内核（`#1024`）、可插拔 `VideoGenProvider`（Metaso + Dreamina CLI，`#1030`）、语义 B-Roll 导演（`#1032`）、HTML/GSAP 风格套件与人脸自动翻转（`#1033`）、高信息增益机制卡与人脸安全 9:16 分屏（`#1035`）以及 20 款差异化 Style Kit（`#1037`），并新增秘塔科技（MiniMax H3）赞助说明（`#1031`）。
- **Slim Waves 16–20 模块化拆分与可观测性（PR #1009、#1012、#1013、#1016、#1017）**：新增 `RunLogContext` 日志上下文、按项目隔离 `run_heartbeat` 与静默降级日志（`#1009`）；拆分 `quick-output.css`、`useModelSettings`、`EditingStylePicker`（`#1012`）、`store_parts/`、`framing_parts/`（`#1013`）、`llm_providers_parts/`、`provider_validation_parts/`（`#1016`）及 `speech_parts/`（`#1017`）。

## [1.7.2] - 2026-12-09

### 要点

#### English
- **Unified Dynamic ASR & Smooth Transcription UX (`#995`, `#1002`)**: added a signed dynamic ASR model catalog with `large-v3-turbo` rollout, on-demand calm ASR setup card, visual-first skip-ASR workflow, and streamlined 2-group dynamic ASR Settings
- **21-Language Multilingual Production Architecture (`#1000`)**: decoupled target output language from platform presets with a unified 21-language registry, root-fixing cross-language subtitle/packaging drift (`#975`)
- **Editorial Clip Engine v2 & UX Polish (`#978`, `#984`, `#989`, `#991`, `#1003`)**: upgraded clip selection to discourse-indexed, quote-aligned discovery with thesis-grounded closure (`#978`) and portable-Python optional `numpy`/`PIL` guards (`#1003`); added the Settings Labs module across all 20 locales with a silent fail-safe AutoMotion backend (`#984`), a flag-gated 1-click single-box home launcher (`studio_one_click_launcher_v1`, `#991`), and smoother onboarding, import readiness, key setup, and StudioEditor layouts (`#989`)
- **Pipeline Hardening, Telemetry Clarity & Slim Waves 8–15 (`#981`–`#983`, `#985`, `#987`, `#988`, `#990`, `#996`–`#998`, `#1001`)**: hardened single-kernel import handoff against duplicate reentry (`#982`), streamed Upload-Post multipart uploads with independent write timeouts (`#981`), separated watchdog timeouts from clean `exit:0` with wake-grace telemetry and lower Sentry noise (`#983`), retired the legacy 6-step orchestrator, and modularized backend/frontend/Tauri core modules with 4-way CI sharding and feature-flag parity (`#985`–`#1001`)

#### 中文
- **统一动态语音转写目录与丝滑转写体验（`#995`、`#1002`）**：新增签名动态 ASR 模型目录与 `large-v3-turbo` 灰度支持，提供按需安静引导卡、纯视觉跳过转写模式以及更清晰的两分组动态语音设置
- **21 语种多语言生产架构（`#1000`）**：将输出语言与发布平台彻底解耦并落地统一 21 语种注册表，从根因修复跨语言字幕与包装漂移（`#975`）
- **编辑级挑片引擎 v2 与首页/实验室体验升级（`#978`、`#984`、`#989`、`#991`、`#1003`）**：挑片升级至语篇索引、原话锚定与论点闭合（`#978`），并加固桌面端便携 Python 无 `numpy`/`PIL` 时的可选依赖降级（`#1003`）；全 20 语种新增设置实验室（Labs）与静默容错 AutoMotion 后端（`#984`），灰度接入首页单框一键启动（`studio_one_click_launcher_v1`，`#991`），并打磨新手引导、导入就绪态、密钥配置与编辑器布局（`#989`）
- **主链路加固、遥测提纯与 Slim Waves 8–15 模块化瘦身（`#981`–`#983`、`#985`、`#987`、`#988`、`#990`、`#996`–`#998`、`#1001`）**：加固单核导入交接防重复重入（`#982`），Upload-Post 改为流式上传与独立写超时（`#981`），遥测精准区分看门狗超时与正常 `exit:0` 并增加休眠唤醒宽限期与 Sentry 降噪（`#983`）；彻底退役旧 6 步编排器，完成后端/前端/Tauri 核心模块拆分与 4 路 CI 分片及特性开关一致性校验（`#985`–`#1001`）

### Fixes & Improvements

- **ASR Unified Catalog & Smooth UX (PR #995, #1002)**: Introduced a signed dynamic ASR catalog supporting `large-v3-turbo` rollout with offline fallback, an on-demand calm ASR card during import, visual-first skip-ASR flow, and 2-group dynamic ASR Settings.
- **21-Language Multilingual Production Architecture (PR #1000)**: Built a canonical 21-language registry decoupling language from platform presets across transcription, analysis, captions, and packaging, root-fixing `#975`.
- **Editorial Clip Engine v2 & Portable Runtime Guards (PR #978, #1003)**: Added discourse indexing, quote-aligned clip discovery, and thesis-grounded closure to improve hook coherence and complete thought boundaries (`#978`); guarded optional `numpy`/`PIL` imports across `editorial_v2` and `automotion` for minimal portable desktop Python runtimes (`#1003`).
- **Labs, AutoMotion, 1-Click Launcher & UX Polish (PR #984, #989, #991)**: Added Settings Labs across 20 locales with a fail-safe AutoMotion backend (`#984`), flag-gated 1-click single-box home launcher (`#991`), and refined onboarding, import readiness, API key setup, and `StudioEditor` layout (`#989`).
- **Import Handoff, Streaming Publish & Telemetry Accuracy (PR #981, #982, #983)**: Prevented duplicate single-kernel import reentry (`#982`), switched Upload-Post multipart uploads to streaming with an independent write timeout (`#981`), and distinguished watchdog timeouts from clean `exit:0` with wake-grace handling and Sentry noise reduction (`#983`).
- **Slim Waves 8–15 Modularization & CI Parity (PR #985, #987, #988, #990, #996, #997, #998, #1001)**: Retired the legacy 6-step orchestrator, dead settings/sync routes, offline scripts, and unused CSS; split `src-tauri/backend_manager`, `settings.py`, `jobs.py`, `studio.py`, `stage4_composer`, `PlatformConnectors`, `StudioEditor`, and `PublishClipPage` into focused modules; sharded CI backend tests 4-way and enforced feature-flag parity.

### 修复与改进

- **统一动态 ASR 目录与丝滑转写 UX（PR #995、#1002）**：新增带离线兜底的签名动态 ASR 模型目录与 `large-v3-turbo` 灰度能力，上线按需安静引导卡、纯视觉跳过转写流程与两分组动态语音设置。
- **21 语种多语言生产架构（PR #1000）**：建立 21 语种统一注册表并解耦平台预设与目标语言，打通转写、挑片、字幕与包装全链路，根治 `#975`。
- **编辑级挑片引擎 v2 与便携运行时可选依赖加固（PR #978、#1003）**：引入语篇索引、金句/原话对齐发现与论点闭合机制，显著提升短视频开场抓手与叙事完整度（`#978`）；加固 `editorial_v2` 与 `automotion` 在桌面端便携 Python 无 `numpy`/`PIL` 环境下的可选导入与安全降级（`#1003`）。
- **设置实验室、1-Click 首页启动器与交互打磨（PR #984、#989、#991）**：全 20 语种新增 Labs 实验模块与静默容错 AutoMotion 后端（`#984`），在特性开关下接入首页单框一键启动（`#991`），并优化新手引导、导入就绪提示、密钥填写与编辑器布局（`#989`）。
- **导入交接、流式发布与遥测提纯（PR #981、#982、#983）**：加固单核导入交接防止重复重入（`#982`）；Upload-Post 多段上传改为流式传输并配置独立写超时（`#981`）；区分看门狗超时与正常 `exit:0`、补充唤醒宽限期并清理 Sentry 噪声事件（`#983`）。
- **Slim Waves 8–15 架构瘦身与 CI 分片（PR #985、#987、#988、#990、#996、#997、#998、#1001）**：退役旧 6 步编排器、废弃路由、离线脚本与无用样式，模块化拆分 `src-tauri/backend_manager`、`settings.py`、`jobs.py`、`studio.py`、`stage4_composer`、`PlatformConnectors`、`StudioEditor` 与 `PublishClipPage`，并将后端 CI 拆分为 4 路并行分片同时强制特性开关一致性校验。

## [1.7.1] - 2026-12-09

### 要点

#### English
- **Studio Editor Playback & Full-Transcript Editing (`#945`/`#974`)**: added source vs. rendered clip preview toggle (aligned with download output), fast-seek lossless preview for long recordings, segmented & full-transcript one-click copy/paste, dual-timestamp subtitle jump, trailing-punctuation toggle, resizable split pane, and per-clip template retention across all 20 locales
- **Single-Track Studio Architecture & Durable Multi-Task Queue (`#916`, `#961–#971`)**: unified desktop and single-container Docker onto an SQLite-backed durable batch import queue (retiring Celery/Redis/Flower), retired legacy dual-track manual clip/collection UI routes with idempotent zero-copy migration of legacy projects into Studio Drafts, removed 136 dead files (`-36,346` lines), and cut frontend initial bundle size by `-76%` with lazy-loaded 20 locales (including new Persian/Farsi support `#872`)
- **Windows HTML Templates, Burned-In Subtitles, NLE Export & Multilingual Packaging (`#952`, `#955`, `#958`, `#967`, `#968`)**: fixed Windows Playwright `ProactorEventLoop` subtitle/template rendering (`#959`/`#960`), VFR audio-video subtitle sync (`#946`), 20-locale packaging (`#948`), Simplified/Traditional Chinese subtitle script matching (`#952`), silence-valley clip boundaries with causal cold-open absorption (`#958`), fractional-rate (`23.976/29.97/59.94 fps`) CMX 3600 EDL alignment (`#967`), and duplicate burned-in source caption prevention in NLE exports (`#968`)
- **Failover, Desktop Lifecycle & Publish Hardening (`#953`, `#954`, `#956`, `#957`, `#973`, `#976`)**: repaired `v1.7.0` cross-provider failover, provider-model mismatch guards, vision budget handling, and SenseVoice diagnostics (`#954`); hardened Tauri macOS process-group shutdown, Windows upgrade cleanup, IPC security pinning, 20-locale tray menus (`#956`), isolated subprocess `cv2` probing (preventing macOS first-import GIL stalls), and a `>=60s` health-watchdog tolerance (`#976`); added per-project store locks, queue cancellation deadlock fixes (`#953`), cross-filesystem `EXDEV`-safe publish-kit ZIP staging, and null-safe publish connector overview handling (`#973`)

#### 中文
- **全新 Studio 编辑器播放与整篇字幕编辑体验（`#945`/`#974`）**：支持原片顺播与成片预览一键切换（预览与下载严格同源）、长录屏无损快进预览、字幕分段与全文一键复制/整篇粘贴、点击字幕双时间跳转、句尾标点开关、可拖动分界线以及每条切片保持所选模板，全 20 语种齐全
- **单轨 Studio 架构大收敛与持久化多任务队列（`#916`、`#961–#971`）**：桌面端与 Docker 统一收敛至单容器 SQLite 持久化批量队列（全面退役 Celery/Redis/Flower 五容器栈），退役旧版双轨手动切片/合集入口并通过零拷贝幂等桥接将历史老项目无缝映射为 Studio 草稿；物理删减 136 个死文件（净减 36,346 行），前端首屏 bundle 直降 76% 并支持 20 语种按需懒加载（新增波斯语 Farsi 全链路支持 `#872`）
- **Windows HTML 模板压字幕、NLE 导出与多语种字幕精配（`#952`、`#955`、`#958`、`#967`、`#968`）**：根治 Windows Playwright `ProactorEventLoop` 模板与压字幕丢失（`#959`/`#960`）、VFR 音画字幕同步（`#946`）、20 语种智能包装（`#948`）与中文字幕简繁脚本精准匹配（`#952`）；升级切片首尾静音谷闭合与因果冷起句吸附（`#958`）；修复非整数帧率（`23.976/29.97/59.94 fps`）NLE EDL 切点偏移（`#967`）及原片已烧录字幕重复附加问题（`#968`）
- **跨商容错、桌面生命周期与发布链路加固（`#953`、`#954`、`#956`、`#957`、`#973`、`#976`）**：修复 `v1.7.0` 跨服务商 Failover、服务商-模型错配守卫、视觉预算与 SenseVoice 诊断（`#954`）；加固 Tauri macOS 进程组零孤儿退出、Windows 覆盖升级清理、IPC 安全锁定、20 语种托盘（`#956`），改为独立子进程探活 `cv2` 根治 macOS 首次导入 GIL 阻塞并将健康守护容忍窗口放宽至 `>=60s`（`#976`）；补齐后端项目细粒度锁与队列取消防死锁（`#953`）、Docker 跨卷打包 ZIP 防 `EXDEV` 及前端发布连接器空指针容错（`#973`）

### Fixes & Improvements

- **Studio Editor Playback & Transcript Upgrades (PR #945, #974)**: Added source-vs-rendered preview toggle with rendered timeline and cut-point subtitle jumping (preview and download share the exact rendered version, retries supported after interrupted compatible-preview preparation, auto-prepare uses fast remux only); added segmented and full-transcript editing, whole-transcript copy/paste, dual-timestamp jumps, trailing-punctuation toggle, hardened legacy cue matching & out-of-scene cue seeding, resizable split pane, auto-distributed template cards, per-clip template retention, and full-frame preservation on auto-framing fallback.
- **NLE Export & Chinese Subtitle Script Matching (PR #952, #967, #968)**: Aligned non-drop-frame CMX 3600 EDL source and timeline cut points for fractional-rate footage (`23.976`, `29.97`, `59.94 fps`, #967); stopped adding duplicate source subtitles to NLE exports when captions are already burned into the picture while preserving explicitly edited/translated cues (#968); matched equivalent Chinese script and region tags on Studio link imports and skipped mismatched-script auto-captions when the video specifies Simplified or Traditional Chinese (#952).
- **Single-Track Studio Convergence, Legacy Migration & Durable Queue (PR #916, #961, #962, #965, #966, #969, #970, #971)**: Added an idempotent zero-copy bridge migrating legacy projects/clips into Studio drafts and jobs (#969); retired legacy manual clip/collection workbench UI and exclusive routes (#970); unified desktop and single-container Docker onto an SQLite-backed durable multi-task batch import queue without Celery/Redis/Flower (#916, #971); removed 136 unreachable files (`-36,346` net lines), consolidated templates onto shared `ACSvgKit` (`-55%`), unified multi-gen `title_art`, and hardened template archive packing (#961, #962, #965, #966).
- **Windows Playwright Templates, Multilingual Packaging, Subtitles & Clip Boundaries (PR #864/#872, #932, #937, #946, #948, #955, #958)**: Fixed Windows Playwright `ProactorEventLoop` HTML template and burned-in subtitle rendering (#959/#960), VFR subtitle sync (#946), 20-locale packaging (#948), Traditional Chinese handling (#937), `UserVars` / `camera_path` guards (#955), and zero-length Shorts scenes (#932); added Persian/Farsi (`fa`) support across ASR, packaging, captions, and UI (#872); improved clip boundary trimming for leading tail bleed, cold-open causal anchor absorption, and trailing stub removal (#958).
- **Failover, Backend Concurrency, Tauri Lifecycle, Frontend Perf & Publish Hardening (PR #884, #886, #940, #953, #954, #956, #957, #973, #976)**: Repaired cross-provider failover, Gemini/DashScope endpoint and provider-model mismatch guards, vision budget accounting, and SenseVoice diagnostics (#954); added per-project store locks, queue cancellation deadlock fixes, event-loop unblocking, and subprocess hardening (#953); hardened Tauri macOS process-group sidecar shutdown, startup timeout, IPC pinning, CSP, 20-locale tray menus, Windows upgrade cleanup (#956), isolated subprocess `cv2` readiness probing with install-owner guard, and `>=60s` runtime health-watchdog tolerance (#976); lazy-loaded 20 locales & routes (`-76%` initial bundle) and fixed desktop pollers, editor lag, telemetry fields, cached project list refresh, batch instructions, branded outro discoverability, and quit guards (#884, #886, #940, #957); staged publish-kit ZIPs in the target directory for cross-filesystem `EXDEV` safety and guarded partial publish connector overview payloads (`AUTOCLIP-FRONTEND-W`, #973).

### 修复与改进

- **Studio 编辑器播放与字幕编辑升级（PR #945、#974）**：支持原片顺播与成片预览切换（含成片时间轴和按导出剪点的字幕跳转，预览与下载使用同一成片版本；兼容预览中断可重试，自动准备仅做快速封装、完整转码由用户主动触发）；支持字幕分段与全文编辑、整篇复制粘贴、双时间跳转和去句尾标点开关，加固旧字幕匹配、场景外字幕补种与输入框重置；编辑面板支持跟手拖动调整宽度与模板卡片自动分布，所有适用自动切片沿用所选风格，自动取景回退时保留完整画面。
- **NLE 导出修复与中文字幕简繁精配（PR #952、#967、#968）**：修复 `23.976`、`29.97`、`59.94 fps` 素材在非丢帧 CMX 3600 EDL 导出中的原片与时间线切点偏移（#967）；素材已有烧录字幕时 NLE 导出不再重复添加原字幕，同时保留显式编辑或翻译的字幕（#968）；Studio 链接导入选择中文字幕时精准匹配同字形的书写系统与地区标签，视频明确标注简/繁体时跳过异字形自动字幕（#952）。
- **单轨 Studio 大收敛、老项目迁移与持久化队列（PR #916、#961、#962、#965、#966、#969、#970、#971）**：新增老项目与历史切片零拷贝幂等映射为 Studio 草稿与任务的迁移桥（#969）；退役旧版手动切片/合集双轨工作台 UI 与旧专属路由（#970）；退役 Celery/Redis/Flower 五容器栈，统一桌面端与单容器 Docker 至 SQLite 持久化多任务批量导入队列，支持重启续跑与托管素材副本（#916、#971）；物理清删 136 个死文件（净减 36,346 行），抽取共享 `ACSvgKit` 模板引擎（瘦身 55%）、统一多代 `title_art` 并加固模板包打包校验（#961、#962、#965、#966）。
- **Windows Playwright 模板压字幕、多语种包装与切片边界优化（PR #864/#872、#932、#937、#946、#948、#955、#958）**：修复 Windows Playwright `ProactorEventLoop` 导致的 HTML 模板与压字幕丢失（#959/#960）、VFR 音画字幕同步（#946）、20 语种智能包装（#948）、繁中输出（#937）、`UserVars`/`camera_path` 守卫（#955）与 Shorts 零时长片段（#932）；全链路新增波斯语（Farsi）转写、包装、字幕与界面支持（#872）；升级切片边界裁切以收敛首尾静音谷、吸附因果冷起句并剔除尾残（#958）。
- **跨商容错、并发锁、Tauri 退出清理、前端首屏提速与发布容错（PR #884、#886、#940、#953、#954、#956、#957、#973、#976）**：修复 `v1.7.0` 跨服务商 Failover、服务商-模型错配守卫、视觉预算与 SenseVoice 诊断（#954）；新增后端项目细粒度存储锁、队列取消防死锁、事件循环防阻塞与子进程加固（#953）；加固 Tauri macOS 进程组零孤儿退出、启动超时、IPC 安全锁定、CSP、20 语种托盘、Windows 覆盖升级清理（#956），改为独立子进程探活 `cv2`（含安装归属防撞保护）并将运行期健康守护容忍窗口放宽至 `>=60s`（#976）；20 语种与路由懒加载使首屏 bundle 缩小 76%，修复桌面轮询泄漏、编辑器卡顿、首页刷新闪烁、批量指令/品牌片尾入口与退出保存守卫（#884、#886、#940、#957）；修复 Docker 跨卷打包发布包 ZIP 触发 `EXDEV` 及前端发布连接器局部数据空指针（`AUTOCLIP-FRONTEND-W`，#973）。

## [1.7.0] - 2026-12-07

### 要点

#### English
- **End-to-End Failover & Self-Healing Pipeline (`v1.7.0` Reliability Release)**: added bounded same-provider multi-candidate failover, cross-provider auto-escape across verified backup connections (with 401/402/429 pause-and-resume checkpoints), and durable post-analysis checkpoints with local LLM budget rescue so long jobs survive upstream spikes and restarts
- **2-Second Save-Time JSON & Vision Probe + Live Model Discovery**: settings now verify real structured JSON and vision readiness in 2 seconds with automatic self-healing fallback across live `/models` generations (plus fast Gemini probing), highlight proven **Recommended · Proven** presets with clear sponsor disclosures across all 20 locales, and gently warn on tiny/unstable models
- **"Never Come Home Empty-Handed" Fallback Chain & Dual-Track ASR**: automatic platform auto-caption recovery, bidirectional cloud↔local ASR fallback, visual↔subtitle multimodal degradation, and a deterministic local quick-cut fallback slicer (clearly badged so creators can edit and export immediately)
- **Desktop Environment, Download, Editor & Per-Clip Render Resilience**: added macOS/Windows wake locks, non-ASCII/long-path safe staging, `<2 GB` disk prechecks, a 5-tier YouTube client ladder with daily rate-limited `yt-dlp` hot updates & rollback, cached hardware-encoder probing, per-clip plain-safe retry with partial delivery, HTML template preservation in the clip editor, and Japanese Kana / extended-Latin cover font fixes

#### 中文
- **全链路自动容错与断点自愈（`v1.7.0` 成功率总攻版）**：新增同服务商多候选模型自动故障转移、跨已验证备用商 2 跳自动逃生（含 401/402/429 断点暂停续跑）以及分析后持久化断点与本地长片预算兜底抢救，大幅压低上游抽风与进程重启导致的中断失败
- **配置保存 2 秒真实探活 + 最新模型自动前置**：保存设置时 2 秒实测真实结构化 JSON 与视觉能力，按实时 `/models` 语义版本自动前置最新一代模型并支持 404/429/503 自愈切换与 Gemini 极速探活；全 20 语言高亮「推荐 · 实测稳出」认证预设与清晰赞助标识，并对弱型号给出温和提醒
- **「永不空手而归」终极保底链与双轨转写互备**：无人工字幕时自动复用并清洗平台自动字幕，打通云端↔本地 ASR 互备与视觉↔字幕多模态降级；大模型持续输出异常时自动启用本地音频能量/语义保底切片（显式标注「快速保底成片 · 可编辑导出」）
- **桌面环境自愈、下载 5 级梯子、编辑器模板保留与逐片保底渲染**：新增 macOS/Windows 防休眠锁、非 ASCII/超长路径安全暂存、`<2 GB` 磁盘预检、YouTube 5 级客户端阶梯与每日限频 `yt-dlp` 热更新回滚、硬件编码器指纹缓存、单片失败降级纯净重试与部分交付、编辑器保留 HTML 模板样式以及日文纯假名/扩展拉丁封面字体修复

### Fixes & Improvements

- **Multi-Layer Provider Failover, Local Context & Gateway Hardening (PR #877, #878, #893, #905, #931, #933, #938)**: Added bounded same-provider preset candidate failover on transient 400/429/5xx/timeout/invalid responses, cross-provider 2-hop escape across already-verified backup connections, 401/402/429 pause-and-resume checkpoints preserving SRT & Step 1–4 progress, multi-layer retry-stack caps, local Ollama/LM Studio `num_ctx` & thinking detection, Gemini 3.x/4.x vision low-thinking with 400 retry, `reasoning_content` JSON recovery, stop-retrying classification for Chinese insufficient-balance / Gemini geo-block / local OOM across 20 locales, Shengsuanyun (`ssy`) router `architecture`/`support_apis` recognition with video-model blocking, and gateway compatibility fixes for PoYo, APIMart (`qwen3.8-flash` default + all-locale sponsor disclosure), CometAPI (`gemini-2.5-flash` vision default), and Infistar.
- **2-Second Save-Time Probe, Live Model Ranking & Certified Setup UI (PR #880, #885, #896, #920, #921, #927, #928)**: Upgraded quick validation to verify real structured JSON (`json_incompatible`) and vision readiness with one-click model autofix; dynamically promoted latest live `/models` generations ahead of static defaults with 404/429/503 auto-heal and fast Gemini `thinkingLevel="LOW"` probing; streamlined provider grid cards, added **Recommended · Proven** highlights and 20-locale group labels, dual-metric Certified Setup SQL, and nightly provider E2E probing.
- **Ultimate Fallback Chain, Auto-Captions, Checkpoints & Dual-Track ASR (PR #881, #882, #901, #902, #905)**: Added same-language platform auto-caption recovery and deduplication; wired visual→subtitle fallback, minimal-prompt retry, and the deterministic `local_fallback_slicer` with explicit UI badge and `fallback_origin` telemetry split; added fingerprint-verified `production_checkpoint.json`, wider local LLM budgets (60m/180m/40m) with `JobDurationExceeded` rescue, cloud↔local ASR mutual fallback, subtitle→visual fallback, jittered `file_lock` backoff, and stdlib socketpair noise filtering.
- **Desktop Environment, Download, Editor, Render & 3-Round Sentry Hardening (PR #871, #874, #875, #879, #888, #889, #890, #892, #894, #895, #897, #907, #910, #917, #927, #928, #929)**: Preserved HTML template styles during clip-editor exports (#869) and added per-frame `framing_track.json` sidecar export; fixed Windows SIWC OAuth vision 401, SQLite transient retries, Windows `framing.py` `FileExistsError`, UTF-8 subprocess decoding on GBK Windows, Japanese Kana & extended-Latin cover font selection, `cancelled` / `DownloadError` telemetry attribution, `cloner.py` `ContextVar` concurrency, and Zernio/Bilibili error handling; added Level-4 `libx264` fallback, cached hardware-encoder probe, per-clip plain-safe retry with partial delivery, desktop wake locks, ASCII staging, 5-tier YouTube `yt-dlp` ladder + atomic hot-update rollback, and the 30-scenario Hell Matrix gate (`scripts/verify_success_rate_matrix.py`).

### 修复与改进

- **多层服务商故障转移、本地上下文与中转网关兼容加固（PR #877、#878、#893、#905、#931、#933、#938）**：为预设模型补齐非鉴权/非欠费异常下的同商多候选切换、跨已验证备用商 2 跳逃生、401/402/429 保留 SRT/Step1–4 断点续跑及多层重试栈上限；新增本地 Ollama/LM Studio 上下文探测与思考控制、Gemini 3.x/4.x 视觉低思考及 400 重试、`reasoning_content` 结构化 JSON 挽救、中文欠费/地区封锁/本地 OOM 止损分类（20 语种文案）、胜算云（`ssy`）路由 `architecture`/`support_apis` 识别与视频模型拦截；修复 PoYo、APIMart（默认 `qwen3.8-flash` 与全语种赞助标识）、CometAPI（视觉默认 `gemini-2.5-flash`）与 Infistar 协议兼容问题。
- **2 秒保存期探活、最新模型动态排序与认证配置 UI（PR #880、#885、#896、#920、#921、#927、#928）**：升级保存期快速探活为真实 JSON（`json_incompatible`）与视觉实测并支持一键切换推荐模型；按实时 `/models` 语义版本号自动前置最新通用模型并支持 404/429/503 自动自愈探活与 Gemini `thinkingLevel="LOW"` 提速；精简服务商列表卡片，全 20 语种接入「推荐 · 实测稳出」高亮、弱型号提示与模型分组翻译，同步落地认证配置分层 SQL 与每晚自动探活。
- **终极保底切片、自动字幕、持久化断点与双轨 ASR（PR #881、#882、#901、#902、#905）**：补齐平台自动字幕兜底清洗、视觉→纯字幕与极简 Prompt 重试、确定性本地保底切片器、卡片标注与 `fallback_origin` 独立埋点分流；新增带源文件指纹校验的 `production_checkpoint.json` 持久化断点、本地模型 60m/180m/40m 预算与超时抢救、云端↔本地 ASR 互备、字幕→视觉兜底、`file_lock` 抖动退避与 socketpair 噪声过滤。
- **桌面环境自愈、编辑器模板、渲染加固与三轮 Sentry 专项清零（PR #871、#874、#875、#879、#888、#889、#890、#892、#894、#895、#897、#907、#910、#917、#927、#928、#929）**：编辑器编辑自动草稿时保留并生效 HTML 模板样式（#869），新增逐帧 `framing_track.json` 导出；根治 Windows SIWC OAuth 视觉 401、Windows SQLite 瞬时重试、`framing.py` `FileExistsError`、中文 Windows GBK 子进程 UTF-8 解码、日文纯假名与扩展拉丁封面字体回退、`cancelled`/`DownloadError` 成功率归因纠偏、模板克隆 `ContextVar` 并发竞态与 Zernio/B 站报错降级；新增第 4 级纯净 `libx264` 软编兜底、硬件编码缓存、单片纯净重试与部分交付、防休眠锁、ASCII 安全暂存、YouTube 5 级客户端阶梯热更新回滚以及 30 场景地狱矩阵门禁。

## [1.6.9] - 2026-12-05

### 要点

#### English
- Major **pipeline stability & crash-resilience upgrade**: isolated local transcription (`faster-whisper`) and 3D framing/matting into protected worker processes with automatic recovery after unexpected restarts, pre-render disk space guards, and tray stop/restart confirmation when jobs are active
- Smarter **local AI, transcription & video link reliability**: auto-scaled local Ollama clip windows to `num_ctx` with automatic parameter fallback, widened Gemini 503/404 fallback, bidirectional Whisper/SenseVoice fallback with queued batch transcription, independent `yt-dlp` hot updates, and stale-proxy / YouTube download fallback
- Added **Unified 13-Platform Publish Connectors**: connect and publish clips across 13 social platforms (via Zernio & Bluesky) with a streamlined platform picker
- Improved **editing, rendering & usability**: preserve source framerates up to 60fps, respect explicit output language overrides, add one-click full subtitle copy, allow cancelling Whisper downloads and active runs, and harden editor saves & trim rebasing

#### 中文
- **主链路稳定性与防崩自愈全面升级**：本地转写与 3D 抠像/取景隔离至受保护子进程，异常重启后支持有界自动断点续跑，新增渲染前磁盘空间守卫与任务进行时的托盘启停二次确认
- **本地模型、转写与链接下载容错加固**：本地 Ollama 自动按 `num_ctx` 缩放挑片窗口并自动剔除不兼容参数，拓宽 Gemini 503/404 回退链，Whisper 与 SenseVoice 双向自动兜底并支持批量排队转写，新增独立 `yt-dlp` 热更新通道与失效代理/YouTube 下载回退
- **全新统一 13 平台一键发布连接器**：精简平台选择器并接入统一发布网关（支持 Zernio 与 Bluesky 覆盖 13 大主流社媒平台）
- **剪辑、渲染与交互体验优化**：最高保留 60fps 原片帧率与成比例码率、严格遵循用户指定的输出语言、新增一键复制全文字幕、支持随时取消 Whisper 安装与停止运行中任务，并加固编辑器保存序列化与裁剪回写

### Fixes & Improvements

- **Crash Isolation & Bounded Auto-Resume (PR #852, #857, #859, #860, #862)**: Isolated `faster-whisper` transcription, ONNX `subject_matte`, and `cv2` framing into short-lived subprocess workers with live progress and graceful fallback so native crashes no longer take down the backend; added bounded automatic resume for interrupted runs after unexpected restarts; routed desktop tray stop/restart through `QuitGuard` confirmation; added a pre-render disk space guard before FFmpeg encodes.
- **Pipeline Self-Repair, Chunk Splitting & Budget Resilience (PR #819, #821, #847, #848, #849, #850, #853, #861)**: Hardened structured LLM output self-repair and graceful degradation (#803); introduced progress-heartbeat adaptive job budgets and vision timeout frame step-down (#801); split oversized Step 1/Step 2 and clip-finder chunks on timeout or context-length errors; settled short-highlights-only runs as `partial` and auto-scaled local clip-finder windows to Ollama `num_ctx`; stripped unsupported Ollama thinking/response_format params on 400 and widened the Gemini 503/404 fallback chain; added vision transient/Gemini-429 retries, render `loudnorm`/static-crop fallbacks, wider HTML `ffv1` encode tail, and SIWC transient stream retries.
- **ASR & Download Resilience (PR #820, #823, #837, #840, #841, #851, #858, #866, #867)**: Added independent `yt-dlp` hot-update channel, stale-proxy direct bypass, YouTube SABR client fallback, non-YouTube format fallback, and typed `PipelineFailure` preservation for unreadable/incomplete links; enabled bidirectional local Whisper/SenseVoice fallback, queued concurrent SenseVoice batch transcriptions (#856), PyAV-to-FFmpeg decode recovery, inline Whisper install gating and cancellation (#838), unsupported link submit feedback (#831), and `opencv-python-headless<5` runtime self-healing with 3D back-text head anchoring.
- **Unified 13-Platform Publish Connectors (PR #832)**: Introduced unified Platform Connectors UX, streamlined `PlatformPicker`, and `PublishGateway` supporting Zernio and Bluesky across 13 social platforms.
- **Editor, Render & Output Polish (PR #818, #822, #835, #839)**: Respected explicit user output language overrides (#815); preserved source framerate up to 60fps with proportional bitrate scaling; added one-click full subtitle copy and hardened `COMMIT_SAVED` boundaries; serialized in-flight editor saves, rebased cue trims, and logged sanitized render stderr (#824).
- **Scheduled Provider Promotions & Docs Cleanup (PR #833, #836, #842, #843, #844)**: Added scheduled launch (`starts_at`) and auto-expiry (`ends_at`) windows for dynamic sponsor configs; migrated website links across 20 READMEs to `autoclip.tv` and pruned obsolete internal docs.

### 修复与改进

- **子进程防崩隔离与异常重启断点续跑（PR #852、#857、#859、#860、#862）**：将 `faster-whisper`、ONNX 人物抠像与 `cv2` 画面追踪隔离至短生命周期受控子进程并带实时进度与降级兜底，底层异常不再拖垮主后端；新增意外重启后的有界自动断点续跑、托盘停启 `QuitGuard` 二次确认以及渲染前磁盘空间守卫。
- **主链路自愈、超长分片与自适应预算（PR #819、#821、#847、#848、#849、#850、#853、#861）**：加固结构化输出自修复与降级（#803）；引入进度心跳自适应任务预算与视觉超时降帧（#801）；对超长 Step 1/Step 2 与挑片窗口按超时/上下文超限自动拆分；仅产出短高光时结算为 `partial`，并按 Ollama `num_ctx` 自动缩放本地挑片窗口；补齐 Ollama 400 参数剥离、Gemini 503/404 扩链回退、视觉 429 重试、渲染 `loudnorm`/静态裁切降级、HTML `ffv1` 编码尾部宽容度与 SIWC 瞬断重试。
- **本地转写与链接下载加固（PR #820、#823、#837、#840、#841、#851、#858、#866、#867）**：新增独立 `yt-dlp` 热更新通道、失效代理直连绕过、YouTube SABR 客户端回退与非 YouTube 格式兜底；实现本地 Whisper/SenseVoice 双向自动兜底、SenseVoice 批量并发排队转写（#856）、PyAV→FFmpeg 解码恢复、Whisper 安装/任务运行随时取消（#838）、不支持链接明确报错（#831）及 `opencv-python-headless<5` 运行时自愈。
- **统一 13 平台发布连接器（PR #832）**：上线统一 Platform Connectors 交互、精简 `PlatformPicker` 及 `PublishGateway`（Zernio + Bluesky）。
- **编辑器、高帧率渲染与输出语言优化（PR #818、#822、#835、#839）**：严格遵循用户显式指定的输出语言（#815）；保留最高 60fps 原片帧率并按比例缩放码率；新增一键复制全文字幕并加固 `COMMIT_SAVED` 边界；串行化编辑器并发保存、修正裁剪字幕偏移并记录脱敏渲染错误（#824）。
- **定时配置窗口与文档整理（PR #833、#836、#842、#843、#844）**：支持动态服务商配置的定时上线（`starts_at`）与到期自动下线（`ends_at`）窗口；20 语 README 官网链接迁移至 `autoclip.tv` 并清理过时文档。

## [1.6.8] - 2026-12-03

### 要点

#### English
- Streamlined **Clip Editor & Unified `VideoCard`**: unified clip, draft, and output cards with dark cinema backdrop, non-overlapping duration badge, inline title edit, compact feedback modal, visual frame cover generator with dedicated **Cover** tab, and a focused 3-tab editor (`Frame | Captions | Cover`) alongside one-click **NLE Project Export** (Jianying / CapCut / Premiere / DaVinci / FCP)
- Fixed **#798 infinite autosave loop** after one-click portrait framing (draft revision incrementing every 1.5s) and **#796 portrait blur bars** on already-vertical videos in `classic` / `tiktok` exports
- Fixed **v1.6.7 P1 pipeline stability cluster** (PR #800, Refs #799): forwarded `source_window` to visual analysis for >2h videos, cached rejected Ollama thinking params (`think` / `reasoning_effort`) and tolerated bracketed frame refs in `decode_json`, added zero-balance precheck (`GET /user/balance`) for DeepSeek before billable calls, and ran `preflight.check` on subtitle-less retry to stop `whisper_not_installed` loops
- Resolved **4 confirmed Major issues** from PR #794 (SIWC cancellation propagation, model-specific validation failure precedence, classic bare fallback layout safety, live updater deferral check) and **portrait HTML template aspect guard & editorial right-rail caption bounds** (PR #782, Refs #765, thanks `@YxYL6125`)

#### 中文
- **统一 `VideoCard` 与极简 3-Tab 编辑器收口**：统一高光片、草稿与成片卡片视觉与交互（影院暗底、不遮挡时长角标、行内改标题、轻量反馈弹窗、常显模板与可视化抽帧封面生成器），编辑器收敛为清爽三栏（`画面 | 字幕 | 封面`），并正式提供 **NLE 工程无损导出**（剪映 / CapCut / Premiere / DaVinci / FCP）
- 修复 **#798 一键竖屏后自动保存无限循环**（草稿版本号每 1.5 秒自增、永远判定未保存）与 **#796 竖屏原片在 `classic` / `tiktok` 下异常出现模糊背景条**的问题
- 修复 **v1.6.7 主链路 P1 稳定性聚类**（PR #800，关联 #799）：超长视频窗口（`source_window`）透传至视觉分析防止秒崩、缓存 Ollama 混合思考模型被拒参数并兼容正文帧号方括号、DeepSeek 零余额调用前免费预检（零计费拦截 HTTP 402）、Windows 无字幕链接重试前置 `preflight.check` 阻断 `whisper_not_installed` 死循环
- 合入 **PR #794 四项高危修复**（SIWC 取消信号穿透、单模型校验失败优先级、经典裸视频兜底 `window` 布局容错、自动更新延迟判断读取实时任务数）以及 **PR #782 竖屏 HTML 模板切横屏保护与 `editorial` 字幕右侧安全区收敛**（关联 #765，感谢 `@YxYL6125`）

### Fixes & Improvements

- **Unified `VideoCard`, Lean 3-Tab Clip Editor & Visual Cover Generator**: Consolidated `ClipCard`, `DraftResultCard`, and `OutputVariantCard` into a single `VideoCard` with synchronized aspect/duration/cover display, inline title editing, compact feedback modal, always-visible templates on the home page, QuickTime-style trim/split with smooth handle dragging, inline scene-filtered caption editing, and a dedicated **Cover** tab with visual frame capture and lightbox preview; retired the standalone Hook tab in Edit to keep the editor focused as a lean 3-tab escape hatch (`Frame | Captions | Cover`).
- **Autosave Stability (#798)**: Passed `sentSnapshot` on `COMMIT_SAVED` so backend-normalized default fields (such as `CropPoint.ease = 0` after one-click portrait auto-framing) cleanly reconcile to `saved` instead of looping 1.5s autosaves.
- **P1 Pipeline Stability & Portrait Blur Fix (PR #800, Refs #799, #796)**: Forwarded `source_window` into `intelligence.analyze()` and `analyze_game_chapters()` so trimmed windows of >2h videos validate and sample strictly within `[start, end]`; added a thread-safe 10-minute `(base_url, model)` cache for rejected Ollama `think`/`reasoning_effort` params and allowed scalar bracket citations alongside a unique JSON object in `decode_json()`; added fail-open DeepSeek `GET /user/balance` precheck (`billable_calls_before_failure = 0`); enforced `preflight.check` on `retry_command` for local subtitle-less media; kept already-portrait sources in `crop` mode on non-interview vertical platforms instead of adding blur bars and wired `ImportOptions.portrait_layout` into `_apply_framing()`.
- **SIWC, Settings, Render & Updater Hardening (PR #794)**: Propagated `JobStopped`/`ProjectDeleted`/`ServiceRestarted` out of `call_responses_stream()`, enforced explicit model-specific validation failures even when account probe failed with `unknown`, normalized non-bare `window` layout to `fit` in classic bare-video fallback, and read live `runningCount` before presenting desktop update prompts.
- **Portrait HTML Template Aspect Guard & Editorial Caption Bounds (PR #782, Refs #765, thanks `@YxYL6125`)**: Skipped portrait-only HTML overlays (`downgrade_reason="aspect_mismatch"`) when exporting non-portrait drafts, scaled fallback ASS `PlayRes` and nameplate geometry to the actual output dimensions, bounded `#zh .p.acc` wrapping with centered pop origin, and tightened `editorial` right safe inset (`140px`) on right-rail platforms (`douyin`, `tiktok`, `instagram_reels`, `youtube_shorts`).
- **Docs & Sponsor Housekeeping (PR #784, #791, #795)**: Added SSY Cloud sponsor credits across all 20 READMEs and fixed broken links in `SECURITY.md` (thanks `@es-77`).

### 修复与改进

- **统一 `VideoCard`、极简 3-Tab 编辑器与可视化封面生成器**：将原有三种卡片统一为 `VideoCard`，同步画幅/时长/封面与行内标题编辑，优化反馈弹窗与首屏常显模板；重构双栏编辑器并保留 `画面 | 字幕 | 封面` 三大核心标签页，新增抽帧可视化封面与大图预览。
- **一键竖屏自动保存循环修复（#798）**：在 `COMMIT_SAVED` 中传入 `sentSnapshot` 比对发送快照，避免后端补全 `CropPoint.ease = 0` 等默认值后被误判为持续未保存而无限触发 1.5s 自动保存。
- **v1.6.7 主链路 P1 稳定性与 #796 竖屏模糊修复（PR #800，关联 #799、#796）**：`intelligence.analyze()` 与 `analyze_game_chapters()` 接入 `source_window` 窗口校验与采样；为 Ollama 混合思考模型新增 10 分钟参数拒绝缓存并在 `decode_json()` 中兼容正文方括号引用；为 DeepSeek 接入 `GET /user/balance` 免费预检（0 余额零计费拦下 402）；在 `retry_command` 补齐无字幕本地素材 `preflight.check`；竖屏原片在无人物轨迹时保持 `crop` 不再强加模糊背景条，并透传 `portrait_layout`。
- **SIWC、模型校验、渲染兜底与更新弹窗加固（PR #794）**：SIWC 流式解析穿透取消/删除/重启异常；账号未知探测告警不再屏蔽已明确失败的单模型校验；经典渲染裸视频兜底将 `window` 布局归一为 `fit`；桌面更新提示改为读取实时活跃任务数决定是否延迟弹出。
- **竖屏 HTML 模板画幅守卫与 `editorial` 字幕安全区（PR #782，关联 #765，感谢 `@YxYL6125`）**：草稿切换非竖屏导出时跳过仅支持竖屏的 HTML 叠加层（遥测记录 `aspect_mismatch`）并按实际画幅缩放经典 ASS 与铭牌；约束 `editorial` 强调词折行与居中缩放，并在抖音/TikTok/Reels/Shorts 下收紧右侧安全边距至 `140px`。
- **文档与赞助商整理（PR #784、#791、#795）**：20 语 README 同步胜算云赞助商说明，修复 `SECURITY.md` 失效相对链接（感谢 `@es-77`）。

## [1.6.7] - 2026-12-02

### 要点

#### English
- Fixed **Sign in with ChatGPT (Beta)** connection tests, settings save readiness, and Studio generation failures (#771, #773, #772, #759): repaired SSE UTF-8 decoding, `JOSEError` token verification, accurate upstream error classification (`network_error` / `stream_interrupted` / 403 / 404), OAuth save persistence, and live account model discovery in Settings
- Hardened **Google Gemini 404 & 503 resilience**: official Gemini text, vision, and connection tests now automatically fall back across `gemini-2.5-*`, `gemini-3.*`, and `gemini-3-flash-preview` on retired-model 404s and active clip-job 503 overload spikes (including chained 404 → 503 fallback to `gemini-3.5-flash-lite`)
- Fixed **Ollama local 404/400 failures & `cover_frame` vision storms**: classified Ollama's `model '...' not found` 404 as `MODEL_NOT_FOUND` (unlocking automatic fallback to pulled local models), stripped top-level `reasoning_effort` and retried local HTTP 400 non-stream, capped local `cover_frame` thumbnails, added a `cover_frame` circuit breaker, and auto-substituted vision-unsupported 400 preset models (e.g. APIMart `deepseek-v4-flash`)
- Integrated community fixes for **Final Cut Pro FCPXML 1.10 schema order** (`#770`, thanks `@Deeeeex`), **macOS `Heiti SC` Chinese subtitle rendering hang** (`#778`, fixes `#777`, thanks `@pedroberaldo87`), **Korean Hangul full-width caption wrapping** (`#776`, thanks `@jasonkim9068`), and **DashScope ASR `/v1` URL normalization**

#### 中文
- 修复 **ChatGPT 订阅登录（Beta）连接测试、设置保存与成片失败**（#771、#773、#772、#759）：修复 SSE 流 UTF-8 解码与事件解析、`JOSEError` 令牌校验、`network_error`/`stream_interrupted`/403/404 错误精准归类、OAuth 连接保存就绪判定，并支持在设置页直接刷新展示账号可用模型列表
- 全面加固 **Google Gemini 404 与 503 自动回退**：官方 Gemini 文本、视觉与连接测试现已覆盖 `gemini-2.5-*`、`gemini-3.*` 与 `gemini-3-flash-preview` 下线 404 及剪辑任务期间 503 过载回退（支持 404 → 503 链式继续回退至 `gemini-3.5-flash-lite`）
- 修复 **Ollama 本地 404/400 失败与 `cover_frame` 视觉重复刷错**：修复 Ollama `model '...' not found` 404 误报为 `bad_base_url` 的问题（解锁连接测试自动切换本机已拉取模型）；剥离顶层 `reasoning_effort` 并对本地 400 增加非流式重试；为 `cover_frame` 增加 `(base_url, model)` 熔断器与本机候选图上限，并在预设模型视觉 400 不支持时自动切换同服务商视觉模型（解决 APIMart `deepseek-v4-flash` 高频 400）
- 合入社区修复：**Final Cut Pro FCPXML 1.10 子元素顺序**（PR #770，感谢 `@Deeeeex`）、**macOS 中文字幕 `STHeiti` → `Heiti SC` 卡死修复**（PR #778，修复 #777，感谢 `@pedroberaldo87`）、**韩文音节全角字幕换行宽度**（PR #776，感谢 `@jasonkim9068`），以及 **DashScope 云端转写 `/v1` 地址规范化**

### Fixes & Improvements

- **Sign in with ChatGPT (SIWC) Transport, Save Readiness & Live Models (#771, #773, #772, #759)**: Switched `openai_responses_transport.py` SSE parsing to explicit UTF-8 byte decoding (`iter_lines(decode_unicode=False)`) with `budget_watch` and cancellation checkpoints, handled `response.done`, object `delta`, `output_text.done`, and `failed`/`incomplete` terminal events, caught `JOSEError` in `verify_id_token`, kept freshly refreshed access tokens usable during transient JWKS outages, mapped all SIWC transport error codes away from `unknown`, recognized connected `oauth_status` in `connectionReady`/`persistableConnection`, and enabled live `chatgpt_subscription` model discovery with a Refresh action in `ProviderDetail`.
- **Clip-Finder Window Splitting, Retries, 5xx/Transport Classification, Proxy Parity & Atomic Reload**: Automatically bisected oversized (`HTTP 413` / context-length `400`) or output-truncated (`finish_reason=length/max_tokens`) clip-finder windows and skipped safety-blocked windows in multi-window runs; separated transport retries (up to 3 exponential-backoff retries) from format repairs (2 attempts) and let multi-window transient exhaustion drop only the failed window while preserving surviving clips; classified all HTTP 5xx (including Cloudflare 520–524 HTML and 529 JSON), HTML `200` proxy pages (`bad_endpoint`), Gemini safety/empty-candidate responses (`ModelResponseInvalid`), and real transport/socket exceptions (`httpx.TransportError`, `requests.RequestException`, `OSError`, `[WinError 10054]`, malformed SSE) accurately; added production direct-without-proxy retry matching validation; made `LLMManager` hot-reload atomic, exposed `init_error_type` to distinguish provider initialization errors from missing API keys, allowed unclassified `unknown` probe warnings without hard-blocking generation, and unified local concurrency (`workers() == 1`) via `is_local_model` for LAN/IPv6 Ollama.
- **Gemini 404 & 503 Resilience**: Added shared bounded `gemini_fallback_candidates()` across `GeminiProvider.call()`, Studio `vision_call()`, and `provider_validation._validate_resolved()` covering `gemini-2.5-*`, `gemini-3.*`, and `gemini-3-*` (`gemini-3-flash-preview`) 404s, active clip-job 503 overloads, chained 404 → 503 recovery, and in-session remembering of 404 fallback models so subsequent chunks skip repeated 404 probes.
- **Ollama 404/400 & Vision Cover-Frame Hardening**: Matched `model ... not found` HTTP 404 as `UpstreamErrorType.MODEL_NOT_FOUND` in `upstream_errors.py`; stripped top-level `reasoning_effort` and added single non-stream 400 fallback for local URLs in `OpenAIProvider.call()` and `intelligence.vision_call()`; classified vision HTTP 400 rejections as `vision_unsupported` with preset auto-substitution; capped local `cover_frame` candidates to 3×256px thumbnails and added a 10-minute `(base_url, model)` circuit breaker in `cover_design.py`.
- **Job Orchestration, Visual/Timeline Resilience, Render & Updater Hardening**: Relaxed the legacy 4-step timeline `min_clip_sec` floor when strict filtering drops all candidates; dropped individual out-of-bounds visual highlights instead of discarding the whole batch and kept `scan` highlights when dense `refine` times out; capped LLM boundary refinement to `AUTO_RENDER_LIMIT`, obeyed local concurrency, and degraded to sentence bounds on step timeout; prevented transient progress-write lock errors from aborting healthy renders; moved `confirm_project` preflight checks outside `store.lock`; auto-retried transient render failures (e.g. Windows `WinError 32` file locks) once before settling as `partial`; recognized transcribed `metadata/*.srt` on resume (and cleared it on fresh redo); degraded subtitle translation 300s step timeouts to original captions; reported `timeline_empty` instead of `completed` when manual content slicing yields zero drafts; added bundled `NotoSansSC-Medium.ttf` font fallback, `ffprobe` video-stream tail clamping, full HTML overlay exception downgrade to `classic`, overlong hook ellipsis truncation, `preflight` duration fallback, unified retryable atomic renames, safe temp-dir cleanup, working Whisper `HF_HUB_DOWNLOAD_TIMEOUT` / `HF_HUB_ETAG_TIMEOUT`, and desktop updater deferral while generation/render jobs are active.
- **DashScope Cloud ASR URL Normalization**: Normalized custom DashScope URLs ending in `/v1` before appending `/api/v1` in `cloud_transcription.py` to prevent `/v1/api/v1` HTTP 404s.
- **FCPXML 1.10 DTD Compliance (PR #770, thanks `@Deeeeex`)**: Reordered `<asset-clip>` children in `backend/services/studio/nle_export.py` to match the FCPXML 1.10 schema (`<adjust-transform>` before `<marker>` and `<title>`).
- **macOS `Heiti SC` Subtitle Fallback, Redesigned Drag-to-Applications DMG & Smoke Verification (PR #778, fixes #777, thanks `@pedroberaldo87`)**: Replaced the nonexistent `STHeiti` font family with `Heiti SC` in macOS subtitle fallback configuration, enabled real CJK subtitle rendering (`subtitles=True`) in `scripts/verify_macos_bundle.py`, and redesigned the macOS DMG installer with a Calm Premium Retina (`@2x`) drag-to-`Applications` layout, custom volume icon, and deterministic `.DS_Store` icon alignment.
- **Korean Hangul Caption Layout Width (PR #776, thanks `@jasonkim9068`)**: Counted precomposed Hangul syllables as full-width cells in `caption_layout.py` so Korean and mixed Korean/Latin lines wrap within the line limit.
- **Release Tooling Guardrail**: Extended `scripts/bump_version.py` to keep `server.json`, `mcpb/manifest.json`, and `mcpb/pyproject.toml` synchronized and verified in `--check`.

### 修复与改进

- **ChatGPT 订阅登录（SIWC）流式传输、保存就绪与实时模型列表（#771、#773、#772、#759）**：将 `openai_responses_transport.py` 改为显式 UTF-8 字节流解码并接入 `budget_watch` 与取消检查点，补全 `response.done`、对象 `delta`、`output_text.done` 及 `failed`/`incomplete` 终态处理；在 `verify_id_token` 中捕获 `JOSEError` 且在 JWKS 短暂不可达时不阻断已刷新令牌；全量映射 SIWC 传输错误码避免落入 `unknown`；在前端 `connectionReady`/`persistableConnection` 中识别已连接 OAuth 状态；并在设置页接入实时模型发现与刷新按钮。
- **挑片窗口二分、重试、5xx/传输异常分类、代理直连一致与热重载原子性**：在挑片遇到上下文超限（`413`/超长 `400`）或输出截断（`finish_reason=length/max_tokens`）时自动将窗口二分续跑，多窗口遇到内容拦截跳过单窗保留其余片段；将挑片传输重试（最多 3 次指数退避）与格式修复（2 次）解耦计数，多窗口瞬时失败只丢该窗口保留其余成功片段；精准归类全部 5xx（含 Cloudflare 520–524 HTML 与 529 JSON）、HTML `200` 错页（`bad_endpoint`）、Gemini 内容拦截/空候选（`ModelResponseInvalid`）及真实传输/断流异常；为生产 OpenAI/Gemini 请求补齐坏代理直连回退；将 `LLMManager` 热重载改为先建后换，暴露 `init_error_type` 区分初始化异常与缺密钥，未分类 `unknown` 探测告警不再永久阻断生成，并统一用 `is_local_model` 判定本地并发（内网/IPv6 Ollama 并发=1）。
- **Gemini 404 与 503 自动回退**：在 `GeminiProvider.call()`、Studio `vision_call()` 与 `provider_validation._validate_resolved()` 中接入统一的 `gemini_fallback_candidates()` 回退策略，覆盖 `gemini-2.5-*`、`gemini-3.*`、`gemini-3-flash-preview` 404、剪辑任务 503 过载、404 → 503 链式回退，并记住 404 回退成功后的模型避免后续分片重复踩 404。
- **Ollama 404/400 与 `cover_frame` 视觉保护**：在 `upstream_errors.py` 中将 `model ... not found` 404 识别为 `MODEL_NOT_FOUND`；剥离顶层 `reasoning_effort` 并对本地地址 400 补齐一次非流式重试；将模型视觉 400 拒收归类为 `vision_unsupported` 并对预设模型自动替换同服务商视觉模型；在 `cover_design.py` 中对本地模型限缩至 3 张 256px 缩略图并加入 10 分钟 `(base_url, model)` 熔断器。
- **任务编排、视觉/时间线兜底、渲染与自动更新防中断加固**：旧版 4 步时间线全被过滤时自动放宽最短时长下限；视觉高光按条剔除越界候选并在精扫超时时保留粗扫结果；边界精修按 `AUTO_RENDER_LIMIT` 收敛、遵守本地并发并在步骤超时后降级为句界对齐；渲染进度写入遇锁超时不再中断健康成片；`confirm_project` 释放全局锁后再做外部探测；渲染遇到瞬时文件锁（`WinError 32` 等）在结算为 `partial` 前自动重试一次；断点续跑同时识别转写写入 `metadata/*.srt` 的字幕并在“从头重做”时清理；渲染期翻译 300s 步骤超时降级保留原字幕；手动内容切片零草稿准确报错 `timeline_empty`；补齐内置 `NotoSansSC-Medium.ttf` 字体兜底、`ffprobe` 视频流尾部裁切、HTML 覆盖层全量异常降级经典渲染、超长开头文案自动截断省略号、`preflight` 时长探测兜底、产物改名重试、临时目录安全清理、Whisper `HF_HUB_DOWNLOAD_TIMEOUT` / `HF_HUB_ETAG_TIMEOUT` 生效修复，以及存在制作中项目时延迟弹出桌面自动更新并禁用一键重启。
- **DashScope 云端转写 URL 规范化**：在 `cloud_transcription.py` 中去除末尾 `/v1` 后再拼接 `/api/v1`，避免拼出 `/v1/api/v1` 404。
- **FCPXML 1.10 节点顺序修复（PR #770，感谢 `@Deeeeex`）**：按 FCPXML 1.10 DTD 规范调整 `nle_export.py` 中 `<asset-clip>` 子元素顺序（`<adjust-transform>` 位于 `<marker>` 与 `<title>` 之前）。
- **macOS `Heiti SC` 字幕字体回退、全新 Retina 拖入安装 DMG 与冒烟验证（PR #778，修复 #777，感谢 `@pedroberaldo87`）**：将 macOS 字幕默认回退字体从不存在的 `STHeiti` 替换为系统内置 `Heiti SC`，在 `scripts/verify_macos_bundle.py` 中开启真实中文字幕渲染验证，并全新设计了 macOS DMG 安装界面（`@2x` Retina 引导背景、精排左右卡片与箭头动线、`Applications` 快捷入口与自定义卷标图标）。
- **韩文全角字幕换行宽度修复（PR #776，感谢 `@jasonkim9068`）**：在 `caption_layout.py` 中将预组合韩文音节按全角宽度计算，修复韩文及韩英混排字幕超宽溢出。
- **发版版本号同步防呆**：扩展 `scripts/bump_version.py`，同步更新并校验 `server.json`、`mcpb/manifest.json` 与 `mcpb/pyproject.toml`。

## [1.6.6] - 2026-12-01

### 要点

#### English
- Redesigned the **Studio Editor Workbench**: 3-pane desktop layout with a collapsible draft rail, continuous multi-scene virtual timeline (trim, split, undo/redo, autosave), direct stage framing drag, and contextual inspector
- Added **Hook Studio (First 3 Seconds)**: generate 3 opening hook headlines with multi-select batch version creation, plus an independent grounded **Highlight Lead-in** switch to preview and prepend a high-energy soundbite at `0:00`
- Added **Native NLE Project Export**: export non-destructive timelines with synchronized SRT subtitles and `[HOOK]` markers to **Premiere Pro / DaVinci Resolve (XML)**, **Final Cut Pro (FCPXML)**, **EDL**, and **JianyingPro / CapCut** (including 1-click local desktop draft writing)
- Added **Source Timeline** on the project results page (#761), expanded the **Turnkey MCP Agent Ecosystem** (#758), fixed the **Windows Sign in with ChatGPT 2560-byte Credential Manager loop** via DPAPI (#760), and updated the default blank OpenAI cover model to `gpt-image-2.5-flare` (#764)

#### 中文
- 全新升级 **Studio 三栏精剪工作台**：左侧可折叠草稿列表、底部连续多镜头虚拟时间轴（支持修剪、分割、撤销/重做与自动保存）、画面直拖取景与右侧分 Tab 检查器
- 新增 **「开场 · 黄金前 3 秒」（Hook Studio）**：一键生成 3 种角度的开场大字方案并支持多选批量存为新版本，同时独立支持「高光原声前置」开关，可试听并把精彩片段前置到 `0:00` 冷开场
- 新增 **剪辑工程无损导出（NLE Export）**：支持导出 **Premiere Pro / DaVinci Resolve（XML）**、**Final Cut Pro（FCPXML）**、**EDL** 与 **剪映 / CapCut 草稿**（桌面端支持直写本机剪映/CapCut 草稿目录），完整保留分段、画幅构图、字幕与 `[HOOK]` 标记
- 新增项目结果页**原片时间线**与全量切片翻页修复（#761）、升级 **MCP Agent 工具生态**（#758）、修复 **Windows 端 ChatGPT 订阅登录 2560 字节凭据超限死循环**（#760），并将 OpenAI 封面留空默认模型更新为 `gpt-image-2.5-flare`（#764）

### Fixes & Improvements

- **Studio 3-Pane Workbench (`studio_workbench_v2`)**: Rebuilt `StudioEditor` into a 3-pane desktop workspace with a collapsible `ClipRail`, continuous `TimelineStrip` (drag-trim handles, playhead split `S`, one-click Tight Cut, keyboard shortcuts, undo/redo, and 1.5s autosave), direct horizontal crop drag on the video stage, contextual `EditorInspector`, and quick workbench entrypoints on `ProjectCard` and `ProjectDetailPage`.
- **Hook Studio — First 3 Seconds (`studio_hook_studio_v1`)**: Added `Scene.role` (`main` / `hook`), reserved `Draft.audio_tracks` for upcoming multi-track audio workflows, added `POST /api/v1/studio/{project_id}/hook-variants` (3 orthogonal hook headline angles + strictly grounded highlight cue candidates), and built `HookPanel` with multi-select batch draft creation, decoupled **Highlight Lead-in** audition & `0:00` prepend toggle, `[HOOK]` NLE markers, and `studio_hook_applied` analytics.
- **Native NLE Project Export (`studio_nle_export_v1`)**: Added `backend/services/studio/nle_export.py` and Studio NLE routes (`/nle/destinations`, `/drafts/{draft_id}/export-nle`, `/nle/{artifact_id}`) supporting Premiere/Resolve FCP7 XML, Final Cut Pro FCPXML 1.10, CMX 3600 EDL, and JianyingPro / CapCut `draft_content.json` (ZIP archive download or direct local draft folder write in desktop mode), integrated into the Export dialog via a `Render MP4 | Export NLE Project` switcher with `studio_nle_exported` analytics.
- **Feature Flags & Kill-Switches**: Gated `studio_workbench_v2`, `studio_nle_export_v1`, and `studio_hook_studio_v1` across frontend (`flags.defaults.json`, `flags.ts`, `FlagOverrides.tsx`) and backend (`features.py`, 503 kill-switches in `studio.py`), supporting remote/local overrides, `autoclip_safe_mode`, and `AUTOCLIP_FLAGS`.
- **Source Timeline & Clip Pagination Fixes (#761, thanks `@Deeeeex`)**: Added `SourceTimeline` on the project results page to inspect draft scenes and existing clips along the source video timeline; fixed `projectApi.getClips` pagination beyond 20 clips with explicit incomplete-list retry handling and millisecond timestamps; hardened `PublishClipPage` / `PublishWeekPage` against stale cover responses and cross-project mismatches.
- **Turnkey MCP Agent Ecosystem (#758)**: Expanded `backend/mcp_server.py`, `skills/autoclip`, `.cursor/rules/autoclip.mdc`, and `mcpb/manifest.json` with `list_recordings`, OBS gaming highlight workflows, MCP prompts, and agent recipes.
- **Windows Sign in with ChatGPT Credential Storage (#760)**: Switched Windows SIWC token storage to per-user DPAPI encrypted files (`_WindowsDpapiStore`) with atomic unique temporary file replacement to bypass Windows Credential Manager's 2560-byte `CRED_MAX_CREDENTIAL_BLOB_SIZE` limit, transparently migrating and cleaning up legacy `WinVaultKeyring` entries on read/write/delete.
- **OpenAI Default Cover Model (#764, thanks `@pcbeingused33`)**: Updated the blank-model fallback for OpenAI-compatible cover generation and editing from deprecated `gpt-image-1` to `gpt-image-2.5-flare`.

### 修复与改进

- **Studio 三栏精剪工作台（`studio_workbench_v2`）**：将 `StudioEditor` 升级为左侧可折叠草稿条、中部画幅预览与连续多镜头虚拟时间轴（支持修剪把手、`S` 键分割、一键去停顿、撤销/重做与 1.5s 自动保存）、右侧分 Tab 属性检查器的三栏桌面工作台，支持画面直拖取景，并在首页项目卡片与项目详情页新增快捷切换入口。
- **「开场 · 黄金前 3 秒」（`studio_hook_studio_v1`）**：新增 `Scene.role`（`main` / `hook`）并预留多轨音频结构 `Draft.audio_tracks`；新增 `POST /api/v1/studio/{project_id}/hook-variants` 接口生成 3 个角度的开场大字文案与严基于原片字幕的高光前置候选；右侧新增独立解耦的「开场大字方案」（支持多选批量「存为新版本」）与「高光原声前置」试听/一键前置开关，并同步输出 NLE `[HOOK]` 标记与 `studio_hook_applied` 埋点。
- **剪辑工程无损导出（`studio_nle_export_v1`）**：新增 `nle_export.py` 与 `/nle/destinations`、`/export-nle`、`/nle/{artifact_id}` 接口，支持导出 Premiere / DaVinci Resolve（FCP7 XML）、Final Cut Pro（FCPXML 1.10）、CMX 3600 EDL 及剪映 / CapCut 草稿工程（支持 ZIP 下载与桌面端一键直写本机草稿目录），并接入导出弹窗模式切换器与 `studio_nle_exported` 埋点。
- **新功能 Feature Flag 开关与后端熔断**：为 `studio_workbench_v2`、`studio_nle_export_v1`、`studio_hook_studio_v1` 全链路接入前后端特性开关（默认开启），支持远程/设置页本地开关、`autoclip_safe_mode` 安全模式全关及后端 `AUTOCLIP_FLAGS` 503 紧急熔断。
- **项目结果页原片时间线与切片翻页修复（#761，感谢 `@Deeeeex`）**：新增 `SourceTimeline` 组件按原片时码浏览草稿镜头或已有切片并点击跳转上下文；修复 `projectApi.getClips` 旧版仅拉取第 1 页（20 条）的问题，改为全量翻页去重并补充未加载完整提示与重试按钮；修复发布页异步封面响应覆盖用户编辑的竞态。
- **MCP Agent 生态扩展（#758）**：在 `mcp_server.py`、`skills/autoclip`、`.cursor/rules/autoclip.mdc` 与 `mcpb/manifest.json` 中补齐 `list_recordings`、OBS 游戏高光流、MCP 提示词模板与 Agent 使用配方。
- **Windows ChatGPT 订阅登录凭据超限修复（#760）**：在 Windows 端默认使用用户态 DPAPI 加密文件存储 SIWC OAuth 凭据（采用唯一临时文件原子替换），彻底规避 Windows Credential Manager 2560 字节上限导致的登录成功后仍被踢回未登录的问题，并在读取/写入/注销时自动迁移并清理旧凭据库残留。
- **OpenAI 封面默认模型更新（#764，感谢 `@pcbeingused33`）**：修复 OpenAI 兼容封面生成与编辑在模型留空时仍回落至已停用 `gpt-image-1` 的问题，统一更新为 `gpt-image-2.5-flare`。

## [1.6.5] - 2026-11-30

### 要点

#### English
- Added **One-Click Tight Cut (Remove Pauses)** in the Studio editor: automatically trims dead air and long pauses while protecting spoken captions and speaker-tracking framing, with 1-click undo
- Upgraded **Zero-Key Onboarding**: surfaced **Sign in with ChatGPT (no API key)** and **Local Ollama auto-detect (1-click connect)** directly on the home setup card
- Hardened local Whisper model downloads in mainland China with a direct **ModelScope** fallback source and socket stall timeouts so downloads no longer hang at 0% on `xethub.hf.co` redirects
- Fixed Sign in with ChatGPT (Beta) timeout crashes, Gemini 2.5 Flash probes, "Street" lower third (#751), 4 Windows preview MP4s (`yuv420p`), title toggle (#742), subtitle numbers/sizing (#749/#750), Japanese landscape/SDK, Ollama `qwen3.5`/`gemma4` 400 retries (#752), and Docker self-hosting (#728–#731)

#### 中文
- Studio 编辑页新增「**一键去停顿**（Tight Cut）」：自动剪掉口播中的长停顿与气口，智能避开说话字幕并同步跟随人物取景，支持一键还原
- 首屏引导升级「**免 API Key 极速开局**」：直接露出「用 ChatGPT 订阅登录（免密钥）」与「本机 Ollama 自动发现一键连接」，大幅降低新用户首片门槛
- 加固国内网络下本地 Whisper 模型下载：新增 **魔搭 ModelScope 直连兜底源** 与卡顿超时保护，彻底解决 `hf-mirror` 跳转 `xethub.hf.co` 卡在 0 字节的问题
- 修复 ChatGPT 订阅分析超时崩溃、Gemini 2.5 Flash 探活失败、「街头快剪」纯黑下底（#751）、4 款 Windows 模板预览 `yuv420p`、画面标题开关（#742）、数字/时间断行与旋转字号（#749/#750）、日语横屏与 SDK、Ollama `qwen3.5`/`gemma4` 400 重试（#752）与 Docker 自托管（#728–#731）

### Fixes & Improvements

- **One-Click Tight Cut (Remove Pauses)**: Added `POST /api/v1/studio/{project_id}/trim-silences` and a **Trim pauses** control in the Studio editor settings panel; uses bundled FFmpeg `silencedetect`, protects spoken caption cues, preserves natural breathing padding (`0.14s`), rebases per-scene `crop_track` keyframes across split scenes, and supports 1-click restore.
- **Zero-Key Quick Start & First-Clip Activation**: Added local-only `GET /api/v1/settings/ollama/detect` (800ms localhost probe filtering out embedding models and guarding `<=8GB` laptops against heavy `>=7B` local models) and surfaced 1-click local Ollama connection plus **Sign in with ChatGPT (no API key)** in both the first-run modal (`FirstRunSetup`) and `ImportSetupCard`; added `AQ.` Gemini and `gsk_` Groq key prefix auto-detection with a 1-click **Switch to provider** button in `ProviderFields`; switched official Gemini default concurrency to sequential (`1`) with automatic `429` clip-job fallback to `gemini-2.5-flash-lite`; added coarse anonymous hardware tier telemetry (`ram_tier`, `gpu_tier`), automatic Top-3 first-pass rendering on `<=8GB` low-spec machines, background Whisper warmup after AI setup, VAD-off retry when local Whisper returns an empty transcript, a gentle rate-limited post-save GitHub Star prompt, and native `openai.Timeout` / `openai.DefaultHttpxClient` compatibility for `httpx2 >= 2.17`.
- **Whisper China Download Resilience (ModelScope Fallback)**: Added direct ModelScope (`Systran/faster-whisper-*`) download fallback into the standard local snapshot cache when `huggingface.co` is unreachable, plus bounded `HF_HUB_DOWNLOAD_TIMEOUT` / `HF_HUB_ETAG_TIMEOUT` to avoid indefinite `xethub.hf.co` 0-byte stalls.
- **Sign in with ChatGPT & Gemini 2.5 Flash Reliability**: Fixed `ChatGPTSubscriptionProvider` passing a `(connect, read)` timeout tuple into `_post_stream`'s nested tuple (which threw `ValueError: Invalid timeout` and caused `analyze / timeout` failures across Windows and macOS), plus mapped mid-stream read timeouts cleanly; set `thinking_budget: 0` on official `gemini-2.5-flash` connection and trial probes so `maxOutputTokens=16` is no longer exhausted by thinking tokens.
- **Full-Bleed Street Template & Windows Template Previews (#751)**: Updated the built-in **Street** (`street`) template from a top-1290px window with a solid black lower third to full-bleed `1080×1920` 9:16 framing with a translucent bottom gradient scrim (automatically hidden when no caption or speaker label is shown), while preserving its `1.00 ↔ 1.22` punch-in rhythm; re-encoded `streamer_split`, `gta_wasted`, `streamer_pip`, and `meme_setup` preview MP4s from `yuvj420p` to standard TV-range `yuv420p` for reliable Windows WebView2 playback.
- **Subtitle Typography, Title Toggle & Export Sizing (#742 / #749 / #750, thanks `@HEOJUNFO`)**: Added an on/off toggle (`Packaging.title_enabled`) to hide burned opening/cover title cards and top headlines on card templates like `podcast_dark` while preserving cover artwork titles (#742); preserved commas and colons inside numbers and clock times (`1,000,000`, `10:30`, `16:9`) so they are never respaced or split mid-number (#749); aligned subtitle line budget and font size with the actual output frame including phone `90°/270°` display rotation metadata, and bumped the caption cache key to `_captions-v3` (#750).
- **Japanese & Local Ollama Reliability (#752)**: Extended Japanese language preservation (`effective_audience_language`) to `youtube_long` landscape exports and titles, added native Japanese labels (`ja`) and international fallback to `ac-template-sdk.js`; hardened Ollama `qwen3`/`qwen3.5`/`gemma4` requests with OpenAI-compatible `reasoning_effort: "none"` alongside `think: false` (automatically stripping injected thinking fields on local HTTP 400 in both chat and vision calls) and stripped unclosed `<think>` tags in studio JSON decoding (#752); blocked `pytest` runs from uploading synthetic diagnostics cases to the production Cloudflare Worker.
- **Docker, Logging & Contributor Docs (#728 / #729 / #730 / #731 / #747, thanks `@wqlC`, `@thanhhfishyu`, `@Zotixxx`)**: Fixed Linux `child_guard.py` killing Whisper install subprocesses under Docker PID 1 (#728); preserved Uvicorn `AccessFormatter` tuple arguments during secret redaction (#729); served built web assets from FastAPI in `mode="web"` with corrected Docker Compose ports/healthchecks (#730); untracked runtime artifacts (`backend/dump.rdb`, `backend/system_health_report.json`, #731); added English contributing guide (`CONTRIBUTING.en.md`, #747).
- **Release Infrastructure**: Integrated two-phase SignPath Foundation Windows Authenticode signing pipeline with post-signing Tauri updater `.exe.sig` re-signing in `Desktop Build` (enabled for test signing now, ready for production release signing once the SignPath production certificate is issued).

### 修复与改进

- **一键去停顿（Tight Cut）**：新增 `POST /api/v1/studio/{project_id}/trim-silences` 接口与 Studio 编辑页「一键去停顿」按钮；复用内置 FFmpeg `silencedetect` 检测长停顿，自动避开字幕说话区间并保留 `0.14s` 自然换气，切分镜头时同步重映射 `crop_track` 人物跟随关键帧，支持一键还原停顿。
- **免 API Key 极速开局引导**：新增纯本地 800ms 探测接口 `GET /api/v1/settings/ollama/detect`（自动过滤 embedding 模型并推荐对话模型），并在首页 `ImportSetupCard` 直接提供「一键连接本机 Ollama」与「用 ChatGPT 订阅登录（免密钥）」入口。
- **Whisper 国内下载防卡死（魔搭 ModelScope 兜底）**：当 `huggingface.co` 不可达时自动优先走 ModelScope 官方 `Systran/faster-whisper-*` 直连源写入标准离线缓存目录，同时补齐 `HF_HUB_DOWNLOAD_TIMEOUT` / `HF_HUB_ETAG_TIMEOUT` 防止 `hf-mirror` 跳转 `xethub.hf.co` 长时间卡在 0 字节。
- **ChatGPT 订阅通道与 Gemini 2.5 Flash 探活修复**：修复 `ChatGPTSubscriptionProvider` 将 `(connect, read)` 超时二元组重复嵌套传入 `requests.post` 导致双端分析必现 `Invalid timeout`（`analyze / timeout`）的问题，并补齐流式读取超时捕获；为官方 `gemini-2.5-flash` 连接测试与试跑探测补齐 `thinking_budget: 0`，避免 `maxOutputTokens=16` 被默认思考耗尽导致测试连接失败。
- **街头快剪全画幅优化与 Windows 模板预览修复（#751）**：内置「街头快剪（`street`）」模板由原先上方 1290px 窗口 + 下方纯黑底改为全画幅 `1080×1920` 铺底与底部半透明暗色渐变遮罩（无字幕或无说话人标签时自动隐藏遮罩），同时完整保留 `1.00 ↔ 1.22` 节奏推进；将 `streamer_split`、`gta_wasted`、`streamer_pip`、`meme_setup` 4 套模板预览视频由 `yuvj420p` 重编码为标准 `yuv420p`，解决 Windows WebView2 预览解码失败问题。
- **字幕排版、画面标题开关与导出字号修复（#742 / #749 / #750，感谢 `@HEOJUNFO`）**：为模板成片新增「画面标题/片头」开关（`Packaging.title_enabled`），关闭后可隐藏 `podcast_dark` 等模板画面内压制的片头标题卡与顶部大标题，同时保留封面图标题（#742）；修复数字与时间里的 `,` / `:` / `：`（如 `1,000,000`、`10:30`、`16:9`）被误判为断句符导致插空格或从数字中间换行的问题（#749）；修复原画竖屏、`layout=none` 及手机 `90°/270°` 旋转视频导出时字幕行宽与字号未按实际输出画幅计算的问题，并将字幕缓存键升级为 `_captions-v3`（#750）。
- **日语支持补全与本地 Ollama 稳定性（#752）**：将日语保留逻辑同步补齐至 `youtube_long` 横屏导出与标题生成，为共享模板 SDK（`ac-template-sdk.js`）新增日语标签（`ja`）与非中文国际兜底；为本地 Ollama `qwen3`/`qwen3.5`/`gemma4` 请求同时传入 OpenAI 兼容的 `reasoning_effort: "none"` 与 `think: false`（对话与视觉链路遇本地 HTTP 400 自动剥离思考参数重试一次），并在 Studio JSON 解析中兼容剥离未闭合的 `<think>` 标签（#752）；在 `pytest` 环境下阻断诊断模块向线上 Cloudflare Worker 上报测试数据。
- **Docker 自托管、日志与贡献文档（#728 / #729 / #730 / #731 / #747，感谢 `@wqlC`、`@thanhhfishyu`、`@Zotixxx`）**：修复 Docker 容器 PID 1 环境下 `child_guard.py` 误杀 Whisper 安装子进程（#728）；修复日志脱敏破坏 Uvicorn 访问日志五元组格式导致报错（#729）；支持 `mode="web"` 直接托管前端构建产物并修正 Compose 端口与健康检查（#730）；移除误跟踪的运行时文件（#731）；新增英文贡献指南 `CONTRIBUTING.en.md`（#747）。
- **发版与签名基础设施**：在 `Desktop Build` 中接入 SignPath Foundation Windows 两阶段 Authenticode 代码签名流程与签名后 Tauri 更新器 `.exe.sig` 重签逻辑（现已可用于测试签名验证，待 SignPath 正式证书签发后一键开启正式版签名）。

## [1.6.4] - 2026-11-29

### 要点

#### English
- Added "✦ Clone Style": drop a reference video or link to clone its editing style with live preview
- Added 2 new motion templates, plus custom brand colors, font sizes, and 3D depth controls
- Added Sign in with ChatGPT (Beta) to clip with your existing subscription—no API key needed
- Improved Japanese & Spanish subtitle layout and fixed Ollama and MiniMax provider connections

#### 中文
- 新增「✦ 克隆风格」：上传参考视频或链接，一键复刻同款剪辑模板并实拍预览
- 新增 2 套动效模板，常用模板支持自定义品牌主色、字号与 3D 景深
- 新增 ChatGPT 订阅免 API Key 登录（Beta），有会员即可直接出片
- 优化日语与西语等外语字幕排版，修复本地 Ollama 与 MiniMax 连接问题

### What's New

- **In-App "✦ Clone Style" & Template Manager**: Click **✦ Clone Style** in the template picker (including the empty state) and upload a reference video or paste a link to extract its palette, typography, motion, and 3D depth into a reusable template. Render a 3-second live preview on your imported video, iterate with natural-language tweaks, undo changes, and import/export/uninstall `.zip` template packs under **My Templates**.
- **Brand Kit & 2 Flagship Motion Templates**: Added **Kinetic Slam Pro** (`kinetic_slam_pro`) and **Cinema Card Motion** (`cinema_card_motion`) timeline motion templates. Together with 12 flagship templates (14 total, including all 5 3D depth templates), you can tune accent color, font size (`S/M/L`), and 3D depth inline and save/apply your Brand Kit in one click.
- **Zero-Key AI Subscription Sign-In (Beta)**: Added **Sign in with ChatGPT** at the top of **Settings → AI Models → Official Providers** (tokens stay in macOS Keychain / Windows DPAPI, with automatic vision fallback and a remote safety switch). Also added zero-API-key split clipping for MCP and CLI (`prepare_media` + `render_from_plan` / `autoclip ingest` + `render`) so Claude Code, Codex, and Cursor users can clip directly with their existing subscription.
- **Official Codex & Claude Code Plugin Marketplace (#725, thanks `@GamerDubz`)**: Added plugin marketplace manifests and `.mcp.json` at the repo root so you can install the `autoclip` and `template-cloner` skills plus `autoclip-mcp` with `codex plugin marketplace add zhouxiaoka/autoclip` or `/plugin marketplace add zhouxiaoka/autoclip`.

### Fixes & Improvements

- **Multilingual Subtitles & Editorial Layout (#721 / #726 / #722)**: Fixed accented Latin words (such as Spanish) being split mid-word during word-level ASR alignment, removed overly aggressive subtitle truncation in the `editorial` template, and restored spacing between multi-phrase captions (#726); properly detected Japanese as `ja` and preserved Japanese subtitles/copy on international platforms (#721); added a toggle in editorial templates to hide the source channel attribution badge (#722).
- **Provider & MCP Reliability (#695 / #716)**: Fixed local Ollama `qwen3.5:9b` "Test & Enable" health check failures (#695); migrated `minimax-cn` / `minimax` presets to the OpenAI-compatible `/v1` endpoint and `MiniMax-M3.1-Flash` with backward compatibility for legacy URLs (#716); ignored unexpanded `${AUTOCLIP_API_KEY}` placeholders on MCP startup so saved desktop keys are never overwritten; synced all new UI strings and docs across all 20 locales.

### 新增

- **应用内「✦ 克隆风格」与模板管理**：在模板选择器（含空状态）点击「✦ 克隆风格」，上传参考视频或粘贴链接即可自动解析配色、排版、动效与 3D 景深并生成可复用模板；支持用当前导入视频直接渲染 3 秒实拍预览、自然语言多轮微调、一键撤销，并在「我的模板」中完成 `.zip` 模板包的导入、导出与卸载。
- **品牌色记忆（Brand Kit）与 2 套全新动效标杆模板**：新增 **重锤动效（`kinetic_slam_pro`）** 与 **流光卡片（`cinema_card_motion`）** 2 套时间轴动效模板；连同 12 套高频官方旗舰模板（共 14 套，含全部 5 套 3D 景深模板）均支持单行实时调节主色、字号（`S/M/L`）与 3D 景深，并可一键「存为品牌色 / 套用品牌色」。
- **第三方 AI 订阅免 API Key 接入（Beta）**：在「设置 → AI 模型 → 官方供应商」顶部新增「Sign in with ChatGPT」桌面端一键登录（凭证仅存于系统钥匙串 / Windows DPAPI，支持视觉能力自探降级，并配备云端熔断开关）；同步在 MCP 与 CLI 中新增零 API Key 拆步出片（`prepare_media` + `render_from_plan` / `autoclip ingest` + `render`），让 Claude Code、Codex、Cursor 等用户直接复用自身订阅额度出片。
- **Codex & Claude Code 官方插件市场（#725，感谢 `@GamerDubz`）**：仓库根目录新增插件市场清单与 `.mcp.json`，支持 `codex plugin marketplace add zhouxiaoka/autoclip` 或 Claude Code `/plugin marketplace add zhouxiaoka/autoclip` 一键安装 `autoclip`、`template-cloner` 技能与官方 `autoclip-mcp` 服务。

### 修复与改进

- **多语言字幕与杂志风排版（#721 / #726 / #722）**：修复西语等带重音符号的拉丁语词汇被拦腰切词导致 ASR 词级时间戳对齐失效的问题，移除 `editorial` 模板对字幕的超宽强制截断并补齐多短语空格（#726）；将日语正确识别为 `ja` 并在海外平台保留日语字幕与文案（#721）；为编辑风模板新增可隐藏原频道/出处角标的开关（#722）。
- **模型服务商与 MCP 兼容性（#695 / #716）**：修复本地 Ollama `qwen3.5:9b`「测试并启用」探活失败问题（#695）；`minimax-cn` / `minimax` 预设切换至 OpenAI 兼容 `/v1` 与 `MiniMax-M3.1-Flash` 并自动兼容旧路径（#716）；MCP 启动自动忽略未展开的 `${AUTOCLIP_API_KEY}` 占位符，避免覆盖桌面端已保存密钥；全套新界面文案与文档同步覆盖全部 20 语种。

## [1.6.3] - 2026-11-27

### 要点

#### 中文
- 模板库扩充至 34 套（内置 5 套 + 29 套热更新旗舰模板），新增本地 ONNX 3 层 3D 景深引擎与 `template-cloner` Skill
- 界面语言与文档由 13 语扩展至 20 语（新增意大利语、波兰语、泰语、荷兰语、乌克兰语、印地语、阿拉伯语及 RTL 支持）
- 支持多视频批量导入独立队列（#701）、持久化默认导出目录（#700）、首页一键开关品牌片尾，以及成片卡片 `👎` 轻量反馈标签
- 修复阿里云百炼默认候选模型 403/额度不足自动兜底（#602）、0 片段保护、坏系统代理直连兜底与多处 Windows 稳定性问题
- 新增中英双语 2 分钟桌面版图文动图快速上手指南，并升级 `Pillow` / `tar` 安全依赖

#### English
- Expanded to 34 templates (5 built-in + 29 hot-updatable flagship templates) with a local ONNX 3-layer 3D depth engine and `template-cloner` skill
- Expanded UI and documentation from 13 to 20 languages (+ Italian, Polish, Thai, Dutch, Ukrainian, Hindi, Arabic with RTL support)
- Added multi-video batch import queue (#701), persistent default export directory (#700), one-click branded outro toggle on import, and light `👎` feedback tags on clip cards
- Fixed Bailian preset-model 403/quota fallback (#602), 0-clip protection, broken system-proxy direct fallback, and Windows file-lock / timezone / audio-probe resilience
- Added bilingual 2-minute Quickstart guides with real UI walkthrough GIFs, and patched `Pillow` / `tar` CVEs

### 新增

- **34 套视觉模板 & 本地 ONNX 3D 景深引擎**：新增 29 套热更新旗舰模板（杂志衬线、电影宽幅、红黑钩子、KPI 数据卡、卡拉 OK 胶囊等），其中 5 套支持本地 CPU 运行的 `PP-HumanSeg` ONNX 3 层景深合成，文字自然穿行于人物背后；同步开放 `skills/template-cloner` 复刻技能与模板征集表单。
- **20 语种界面与文档**：在 13 语基础上新增意大利语（`it`）、波兰语（`pl`）、泰语（`th`）、荷兰语（`nl`）、乌克兰语（`uk`）、印地语（`hi`）与阿拉伯语（`ar`，支持 RTL 布局与窄卡防溢出）。
- **批处理与创作者效率**：支持一次导入多条视频并进入独立项目队列（含幂等账本，#701）；桌面端支持记住默认导出目录（#700）；首页导入页新增「自动添加品牌片尾」开关；成片卡片新增 `👎` 轻量问题反馈标签（文字遮挡、封面文案、构图裁切、选段不佳、音画同步）。
- **云端动态服务商与新手引导**：支持停服内置服务商从目录隐藏（#715）、云端配置服务商角标/多语言/首启弹窗解耦；新增中英双语 2 分钟图文动图快速上手教程（`docs/QUICKSTART.md` / `docs/QUICKSTART.en.md`）及 `Show and tell` 防误投下载提示。

### 修复与改进

- **模型校验与连接稳定性**：修复阿里云百炼默认候选模型返回 403/额度不足时未顺延尝试 `qwen-plus` 的问题（#602）；坏系统代理时快速测试与试跑探测均自动回退直连（#704）；细分磁盘满、网络断连与 `httpx` 超时错误归类（#694 / #709）；加快 PyPI 不可达时切国内镜像速度（#711）。
- **0 片段保护与成片质量**：`clip_finder` 放宽孤立短高光的最小时长兜底，`youtube_long` 在无容器时长探测时按草稿跨度推导；`autoclip doctor` 增加 FFmpeg `libass` 检测；竖屏 `TagPill` 与双行字幕分离防遮挡；自动封面标题清洗 ASR 口吃与填充词。
- **Windows 与 Sentry 稳定性**：提升 `file_lock` 并发超时并增加 Windows 瞬时 `PermissionError` 重试；`sample()` 帧提取增加精准 seek 回退；容错 `game_highlights` 非规范模型响应；`_convert_utc_to_local` 改用标准库固定 `UTC+8` 避免 `pytz` 报 `UnknownTimeZoneError`；可选音频静音探测遇到 `OSError` 时安全降级继续出片；修复模板预览播放 `AbortError` 与动态预览缺失报错。
- **安全与合规**：升级 `Pillow 13.0.0`（CVE-2026-112393）与 `tar 7.5.19`（CVE-2026-59873），新增 SignPath Foundation `CODE_SIGNING_POLICY.md`。

## [1.6.2] - 2026-11-26

### 要点

#### 中文
- 新增 3 款短视频包装模板，并支持模板卡片悬停动态预览
- 渲染中断或部分失败时支持一键续渲剩余版本，保留已完成成片、无需重跑分析
- 新增 30 分钟以上长视频本地转写提醒与「只处理前 30 分钟」快捷选项
- 优化 Gemini、DeepSeek、百炼与本地 Ollama 的模型兼容性与解析稳定性，显著提升出片成功率
- 更新提示默认折叠展示完整更新条目，并修复多处下载重试、Windows 文件占用与界面异常

#### English
- Added 3 new short-video templates with animated hover previews on template cards
- Added one-click resume for interrupted or partially failed renders while keeping completed clips
- Added local transcription tips and a quick "First 30 minutes only" option for videos over 30 minutes
- Improved Gemini, DeepSeek, Bailian, and local Ollama reliability and parsing to raise clip success rates
- Collapsed update notes by default with full bullet lists, and fixed download retries, Windows file locks, and UI errors

### 新增

- 模板库新增 `highlight_note`、`meme_setup`、`clean_pill` 3 款短视频包装模板，模板卡片支持悬停动态视频预览，并支持内置与云端模板统一混排展示。
- 支持渲染断点续跑与局部续渲：应用重启中断或部分版本失败时，首页置顶「上次重启中断的制作」一键续跑入口，详情页新增「继续渲染未完成版本」，直接续渲剩余片段并保留已完成成片。
- 链接与本地文件导入新增 30 分钟以上长视频本地转写防超时提醒，支持一键「只处理前 30 分钟」。
- 应用内更新弹窗默认折叠更新说明，展开后按条目完整展示并自动匹配当前界面语言；制作进行中安装更新会给出中断提醒。
- 服务商额度不足时在详情页与设置页提供直达余额/充值的快捷入口。

### 修复与改进

- 优化 Gemini、DeepSeek、百炼与本地 Ollama 的模型调用与解析稳定性：更新 Gemini 默认模型并在遇到已下线预设时自动回退、修复原生端点路径问题、默认关闭结构化步骤不必要思考、放行英文素材原语种标题、放宽本地模型任务预算与小模型 JSON/思考块容错。
- 改进转写与下载恢复：链接预览前置检查本地转写就绪状态、空转写（含游戏解说素材）支持自动回退视觉高光出片、修复百炼云端转写带尾斜杠地址报错、提升视频下载重试与 YouTube HLS 片段失败回退能力、增强 Whisper 模型下载网络抖动重试并放宽常见视频格式导入。
- 修复 Windows 场景下成片落盘、HTML 模板叠层、临时音频清理与示例项目复制的文件占用和磁盘空间提示问题，并修复模板预览、设置离开拦截、OBS 设置与数据库并发锁等多处异常。

## [1.6.1] - 2026-11-25

### 新增

- 支持签名 `v2` 云端动态服务商配置：无需发版即可热更新增、删、改、查 OpenAI 兼容服务商及其多语言信息、推荐顺序与状态通知；已保存的兼容连接在服务商下线后仍保持可用。
- 支持云端动态模板库与社区模板导入：内置滚动 `templates-catalog` 目录、支持导入/卸载 `.zip` 自定义模板包（13 语），新增 GTA VI 创作者包及 3 款游戏分屏 / 画中画模板，并优化单行模板轮播与 YuNet 主播摄像头 ROI 自动识别。
- 自定义 OpenAI 兼容连接支持 HTTP Header 键值对、`reasoning_effort` 和服务商附加 JSON 参数；模型列表、连接测试及文字/视觉调用使用同一配置，Header 值不会随公开设置返回。未配置时保持原行为。（#640 / #643）
- 服务商列表新增未保存修改提示徽章（#668），并支持 DeepSeek Flash 官方视觉模型识别（#692）。

### 修复与改进

- 修复日语假名全角字幕排版计算（#669）及 10 项社区提交的边界与稳定性问题（#678–#687）。
- 修复 9 项线上 Sentry 报错，涵盖异步下载与子进程超时容错、Windows 关停套接字异常收敛、SSE 响应断连处理、字幕与媒体边缘空值防御，以及前端设置与播放器边界异常。
- 仓库默认说明统一为英文主 README，并将 12 语说明与辅助脚本归档整理至 `docs/`、`docker/` 与 `scripts/`。

## [1.6.0] - 2026-11-23

### 直播回放与游戏高光

- 首页新增「直播回放」独立入口，支持 OBS Studio、Twitch、YouTube、Kick、Discord 等 6 个渠道：桌面版支持连接 Twitch / YouTube 频道浏览已结束场次，所有渠道均支持直接导入本地录像并保留来源记录；OBS 手动选场统一回到首页确认发布平台与成片规格，并在后台异步准备与优先无损裁剪。
- Twitch 频道连接后支持整场公开归档一键异步导入（带实时下载进度与取消检查点）；修复并发提交锁、离线断开、翻页选场保留、未连频道不触发系统钥匙串弹窗以及过滤 YouTube 未录像场次。
- OBS 下播自动出片支持官方 OpenAI 与 Gemini 端点、清除已保存密码、修改自动化设置不断连及握手事件缓冲；升级通用游戏高光管线，降低单游戏偏置、收紧视觉复核与计数调用预算，并对 8–15 秒独立短高光支持补上下文/拼片与独立成片两级策略。

### 多语言与剪辑体验

- 界面语言、桌面托盘菜单与项目说明从 8 语扩展至 13 语：新增繁体中文（`zh-TW`，支持自动识别 `zh-TW / zh-HK / zh-Hant`）、德语、印尼语、土耳其语、越南语。
- 统一成片与草稿卡片布局，支持在结果页原地切换平台重做并保留既有成片，完善竖版默认构图与排版规则。
- 修复阿拉伯语字幕排版与标点/音符处理问题。

### 服务商与稳定性修复

- 官方 Gemini 文本补全改为直连原生 REST 接口并保留网络错误归因，修复兼容接口报错导致的分析中断。
- 设置页新增 CometAPI、Novita AI、PoYo AI 预设服务商与官方图标，并支持按界面语言展示对应的服务商推荐与引导链接。
- 设置页样本试跑失败时直接展示明确原因；一次挑片模型调用失败统一归类为可理解的阶段提示，不再误报未分类异常。
- 修复 Windows 含中文或非 ASCII 安装路径与临时目录下自动取景（人脸构图）与画面质检报错的问题。

## [1.5.9] - 2026-11-18

- 首次打开可直接看示例或连接模型剪自己的视频。导入支持直接附字幕，补配转写后可接着使用原素材；成片可直接播放、下载，发布工具按需展开。
- 文件导入时，选视频按钮和格式提示居中对齐。选好后可查看文件名并更换素材。
- 选择剪辑风格时，「新闻」和「电影」会用同一段示例访谈展示构图和字幕，封面和播放预览都有实际画面。
- 导入页仅在需要处理配置问题时给出提示，正常生成时隐藏模型、转写、画面和视频工具的状态列表。

### 默认模型

- 百炼支持为分析和画面理解选择 qwen4-max、为封面选择 qwen-image-2.1-pro。可以先保存账号，稍后补齐用途。一键配置保留已手选的模型。制作时，固定型号失效会提示更换，智能选择可以尝试同服务商的其他型号。
- 单个型号测试失败或旧转写型号失效时，可继续使用同账号的其他型号。离开设置前可以保存或放弃修改，多个窗口同时改同一项时会提示重新载入。

- 重新打开服务商详情后，可用已保存的密钥测试和保存。快速测试与试跑优先使用选中的分析模型，保存设置直接写入，快速测试与样本试跑由用户主动触发。限流与额度耗尽分别提示。
- OpenRouter 详情支持直接粘贴密钥。首次使用密钥向导会从账号列表选择分析模型，也支持手动填写模型 ID。

- 在用途下拉框中搜索服务商或型号，选择后保存。已配置的云服务商在首次取得账号模型列表前也可选择预设分析型号，也可先保存服务商再选型号。首次迁移旧配置时，百炼和 DeepSeek 等已保存的独立服务商账号也可供切换。

### 剪辑结果与发布

- 自动制作和手动导出的成片使用同款可播放卡片，手动草稿保留版本及导出进度。发布文案支持独立编辑、保存和取消；封面随成片自动生成，也可直接重新生成。有图像模型时优先使用模型，未配置时使用视频画面在本机排版。

- 手动竖版高光草稿会保留导入时选择的设计模板，也可在编辑页切换模板后重新导出。
- 跨语言包装在现有时限内为字幕翻译预留时间。样式生成不完整时，结果页会说明保留了译文还是原文。
- 在结果页点「再做一版」即可调整同一份素材的制作参数，查看新方案后确认制作。已有草稿和导出会保留。

- 有草稿的项目按导出状态显示预览、编辑和下载；来源切片与合集可展开查看。发布页可预览和下载所选版本，未配置发布账号时可直接前往设置。

### 失败恢复与诊断

- 旧项目续跑时使用新的字幕高光下限。链接素材在本机缺失时，卡片重试会重新下载并沿用已确认的制作方案。
- 额度耗尽时显示充值或更换令牌的提示，切换密钥后会独立检查余额。
- 保存诊断到本机后可查看导出位置，也可单独提交。短片段转码期间仍可操作其他项目，重启会继续处理待上传或待删除的诊断。

### 要点

相对 1.5.8，这些改动已经合入候选分支 `integration/1.5.9-rc`（截至 #607，`70c3a97a`；说明本身再往后的提交以分支最新为准）。还没有打 tag，也没有转成正式版。下面按三件事分开：已合入代码、生产环境、安装包验收。

- 已合入代码：失败更容易看懂，制作中断和超时会停在明确的一步，竖屏铺满保持 9:16，赞助推荐改为 APIMart。新安装会自动上传失败诊断和本地视频的压缩短片段，用来提高出片成功率；完整原片默认不上传。第一次任务在当前页面变成失败时，有一条几秒后消失的说明，只说会收集这次错误信息，不需要点确认。用链接导入时只发送清洗后的来源链接和日志，不上传下载下来的视频。
- 生产环境：诊断接收服务早于「链接只传地址、不传视频」这次修改。还没有核对生产服务是否已经更新，不能写成端到端已上线。官网下载仍应指向当前正式版，不把这个候选写成最新正式版。
- 安装包验收：更早一次双端包不是这个提交。文档合入后的最终候选还要再打一次 Windows x64 和 macOS arm64 统一包，才能做装包验收。

### 失败和制作

- 字幕高光的最短片段从 20 秒改为 10 秒。容器时长和字幕结尾用同一条 10 秒下限；不到 20 秒、但够 10 秒的口播可以出片，不再在付费选片之后因为差零点几秒被丢掉。8 分钟及以上的时长档不变。
- 桌面服务意外退出后，失败记录会带上退出方式和当时的阶段，便于区分真崩溃和误杀。正常退出不会当成崩溃。
- 下载、链接和模型返回里原先笼统的「意外失败」，会归到能看懂的原因。找不到视频、需要登录、链接不是视频页，都会给出下一步。
- 赞助服务商一类额度会在开始前核对。余额不足时不再空跑，重试改为「核对余额并测试连接」，并写明这次没有发出计费请求，或发出了几次可能计费的请求。探测失败时仍允许继续制作。
- 分析用的模型槽不再接受图片模型。
- 失败卡在项目列表和详情里使用同一套说明和恢复入口。下载失败会写明原因；下载超时后不再把模型设置留在打不开的状态。
- 制作中阻止休眠要等系统确认锁定后才显示。释放失败会再试，避免电脑在制作结束后仍不休眠。
- 字幕包装和发布文案有单独的时间上限。超时会保留已经做好的部分并继续导出；取消、删除和整次制作超时不会被这些步骤的重试拖住。
- 挑片时，额度、登录和接口错误不再被当成格式错误反复重试。空字幕会按实际内容重新转写。人物取景的本地扫描不再占用模型请求的时间，避免扫描结束后把还有时间的任务误判为超时。
- 选定铺满模板时，竖屏成片保持 9:16 裁切。这一点用合成画面验证过；真实用户成片的观感还没有单独验收。

### 推荐和统计

- 赞助推荐改为 APIMart，Infistar 推广已撤下。迟到的推广快照、重启后的序号和解码失败不再把推广丢掉。
- 匿名使用统计减少重复上报。崩溃上报继续避开旧版本和画面理解里的已知噪音，不改变出片成功率的统计口径。

### 帮助改进

- 没有保存过选择时，失败诊断和压缩短片段会自动上传，不必先点确认。项目在当前页面从进行中变成失败时，底部出现一条大约 7 秒后消失的说明，只说会收集这次错误信息，可以打开现有设置。已经关掉的选择会写成这次不会发送，也不会被改回去。看过一次后不再出现。素材范围仍写在设置里。
- 本地视频默认上传失败附近的压缩短片段，大约 60 秒，画面有上限；没有失败时间时用片头约 60 秒。客户端不上传超过 40MB（41943040 字节）的短片段。完整原片默认关闭，只有你打开后才按原文件上传。
- 用链接导入时，只发送清洗后的来源链接和脱敏日志，不上传下载下来的视频，也不为诊断转码。链接里的账号、签名、密钥和本地路径不会发出去；普通视频编号可以保留。清洗不了就只发诊断、不发链接。
- 已上传的诊断由服务端在 14 天后删除。内容只用于排查和改进，不用于训练，不含密钥、字幕正文、项目名或个人路径。
- 失败卡仍可以先预览再单独提交。这一次的素材要逐项勾选。预览里的来源链接和实际提交一致。
- 生产诊断服务还没有按这次「链接只传地址」核对更新。候选分支里的桌面行为不能写成生产已经端到端可用。

## [1.5.8] - 2026-11-02

### 要点

这一版主要让出片更稳。唯一的新功能是密钥引导：从剪贴板识别密钥，或用中转站可选的链接，确认后才写入。

- 单次制作有时间上限。超时会停下来并可以重试，不再一直停在「正在制作」。长思考改为边生成边读取，中途不容易被掐断。
- 制作过程有阶段进度条。失败时会说明停在哪一步；如果这次请求可能已经计费，会提示先核对余额并测试连接。
- 视频不存在、受到限制，或模型服务暂时不可用时，用一句中文说明原因和下一步。桌面服务被意外结束时会自动再启动。
- 复制 API 密钥后可以识别剪贴板；支持 New API 的中转站也可以选配 `autoclip://` 链接。确认后才保存，不会默认写到某一家。
- 字幕不再断在虚词上，标点也不会落到行首或行尾；成片按标准响度导出。短的画面叠加不再把成片截断。

### 新增

- M1：`studio_generation_finished` 补齐 `source_duration_sec` / `platform_count` / `is_first_success_device` / `attempt_index_on_device`；成功率 SQL 增加一次成功、从未成功、按 provider 三图。

- 服务商卡片标出实测成功率（高 / 中 / 低）和典型耗时。推荐里赞助服务商仍排在最前，其后按成功率从高到低；成功率偏低的留在热门，不进推荐。首次设置选「其他」时，会建议先连接 DeepSeek（中文界面在 DeepSeek 与通义里取更高一档）。
- 从任意网站复制 API 密钥后，回到窗口，或在设置里点「识别剪贴板中的密钥」，会判断剪贴板像不像密钥。像的话底部出现提示，确认后才写入。前缀或接口地址能对上唯一一家预置服务商时预选它；对不上、互相矛盾，或只是普通 `sk-` 时由你自己选，不会落到赞助服务商。已有密钥时是替换，取消则保留原来的。无效密钥、没有权限或额度不足会说明没有通过校验，生成仍会被拦住。（#493）
- 支持 New API 一类中转站选配一行 `autoclip://` 链接（`key` 与地址占位符）。点开后只出现确认框，确认才保存密钥。不配这条链接也能照常填写。（#493）

### 修复




- Windows / 桌面关主窗与托盘退出的「正在制作」判定与状态栏 keep-awake 对齐：除 `status=processing` 外，也认 `pending` 以及 `studio_generation_status∈{screening,production,rendering}`。制作中（含「制作中，已阻止休眠」/「制作中 · 查看进度」）关窗必弹「正在制作 / 后台继续 / 仍然退出」，不再在状态滞后窗口直接 `confirm_quit`。（Win e2e tip 25970f2c M3）

- macOS 应用菜单「退出 AutoClip」与 Cmd+Q：用自定义 `MenuItem`（id `quit` + `CmdOrCtrl+Q`）替换 muda 预定义 Quit（`terminate:`，事件环销毁后无法 `prevent_exit`），经 `on_menu_event` 与托盘退出共用 `close-requested`；制作中弹出「正在制作 / 后台继续 / 仍然退出」，选后台继续则进程继续跑。文案随 `set_tray_language` 切换。`ExitRequested` 拦截仍保留作窗销毁等兜底。须 Mac 真机冒烟后再认定生效。（接 #556 假修复）

- 桌面后端被重新拉起后，首页项目列表也会立刻刷新（不再最多等 30 秒轮询），制作中被中断的项目能尽快显示「应用刚重启，这次制作已中断，请重试。」与重试入口。工作室侧此前已由 #502 覆盖。（#487）
- 首页失败项目卡与工作室一致：空文案或裸「错误」也会写出步骤（下载/转写/分析/制作）和人话原因；有计费调用时附带核对余额提示。Win tip 验收时失败卡未拍到，多半是项目仍在制作中；此补强避免首页只剩「处理失败」。（#491）
- 本地小模型（如 Ollama 的 qwen2.5:7b）没能给出可用时间线时，首页项目卡只写「失败」和一句原因，不展示话题数或字幕块数。已连接云端或本机更大的模型时，可以「切换并重试」；没有替代模型时去配置。设置里选中这类模型仍有一行提示，不阻止保存。（#428）
- 导出成片（经典样式和 HTML 模板）按 −14 LUFS 做两遍响度归一；测不到响度时仍用原来的重采样。
- 烧录字幕避头尾，英文不断在 a/the/of/to/and 上；句首 `>>` 和单独的 uh/um 不再写进字幕。说话人分段仍看原文。
- HTML 叠加层改成重复最后一帧，短叠加层不再把成片截断；杂志风的循环遮罩仍在画面结束时停下。新生成的叠加层时长对不上就丢弃。
- 抖动检测把 0.12 采样像素以下的相位噪声记为 0。静止镜头上大约 6 像素以上的晃动仍会失败。
- 云端转写按 150 秒分段。限流、网关和音频过长会写成一句中文，不再只报笼统的 provider_error。
- 88API 的 504 网关页和「没有可用渠道」按上游暂不可用重试，不再当成模型不存在而去换分析模型。
- 封面校对成功拉到的模型列表缓存 60 秒；列表超时则跳过校对，不发送已下线的模型 id。
- 同一草稿有多条成片时，导出使用打开的那一条的模板；对不上就按画幅匹配，不再默认用第一条。
- 分析模型被自动替换后，设置页提示本次改用的模型，并可一键保存。设置文件不会被静默改写。
- 单次制作有总时长上限，默认 20 分钟。到点后停止，并提示已超过时间上限、可以重试；服务商一直很慢时可以换一个更快的模型。不再停在「正在制作可发布成片」。本地语音转写不计入这 20 分钟。（#492）
- 测试连接必须看到非空回答。空白、没有选项的成功响应，以及带错误的响应都算失败。百炼上清单内的 Qwen 混合思考模型，测试连接也会关闭深度思考。（#492）
- 内容分析和画面理解改为边生成边读取。长思考不再因为整包等待被网关或读超时从中间掐断；服务商不支持流式时，退回一次整包读取。测试连接仍是一次非流式请求，并检查回答不为空。单次制作的时间上限仍然有效。（#494）
- 视频不存在或已被删除时，说明换一个视频，不再记成意外错误。人机验证、私密或地区限制用一句说明，不再带状态码。模型服务返回 503 时，提示暂时不可用、请稍后重试。（#495）
- 出错时指向的设置位置统一为「设置 → 服务商与模型」；转写是「设置 → 默认模型 → 语音转字幕」。（#495）
- 桌面后端被意外结束时会自动再启动（约 1 秒、2 秒、4 秒，最多 3 次）。自己退出、从托盘停止或为更新而关闭时，不会再拉起来。（#495）
- 密钥无效、额度不足、限流、服务暂不可用这类服务商已经明确回答的失败，记在匿名使用统计里，不再当成程序崩溃上报。同一设备每天的崩溃上报有上限，其后抽样。模型请求结束时会带上失败类型。统计若已关闭，启动不会再把它打开；更换匿名标识后，之后的事件用新的标识。提交反馈时如果统计服务短暂繁忙，会再试几次。（#496）
- 工作室制作中保留阶段进度（素材准备、字幕、分析、片段、导出），转写结束后不再只剩「正在制作可发布成片」。进度条显示阶段名称和百分比；长时间思考会在当前阶段内缓慢前进，完成前不会显示 100%。估算进度会标明以阶段为准，并提示模型步骤最多约 20 分钟。失败时写出步骤和原因，并给出下一步（测试连接、重试或打开设置）。已经产生计费调用时，说明这次请求可能已由服务商计费，建议核对余额并测试连接后再重试，不显示金额。（#491）
- 链接下载在音视频合并、封装期间不再停在「下载中 99%」。合并一开始改为「正在合并音视频」，进度条改为进行中，已用时间继续走。下载百分比仍最高到 99，不会把合并画成下载条还在往前走。（#487）
- 桌面后端被自动重新拉起后，工作室会立刻重新读取项目。之前停在「正在制作」的画面会换成这次中断后的失败说明，不必先切走窗口。网络失败的快速重试次数不变；后端还没回来时，也不会一直空转请求。（#487）
- YouTube 要求登录确认，或来源被拒绝时，失败页的主按钮回到导入并展开「使用浏览器登录状态」，不必再到高级偏好里找折叠项。浏览器正开着、读不到登录信息时，提示先完全退出，或换一个已登录的浏览器。这不保证网站会放行下载。（#481）

## [1.5.7] - 2026-10-21

### 要点

这一版主要让出片更稳，字幕更好看，第一次上手更顺。

- 长句子不会再被裁掉，会自动分成几屏依次显示；字幕跟着画面一句一句换，不再卡在第一句。
- 制作页可以直接打开或关闭字幕；新增杂志风、街头快剪两种剪辑风格；成片不再把封面式大标题烧进画面，标题只留在封面图。（#483 #485）
- 街头快剪左下人名条会带上公开标题里的嘉宾名（有依据才显示）。（#486）
- 设置页空搜索时，推荐服务商把 APIMart 排在第一；可当语言 / 画面理解服务商选用。（#479 #488）
- 填好 AI 服务以后马上就能生成，不用刷新页面；可以添加任何 OpenAI 兼容的 AI 服务。
- 需要下载本地转写时，会提前告诉你要下多大、大概多久，也可以改用云端转写。
- 素材不满足平台要求时（比如 YouTube 横屏要 3 分钟以上），生成前就会提醒你。
- 网络抖动或服务繁忙时会自动重试；出错时用一句中文说清楚原因和怎么办；失败的项目可以一键重试。
- Windows 上安装本地转写更快更稳；开着代理也能正常下载成片。

### 详细改动

- 街头快剪人名条：成片 `speakers` 为空时，仍可用公开标题里的嘉宾名生成左下人名条；没有依据就不显示。封面标题继续只出现在封面图，不烧进成片。（#486）

- 设置 → 服务商与模型：空搜索、全部筛选时，推荐列表把 APIMart 排在第一；88API 与 Infistar 的相对顺序不变。（#488）

- 设置里可选用 APIMart 作为语言 / 画面理解服务商（预设地址与一键获取链接已写入目录）。（#479）

- APIMart 目录卡片改用官方 M 标，能力标为语言、图像、视频。（#484）

- 杂志风和街头快剪的成片不再把整句中文烧成封面式大标题：杂志风整句不再用衬线金句，街头快剪中文字幕改成字幕字号且不再整句变黄。封面标题不变，中英文字幕仍在。（#483 #485）
- 桌面导入接受 `news`（新闻）和 `cinema`（电影）两种 `html_template`。模板资源随桌面后端一起打包，选中后可以开始渲染。（#485）

- 杂志风和街头快剪的叠加层按 1080 预览规格对齐（字号、动效、金句高亮等与选片预览一致）；经典 ASS 与其它平台预设不变。（#478）

- HTML 竖屏（杂志风 / 街头快剪）按 9:16 窗口构图，避免说话人被裁出画面；合影改为模糊铺底。（#477 #480）

- 竖屏取景在字幕没有说话人标签时，仍跟着真正在说话的人（含侧脸），不再裁到正对镜头的听众；人名条与画面人物一致。（#482）

- 关掉字幕时，不再把较短成片的 HTML 叠层缓存用到较长成片上，避免长片渲染失败。（#475）

- 画面理解用的模型如果服务商已经不再提供（例如下架后返回找不到模型），会按该账号当前的模型列表自动换一个还能看图的模型再试一次，不用改设置。（#471）
- 百炼封面核对标题时，如果原来的看图模型已经下架，会按当前账号的模型列表换一个再试，不用改设置。（#474）
- 画面分析选了只能处理文字的模型（例如 deepseek-flash）时，导入前会说明这个模型不能看图；不会再把它当成已配置，也不会把这次失败说成输出被截断。（#471）

- 模型不能看图时，提示只让你到「设置 → 模型」换一个能看图的模型，不再建议打开或关闭「画面识别」。（#470）

- 主制作页增加「字幕」开关，与设置页「自动成片压字幕」读写同一项，默认开启。关闭后成片不带字幕，标题保留。

- 关闭字幕后，杂志风和街头快剪仍使用与开着字幕时相同的大标题（大小、位置和停留时间不变），只去掉字幕。（#472）

- 在剪辑页重新导出杂志风或街头快剪成片时，会保持原来选中的风格，不再退回经典访谈样式；字幕开着或关着都一样。（#473）

- 上游模型返回 401/403 时使用独立失败码 `llm_auth_invalid`，显示八语密钥无效/过期提示；未配置密钥仍使用 `llm_not_configured`。同步事件白名单和成功率查询。

- 自定义服务商获取模型列表接入专用 `/models` 客户端，失败不再用缓存或目录冒充成功；修改地址或密钥后忽略旧响应。控制台主机和地址锁定统一读取预设目录，允许 Infistar API 主机；ASR 时间戳支持由后端适配器决定。移除无效的场景复选框，获取列表的错误不回显地址或密钥。

- 设置页可添加自定义 OpenAI 兼容服务商：填写名称、接口地址和密钥，拉取模型列表或手动加模型 ID，并选择类型 / 视觉。首次启动改为选择 88API、Infistar 或其他服务商；赞助商一键获取只打开注册页（deeplink 写入另做）。SenseVoice 首次启用复用 Whisper 的准备模型进度行。不做「从剪贴板粘贴」。埋点不含密钥、完整 URL、用户路径或用户文本。

- 设置页增加「默认模型」四格（精彩片段分析 / 画面理解 / 语音转字幕 / 封面生成）：每格可「智能选择」（`model_source=preset`，只在同一服务商的推荐列表里降级）或「固定」（`model_source=user`）。封面继续用现有 `cover` + `cover_enabled`（关闭即用视频帧）。画面理解可跟随分析模型；跟随或所选模型没有视觉能力时保存标红，不拦截保存。配音 / 配乐仅「即将支持」占位，默认模型区没有视频用途。旧文件缺 `model_source` 的已填模型按 `user` 读。埋点只报来源枚举，不含模型 id 或用户内容。在 U1 服务商列表与 P3 地址来源 API 上提供四格选择。
- 设置页「服务商与模型」改为预设 JSON 驱动的列表与详情：推荐 / 热门 / 本机·免费 / 更多，支持按名称搜索和能力筛选。未连接的服务商也显示，点「配置」或「一键获取」进入详情引导填写密钥；更多默认收起。打开未连接服务商只显示表单，不写入空连接；保存时丢掉未引用且没有密钥的草稿，保留已有地址的兼容连接。已保存的自定义兼容网关可在列表里修复。没有通用地址的服务商（Azure / Bedrock / Vertex / Cloudflare）不进下拉、不当默认连接。本机 ASR 仅在真正就绪时显示为可用。本版不移植第三方 UI。埋点不携带密钥、完整 URL、路径或用户文本。八语文案已补齐。默认模型四格见下述 U2 功能；自定义服务商新增见上述功能。
- 设置页锁定地址改为读取 `backend/presets/provider_presets.json`，不再在 `provider_endpoint` 里写死各家 URL。地址规范化只走 `#364` 的 `provider_url`（去掉重复的 `/v1` 规则）；误贴的 `/chat/completions` 仍会截掉。规范化只改写、不拦截保存；控制台域名仍标红提示。
- 服务商与模型预设改为单一数据源 `backend/presets/provider_presets.json`（约 38 家）。后端 `cloud_presets` / `local_presets` / `DEFAULT_MODELS` 与前端 `providers` / `modelDefaults` 都从这份 JSON 读取；现有地址和默认型号保持不变。wheel / CLI·MCP ZIP 把该文件打进 `backend` 包，用 `importlib.resources` 定位。不含远程拉取，也不改设置页布局。空地址预设继续显示接入指南；用户填写自己的 OpenAI 兼容接口并通过验证后才可用于各用途或智能默认，修改地址或密钥后须重新验证。
- 服务商门槛矩阵读取 `backend/presets/provider_presets.json` 的显示名和聊天地址输入，默认型号始终保留 `matrix.py` 的 live 默认（Gemini 为 `gemini-3.5-flash-lite`），不受产品目录覆盖。`*_MODEL` 仍可覆盖。不改写产品 JSON，日志与报告继续脱敏，不打印密钥。
- 门槛 live 默认不写进产品 JSON：Gemini 聊天地址补 `/v1beta/openai`（产品目录 `gemini-3.8-flash` 只有 `/v1beta`），DashScope 默认 `qwen-plus`。

- 埋点生产者收口：`os` 只发 `macos`/`windows`/`linux`，出片/设置终态 `outcome` 只发 `success`/`error`/`partial`，版本只报 `app_version`，QA/MCP/反馈补齐公共信封，旧事件打 `legacy=true`。不发 key、完整 URL、用户路径、标题、转写；`feedback_submitted` 仍可带用户正文和联系方式。
- 发版增加服务商端到端门槛：Linux 无界面后端按固定素材矩阵出片，本地 mock 覆盖 429 / 503 / 断线和中途杀后端。PR / push 只跑 mock。夜间只跑 DeepSeek + Gemini 免费/低价档 2–3 条；预发布把 10 条拆给 5 家（每家 2 条，按 ISO 周轮转）。真实 88API / DeepSeek / Gemini / DashScope / Infistar 在 GitHub Environment `provider-e2e` 配好 key 后才跑，没配就跳过并写进报告。缺 `*_MODEL` 时用最便宜默认模型（88API `deepseek-v4-flash`，Infistar `gpt-4o-mini`，DeepSeek `deepseek-flash`，Gemini `gemini-3.5-flash-lite`，DashScope `qwen-flash`）。88API 门槛地址为 `https://api.88api.ai/v1`。故障注入期望类型用 `UpstreamErrorType`（`rate_limited` / `upstream_unavailable` / `connection`），应拦下组合要求 `billable_calls_before_failure = 0`。Mock 应成功当次 ≥95%。Live 先 fail-closed（任一服务商失败、缺/空/无法解析的报告、或条数少于计划必须红），再叠加用例库近 5 次、满 20 条后滚动 ≥95%。月度估费硬顶 ¥300。**fail-closed 已核对；88API 单探针（`api.88api.ai` + `deepseek-v4-flash`）已通过，完整发版仍走分层 live。**
- 模型设置增加 `source=preset|user`（连接地址 `base_url_source`、用途模型 `model_source`）。旧文件已填的模型记为 `user`（不自动降级）；迁不了的用途保留 API Key，重置为该服务商推荐默认，并提示一次。预设表更新只影响新连接，已保存的连接冻结，有更新时提示。不含密钥、完整 URL 或用户正文。（1.5.7 P3）
- 设置页与自定义服务商「获取模型列表」改为自写的 `/models` 拉取：OpenAI 兼容 / Anthropic / Gemini 分页、15 秒超时、最多 20 页 / 2000 条；错误走现有 `upstream_errors` 分层（地址、密钥、超时、断连），不回传密钥、完整 URL 或上游原文。账号列表与预设 `candidates` 求交后回填下拉（推荐在前，只信账号；自定义无候选则用账号列表）。校验与 `POST /settings/ai-models/fetch-list` 共用同一实现。

- 88API 服务商预设接口地址改为 `https://api.88api.ai/v1`（与 provider-e2e 回归一致）。已保存的 `https://88api.ai/v1` 不改写，仍可继续使用。（1.5.7）

- 内容分析对 `invalid_response` / `timeline_empty` 自动重试，每种最多再试 2 次（不含首次）。（1.5.7 #8）HTTP 瞬时错误的退避与付费前 ASR 预检见线 C。
- 设置页接口地址保存和输入时规范化：去掉空白和尾部 `/`，缺 scheme 时按本机/公网补 `http`/`https`，OpenAI 兼容地址自动补或去重 `/v1`（百炼专属主机、Gemini 官方路径、fal.run 按各自约定）。只改写，不拦截保存。

- 启动时检查更新：复用现有 GitHub Release / Tauri updater（`latest.json`）。发现新版本时弹出提醒，确认后再下载；同一版本一天最多提醒一次；设置页和提醒弹层可关闭提醒，关闭后仍可手动检查。检查请求不带用户标识；网络失败、限流或离线时静默，不阻塞启动。
- 新增上游错误分类与成功率埋点字段契约（`upstream_errors` / `llm_telemetry`，前端 `successRateContract`）：按 OpenAI、new-api、Gemini、DeepSeek 等响应区分密钥、余额、权限/分组、模型不存在、地址错误、限流、5xx、超时/断连、截断；只提供分类与脱敏，不改现有调用链或上报。八语补齐对应提示 key。
- 出片成功率埋点（只上报，不改界面）：每次模型 `call` / `vision_call` 上报 `llm_request_finished`；生成/出片终态带 run 级字段，失败时有 `error_code` 和 `failure_stage`；导入探针与提交上报 `asr_readiness_checked`；为设置页校验预留 `provider_validation_finished`。Sentry `user.id` 与 PostHog 匿名 `distinct_id` 对齐。未登记事件或缺必填字段由 `event_catalog.json` 校验测试拦住。不上报 key、提示词、字幕或完整 URL。不删除旧事件。`feedback_submitted` 仍带用户主动填写的 `text` / `contact`；反馈弹窗补充告知：内容和联系方式会发送给开发者，用于回复和创建 GitHub Issue。

- 设置页 API Key 保存和输入去掉首尾空格（含换行），避免粘贴时带上空格导致 401。

- 重试与付费前预检引用 `classify_upstream_error`：只对 `rate_limited` / `upstream_unavailable` / `timeout` / `connection` 重试，每种最多再试 2 次（不含首次请求）；401/402/403/404 及余额、权限、模型不存在不再重试，按分类提示。429 遵守 Retry-After，否则按 2/4/8/16/32 秒加抖动退避，并把并发减半；单块失败等其余块跑完，不拖垮整单。后端在付费调用（含画面初筛）之前检查转写是否就绪，未就绪直接拦下；API / MCP / CLI 同一条闸门。（1.5.7 线 C）
- `model_source=preset` 时，同服务商候选按固定顺序（赞助商 → 热门 → 其他）在频率限制（`limit_requests` / `rate_limit_exceeded`）后换下一个型号；额度不足不换；手选与缺省 `source` 不自动降级。候选型号只作用于当次调用，不改共享 `settings` / `current_provider`。#358 每种可重试错误最多再试 2 次的预算跨候选共用，不按候选重置；每个分块最多 6 次 HTTP（含 `LLM_SDK_MAX_RETRIES`）。不改用户配置，不换服务商。（1.5.7 R1）

- 发布 autoclip-mcp 时推送标签 `mcp-v<version>`。该标签走 pypi environment，只允许从 `mcp-v*` 部署。
- 设置页保存前做接入校验：识别控制台域名、截掉误贴的 `/chat/completions`；88API / Infistar / DeepSeek / Gemini / 百炼 / OpenAI 锁定预设地址，只有「自定义兼容」和本机可改。地址规范化复用已合入的 `provider_url`（只改写、不拦截保存）；Key strip 已由 #360 落地，本分支不再重复实现。保存前 `GET /models` 再对所选模型发约 16 token 的真实小请求，按第 0 步 `upstream_errors` 分类提示（地址错、密钥无效、无权限/分组、余额不足、模型不存在）。校验失败仍可保存但标红，生成前拦住；通过后用 `/models` 回填模型下拉。埋点 `provider_validation_finished`（`provider`、`base_url_host`、`result` 为 success/failed/skipped、`upstream_error_type`，不上报密钥或完整 URL）。

- Whisper 模型下载完成后，导入前检查立刻显示转写就绪：下载线程已校验完整快照时直接采用这个结果，不再等磁盘重扫。Windows 验收里看到的「下载完仍提示缺模型」主要是验收脚本在下载前就读了检查结果（仓库脚本已改为下载后再读）；检查与下载用的是同一缓存目录（含 hf-mirror 回退）。（1.5.7 Windows 验收）

- Windows 验收脚本判断更新清单时只看清单本身：版本号格式、目标平台、下载地址和签名是否齐全，线上 latest.json 仍是旧版本也算可读；虚拟机连不上 github.com 记为环境受阻，不再报 `updater_manifest_readable=false`。线上 latest.json 未改动。（1.5.7 Windows 验收）

- 分析偏好写入画面识别（`analysis_mode=visual`）后能读回来：`PUT /studio/analysis-preferences` 会同步改 `ai-model-settings.json` 里的同名字段。此前该接口只写 `analysis-preferences.json`，而读取优先用模型设置文件，所以返回 200 后立刻再读仍是 `auto`，静音素材指定高光会被当成未开画面识别而在导入阶段拒绝（1.5.7 Mac 验收，画面识别阻塞）。

- 画面识别选片提示不再限定为游戏实况：表演、运动、音乐视频视觉桥段、操作演示等有可见看点的素材也可以提名；`other` 表示非游戏但有观看价值的片段。菜单/领奖/加载画面仍会过滤。（1.5.7 Mac 验收：纯音乐视频走画面识别返回「没有找到可用镜头」）

- 桌面安装包（macOS、Windows）自带 playwright Python 包，不带浏览器：杂志风和街头快剪用系统浏览器渲染，Windows 用 Edge（`channel=msedge`），macOS 用 Chrome（`channel=chrome`，并传入探测到的路径，装在 `~/Applications` 也能找到）。此前安装包里没有 playwright，也没有任何入口去装它，两端选了这两种风格都会退回经典（`missing_runtime`）。找不到 Chrome 或 Edge 时仍然退回经典，并在导出结果里提示安装 Google Chrome（8 种语言）。构建时检查 playwright 已打进安装包且没有夹带浏览器。（1.5.7 验收，W157-F7）

- 升级后第一次启动不再沿用旧版本的功能开关：本机开关缓存记下写入时的版本号，版本不同就作废；PostHog SDK 从上次会话恢复的开关值，在本次会话的开关响应回来之前也不采用，这段时间按构建默认值走。此前从 1.5.6 升级后首次启动会读到 `pkg_templates_v1=false`，`pkg_template_picker_visual` 缺失，剪辑风格选择不出现。（W157-N3）

- 来源守卫拒绝写请求时先读完请求体再回 403。此前客户端带 `Connection: close` 时，后端回完就关连接，请求体还没读，Windows 会直接重置连接，客户端拿不到 403，只看到 ConnectionAbortedError 10053；Windows 冒烟脚本因此报错并结束桌面应用，表现为桌面退出码 1（1.5.7 Windows 验收，W157-F5）。

- 桌面端向 PostHog 请求功能开关时带上 `app_version`（如 `1.5.7`，纯 `主.次.补丁` 格式），远程开关可以按版本定向（例如 `app_version` 大于等于 1.5.7，semver）。远程值和本机缓存仍优先于构建默认值，包括 `false`；1.5.7 默认打开的开关需要在 PostHog 里把 1.5.7 及以上版本定向为打开。（W157-F6，撤回 #348 的“远程不能关闭”规则）

- 读不到素材时长和素材不足 1 秒分成两种提示、两个错误码（`source_unreadable` / `source_too_short`）。ffprobe 读不到时长时先用 ffmpeg 解码再读一次；仍读不到时把去掉路径的 ffprobe 报错写进日志和失败记录，并上报。（#345）

- 导入页读取导入前检查结果时逐层做空值判断，返回值缺少 `checks` 或单项检查时不再报 TypeError。（AUTOCLIP-FRONTEND-C）

- 新增杂志风和街头快剪两种 HTML 剪辑风格。得分靠前的竖版成片可以用所选风格，其余仍走经典包装；风格组件没装好或叠加失败时回到经典，不挡住出片。硬件编码不可用时改用原来的软件编码。开关 `pkg_templates_v1` 默认打开（#335），关掉后出片方式与上一版相同。（#314 #315 #316 #317）

- 导入页用剪辑风格卡片选择杂志风、街头快剪或经典，悬停时播放一段无声预览。开关 `pkg_template_picker_visual` 默认打开；预览视频和封面图都打包在安装包里，离线可用，预览加载失败时显示静态封面。关掉开关时用文字选项选剪辑风格。（#319）

- 成片质检默认只记录、不拦截。开关 `qa_gate_blocking` 默认 shadow。（#318）

- 拼接成片时转义路径里的空格和特殊字符，避免拼错片段。`pkg_templates_v1` 关闭时，经典渲染的 ffmpeg 命令与上一版保持一致。（#320）

- 同时装了本地转写和人物识别组件时，自动取景不再因 numpy 版本冲突报错：人物识别组件加载失败时保持默认取景，并提示重新安装，不再返回 502。（#330，PYTHON-FASTAPI-40）

- 人物识别组件加载失败后，不再把已加载的 numpy 一并卸掉。此前同一次运行里接着用本地 Whisper 转写会报 RecursionError，显示为「本地 Whisper 生成字幕失败」（1.5.7 Mac 验收发现，#331）。

- 桌面安装包构建时，打包检查把按需安装的 playwright 列为可选运行时，不再因此中断构建。（#329；1.5.7 起 playwright 改为随安装包提供，见 W157-F7）

- OpenAI 的 o 系列、gpt-5 及更新型号（如 gpt-6-luna）连接测试和分析不再报 400「max_tokens 不受支持」：这些型号改发 max_completion_tokens，其它接口收到同样的 400 时自动改用新参数重试一次。DeepSeek、百炼、Ollama 等兼容接口不受影响。Fixes #333（#334）

- 分析模式为自动时，gpt-6.x 能被认出是能看图的模型，不再按仅文字处理；gpt-5.x 照旧。o 系列按 OpenAI 文档区分：o1、o1-pro、o3、o3-pro、o4-mini 能看图，o1-mini、o1-preview、o3-mini 只收文字；语音、实时、转写、搜索型号也不再被当成视觉模型（1.5.7 Windows 验收，#340）。

- 导入前检查的「画面分析」一项和制作流程用同一套能力判断。模型能力选「自动识别」时，gpt-6.x、gpt-4o-mini 这类能看图的模型不再显示「未配置画面理解模型」；o3-mini 这类只收文字的模型仍提示去设置。设置页的模型列表和 `autoclip doctor` / MCP `check_environment` 也按同样的规则标注。通用 OpenAI 兼容网关仍需在设置里明确选择能力（1.5.7 Windows 验收，#341）。

- 自动安装人物识别组件时，同一时间只装一次。此前每条竖屏任务都会启动安装，两个线程会互相清掉对方正在写的目录。安装超时或旧文件被占用时，只记一条带原因的警告，不再打异常堆栈（1.5.7 Windows 验收，#340）。

- 人物识别组件安装和 Whisper 用同一套 pip 安装逻辑：先连官方 PyPI，15 分钟内没装好或 180 秒没有输出就换清华镜像；设置了 PIP_INDEX_URL 时只用它。此前国内网络下会一直停在 5%，15 分钟超时后反复重来。编辑器里显示真实进度和当前在下载哪个包。自动安装失败后 30 分钟内竖屏任务不再自动重装，直接用完整画面；编辑器里点「重新安装」不受限（1.5.7 Windows 验收 W157-F1，#342）。

- 按需安装组件时，pip 子进程不再继承后端的 stdin 和控制台：stdin 接到空设备；Windows 上无窗口并放进独立进程组，其他系统放进独立会话。避免控制台事件在 pip 和后端之间互相波及（1.5.7 Windows 桌面冒烟排查，#344）。

- pip 安装子进程不再比后端活得久：Windows 上放进后端自己的 Job Object（关闭即杀）；Linux 上设 PDEATHSIG；POSIX 上退出或收到 SIGTERM 时杀掉整个进程组。另外维护一份在跑子进程的登记表，取消安装和后端关闭（shutdown、atexit）时都会结束 pip。取消安装不进入自动重试冷却。修复后端不由桌面壳启动时 pip 成为孤儿进程约 5 分钟的问题（1.5.7 Windows S3，#344）。

- 组件安装失败原因分类更准确：连不上 pip 源（连接被拒、连接重置、超时、代理或证书错误、DNS 解析失败等）不再被说成“没有可用的预编译包，请更新 AutoClip”，改为提示检查网络或代理，或设置 PIP_INDEX_URL。只有在没有网络错误、确实没有可用 wheel 时，才提示没有预编译包。Whisper 和人物识别组件都适用，界面按 8 种语言显示（`error_code`）。换到清华镜像后，每个阶段的进度文案都带上当前源名（1.5.7 W157-F2 / W157-F3，#344）。

- Windows 新装后在应用里安装本地 Whisper，不再因为 pip 回溯到只有源码包的旧版本、现场编译一个多小时后失败（1.5.7 Windows 验收）。现在只装预编译包，Windows 上 faster-whisper、av、ctranslate2、onnxruntime、tokenizers 钉在有 cp313 win_amd64 wheel 的版本；先连官方 PyPI，失败或超时再换清华镜像；碰到要编译、没有可用预编译包或超时就马上停，并写清原因。（#339）

- MCP 把任务状态写到数据目录。没有记录时状态是 unknown，工作进程已经不在时是 interrupted，不再把还在的项目目录当成已完成。可以取消正在进行的任务：停掉这条渲染，清掉临时文件，已完成的成片保留。可以列出剪辑风格。CLI 的 `--template` 和 MCP 的 `template` 接受杂志风、街头快剪或经典。取消、风格列表和 `--template` 由 `mcp_v2_tools` 控制，该开关默认打开（#335）。（#323）

- 打开匿名使用统计后，CLI 和 MCP 会记录调用了哪个工具、是否成功和耗时，不包含路径、文件名或密钥。统计关闭时不发送。（#325）

- 给助手用的说明改为按成片、封面、文案和发布包来使用；只要旧切片时改读参考说明。文档里的版本号改为读取已安装的包，不再写死。（#321 #322）

- autoclip-mcp 随 1.5.7 发布到 PyPI，发布后可用 uvx。（#324）

- autoclip-mcp 已发布到 PyPI，`uvx autoclip-mcp` 可以直接安装并启动 MCP server。文档补上 Claude Code、Cursor、Codex 的 uvx 配置，模型密钥都从环境变量 `AUTOCLIP_API_KEY` 读取，配置里不写明文。（#328）

- 剪辑风格默认打开：`pkg_templates_v1`、`pkg_template_picker_visual` 和 `mcp_v2_tools` 默认打开，关闭匿名统计或没拉到远程开关时也是打开。PostHog 远程值（含 `false`）、本机覆盖或 `AUTOCLIP_FLAGS=...=off` 可以关回去，安全模式 `autoclip_safe_mode` 会把它们关掉。导入页默认用风格卡片选风格。`qa_gate_blocking` 默认 shadow，只记录、不拦截。导入页默认选杂志风；CLI 不带 `--template`、MCP 不传 `template` 时默认经典，两边默认值有意不同，见 docs/CLI_AND_MCP.md。（#335）

- 杂志风和街头快剪的标题、字幕在任何画面上都看得清：文字改成浅色，加细描边和短投影（不发光）；有标题或字幕时，背后垫一层深色渐变。未念到的字幕词保持 0.82 的不透明度，不再发暗。模板金样和对比度测试同步更新。杂志风标题按行换行，不再把两行标题拼成一句。（#335）

## [1.5.6] - 2026-10-09

- 默认自动预检失败时改走字幕路线继续出片，不再整单失败；只有明确要求视觉分析时才停住。

- 导入前检查分析模型、转写、视觉和 FFmpeg。缺什么直接给出连接、安装或打开设置的入口；没有字幕且转写未就绪时不能开始。

- 自动出片失败事件补齐失败阶段、HTTP 状态和字幕/视觉路线，不再把所有失败都记成笼统的模型错误。

- 安装冒烟改为走 Studio 一键出片，并用 ffprobe 检查成片。

- 桌面版不再启动 Celery。项目列表以 studio.json 的出片终态为准，避免首页一直停在「制作中」。

- 删除已不再使用的旧导入页和未引用的 Celery 试验文件。

- 失败记录保留模型服务返回的 HTTP 状态；健康检查接口报告实际版本号；视频网站拒绝下载（HTTP 403/412/429）时显示中文原因和换网络或使用浏览器登录信息重试的建议，不再显示下载工具的英文原文。（#297）

- 转写模型改为后台下载并显示真实状态，不再提前提示“下载完成”；导入前检查所选模型是否已在本地，缺少时可直接下载。模型下载默认先连官方源，失败后改用镜像。两个成片草稿不再选中同一段内容；成片渲染完成前首页不再显示“已完成”。（#298）

- Windows 覆盖安装先确认应用已退出，再结束残留的后台进程，避免留下无法使用的应用；覆盖安装时清除旧版遗留的后端文件，不影响用户数据。（#299）

- 视频太短，或没有音轨且不能改用画面分析时，在调用模型前直接给出原因，不再先消耗模型请求再失败；制作中删除项目会停止后台渲染并清理项目文件。（#300）

- 制作中应用被关闭或重启后，未完成的项目显示「服务已重启，请重新生成」并提供重新生成入口，不再显示已完成或一直制作中；启动时清理已删除项目遗留的文件夹。本地 Whisper 转写时显示进度百分比；模型服务连接失败、超时或限流时只显示一句简明说明。Windows 卸载默认保留 %APPDATA%\AutoClip，只有勾选删除数据时才一并删除，升级时不删除。（#301）

- 使用 Ollama、LM Studio 等本地模型分析长视频时，按更小的片段分批发送字幕，减少上下文不足导致的截断；设置页提示把本地模型的上下文调到 16384 以上。云端模型不受影响。（#302）

- 内容切片因模型服务出错而失败时，失败记录同样保留 HTTP 状态；没有声音的视频按画面也找不到可用片段时，直接说明视频没有声音，并建议附上 SRT 字幕后重新导入。（#305）

- 使用阿里云百炼的 Qwen3.5–3.8 混合思考模型（如 qwen3.8-flash）时，切片、包装和画面判断请求关闭默认的深度思考，减少等待时间和输出 token 消耗；只支持思考模式的模型和其他服务商不受影响。（#306）

- 自动生成字幕时，进度条按已转写的音频时长前进，不再长时间停在 14%–16%；强行结束应用后，后台服务和转码进程随之退出；Windows 卸载后安装目录删除干净，静默卸载带 `/DELETEAPPDATA` 时与勾选「删除数据」删除相同的目录。（#307）

- 出片中途强行结束应用、已有部分成片保存时，项目标明原因「服务已重启」；已保存的成片保留，未完成的可在卡片上重试。（#311）

- 打开匿名使用统计后，应用会获取功能开关；关闭时不会获取。（#308）

## [1.5.5] - 2026-10-06

- 包含未公开发布的 1.5.4 全部修复（1.5.4 标签的发布构建被验收门禁误拦，未生成安装包），并修复发布构建读取验收标签的问题。

- 云端转写失败时保留云端原因和配置提示，不再误报本地 Whisper 未安装；保留原有请求上限。

- 成片保存后继续同步本次封面收尾，修复最后一张卡片封面生成后未自动显示的问题；可选封面失败或服务重启仍保留已生成视频。

- 发布简介中的 CEO、CTO、CFO、COO 或“公司负责人”等任职说法缺少原字幕依据时，保留标题与话题并省略简介，避免补入没有依据的身份或曾任经历；不增加模型请求。

- 静音切点检测兼容 Windows 本地编码和缺失的 FFmpeg 错误输出；可选停顿检测失败时仍可按字幕完成选段。

- 修复制作偏好和调整方案弹窗中下拉菜单被遮挡、无法用鼠标选择的问题。

- 修复隐私设置读取较慢时覆盖刚修改的崩溃报告开关，以及离开设置页后旧请求覆盖新选择的问题。

- 将访谈式成片的重点词标签和人物名牌放到字幕区域下方，避免与生成字幕或原视频字幕重叠。

- 模型目录的本地缓存无法写入时，继续返回已取得的账号模型列表；避免可选缓存故障阻断设置页刷新。
- Windows 安装包补齐微软 C++ 运行库，修复旧系统运行库导致本地 Whisper 转写崩溃；限制转写并行度，并修复已有模型缓存重试仍保留旧错误。
- 修复低帧率素材尾部取帧失败；自动视觉制作遇到读取或模型错误时明确失败并提供重试，不再静默切换成字幕制作。
- 修复在设置中开启崩溃报告后，后台错误丢失运行环境标签的问题，保证验收告警与线上告警能够区分。

- 修正本地视频处理超时的错误分类，避免被统一记录成未知错误；渲染失败保留已有成片并可重新生成。

- 自动视觉成片完成或失败后同步项目列表状态，修复游戏视频已可下载但首页一直显示“制作中”的问题；旧项目按已保存的终态恢复，保留成片与原设置。

- 关闭使用统计后不再初始化统计 SDK 或请求远程配置、功能开关；重新开启后正常恢复统计。
- 修复 Windows 原生便携 Python 路径带扩展前缀时未使用内置 SenseVoice wheel 的问题，保留 macOS 便携运行时识别与安装限制。

- 无口播的视觉高光不再误报字幕不可用；仍保留访谈字幕缺失和已恢复字幕的真实提示。
- Windows 桌面程序包含所需 Visual C++ 运行库；新增实际程序依赖检查，防止开发机预装组件掩盖干净机器无法启动的问题。
- 翻译包装遗漏字幕行时保留可用译文或原文，旧的空字幕草稿重新导出时恢复原字幕；界面根据实际字幕显示双语与降级情况。
- 访谈切点识别字幕中的说话人切换，避免带入下一个问题的开头；忽略上一句只重叠几毫秒的字幕，标题按自然短语换行。

- 浏览器登录信息被占用或拒绝读取时，公开视频尝试一次无浏览器登录信息下载；仍需登录时提示关闭浏览器后重试，不修改浏览器数据。

- 封面接口地址错误、连接失败或超时时继续本地排版或截帧；封面校对连接中断时保留已生成图片，提示不带请求中的敏感信息。
- 文案重写与字幕翻译的文字服务错误区分权限、限流、超时及连接失败，避免全部归为未知错误。
- 汇总此前未转正补丁中的必要修复：升级后模型设置加载、限流和断网后的有限重试与恢复、数据库占用恢复、SenseVoice 准备与安装依赖、成片卡片竖版预览和紧凑排版。
- 保留引用卡与幻灯片两侧内容，补齐百炼视觉模型能力，兼容视觉事件列表；关闭画面识别后不再通过自动封面或字幕判断发送素材画面。

- 发布前增加双平台内部安装包验收；场景未通过或验收提交不匹配时，阻断公开候选构建，避免用连续补丁号代替内部回归。

- 修复项目状态持续无法保存时，制作任务卡在等待或进行中、无法重试的问题；保留已有成片。
- 修复项目状态文件无法读取后，分析、制作与封面任务仍显示进行中且无法重试的问题；读取恢复后保存真实终态，项目列表同步恢复，保留已完成成片。
- 修复导出任务快速完成或失败时，成片卡片漏接结果而一直显示排队的问题。

## [1.5.3] - 2026-10-03

> **验收未通过，请暂缓安装此预发布版本。** 项目状态文件持续无法写入时，部分制作任务可能一直显示等待或进行中。对应修复仍在验收，本版安装包未包含。

- 修复访谈式竖屏成片裁掉引用卡、幻灯片两侧文字的问题。
- 百炼视觉模型缺少能力信息时可正确使用画面分析；未知模型能力可在设置中确认。
- 关闭画面识别后，自动封面选帧和硬字幕语言判断不再向视觉服务发送素材画面。
- 视觉高光分析兼容模型直接返回事件列表，保留选段边界和错误格式校验。

## [1.5.2] - 2026-10-03

- 修复 Windows 成片状态文件被短暂读取占用时导致导出失败；持续无法写入时保留原状态。

- 快速视觉判断抽帧失败或超时时，继续使用字幕方案，保留原素材与重试入口。
- 内容分析失败时保留具体阶段；模型限流、断网、超时和无法解析的回答提供对应提示，避免统一显示为未知错误。

## [1.5.1] - 2026-10-02

- 修复部分升级用户的 AI 模型设置一直加载：无效旧封面配置会单独提示修正，原配置保留。
- 修复服务持续失败时请求反复重试的问题，失败后能及时结束并提示。
- 修复旧数据库被占用时，启动阶段可选检查导致连接失败的问题。
- 自动出片失败保留具体错误分类，便于及时发现和定位问题。
- 损坏的 AI 配置可在设置页修正，保留有效连接，保存时备份损坏的文件。
- 损坏配置不再被误报为已保存，首页会重新显示连接服务入口。
- 一键出片启动时保持在制作进度页，不再误跳到旧导入确认页。
- 本地素材缺少节目出处时，发布文案不再保留猜测的节目名或空出处占位。
- 本地素材的自动话题只使用字幕中出现的原词，避免模型补入没有依据的人物和公司名称。
- 旧 Gemini、Grok、GLM 封面服务迁移保留原生生图协议和服务地址。
- 修复并发出片时人物识别结果混入其他视频，导致取景不准确的问题。
- SenseVoice 状态更新不再复用残留临时文件，损坏的状态文件可恢复并重新准备。
- SenseVoice 模型准备可绕过残留只读 ready 临时文件，状态与模型就绪记录读写同步。
- SenseVoice 所需的原生依赖随桌面安装包提供，避免首次准备时要求用户本机编译；双平台构建验证包内真实安装与转写。
- 修复筛选失败后自动出片仍停在进行中，以及按需生成任务未启动后无法重试的问题。
- 自动出片汇总保留渲染失败分类；部分成功也记录失败原因，成功重试清理旧分类。
- 自动筛选不再提示手动确认；自动制作失败后正确显示未完成状态。
- 自动制作在生成成片前失败时提供重试与调整方案入口；修正模型或字幕条件后可继续，恢复结果保持同一流程关联并按尝试去重。
- 并发重试成片时重新核验状态，避免覆盖另一次请求已经排队、运行或完成的任务。
- 成片预览完整显示竖版画幅，避免横版容器裁掉标题和字幕；标题与简介集中到封面文案区，移除独立制作标签，卡片底部操作对齐，窄窗口及八种界面语言可正常换行。

## [1.5.0] - 2026-10-01

- CLI / MCP wheel 补齐人物检测 ONNX 和 MIT 许可证，修复竖版取景回退；CI 从安装包重新检测真实素材，并校验中文 ASS 字体。macOS 修正随包字体名称匹配，避免中文字幕显示方框。

### 新增
- **一键出片**：贴一个视频链接、选好要发的平台（抖音、小红书、TikTok、Reels、YouTube Shorts、B 站、YouTube），自动挑出值得发的片段，按每个平台的画幅、时长和包装直接生成可发布成片；可随时追加平台版本，失败的单条可重试。
- **两套包装模板**：抖音 / 小红书用「访谈式」（上方两行标题、4:3 说话人窗口、中英双语字幕、左下名牌、编辑点评标签）；TikTok / Reels / Shorts 用「播客式」（全屏跟随说话人、逐词高亮字幕、开头一句 hook、名牌）。外语素材自动翻成目标平台的语言；原片自带字幕时保留完整画面，字幕放在画面下方。
- **按内容情绪变换风格**：模型判断每段内容的情绪（冷静、严肃、强观点、真诚、轻松），据此在 7 套配色和多种字幕动效里挑选，不同片段风格各异，同一片段在各平台保持一致。
- **每个平台先生成最好的 10 条**：长视频会挑出 20–40 个片段，先按目标平台的时长要求筛选，再自动生成评分最高的 10 条，其余列为「备选片段」，点「生成这条」再制作，省时间也省模型费用。
- **每条成片自带发布包**：按目标平台写好标题、简介和话题（抖音钩子式、小红书笔记式、B 站信息完整、TikTok / Reels / Shorts 英文文案），按平台字数与话题数限制；封面在成片完成后自动设计——说话人画面、成片同款标题与配色、嘉宾名牌，按平台比例（竖屏 9:16、小红书 3:4、B 站 16:10、YouTube 16:9）。成片卡片上可直接改文案、复制、导出「发布包」（视频 + 封面 + 文案），也可以一键用 AI 重新设计封面；去发布时自动带上这套文案与封面。
- **新片尾动画**：1.8 秒的 AutoClip 标志动画与提示音，竖屏、横屏各一版，其他比例自动居中适配。
- 竖屏成片按说话人自动取景，主持人与嘉宾切换时画面跟着说话的人走。
- 新增赞助合作伙伴 88API：八语 README、首页与设置页推荐入口、独立 API Key、模型发现、兼容封面与 Whisper 转写；CLI / MCP 使用 `api88`。
- 模型设置新增赞助合作伙伴「Infistar 无限星河」：接口地址已预设，填好 Key 后自动列出账号可用的模型；设置页提供专属注册链接（可领 $5 体验额度）和接入说明。CLI / MCP 支持 `--provider infistar` 与 `INFISTAR_API_KEY`。
- 设置 → AI 模型重新整理为「AI 服务 / 字幕转写 / 封面 / 高级」四段：选一家服务、填好 Key，分析模型自动选好；画面识别首次配置默认开启，注明适合游戏画面、口播较少的内容；封面默认免费自动设计，自己选好生图服务和模型后才用 AI 生成。从 1.4 升级的用户：1.4 首次配置时自动打开的 AI 封面会改回自动设计（已选的模型保留，在设置里选「AI 生成」即可恢复），不会在后台自动按张计费。供应商分组中的赞助伙伴改为「推荐」。
- 首次打开应用会弹出「连接 AI 服务」引导，未连接时导入会提示先去连接；不再需要自己摸索设置页。
- 首页空状态提供「用示例项目看看效果」：一键生成一个带来源链接的已完成示例项目（Sam Altman 访谈三段），可以直接进编辑器、渲染、生成封面、导出，体验完整流程。
- Studio 编辑器：字幕改为整条成片统一的四种样式（带预览）；片头文字降为可选并用视觉缩略图选择；播放器始终跟随滚动可见；预览播放条改为成片自身的时间轴。
- 竖屏「满屏」构图新增按镜头自动取景：先识别镜头切换，再对准正在说话的人；引用卡、PPT 等没有人物的镜头自动改为完整画面 + 模糊背景，不再被裁掉两侧。首次使用需下载约 45 MB 的人物识别组件；每个镜头都可以单独改为「对准人物 / 完整画面」并微调位置。

### 改进
- 客户端补齐发布包保存、AI 封面结果、单条重试、竖版版式与实际片尾的匿名统计，便于发现生成失败与降级；关闭统计后停止观察。
- CLI / MCP 同步接入一键出片：按平台生成视频、封面、发布文案与 ZIP 发布包，支持查询进度，版本统一为 1.5.0。
- 竖版成片可选「按平台默认 / 访谈式（人物窗口）/ 播客式（满屏）」，字幕和文案语言仍按平台；追加平台和备选片段继承选择。
- 设置页增加「自动添加品牌片尾」开关，默认开启；修改自动成片后重新导出也会保留片尾。
- **出片速度大幅提升**：一条 2 小时访谈从链接到成片，由约 65 分钟缩短到 7–8 分钟（视频有作者字幕时）或约 30 分钟（需要本地语音识别时）。片段挑选改为一次通读全文，原来几十次模型调用、半小时以上，现在一分钟以内；各步骤的模型调用并行执行；视频有作者上传的字幕时直接使用，不再本地语音识别。
- **云端语音识别更快**：选用云端转写时，音频分段并行上传识别，一条近 3 小时的中文访谈约 4 分钟转写完（本地 Whisper 约 23 分钟）；阿里云百炼连接支持填写专属接口地址。
- **封面更清晰、不认错人**：从成片里挑嘉宾最清晰的画面（有视觉模型时由它确认是哪位嘉宾），名牌只标在确认过的嘉宾身上，不再把主持人标成嘉宾；英文长标题自动换行放大。AI 封面不让模型自己写人名，名牌由我们叠加；生成后核对标题文字，写错会重试，仍不对就保留自动设计的封面；按平台比例生成，不再裁掉标题或留出上下黑边。成片卡片上直接显示完整封面。
- **模型费用更低**：一条 2–3 小时访谈的模型费用由约 ¥0.6 降到 ¥0.1–0.2（qwen-plus 估算），模型调用由近 200 次降到 30 次左右；同语言包装不再让模型复述整段字幕。
- **更安静**：成片用电脑自带的硬件编码器（macOS VideoToolbox、Windows NVENC / QSV / AMF），CPU 占用约降到原来的四分之一，风扇不再狂转；硬件编码不可用时自动改用软件编码。
- **切点更自然**：片段从问题或观点的第一句开始，到回答讲完、说话人有明显停顿时才结束；按原片音频的真实停顿下刀，不再带进半句下一段话或主持人的下一个问题。
- 导入确认页去掉重复的分析方式提问，控件和文案与设置页统一；发布页和编辑器的「烧录」「标题卡」等术语换成直白说法，编辑器和导出对话框补上封面入口，发布页默认自动生成封面。

### 修复
- YouTube 长视频先筛选至少 180 秒的完整片段，再选前十，避免被高分短片段挤成备选后一直等待；没有可执行任务时明确结束，CLI / MCP 不再停在 rendering。
- 横版长字幕不再整段铺满画面；各画幅按字号分屏，单屏最多两行，截取长字幕中段不会重新播放前面的整段文字。
- 成片卡片只保留「复制发布文案」，复制内容不附产品署名；AI 重新设计封面使用当前平台的设计流程，重复点击不会重复生成。
- 发布包和桌面下载改为逐段写入文件，长视频不再在内存里整份复制；下载失败会移除残缺文件。
- 外语素材原片烧有英文字幕时，抖音版也会配中文字幕。
- 原片已有硬字幕时，按目标平台判断是否加字幕：中文硬字幕投抖音不再重复加中文字幕，投 TikTok 加英文；外语访谈配了英文硬字幕的，投 TikTok 不再重复。细小、无描边的硬字幕（常见于 B 站访谈）也能识别。
- YouTube 偶尔只给 360p 画质时会自动换方式重新下载到 720p 以上，不再出模糊成片。
- TikTok / Reels / Shorts / YouTube 版本只用英文：标题、字幕、发布文案和封面都不再混入中文；原片没有字幕时一定补上英文字幕；原片烧有中文字幕时，英文版会模糊掉那一条字幕带，再配上英文字幕，并照常跟随说话人取景。台标、PPT 文字不再被误认成原片字幕。
- 一键出片的项目里不再多出一排打不开的原始切片卡片（这些切片没有单独的视频文件，预览、下载都会失败）；原始切片仍在「来源片段」里，可以拿来做新成片。
- 同语言字幕与声音同步；电影感字幕改为一次 2–5 个词，不再一个词一个词跳。
- 标题不再出现 Markdown 符号或 `&amp;` 之类的转义字符；中文平台不会出现日文标题；包装偶发不合规时会自动重试一次，不再整段退回原字幕。
- 时间线重试只使用本次有效结果，避免失败后误用上次候选；原始响应缓存现在会正常解析，无效缓存不会自动触发模型请求。
- 智能导入后台任务提交失败后可明确重试，已有方案、草稿和成片保留；修改方案失败时同步恢复偏好。
- 时间线兼容常见时间戳格式；相邻短片段在丢弃前尝试合并，保留既有时长限制。
- 保留的旧导入组件支持更多 YouTube 分享链接格式；当前 Studio 入口增加独立链接回归覆盖。
- Windows 覆盖安装前会结束旧版本残留的后端进程，不再报「无法打开要写入的文件 _asyncio.pyd」；应用内更新先停后端再安装。
- 链接导入把内置 ffmpeg 交给下载器，Windows 上合并音视频不再失败；下载阶段显示真实百分比，不再长时间停在同一个进度。
- 测试使用临时数据库，不再清空开发者本机的 `data/autoclip.db`。

### 安全
- 本地后端只接受 AutoClip 自己界面的跨域请求，其他网页不能再读取设置里的 API Key 或发起导入、发布；桌面端拒绝非本机 Host，防 DNS 重绑定。
- 调试路由默认不再挂载（`AUTOCLIP_ENABLE_DEBUG_ROUTES=1` 开启）；`python -m backend.main` 默认只监听 127.0.0.1。
- Docker 从局域网 IP 或自定义域名打开前端时，需要在 `AUTOCLIP_ALLOWED_ORIGINS` 里加上前端地址（逗号分隔）。

## [1.4.0] - 2026-09-27

### 新增
- 游戏视觉分析：自行配置多模态模型，在确认后识别录屏中的独立事件，生成可编辑高光与推广草稿。
- 双分析路线：保留低成本字幕分析；旧配置默认字幕模式。模型配置与调用授权分离，付费视觉初筛需显式启用。
- 统一导入、确认、编辑与导出：快速推荐制作类型，支持手动校正；未确认导入可恢复，确认后才正式理解和剪辑。
- 字幕高光与推广草稿接入共用编辑器；六款文字模板、语言配置、候选边界调整及导出历史。

### 改进与修复
- 有界视觉扫描与有效候选保留，按独立事件组织高光，最多六段，不按时间相邻强行合成全片。
- 推广草稿的自动画幅匹配为竖屏，用户手动选择优先；保持原音轨并支持本机渲染与原生保存。
- 旧项目重分析显式确认，文字任务不隐式回退到视觉接口；导出调度失败可恢复。
- 保留便携 Python 运行时资源签名，统一八语界面与匿名业务统计。

### 验收范围与已知限制
- macOS Apple Silicon 已有候选包安装、非空数据升级/回退、原生编辑/导出/保存和真实跑酷样本验证。单一样本不代表所有游戏质量；输出仍需人工检查边界、裁切和文案，不承诺广告投放效果。
- Windows 提供构建产物，实际安装、导入与保存尚待实机验收。
- 本次不含 CTA 动效、生成式品牌尾卡、卡拉 OK / 逐词字幕；后续独立迭代。
- 使用云端视觉模型会发送抽样画面及必要文字；字幕路线发送相关字幕/文案，费用取决于所选服务商。剪辑与渲染在本机完成。
- macOS 为 ad-hoc 签名、未公证；Windows 安装包未做系统代码签名。更新包签名与系统代码签名是不同机制。

## [1.3.5] - 2026-09-26

### 改进
- 导入失败的监控分类：缺字幕、缺少 API Key，以及未预期的导入故障，会以不同异常类型分开上报。Sentry 里对应 fingerprint 为 `import-processing` / `missing-subtitle`、`import-processing` / `missing-key`；未预期故障仍是 `ImportProcessingError`，沿用默认栈归组。日志里带 `kind=missing-subtitle`、`kind=missing-key` 或 `kind=unexpected`。这只改善监控分类，不改变导入是否成功，也不改变字幕质量。

### 修复
- YouTube / 链接导入时，项目卡不再停在约 5%：下载进度会写入数据库，进度条会跟上列表里的真实百分比。这不表示所有 YouTube 下载或 Whisper 转写都会成功（Related #163 / #183）
- 切片预览改为原生 video。播放地址没有 .mp4 后缀时，ReactPlayer 不会挂上播放器，弹层只剩一块黑底。新切片转成 H.264 / AAC 并前移索引，应用内能解出画面。已经生成的旧切片不会重编码；解不开时预览会说明去下载，用系统播放器打开（Related #175）
- 走 DeepSeek 官方接口做切片分析时关闭思考模式，并限制单次输出长度。思考模式默认开着，推理内容按输出 token 计费，长字幕会比可见回答贵很多。长视频仍按约 30 分钟一块、分几步调用；刷新页面不会重新计费，重新开始处理才会（Related #175）
- 时间线为空时不再误导去改模型设置（Related #182）
- 本地导入调用 Whisper 时，不再因为多传了时间戳、标点或超时参数，在转写开始前就失败。未安装时仍指到「设置 → 转写」
- Whisper 只返回空白片段，或上次留下的字幕文件没有正文时，不再把空文件当成转写成功
- 本地导入没有可用字幕时，失败说明会指到「设置 → 转写」，也可以在重新导入时附上 .srt。已经失败、只记下「字幕文件不存在」的项目，打开后同样能看到这条去向（#186）
- 桌面端连续查看项目、下载或生成合集时，不再因为数据库连接占满而打不开列表和详情（#175）
- 切片标题含中文等非英文字符时，预览和下载不再因为响应头无法编码而失败

## [1.3.4] - 2026-09-24

### 修复
- macOS 桌面端切片生成后可以预览，下载会保存到「下载」文件夹（#166 / #168）
- 片源处理进度显示更准：不再因读错字段停在约 5%；真下载失败仍需看日志（Related #163 / #169）
- 导入任务失败时，Celery 结果可正确记为 FAILURE（#20 / #170）
- 无字幕或未安装 Whisper 时，失败提示指到「设置 → 转写」（#165 族 / #171）
- 没有可用模型或连接测试失败时，提示需自备 API Key，并指到「设置 → 模型」（Related #161/#162 / #174）

## [1.3.3] - 2026-09-23

### 修复
- 非 Mac 安装 Whisper 时，不再误报「仅支持 Apple Silicon」并拦住安装（#145）
- 处理完成后进度弹窗不再空转；项目目录找不到时，状态查询不再整页失败（#152）
- 分类列表还没加载完时，导入入口不再崩溃（#153）
- 本地 Whisper 转写失败时给出可读提示，应用继续运行（#154）
- 升级后若项目里还有旧的状态或类型值，启动时自动改写，项目列表能打开（#155）
- 桌面端下载 Whisper 模型时，不再因进度条写控制台而失败（#157）

## [1.3.2] - 2026-09-22

### 新增
- **发布到海外平台（Upload-Post）**：切片可经 [Upload-Post](https://www.upload-post.com) 一次发到 TikTok / Instagram / YouTube Shorts / Facebook / LinkedIn / X / Threads / Pinterest / Bluesky 等，
  与 B 站投稿并列；先按预设渲成片（竖屏平台默认 `shorts`），再异步提交并轮询各平台结果。视频处理仍全部在本地。
  入口：`autoclip publish`、MCP `publish_clip` / `get_publish_status` / `list_publish_profiles`、API `/api/v1/publish/upload-post/*`；
  配置用 `UPLOAD_POST_API_KEY` / `UPLOAD_POST_USER`、`autoclip publish --api-key … --user … --save`，或设置页「发布」。
  切片的「发布导出」里可以「发到海外平台」：勾选已连接的平台，默认先私密试发（`docs/PUBLISH_UPLOAD_POST.md`）。
  发布客户端按当前 Upload-Post 文档和 OpenAPI 重写：过期账号不拿来发，Reddit 暂不发送，超长 YouTube 标题单独截短，提交后每 10 秒查一次结果。无效 key 打线上接口会得到 401。进程中断后未提交的任务会标成失败，而不是一直停在排队。
  应用里的发布收成一条：切片上打开发布，现在发或定时，成片画幅跟着账号走。项目里看记录并取消还没发出的排期。记录可以换成月历；「排这一周」把还没发的切片按分数填进周一、三、五的 09:00，确认后才提交。
  B 站和海外账号在同一处配置、同一页勾选。设置里粘贴 Cookie 并校验，发布页出现 B 站；只发 B 站时渲成横屏，和竖屏账号一起发时各自渲。定时要晚于现在两小时，还没到点的可以取消。抖音、小红书、快手仍然没有投稿接口。
- **自动封面**：设置页「封面」可配 OpenAI 兼容、Seedream（火山方舟）或通义万相。发布页可预览、改文案、重新生成。B 站投稿优先用设计封面；生图失败或未生成时截帧兜底，封面失败不挡投稿。Seedream 参考帧走 generations 的 image 字段，校对用豆包视觉。

### 改进
- **设置「发布」把 B 站和海外拆开**：B 站 Cookie 输入和保存放在最上面，不再跟在海外密钥后面，避免一进来找不到贴 Cookie 的地方。
- **设置页模型名单跟得上服务商**：下拉换成当前常用型号，去掉已下架的 gpt-4o、gemini-1.5、qwen-turbo 等。通义领先 `qwen3.8-max` / `qwen3.8-flash`，Gemini 默认 `gemini-3.8-flash`（2.5 仅作旧账号兜底）。填写密钥后向服务商拉取最新 `/models`，与内置名单合并；拉不到时仍显示内置列表，可点刷新。
- **DeepSeek / Seed / Kimi / GLM / Grok 走官方接口**：设置页可直接选，不再借硅基流动。DeepSeek 默认 `deepseek-flash`（V4.1）；Seed 走火山方舟，默认 `doubao-seed-2-1-lite-260915`。硅基流动不再作为独立提供商出现（旧配置仍能读，打开设置页会切到 DeepSeek 官方）。
- **发布操作教程入口**：设置「发布」、切片发布页和周排期空态增加「操作教程」，打开官网 `guides/publish/`。具体步骤（Upload-Post 密钥、B 站 Application → Cookies 三个字段、仅自己试发）写在官网，改步骤不用发客户端。
- **应用内更新提示**：桌面端发现新版本后在后台下载。顶栏箭头放在语言、主题、设置这一组常驻入口的外面，提示从图标下面展开。点「暂不」只关掉这次提示，图标还在。没有新版本时箭头不出现。已经是最新版时一天查一次；发现过新版本或检查失败时，下次打开会再查。提示里的说明来自该版本的更新日志。
- **不再用飞书表格收集反馈。** 应用内反馈跟随八种界面语言。点发送不看匿名统计开关：故障进入 GitHub Issue，想法和其他进入 Discussions。邮箱不写进公开帖。
- **应用内反馈自动收件。** 每小时把新的 `feedback_submitted` 写进 GitHub，同一条反馈编号只写一次。
- **真实私密试发脚本**：`scripts/verify_live_publish.py` 用本机密钥做一次 Upload-Post 私密投稿和 B 站仅自己可见投稿，打小版本前跑。没有密钥时直接说明缺什么，不假装成功。

### 修复
- 数据库清理脚本失败时返回退出码 1。之前异常被接住后进程仍以 0 退出，调用方会以为清理已经成功。
- 发布导出 ffmpeg 失败时把错误文本切成了单个字符（`[-800]`），空输出直接 `IndexError`；改为切片 `[-800:]`

## [1.3.1] - 2026-09-21

### 改进
- **八语产品界面与官网**：中、英、日、韩、西、葡、俄、法覆盖主要界面、语言选择、表单日期组件和原生托盘；跟随系统或手动选择并保存，切换不重置正在编辑的内容。官网同步八语与可分享语言链接。
- **八语仓库主页**：中文、英文、日文、韩文、西班牙文、葡萄牙文、俄文、法文 README，统一下载入口、真实界面截图、使用说明和可核验的成就徽章；增加文档一致性检查。
- **联系方式精简**：README 移除 QQ、飞书和二维码，仅保留邮箱；同步整理安装、FAQ、Docker 和贡献指南。
- **匿名使用统计 v2**：区分导入、处理、导出、下载的请求与实际结果，增加版本和运行环境标记，避免重复统计；关闭统计后清理待观察任务，不采集 DOM 文本和原始错误内容。
- **崩溃诊断**：接入前端与 Python 错误上报、版本标记及前端 source maps；在发送前过滤请求、日志、变量和错误正文，设置中可关闭。
- **桌面更新**：新增手动检查更新和启动时的每日检查，确认后下载安装；为后续版本提供签名更新包。v1.3.0 用户需先手动安装本版。

### 修复
- 网页开发预览从统一版本配置读取版本号，避免继续显示旧版默认值。
- 手动检查更新遇到网络错误时显示失败，避免误报“已是最新版本”。
- 崩溃报告开关在发送前重新检查，后端关闭后无需重启即可拦截后续错误事件。

## [1.3.0] - 2026-09-20

### 新增
- **`autoclip` 命令行**：`autoclip run video.mp4 --provider ollama` 一条命令出片，`list / show / providers / doctor` 子命令，`--json` 给脚本与 agent；与桌面应用共用数据目录与 SQLite（`pip install -e .`；`docs/CLI_AND_MCP.md`）
- **MCP server**（`autoclip mcp`，stdio）：`clip_video`、`start_clip_job` / `get_job_status`、`get_project`、`list_projects`、`list_providers`、`check_environment`，Cursor / Claude 可直接调用；Agent skill `skills/autoclip/SKILL.md`
- **本地模型预设 Ollama / LM Studio**：设置页提供商下拉直接可选，自动列出服务端模型，无需 API Key；Docker / CLI 可用 `LLM_PROVIDER=ollama`
- `GET /settings/local-presets`、`GET /settings/compatible-models?base_url=`；`POST /settings/test-api` 接受 `ollama` / `lmstudio`
- **出片质量工程化**：按时长分档（短/中/长）覆盖提示词里写死的 90 秒规则；时间线对齐字幕边界并去重；评分数量不匹配不再整块丢、低于阈值保底 top-K。回归入口 `python -m backend.eval`
- **发布导出**：切片可渲成抖音/小红书/Shorts 9:16 或 B 站横屏（烧字幕 + 标题卡）。入口：详情页「导出」、`autoclip export`、MCP `export_clip`
- **Docker / 本地脚本模式可用设置页**：`GET/PUT /settings`、`/test-api`、`/current-provider`、`/compatible-models` 等配置端点不再要求桌面模式；Web 端设置页可直接保存 LLM 提供商与密钥到数据目录的 `settings.json`，api 与 worker 自动热重载。首屏如实显示 `.env` 里的 `LLM_PROVIDER` / `API_MODEL_NAME`（#100）
- **失败要像失败**：LLM 未配置 / 字幕缺失或为空 / 大纲提取全部失败或不可解析 / 时间线为空 / 没有片段过评分 / ffmpeg 没产出切片——
  流水线一律进 `failed`，带阶段（SUBTITLE / ANALYZE / EXPORT）和一句可执行的提示（去哪个设置项、装什么）。不再出现 `Completed · 0 切片`
  或永远 `processing`。`ProjectResponse` 新增 `error_message`（取最近失败任务，CLI 路径回退 `project_metadata.last_error`），详情页 / 项目卡 / 应用内反馈直接展示（#100 #11 #24）
- LLM 单个文本块失败仍继续（长视频偶发超时不毁整条），只有全部失败才报错
- **通义千问国际站**（#45）：设置页通义千问卡片新增「中国站 / 国际站」开关，alibabacloud.com 开通的 Key 可直接用；Docker 用 `DASHSCOPE_BASE_URL`。国际站走 OpenAI 兼容模式，按实例隔离，不改全局 SDK 地址
- **设置页「最低评分阈值」真正生效**：以前只改了 API 进程内存，流水线（worker / 本地线程）一直用常量 0.7；现在 step3 按 settings.json 热重载读取，CLI `--min-score` 仍优先。`chunk_size` / `max_clips` 同样进入 settings，供后续步骤接入
- 发版工具：`scripts/bump_version.py`（四处版本号统一 + CHANGELOG 滚动，`--check` 校验一致）、`scripts/release_notes.py`（Release 正文从 CHANGELOG 生成）；`RELEASE_CHECKLIST.md` 改写为周更流程

### 修复
- DashScope 提供商不再把完整 API Key 打进 INFO 日志
- **本地上传的项目从不自动开始处理**：`/projects/upload` 启动导入任务的代码引用了未定义的 `db`，`NameError` 被吞掉，项目一直停在 pending 等用户手点「开始处理」（自 2026-05 `593cc62b` 起）
- **桌面模式多线程写 SQLite 互相回滚**：文件型 SQLite 之前用 `StaticPool`（全进程一条连接），导入线程结束时的 ROLLBACK 会抹掉流水线线程刚写入的 Task 行（`ObjectDeletedError`、任务凭空消失、进度卡住）。改为默认连接池 + WAL，`StaticPool` 仅保留给 `:memory:`
- 桌面模式下 Celery 任务内的 `self.update_state()` 不再去连 Redis 结果后端（直接 ConnectionRefused 拖死导入任务）
- **开着浏览器「翻译此页」时切换提供商 / 输入模型名整页崩溃**（#100）：Chrome / Edge 翻译会把文本节点换成 `<font>`，React 更新时抛 `removeChild NotFoundError`。现在在挂载前对 `removeChild` / `insertBefore` 做守卫，节点已被外部脚本移动时跳过而不是崩；错误边界页识别到该情况会用中英双语提示关闭翻译
- 错误边界降级页按 `DESIGN.md` 重做（去掉紫色渐变与 AntD `Result`，单色卡片 + `Btn` 原语），「返回首页」在 HashRouter 下真正回到首页
- macOS 开着系统代理（Clash 等）时本地 Ollama / LM Studio 请求被送进代理导致 502：对 localhost / 内网地址不再读取代理环境变量
- 设置页首屏偶发不请求当前模型（`apiConfig.notifyListeners` 遍历中被 listener 自删）
- 从本地预设切回云端提供商时模型名不再残留 `qwen2.5:7b` 之类本地模型名

## [1.2.1] - 2026-09-06

> 止血版：让 README 推荐的 `docker compose` 路径和本地脚本路径真正能跑通一次完整处理（issue #88 及其一长串重复 issue）。

### 新增
- **OpenAI 兼容接口自定义 `base_url`**：设置页 OpenAI 提供商新增「接口地址」，可接智谱 / DeepSeek / OpenRouter / 本地 Ollama、vLLM、LM Studio 等；自建服务可不填 key（#72 #57，替代 #78）
- **Windows x64 安装包**（首个版本，NSIS，按用户安装）：`scripts/build_windows_x64.sh` + `desktop-build.yml` Windows job；与 macOS 共用 `scripts/lib/desktop_build_common.sh`（#73）
- Docker / 脚本模式可用环境变量配置 LLM：`LLM_PROVIDER`、`API_MODEL_NAME`、`OPENAI_BASE_URL`、`API_{DASHSCOPE,OPENAI,GEMINI,SILICONFLOW}_API_KEY`；compose 透传给 api 与 worker，CI docker-smoke 断言其生效
- `requirements.txt` 直接依赖全部锁定版本（与 CI / Docker 实装一致；3.11 与便携 3.13 均可解析）

### 修复
- **设置页选择的 LLM 提供商从未被持久化**：`api_provider` / `api_base_url` 现在真正写入 `settings.json` 并被流水线读取；`/settings/current-provider` 不再固定返回通义千问；设置保存后 API 进程与 Celery worker 按文件 mtime 自动重载，不必重启
- 模型选择框（`mode="tags"`）手动输入后会把数组发给后端导致保存失败，已归一为字符串
- Docker 镜像无法构建：`.dockerignore` 误排除 `docker-entrypoint.sh` / `docker-dev-entrypoint.sh`（#1 #4 #9 #47 #50 #88）
- Windows 克隆后容器无法启动：新增 `.gitattributes`，shell 脚本强制 LF 行尾（#73 #88）
- Docker 下任何任务都不执行：compose / dev compose 的 Celery worker 未指定 `-Q`，只监听默认队列；现在消费 `celery,processing,video,notification,upload`。本地脚本 `start_autoclip.sh` 同步补齐 `celery` 与 `video` 队列（#88）
- Docker 下项目提交后立刻被标记失败：`task_submission_utils` 里一段仅用于诊断的 `redis.Redis(host='localhost')` 位于 `try` 内并向上抛异常；改为走 `REDIS_URL` 且失败仅记 warning（#88）
- YouTube 解析在作者机器以外 500：`youtube.py` 中硬编码的 `/Users/zhoukk/...` yt-dlp 路径与 `cwd` 改为 `sys.executable -m yt_dlp` + 数据目录；同步清理 `fix_project_thumbnails.py` 与设置页里的硬编码路径（#88）
- LLM 评分步骤对 list 输入未做 JSON 序列化（`_build_full_input`）（#53）
- 一次请求 5 种字幕语言触发 YouTube 429：默认改为 `zh-Hans,zh,en`，可用 `AUTOCLIP_YT_SUBTITLE_LANGS` 覆盖（#88）

### 改进
- Docker 基础镜像 `python:3.9-slim` → `python:3.11-slim`（当前 yt-dlp 已不支持 3.9，且 3.9 下只能拿到 360p）
- `docker-compose.yml` 四个服务共用 `autoclip:local` 镜像，只需构建一次
- CI 新增 `docker-smoke` job：构建镜像、拉起 redis + api + worker、校验健康检查、yt-dlp 可用、REDIS_URL 连通、worker 监听了全部路由队列
- 桌面壳启动后端时注入 `AUTOCLIP_APP_VERSION`，后端 `/settings` 不再固定返回 `1.0.0`
- 桌面壳按平台设置数据目录 `AUTOCLIP_APP_DIR`（macOS 路径不变；Windows 为 `%APPDATA%\AutoClip`），Windows 下强制 `PYTHONUTF8=1` 且不弹控制台窗口
- `src-tauri/Cargo.toml` 版本与 `tauri.conf.json` 对齐
- `desktop-build.yml` 改为 macOS + Windows 并行构建，`release` job 汇总产物，单一平台失败不阻塞另一平台上传

### 移除
- 删除无任何引用的 `backend/api/v1/youtube_improved.py`

## [1.2.0] - 2026-06-03

> 接入产品分析,为后续账号 / 商业化打数据地基。

### 新增
- 接入 PostHog 匿名产品分析：覆盖安装/启动/更新、素材导入、出片导出、流程失败、设置 API key 等关键事件，每条事件自动携带应用版本/系统/架构等全局属性
- 设置页新增「隐私与数据」开关，可随时关闭匿名使用统计（关闭立即停止上报，重启仍生效）
- 新增埋点体系文档 `docs/ANALYTICS.md` 与中英文隐私政策 `docs/PRIVACY.md` / `docs/PRIVACY.en.md`

### 历史累积（1.0.0 之后陆续加入、此前未单独记录）
- 视频标题编辑、B站多账号管理与账号健康状态监控、拖拽排序、视频分类、Docker 管理脚本

## [1.1.0] - 2026-05-31

> 让 macOS 桌面客户端真正可装、可用、能出片。

### 新增
- 🖥️ 桌面客户端零依赖安装：内置便携 Python 运行时 + 静态 ffmpeg/ffprobe，用户无需预装 Python/ffmpeg
- 🗣️ 本地字幕转写（按需安装）：无字幕视频可在「设置 → 语音转写」一键安装 faster-whisper 并自选模型

### 修复
- 修复桌面应用启动黑屏（前端 vendor chunk 加载顺序导致 React 未挂载）
- 修复项目列表一直「加载中」（运行时缺少 pytz 等依赖导致接口 500）
- 修复导入/重试时「重试失败 / 已开始重试」提示疯狂弹窗的循环
- 修复处理一直卡在 0%「初始化中」（桌面模式流水线改为本地执行，不再依赖 Redis）
- 修复换机后无法处理视频（内置 ffmpeg 改为静态自包含版本并正确接入后端）

### 改进
- AI 提供商 Gemini 迁移到官方新版 `google-genai` SDK
- CI 桌面构建统一为一条经过验证的流程（python-build-standalone）
- 仓库清理：移除大量历史脚本与一次性文档，整理项目结构

## [1.0.0] - 2024-01-15

### 新增
- 🎬 支持YouTube视频下载
- 🎬 支持B站视频下载
- 🎬 支持本地文件上传
- 🤖 AI智能视频分析
- ✂️ 自动视频切片
- 📚 智能合集生成
- 🎨 现代化Web界面
- 🚀 异步任务处理
- 📊 实时进度监控
- 🔐 B站账号管理
- 📱 响应式设计
- 🛠️ 一键启动脚本

### 技术特性
- FastAPI后端框架
- React + TypeScript前端
- Celery异步任务队列
- Redis消息代理
- SQLite数据库
- WebSocket实时通信
- 通义千问AI集成

## [0.9.0] - 2024-01-01

### 新增
- 基础项目架构
- 核心API接口
- 基础前端界面
- 视频处理流水线
- AI分析服务

### 技术栈
- Python 3.8+
- React 18
- FastAPI
- Celery
- Redis
- SQLite

---

## 版本说明

### 版本号格式

我们使用语义化版本控制 (SemVer)：

- **主版本号**: 不兼容的API修改
- **次版本号**: 向下兼容的功能性新增
- **修订号**: 向下兼容的问题修正

### 变更类型

- **新增**: 新功能
- **改进**: 现有功能的改进
- **修复**: Bug修复
- **移除**: 移除的功能
- **安全**: 安全相关的修复

### 链接

- [Unreleased]: https://github.com/zhouxiaoka/autoclip/compare/v1.8.6...HEAD
- [1.8.6]: https://github.com/zhouxiaoka/autoclip/compare/v1.8.5...v1.8.6
- [1.8.5]: https://github.com/zhouxiaoka/autoclip/compare/v1.8.4...v1.8.5
- [1.8.4]: https://github.com/zhouxiaoka/autoclip/compare/v1.8.3...v1.8.4
- [1.8.3]: https://github.com/zhouxiaoka/autoclip/compare/v1.8.2...v1.8.3
- [1.8.2]: https://github.com/zhouxiaoka/autoclip/compare/v1.8.1...v1.8.2
- [1.8.1]: https://github.com/zhouxiaoka/autoclip/compare/v1.8.0...v1.8.1
- [1.8.0]: https://github.com/zhouxiaoka/autoclip/compare/v1.7.9...v1.8.0
- [1.7.9]: https://github.com/zhouxiaoka/autoclip/compare/v1.7.8...v1.7.9
- [1.7.8]: https://github.com/zhouxiaoka/autoclip/compare/v1.7.7...v1.7.8
- [1.7.7]: https://github.com/zhouxiaoka/autoclip/compare/v1.7.6...v1.7.7
- [1.7.6]: https://github.com/zhouxiaoka/autoclip/compare/v1.7.5...v1.7.6
- [1.7.5]: https://github.com/zhouxiaoka/autoclip/compare/v1.7.4...v1.7.5
- [1.7.4]: https://github.com/zhouxiaoka/autoclip/compare/v1.7.3...v1.7.4
- [1.7.3]: https://github.com/zhouxiaoka/autoclip/compare/v1.7.2...v1.7.3
- [1.7.2]: https://github.com/zhouxiaoka/autoclip/compare/v1.7.1...v1.7.2
- [1.7.1]: https://github.com/zhouxiaoka/autoclip/compare/v1.6.9...v1.7.1
- [1.6.9]: https://github.com/zhouxiaoka/autoclip/compare/v1.6.8...v1.6.9
- [1.6.8]: https://github.com/zhouxiaoka/autoclip/compare/v1.6.6...v1.6.8
- [1.6.6]: https://github.com/zhouxiaoka/autoclip/compare/v1.6.5...v1.6.6
- [1.6.5]: https://github.com/zhouxiaoka/autoclip/compare/v1.6.4...v1.6.5
- [1.6.4]: https://github.com/zhouxiaoka/autoclip/compare/v1.6.3...v1.6.4
- [1.6.3]: https://github.com/zhouxiaoka/autoclip/compare/v1.6.2...v1.6.3
- [1.6.2]: https://github.com/zhouxiaoka/autoclip/compare/v1.6.1...v1.6.2
- [1.6.1]: https://github.com/zhouxiaoka/autoclip/compare/v1.6.0...v1.6.1
- [1.6.0]: https://github.com/zhouxiaoka/autoclip/compare/v1.5.9...v1.6.0
- [1.5.9]: https://github.com/zhouxiaoka/autoclip/compare/v1.5.8...v1.5.9
- [1.5.8]: https://github.com/zhouxiaoka/autoclip/compare/v1.5.7...v1.5.8
- [1.5.7]: https://github.com/zhouxiaoka/autoclip/compare/v1.5.6...v1.5.7
- [1.5.6]: https://github.com/zhouxiaoka/autoclip/compare/v1.5.3...v1.5.6
- [1.5.3]: https://github.com/zhouxiaoka/autoclip/compare/v1.5.2...v1.5.3
- [1.5.2]: https://github.com/zhouxiaoka/autoclip/compare/v1.5.1...v1.5.2
- [1.5.1]: https://github.com/zhouxiaoka/autoclip/compare/v1.5.0...v1.5.1
- [1.5.0]: https://github.com/zhouxiaoka/autoclip/compare/v1.4.0...v1.5.0
- [1.4.0]: https://github.com/zhouxiaoka/autoclip/compare/v1.3.5...v1.4.0
- [1.3.5]: https://github.com/zhouxiaoka/autoclip/compare/v1.3.4...v1.3.5
- [1.3.4]: https://github.com/zhouxiaoka/autoclip/compare/v1.3.3...v1.3.4
- [1.3.3]: https://github.com/zhouxiaoka/autoclip/compare/v1.3.2...v1.3.3
- [1.3.2]: https://github.com/zhouxiaoka/autoclip/compare/v1.3.1...v1.3.2
- [1.3.1]: https://github.com/zhouxiaoka/autoclip/compare/v1.3.0...v1.3.1
- [1.3.0]: https://github.com/zhouxiaoka/autoclip/compare/v1.2.1...v1.3.0
- [1.2.1]: https://github.com/zhouxiaoka/autoclip/compare/v1.2.0...v1.2.1
- [1.2.0]: https://github.com/zhouxiaoka/autoclip/releases/tag/v1.2.0
- [1.1.0]: https://github.com/zhouxiaoka/autoclip/releases/tag/v1.1.0
- [1.0.0]: https://github.com/zhouxiaoka/autoclip/releases/tag/v1.0.0
