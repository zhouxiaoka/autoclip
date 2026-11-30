# Pembaruan Dalam Aplikasi dan Pelaporan Crash

Sides desktop sudah tersambung **Tauri updater** (periksa pembaruan → setelah konfirmasi pengguna, unduh dan instal) dan **Sentry** (frontend + backend Python).
Saat DSN belum dikonfigurasi, monitoring adalah no-op; build CI desktop yang sudah mengonfigurasi DSN frontend juga harus menyediakan `SENTRY_AUTH_TOKEN`, selain itu gagal lebih awal, menghindari rilis paket instalasi yang stack-nya tidak dapat dipulihkan.

Crash native Rust belum disambungkan dulu (ukuran / versi reqwest); saat proses shell jatuh, saat ini tidak terlihat; error runtime Python dan error rendering React masuk ke Sentry.

## Secrets yang Perlu Dikonfigurasi

GitHub → Settings → Secrets and variables → Actions:

| Secret / Variable | Kegunaan |
|-------------------|------|
| `TAURI_SIGNING_PRIVATE_KEY` | Teks lengkap **kunci privat** minisign updater (lihat pembuatan di bawah). Jika tidak ada, paket instalasi tetap dapat dibangun, tetapi tidak ada `latest.json`; pemeriksaan pembaruan dalam aplikasi akan gagal secara senyap. |
| `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` | Kata sandi kunci privat. Kunci yang dihasilkan repositori saat ini kata sandinya kosong; dapat dibiarkan kosong. |
| `VITE_PUBLIC_SENTRY_DSN` | DSN Sentry frontend (nilai publik klien, dimasukkan ke JS). Jika tidak dikonfigurasi, frontend tidak melaporkan. |
| `SENTRY_DSN` | DSN backend. Saat build, diinjeksi launcher Rust ke subprocess Python. Dapat memakai proyek Sentry yang sama dengan frontend. |
| `SENTRY_AUTH_TOKEN` | Token upload organisasi Sentry, hanya untuk upload source maps / pembuatan release saat build; tidak dapat digantikan DSN, dan tidak boleh diawali `VITE_`. |
| `VITE_PUBLIC_POSTHOG_KEY` | Sudah ada, untuk pelacakan. |

Kunci publik sudah tertulis di `plugins.updater.pubkey` pada `src-tauri/tauri.conf.json`, **jangan diubah**, kecuali memutar ulang kunci privat secara bersamaan.

Kunci privat ada di mesin lokal: `src-tauri/.updater-private-key` (sudah di-gitignore). Tempelkan isinya ke `TAURI_SIGNING_PRIVATE_KEY`. Jangan di-commit, jangan dikirim ke chat.

Membuat ulang (membuat versi lama tidak dapat memvalidasi paket baru; hanya dilakukan saat kunci bocor):

```bash
cargo tauri signer generate --ci --password "" -w src-tauri/.updater-private-key -f
# tulis kembali kunci publik yang dicetak ke tauri.conf.json
```

## Proyek Sentry

1. Buat satu proyek di [sentry.io](https://sentry.io) (platform pilih React atau Python boleh, atau buat dua).
2. Salin DSN, isi `VITE_PUBLIC_SENTRY_DSN` / `SENTRY_DSN` masing-masing.
3. Saat belum dikonfigurasi: frontend `initSentry()` dan backend `init_sentry()` langsung return, tidak mengirim permintaan jaringan.

Konten pelaporan: stack crash, versi aplikasi, OS. `send_default_pii = False`. Tidak memuat video, subtitle, API key.
Pengguna dapat mematikan di **Pengaturan → Aplikasi → Laporan Crash**; setelah dimatikan, ditulis ke `privacy.json` mesin lokal, diperiksa ulang setiap kali sebelum mengirim error; tanpa restart dapat memblokir error selanjutnya.

### Integrasi Lokal Backend

Konfigurasi `SENTRY_DSN` di `.env` (sudah diabaikan Git) direktori akar proyek, mulai dari direktori akar proyek:

```bash
venv/bin/python -m uvicorn backend.main:app --env-file .env --host 127.0.0.1 --port 8000
```

`init_sentry()` membaca variabel lingkungan proses; hanya meletakkan DSN di `.env` tidak mengaktifkan otomatis; saat mulai perlu mengirim `--env-file .env` atau mengekspor `SENTRY_DSN` lebih dulu.
Build desktop tetap perlu mengonfigurasi `SENTRY_DSN` di lingkungan build / GitHub Actions; `.env` lokal tidak otomatis ditulis ke paket instalasi yang sudah dirilis.

SDK backend ditetapkan `sentry-sdk==2.69.2`, kompatibel dengan FastAPI / Starlette saat ini; 2.35.2 asli gagal diinisialisasi di lingkungan saat ini tanpa Jinja2 terinstal.
Pertahankan `send_default_pii=False` dan `traces_sample_rate=0.0`; saat ini hanya mengaktifkan monitoring error. Saat memverifikasi, gunakan rute tes sementara; setelah menerima event, hapus; jangan mempertahankan `/sentry-debug` di versi rilis.

### Integrasi dan Verifikasi Frontend

Frontend bersesuaian dengan proyek `autoclip-frontend` organisasi Sentry `autoclip-ts`; backend bersesuaian dengan `python-fastapi`.
Lokal konfigurasi `VITE_PUBLIC_SENTRY_DSN` di `frontend/.env.local`; setelah diubah, restart Vite.
GitHub Actions memakai Secret repositori bernama sama; langkah build macOS / Windows sudah merujuk.
Pada 2026-09-21 sudah dipicu dari halaman pengembangan nyata dan ditegaskan menerima error tes:
[AUTOCLIP-FRONTEND-1](https://autoclip-ts.sentry.io/issues/AUTOCLIP-FRONTEND-1). Tombol tes sementara dan kodenya sudah dihapus.

Yang selesai frontend/backend saat ini adalah verifikasi pelaporan error lokal; paket instalasi desktop resmi perlu memakai konfigurasi ini untuk membangun ulang baru diterima.

### Source maps Produksi

`@sentry/vite-plugin` pada build produksi dengan kredensial upload menginjeksi Debug ID, menghasilkan source maps tersembunyi, mengunggah JS dan pemetaan terkait, lalu menghapus `dist/**/*.map`; paket instalasi tidak membawa file pemetaan.
Event SDK dan release yang diunggah memakai versi yang sama: `autoclip-frontend@<VITE_APP_VERSION>`; saat versi tidak dikirim, dibaca dari `src-tauri/tauri.conf.json`.
Kegagalan upload plugin menghentikan build, tidak turun menjadi sukses.

Build macOS / Windows CI keduanya membaca Secret repositori `SENTRY_AUTH_TOKEN`, organisasi `autoclip-ts`, proyek `autoclip-frontend`.
Build yang sudah mengonfigurasi DSN frontend menetapkan `SENTRY_UPLOAD_SOURCEMAPS=true`, dan memeriksa keberadaan token sebelum mengunduh runtime.

Saat verifikasi lokal, tulis `SENTRY_AUTH_TOKEN=<token upload organisasi>` (sudah diabaikan Git) di `frontend/.env.sentry-build-plugin`, lalu jalankan `npm run build` dari `frontend`.
Build lokal biasa tanpa token tetap dapat berjalan, tetapi tidak menghasilkan atau mengunggah pemetaan; dapat secara eksplisit menetapkan `SENTRY_UPLOAD_SOURCEMAPS=false` untuk pemeriksaan build offline.
Token upload hanya untuk build; tidak boleh disalin ke variabel lingkungan frontend atau dimasukkan ke paket instalasi.

Penerimaan harus memakai build yang sama yang sudah selesai upload untuk memicu **error baru**, memeriksa file mentah, fungsi, nomor baris, dan konteks sumber di Sentry; event tes pengembangan historis tidak dapat membuktikan source maps produksi berlaku.

2026-09-21: 7 tes konfigurasi build, typecheck frontend, dan build tanpa upload lulus. Selanjutnya upload nyata dan pengembalian error build produksi sudah selesai; lihat catatan penerimaan di akhir dokumen.
Persiapan rilis juga menemukan baseline workspace saat ini lebih awal dari `v1.3.0` yang sudah dirilis (versi lokal dikonfigurasi `1.2.1`); sebelum rilis perlu mengintegrasikan ke baseline terbaru dan menyatukan versi; tidak boleh langsung mengambil build baseline lama sebagai versi baru.

## Daftar Periksa Rilis

Tag `v*` menjalankan `desktop-build.yml`:

1. Secrets sudah dikonfigurasi (kunci privat tanda tangan; saat Sentry frontend diaktifkan, juga perlu DSN dan token upload).
2. `version` di `src-tauri/tauri.conf.json` sudah dinaikkan (updater memakai ini dan `latest.json` untuk membandingkan).
3. Tag berbentuk `v1.2.2`, selaras dengan versi conf.
4. Release harus memuat:
   - Instalasi manual pengguna: `AutoClip Desktop_<ver>_aarch64.dmg`, `*-setup.exe`
   - Pembaruan dalam aplikasi: `AutoClip.Desktop_<ver>_aarch64.app.tar.gz`, `.sig` terkait, `.sig` paket instalasi Windows, `latest.json`
5. Buka versi lama yang sudah terinstal. Saat mulai, otomatis memeriksa GitHub Release (versi yang sama maksimal memberi tahu sekali sehari; dapat dimatikan di pengaturan atau lapisan peringatan). Saat menemukan versi baru, lebih dahulu muncul peringatan; setelah konfirmasi baru mengunduh; setelah unduhan selesai, bilah atas memberi tahu untuk restart. Klik "Nanti" hanya menyembunyikan peringatan kali ini. Setelah peringatan dimatikan, tetap dapat memeriksa manual di Pengaturan → Aplikasi.

Paket pembaruan macOS harus `.app.tar.gz` **setelah python/backend/ffmpeg diinjeksi**; tidak boleh memakai DMG pratermata yang isinya sudah diubah.

## Tanpa Tanda Tangan Lokal

Saat `TAURI_SIGNING_PRIVATE_KEY` tidak disetel, build tetap sukses seperti biasa, hanya tidak ada `.sig` / `latest.json`. Kegagalan pemeriksaan otomatis tidak memunculkan dialog; saat dibuka berikutnya akan memeriksa lagi. Kegagalan unduhan memberi tahu retry di kanan bawah. Kegagalan pemeriksaan manual diberi tahu eksplisit, tidak menampilkan "sudah versi terbaru".

## File Terkait

- Frontend: `frontend/src/desktop/sentry.ts`, `updater.ts`, `UpdatePrompt.tsx`
- Backend: `backend/core/sentry_setup.py`, `GET/PUT /settings/privacy`
- Shell: plugin updater / process `src-tauri`; `backend_manager.rs` menginjeksi `SENTRY_DSN`
- Manifest: `scripts/write_updater_manifest.py`
- Privasi: `docs/PRIVACY.md` §2.4

## Verifikasi Rilis v1.3.1

- Mempertahankan perlindungan terjemahan DOM, halaman pengaturan, pipeline, dan sinkronisasi rilis situs resmi v1.3.0.
- SDK sebelum mengirim hanya mempertahankan tipe error, lokasi kode, versi, dan penanda pemetaan build; menghapus isi error, permintaan, variabel, dan breadcrumbs, menghindari teks bisnis masuk ke pelaporan.
- Backend membaca saklar privasi per event; saat simpan halaman pengaturan gagal, diberi tahu eksplisit. Saat sudah dimatikan, error baru tidak dikirim; permintaan yang sudah terkirim tidak dapat ditarik.
- Kegagalan pemeriksaan pembaruan otomatis senyap; kegagalan pemeriksaan manual diberi tahu eksplisit, tidak menampilkan "sudah versi terbaru".
- Tes lokal tidak menggantikan instalasi Windows / macOS, produksi video nyata, dan verifikasi penerimaan PostHog online.

### Catatan Penerimaan Build Produksi (2026-09-21)

Build produksi sumber kode publik v1.3.1 sudah mengunggah source maps. Memakai API simulasi terisolasi mengembalikan data proyek tidak valid, memicu exception HomePage nyata, tidak memodifikasi kode rilis, dan tidak memakai materi pengguna.

- [AUTOCLIP-FRONTEND-2](https://autoclip-ts.sentry.io/issues/AUTOCLIP-FRONTEND-2), event baru `49ee6b626ba64b3f8fe224d97234189a`.
- release: `autoclip-frontend@1.3.1`; bahasa antarmuka: `zh-CN`.
- Isi exception yang dikirim `[message omitted for privacy]`; pemetaan tetap dikembalikan akurat ke `frontend/src/pages/HomePage.tsx:300:40`.
- Kondisi pemicu simulasi sudah dicabut; halaman kembali normal. Catatan ini tidak menggantikan penerimaan paket instalasi nyata, perangkat Windows nyata, dan alur bisnis video nyata.
