# AutoClip 一句话 Prompt 配方手册（Claude Code / Cursor / Codex / Antigravity）

安装 `uvx autoclip-mcp` 与 `npx skills add zhouxiaoka/autoclip` 后，直接在任意 Agent 对话框里复制以下一句话即可开箱跑通全流程（或直接输入 `/` 调用内置 MCP Prompt）。

---

## 配方 1：昨晚 3 小时 OBS 游戏录屏 → 团灭/尖叫高光 → 5 条竖屏 Shorts
- **内置 MCP Prompt**：`/clip_obs_gaming_highlights`
- **直接对 Agent 说**：
  > 「帮我扫描昨晚 3 小时的 OBS 录屏，找出所有团灭和尖叫的片段，加上高亮情绪字幕，导出 5 条竖屏 Shorts。」
- **Agent 自动执行的工具链**：
  1. `check_environment()` → 检查本机 `ffmpeg` 与模型环境
  2. `list_recordings(since_hours=24, limit=10)` → 自动扫描 OBS 录屏目录找到最新文件
  3. `list_styles()` → 选用高对比情绪字幕模板（如 `street`、`streamer_pip`、`streamer_split`）
  4. `start_quick_output(source=..., platforms=["youtube_shorts"], goal="highlight", replay_source="obs", max_clips=5, portrait_layout="crop", template="street", instruction="找出所有团灭和尖叫的片段，突出情绪关键词")`
  5. 轮询 `get_quick_output_status` → 完成后 `export_kits=true` 交付 5 条成片、封面、文案与 ZIP 发布包

> **超长 3 小时录屏小技巧**：如果想先试跑最后 1 小时验证效果，直接在话术里加上「先只扫第 2 到第 3 小时」，Agent 会自动传入 `start_sec=7200, end_sec=10800`。

---

## 配方 2：播客 / 访谈链接 → 多平台竖屏 + 封面 + 发布包
- **内置 MCP Prompt**：`/clip_podcast_to_shorts`
- **直接对 Agent 说**：
  > 「把这个 YouTube 访谈链接用杂志风（`editorial`）切成 5 条抖音和 YouTube Shorts 竖屏成片，满屏人脸追踪，配好封面和发布包：https://www.youtube.com/watch?v=...」
- **工具链**：`list_styles` → `start_quick_output(source=..., platforms=["douyin", "youtube_shorts"], goal="content", template="editorial", max_clips=5, portrait_layout="crop")` → `get_quick_output_status(export_kits=true)`

---

## 配方 3：零 API Key 模式（复用 Claude Code / Cursor / Codex 订阅额度）
- **内置 MCP Prompt**：`/clip_zero_api_key`
- **直接对 Agent 说**：
  > 「我没配 AutoClip API Key，用零 Key 模式把 `~/Movies/talk.mp4` 本地转写完，由你直接读字幕挑 4 条最抓人的观点，用 `street` 模板渲染成竖屏抖音并打包。」
- **工具链**：`prepare_media(source=...)`（0 LLM 调用）→ 宿主 Agent 读字幕规划 `clips` → `render_from_plan(project_id=..., clips=[...], platforms=["douyin"], template="street", export_kits=true)`

---

## 配方 4：参考爆款视频 → 克隆同款模板 → 套用出片
- **内置 MCP Prompt**：`/clone_viral_style`
- **直接对 Agent 说**：
  > 「照着 `~/Downloads/viral_ref.mp4` 的字幕和版式克隆一套新的 AutoClip 模板，然后用这套模板把 `~/Movies/interview.mp4` 切成 3 条小红书成片。」
- **工具链**：调用 `skills/template-cloner/SKILL.md` 生成并热装模板 → `list_styles()` 校验 → `start_quick_output(template=新模板ID)`

---

## 配方 5：批量扫描本地目录依次出片
- **内置 MCP Prompt**：`/batch_repurpose_folder`
- **直接对 Agent 说**：
  > 「扫描 `~/Movies/podcasts/` 里的全部视频，逐条用 `editorial` 模板生成抖音发布包，全部完成后给我一张汇总表。」
- **工具链**：`list_recordings(directory="~/Movies/podcasts/")` → 严格串行逐条 `start_quick_output` + `get_quick_output_status(export_kits=true)` → 输出路径汇总表
