# ModelGo Setup Guide (AutoClip)

**English** · [简体中文](MODELGO_SETUP.md)

**ModelGo** is an all-in-one AI model gateway for developers, teams, and enterprises. With one API key, you can call leading text models (Claude, GPT, Gemini, DeepSeek) alongside multimodal image, audio, and video models. It supports both OpenAI and Anthropic protocols with 99.99% uptime, 24/7 engineering support, per-call billing visibility, and budget spend caps.

> **AutoClip Exclusive Offer**: Sign up via the [AutoClip × ModelGo link](https://modelgo.ai/?utm_source=autoclip&utm_medium=sponsorship&utm_content=docs&campaign_id=autoclip&ad_group_id=docs) for **40% off DeepSeek V4.1 Flash** and up to **$25 in bonus credit** on your first top-up.

---

## Step 1: Sign Up & Create an API Key

1. Register at [ModelGo](https://modelgo.ai/?utm_source=autoclip&utm_medium=sponsorship&utm_content=docs&campaign_id=autoclip&ad_group_id=docs) and sign in to the console.
2. Top up your balance (eligible for up to $25 first-top-up bonus credit) and create a new API key (`sk-...`) under **API Keys**.
3. Keep your API key private and never commit it to public repositories.

---

## Step 2: Connect ModelGo in AutoClip

### Option A: One-Click Preset (`v1.6.3+`)

1. Open AutoClip — **ModelGo** is pre-selected first in the First-Run setup dialog and pinned at the top of **Settings → AI Models → Recommended**.
2. Paste your ModelGo API key.
3. Click **Test connection** / **Auto-configure models** to automatically wire analysis, vision, and AI cover generation.

### Option B: Manual OpenAI-Compatible Endpoint (Any Version)

Under **Settings → AI Models → Custom OpenAI-Compatible**:

| Field | Value |
| :--- | :--- |
| **Protocol** | OpenAI-compatible (`openai-completions`) |
| **Base URL** | `https://api.modelgo.ai/v1` |
| **API Key** | Your ModelGo API key |

---

## Step 3: Recommended Models

| Role | Recommended Model IDs | Notes |
| :--- | :--- | :--- |
| **Clip Analysis (Fast & Cost-Effective)** | `deepseek-flash`, `gemini-3.5-flash`, `qwen3.8-flash` | High speed and low cost (40% off DeepSeek V4.1 Flash on sign-up) |
| **Deep Reasoning & Copywriting** | `gpt-5.4-mini`, `claude-sonnet-5.5` | Great for long podcasts, interviews, and viral titles |
| **Vision / Frame Understanding** | `gemini-3.5-flash`, `gpt-5.4-mini`, `claude-sonnet-5.5` | Ideal for gaming replays and low-dialogue videos |
| **AI Cover Generation** | `gpt-image-2`, `seedream-5.5`, `gemini-3.1-flash-image` | Standard `/v1/images/generations` endpoint |

> For full API parameters and live model catalogs, see the [ModelGo Quickstart Documentation](https://modelgo.ai/docs/quickstart/overview).
