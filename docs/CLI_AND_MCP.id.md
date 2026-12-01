# AutoClip Baris Perintah, MCP, dan Model Lokal

**Bahasa Indonesia** · [English](MCP.en.md) · [JA](MCP.ja.md) · [한국어](MCP.ko.md) · [Español](MCP.es.md) · [Deutsch](MCP.de.md)

Tiga penggunaan yang ditujukan untuk developer, semua menggunakan pipa dan direktori data yang sama dengan aplikasi desktop:

| Bentuk | Satu Kalimat | Pintasan |
|---|---|---|
| CLI | `autoclip produce video.mp4 --platform douyin` satu tombol menghasilkan video; `run` mempertahankan pintu masuk pemotongan lama | `backend/cli.py` |
| MCP server | Biarkan opencode / Cursor / Claude Code / klien MCP apa pun memanggil AutoClip secara langsung | `backend/mcp_server.py` |
| Preset model lokal | Pilih Ollama, LM Studio di halaman pengaturan / CLI tanpa perlu mengisi key | `backend/core/local_presets.py` |

1.5 satu tombol menghasilkan video menggunakan `backend/services/quick_output_runner.py` dan Studio desktop yang sama; logika berbagi pintu masuk pemotongan lama ada di `backend/services/local_runner.py`: tidak menjalankan FastAPI / Celery, menjalankan `SimplePipelineAdapter` di proses saat ini,
direktori hasil, metadata, dan catatan SQLite konsisten dengan desktop — video yang dihasilkan CLI, dapat dilihat di halaman utama aplikasi desktop.

---

## 1.5 Satu Tombol Menghasilkan Video (Direkomendasikan)

CLI / MCP dan desktop menggunakan versi yang sama dalam paket terpasang. Pertama cek `autoclip --version`; MCP dapat memanggil `get_version`. Keduanya membaca paket terpasang, dokumentasi tidak menyetel versi secara tetap.
Langkah penerimaan dan tes rekan untuk putaran ini lihat [1.5 Penerimaan dan Paket Tes](RELEASE_1_5.md).

```bash
# Gunakan konfigurasi model AI yang sudah disimpan di desktop; file lokal dan URL Bilibili / YouTube keduanya didukung.
autoclip produce talk.mp4 --srt talk.srt --platform douyin --platform youtube_shorts --json
autoclip produce talk.mp4 --platform douyin --portrait-style podcast --json
autoclip outputs PROJECT_ID --export-kits
```

`produce` menunggu produksi dan tugas auto-cover selesai, mengembalikan `video_path`, `cover_path`, `post`, `kit_path` untuk setiap versi.
`partial` berarti ada versi yang gagal, versi yang sudah selesai tetap disimpan; `failed` mengembalikan exit code 1, input tidak valid mengembalikan 2.
`outputs` tidak memanggil model; `--export-kits` menulis ZIP ke disk, menghasilkan paket baru setelah perubahan teks atau cover.
`--timeout` hanya menghentikan menunggu progres, tidak membatalkan rendering, CLI akan menunggu penutupan aman thread latar belakang; untuk polling latar belakang, lebih baik gunakan MCP.

MCP menggunakan `start_quick_output` (mengembalikan ID segera) dan `get_quick_output_status` (polling):

```json
{"source":"/absolute/path/talk.mp4","srt_path":"/absolute/path/talk.srt","platforms":["douyin","youtube_shorts"],"portrait_style":"podcast"}
```

Kemudian panggil `get_quick_output_status`, parameter `{"project_id":"ID yang dikembalikan","export_kits":true}`.
Status akhir adalah `completed` / `partial` / `failed`. Versi handshake MCP dan `get_version` sama dengan versi paket terpasang saat ini.
Jalankan layanan MCP hingga produksi selesai; ketika proses produksi keluar lebih awal, pencarian akan menampilkan `interrupted`, video yang selesai masih dapat diambil kembali.

Parameter rasio potret adalah `auto` / `interview` / `podcast`. Default Douyin, Xiaohongshu menggunakan wawancara, TikTok, Reels, Shorts menggunakan podcast;
pilihan manual hanya mengubah tata letak potret, platform Mandarin tetap Mandarin, platform Inggris tetap Inggris, lanskap tetap 16:9. Subtitle penuh layar Mandarin dibagi dua baris.
Aturan degradasi pemertahanan sumber lengkap dan bingkai karakter tetap berlaku: jika tidak ada jejak karakter yang tersedia, atau subtitle asli tidak dapat dipotong, gambar utuh akan dipertahankan.

ID platform yang didukung: `douyin`, `xiaohongshu`, `bilibili`, `tiktok`, `instagram_reels`, `youtube_shorts`, `youtube_long`.
`reels`, `shorts` adalah alias; `youtube_long` saat ini hanya menghasilkan fragmen lengkap minimal 180 detik, untuk materi pendek lebih pilih Shorts atau Bilibili.

Model, AI cover, dan kredit otomatis menggunakan pengaturan desktop yang sama. Saat memproduksi, jaga satu pintu masuk tetap berjalan; demo CLI / MCP baru disarankan menggunakan direktori data terpisah,
spesifik melalui `autoclip --data-dir /path/to/demo-data produce ...` atau variabel lingkungan MCP `AUTOCLIP_DATA_DIR`.
Direktori terpisah memerlukan konfigurasi model sendiri, tidak membaca key dari direktori data lain; pintu masuk baru tidak menggunakan penimpaan sementara `run --provider` lama.
`run` / `clip_video` / `start_clip_job` lama terus menyediakan pemotongan dan kumpulan video asli. Beberapa alat MCP ini ditandai deprecated di daftar alat.

`produce` `--template` dan `start_quick_output` `template` hanya diterima setelah `mcp_v2_tools` diaktifkan: `editorial` (gaya majalah), `street` (potongan jalanan), `news` (berita), `cinema` (sinema), `classic` (klasik). Nilai yang tidak didukung mengembalikan `invalid_input`. Saat saklar mati, mengirim gaya mengembalikan `disabled`, tidak mengirim tetap menggunakan produksi klasik. `template` dalam hasil kembali adalah gaya yang sebenarnya digunakan, `requested_template` adalah nilai permintaan. Ketika `pkg_templates_v1` mati, meskipun meminta majalah, potongan jalanan, berita, atau sinema, `template` tetap `classic`. Mengacu pada gaya dalam hasil kembali. MCP menyediakan tambahan `list_styles` dan `cancel_job` ketika `mcp_v2_tools` diaktifkan. Saklar ini default aktif, `AUTOCLIP_FLAGS=mcp_v2_tools=off` dapat mematikannya, setelah dimatikan kedua alat ini tidak terlihat di daftar alat.

**Gaya default: halaman impor desktop dan CLI / MCP berbeda, ini disengaja.**

| Pintasan | Ketika gaya tidak ditentukan |
|---|---|
| Halaman impor aplikasi desktop | Default memilih majalah (`editorial`), pengguna dapat mengubah ke potongan jalanan atau klasik |
| CLI `produce` tanpa `--template` | Klasik (`classic`) |
| MCP `start_quick_output` tanpa `template` | Klasik (`classic`) |

CLI dan MCP kebanyakan dipanggil oleh skrip atau asisten, default klasik memungkinkan output video yang sama sebelum dan sesudah pembaruan, juga tidak bergantung pada komponen pembungkus tingkat lanjut yang diinstal secara dinamis. Untuk majalah atau potongan jalanan, kirimkan secara eksplisit `--template editorial` / `template: "street"`.

Status tugas selalu membawa `progress`, `stage`, `eta`, `poll_after_sec`. Periksa ulang setelah `poll_after_sec`. Ketika tidak ada catatan tugas, status adalah `unknown`, ketika proses kerja sudah tidak ada adalah `interrupted`, tidak akan menampilkan `completed` hanya karena direktori proyek masih ada. Status ditulis di `mcp-jobs/` direktori data. `cancel_job` akan menghentikan ffmpeg tugas ini dan proses anak, membersihkan file sementara, video yang selesai tetap disimpan, status ditulis sebagai `cancelled`.

MCP tidak lagi menerima parameter `api_key`. Kunci model menggunakan variabel lingkungan `AUTOCLIP_API_KEY`, atau konfigurasi yang sudah disimpan di aplikasi desktop.

## 1. Instalasi

Instalasi satu baris:

```bash
uvx autoclip-mcp
npx skills add zhouxiaoka/autoclip
```

Nama distribusi PyPI adalah `autoclip-mcp`. `uvx autoclip-mcp` akan menginstal paket ini dan menjalankan pintu masuk MCP, perintah CLI dalam paket tetap `autoclip`. Nama file wheel adalah `autoclip_mcp-<version>-py3-none-any.whl`. Di ZIP yang dirilis, gunakan `autoclip_mcp-*-py3-none-any.whl`.

Instalasi dari sumber masih dapat digunakan. Eksekusi di akar repositori yang sudah diklon:

```bash
git clone https://github.com/zhouxiaoka/autoclip.git && cd autoclip
python3 -m venv venv && source venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install --no-deps .
autoclip --version
```

Tanpa menginstal paket: `python -m backend.cli ...` (di akar repositori).

Memerlukan ffmpeg di PATH (`brew install ffmpeg`). Video tanpa subtitle memerlukan Whisper lokal: `pip install faster-whisper`,
atau di aplikasi desktop "Pengaturan → Model Default → Ubah Suara ke Teks" instal satu klik (kedua berbagi direktori model).

Periksa kesehatan terlebih dahulu:

```bash
autoclip doctor
# Direktori data ~/Library/Application Support/AutoClip · Python 3.11.9
# ✓ ffmpeg   /opt/homebrew/bin/ffmpeg
# ✓ whisper  faster-whisper terinstal
# ✓ model     ollama · qwen2.5:7b · http://localhost:11434/v1
```

---

## 2. CLI

```bash
autoclip run talk.mp4                                  # Gunakan model yang dikonfigurasi di halaman pengaturan desktop
autoclip run talk.mp4 --provider ollama                # Ollama lokal (default qwen2.5:7b, tanpa key)
autoclip run talk.mp4 --provider lmstudio --model qwen2.5-7b-instruct
# Kunci model hanya di variabel lingkungan AUTOCLIP_API_KEY (atur di shell terlebih dahulu), jangan tulis di perintah
autoclip run talk.mp4 --provider openai --base-url https://api.deepseek.com/v1 --model deepseek-chat
autoclip run talk.mp4 --srt talk.srt --category knowledge --min-score 0.6
autoclip run talk.mp4 --json                           # Untuk skrip / agent: stdout hanya satu JSON

autoclip list                                          # Proyek terbaru
autoclip show <project_id>                             # Potongan, kumpulan, jalur file
autoclip providers                                     | Penyedia dan preset lokal, menandai yang digunakan saat ini
autoclip doctor --provider ollama                      # Periksa kesehatan berdasarkan provider tertentu
autoclip mcp                                           # Jalankan sebagai server MCP (lihat di bawah)
autoclip export <project_id> --preset douyin           # Render ke 9:16 + subtitle + kartu judul
autoclip export <project_id> --clip 2 --clip 5 --preset shorts --no-title
autoclip publish <project_id> --clip 2 --platform tiktok --platform youtube --wait   # Kirim ke platform luar negeri melalui Upload-Post
autoclip publish --list-profiles                        # Profil Upload-Post yang dikonfigurasi dan platform terhubung
```

Perjanjian:
- Progres dan keterangan melalui **stderr**; **stdout** hanya berisi `project_id` (atau JSON saat `--json`), mudah untuk pipe.
- Exit code: `0` sukses · `1` pipa gagal · `2` parameter / kesalahan lingkungan.
- Kunci model disarankan menggunakan variabel lingkungan `AUTOCLIP_API_KEY`, atau konfigurasi yang sudah disimpan di aplikasi desktop. `--api-key` masih dapat dikirim sementara, akan mencetak peringatan deprecated di stderr. `autoclip publish --api-key` adalah key Upload-Post, tidak terkait dengan `AUTOCLIP_API_KEY`.
- Parameter model seperti `--provider` tidak mengubah pengaturan resmi pengguna, hanya menulis `cli-settings.json` di direktori data.
- Video default **hard link** ke direktori proyek (tidak memakan dua kali ruang), saat lintas disk otomatis menyalin; `--copy` memaksa salinan.
- `--no-db` tidak menulis SQLite (tidak akan melihat proyek ini di aplikasi desktop).
- Direktori data: default konsisten dengan aplikasi desktop (mac `~/Library/Application Support/AutoClip`, Windows `%APPDATA%\AutoClip`, Linux `~/.local/share/AutoClip`),
  `--data-dir` atau `AUTOCLIP_DATA_DIR` dapat mengganti. Log di `<direktori_data>/logs/cli.log`, `-v` juga mengirim ke terminal.
- `--min-score` menimpa ambang batas step3 (0–1, default 0.7); **potongan mulai dari 0 coba 0.5 terlebih dahulu**.

Output `--json` (ringkasan):

```json
{
  "ok": true,
  "project_id": "3f9c…",
  "name": "talk",
  "clips_dir": "…/projects/3f9c…/output/clips",
  "clips": [
    {"id": "2", "title": "Mengapa harus lokal terlebih dahulu", "start_time": "00:12:03,000", "end_time": "00:14:40,000",
     "score": 0.91, "score_100": 91, "reason": "…", "file": "…/2_Mengapa harus lokal terlebih dahulu.mp4"}
  ],
  "collections": [{"id": "1", "title": "Filsafat Produk", "clip_ids": ["2", "5"], "file": "…/Filsafat Produk.mp4"}],
  "counts": {"clips": 6, "collections": 2},
  "elapsed_sec": 412.3,
  "llm": {"provider": "ollama", "model": "qwen2.5:7b", "base_url": "http://localhost:11434/v1"}
}
```

---

## 3. Server MCP

Transmisi stdio, membutuhkan SDK Python `mcp` (`requirements.txt` sudah terkunci; kompatibel dengan 1.x `FastMCP` dan 2.x `MCPServer`).

Jalankan dengan `uvx` (direkomendasikan): `uvx autoclip-mcp` tanpa parameter langsung menjalankan server MCP stdio, tidak memerlukan parameter lain, biasanya ditulis di konfigurasi klien, dimulai oleh klien. Eksekusi pertama akan mengunduh dependensi, mungkin butuh beberapa puluh detik. Kunci model menggunakan variabel lingkungan `AUTOCLIP_API_KEY` untuk dikirim ke server, jangan tulis di args.

**Claude Code**:

```bash
claude mcp add-json autoclip '{"command":"uvx","args":["autoclip-mcp"],"env":{"AUTOCLIP_API_KEY":"${AUTOCLIP_API_KEY}"}}'
```

Single quote membuat `${AUTOCLIP_API_KEY}` ditulis secara literal di konfigurasi, Claude Code mengekspansi dari variabel lingkungan saat memulai server, tidak ada key dalam teks polos di file konfigurasi dan shell history. Jangan gunakan `--env AUTOCLIP_API_KEY=$AUTOCLIP_API_KEY`: shell akan mengekspansi terlebih dahulu, menulis key dalam teks polos ke `~/.claude.json`. Juga dapat tidak mengatur variabel ini, langsung isi kunci model di pengaturan aplikasi desktop.

**Cursor** (`~/.cursor/mcp.json`, atau `.cursor/mcp.json` di proyek):

```json
{
  "mcpServers": {
    "autoclip": {
      "command": "uvx",
      "args": ["autoclip-mcp"],
      "env": { "AUTOCLIP_API_KEY": "${env:AUTOCLIP_API_KEY}" }
    }
  }
}
```

**Codex** (`~/.codex/config.toml`):

```toml
[mcp_servers.autoclip]
command = "uvx"
args = ["autoclip-mcp"]
env_vars = ["AUTOCLIP_API_KEY"]   # Teruskan dari lingkungan saat ini, jangan tulis key dalam teks polos di file konfigurasi
startup_timeout_sec = 120         # Default 10 detik, unduhan dependensi uvx pertama tidak cukup
tool_timeout_sec = 3600           # Default 60 detik; clip_video butuh beberapa menit, atau gunakan start_clip_job + get_job_status
```

Kunci model juga dapat diisi di pengaturan aplikasi desktop; ketika konfigurasi model sudah disimpan di aplikasi desktop, `AUTOCLIP_API_KEY` tidak perlu dikirim.

Saat instalasi dari sumber:

**Cursor** (`~/.cursor/mcp.json`) atau **Claude Desktop** (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "autoclip": { "command": "/path/to/autoclip/venv/bin/autoclip", "args": ["mcp"] }
  }
}
```

**Claude Code**:

```bash
claude mcp add autoclip -- /path/to/autoclip/venv/bin/autoclip mcp
```

Saat paket tidak terinstal, ganti `command` dengan `/path/to/autoclip/venv/bin/python`, `args` menjadi `["-m", "backend.mcp_server"]`,
dan tambahkan `"env": {"PYTHONPATH": "/path/to/autoclip"}`.

**OpenCode** (`~/.config/opencode/opencode.json`, atau `opencode.json` di proyek; `.jsonc` dengan komentar juga didukung):

```json
{
  "mcp": {
    "autoclip": { "type": "local", "command": ["/path/to/autoclip/venv/bin/autoclip", "mcp"], "enabled": true }
  }
}
```

Juga dapat biarkan AutoClip menulis sendiri: `autoclip mcp install opencode` (`--scope project --dir .` menulis konfigurasi proyek, `--print` hanya mencetak fragmen,
`--force` membuat backup sebelum menimpa saat konfigurasi yang ada memiliki komentar). Instal ulang akan mempertahankan field kustom seperti `environment` / `timeout` di entri nama yang sama; saat `opencode.jsonc` ada, lebih utamakan menulisnya, konflik dua konfigurasi akan ditolak sebelum penulisan. Setelah terhubung, berikan jalur video di opencode untuk menghasilkan video, lihat `docs/OPENCODE.md` untuk detail.

Alat:

| Alat | Keterangan |
|---|---|
| `clip_video(video_path, srt_path?, name?, category?, min_score?, provider?, model?, base_url?, api_key?)` | Menghasilkan video sinkron, memajukan progres melalui notifikasi progress MCP; mengembalikan potongan / kumpulan / jalur file |
| `start_clip_job(seperti di atas)` | Menghasilkan video latar belakang, segera mengembalikan `project_id` (gunakan saat klien memiliki timeout untuk panggilan tunggal) |
| `get_job_status(project_id)` | `status` antri / berjalan / selesai / gagal, `percent` / `stage` / `message`, hasil `result` setelah selesai |
| `get_project(project_id)` | Baca proyek yang sudah diproses (termasuk yang dibuat desktop) |
| `list_projects(limit=20)` | Proyek terbaru |
| `list_providers()` | Provider cloud + preset lokal + konfigurasi saat ini |
| `check_environment(provider?, …)` | Periksa kesehatan ffmpeg / Whisper / koneksi model |
| `export_clip(project_id, clip_id, preset?, subtitles?, title_card?)` | Render video yang dapat diterbitkan (douyin / xiaohongshu / shorts / bilibili / original) |
| `publish_clip(project_id, clip_id, platforms, user?, preset?, title?, description?, scheduled_date?, extra?)` | Kirim ke TikTok / Instagram / YouTube Shorts / X / LinkedIn dll. melalui Upload-Post; mengembalikan `request_id` |
| `get_publish_status(request_id)` / `list_publish_profiles()` | Hasil publikasi tiap platform / profile tersedia. Konfigurasi dan penggunaan lihat `docs/PUBLISH_UPLOAD_POST.md` |

Poin implementasi:
- Pipa memiliki `print()` tersebar, akan mencemari saluran protokol stdout; server saat memulai mengarahkan `sys.stdout` ke stderr, stdout yang sebenarnya hanya diserahkan ke lapisan transmisi MCP.
- Konfigurasi LLM global adalah proses-level, tugas menggunakan `threading.Lock` seri; `start_clip_job` yang dikirim berturut-turut akan antri.
- Status tugas di memori; setelah server restart, `get_job_status` akan kembali membaca hasil proyek dari disk.

**Agent skill**: `skills/autoclip/SKILL.md` mengajarkan agent kapan menggunakan alat mana, bagaimana memilih parameter, bagaimana menyajikan hasil, dan apa yang harus dilakukan jika potongan adalah 0.
Salin ke `~/.cursor/skills/autoclip/`, `~/.claude/skills/autoclip/`, atau `~/.config/opencode/skills/autoclip/` agar aktif.

Juga dapat dipasang sebagai plugin, sehingga skill dan server MCP akan terdaftar bersama: [Marketplace Manifest](../.agents/plugins/marketplace.json) di akar repositori mencakup `autoclip` dan `template-cloner` skill, serta [`.mcp.json`](../.mcp.json) server stdio yang dimulai dengan `uvx autoclip-mcp`. `AUTOCLIP_API_KEY` hanya diteruskan dari variabel lingkungan, tidak ditulis ke file; ketika kunci model sudah disimpan di aplikasi desktop atau menggunakan pemisahan video tanpa key nol, dapat tidak diatur. Codex: `codex plugin marketplace add zhouxiaoka/autoclip`, kemudian jalankan `codex plugin add autoclip@autoclip`. `uvx` pertama mungkin melebihi default 10 detik, `startup_timeout_sec` di manifest adalah 120. Claude Code: `/plugin marketplace add zhouxiaoka/autoclip`, lalu instal plugin `autoclip`.

### MCPB (Smithery Local stdio)

MCPB (MCP Bundle) adalah ZIP dengan `manifest.json`, ekstensi `.mcpb`. `io.github.zhouxiaoka/autoclip-mcp` di Official MCP Registry masih menggunakan PyPI dan `uvx autoclip-mcp`. Daftar local stdio Smithery memerlukan unggahan `.mcpb` terpisah.

`mcpb/` adalah pembungkus tipis, tidak memasukkan `backend/` ke dalam paket. `mcpb/pyproject.toml` bergantung pada `autoclip-mcp` yang dirilis (versi saat ini pin konsisten dengan `pyproject.toml` akar repositori), `mcpb/src/server.py` hanya menerjemahkan ke `backend.mcp_server:main`. Host menginstal paket PyPI ini melalui UV. Server setelah instalasi memerlukan `uv`, `ffmpeg`, `ffprobe` di PATH. Python 3.10+ disediakan oleh UV.

Kunci model opsional di manifest `user_config.api_key`, tipe string sensitif, tidak wajib, dipetakan ke variabel lingkungan `AUTOCLIP_API_KEY`. Kosongkan ketika kunci sudah disimpan di aplikasi desktop. Kosong atau `${user_config...}` yang belum diganti akan hilang di pintu masuk, tidak akan menimpa pengaturan desktop.

`server.type` di manifest ditulis sebagai `python`, karena CLI Smithery saat ini tidak mengenali tipe `uv` 0.4 MCPB, saat rilis akan melaporkan `Could not determine bundle runtime from manifest`. Perintah start tetap `uv run --directory <direktori paket> src/server.py`, dependensi diinstal dari PyPI. Manifest tidak menulis `tools`: Smithery akan memperlakukan entri alat yang hanya memiliki nama dan keterangan di MCPB sebagai daftar alat lengkap, sedangkan entri itu tidak memiliki `inputSchema`, rilis akan ditolak. Alat mengacu pada yang terdaftar saat server runtime.

Paket di akar repositori (memerlukan `npx` bawaan Node.js; artifact di `dist/`, diabaikan git, tidak dikommit):

```bash
python scripts/pack_mcpb.py
```

Hanya verifikasi, tidak paket:

```bash
python scripts/pack_mcpb.py --validate-only
```

CLI ekuivalen:

```bash
npx --yes @anthropic-ai/mcpb@2.1.2 validate mcpb
npx --yes @anthropic-ai/mcpb@2.1.2 pack mcpb dist/autoclip-mcp.mcpb
```

Rilis ke Smithery memerlukan login pemilik. Skrip repositori tidak menjalankan langkah ini, juga tidak menyimpan key API. `-n` menggunakan namespace/server aktual di Smithery; ketika nama sama dengan Official MCP Registry, gunakan:

```bash
smithery mcp publish ./dist/autoclip-mcp.mcpb -n io.github.zhouxiaoka/autoclip-mcp
```

Jika Smithery menerima `server.type: uv` di masa depan, cukup ganti tipe di manifest, perintah start dan dependensi PyPI tidak perlu diubah. Jangan naikkan versi PyPI karena ini.

---

## 4. Preset Model Lokal (Ollama / LM Studio)

Inti adalah antarmuka kompatibel OpenAI + `base_url`, preset hanya mengisi alamat dan model default, membuat key opsional:

| Preset | Alamat | Model Default | Keterangan |
|---|---|---|---|
| `ollama` | `http://localhost:11434/v1` | `qwen2.5:7b` | `ollama pull qwen2.5:7b`; efek analisis subtitle Mandarin stabil |
| `lmstudio` | `http://localhost:1234/v1` | (mengacu pada yang terdaftar server) | Muat model di LM Studio dan mulai Local Server |

**Halaman Pengaturan**: dropdown penyedia model menambahkan "Ollama (Lokal)" "LM Studio (Lokal)"; setelah dipilih menampilkan alamat layanan (port dapat diubah / mesin LAN),
mengambil `/v1/models` secara otomatis menampilkan model pilihan, menyembunyikan API Key. Saat beralih kembali ke provider cloud, nama model otomatis kembali ke default provider tersebut.

**Backend**: `settings.json` menyimpan `llm_provider` sebagai `ollama` / `lmstudio`, `LLMManager._apply_local_preset` menguraikan saat memuat menjadi
`openai` + `base_url`, key API menggunakan placeholder `EMPTY` (tidak akan mengirim key OpenAI pengguna ke layanan lokal).
`get_current_provider_info()` mengembalikan `provider` (nama preset) untuk tampilan dan `backend_provider` (`openai`).

Docker / CLI variabel lingkungan juga dapat digunakan: `LLM_PROVIDER=ollama LLM_MODEL=qwen2.5:7b` (akses host di container menggunakan
`OPENAI_BASE_URL=http://host.docker.internal:11434/v1`).

**Masalah proxy**: Saat menjalankan Clash atau proxy sistem lain di macOS, `httpx` akan mengirim permintaan `localhost` ke proxy, menampilkan sebagai 502 / timeout.
`llm_providers.is_local_url()` mengenali loopback / internal / `*.local` / `host.docker.internal`,
membuat `httpx.Client` dengan `trust_env=False` untuk alamat tersebut, pengguna tidak perlu mengubah aturan proxy.

API terkait (mode desktop):
- `GET /api/v1/settings/local-presets` — Daftar preset
- `GET /api/v1/settings/compatible-models?base_url=…` — Daftar model layanan kompatibel
- `POST /api/v1/settings/test-api` — `provider` menerima `ollama` / `lmstudio`

---

## 5. Pengujian

```bash
cd backend && python -m pytest tests/test_local_presets.py tests/test_cli.py -q
```

- `test_local_presets.py`: Penguraian preset, pemulihan LLMManager, `test-api` menerima preset, proxy bypass alamat lokal, `is_local_url`
- `test_cli.py`: Penguraian parameter, subproses `--help`, persiapan direktori proyek dan pendaftaran SQLite (mesin terisolasi), ringkasan hasil dan normalisasi skor, pemantauan progress, registrasi alat MCP
- `test_upload_post_publisher.py`: Prioritas konfigurasi Upload-Post, formulir multipart, pemetaan kesalahan, normalisasi status, registrasi CLI / MCP / API (tanpa jaringan)

Jalankan sekali sebenarnya (memerlukan Ollama atau key cloud):

```bash
autoclip run /path/to/talk.mp4 --provider ollama --min-score 0.5 --json
```
