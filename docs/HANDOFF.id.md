# AutoClip — Status / Progres / Rencana Proyek

> Pembaruan: 2026-11-23. **1.5.9 telah dirilis resmi sebagai latest** (tag `v1.5.9` → `b72ee39f`, telah disinkronkan kembali ke `main @ 39c856b0` melalui [PR #659](https://github.com/zhouxiaoka/autoclip/pull/659); build resmi Run `45082453303`, Internal Acceptance `45048413475`, Release Acceptance `45087458159`, Promote `45087497249`). Paket akhir kedua platform menyelesaikan 19/20 item pengujian nyata yang lulus (macOS arm64 10/10, Windows x64 9/10), hanya `link_import` di data center cloud Windows dan jendela observasi Pre-release 24 jam yang dikecualikan dengan `owner_waiver` yang ditandatangani penanggung jawab dan dipantau ke depan; catatan desensitasi ada di `docs/releases/v1.5.9/acceptance.json`. `releases/latest/download/latest.json` publik telah diverifikasi mengembalikan `1.5.9`. Pinned post #96 telah diperbarui sinkron, #636 / #591 ditutup (#580 sudah ditutup), #655 / #622 / #619 / #599 / #481 telah dibalas mengundang pengguna untuk upgrade dan verifikasi.
> Pembaruan: 2026-10-06. **1.5.5 telah dirilis resmi sebagai latest** (tag `v1.5.5` → `e9aba52e`), mencakup semua perbaikan 1.5.1–1.5.4. Penanggung jawab mengkecualikan penerimaan installer dan masa observasi yang belum selesai; jika bermasalah, perbaiki ke depan; ruang lingkup pengecualian dan sinyal yang perlu dipantau setelah rilis ada di [catatan rilis 1.5.5](docs/RELEASE_1_5_5.md). 1.5.1–1.5.3 tetap Pre-release, tag `v1.5.4` tidak menghasilkan Release. Perlu ditindaklanjuti: #247, #249 (gagal Whisper), #266 (penyimpanan Gemini key) telah diminta pengguna untuk mereproduksi di 1.5.5.
> Berikut ini status per 2026-10-01: **1.5.0 telah digabung ke main melalui [PR #250](https://github.com/zhouxiaoka/autoclip/pull/250) dan dirilis resmi sebagai latest**; tag tetap `v1.5.0` menunjuk ke `e940f5ae`. Desktop dan CLI/MCP dibangun dari tag yang sama, aset akhir lihat [Release 1.5.0](https://github.com/zhouxiaoka/autoclip/releases/tag/v1.5.0), manifest update dalam aplikasi telah dikonfirmasi mengembalikan 1.5.0. Ketiadaan penerimaan antarmuka manual Windows dan masa observasi yang belum selesai telah dinyatakan jelas di Release, situs resmi diperbarui oleh penanggung jawab.
> **Penerimaan dan tes CLI / MCP rekan kerja lihat [RELEASE_1_5.md](docs/RELEASE_1_5.md)**: pemilihan rasio vertikal, saklar kredit akhir, perbaikan subtitle, hasil video headless lengkap, serta dua P1 (model orang tidak ikut paket / antrean video panjang) semuanya telah diperbaiki dan diuji ulang. wheel kandidat lama tidak memuat perbaikan video panjang terakhir; rekan kerja harus menggunakan aset tag resmi sebagai acuan, paket kandidat versi yang sama wajib diinstal ulang.
> **Yang mengambil alih 1.5.0 baca dahulu [dokumen serah terima 1.5.0](docs/HANDOFF_1_5_FAST_OUTPUT.md)**: kondisi saat ini, keputusan penanggung jawab, proses iterasi, peta kode, jebakan, dan tugas yang tersisa semuanya ada di sana, dipelihara seiring progres.
> Konten tanggal 2026-09-28 dan lebih awal di bawah ini adalah snapshot sejarah.

## Cakupan Serah Terima dan Verifikasi Saat Ini

- **2026-09-30 Penataan operasional repositori**: memeriksa referensi aktual file-file lama di direktori akar, mempertahankan dua pintu masuk peluncuran Docker, menggabungkan skrip manajemen yang duplikat, menghapus dependensi RC Tauri tanpa referensi dan utilitas pembunuh proses global Whisper lama; batas antara pintu masuk yang berlaku dan dokumen sejarah lihat [penjelasan direktori repositori](docs/REPOSITORY_LAYOUT.md).
- **2026-09-30 Tambahan SenseVoice lokal (PR #244, telah dirilis bersama 1.5.0)**: setelah pemelihara meminta integrasi #67, halaman pengaturan menambahkan persiapan dan pemilihan SenseVoiceSmall berdasarkan kebutuhan; setelah disimpan, dirutekan melalui pintu masuk transkripsi yang sudah ada, menjalankan FunASR pada proses CPU terpisah, tidak mengunggah audio, tidak mengubah nilai default Whisper. Penerimaan offline nyata wawancara 45 detik Python 3.13 di tiga sistem lulus, semuanya menghasilkan 21 subtitle, 157 timestamp kata, terpanjang sekitar 3,36 detik; installer Windows belum melakukan penerimaan perangkat nyata untuk kemampuan baru ini. Komponen dan model Windows yang diinstal sekitar 5,8 GB, disarankan menyiapkan cadangan 8 GB sebelumnya. Detail lihat [konfigurasi dan batasan](docs/AI_MODEL_CONFIGURATION.md). Teks di bawah "#67 masih diteliti, tunggu dahulu protokol umum" adalah penjadwalan sejarah; kerangka kerja plugin umum tetap pekerjaan mendatang, kemampuan transkripsi lokal konkret kali ini sudah diimplementasikan.

- 1.4 telah memuat Studio impor terpadu → rekomendasi/konfirmasi → produksi → edit → ekspor; analisis subtitle sebagai default, pemanggilan visual harus mematuhi pilihan dan batas konfirmasi pengguna. Tanpa konfirmasi tidak memulai produksi resmi.
- Impor macOS native hingga tersimpan, upgrade/rollback versi lama yang terkendali sudah berbukti, lihat [penerimaan RC](docs/RC_ACCEPTANCE_1_4.md) dan [catatan rilis](docs/RELEASE_1_4.md). Catatan-catatan ini tidak sama dengan penerimaan migrasi database Mac baru yang lain atau database pengguna nyata.
- Build Windows sudah ada catatannya, instalasi/impor/penyimpanan di perangkat nyata masih menunggu penerimaan. Persepsi lengkap multi-permainan, batasan event, dan diferensiasi promosi juga masih menunggu penerimaan; tidak menjanjikan hasil iklan berbayar.
- Pintu masuk pengembangan mencakup desktop, Docker, skrip, dan CLI/MCP. Konfigurasi model/saklar privasi, kompatibilitas proyek lama, dan kemampuan rilis resmi tetap dipertahankan.

## Perbaikan Umpan Balik dan Review Putaran Ini (Belum Dirilis)

Cabang: `codex/recent-feedback-fixes`; commit perbaikan umpan balik putaran sebelumnya `485ad01a`, commit catatan review `511d7b68`.

- Timeline mendukung format timestamp yang umum dan menolak interval terbalik/di luar batas; fragmen pendek yang bersebelahan dicoba digabungkan terlebih dahulu, lalu difilter menurut pembatasan durasi yang ada.
- **Review P1 sudah diperbaiki**: hanya meringkas blok timeline yang berhasil diverifikasi kali ini, file hasil lama tidak lagi menyamar sebagai keberhasilan kali ini; koreksi subtitle hanya menggunakan blok subtitle yang terlibat dalam outline kali ini.
- **Review P2 sudah diperbaiki**: cache asli dan respons model baru berbagi jalur parsing yang sama. Cache sah dipulihkan sebagai kandidat; cache tidak valid dilewati secara eksplisit, tidak memicu permintaan berbayar secara otomatis.
- **Review P2 sudah diperbaiki**: penandaan cadangan status impor cerdas dan pengiriman tugas berbagi lock yang sama; kegagalan pengiriman memulihkan skema/draf/video jadi yang sudah ada, kegagalan pertama menulis status yang dapat dicoba ulang. Kegagalan pengiriman skema yang dimodifikasi juga memulihkan preferensi database, menghindari inkonsistensi antara JSON dan database.
- Ditambahkan cakupan regresi untuk percobaan ulang setelah gagal, sisa blok lama, cache valid/tidak valid, tautan berbagi YouTube Studio saat ini; pesan kesalahan baru menyediakan terjemahan delapan bahasa. Jumlah verifikasi akhir lihat pelengkap penerimaan perbaikan di [catatan review proyek](docs/PROJECT_REVIEW_2026-09-27.md).

## Penjelasan dan Arah Penyesuaian Pintu Masuk YouTube

Halaman depan saat ini memakai `CreativeImport` → `/studio/import` → `jobs.inspect_project`. `BilibiliDownload` lama sudah tidak lagi dirujuk komponen lain; perbaikan regex URL putaran lalu hanya memengaruhi kode yang dipertahankan ini, tidak berdampak langsung pada halaman 1.4 saat ini.

Pintu masuk Studio sudah mampu menerima watch, youtu.be, Shorts, live, mobile, HTTPS dengan urutan parameter kueri yang berbeda, dan menampilkan error yang dikembalikan API. Yang dilengkapi putaran ini adalah regresi API pintu masuk saat ini, tidak menambahkan regex lama lagi; tes menggunakan materi lokal sebagai pengganti unduhan, sehingga tidak dapat dijadikan dasar untuk mengklaim semua unduhan jaringan YouTube berhasil.

Ke depannya harus berpusat pada Studio untuk melengkapi penerimaan rantai nyata "subtitle situs web → analisis subtitle → produksi video", dan mengevaluasi pemanfaatan kembali pemrosesan subtitle downloader lama. Kegagalan login/Cookies, region, jaringan, dan hulu yt-dlp didiagnosis terpisah. UI lama yang tidak terjangkau dapat dibersihkan terpusat setelah dependensi diverifikasi, tetapi jangan menghapus pintu masuk backend yang masih mungkin dipanggil API/eksternal hanya karena tidak dirujuk.

## 1.4 Instrumentasi dan Pemantauan Anomali

Putaran ini telah mengimplementasikan event Studio impor/rekomendasi/coba ulang/produksi multi-target/penulisan ulang edit/konfigurasi visual/ekspor/penyimpanan native dan penerbitan sosial, ditambah keberhasilan parsial kali ini dan durasi eksekusi; anomali yang sudah ditangkap backend dilengkapi pelaporan Sentry aman, label kategori fase/kesalahan tetap dapat melewati daftar putih desensitasi. Data pengguna lama dan saklar privasi dipertahankan.

Dasbor [PostHog Studio](https://us.posthog.com/project/450605/dashboard/2140564) versi baru telah dibangun, produksi dan validation dipisahkan; aplikasi terisolasi nyata telah memverifikasi kedua platform menerima event baru. Kesalahan penerimaan Sentry adalah PYTHON-FASTAPI-17, konfigurasi model yang kurang dilaporkan sebagai PYTHON-FASTAPI-19 / warning setelah diperbaiki; dua view online anomali teknis dan peringatan konfigurasi telah disimpan. Kode masih di cabang perbaikan, belum dirilis; tidak berarti semua paket instalasi resmi telah diterima. Kontrak event, kueri, tes, dan penerimaan penuh yang tersisa lihat [catatan implementasi monitoring Studio](docs/analytics/STUDIO_MONITORING.md), celah awal lihat [catatan review](docs/TELEMETRY_AUDIT_1_4.md).

## Perbaikan Reset Koneksi Windows (Menunggu Rilis)

Untuk Sentry `PYTHON-FASTAPI-3`, telah direproduksi kasus CPython Proactor yang melompati penutupan dan pelepasan server ketika socket.shutdown menemui reset. Ditambahkan patch kompatibilitas pembersihan hanya untuk CPython 3.13 desktop Windows; pelaporan protokol/anomali lain dan dukungan proses anak asinkron dipertahankan. Backend lokal 631 item lulus, CI Windows 13 item lulus (termasuk TCP RST/proses anak nyata); commit perbaikan `c6979acf`. Paket instalasi native masih menunggu smoke test, detail penerimaan dan pemeriksaan pra-rilis lihat [catatan perbaikan](docs/WINDOWS_CONNECTION_RESET_FIX.md). Sembilan ribu lebih adalah kumulatif lintas versi, tidak boleh dianggap sebagai kegagalan atau jumlah pengguna 1.4.0.

## Umpan Balik Baru 28 September (Menunggu Rilis)

Untuk #224, telah memperbaiki sampul JPEG tidak valid, thumbnail yang terlewat impor Studio lokal, ffprobe tanpa timeout, serta sisa proses anak backend Windows; editor menambahkan pratinjau kompatibilitas yang dibuat secara proaktif oleh pengguna, mempertahankan video asli. #225 adalah prasyarat konfigurasi Whisper belum terinstal di 1.3.3, regresi diagnostik yang ada lulus. Backend lokal 639 item, frontend 136 item lulus; Windows 13 item IOCP + 2 item tes pohon proses dan kompilasi desktop lulus, paket instalasi native masih menunggu smoke test. Perbaikan ditambahkan ke PR #221; bukti verifikasi, catatan upgrade versi lama, dan lingkungan pengguna yang belum berhasil direproduksi lihat [penelusuran umpan balik terbaru](docs/FEEDBACK_TRIAGE_2026-09-28.md).

## Langkah Berikutnya

1. Tinjau dan gabungkan perbaikan putaran ini, verifikasi paket instalasi mengikuti alur rilis normal, jangan menganggap tes cabang lulus berarti sudah dirilis.
2. Selesaikan penerimaan unduhan subtitle online Studio, regresi perangkat nyata Windows, dan lebih banyak evaluasi kualitas materi nyata.
3. Secara bertahap merapatkan aturan kesalahan runtime penting Ruff; CI saat ini masih mengizinkan kegagalan lint backend.

## Snapshot Sejarah (per 2026-09-23 / v1.3.3)

Versi rilis, pintu masuk, dan tugas yang tersisa di bawah ini hanya mencatat kondisi saat itu; jika ada konflik, kondisi saat ini di atas yang berlaku.

---

## I. Arsitektur dan Bentuk Serah Terima

| Lapisan | Teknologi | Direktori |
|----|------|------|
| Backend | FastAPI + Celery (mode desktop memakai thread lokal) + SQLite | `backend/` |
| Frontend | React + TypeScript + Ant Design + Vite | `frontend/` |
| Cangkang desktop | Tauri 2 + Rust | `src-tauri/` |
| LLM | OpenAI dan antarmuka kompatibel OpenAI (base_url kustom) / Gemini / Qwen (dashscope) / DeepSeek / Doubao Seed / Kimi / GLM / Grok / preset lokal Ollama, LM Studio | `backend/core/llm_providers.py`, `llm_manager.py`, `local_presets.py` |
| CLI / MCP | perintah `autoclip` + MCP server (stdio), menjalankan pipeline langsung tanpa FastAPI / Celery | `backend/cli.py`, `mcp_server.py`, `services/local_runner.py` |

Empat bentuk serah terima: **klien desktop** (paket saat ini adalah DMG macOS arm64 v1.3.3 dan installer Windows x64; paket Windows sudah ada sejak v1.2.1, hasil video lengkap di mesin bersih belum tercatat), **deploy Docker** (jalur yang disarankan README),
**peluncuran skrip lokal** (`start_autoclip.sh`), **CLI / MCP** (`pip install -e .`, untuk developer dan agent, `docs/CLI_AND_MCP.md`).

---

## II. Kondisi Saat Ini

### Sudah Selesai
- **v1.3.3 (2026-09-23)**: hotfix stabilitas. Setelah upgrade, status proyek lama tidak lagi membuat halaman daftar tidak dapat dibuka sama sekali; progres pemrosesan berhenti polling setelah status akhir dan 4xx/5xx; pintu masuk impor tidak crash saat daftar kategori tidak ada; mesin non-Mac dapat menginstal Whisper; kegagalan transkripsi lokal menghasilkan pesan error yang dapat dibaca; unduhan model di desktop tidak lagi terputus oleh progress bar yang menulis ke konsol.
- **v1.3.2 (2026-09-22)**: penerbitan ke Bilibili dan platform luar negeri dari halaman yang sama, sampul otomatis (jika gagal, potong frame, tidak menghalangi pengiriman), Cookie Bilibili di pengaturan dimajukan lebih awal, notifikasi update dalam aplikasi, daftar model dapat diambil. Skrip Upload-Post / uji kirim Bilibili nyata sudah masuk repositori; mesin ini belum punya kunci, jadi belum pernah menjalankan pengiriman sungguhan.
- **v1.3.1 (2026-09-21)**: antarmuka dan situs resmi delapan bahasa, README delapan bahasa, statistik anonim v2, pelaporan crash, pemeriksaan update dalam aplikasi. v1.3.0 dan lebih awal harus menginstal versi ini secara manual lebih dahulu. Penerimaan build produksi lihat `docs/UPDATES_AND_SENTRY.md`: satu anomali frontend bisa masuk Sentry, dan isi pesannya dihapus. Catatan ini tidak menggantikan perangkat nyata Windows dan hasil video nyata. Penerimaan online metrik baru PostHog juga belum diterima secara terpisah (`docs/ANALYTICS_V2.md`).
- **v1.3.0 (2026-09-20)**: CLI / MCP, preset Ollama dan LM Studio, profil durasi dan penilaian cadangan, ekspor penerbitan layar vertikal, halaman pengaturan Docker dapat disimpan, kegagalan harus mencantumkan fase secara eksplisit, Qwen situs internasional, `min_score` terhubung ke step3, skrip rilis mingguan.
- **v1.2.0 (2026-06-03)**: DMG desktop dapat digunakan end-to-end (Python portabel bawaan + ffmpeg statis + faster-whisper yang diinstal berdasarkan kebutuhan),
  `desktop-build.yml` berhasil dijalankan pada tag dan otomatis melampirkan Release; DMG v1.2.0 sudah 2000+ unduhan.
- **Instrumentasi anonim PostHog** + kebijakan privasi + saklar halaman pengaturan (`docs/ANALYTICS.md`, `docs/PRIVACY*.md`).
- **Sistem visual Calm Premium** diimplementasikan (`DESIGN.md`).
- Smoke backend Nightly (`nightly-desktop-smoke.yml`) tetap hijau.
- **Bentuk developer (2026-09-07)**:
  - `autoclip run video.mp4 --provider ollama` satu perintah menghasilkan video; subperintah `list / show / providers / doctor / mcp`; `--json` untuk skrip / agent.
    Berbagi direktori data dan SQLite dengan aplikasi desktop, proyek dari CLI langsung terlihat di halaman depan desktop.
  - MCP server (`autoclip mcp`) 7 tool: `clip_video` (sinkron + notifikasi progres), `start_clip_job` / `get_job_status`, `get_project`, `list_projects`, `list_providers`, `check_environment`;
    telah diuji nyata dengan klien stdio `mcp` 2.x. Agent skill ada di `skills/autoclip/SKILL.md`.
  - Preset model lokal Ollama / LM Studio: dapat dipilih di dropdown halaman pengaturan, otomatis mendaftar `/v1/models`, menyembunyikan key; backend `local_presets.py` mengurai preset menjadi `openai` + `base_url`.
  - Perbaikan sekalian: `httpx` untuk localhost melewati proxy sistem (Clash) menyebabkan 502 → `is_local_url()` memakai `trust_env=False` untuk alamat lokal;
    `apiConfig.notifyListeners` dihapus oleh listener sendiri saat diiterasi sehingga halaman pengaturan kadang tidak memanggil `getCurrentProvider` di layar pertama.
  - Tes unit `tests/test_local_presets.py`, `tests/test_cli.py` (total 24 item); **belum pernah menjalankan `autoclip run` end-to-end dengan video nyata** (lihat todo v1.3).
- **Kualitas hasil video + video jadi yang dapat diterbitkan (2026-09-07)**: skema `docs/QUALITY_AND_PUBLISH_PLAN.md`.
  - Profil durasi `DurationProfile` (pendek/sedang/panjang) disuntikkan ke prompt step1/2, video pendek tidak lagi dipaksa "minimal 90 detik / target 3–6 menit".
  - `refine_timeline`: penyelarasan cue subtitle, batas atas-bawah durasi, penggabungan tumpang tindih; `quality_report.json` disimpan ke disk.
  - Penilaian cadangan: jika jumlah tidak cocok, selaraskan menurut outline; jika di bawah ambang, jamin top-K (potongan #11 yang berjumlah 0).
  - Adapter desktop akhirnya meneruskan `prompt/<category>/`. `AUTOCLIP_LLM_CACHE_DIR` untuk rekam/putar ulang. `python -m backend.eval` regresi dengan konstrain (`backend/eval/cases/short-synthetic` sudah lulus).
  - Ekspor penerbitan: `publish_export.py` (blur/crop 9:16, bakar subtitle, kartu judul); API `POST .../clips/{id}/export`; `autoclip export`; MCP `export_clip`; Dialog "Ekspor" kartu potongan. Pipeline default tetap 16:9 copy.
  - **Belum pernah menjalankan pipeline lengkap sebagai perbandingan dengan video 5 menit nyata**; preset layar vertikal hanya menguji `original` re-encode dengan tes unit.
- **Perbaikan #100 (2026-09-20)**: crash halaman pengaturan mode Web Docker + tidak dapat disimpan. Kesimpulan reproduksi: crash disebabkan **Chrome "Translate this page"** yang menulis ulang DOM (node teks → `<font>`)
  sehingga React `removeChild NotFoundError`, tidak terkait Gemini; tangkapan layar pengguna dengan UI seluruhnya berbahasa Inggris adalah buktinya. Perbaikan: `utils/domTranslationGuard.ts` menjaga
  `removeChild` / `insertBefore` sebelum mount (saran facebook/react#11538), `ErrorBoundary` mengenali kondisi ini dan menampilkan pesan dua bahasa Cina-Inggris serta dibuat ulang sesuai `DESIGN.md` (menghilangkan gradien ungu).
  Lapisan kedua: baca-tulis `/settings`, `/test-api`, `/current-provider`, `/compatible-models`, dan lainnya dihapus `check_desktop_mode()`, halaman pengaturan mode Docker / skrip dapat disimpan
  (settings.json disimpan ke `./data`, api / worker hot-reload berdasarkan mtime; layar pertama mencerminkan `.env` apa adanya). Endpoint khusus desktop (migrasi direktori data / pemulihan cadangan / impor-ekspor / sinkronisasi konfigurasi) masih diblokir.
  Tes unit `tests/test_settings_web_mode.py` (6 item); perbandingan Playwright: build tanpa penjaga crash di langkah ke-4 setelah diterjemahkan, build dengan penjaga lulus alur lengkap.

### v1.2.1 (2026-09-06 penandaan tag)
Akar masalah: jalur `docker compose` yang disarankan README tidak pernah satu pun berhasil menjalankan pemrosesan lengkap sejak 2025-09
(issue #88 memberikan 7 masalah yang dapat direproduksi, semuanya diverifikasi benar), ini adalah sumber banyak "tidak bisa dipakai" di area issue. Perbaikan #89:
1. `.dockerignore` meloloskan `docker-entrypoint.sh` / `docker-dev-entrypoint.sh` (sebelumnya image tidak dapat dibangun)
2. Ditambahkan `.gitattributes`, skrip shell dipaksa LF (setelah clone di Windows, container tidak dapat dinyalakan)
3. Dibersihkan hardcode `/Users/zhoukk` di `youtube.py` / `fix_project_thumbnails.py` / `SettingsPage.tsx`
4. Image dasar Docker 3.9 → 3.11 (persyaratan yt-dlp)
5. Bahasa subtitle default `zh-Hans,zh,en`, dapat ditimpa `AUTOCLIP_YT_SUBTITLE_LANGS` (menghindari 429)
6. `task_submission_utils` menghapus diagnostik Redis hardcode localhost (di Docker, pengiriman proyek langsung gagal)
7. worker compose / dev compose / `start_autoclip.sh` diselaraskan `-Q celery,processing,video,notification,upload`
   (sebelumnya di Docker, tugas tidak pernah ada yang mengonsumsinya)
8. Serialisasi JSON input list `_build_full_input` (#53)
9. CI menambahkan job `docker-smoke` untuk menjaga jalur-jalur di atas; nomor versi diselaraskan ke 1.2.1; dihapus kode mati `youtube_improved.py`

Lalu digabung:
- **#90** Membersihkan 6 error tipe `NodeJS.Timeout`, `npm run typecheck` memblokir di CI
- **#91** PR eksternal #85 (log utf-8), #84 (alias Gemini `-latest`), #83 (lima perbaikan youtube.py) digabung via cherry-pick (menjaga kredit penulis asli; PR asli perlu ditutup manual)
- **#94** Semua dependensi langsung `requirements.txt` dikunci
- **#92** `base_url` kompatibel OpenAI (#72 #57, menggantikan #78). **Ketemu dan diperbaiki sekalian: provider yang dipilih di halaman pengaturan tidak pernah dipersistensi, pipeline selalu memakai dashscope**;
  LLMManager kini hot-reload berdasarkan mtime settings.json, dan mendukung variabel lingkungan Docker (`LLM_PROVIDER` / `OPENAI_BASE_URL` / `API_*_API_KEY`)
- **#93** Skrip pengemasan Windows x64 + workflow. Centang Windows saja pada `workflow_dispatch` langsung lulus di `windows-latest`:
  installer 145 MB, keseluruhan ~22 menit (kompilasi dingin `cargo install tauri-cli` 8 menit + pengemasan 13 menit; rust-cache kosong untuk pertama kali, setelahnya akan lebih cepat).
  **Belum diuji di perangkat nyata** (lihat todo di bawah)

### Belum Selesai (ROADMAP Fase 0)
| Item | Status |
|---|---|
| Apple Developer ID signing + notarization | Belum dilakukan. Paket update v1.3.1 punya minisign `.sig`, installer masih ad-hoc, macOS pertama kali harus klik kanan untuk membuka |
| Paket multi-platform (Windows / Intel mac / Linux) | Windows x64 sudah dirilis bersama v1.3.1, hasil video di mesin bersih belum tercatat; Intel mac / Linux belum dilakukan |
| Pelaporan crash Sentry | Sudah diintegrasikan. Build produksi v1.3.1 telah menerima satu anomali frontend; pengumpulan data dari perangkat installer belum dilakukan |
| Auto-update Tauri updater | Mulai v1.3.1 dapat memeriksa update di pengaturan. v1.3.0 dan lebih awal harus diinstal manual lebih dahulu |
| Versi terkunci dependensi / cache build | Dependensi langsung sudah dikunci (#94); unduhan PBS + ffmpeg punya actions/cache, Rust punya rust-cache |
| `ruff` di CI masih `continue-on-error` | typecheck sudah memblokir (#90); ~130 item ruff yang ada kebanyakan aturan gaya, perlu merapatkan kumpulan aturan dahulu sebelum memblokir |

---

## III. Snapshot Todo GitHub (2026-09-06)

### PR Eksternal (2026-09-06 semuanya sudah ditangani, saat ini 0 open)
Prinsip: **PR eksternal ditangani dengan hati-hati, jika bisa tidak digabung jangan digabung**; perubahan yang diadopsi masuk ke PR sendiri via cherry-pick dengan menjaga kredit.

| PR | Penanganan |
|----|------|
| #85 #84 #83 | Sudah di-cherry-pick ke #91 dan dirilis bersama v1.2.1, PR asli ditutup dengan komentar |
| #78 Provider Atlas Cloud | Digantikan `base_url` kustom #92, ditutup dengan komentar |
| #79 Star chart README | Ditutup: `api.star-history.com` resmi teruji normal, PR ini mengganti sumber gambar ke domain pihak ketiga yang tidak dikenal |
| #76 Lencana TakoAPI | Ditutup |
| #86 Launcher pengembangan Windows `.vbs` | Ditutup: installer Windows sudah disediakan bersama v1.2.1 |
| #82 1080p60 + UI seluruhnya Inggris + skrip migrasi (49 file) | Ditutup: tidak dapat direview, dan seluruhnya berbahasa Inggris tidak sesuai arah produk; PR kecil 1080p60 tetap dipersilakan diajukan terpisah |
| #75 Penilaian TwelveLabs Pegasus | Ditutup: sebelum antarmuka backend penilaian Step 3 yang dapat dicabut didefinisikan, vendor spesifik mana pun tidak diintegrasikan; saat v1.4 membuat antarmuka akan dirujuk kembali |

### Tata Kelola Issue (2026-09-06 sudah dilaksanakan)
Sistem label: default 9 + baru `docker` / `windows` / `feature`. **Pinned post #96** "Kondisi saat ini / Masalah yang diketahui / Cara memberi umpan balik",
issue kategori "tidak bisa dipakai" dijawab seragam mengarah ke sana. open dari 55 → 28 (tidak termasuk #96), selain posting berbagi #40 #56 semuanya berlabel.

- **Ditutup (diperbaiki v1.2.1)**: #88 #47 #50 #53 #54 #55 #62; #51 #52 (dev compose, kalimat penutupannya memberi ruang)
- **Ditutup (not planned, jawaban mengarahkan ke #96)**: kategori "tidak bisa dipakai" #7 #26 #30 #31 #32 #39 #42 #43 #59; noise #3 #13 #23 #25 #34 #41 #58 #60 #80 #87
- **Masih open · Docker/deployment** (`docker,bug`): #1 #4 #5 #6 #9 #15 #21 #33 → posting lama, dapat diarahkan untuk mencoba ulang secara seragam setelah Release v1.2.1 keluar lalu ditutup
- **Masih open · Windows** (`windows`): #2 #19 #35 → dapat diarahkan ke paket Windows di Release v1.2.1 lalu ditutup (#73 sudah ditutup)
- **Masih open · Permintaan fitur** (`feature`): #67 FunASR/SenseVoice, #45 Alibaba Cloud internasional (#57 #72 sudah ditutup oleh #92)
- **Masih open · Bug produk yang menunggu reproduksi** (`bug`): #11 potongan 0, #24 progres error, #38 thumbnail, #20 error impor, #27 gagal muat, #77 tes koneksi API gagal
- **Masih open · question**: #10 #14 #18 #36; posting berbagi #40 #56 tidak disentuh

### Kesimpulan Review Ulang 2026-09-20 (open 16 item, termasuk #96)
| Penanganan | Issue | Dasar |
|---|---|---|
| Perbaikan (putaran ini) | #100 | Lihat di atas "Perbaikan #100"; balasan ke pengguna: matikan terjemahan browser + setelah upgrade dapat disimpan langsung di halaman pengaturan |
| Arahkan upgrade ke v1.2.1 lalu tutup | #24 progres macet di 20% | Solusi newengine di komentar memang worker yang kurang `-Q`, sudah diperbaiki di #89 |
| Gabungkan jadi satu bug "rantai thumbnail" atau tutup | #20 #38 #18 (item ketiga) | Akar masalah yang sama: cover jpg yang diekstrak ffmpeg diberikan lagi ke ffmpeg untuk decoding mjpeg dan gagal; hampir setahun tidak ada laporan baru |
| Tutup (sudah diperbaiki) | #27 kurang pytz (v1.1.0), #14 frontend hardcode localhost (v1.2.1) | |
| Pertahankan, arahkan uji ulang setelah rilis v1.3 | #11 potongan 0 | Penilaian cadangan top-K sudah di main belum dirilis |
| `needs-info` lewat alur otomatis | #77 | Hanya satu tangkapan layar |
| Arahkan ke #96 lalu tutup | #10 #36 | Tidak ada informasi yang berguna |
| Balas langsung solusi yang dapat dipakai lalu tutup atau alihkan ke feature | #45 Alibaba Cloud internasional | Pilih "OpenAI kompatibel" + `base_url` `https://dashscope-intl.aliyuncs.com/compatible-mode/v1` saja; v1.3 menambahkan saklar "situs internasional" di kartu dashscope |
| Pertahankan, jadwalkan ke v1.4 | #67 SenseVoice | LauraGPT sudah mengajukan PR di fork 123mlly yang memperbaiki timestamp kata (termasuk 5 tes regresi), calon implementasi pertama untuk antarmuka ASR yang dapat dicabut |

PR eksternal (2026-09-20): #97 `ProjectResponse` kurang nilai default (sudah diverifikasi wajib di pydantic v2, `POST /projects/` pasti 500, 2 baris + tes), #98 dokumen worker melengkapi `-Q` (akar sama dengan #89) → **digabung**;
#99 perbaikan CI sendiri → digabung (CI di main merah sejak `9f81b5c`; PR #100 putaran ini sekalian menghapus baris yang sama);
#101 Lokalisasi bahasa Inggris i18n (18 file +1393, kontribusi eksternal pertama) → **tidak langsung gabungkan PR besar**: pemelihara menentukan kerangka i18n dahulu (lihat v1.3), lalu diminta pengarang mengajukan bertahap sesuai spesifikasi. Alasannya lihat "i18n" di v1.3.

### Kotak Masuk Umpan Balik (dibangun 2026-09-07, menggantikan grup QQ / Feishu pribadi)
Prinsip: tidak lagi menyuruh pengguna datang menambah pemelihara, umpan balik mengalir sendiri ke satu tempat yang dilihat sekali seminggu. Tiga pintu masuk:

| Pintu masuk | Sasaran | Implementasi | Otomasi |
|------|------|------|--------|
| **Formulir Feishu** | Sudah dinonaktifkan (2026-09-21) | Setelah antarmuka delapan bahasa, tidak lagi memakai tabel multidimensi untuk menerima umpan balik. Tabel lama `EuYLb3lQ2awwDFsTkDXchabsnbd` dipertahankan sebagai sejarah, aplikasi dan laporan mingguan tidak lagi menulis atau membacanya | — |
| **GitHub Issue Forms** | Developer | `.github/ISSUE_TEMPLATE/`: bug (versi / platform / model wajib diisi). Ide fitur lewat Discussions. tautan kontak config.yml (#96 / Ideas / Q&A) | `.github/workflows/issue-hygiene.yml`: ritme jawaban otomatis issue baru; `needs-info` ditutup otomatis 14+7 hari; stale 60+14 hari; `pinned` / `feature` tidak ditutup otomatis |
| **`#feedback` situs resmi** | Menunggu diubah | Jika `autoclip_intro` masih menautkan ke formulir Feishu, harus diubah di repositori itu. Repositori ini tidak lagi mengirim orang ke tabel tersebut | — |

- Label baru: `needs-triage` (ditandai otomatis template) / `needs-info` / `stale` / `pinned` (sudah ditandai di #96).
- #96 sudah menambahkan subbagian "Cara memberi umpan balik".
- CLI Feishu tidak lagi digunakan untuk menerima umpan balik. Tabel lama dapat diarsipkan, jangan dipasang lagi ke aplikasi atau situs resmi.
- **Umpan balik dalam aplikasi** (diselesaikan 2026-09-07): `frontend/src/analytics/feedback.ts` + `components/FeedbackDialog.tsx`. Pintu masuk: area "Umpan balik" di halaman pengaturan, status gagal kartu proyek `Coba ulang · Umpan balik`, status gagal halaman detail `Laporkan masalah`, status kosong potongan 0. Otomatis menyertakan versi / OS / arsitektur / provider / model / fase gagal / teks error; pengguna cukup menulis satu kalimat + kontak yang opsional.
  - Event: `feedback_opened` / `feedback_submitted` / `feedback_dismissed` (PostHog). Jika di proyek PostHog terdapat Survey tipe API bernama **"AutoClip In-App Feedback"** (`FEEDBACK_SURVEY_NAME`, atau id yang ditentukan `VITE_PUBLIC_POSTHOG_FEEDBACK_SURVEY_ID`) (tanpa UI, pertanyaan pertama teks bebas, pertanyaan kedua pilihan tunggal kategori), maka sesuai konvensi PostHog akan mengirim `survey shown / sent / dismissed` sekaligus, hasilnya masuk panel Surveys. **Survey belum dibuat di panel PostHog** (tidak dibuat pun tidak memengaruhi pengumpulan event).
  - Menekan "Kirim" tidak melihat saklar statistik anonim. Kalimat masuk ke `feedback_submitted` PostHog (dengan nomor umpan balik). Setiap jam `.github/workflows/ingest-feedback.yml` menuliskannya ke GitHub: kegagalan membuka Issue (`bug` / `needs-triage` / `from-app`), ide membuka Ideas, lainnya membuka Q&A. Satu nomor hanya ditulis sekali. Email tidak masuk posting publik. Saat tidak ada PostHog key atau jaringan gagal, membuka halaman GitHub yang sudah terisi. Penerimaan membutuhkan secret repositori `POSTHOG_PERSONAL_API_KEY` (`POSTHOG_PROJECT_ID` dapat diabaikan, default 450605).
- **Laporan mingguan umpan balik**: `scripts/weekly_digest.py` (hanya pustaka standar). Menggabungkan issue GitHub baru (`gh`, atau REST `GH_TOKEN`) + Discussions + PostHog `feedback_submitted` (`POSTHOG_PERSONAL_API_KEY` + `POSTHOG_PROJECT_ID`, HogQL) → markdown. Opsional dikirim ke webhook bot grup Feishu (`FEISHU_WEBHOOK_URL`, opsional `FEISHU_WEBHOOK_SECRET`), ini hanya mendorong laporan mingguan ke pemelihara, tidak lagi membaca umpan balik dari tabel Feishu. `--json` untuk agent melakukan induksi topik, `--post --message-file` mengirim versi yang sudah diinduksi. Draft Cursor Automation (menjalankan skrip ini dan menginduksi topik setiap Senin 09:00) sudah siap, tinggal disimpan setelah secrets dikonfigurasi di editor Automations.

### Papan Komunitas (2026-09-21)

Roadmap publik ditetapkan sebagai **GitHub Discussions + GitHub Projects**, biaya nol. Quackback ditahan sampai umpan balik non-developer jelas melebihi GitHub baru diinstal. Featurebase, Linear, Productlane tidak diadopsi. Aturan, enam kolom, papan awal, dan kondisi pemicu ada di `docs/COMMUNITY_BOARD.md`.

- Ide, cara pakai, model, pertanyaan lewat lima kategori Discussions; hanya kegagalan yang dapat direproduksi yang membuka Issue. Template permintaan fitur sudah dihapus.
- Kebutuhan yang sudah diputuskan untuk ditindaklanjuti ditulis sebagai Issue dengan `status:*`, dimasukkan ke Project publik "AutoClip Roadmap".
- Agent membaca `scripts/feature_signals.py`, kartu hanya boleh didorong ke Planned dan seterusnya setelah dikonfirmasi manusia. Petunjuk operasi ada di `skills/product-board/SKILL.md`.
- Umpan balik dalam aplikasi masuk PostHog dahulu, lalu lewat tugas penerimaan masuk ke Issue atau Discussions. Posting ini bukan kartu roadmap. Tabel Feishu tidak lagi menerima umpan balik.
- Memasang ke GitHub: `python3 scripts/setup_community_board.py --apply` menuliskan label dan Project publik. Kategori Discussion tidak punya antarmuka tulis, skrip akan memuat kategori yang perlu dibuat atau diubah lewat web. Seed issue dijalankan terpisah `--seed-issues`, menghindari membuka belasan item lama sekaligus.

---

## IV. Rencana Iterasi

Versi rilis saat ini adalah **v1.3.3**. Perubahan yang digabung ke main terlebih dahulu berhenti di Building pada roadmap, ditumpuk jadi satu batch lalu diberi satu tag, tidak merilis untuk satu PR. Ide baru komunitas default berhenti di Exploring. Berikutnya lebih dahulu melakukan verifikasi perangkat nyata Windows, notarization installer dan penandatanganan kode, halaman depan dan kartu proyek. Akun masih menunggu notarization dan penandatanganan kode selesai. Urutan lihat `docs/COMMUNITY_BOARD.md`.

### Rilis v1.2.1
- [x] Menggabungkan #89 #90 #91 #92 #93 #94
- [x] `workflow_dispatch` hanya centang Windows uji build: lulus, installer 145 MB (run 34040814275)
- [x] Memberi tag `v1.2.1` (`a5c20ae`) → Desktop Build run 34042037733 semua hijau (Windows 10 menit / mac 14 menit),
      dua file Release lengkap: `AutoClip.Desktop_1.2.1_aarch64.dmg` (223 MB), `AutoClip.Desktop_1.2.1_x64-setup.exe` (145 MB); judul sudah diubah; #73 sudah ditutup
- [ ] Memasang paket Windows ke satu Windows bersih untuk verifikasi: dapat mulai, halaman pengaturan menyimpan provider, menjalankan satu video lokal. Setelah v1.3.1 dirilis, item ini masih tidak tercatat (titik paling mungkin gagal: NSIS ribuan file Python, WebView2 bootstrapping, direktori `%APPDATA%\AutoClip`)
- [ ] Menguji "tes koneksi" 4 provider masing-masing sekali dengan key nyata + satu pemrosesan lengkap (#92 mengubah rantai pemilihan provider, tes unit mencakup logika tapi tidak pernah memanggil API nyata; terutama SDK openai sudah 3.x). v1.3.1 tidak melengkapi catatan ini
- [x] Menutup issue yang sudah diperbaiki, menutup PR eksternal #83 #84 #85 #78
- [x] Sistem label + pinned post #96 + jawaban seragam kategori "tidak bisa dipakai" ditutup
- [x] PR eksternal semuanya dikomentari lalu ditutup (lihat tabel di bagian III)

### Sudah dirilis bersama v1.3.0 / v1.3.1
- [x] **Antarmuka dan situs resmi delapan bahasa** (v1.3.1): `i18next`, `locales/{zh,en,ja,ko,es,pt,ru,fr}.json`, pengaturan dan top bar dapat diganti atau mengikuti sistem. Cara pemeliharaan lihat `docs/INTERNATIONALIZATION.md`
- [x] **Pemeriksaan update dalam aplikasi** (v1.3.1): di pengaturan dapat diperiksa manual, saat mulai maksimum sekali per hari otomatis. v1.3.0 dan lebih awal harus diinstal manual lebih dahulu
- [x] **Pelaporan crash** (v1.3.1): frontend dan Python sama-sama terintegrasi, isi pesan dihapus sebelum dikirim. Dapat dimatikan di pengaturan. Penerimaan build produksi lihat `docs/UPDATES_AND_SENTRY.md`
- [x] **Statistik anonim v2** (v1.3.1): membedakan permintaan dan hasil aktual. Penerimaan online belum diterima secara terpisah
- [x] CLI / MCP, preset model lokal, profil durasi dan penilaian cadangan, ekspor penerbitan layar vertikal (v1.3.0)
- [x] Halaman pengaturan Docker dapat disimpan; terjemahan browser tidak lagi menghancurkan seluruh halaman (#100, v1.3.0)
- [x] Kegagalan harus mencantumkan fase dan alasannya; unduhan lokal otomatis dimulai; SQLite tidak lagi saling rollback karena `StaticPool` (v1.3.0)
- [x] Qwen situs internasional (#45); `min_score` terhubung ke step3; skrip rilis mingguan (v1.3.0)

### Setelah v1.3.1 Belum Selesai
- [ ] Setelah paket Windows stabil: Intel mac (PBS `x86_64-apple-darwin` + paket statis osxexperts intel, skrip hanya perlu mengubah dua variabel)
- [ ] Apple Developer ID signing + notarization (menghilangkan "klik kanan untuk membuka"); penandatanganan kode Windows (menghilangkan peringatan SmartScreen). Signing paket update dan notarization installer bukan hal yang sama
- [ ] Setelah kumpulan aturan `ruff` dirapatkan, ubah menjadi memblokir; pisahkan pytest dari `requirements-dev.txt` (Dockerfile / paket desktop tidak lagi menginstal dependensi tes)
- [ ] Kotak impor halaman depan, `ProjectTaskManager`, `CollectionPreviewModal` / `CreateCollectionModal`, popup login Bilibili masih komponen default AntD, putaran berikutnya dibuat ulang menurut primitif `frontend/src/ui/`
- [ ] `ProjectCard.tsx` hanya mendapat penambalan lokal "hapus warna + umpan balik status gagal" (masih AntD Card + gaya inline), seharusnya ditulis ulang secara keseluruhan sebagai `ac-card`
- [ ] `chunk_size` / `max_clips_per_collection` sudah masuk settings, step1 / step5 belum membacanya
- [ ] Daftar tunggakan `DESIGN.md` (`ErrorBoundary` sudah diubah): `index.css:704-712`, `assets/background.svg`, `FileUpload.tsx`, `BilibiliDownload.tsx`,
      `BilibiliManager.css`, `CreateCollectionModal.css`, `CollectionPreviewModal_fixed.tsx` masih punya gradien / tabrakan warna
- [ ] CLI / MCP end-to-end: jalankan `autoclip run --provider ollama --json` dan polling MCP `start_clip_job` hingga completed dengan satu video nyata;
      `autoclip` dipasang ke Homebrew tap / PyPI (saat ini hanya `pip install -e .`); pasang demo CLI di layar pertama README
- [ ] Halaman pengaturan aplikasi desktop menambahkan petunjuk di tempat "Ollama tidak berjalan" (saat ini hanya menampilkan "model tidak terdeteksi" di dropdown model). `min_score` sudah terhubung ke step3 di v1.3.0
- [ ] Perbandingan kualitas: ambil satu video nyata 5 menit dan satu 60 menit, bandingkan standar prompt sebelum diubah vs profil durasi saat ini; tambahkan hasilnya ke `backend/eval/cases/`
- [ ] Ekspor penerbitan: masing-masing satu preset Douyin / Shorts / Bilibili diekspor dan dilihat manual untuk subtitle dan kartu judul; pemotongan pembicara di tengah belum dibuat. Sampul otomatis sudah di v1.3.2

### v1.4 · Kualitas Produk
- [ ] Kumpulan regresi kualitas potongan (#59 "video 5 menit dipotong 3 potong 2 menit", #11 potongan 0, #24 progres)
- [ ] **Backend ASR dapat dicabut** (#67): abstraksikan protokol `ASRBackend` di `utils/speech_recognizer.py` (`transcribe(audio) -> cues`, cue harus monoton, tidak tumpang tindih, tidak melebihi durasi),
      faster-whisper sebagai implementasi default; setelah antarmuka ditetapkan, undang LauraGPT / 123mlly untuk mengajukan PR implementasi SenseVoice di fork mereka (penyelarasan CTC kata → agregasi cue + tes regresi) sesuai protokol.
      Jangan gabungkan kode vendor ASR spesifik mana pun sebelum antarmuka ditetapkan
- [ ] **Backend penilaian Step 3 dapat dicabut** (menerima ide #75): sama, tetapkan protokol dahulu lalu integrasikan vendor
- [ ] Lihat sekali di perangkat nyata dengan installer v1.3.1 apakah crash masuk Sentry. Kode dan satu penerimaan frontend produksi sudah ada, issue seperti #77 yang hanya punya tangkapan layar masih bergantung pada stack dari installer
- [ ] Setelah itu masuk Fase 1 sesuai `ROADMAP.md` (kerangka akun Supabase). Update dalam aplikasi dan pelaporan crash sudah di v1.3.1; Fase 1 tidak dibuka sebelum Apple notarization dan penandatanganan kode Windows selesai

---

## V. File Penting

- Skrip pengemasan: `scripts/build_macos_arm.sh`, `scripts/build_windows_x64.sh`, berbagi `scripts/lib/desktop_build_common.sh` (penjelasan ada di `scripts/README.md`); deklarasi sumber daya Windows ada di `src-tauri/tauri.windows.conf.json`
- Peluncur backend (Rust): `src-tauri/src/backend_manager.rs` (menyuntikkan `AUTOCLIP_DESKTOP_MODE` / `AUTOCLIP_APP_DIR` / path ffmpeg / `AUTOCLIP_APP_VERSION`; di Windows `PYTHONUTF8=1`)
- Pintu masuk backend desktop: `backend/desktop_main.py`
- Pengiriman tugas (thread lokal desktop vs Celery): `backend/utils/task_submission_utils.py`, `backend/core/celery_app.py` (DesktopAwareTask, task_routes)
- Penyelesaian path ffmpeg: `backend/utils/ffmpeg_utils.py`
- Provider LLM: `backend/core/llm_providers.py` (termasuk `is_local_url` / `make_openai_http_client` untuk menghindari proxy sistem); pemilihan provider / base_url dan hot-reload: `backend/core/llm_manager.py`; preset lokal: `backend/core/local_presets.py`; API pengaturan: `backend/api/v1/settings.py` (`/local-presets`, `/compatible-models`)
- CLI / MCP: `backend/cli.py`, `backend/mcp_server.py`, berbagi `backend/services/local_runner.py` (lingkungan / timpa LLM / persiapan proyek / jalankan pipeline / ringkasan hasil); pemantauan progres `services/simple_progress.py#add_progress_listener`; pengemasan `pyproject.toml`; Agent skill `skills/autoclip/SKILL.md`; dokumentasi `docs/CLI_AND_MCP.md`
- Kualitas hasil video: `backend/pipeline/quality.py` (profil durasi / refine / penilaian cadangan), terhubung ke step1–3; regresi `backend/eval/`; skema `docs/QUALITY_AND_PUBLISH_PLAN.md`
- Ekspor penerbitan: `backend/services/publish_export.py`; API `POST /projects/{id}/clips/{id}/export`; CLI `autoclip export`; MCP `export_clip`; frontend Dialog `ClipCard`
- Impor YouTube: `backend/api/v1/youtube.py` (`AUTOCLIP_YT_SUBTITLE_LANGS`, `AUTOCLIP_YT_CLIENT`)
- Runtime Whisper (instalasi berdasarkan kebutuhan): `backend/services/whisper_runtime.py`, `whisper_model_manager.py`,
  frontend `frontend/src/components/SpeechRecognitionConfig.tsx`
- Primitif UI frontend (lapisan App `DESIGN.md`): `frontend/src/ui/index.tsx` + `ui/ac.css`; halaman yang sudah dimigrasi: `pages/ProjectDetailPage.tsx`, `pages/SettingsPage.tsx`, `components/ClipCard.tsx`, `CollectionCard.tsx`, `SpeechRecognitionConfig.tsx`
- Umpan balik: `frontend/src/analytics/feedback.ts`, `components/FeedbackDialog.tsx`; informasi runtime `analytics/lifecycle.ts#getRuntimeInfo`. Tabel Feishu tidak lagi digunakan. Papan komunitas lihat `docs/COMMUNITY_BOARD.md`
- Bahasa antarmuka: `frontend/src/i18n/`, `docs/INTERNATIONALIZATION.md`
- Update dan pelaporan crash: `frontend/src/desktop/updater.ts`, `frontend/src/desktop/sentry.ts`, `docs/UPDATES_AND_SENTRY.md`
- Penjaga terjemahan browser / batas error: `frontend/src/utils/domTranslationGuard.ts` (dipanggil sebelum mount `main.tsx`), `components/ErrorBoundary.tsx`;
  regresi endpoint pengaturan mode Web: `backend/tests/test_settings_web_mode.py`
- Laporan mingguan: `scripts/weekly_digest.py`
- Pengujian bersama lokal (saat backend memakai port acak): `BACKEND_URL=http://127.0.0.1:PORT npm run dev` (proxy `vite.config.ts` dapat ditimpa)
- Docker: `Dockerfile`, `docker-compose.yml` (empat service berbagi `autoclip:local`), `docker-entrypoint.sh`
- CI: `.github/workflows/ci.yml` (backend / frontend / docker-smoke), `desktop-build.yml` (dipicu oleh tag)

## VI. Instalasi (untuk pengguna)

**Versi desktop (disarankan, saat ini v1.3.3)**
1. Unduh dari Releases: macOS pakai DMG, Windows pakai `x64-setup.exe`
2. macOS **klik kanan aplikasi → Buka untuk pertama kali** (penandatanganan ad-hoc, melewati Gatekeeper). Installer Windows belum ditandatangani kode, mungkin perlu memilih jalankan saja di SmartScreen
3. Yang sudah menginstal v1.3.0 atau lebih awal, lebih dahulu pasang v1.3.1 secara manual. Setelah itu di "Pengaturan → Aplikasi → Periksa Update"
4. Masuk ke halaman pengaturan, isi API key LLM, atau pilih Ollama / LM Studio di mesin ini

**Docker**
```bash
docker compose up -d --build
# frontend http://localhost:3000 · API http://localhost:8000/api/v1/health/
```
Host Linux, sebelum memulai pertama kali jalankan `mkdir -p data logs uploads && chmod -R 777 data logs uploads`
(container berjalan sebagai pengguna non-root, direktori bind mount default dimiliki root).

Menyelidiki backend desktop lewat baris perintah:
```bash
'/Applications/AutoClip Desktop.app/Contents/MacOS/autoclip-desktop'
# seharusnya melihat Backend started on port: XXXXX / Application startup complete
```
