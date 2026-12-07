# ModelGo 接入指南（AutoClip）

[English](MODELGO_SETUP.en.md) · **简体中文**

**ModelGo** 是面向开发者、团队和企业的一站式 AI 模型聚合平台，通过一个 API Key 即可调用 Claude、GPT、Gemini、DeepSeek 等热门文本模型以及图片、语音、视频多模态模型，完整兼容 OpenAI 与 Anthropic 协议，服务可用性 99.99%，并提供 7×24 小时技术支持与逐笔账单/预算上限管理。

> **AutoClip 专属福利**：通过 [ModelGo 专属链接](https://modelgo.ai/?utm_source=autoclip&utm_medium=sponsorship&utm_content=docs&campaign_id=autoclip&ad_group_id=docs) 注册即享 **6 折 DeepSeek V4.1 Flash**，首次充值最高可享 **25 美元奖励**。

---

## 第一步：注册并创建 API Key

1. 打开 [ModelGo 官网注册页](https://modelgo.ai/?utm_source=autoclip&utm_medium=sponsorship&utm_content=docs&campaign_id=autoclip&ad_group_id=docs) 注册账号并登录控制台。
2. 在控制台完成首充（可享最高 25 美元赠金），并进入 **API Keys** 页面新建一把密钥（`sk-...`）。
3. 妥善保存密钥，不要提交到公开仓库或截图外泄。

---

## 第二步：在 AutoClip 中一键接入

### 方式 A：推荐位直接选择（`v1.6.3+` 开箱即用）

1. 打开 AutoClip，首次启动弹窗中默认已选中 **ModelGo**；或前往 **设置 → AI 模型**，在「推荐」首位点击 **ModelGo**。
2. 将上一步创建的 ModelGo API Key 粘贴到密钥输入框。
3. 点击 **测试连接** / **一键配置模型**，AutoClip 会自动完成分析、视觉与封面生图模型匹配。

### 方式 B：手动填写 OpenAI 兼容接口（任意版本通用）

如果你使用较早版本客户端或需要自定义配置，在 **设置 → AI 模型 → 自定义 OpenAI 兼容接口** 中填写：

| 字段 | 填写值 |
| :--- | :--- |
| **协议** | OpenAI 兼容（`openai-completions`） |
| **Base URL** | `https://api.modelgo.ai/v1` |
| **API Key** | 你的 ModelGo API Key |

---

## 第三步：推荐模型对照

以下模型均已在 ModelGo 模型广场提供，可按预算与速度自由切换：

| 用途 | 推荐模型 ID | 说明 |
| :--- | :--- | :--- |
| **高光分析与字幕成片（主力）** | `deepseek-flash`、`gemini-3.5-flash`、`qwen3.8-flash` | 性价比高、响应快（DeepSeek V4.1 Flash 享注册 6 折） |
| **高精度深度理解** | `gpt-5.4-mini`、`claude-sonnet-5.5` | 适合长访谈、深度播客与高质量英文标题文案 |
| **画面理解（视觉抽帧）** | `gemini-3.5-flash`、`gpt-5.4-mini`、`claude-sonnet-5.5` | 适合游戏直播、无字幕口播与多机位识别 |
| **AI 封面生图** | `gpt-image-2`、`seedream-5.5`、`gemini-3.1-flash-image` | 通过标准 `/v1/images/generations` 接口直接出图 |

> 完整协议与最新模型清单请查阅 [ModelGo 官方快速开始文档](https://modelgo.ai/docs/quickstart/overview)。
