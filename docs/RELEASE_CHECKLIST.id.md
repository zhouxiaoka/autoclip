# Alur Rilis AutoClip

> Mulai 2026-09-29 semua rilis dieksekusi sesuai dokumen ini. Latar: dari 9-22 sampai 9-27, enam hari rilis 5 versi, tiap versi tidak melewati penerimaan perangkat asli langsung didorong ke seluruh pengguna,
> hotfix justru membawa masalah baru. Prinsip berubah menjadi: **akumulasi batch, penerimaan, lebih dahulu lingkup kecil, baru dorong ke semua orang**.
> Lebih dahulu bangun paket instalasi internal yang belum diberi label dan selesaikan penerimaan produk dual-platform, setelah lulus baru buat label publik. Build dan isi Release diselesaikan otomatis oleh `desktop-build.yml`. Mulai 2026-10-02 mengikuti [alur kerja tes penerimaan lengkap](docs/TESTING_ACCEPTANCE.md) menyimpan bukti yang dapat diverifikasi; promosi wajib melewati Release Acceptance. Membubuhkan checklist itu sendiri tidak berarti penerimaan lulus.

## 0. Lebih Dahulu Mengklasifikasikan Masalah

Saat menemukan masalah, lebih dahulu tentukan tingkat; tingkat menentukan apakah harus langsung merilis.

| Tingkat | Situasi Apa | Penanganan |
|---|---|---|
| **S1 Prioritas Hotfix** | Tidak bisa dipasang, tidak bisa dibuka, upgrade gagal, data hilang, celah keamanan, konfigurasi upgrade umum menghalangi entri inti atau alur utama gagal massal | Segera selidiki, hentikan pendarahan, dan siapkan patch minimum (lihat bagian 4); rilis setelah penerimaan lulus, batas waktu tidak boleh menimpa ambang kualitas |
| **S2 Masuk Versi Rutin Pekan Ini** | Suatu fitur gagal dalam kondisi tertentu, ada cara keliling | Perbaiki dan gabung ke main, Kamis dikirim bersama versi rutin |
| **S3 Masuk Rencana** | Masalah pengalaman, teks, kasus tepi yang jarang | Masuk Roadmap, tidak merilis sendiri |

Sebagian besar umpan balik pengguna adalah S2. Memperlakukan S2 sebagai S1 akan membuat jumlah versi tidak terkendali.

## 1. Ritme dan Nomor Versi

- **Versi rutin maksimal satu per pekan**, disarankan memotong versi Kamis. Jika di main tidak ada yang dapat dirilis, jangan rilis; jangan merilis hanya untuk mengejar nomor versi.
- **Versi hotfix hanya untuk S1**, tidak terikat batasan satu versi per pekan, tetapi hanya memuat perubahan minimum yang memperbaiki masalah itu.
- Nomor versi: `X.Y.Z+1` untuk perbaikan kompatibilitas; 1.5.1, 1.5.2, 1.5.3 dipertahankan sebagai prarilis yang belum lulus penerimaan. Kandidat berikutnya hanya menyiapkan nomor di sumber kode; label publik dan rilis resmi harus ada otorisasi sesi. Perbaikan internal, build ulang tidak menaikkan nomor versi publik. Fitur baru masuk ke versi rutin berikutnya secara terpisah; selama masa perbaikan tidak menggabungkan fitur baru.
- Tag yang sama selamanya tidak dipotong ulang. Saat menemukan masalah, pakai nomor patch berikutnya.

## 2. Tengah Pekan (Gabung ke main)

- [ ] Hanya gabungkan PR **CI semuanya hijau + deskripsi PR menulis "bagaimana cara memverifikasi"**. PR eksternal ditangani sesuai prinsip bagian ketiga `HANDOFF.md`.
- [ ] Tiap PR yang digabung meninggalkan satu baris di `## [Belum Dirilis]` pada `CHANGELOG.md`, ditulis untuk dilihat pengguna, bukan implementasi internal.
- [ ] Masalah berfrekuensi tinggi di laporan mingguan (`scripts/weekly_digest.py`) diklasifikasikan sesuai bagian 0.

## 3. Versi Rutin

### 3.1 Sebelum Memotong Versi (Rabu)
- [ ] CI main hijau: `gh run list --branch main --limit 1`
- [ ] `python scripts/bump_version.py --check` nomor versi konsisten
- [ ] Pemeriksaan terpadu lokal: `python scripts/quality_gate.py --report /absolute/local/evidence/quality.json`; catat commit dan perubahan yang belum terkirim
- [ ] Membaca ulang `CHANGELOG.md [Belum Dirilis]`: berorientasi pengguna, dapat dipetakan ke issue / PR, tidak ada jalur internal / kunci; dan tulis satu paragraf singkat terpisah untuk jendela pembaruan dalam aplikasi `### Poin` (memuat `#### Tionghoa` dan `#### English`, masing-masing 3–5 entri pendek murni berorientasi pengguna, tidak menulis arsitektur internal/protokol tanda tangan/Sentry/CI/nomor PR, untuk ditulis `write_updater_manifest.py` ke `latest.json`)
- [ ] Tier pengujian aktual penyedia: saat punya kredensial PostHog, jalankan `python scripts/provider_quality_report.py`, cocokkan `backend/presets/provider_quality.json` memakai laju sukses tingkat perangkat 14 hari terakhir dan p50 durasi sukses; saat tidak punya kredensial, skrip hanya mencetak HogQL, tidak menghalangi rilis

### 3.2 Sebelum Label: Build Internal dan Penerimaan Produk Dual-Platform
- [ ] Pakai `bump_version.py X.Y.Z --commit` menyiapkan versi kandidat yang belum dipublikasikan, tetapi **tidak memberi label**; perbaikan selanjutnya terus memakai nomor yang belum dipublikasikan ini
- [ ] Pemeriksaan sumber kode lengkap dan CI PR lulus; bekukan SHA commit lengkap, dorong cabang kandidat
- [ ] Jalankan **Desktop Build** (`workflow_dispatch`) di cabang itu, pilih macOS / Windows bersamaan. Hanya menghasilkan artifact Actions, tidak membuat Release; nomor versi publik yang sudah ada atau label yang sudah ada akan ditolak
- [ ] Build dan pemeriksaan instal/upgrade semuanya hijau; unduh paket dual-platform, tanda tangan, dan `internal-desktop-provenance`, cocokkan SHA sumber kode, run ID, dan hash semua paket
- [ ] Jalankan `scripts/internal_acceptance.py init` menghasilkan catatan internal seluruhnya pending; selesaikan satu per satu matriks di bawah dan tiap perbaikan, model nyata, biaya, lingkungan, dan batasan dicatat sesuai aktual
- [ ] Hanya jalankan ulang asersi yang dipengaruhi perbaikan; asersi yang sudah lulus dan tidak terpengaruh dipertahankan sumber aslinya/hash paket/waktu eksekusi sesuai [kontrak pewarisan dampak](docs/TESTING_ACCEPTANCE.md), dan catat waktu peninjauan ulang saat ini secara terpisah; perubahan gate/bukti independen tidak membangun ulang produk yang dibekukan
- [ ] Saat ada skenario pending / failed / skipped atau kegagalan alur utama yang tidak dijelaskan, terus perbaiki internal, bangun ulang, terima ulang, **tidak boleh memberi label**
- [ ] **Masalah yang ditemukan penerimaan harus diperbaiki dan diverifikasi ulang sebelum memberi label**: di paket internal baru, terima ulang sesuai langkah reproduksi awal dan lulus; tidak boleh dibawa ke label sebagai "masalah yang sudah diketahui"

Dua platform menjalankan [matriks wajib tes](docs/TESTING_ACCEPTANCE.md), termasuk item dasar di bawah serta migrasi, tanpa subtitle/visual, pemulihan gagal, simpan/kemasan, dan monitoring privasi. Catat SHA-256 paket internal, commit lengkap, sistem dan runtime; hasil tersamar masuk ke `docs/internal-builds/COMMIT/internal-acceptance.json` dan ringkasan, screenshot/log mentah tetap di lokal:

- [ ] **Windows** (unduhan sekitar 80%, tidak boleh dikecualikan)
  - [ ] **Upgrade overwrite** dari versi resmi sebelumnya: proses instalasi tidak melaporkan file sibuk, setelah mulai pengaturan dan proyek semuanya ada
  - [ ] Instalasi bersih: dapat mulai, halaman pengaturan menyimpan model
  - [ ] Impor video lokal → produksi → pratinjau → ekspor
  - [ ] Impor tautan YouTube atau Bilibili → progres bergerak → produksi
- [ ] **macOS**: empat item yang sama (saat pertama kali dibuka tetap perlu klik kanan untuk membuka, hingga notarisasi selesai)
- [ ] Tiap perbaikan di CHANGELOG versi ini, minimal sudah dikonfirmasi sendiri di satu perangkat

#### Saat Tidak Punya Perangkat Asli Windows (Situasi Saat Ini)

Penerimaan Windows terbagi tiga lapisan, dua lapisan pertama harus lulus, lapisan ketiga melapis antarmuka dan jaringan nyata:

1. **Smoke otomatis CI (wajib, build label otomatis menjalankan, jika tidak lulus tidak akan ada Release)**: `smoke-windows-x64` di `desktop-build.yml` di windows-latest yang bersih
   memasang versi resmi sebelumnya → meletakkan satu file kedaluwarsa di `resources\backend` versi lama, meletakkan satu sentinel data pengguna di `%APPDATA%\AutoClip` → mensimulasikan backend sisa yang menempati `_asyncio.pyd` → instal overwrite senyap build saat ini
   (file kedaluwarsa harus dibersihkan, sentinel data pengguna harus tetap ada) → menjalankan `scripts/verify_windows_install.py` dengan Python bawaan direktori instalasi
   (produksi dengan ffmpeg bawaan, nama file Tionghoa, yt-dlp mendapat ffmpeg, backend desktop dimulai, penjaga sumber). Menutupi titik gangguan utama di umpan balik Windows dua pekan terakhir,
   tetapi **tidak bisa melihat antarmuka**, dan tidak mengunduh tautan nyata.
2. **Virtual machine Windows di Mac atau penguji yang diotorisasi (wajib penerimaan produk)**: Parallels Desktop / VMware Fusion + Windows 11 ARM (paket instalasi x64 dapat berjalan disimulasikan di Windows ARM),
   atau UTM (gratis). Buat satu snapshot sebagai "mesin bersih", tiap rilis pulihkan snapshot lalu jalankan empat item di atas. Ini satu-satunya tempat yang bisa melihat langsung antarmuka, WebView2, unduhan nyata.
   Performa dan perilaku beberapa driver di lingkungan simulasi berbeda dengan perangkat asli, saat mencatat nyatakan "virtual machine ARM".
   Juga dapat memakai VM Windows tes khusus (misalnya Windows Server / Windows 11 di cloud, SSH dibuka) menjalankan harness penerimaan [`scripts/winqa/`](scripts/winqa/README.md) (`run_winqa.sh`):
   langkah 0–9 tanpa biaya (lingkungan → bersihkan → pasang versi sebelumnya → buat data → upgrade overwrite saat berjalan → pemeriksaan antarmuka → probe gagal → smoke sama dengan CI → log → ringkas);
   langkah 10–14 tambah `--real` menjalankan skenario model nyata (ada biaya, perlu otorisasi; kunci hanya lewat stdin, bukti otomatis tersamar); setelah memperbaiki, pakai `--from-step/--to-step` hanya menjalankan ulang langkah yang terpengaruh.
   `summary.md` / `windows-rows.draft.json` yang dioutputkan sebagai sumber bukti baris internal_acceptance. Host, akun, kunci hanya lewat variabel lingkungan, tidak ditulis ke repositori;
   item antarmuka (layar WebView2, halaman pengaturan, ekspor) tetap perlu dikonfirmasi manusia, di catatan nyatakan "virtual machine" dan versi sistem.
3. **Penguji Pre-release (disarankan)**: kontak penguji yang diotorisasi, memakai materi legal mencatat hasil dan hash paket sesuai matriks wajib tes; satu kalimat "bisa dipakai" tidak cukup menggantikan penerimaan.

Saat lapisan 2 tidak punya bukti, pertahankan **NO-GO**. Memperpanjang periode observasi atau menulis disclaimer tidak bisa menggantikan penerimaan produk Windows; tidak promosi, tidak dorong ke seluruh pengguna.

### 3.3 Setelah Penerimaan Internal Lulus: Beri Label → Pre-release
- [ ] Kirim manifest internal tersamar dan ringkasan yang sudah ditinjau manusia ke cabang bukti independen; pertahankan commit sumber kode yang diterima, identitas build tidak boleh berubah karena pengiriman laporan
- [ ] Jalankan **Internal Acceptance**: SHA sumber kode lengkap, run ID Desktop Build internal, jalur manifest yang sudah dikirim; ia mencocokkan seluruh skenario dual-platform, perbaikan, hash paket saat ini, bukti baru untuk eksekusi baru atau asersi terpengaruh, bukti pewarisan dampak eksekusi asli, waktu, dan peninjauan ulang beridentitas; Internal/Release/Promote semuanya menjalankan gate dari ref dispatch yang sama yang sudah diaudit
- [ ] Setelah Internal Acceptance sukses dan pengguna sudah mengotorisasi versi ini, buat label berannotasi di **commit asli yang diterima**: anotasi harus punya satu baris independen `Internal-Acceptance-Run: RUN_ID`; jangan bump / menggabungkan perubahan setelah penerimaan
- [ ] Dorong label. Desktop Build label akan mencocokkan kembali penerimaan tidak dapat diubah di atas; saat hilang atau commit tidak cocok, blokir pengemasan dan Pre-release
- [ ] CI label tepat, build dual-platform, instal/upgrade dan runtime Windows semuanya hijau; **Provider E2E Gate** (mock wajib lulus; live di label adalah 10 item dibagi 5 penyedia, dijalankan saat Environment `provider-e2e` punya kunci, saat kunci belum dikonfigurasi laporan menyatakan dilewati; saat jendela bergulir belum 20 sampel harus sukses, jangan mengunci karena laju sukses sekali) lulus; Release adalah Pre-release, semua DMG / EXE / wheel / ZIP / updater / tanda tangan / provenance lengkap
- [ ] Cocokkan hash paket build resmi dengan paket internal; paket final tetap harus meninggalkan bukti sesuai matriks wajib tes. Saat terjadi build ulang/ganti paket, jalankan ulang skenario terpengaruh, tidak boleh mengubah waktu catatan paket internal untuk menyamar sebagai penerimaan paket final

Saat ini pembaruan dalam aplikasi dan situs resmi belum mendorong kandidat ini; hanya orang yang mengunduh Pre-release manual yang dapat memasang. Pencocokan dan observasi setelah label adalah gerbang kedua, tidak bisa menggantikan penerimaan produk internal sebelum label.

### 3.4 Periode Observasi (6 jam, versi hotfix dapat dipendekkan ke 4 jam)
- [ ] Sentry: jumlah error / jumlah pengguna terpengaruh versi baru, dibandingkan dengan periode sama versi sebelumnya, tidak ada error berfrekuensi tinggi baru
- [ ] Umpan balik dalam aplikasi (issue `from-app`) tidak muncul massal untuk masalah yang sama
- [ ] Pengguna yang mengunduh Pre-release manual tidak melaporkan S1
- [ ] Dua platform keduanya punya perangkat aktual dan alur selesai; deduplikasi, versi, jumlah sampel, waktu observasi, dan batasan ditulis ke ringkasan, nol event tidak boleh diisi "tidak ada masalah"

### 3.5 Promosi: Dorong ke Semua Orang
- [ ] Actions → **Release Acceptance** → tag, run ID build untuk tag itu, jalur manifest penerimaan tersamar yang sudah dikirim; tunggu sukses
- [ ] Actions → **Promote / Halt Release** → `tag=vX.Y.Z`, `action=promote`, `acceptance_run_id=run ID sukses langkah sebelumnya`
  → versi itu menjadi latest, pembaruan dalam aplikasi mulai mendorong, situs resmi tersinkron
- [ ] Waktu rilis laju sukses: orang yang menjalankan Promote langkah ini, buka GitHub Release versi itu, salin `published_at` (UTC, berbentuk `YYYY-MM-DDTHH:MM:SSZ`). Ke proyek PostHog `450605`, dashboard laju sukses produksi, ganti parameter versi yang bersesuaian di `docs/analytics/success_rate.sql` tiap insight (`{release_1_5_7}` / `{release_1_5_8}` / `{release_1_5_9}`) menjadi `'YYYY-MM-DD HH:MM:SS'`: buang `T` dan `Z`, antara tanggal dan waktu ganti spasi, pertahankan UTC, tambahkan tanda kutip tunggal di luar (baris `released_at_text` untuk versi itu di `version_releases`). Saat waktu rilis belum diperoleh, isi string kosong `''`, event versi ini semuanya dulu tidak dihitung. Jangan menebak tanggal, dan jangan menulis waktu ini kembali ke repositori. 1.5.6 dan versi sebelumnya tidak ada di tabel ini, tidak perlu diisi
- [ ] Perbarui nomor versi dan "apa yang diperbaiki versi ini" di postingan dipin #96
- [ ] Issue yang diperbaiki versi ini: setelah membalas "sudah diperbaiki di vX.Y.Z, silakan upgrade", tutup; issue duplikat digabung ke satu issue pelacakan lalu ditutup bersama
- [ ] Sinkronkan status di bagian atas `HANDOFF.md`

## 4. Hotfix (S1)

1. Cabang dari **tag yang bermasalah**, jangan dari main, menghindari membawa perubahan yang belum divalidasi:
   ```bash
   git switch -c codex/hotfix-1.5.1 v1.5.0
   ```
2. Hanya masukkan perubahan minimum yang memperbaiki satu masalah ini, tambah satu tes regresi yang dapat mereproduksi masalah ini.
3. Review di cabang hotfix; setelah pemeriksaan sumber kode dan CI hijau, siapkan kandidat tanpa label, lebih dahulu selesaikan penerimaan dual-platform internal sesuai 3.2 dan Internal Acceptance, baru sesuai 3.3 beri label di commit yang diterima. Bawa gerbang kualitas/publikasi yang diperlukan, jangan mencampurkan penataan runtime lain.
4. Kelompok perbaikan yang sama **cherry-pick atau gabungkan kembali ke main**, jangan biarkan versi rutin berikutnya membawa masalah itu kembali.
5. Jalankan 3.3 baseline dual-platform dan regresi kali ini + 3.4 observasi (dapat dipendekkan ke 4 jam) + 3.5 Acceptance dan promosi; hotfix tidak melewati skenario penting.

## 5. Versi Buruk Sudah Didorong ke Semua Orang

Dilakukan berurutan:

1. **Hentikan pendarahan, lebih dahulu agar pengguna baru tidak terus upgrade**: Actions → **Promote / Halt Release** → `tag=versi buruk`, `action=halt`, `fallback_tag=versi baik sebelumnya`.
   Versi buruk kembali menjadi Pre-release, versi baik menjadi latest lagi, pembaruan dalam aplikasi dan situs resmi keduanya mundur.
2. **Beri tahu**: di bagian atas isi Release versi buruk dan #96 tuliskan "vX.Y.Z punya masalah yang sudah diketahui: …, mohon tunda upgrade / yang sudah upgrade mohon tunggu vX.Y.Z+1".
3. **Perbaiki ke depan, jangan rollback**: updater Tauri tidak akan menurunkan versi pengguna yang sudah upgrade, hanya dapat menurut bagian 4 merilis versi patch untuk menyelesaikan masalah mereka.
4. **Tutup umpan balik**: issue untuk masalah yang sama digabung ke satu issue pelacakan, setelah versi dipromosikan balas seragam dan tutup.
5. **Satu baris evaluasi**: di CHANGELOG atau `docs/RELEASE_X_Y.md` tuliskan "mengapa kali ini tidak tertahan", dan lengkapi item tes atau smoke pemeriksaan yang bersesuaian, masalah sejenis tidak lagi bocor dari tempat yang sama.

## 6. Yang Jelas Tidak Dilakukan

- Tidak melewati Pre-release langsung dorong ke semua orang, hotfix juga tidak melewati.
- Tidak memberi label saat penerimaan produk internal tidak lulus, dan tidak promosi saat penerimaan paket final tidak lulus; masalah yang ditemukan internal terus diperbaiki di kandidat yang belum dipublikasikan yang sama, tidak mendorong dengan menaikkan nomor versi.
- Tidak memotong ulang tag bernama sama, tidak mengubah empat lokasi nomor versi secara manual (pakai skrip), tidak menulis isi Release secara manual (dibangkitkan dari CHANGELOG).
- Tidak langsung memakai `gh release edit` atau tombol webpage GitHub untuk melewati Acceptance; promote akan memeriksa ulang hash paket dan build saat ini, catatan lama tidak dapat meloloskan paket baru.
- Cabang hotfix tidak menggabungkan fitur baru; hari potong versi tidak menggabungkan fitur baru.

## Menerbitkan autoclip-mcp

Untuk menerbitkan autoclip-mcp, dorong `mcp-v<version>`. **Tiap rilis resmi (`v<version>` Promote to Latest) harus serentak mendorong `mcp-v<version>` yang bersesuaian**, memastikan `uvx autoclip-mcp` di PyPI konsisten dengan versi desktop. Label ini melewati environment `pypi`, hanya mengizinkan deployment dari `mcp-v*`. Filter tag Desktop Build dan alur rilis adalah `v*`, hanya cocok label yang diawali `v`, tidak cocok `mcp-v*`, jadi label desktop `v*` tidak akan diteruskan ke PyPI, dan tidak perlu lagi mengeksklusi `mcp-v*` di alur-alur itu.

Versi PyPI dapat berupa penerbitan post dari versi produk (produk `1.5.7`, paket `1.5.7.post1`), nomor versi desktop tidak perlu ikut diubah. `README.md` harus memuat `<!-- mcp-name: io.github.zhouxiaoka/autoclip-mcp -->`, dan konsisten dengan `name` di `server.json` direktori akar. Setelah mengunggah ke PyPI, pemelihara menjalankan di mesin lokal `mcp-publisher login github` (login perangkat GitHub) dan `mcp-publisher publish`. CI tidak menjalankan `mcp-publisher`.

## File Terkait

| Kegunaan | Lokasi |
|---|---|
| Penyatuan nomor versi + pengguliran CHANGELOG | `scripts/bump_version.py` |
| Entri terpadu kualitas sumber kode | `scripts/quality_gate.py`, `.github/workflows/ci.yml` |
| Skenario lengkap, bukti, dan tanggung jawab | `docs/TESTING_ACCEPTANCE.md`, `AGENTS.md` |
| Validasi penerimaan + bukti Actions | `scripts/release_acceptance.py`, `.github/workflows/release-acceptance.yml` |
| Pembangkitan isi Release | `scripts/release_notes.py` (dipanggil job `release` di `desktop-build.yml`) |
| Penerimaan produk sebelum label | `scripts/internal_acceptance.py`, `.github/workflows/internal-acceptance.yml`; penerimaan sukses diikat ke commit dan hash paket internal |
| Build paralel Pre-release | `.github/workflows/desktop-build.yml` (dipicu tag `v*`; `workflow_dispatch` dapat mencentang satu platform untuk uji build, tidak akan menerbitkan) |
| Menerbitkan autoclip-mcp ke PyPI | `.github/workflows/publish-pypi.yml` (dipicu tag `mcp-v*`, melewati environment `pypi`) |
| Promosi / tarik kembali | `.github/workflows/promote-release.yml` |
| Alamat pembaruan dalam aplikasi | `src-tauri/tauri.conf.json` → `plugins.updater.endpoints` (`releases/latest/download/latest.json`) |
| Skrip pengemasan | `scripts/build_macos_arm.sh`, `scripts/build_windows_x64.sh` |
| Laporan mingguan umpan balik per pekan | `scripts/weekly_digest.py` |
| Status saat ini / yang harus dikerjakan | `HANDOFF.md` |
| Batas bawah waktu rilis laju sukses produksi | `{release_1_5_7}` / `{release_1_5_8}` / `{release_1_5_9}` di `docs/analytics/success_rate.sql`. Orang yang Promote mengisi `published_at` (UTC) dari GitHub Release ke insight PostHog, tidak ditulis kembali ke repositori |
