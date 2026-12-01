# Direktori Repositori dan Kegunaan File Lama

Tanggal pembaruan tidak sama dengan validitas. Untuk menentukan apakah file dapat dihapus, periksa apakah Dockerfile / CI / dokumentasi / kode masih mereferensikan, dan apakah perilaku sesuai dengan implementasi saat ini. Tanggal pemeriksaan ini: 2026-09-30, mencakup entry point root, konfigurasi build, dan dokumentasi instalasi/pengembangan umum; tidak semua dokumen bisnis diperiksa satu per satu.

## Entry Point yang Dipelihara Saat Ini

| Direktori / File | Kegunaan Saat Ini |
| --- | --- |
| `frontend/` | UI bersama Web dan desktop, satu-satunya dependensi Node dan file lock |
| `backend/` | Web, desktop, CLI, MCP, dan pemrosesan transkripsi/edit |
| `src-tauri/` | Host desktop dan konfigurasi Rust; build menggunakan `cargo tauri` |
| `scripts/` | Build, validasi, pemeliharaan komunitas, dan logika manajemen runtime bersama |
| `docs/README.md` | Indeks dokumentasi penggunaan dan pengembangan |
| `requirements.txt` / `pyproject.toml` | Dependensi Python dan entry point paket CLI/MCP, bukan file duplikat |
| `Dockerfile*` / `docker-compose*.yml` | Rute container berbeda untuk Web produksi dan pengembangan sumber |
| `data/` / `logs/` / `uploads/` | Data operasi lokal, bukan dikomitas ke sumber |

## Penanganan File Lama di Screenshot

| File | Hasil Pemeriksaan dan Penanganan |
| --- | --- |
| `docker-entrypoint.sh` | Image produksi masih menggunakan melalui ENTRYPOINT. Dipertahankan, menggunakan inisialisasi database bersama; error Redis dilaporkan secara eksplisit, menghapus peringatan broker "pengganti SQLite" yang palsu. |
| `docker-dev-entrypoint.sh` | Entry point image development ditimpa oleh perintah lain di Compose. Dipertahankan dan dipulihkan sebagai satu-satunya entry point, memperbaiki masalah build ketika sumber tidak disalin sebelum build, `sh` menggunakan `source`, Worker tidak mendukung `--reload`, dll. |
| `docker-start/status/stop.sh` | Implementasi asli hanya mendukung Compose v1, mode development memilih konfigurasi salah, status dan ruang pembersihan tidak akurat. Diubah menjadi perutean kompatibilitas, menggunakan `scripts/runtime/docker.sh` bersama, hanya mengelola proyek yang dipilih. |
| `init_database.py` | Entry point manual masih memiliki Kegunaan, tetapi membangun tabel duplikat dan menampilkan skrip start yang tidak ada. Dipertahankan sebagai entry point inisialisasi bersama, tidak mengubah direktori kerja saat diimpor, gagal mengembalikan nilai non-nol. |
| `status_autoclip.sh` / `stop_autoclip.sh` | Masih digunakan oleh panduan start. Diubah menjadi perutean kompatibilitas, memverifikasi kepemilikan proses checkout saat ini dan waktu pembuatan, tidak lagi melakukan `pkill` global. |
| `start_autoclip.sh` / `quick_start.sh` | Masih diperlukan untuk pengembangan sumber Web. Implementasi dipindahkan ke `scripts/runtime/start.sh`, menggabungkan logika start, entry cepat hanya bertanggung jawab untuk mode background; gagal tidak lagi mengklaim start berhasil. |
| `CONTRIBUTING.md` / `.github/` template komunitas | Entry kontribusi masih perlu dipelihara. Memperbaiki perintah tes dan persyaratan alat sesuai CI saat ini, melengkapi PR template; formulir komunitas tidak lagi bergantung pada versi lama dan daftar penyedia usang. |
| `SECURITY.md` | File asli mengandung email placeholder, CVE palsu, tabel dukungan usang, dan janji yang tidak dipenuhi. Ditulis ulang sebagai kebijakan pemeliharaan dan kontak nyata. |

Mempertahankan nama file agar perintah, bookmark, dan kebiasaan penggunaan yang ada tetap berfungsi; implementasi hanya dipelihara dalam satu tempat. Klien desktop tidak memerlukan pengguna untuk menjalankan skrip manajemen Web ini secara manual.

## File Redundan yang Dihapus

- Root `package.json` / `package-lock.json`: Hanya CLI Tauri 2 RC lama, skrip dan CI saat ini menggunakan Cargo; dependensi Node disatukan di `frontend/`.
- `install_llm_dependencies.py`: SDK telah dimasukkan ke versi tetap `requirements.txt`, installer lama akan mengupgrade tanpa batasan, gagal juga mengembalikan sukses.
- `check_whisper_status.sh` / `scripts/monitor_whisper.py`: Menebak tugas Whisper berdasarkan command line sistem dan secara global mengakhiri proses "duplikat", tidak dapat menyatakan status tugas nyata transkripsi dalam proses saat ini dan subprocess SenseVoice. Status tugas mengikuti halaman proyek dan log pemrosesan.

## Dokumentasi dan Sejarah

- Entry point operasi saat ini: README root, STARTUP_GUIDE, DOCKER, BUILD_GUIDE, RELEASE_CHECKLIST, dan indeks `docs/README.md`.
- Catatan penelitian di `docs/research/`. Catatan pemutaran video pendek 2026-10-09 lihat `docs/research/2026-10-what-drives-views/`.
- QUICK_START_GUIDE, QUICK_REFERENCE, MULTI_LLM_PROVIDER_GUIDE mempertahankan tautan asli, menunjuk ke panduan saat ini, menghindari konflik pemeliharaan duplikat.
- DEVELOPER_GUIDE menghapus alamat template repositori dan rute build yang tidak ada, merujuk entry point pemeliharaan nyata.
- SYSTEM_REBUILD_GUIDE ditandai sebagai catatan troubleshooting sejarah; snapshot lama di bawah HANDOFF, CHANGELOG, dan catatan validasi yang ada dipertahankan sebagai bukti yang dapat dilacak, bukan sebagai langkah operasi saat ini.
- Backup sementara, kunci, model yang diunduh, dan artifact mengikuti [kebijakan arsip](REPOSITORY_ARCHIVE_POLICY.id.md) tetap di luar Git, tidak boleh menghapus data mesin pengguna hanya karena pengaturan ini.

Untuk pembersihan file selanjutnya, pertama perbarui referensi dan verifikasi rute yang terpengaruh, lalu hapus implementasi yang tidak memiliki Kegunaan; jangan hanya menilai berdasarkan label `last year` GitHub.
