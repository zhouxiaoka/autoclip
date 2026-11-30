# Tinjauan Sistematis Sistem Analisis Data AutoClip

Tanggal: 2026-09-29. Baseline kode: lokal `b7f7e11b`, cabang `feat/settings-ai-unified`; workspace memuat perubahan belum terkirim dari tugas lain. Putaran ini hanya menambah bahan tinjauan, tidak mengubah kode produk, dashboard online, atau aturan notifikasi.

## Kesimpulan

Sistem existing sudah punya perlindungan privasi yang didesain serius, pelapisan event, deduplikasi parsial, klasifikasi error, dan tes otomasi. Masalahnya bukan "sama sekali tidak ada statistik", melainkan saat ini utamanya baru **sistem pemantauan sinyal pemakaian dan kegagalan engineering**, belum cukup mendukung keputusan produk "di mana pengguna baru berhenti (churn), perubahan apa yang meningkatkan produksi pertama, apakah pengguna terus mendapat nilai".

"Rasa ber-patch" berasal dari tiga tempat: alur lama dan Studio masing-masing membentuk kontrak; hasil bergantung observasi frontend bukan catatan eksekusi yang dipersistensikan; definisi metrik, status rilis online, dashboard, dan dokumen tidak punya siklus hidup terpadu. Menambah event secara sporadis terus akan memperlebar perbedaan-perbedaan ini.

Pertanyaan bisnis yang paling dulu harus dijawab: di antara perangkat baru yang teramati, berapa yang dalam batas waktu dengan materi miliknya sendiri berhasil mendapat video jadi pertama; kegagalan terjadi di langkah mana; setelah sukses, apakah produksi dilakukan lagi. Star, pertanyaan sponsor, dan data penyebaran sebagai metrik hasil independen, tidak bisa menggantikan loop tertutup ini.

## Cakupan dan Batas Verifikasi

- Membaca: seluruh rantai analytics frontend, integrasi API/unduhan/publikasi Studio, pengaturan dan siklus hidup, penulisan status Sentry dan Studio backend, SQL, laporan mingguan umpan balik, dan dokumen monitoring existing.
- Online hanya-baca: dashboard Studio PostHog; agregasi Sentry 7 hari terakhir per proyek/lingkungan/versi dan per Issue; satu stack Issue berfrekuensi tinggi.
- Menjalankan: 36 tes terkait frontend lulus; tiga reproduksi offline independen berlaku. Tes Sentry backend tidak berjalan sukses karena `.venv` saat ini tidak punya pytest; tidak memasang dependensi atau memakai angka lulus dari dokumen lama.
- Belum diverifikasi: seluruh dashboard PostHog historis, konfigurasi retensi server, pengiriman alert, rantai produksi sukses nyata tiap paket instalasi resmi, volume pemakaian aktual CLI/MCP. Tidak memakai sumber kode lokal untuk menduga versi yang dirilis pasti memuat kemampuan ini.

## Bukti Online

1. Grafik bisnis "kontrak baru·produksi" di [dashboard Studio](https://us.posthog.com/project/450605/dashboard/2140564) tidak menunjukkan baris cocok; grafik validation punya 10 kelompok catatan termasuk impor, konfirmasi, saringan, dan kegagalan produksi. Penjelasan dashboard masih menulis "2026-09-27…belum dirilis". Ini hanya membuktikan tidak ada catatan produksi yang diterima di bawah kueri itu, tidak membuktikan tidak ada yang memakai Studio, dan tidak bisa hanya dari ini menentukan apakah belum dirilis, tidak ada trafik, atau telemetri rusak.
2. Sentry 7 hari terakhir: event error beberapa versi backend memakai lingkungan `desktop`; lingkungan frontend memakai production/development, backend acceptance memakai web. Makna environment yang sama nama di frontend dan backend memang berbeda.
3. Stack sampel [PYTHON-FASTAPI-4](https://autoclip-ts.sentry.io/issues/PYTHON-FASTAPI-4) berasal dari `get_processing_status` → kegagalan pembuatan direktori konfigurasi. Ini menunjukkan kueri status juga berulang-ulang memicu error; saat informasi korelasi tidak dieksekusi, jumlah event tidak boleh dianggap jumlah kegagalan produksi. Users Impacted=0 yang ditampilkan Issue juga tidak boleh dianggap dampak nol, karena tidak ada penyebut identitas pengguna yang andal.

Yang di atas adalah snapshot saat kueri, jendela bergulir akan berubah bila dikueri ulang. [Entri kueri agregasi Sentry](https://autoclip-ts.sentry.io/explore/discover/homepage/?dataset=errors&queryDataset=error-events&field=project&field=environment&field=release&field=count%28%29&sort=-count%28%29&statsPeriod=7d&mode=aggregate&yAxis=count%28%29). Laporan ini tidak menyimpan isi umpan balik, email, informasi geografis pengguna, identitas event mentah, atau kredensial.

## Temuan dan Prioritas

### F1 · P1: Studio Tidak Bisa Menyambung Satu Impor, Produksi, Ekspor, dan Pengantaran yang Sama

Bukti: event permintaan di `frontend/src/analytics/studio.ts:7` tidak punya operation ID; whitelist di `workflow.ts:8` tidak menerima medan korelasi eksekusi; `workflow.ts:128` hanya punya token deduplikasi per watch; tiap tahap mulai `features/studio/api.ts:18` terdaftar independen.

Alur lama punya pengidentifikasi operation/proyek/tugas/ekspor, Studio sengaja memakai kontrak privasi hanya-medan-agregat. ID perangkat dapat mendukung funnel perilaku perangkat kasar, tetapi saat perangkat yang sama memproses dua video sekaligus, retry, ekspor berulang, tidak bisa membuktikan tiap langkah milik satu alur yang sama. Kegunaan `$insert_id` adalah deduplikasi, bukan korelasi bisnis lintas tahap.

Dampak: tidak bisa menghitung andal konversi sumber→video jadi, laju sukses tiap produksi, laju pemulihan retry; membagi sederhana finished/accepted atau dua jumlah perangkat akan menghasilkan interpretasi salah.

Saran: definisikan `flow_id`, `attempt_id`, `operation_id`, `artifact_id` acak tanpa konten, petakan ke ID internal lokal. Satu tujuan pengguna mempertahankan flow, retry membuat attempt baru, polling berulang memakai ulang event ID. Simpan berulang video jadi yang sama tidak menambah jumlah video jadi. Jika memperluas kontrak eksternal saat ini, harus serentak memperbarui whitelist medan, penjelasan privasi, tes, dan versi; tidak boleh diam-diam mengunggah ID proyek internal atau sidik jari materi.

### F2 · P1: Hasil Berasal dari Snapshot yang Dapat Berubah, Ada Pengatribusian Tahap Salah dan Kehilangan Status Akhir

Bukti: `workflow.ts:144–154`; `backend/services/studio/jobs.py:248,288,388`.

- watch studio-screen yang belum ter-setel hanya melihat analysis.status=failed sudah melaporkan kegagalan saringan, tidak memvalidasi kegagalan itu milik screening atau production. Reproduksi offline: beri ia snapshot kegagalan production/llm_not_configured, didapat studio_screen_finished/failed.
- watch production harus cocok dengan plan.id saat ini. Jika status akhir produksi lama belum teramati, ronde saringan baru sudah mengganti plan, watch lama tidak dapat memulihkan hasil. Di reproduksi offline ia tetap tidak ter-setel.
- `observeStudioWorkspace` existing dapat mengamati hasil tepat waktu saat pembacaan halaman reguler, dan mencegah respons lama meng-setel watch baru. Ini perlindungan valid, tetapi bukan sejarah eksekusi yang tidak dapat diubah, tidak dapat menutupi snapshot terlewat, kemajuan dari klien lain, dan semacamnya.

Saran: jangka pendek validasi phase dan attempt; jangka panjang biarkan backend mempertahankan ringkasan status akhir yang tidak dapat diubah untuk tiap eksekusi. Frontend membaca ringkasan untuk melapor ulang, tidak menduga sejarah dari "status halaman saat ini". Hasil yang hilang ditandai unknown, tidak boleh dilengkapi jadi failed atau completed.

### F3 · P1: Penutupan Statistik Mengalami Kegagalan Lapisan Aplikasi Saat "Penyimpanan Dapat Dibaca, Tidak Dapat Ditulis"

Bukti: `posthog.ts:49–55,102–115`. setAnalyticsEnabled menulis override memori, tetapi isAnalyticsEnabled hanya menggunakannya saat pembacaan melempar error.

Reproduksi: getItem mengembalikan nilai lama/null, setItem gagal karena kuota dan sebagainya; setelah menjalankan setAnalyticsEnabled(false), isAnalyticsEnabled() masih true. Observasi workflow dan gerbang pengumpulan lapisan aplikasi karenanya tidak ditutup andal.

Cakupan: sudah diverifikasi penilaian lapisan aplikasi salah; tidak membuktikan SDK nyata pasti terus terhubung. opt_out_capturing SDK adalah lapisan pertahanan independen, tidak bisa memakai tes stub untuk menyatakan kebocoran data nyata.

Saran: konsisten dengan `desktop/sentry.ts:13`, lebih dahulu memakai override memori. Tutupi empat jenis tes: "baca dan tulis keduanya gagal", "hanya tulis gagal", "nilai lama aktif/nonaktif", "saat perpindahan permintaan masih dalam perjalanan".

### F4 · P1: Cakupan Observasi Tak Diketahui, Tidak Boleh Menganggap Tidak Teramati = Tidak Terjadi

Bukti: `observer.ts:15` hanya mengamati kerja yang terdaftar di UI; interval polling 15 detik, permintaan satu per satu, maksimal 5 detik per permintaan; `workflow.ts:5,96` maksimal 50 entri, dipertahankan 7 hari, dihapus senyap; `workflow.ts:128` mencatat seen segera setelah SDK menerima capture.

Menutup jendela, tidak menyetujui statistik, operasi CLI/MCP yang tidak terdaftar, observasi kedaluwarsa, dan server tak terjangkau semuanya bisa membentuk celah. Yang disimpan localStorage adalah watch dan seen, bukan log hasil bisnis yang sudah dikonfirmasi remote. SDK menerima antrean tidak sama dengan PostHog sudah menerima. Dokumen existing sudah menyatakan batasan ini, tidak boleh dikemas sebagai jaminan keandalan jaringan baru.

Saran: lebih dahulu membangun dashboard kelengkapan "di antara attempt yang terdaftar dan matang, berapa yang berstatus akhir / masih berjalan / tidak diketahui". Kemudian menambah log hasil lokal terbatas dan mekanisme pelaporan ulang, menjamin idempoten dan tidak mengirim data telusur balik setelah statistik ditutup. Cakupan wewenang backend lokal desktop dan backend remote browser perlu didesain terpisah; tidak boleh demi melengkapi data CLI secara default membuka pengumpulan independen backend.

### F5 · P1: Aktivasi, Pengantaran Sukses, dan Kualitas Produksi Kekurangan Definisi Independen

Bukti: `lifecycle.ts:103` app_installed sebenarnya adalah mulai pertama yang teramati di ruang simpan itu; `studio.ts:31–57` browser hanya punya niat unduhan, native yang punya saved; `docs/analytics/studio_results.sql` menghitung event/perangkat dan rata-rata durasi eksekusi.

Tidak ada kohort produksi pertama terpadu, jendela matang, pengecualian materi contoh, standar produksi ulang, dan penerimaan kualitas. Alur lama menerima Blob tak kosong, render Studio selesai, simpan native sukses, browser klik unduhan, adalah empat bukti yang berbeda. Memproduksi kandidat result_count juga tidak sama dengan jumlah video jadi yang akhirnya diterima pengguna.

Saran: pisahkan "hasil berhasil" "pengantaran dikonfirmasi" "diakui pengguna"; simpan browser yang tidak diketahui jangan digabung ke laju sukses simpan desktop. Pakai perangkat sebagai satuan teramati saat ini, nyatakan jelas bukan orang alami. Kualitas lebih dahulu pakai tinjauan manual sampel tetap dan sedikit umpan balik aktif, jangan buru-buru menganggap penilaian otomatis sebagai kualitas nyata.

### F6 · P2: Lingkungan, Dimensi, Penyebut Sistem Diagnostik dan Analisis Produk Tidak Konsisten

Bukti: `desktop/sentry.ts:44,57`, `backend/core/sentry_setup.py:179`, `analytics/lifecycle.ts:89`, `analytics/feedbackDraft.ts:78`.

- Environment Sentry frontend=production/development, backend=desktop/web; backend tambahan punya build_environment, tetapi event lama/non-Studio status retensinya perlu dilihat terpisah.
- Whitelist Sentry frontend tidak punya penanda os/arch/runtime/validation, OS/arch analisis produk lagi utamanya bergantung pendaftaran asinkron siklus hidup. Tidak bisa secara alami dirangkai jadi "laju kegagalan produksi Windows versi tertentu".
- Pengiriman aktif umpan balik lewat capture independen, medan tidak punya schema/environment terpadu; setelah tidak bisa memakai kueri cakupan yang sama dengan event bisnis, tidak boleh langsung menilai umpan balik tanpa schema sebagai telemetri rusak.
- Error permintaan umumnya diturunkan jadi http_XXX/unknown, kekurangan klasifikasi bisnis stabil; backend sudah punya kode gagal terkontrol yang cukup rinci, tetapi kontrak kedua sisi tidak terpadu.

Saran: satukan envelope terkontrol: lingkungan, sisi berjalan, entri, versi, sistem, versi kontrak; pertahankan pemetaan migrasi medan lama. PostHog mengukur hasil bisnis, Sentry menyelidiki anomali engineering, kotak masuk umpan balik menangani teks aktif. Penyebut laju gagal berasal dari kontrak eksekusi, bukan count Sentry. Penyelidikan lintas sistem bila perlu korelasi, hanya pakai penanda attempt terkontrol, jangan mengirim isi mentah.

### F7 · P2: Laporan Condong "Inventaris Event", Kekurangan Lapisan Metrik untuk Keputusan

Bukti: `docs/analytics/studio_business.sql`, `studio_adoption.sql`, `studio_results.sql` dihitung agregat 7 hari terakhir, hasil LIMIT 100; yang terakhir hanya rata-rata durasi eksekusi. `scripts/weekly_digest.py:154` adalah ringkasan umpan balik, maksimal membaca 300 entri, bukan laporan mingguan bisnis produk.

Dampak: nilai rata-rata tidak bisa menjelaskan ekor penantian; durasi eksekusi tidak termasuk antrean dan penantian pengguna; waktu kedatangan tidak sama dengan waktu kejadian aktual; penetrasi versi baru, proporsi hasil tidak diketahui, keberhasilan pertama, dan pemakaian ulang tidak tersambung menjadi entri tinjauan tetap. Tabel terpotong juga tidak cocok untuk dijumlahkan manual sebagai metrik penuh.

Saran: lebih dahulu buat tiga dashboard keputusan: aktivasi dan pemakaian ulang, keandalan tugas, kesehatan telemetri. Tiap item menampilkan jumlah sampel, cakupan kontrak/versi, penyebut, jendela matang, jumlah tidak diketahui, dan waktu pengumpulan. Durasi dari materi ke video jadi dan durasi eksekusi latar belakang dilihat terpisah p50/p90, jangan segera diperluas jadi sistem BI yang besar.

### F8 · P2: Rilis, Dokumen, dan Verifikasi Kekurangan Satu Daftar Penerimaan yang Sama

Bukti: `docs/ANALYTICS.md`, `ANALYTICS_V2.md`, `TELEMETRY_AUDIT_1_4.md`, `analytics/STUDIO_MONITORING.md` mempertahankan tahap historis dan status rilis yang berbeda; online masih ada penjelasan "belum dirilis". CI existing punya tes terkait, dan kali ini 36 item lulus, tetapi ini tidak sama dengan penerimaan pengumpulan data produksi paket resmi lulus.

Saran: bangun indeks tunggal, laporan historis dipertahankan dan ditandai baseline, jangan terus menulis status saat ini yang saling bertentangan. Tiap rilis mendaftarkan commit→versi paket instalasi→versi kontrak→event yang diharapkan→pengumpulan data aktual→entri dashboard; penerimaan setidaknya memuat produksi sukses, gagal terkontrol, retry, pemulihan restart, penutupan privasi. Batas retensi data sudah ditulis di dokumen, tetapi verifikasi konfigurasi backend belum selesai; kali ini juga tidak diverifikasi, tidak membuat kesimpulan kepatuhan.

## Kamus Metrik Minimum yang Disarankan Diadopsi

Berikut adalah standar yang masih menunggu implementasi, tidak boleh dipaksa dihitung dengan data historis saat ini.

| Metrik | Definisi dan Batas | Pertanyaan yang Dijawab |
|---|---|---|
| Jumlah perangkat pengantaran nyata pertama | Pengantaran terkonfirmasi yang pertama kali dihasilkan dari materi sendiri; deduplikasi per perangkat, hapus contoh/penerimaan | Berapa pengguna baru yang benar-benar dibantu proyek per minggu |
| Laju aktivasi 7 hari | Dari kohort mulai pertama yang teramati, proporsi perangkat yang pengantaran nyata pertamanya dalam 7 hari; hanya masukkan kohort yang sudah penuh 7 hari | Apakah pengalaman pemakaian pertama membaik |
| Laju sukses percobaan pertama | Proporsi attempt pertama tiap flow yang berhasil menghasilkan; partial, unknown dicantumkan terpisah | Apakah perlu mengandalkan retry untuk menyelesaikan |
| Laju pemulihan retry | Dari flow yang pertama gagal dan memulai retry, proporsi yang akhirnya sukses; jendela observasi tetap | Apakah mekanisme retry punya nilai |
| Cakupan status akhir tugas | Dari attempt accepted yang matang, proporsi yang punya status akhir jelas; tidak boleh menganggap yang masih berjalan sebagai hilang | Apakah data cukup mendukung penilaian laju sukses |
| Durasi pengantaran pertama | p50/p90 dari mulai pertama ke pengantaran nyata pertama; cantumkan terpisah durasi dari impor ke pengantaran | Tahap mana yang memakan waktu: konfigurasi, pemrosesan, atau unduhan |
| Laju produksi ulang 7 hari | Dalam 7 hari setelah pengantaran nyata pertama, proporsi perangkat yang flow berbeda mengantar lagi; kohort matang | Apakah setelah mendapat nilai, kembali memakai |
| Kualitas produksi | Kelengkapan batas set materi tetap, akurasi subtitle, komposisi, suara, ritme; dipadukan umpan balik sukarela "langsung dapat dirilis/perlu diubah/tak dapat dipakai" | Apakah output cukup baik, bukan sekadar file dihasilkan |
| Efek entri sponsor | Klik, simpan konfigurasi, koneksi sukses, produksi sukses memakai Provider terkontrol yang bersangkutan masing-masing dihitung | Apakah entri membantu konfigurasi dan produksi |

Klik tautan registrasi sponsor tidak membuktikan registrasi atau pembayaran eksternal; simpan konfigurasi lokal tidak sama dengan koneksi dapat dipakai. Kali ini sudah melihat sponsor_link_opened, api_key_configured, provider_test_finished, disarankan dipakai ulang dan diseragamkan standarnya, bukan menambah satu set lagi. Onboarding contoh sukses dicantumkan terpisah sebagai efek pemanduan, tidak boleh menaikkan laju aktivasi materi nyata.

## Struktur Tujuan Minimum

```text
Operasi pengguna → flow / attempt → ringkasan hasil tidak dapat diubah backend → lapisan adaptasi pengumpulan terkontrol lokal
                                             ├→ PostHog: hasil bisnis dan sinyal kesehatan
                                             └→ Sentry: anomali engineering terkontrol
Umpan balik aktif → kontrak umpan balik independen → kotak masuk / umpan balik publik yang dikirim pengguna secara eksplisit
Kontrak + kamus metrik → SQL ter-versi → tiga dashboard keputusan → tinjauan satu halaman tiap minggu
```

Status bisnis lebih dahulu hadir andal di lokal, baru dikumpulkan sesuai cakupan persetujuan. Prioritas memakai ulang penyimpanan status/SDK saat ini, tidak lebih dahulu membangun database baru, antrean pesan, atau platform log penuh. Pertahankan waktu kejadian dan waktu observasi; ID eksekusi internal dan ID korelasi acak eksternal dipisahkan. Semua metrik perilaku perlu menyatakan hanya mencakup sampel yang pengumpulannya diaktifkan dan berhasil terkirim, tidak boleh diekstrapolasi ke seluruh pengguna.

## Urutan Implementasi dan Penerimaan yang Disarankan

1. **Lebih dahulu menghentikan interpretasi salah dan cacat spesifik.** Perbaiki F3; perbaiki validasi tahap F2; dashboard existing menyatakan eksplisit "sinyal pemakaian/cakupan tidak diketahui"; seragamkan status rilis saat ini. Penerimaan: regresi batas baru lulus, makna event lama tidak berubah.
2. **Menyelesaikan satu penampang vertikal Studio yang dapat loop tertutup.** Hanya lakukan "impor materi sendiri→produksi→ekspor→konfirmasi simpan desktop"; seragamkan flow/attempt/artifact dan sejarah hasil minimum. Penerimaan: dua materi konkuren tidak mencampur rantai, simpan berulang tidak menambah hasil produksi, retry dapat dibedakan, restart dapat pulih, statistik ditutup tidak memutar ulang.
3. **Menjalankan kamus metrik dan tiga dashboard.** Lebih dahulu jalankan cakupan dan jumlah sampel, baru aktifkan bertahap aktivasi/pemakaian ulang. Penerimaan: dapat memakai satu set sampel sintetis yang diketahui untuk mencocokkan tiap pembilang dan penyebut; saat produksi tidak punya sampel, tampilkan eksplisit tidak ada data, tidak tampilkan laju sukses 0%.
4. **Melengkapi pemanduan, Provider, dan umpan balik kualitas.** Bedakan contoh dan materi nyata; hubungkan tes konfigurasi dengan keberhasilan pertama aktual; tetapkan sedikit sampel video sebagai baseline kualitas produksi.
5. **Baru menangani keandalan jangka panjang dan entri lain.** Pelaporan ulang terbatas, desain wewenang CLI/MCP, lebih banyak platform, dan atribusi sponsor didorong sesuai celah aktual. Jangan menjadikan seluruh platform data sebagai prasyarat perbaikan stabilitas saat ini.

Dengan keterlibatan terbatas per minggu, hal di atas harus dipecah menjadi perubahan kecil independen yang dapat diterima. Yang paling dulu diantar adalah "satu metrik produksi pertama yang dapat dipercaya", bukan lebih banyak event atau lebih banyak dashboard.

## Bahan Dapat Diverifikasi Ulang Putaran Ini

- Perintah regresi: `node --test frontend/tests/analytics.test.cjs frontend/tests/studio-native-download.test.cjs frontend/tests/sentry-build.test.cjs frontend/tests/feedback-draft.test.cjs`, 36/36 lulus.
- Percobaan backend: `.venv/bin/python -m pytest backend/tests/test_sentry_setup.py -q`, lingkungan kekurangan pytest, tes tidak dieksekusi.
- Reproduksi independen: `node docs/evidence/analytics-review-repro-20260929.cjs`. Ia memuat sumber TypeScript nyata dan mengisolasi jaringan/penyimpanan, memverifikasi cacat F2/F3 saat ini; setelah diperbaiki, asersi "mengkonfirmasi cacat ada" ini harus diubah menjadi asersi perilaku benar dalam regresi formal.
