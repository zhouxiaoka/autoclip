# Rencana Audit dan Penyelesaian PostHog / Sentry AutoClip 1.4

Tanggal: 2026-09-27; baseline kode: `13d25ad2`. Cakupan: kode sudah dibaca, verifikasi offline dijalankan, dan pemeriksaan read-only terhadap dasbor PostHog dan proyek Sentry existing. Matriks berikut mempertahankan celah saat audit; putaran ini sudah dilaksanakan sesuai daftar; kontrak saat ini, tautan online, dan batasan penerimaan lihat [Catatan Implementasi Monitoring Studio](analytics/STUDIO_MONITORING.md).

## Kesimpulan

Kedua sistem perlu diperbarui, tetapi tidak perlu instal ulang SDK. PostHog menangani penggunaan produk, konversi alur, dan hasil; Sentry menangani pengecualian rekayasa dan pelacakan. Saklar privasi existing, penyaringannya field, release/source maps dipertahankan. Tugas utama adalah mencakup alur Studio yang dipakai, bukan terus menambah event untuk komponen lama yang tidak terjangkau.

## Matriks Cakupan

| Aksi pengguna/tahap | Cakupan Existing | Celah dan Penyesuaian |
| --- | --- | --- |
| Beranda, halaman konfirmasi, editor | Ada event halaman | `routeName` mencatat `/import/:id` dan `/project/:id/studio/:draftId` keduanya sebagai `/other`; perlu menambah nama rute tetap, tidak boleh mengirim ID nyata |
| Impor video | `studio_import_requested/accepted/request_failed` | Tidak membedakan file/YouTube/Bilibili, bawa subtitle atau tidak; accepted hanya penerimaan permintaan, tidak boleh dihitung sebagai keberhasilan unduhan materi atau produksi |
| Rekomendasi selesai | `studio_screen_finished` | Hanya ada recommended/manual_fallback/failed; rekomendasi subtitle normal `mode=local` dihitung manual_fallback. Harusnya mempertahankan ai/local/manual/fallback terpisah, dan merekam enum terbatas ada/tidaknya subtitle yang dapat dipakai |
| Modifikasi skema, identifikasi ulang | Belum disambungkan ke observeStudioOperation | `correctPlan/analyze` tidak punya event hasil permintaan, juga tidak mendaftarkan ulang observasi; pemulihan setelah kegagalan pertama dilaporkan kurang. Tambahkan siklus hidup attempt independen, jangan menganggap plan lama sebagai selesai putaran ini |
| Konfirmasi produksi | `studio_confirm_*` | Tidak punya atribut terbatas jalur subtitle/visual, pilihan content/highlight/promo, rasio otomatis/eksplisit; tidak dapat menilai adopsi kemampuan baru |
| Hasil produksi | `studio_production_finished` | Hanya completed/failed; sorotan sukses tetapi promosi gagal tetap keseluruhan failed, tidak dapat menghitung keberhasilan parsial. Perlu backend menyediakan hasil per-target putaran ini, jumlah kandidat, dan durasi; jangan memperkirakan dari total draf historis |
| Draf dibuka, disimpan, disalin | Tidak ada event bisnis | Tidak tahu apakah pengguna masuk editing, memodifikasi, atau memakai ulang; cukup rekam hasil aksi, jangan rekam setiap ketukan, subtitle, judul, atau prompt |
| Penulisan ulang teks AI | Tidak ada event bisnis | Ada pemanggilan model tambahan tetapi tidak ada ukuran adopsi/kegagalan; rekam hasil permintaan, durasi, klasifikasi error tetap, jangan rekam isi input/output |
| Ekspor render | `studio_export_*` dan finished | Ada loop minimum, tetapi tidak ada jenis produksi, rasio, enum terbatas subtitle/template, durasi render, dan kode error aman |
| Unduh video jadi | Hanya `studio_download_requested` | Kesuksesan/kegagalan simpan desktop keduanya tidak punya event. Simpan native sudah punya hasil balikan, dapat dilaporkan saved/failed; tautan biasa browser hanya dapat melaporkan requested, tidak boleh mengklaim berhasil menulis ke disk |
| Konfigurasi visual dan uji koneksi | Belum disambungkan ke provider_test_* lama | `VisionSettings` memanggil antarmuka langsung; harus membedakan konfigurasi text/vision dan hasil koneksi, jangan mengirim key, base_url, atau string model kustom apa pun |
| Rilis sosial | Mempertahankan kemampuan rilis/ekspor rilis lama | `publish_export` adalah render, bukan keberhasilan unggah ke platform sosial. Perlu memverifikasi terpisah permintaan rilis/penerimaan platform/hasil final; sumber Studio hanya memakai source_type tetap |

## Masalah Implementasi yang Ditegaskan

1. **P1: Celah monitoring pengecualian latar Studio.** `_inspect/_render/_produce_selected` di `backend/services/studio/jobs.py` menangkap pengecualian lalu menyimpan status gagal; banyak yang hanya warning, sebagian hanya menulis JSON. Tidak ada capture_exception eksplisit. Logging Sentry saat ini hanya menerima ERROR, dan before_send membuang log murni tanpa tumpukan pengecualian; tidak dapat mengandalkan "sudah dicatat di log berarti dilaporkan". Pengecualian ini tidak akan naik ke penangan pengecualian global FastAPI. Perlu pelaporan terpadu di batas kegagalan kondisi terminal tugas asinkron; satu kegagalan hanya dilaporkan sekali, menghindari analisis bersama dilaporkan dua kali oleh dua target.
2. **P1: Dasbor bisnis saat ini melewatkan jalur baru.** SQL online `MjbdVzZb` selaras dengan `docs/analytics/business_signals.sql`, daftar IN tidak ada studio_*. Grafik tersebut bahkan jika terus menerima event lama, tidak dapat mewakili penggunaan 1.4. Penjelasan online masih menulis "kode menunggu penerimaan rilis", perlu diperbarui ke status penerimaan aktual.
3. **P1: Pelaporan kurang di titik akhir nilai.** `StudioDownloadLink.tsx` melaporkan requested sebelum simpan native; cabang sukses dan catch tidak punya event hasil. Tidak boleh memakai jumlah klik sebagai jumlah video jadi yang diperoleh pengguna.
4. **P2: Statistik saat ini memiliki klasifikasi salah dan informasi tidak cukup.** Menjalankan WorkflowTracker aktual secara offline, ditegaskan rekomendasi local mendapat manual_fallback, halaman baru mendapat /other; produksi hanya keseluruhan gagal, retry tidak didaftarkan. Event permintaan existing tidak punya asosiasi attempt, kondisi terminal hanya punya outcome; tidak dapat menghitung konversi/durasi level tugas secara andal.
5. **P2: Menambahkan tags Sentry langsung tidak akan berlaku.** before_send backend hanya mempertahankan import_failure untuk pengecualian impor lama yang sudah diklasifikasi; frontend hanya mempertahankan app_locale. Tes offline setelah menambah phase/runtime, hasil saringan backend tidak punya tags. Harus secara seragam memodifikasi "daftar putih enum terbatas", bukan meloloskan context apa pun.
6. **P2: Deru online dan dimensi rilis.** Sudah ditegaskan lewat Sentry ada event backend 1.4.0, tetapi sekaligus ada ConnectionResetError berfrekuensi tinggi. Perlu lebih dahulu membedakan pemutusan koneksi normal klien dari kegagalan bisnis; tidak boleh langsung memblokir semuanya, juga tidak boleh menggunakannya menggantikan laju kegagalan produksi video. environment backend=desktop/web, frontend=production/development; dasbor lintas sisi perlu pemetaan eksplisit; backend perlu melampirkan penanda lingkungan build terkendali.

## Kontrak Event dan Atribut yang Disarankan

Menambah/memperluas `studio_rescreen_*`, `studio_draft_save_*`, `studio_draft_duplicate_*`, `studio_rewrite_*`, `studio_download_saved/failed`, `vision_provider_test_*` dengan nama tetap. Melanjutkan siklus hidup permintaan import/confirm/export existing, menegaskan perbedaan accepted dan finished. Pembukaan halaman dapat memakai rute ternormalisasi, tidak perlu menambah klik setiap tombol secara berulang.

Atribut terbatas: source_type, analysis_mode, goal atau kombinasi target tetap, recommendation_mode, outcome, error_code, duration_ms, jumlah kandidat/draf, aspect, subtitle_enabled, nama template tetap, runtime, app_version, build_environment.

- Hasil produksi multi-target menyimpan kumpulan target `requested/succeeded/failed` per putaran ini; keseluruhan memakai success/partial/failed; tidak mengubah konten pengguna atau strategi eksekusi tugas existing.
- Membedakan durasi eksekusi backend nyata dari durasi observasi pertama UI; jangan memalsukan waktu eksekusi presisi dengan interval polling.
- Retry baru perlu punya batas attempt lokal. Strategi pengiriman existing tidak mengirim ID proyek/plan/tugas nyata; jika perlu funnel tugas lintas tahap yang presisi, rancang ID telemetri acak terpisah dengan siklus hidup pendek dan kontrak yang ditegaskan, jangan diam-diam memakai ulang ID internal. Sebelum asosiasi andal tersedia, hanya sediakan sinyal jumlah event dan jumlah perangkat, jangan mengklaim konversi tugas ujung ke ujung yang presisi.
- Deduplikasi kondisi terminal lokal dan insert_id transmisi perlu dirancang bersama, menghindari pengamatan tambahan saat restart, pengiriman ulang SDK, dan penerimaan ekspor duplikat menyebabkan penghitungan ganda.
- Pakai penanda kontrak Studio versi baru yang independen, misalnya `studio_schema_version=1`; versi original tidak punya atribut ini. Setelah mengubah semantik outcome, jangan dicampur hitung langsung dengan event lama; grafik 1.3 lama dipertahankan sebagai historis.

Sentry disarankan mempertahankan area/phase/analysis_mode/goal/error_code/runtime/build_environment yang sudah tervalidasi enum. Tumpukan error terus disanitasi. Kelompokkan terpisah konfigurasi hilang, pembatalan pengguna, tidak ada kandidat yang cocok, dan pengecualian internal; "tidak ada subtitle" normal tidak seharusnya memicu peringatan insiden rekayasa prioritas tinggi. Lampirkan klasifikasi aman yang sesuai untuk kegagalan simpan/penulisan ulang/unduhan native yang sudah ditangkap frontend, tetapi hindari frontend/backend melaporkan error dua kali untuk satu permintaan.

Tidak menambah isi video/subtitle/prompt, path file, URL sumber, kunci, jawaban model, perekaman layar, atau penangkapan DOM otomatis. Tidak secara default mengaktifkan pelacakan isi sesi AI hanya karena memakai kemampuan visual/LLM. Melanjutkan saklar statistik/crash independen; setelah dimatikan, tugas yang sedang berjalan tidak boleh melapor tambahan.

## Penyusunan Dasbor

1. Pertahankan baseline historis 1.3 existing; untuk 1.4 bangun terpisah tampilan sinyal bisnis/funnel Studio, saring berdasarkan app_version, runtime, versi kontrak.
2. Adopsi kemampuan baru: subtitle/visual, tiap jenis produksi, penyesuaian manual dan penulisan ulang.
3. Kegagalan dan pemulihan: klasifikasi error tetap tiap tahap pra-saringan/produksi/render/unduh serta hasil retry.
4. Titik akhir nilai: render selesai dan simpan desktop selesai dipisah; niat unduh browser menjadi baris tersendiri. Unggah rilis menjadi baris tersendiri.
5. Kesehatan rekayasa Sentry: regresi versi, pengecualian latar yang tidak terduga, distribusi tahap; masalah konfigurasi umum dan deru koneksi berfrekuensi tinggi menjadi baris tersendiri.
6. Kekurangan akibat UI ditutup, TTL/kapasitas daftar observasi, dan saklar statistik dimatikan tetap dinyatakan eksplisit; tidak menerima event tidak sama dengan tidak digunakan.

## Prioritas Implementasi dan Penerimaan

**Batch pertama: lengkapi visibilitas.** Pelaporan aman error latar Studio dan daftar putih, hasil simpan desktop, pendaftaran retry, klasifikasi rekomendasi local, dan rute ternormalisasi; sekaligus siapkan kueri dasbor versi baru.

**Batch kedua: lengkapi metrik keputusan.** Jalur analisis/target/keberhasilan parsial putaran ini, editing/penulisan ulang/pengaturan model visual, serta jalur rilis sosial.

**Batch ketiga: penerimaan paket resmi.** Build produksi yang sama, di bawah penanda tes yang ditegaskan, bandingkan operasi dengan penerimaan aktual dua platform: impor normal, model hilang, kegagalan jaringan, keberhasilan parsial, retry, editing, ekspor, simpan native sukses/gagal; polling duplikat dan restart hanya menghasilkan jumlah yang benar, setelah privasi dimatikan tidak menerima data. macOS diverifikasi dahulu; cakupan perangkat Windows nyata masih perlu ditindaklanjuti secara eksplisit.

Progres implementasi: event Studio, penangkapan error latar, daftar putih label Sentry, dan grafik PostHog versi baru sudah diperbarui; penerimaan dua platform terverifikasi lewat aplikasi terisolasi nyata. Paket baru tidak dirilis, aturan notifikasi tidak diubah, penerimaan paket resmi dua platform native masih menunggu selesai; detail lihat catatan implementasi.
