# Analisis Bisnis AutoClip V2: Implementasi dan Penerimaan (Historis)

> **2026-10-14: halaman ini adalah penjelasan historis, bukan lagi acuan.** Spesifikasi berlaku adalah [analytics/TRACKING_PLAN.md](analytics/TRACKING_PLAN.md). `clips_exported` / `video_imported` / `api_key_configured` sudah dimasukkan ke daftar tidak berlaku; hari penghentian pengiriman lihat spesifikasi §12.

Diperbarui: 2026-09-21. Status: sudah digabung ke v1.3.1. Tes kontrak dan pemeriksaan build lulus; kueri dasbor baru sudah disiapkan; penerimaan PostHog nyata dan baseline konversi bisnis tetap perlu diterima secara independen, tidak dapat disimpulkan dari tes offline.

## 1. Baseline Historis yang Diperoleh

[Dasbor Penerimaan Kesehatan Bisnis dan Pelacakan](https://us.posthog.com/project/450605/dashboard/2117451); [Baseline Historis Tetap](https://us.posthog.com/project/450605/insights/Pc5JOGDb). Mempertahankan My App Dashboard asal.

Waktu: 2026-08-22 00:00 waktu Beijing (termasuk) sampai 2026-09-21 00:00 (tidak termasuk). Ini adalah jumlah distinct_id anonim, tidak mengecualikan pengembangan, contoh, atau instalasi duplikat; tidak sama dengan jumlah orang yang presisi.

| Event Lama | Kali | Perangkat/Identitas Penyimpanan Anonim |
| --- | ---: | ---: |
| app_opened | 1.484 | 721 |
| video_imported | 964 | 400 |
| app_installed | 703 | 703 |
| api_key_configured | 308 | 150 |
| clips_exported | 64 | 18 |
| processing_failed | 43 | 14 |

Event ekspor lama kekurangan jalur seperti ekspor rilis; event impor di skenario tautan hanya berarti diterima. Tidak boleh menganggap 18/400 sebagai laju konversi produksi video nyata; juga tidak boleh menghitung laju kegagalan tugas global dari event kegagalan. Ukuran lama dan baru tidak dirangkai menjadi kurva pertumbuhan kontinu.

Putaran ini juga sudah mengamati event mulai, impor, konfigurasi, dan ekspor lama dengan `app_version=1.3.0` dalam kueri cakupan 7 hari terakhir, menegaskan versi ini punya catatan pelaporan; ini tidak menggantikan penerimaan paket resmi V2.

## 2. Cakupan dan Implementasi Putaran Ini

- `posthog.ts`: event bisnis eksplisit, penanda schema/environment/runtime/entrypoint, isolasi pengecualian SDK, saklar statistik; mematikan DOM autocapture, pengumpulan kinerja otomatis, dan pageleave; mempertahankan event rute halaman ternormalisasi. Perekaman layar tidak diaktifkan.
- `operations.ts`: observasi terpadu permintaan dan penerimaan file, tidak mengubah semantik sukses/gagal API existing. Respons file kosong dihitung kegagalan unduhan.
- `workflow.ts`: daftar observasi tugas lokal berbatas dan deduplikasi event; maksimal 50 item observasi proyek/unduh/ekspor, dipertahankan 7 hari, tiap item maksimal 2.000 ID event terkirim. Penuh atau kedaluwarsa mungkin kehilangan cakupan; tidak boleh dianggap log audit penuh.
- `observer.ts`: saat aplikasi terbuka dan statistik aktif, tiap 15 detik pemeriksaan senyap tugas yang disubmit melalui UI; permintaan berurutan, tiap kali timeout 5 detik. Proyek yang sudah diamati kondisi terminalnya tidak terus dipolling; retry UI berikutnya mendaftarkan ulang. Error jaringan hanya berarti putaran ini tidak teramati; tidak menghasilkan kegagalan tugas palsu.
- `api.ts`: unduhan, penerimaan unduhan Bilibili/YouTube, mulai/retry/restart tahap, uji koneksi model, ekspor rilis, serta unduhan file potongan/kumpulan/rilis semuanya tersambung ke event baru.
- `lifecycle.ts`: saat dinonaktifkan, tidak lagi menulis penanda pelaporan pertama; mendaftarkan versi dan lingkungan untuk event selanjutnya. Arsitektur CPU Mac tidak dapat diandalkan dari UA; ditampilkan unknown.

Latar tidak menambah saluran pengiriman keluar eksternal; karena itu setelah UI ditutup, tidak dilaporkan real-time. Setelah dibuka kembali, dapat mengamati tambahan tugas yang masih ada lokal dan masih dalam window observasi; tugas murni CLI/MCP yang tidak didaftarkan lewat UI ini tidak dihitung dalam cakupan putaran ini. Tugas proyek sama yang dibuat entri lain di server bersama mungkin masuk range observasi; jangan menyebut pandangan ini sebagai atribusi pemrosesan pribadi yang ketat.

Event lama mempertahankan cakupan pemicu asal. `processing_failed` tidak lagi membawa teks pengecualian mentah; mempertahankan tahap dan kode status. Event bisnis baru tidak mengumpulkan URL video mentah, subtitle, nama file, prompt pengguna, kunci, atau pengecualian mentah. Umpan balik yang diajukan sukarela pengguna existing adalah alur independen, tidak digantikan oleh definisi field event ini.

## 3. Ukuran Event Baru

Atribut umum: `schema_version=2`, `analytics_environment=development|production`, `runtime=desktop|web`, `entrypoint=ui`; pendaftaran siklus hidup `app_version/os/arch/app_locale`. Event inisialisasi awal yang belum memperoleh versi mungkin kehilangan versi; perlu diperiksa di dasbor cakupan.

| Event | Definisi Presisi | Atribut Kunci |
| --- | --- | --- |
| import_requested / import_accepted / import_request_failed | Permintaan mulai / API menerima / API menolak atau permintaan gagal | operation_id, source_type, request_duration_ms, error_code |
| import_finished | Byte unduhan sudah diterima, atau tugas unduhan tautan diamati kondisi terminal; bukan transkripsi atau analisis sukses | Unduhan stage=upload_received; tautan import_id; project_id, outcome |
| processing_requested / processing_accepted / processing_request_failed | Pengguna memulai permintaan mulai, retry, atau restart tahap | project_id, operation_id, action, step |
| processing_task_observed | Pertama kali mengamati tugas tipe video_processing yang dibuat baru setelah pendaftaran | project_id, task_id |
| processing_started | Diamati running, atau punya started_at aktual; saat tidak teramati mulai dan tanpa timestamp, tidak dibuat-buat | task_id, occurred_at, time_basis |
| processing_finished | Catatan tugas backend completed / failed / cancelled | task_id, outcome; duration_ms hanya saat timestamp nyata ada |
| publish_export_requested / publish_export_accepted / publish_export_request_failed | Siklus hidup permintaan ekspor rilis | operation_id, project_id, preset, subtitles, title_card |
| publish_export_finished | Job ekspor yang sudah didaftarkan diamati completed / failed | export_id, project_id, outcome |
| media_download_requested / media_download_accepted / media_download_request_failed | Permintaan file, respons Blob non-kosong, kegagalan permintaan/respons kosong | operation_id, project_id, artifact_type, error_code |
| media_download_received | Permintaan unduhan memperoleh Blob non-kosong | Sama seperti di atas, size_bytes; ekspor rilis tambahan export_id |
| provider_test_requested / provider_test_accepted / provider_test_request_failed | Hasil HTTP uji koneksi model | provider, operation_id |
| provider_test_finished | Hasil uji koneksi model dalam respons HTTP | provider, outcome=success\|failed |

**Tiga jenis sukses harus dipisahkan:** tugas backend selesai, byte file diterima, pengguna menganggap fragmen dapat dipakai. `completed` saat ini tidak membuktikan fragmen valid dihasilkan; `media_download_received` tidak membuktikan browser berhasil menulis ke disk, dapat didekode, atau pengguna puas. `export_saved` palsu tidak ditambahkan.

`artifact_type` adalah clip, collection, publish_clip, original. Metrik pengganti nilai hanya menghitung tiga jenis pertama; unduhan film asli dikecualikan. Akses langsung URL file oleh browser biasa dan unduhan bawaan pemutar tidak termasuk cakupan pelacakan API.

Satuan statistik tugas adalah task_id backend, bukan jumlah proyek, juga bukan run bisnis lengkap; satu proyek dapat punya beberapa tugas. Hanya mengamati tugas video_processing yang dibuat setelah waktu pendaftaran, tidak memindai proyek selesai historis. Perlu perangkat dan jam backend pada dasarnya selaras. started_at/completed_at yang hilang di worker lama ditampilkan tidak diketahui; alur yang memakai ulang task_id lama perlu menambah identifikasi attempt terpisah; saat ini tidak dihitung sebagai percobaan baru yang andal.

## 4. Deduplikasi, Privasi, dan Batas Offline

- Event observasi tugas dideduplikasi per ID tugas + jenis event, dengan `$insert_id` stabil; dasbor deduplikasi per task_id. Permintaan dan unduhan membedakan percobaan baru per operation_id.
- Mematikan atau menyalakan ulang statistik mengosongkan daftar observasi, membuat permintaan lama yang sedang berjalan tidak berlaku; tidak memutar ulang operasi selama periode dimatikan hanya karena diaktifkan lagi.
- SDK PostHog menerima penantrean tidak sama dengan server menerima event. Pengiriman offline bergantung SDK; saat ini tidak ada outbox persisten baru yang dapat memastikan penerimaan; keluar tiba-tiba mungkin kehilangan event. Perlu diperiksa dalam penerimaan data paket resmi dan dasbor cakupan; tidak menjanjikan penerimaan sekali yang ketat.
- Job ekspor rilis backend saat ini ada di memori. Job yang tidak dapat dipulihkan setelah restart backend aplikasi tidak dibuat-buat sukses atau gagal; keandalan ujung ke ujung langkah berikut perlu mempersistenkan status job/attempt.
- Pengecualian penyimpanan lokal tidak menghalangi editing. Instalasi ulang atau pembersihan penyimpanan mengubah identitas anonim, status deduplikasi, dan makna mulai pertama.
- Event lingkungan pengembangan masih dapat dipakai untuk debugging, tetapi dasbor bisnis harus menyaring production; tes manual build resmi harus memakai proyek tes terpisah atau penanda tes yang eksplisit, tidak boleh hanya mengandalkan field production untuk mengecualikan.

## 5. Dasbor dan Review Mingguan

Dasbor pertama meletakkan baseline historis, cakupan event, dan sinyal bisnis V2 bersama; lebih dahulu memastikan data dapat dipercaya, baru memecah lebih banyak grafik.

Analisis tersimpan: [Cakupan Versi/Lingkungan 7 Hari Terakhir](https://us.posthog.com/project/450605/insights/9WsQqENK), [Sinyal Bisnis V2 7 Hari Terakhir](https://us.posthog.com/project/450605/insights/MjbdVzZb). Kueri terkait tersimpan di `docs/analytics/coverage.sql` dan `docs/analytics/business_signals.sql`. Kueri V2 putaran ini berhasil dijalankan dan 0 baris — ini status yang diharapkan pada tahap kode belum dirilis.

- **Cakupan:** 7 hari terakhir dihitung per event, schema, lingkungan, versi; periksa field kosong, apakah ukuran lama dan baru dicampur.
- **Sinyal bisnis:** 7 hari terakhir V2 production: kegagalan permintaan, tugas selesai/gagal/dibatalkan, jumlah perangkat menerima file non-kosong. Event observasi memakai waktu kedatangan; observasi tambahan tertunda mungkin lintas hari; tidak dapat disamakan dengan hari eksekusi nyata.
- **Retensi lanjutan:** dengan `media_download_received` pertama sebagai titik awal, menerima lagi file jenis valid di hari kalender lain. Kohort dengan window 7 hari belum penuh tidak dimasukkan ke pembilang; lebih dahulu lihat penghitungan dan umpan balik pengguna.
- **Kualitas:** saat ini masih perlu pengambilan sampel manual. Batch berikutnya menambahkan umpan balik sukarela pengguna dapat dipakai/perlu disesuaikan/tidak dapat dipakai; tidak boleh digantikan skor model.

30 menit tiap minggu hanya memilih satu pertanyaan produk: apakah penghalang terbesar berasal dari konfigurasi model, unduhan materi, pemrosesan latar, atau penggunaan hasil? Mengamati jumlah perangkat dan tugas ukuran versi yang sama sebelum/sesudah perbaikan; tidak menggantikan dengan Star.

## 6. Verifikasi dan Penerimaan Rilis

Pemeriksaan lokal:

```sh
cd frontend
node --test tests/analytics.real-backend.cjs  # perlu lingkungan Python backend (AUTOCLIP_TEST_PYTHON); CI dijalankan oleh backend/tests/test_frontend_real_backend.py
npm run typecheck
npm run lint
npm run build
```

Tes mencakup polling duplikat, pemulihan restart, pengecualian tugas historis, retry tugas baru, pembatalan dan timestamp hilang, saklar dan permintaan dalam perjalanan, pengecualian SDK/penyimpanan, kapasitas antrean, file kosong, field privasi, serta lima jalur pemanggilan unduhan file dalam pembungkus API nyata.

Hasil lokal putaran ini: 10 tes, typecheck, lint, build semuanya lulus. Build masih memberi peringatan ukuran paket besar existing dan pencampuran statis-dinamis Tauri. Tes di atas tidak terhubung ke PostHog nyata, dan belum melakukan penerimaan data perangkat nyata paket instalasi baru.

`.github/workflows/ci.yml` sudah menambahkan satu set tes kontrak analytics yang sama; commit selanjutnya akan berjalan bersama pemeriksaan frontend; putaran ini tidak mendorong atau memicu CI remote.

Sebelum rilis resmi tetap perlu:

1. Mengintegrasikan dengan cabang 1.3 online saat ini dan pekerjaan belum di-commit lain di workspace; checkout lokal tertinggal; tidak dapat langsung dikemas menggantikan versi yang sudah dirilis.
2. Paket rilis Windows/Mac masing-masing menjalankan uji model, unduhan, impor tautan, pemrosesan normal, kegagalan model, retry, ekspor rilis, dan unduhan.
3. Di bawah proyek tes independen atau penanda penerimaan yang eksplisit, membandingkan aksi lokal, status backend, dan event yang diterima PostHog; polling duplikat hanya menghasilkan satu kondisi terminal; statistik dimatikan berarti tidak menerima data.
4. Memastikan paket produksi punya konfigurasi pelaporan; dasbor bisnis mulai mengamati baseline ukuran baru 7—14 hari. Tidak boleh memakai tes unit offline putaran ini untuk mengklaim online sudah tersambung.

Prioritas batch berikutnya: mempersistenkan run/attempt dan job ekspor terpadu, outbox yang dapat dikonfirmasi terkirim (saklar privasi terpadu), penanda validasi rilis, umpan balik ketersediaan, baru memperluas cakupan murni CLI/MCP dan analisis sumber situs resmi. Data warehouse baru tidak diperkenalkan untuk saat ini.
