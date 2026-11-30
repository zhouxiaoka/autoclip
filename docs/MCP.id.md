# Panduan AutoClip MCP & AI Agent

**Bahasa Indonesia** · [English](MCP.en.md) · [ZH](CLI_AND_MCP.md) · [JA](MCP.ja.md) · [KO](MCP.ko.md) · [ES](MCP.es.md) · [DE](MCP.de.md)

Ubah Claude Code, Cursor, Windsurf, OpenCode, atau agen AI kompatibel MCP apa pun menjadi editor video format pendek otonom. Server MCP AutoClip memakai ulang pipeline local-first, mesin rendering, dan pengaturan model yang persis sama dengan aplikasi desktop — tanpa langganan, tanpa paywall, 100% rendering lokal.

---

## Pemasangan 1 Baris

### Claude Code
```bash
claude mcp add autoclip -- uvx autoclip-mcp
```

### Agent Skill (Claude Code / Cursor / Codex / OpenCode)
```bash
npx skills add zhouxiaoka/autoclip
```

Repositori ini juga menyediakan [marketplace plugin](../.agents/plugins/marketplace.json) yang tidak terikat agen, yang mendaftarkan skill `autoclip` dan `template-cloner` serta [`.mcp.json`](../.mcp.json) yang menjalankan `uvx autoclip-mcp` dan meneruskan `AUTOCLIP_API_KEY`. Codex: `codex plugin marketplace add zhouxiaoka/autoclip`, lalu `codex plugin add autoclip@autoclip` (konfigurasi bawaan mengatur `startup_timeout_sec` ke 120 untuk unduhan `uvx` pertama). Claude Code: `/plugin marketplace add zhouxiaoka/autoclip`, lalu pasang plugin `autoclip`.

### Cursor / Windsurf / Klien MCP Umum (`mcp.json`)
```json
{
  "mcpServers": {
    "autoclip": {
      "command": "uvx",
      "args": ["autoclip-mcp"]
    }
  }
}
```

> **Persyaratan:** Python 3.10+ (3.11 disarankan), `uv` (`uvx`), dan `ffmpeg` di `PATH`. Jalankan `autoclip --version` atau panggil MCP `get_version` untuk memeriksa versi terpasang.

---

## Contoh Prompt untuk AI Agent Anda

Setelah terhubung, cukup minta agen Anda dalam bahasa natural:

- *"Potong `/path/to/podcast.mp4` menjadi TikTok vertikal dan YouTube Shorts dengan gaya `editorial`, lalu ekspor kit siap posting."*
- *"Unduh URL wawancara YouTube ini, generate Reels 9:16 dengan caption Inggris yang dibakar ke video, lalu berikan folder output-nya."*
- *"Daftarkan semua gaya penyuntingan AutoClip yang tersedia (`list_styles`) dan render ulang klip #2 dengan gaya `street`."*

---

## Alat MCP Inti

| Alat | Tujuan |
| :--- | :--- |
| `get_version` | Mengembalikan versi paket AutoClip terpasang |
| `list_styles` | Mendaftar gaya pengemasan yang tersedia (`editorial`, `street`, `news`, `cinema`, `classic`, plus template awan) |
| `start_quick_output` | Memulai tugas pemotongan + pengemasan asinkron (menerima path lokal atau URL YouTube/Bilibili HTTPS) |
| `get_quick_output_status` | Menginterogasi `progress`, `stage`, `eta`, `poll_after_sec`, dan mengambil `video_path`, `cover_path`, `post`, serta `kit_path` final |
| `cancel_job` | Mengakhiri proses FFmpeg tugas aktif dengan aman dan mempertahankan klip yang sudah selesai |

### Contoh Payload `start_quick_output`
```json
{
  "source": "/absolute/path/talk.mp4",
  "srt_path": "/absolute/path/talk.srt",
  "platforms": ["tiktok", "youtube_shorts"],
  "portrait_style": "podcast",
  "template": "editorial"
}
```

Platform ID yang didukung: `tiktok`, `youtube_shorts`, `instagram_reels`, `youtube_long` (≥180s), `douyin`, `xiaohongshu`, `bilibili`.

---

## Kunci, Privasi & Model Lokal

- **Kunci API tidak pernah diteruskan dalam argumen alat MCP.** AutoClip membaca pengaturan desktop tersimpan Anda atau variabel lingkungan `AUTOCLIP_API_KEY`.
- **Mode 100% offline:** konfigurasikan **Ollama** atau **LM Studio** plus **Whisper / SenseVoice** lokal di Pengaturan AutoClip — tidak diperlukan kunci awan.
- **Direktori data terisolasi:** atur `AUTOCLIP_DATA_DIR=/path/to/demo-data` untuk memisahkan eksekusi agen dari pustaka desktop utama Anda.

Untuk flag CLI lengkap dan detail arsitektur, lihat [Referensi CLI & MCP (ZH)](CLI_AND_MCP.md) dan [Panduan OpenCode](OPENCODE.en.md).
