# Progres Refaktor Hasil Video Cepat

Catatan ini diperbarui setiap kali paket kerja independen selesai. Cabang kerja: `worktree-project-diagnosis`. Rencana utama: [Rencana Refaktor Hasil Video Cepat dan Strategi Platform](../../../../.claude/plans/nifty-purring-hejlsberg.md).

## Paket 1: registry Strategi Platform dan Kompatibilitas Preset Lama

Status: selesai, menunggu penggabungan.

### Konten yang Selesai

- Menambahkan `backend/services/platform_strategy.py` sebagai satu-satunya sumber strategi output platform.
- Mendefinisikan strategi untuk Douyin, TikTok, Instagram Reels, YouTube Shorts, video panjang YouTube, Bilibili, Xiaohongshu, dan original.
- Membedakan `youtube_shorts` dan `youtube_long` secara jelas: keduanya dapat berbagi kemampuan transmisi YouTube, tetapi rasio bingkai, durasi, dan strategi visualnya berbeda.
- `PRESETS` lama di `backend/services/publish_export.py` diubah menjadi proyeksi kompatibilitas registry, mempertahankan kunci `douyin`, `xiaohongshu`, `shorts`, `bilibili`, `original` yang sudah ada.
- Penentuan preset default lama di `backend/services/upload_post_publisher.py` diubah menjadi membaca registry, tidak lagi memelihara aturan "platform layar vertikal" kedua.
- Menambahkan `GET /studio/platform-strategies` untuk dibaca pemilih platform halaman depan berikutnya sebagai ringkasan strategi yang terkendali.
- Menambahkan tes unit registry dan tes regresi API Studio.

### Sudah Diverifikasi

```text
/Users/zhoukk/autoclip/venv/bin/pytest \
  backend/tests/test_platform_strategy.py \
  backend/tests/test_publish_export.py \
  backend/tests/test_upload_post_publisher.py \
  backend/tests/test_studio.py -q

124 passed in 72.35s
```

```text
/Users/zhoukk/autoclip/venv/bin/ruff check \
  backend/services/platform_strategy.py \
  backend/tests/test_platform_strategy.py

All checks passed
```

### Batas Kompatibilitas

- Tidak mengubah halaman depan, impor, halaman konfirmasi Studio, atau perilaku rendering.
- Permintaan publikasi sejarah yang tidak menentukan strategi, mempertahankan perilaku lama: jika memuat target layar vertikal Upload-Post default `shorts`, selain itu original; Bilibili terpisah sebagai strategi layar horizontal.
- Tidak menambahkan akun, kredit, publikasi otomatis, atau outro bermerek.

### Paket Berikutnya

Kontrak data Studio v2 dan orkestrasi otomatis: setelah impor memilih platform, otomatis menyelesaikan pemahaman, pembuatan draf kandidat, dan rendering, halaman hasil langsung menampilkan OutputVariant; proyek `awaiting_confirmation` lama tetap kompatibel dengan alur asli.

### Risiko Utama

- Saat ini registry hanya menyelaraskan "definisi aturan", sistem publikasi belum melakukan pengelompokkan unduhan per OutputVariant yang berbeda.
- Persyaratan 3 menit ke atas untuk `youtube_long` adalah ambang lunak kelayakan konten, tidak bisa ditangani dengan pemotongan atau pengisian di lapisan ekspor; perlu diimplementasikan di lapisan pembuatan kandidat.
- Orkestrasi otomatis berikutnya harus menjamin satu permintaan multi-platform hanya melakukan satu kali pemahaman, dan kegagalan satu variant tidak menimpa hasil yang sudah selesai.

## Paket 2A: Kontrak Data Studio v2 dan Status Kompatibel

Status: selesai, menunggu penggabungan.

### Konten yang Selesai

- `ImportOptions` menambahkan `platforms` yang dinormalisasi, `auto_start` eksplisit, dan `BrandingOptions`.
- Menambahkan tipe `OutputVariant` dan `AppendPlatformsRequest`, menyiapkan kontrak untuk versi pengantaran tak berubah dan API tambah platform berikutnya.
- `/studio/import` menerima preferensi platform, auto-start, dan outro bermerek, dan menulis hasil normalisasi ke pengaturan proyek dan workspace Studio.
- workspace impor baru menulis `schema_version=2`, `generation`, dan `output_variants` kosong; workspace sejarah saat dibaca mengisi medan default secara malas, tanpa migrasi paksa.
- Tetap mempertahankan nilai default `auto_start=false`, setelah penyaringan selesai tetap masuk alur `awaiting_confirmation` lama; `generation.status` disinkronkan dengan status lama tersebut.
- Memperbaiki kesalahan closure anomali Python pada jalur gagal `jobs._analyze()`: pesan kesalahan dan diagnostik dibekukan dalam ruang lingkup anomali, menjamin status gagal dapat dipersistensi.

### Sudah Diverifikasi

```text
/Users/zhoukk/autoclip/venv/bin/pytest \
  backend/tests/test_smart_import.py \
  backend/tests/test_studio.py \
  backend/tests/test_platform_strategy.py -q

154 passed in 84.65s
```

### Paket Berikutnya

Paket 2B: hanya ketika klien baru di halaman depan secara eksplisit mengirim `auto_start=true`, otomatis dari penyaringan masuk ke pemahaman, draf kandidat, variant platform, dan rendering. Perlu menambahkan status agregat output variant, percobaan ulang per versi, dan regresi kompatibilitas alur konfirmasi sejarah.

### Risiko Utama

- `OutputVariant` saat ini hanya kontrak data, belum terkait render job atau kartu hasil yang terlihat pengguna, tidak boleh mengekspos "tambah platform" terlalu dini di API/UI.
- Jalur otomatis harus memecah pemahaman, produksi, dan rendering menjadi tahap yang dapat dipulihkan, tidak boleh melaporkan salah satu interupsi executor sebagai kegagalan semua hasil.
- Multi-platform harus berbagi hasil pemahaman; perbedaan platform hanya muncul pada tahap turunan draf dan rendering.

## Paket 2B-Backend: Produksi Otomatis, Variant Platform, dan Agregasi Status Akhir

Status: selesai, menunggu penggabungan.

### Konten yang Selesai

- Hanya ketika permintaan impor secara eksplisit mengirim `auto_start=true`, setelah penyaringan selesai langsung masuk produksi otomatis; klien lama tetap berhenti di `awaiting_confirmation`.
- Jalur otomatis mengubah kandidat satu kali pemahaman subtitle/visual menjadi draf per platform independen dan `OutputVariant`, serta otomatis mengirim render job Studio yang sudah ada.
- Setiap variant memakai ID draf dan revisi independen, menghindari beberapa platform berbagi snapshot yang dapat diedit atau status percobaan ulang.
- Jalur otomatis menerapkan rasio bingkai, tata letak, gaya subtitle, gaya judul, dan nilai default animasi sesuai strategi.
- Untuk strategi konten panjang seperti video panjang YouTube, ketika kandidat di bawah ambang lunak tidak dirender, tidak diisi, tidak dirangkai; generation mempertahankan alasan skipped yang terkendali untuk penjelasan halaman hasil.
- Selesai/gagalnya render job disinkronkan ke variant yang sesuai; semua selesai, berhasil sebagian, dan semua gagal masing-masing diagregasi menjadi `completed`, `partial`, `failed`.
- Memperbaiki parsing waktu jalur konten otomatis, mendukung pipeline mengembalikan waktu SRT bukan jumlah detik.
- Kegagalan pengiriman executor otomatis menulis status gagal yang terlihat, tidak berhenti permanen di production.

### Sudah Diverifikasi

```text
/Users/zhoukk/autoclip/venv/bin/pytest \
  backend/tests/test_smart_import.py \
  backend/tests/test_studio.py \
  backend/tests/test_platform_strategy.py -q

157 passed in 82.37s
```

### Paket Berikutnya

Pintu masuk cepat frontend dan halaman hasil: pemilih platform halaman depan secara eksplisit mengirim `auto_start=true`, proyek baru tidak lagi pergi ke halaman konfirmasi; halaman hasil menampilkan progres otomatis, pemutaran, unduhan, edit, dan percobaan ulang gagal dengan OutputVariant. Kemudian menambahkan finalization terpadu untuk outro bermerek.

### Risiko Utama

- Halaman browser saat ini masih tidak mengirim `auto_start=true`, sehingga pengalaman default online belum berubah.
- Tugas multi-platform otomatis saat ini meng-encoding setiap variant secara independen, berikutnya perlu deduplikasi strategi untuk menghindari rendering berulang untuk platform yang secara visual sama.
- API tambah platform, outro bermerek, pintu masuk unduhan khusus variant, dan pengelompokkan publikasi lintas platform per variant belum diimplementasikan.

## Paket 2C: Pintu Masuk Cepat dan Halaman Hasil Otomatis

Status: selesai, menunggu penggabungan.

### Konten yang Selesai

- Impor halaman depan diubah menjadi memilih platform publikasi spesifik lalu langsung mengirim `auto_start=true`, setelah sukses melompat ke halaman hasil proyek, tidak lagi default masuk halaman konfirmasi skema.
- Menambahkan `PlatformPicker`, membaca strategi dari `/studio/platform-strategies`; saat backend sementara tidak tersedia memakai fallback terkendali, pintu masuk tidak hilang.
- Default memilih Douyin, pengguna dapat memilih beberapa platform; permintaan mengirim ulang form field `platforms`, backend memakai ulang pemahaman konten yang sama sekali.
- Pintu masuk cepat menyediakan saklar outro `Made with AutoClip` default menyala; saklar ini sudah dipersistensi, rendering outro aktual diimplementasikan pada paket branding berikutnya.
- Menambahkan `OutputVariantCard`, versi langsung menampilkan status generasi, pintu masuk unduhan, dan pintu masuk edit Studio; proyek otomatis tidak lagi menampilkan "Lanjutkan Konfirmasi Skema".
- Tipe workspace dan API diperluas menjadi generation, output variants, dan ringkasan strategi platform.
- Menambahkan tes perilaku statis frontend untuk pemilihan platform dan lompatan otomatis; delapan direktori bahasa dilengkapi kunci naskah statis hasil video cepat.

### Sudah Diverifikasi

```text
frontend: npm run typecheck && npm run lint && npm run build
frontend: npm test
backend: 731 passed, 1 skipped
```

Build tetap melaporkan peringatan impor dinamis Ant Design/Tauri dan ukuran bundle utama yang sudah ada; paket ini tidak menambah peringatan jenis tersebut.

### Paket Berikutnya

Outro bermerek dan finalisasi output terpadu: pada tahap sintesis akhir ekspor Studio dan legacy/publish masing-masing menambahkan sekali outro `Made with AutoClip` 1 detik yang dapat dimatikan, dan membangun cache serta verifikasi regresi independen untuk output dengan/tanpa outro.

### Risiko Utama

- UI sudah mengekspos saklar outro, tetapi lapisan rendering belum mengonsumsinya; ini harus diselesaikan prioritas pada paket berikutnya, tidak boleh berhenti di "hanya menyimpan pengaturan" sebelum rilis.
- Kartu hasil saat ini menyediakan unduhan/edit untuk variant otomatis, tetapi belum ada API "versi tambah platform" dan percobaan ulang per variant.
- Impor, rendering, dan penyimpanan native desktop nyata proyek otomatis masih perlu smoke test end-to-end setelah branding selesai.

## Paket 3: Outro Bermerek yang Dapat Dimatikan dan Penutupan Output Terpadu

Status: selesai, menunggu penggabungan.

### Konten yang Selesai

- Menambahkan `backend/services/output_branding.py`, setelah video konten selesai akhir menambahkan sekali outro `Made with AutoClip` 1 detik; tidak menumpuk watermark permanen, tidak menutup berulang di setiap bidikan.
- `branding.outro_enabled` variant platform otomatis sudah diteruskan ke render job Studio; ekspor Studio manual lama default tetap tanpa outro, menghindari mengubah perilaku sejarah.
- `ExportRequest.brand_outro` membuat ekspor legacy/publish juga memakai finalisasi yang sama; nama file cache output memuat `autoclip-outro-v1`, output dengan/tanpa outro tidak tertukar pakainya.
- Sintesis output memakai file sementara `.branding.part.mp4` independen dan penggantian atomik, menghindari menimpa `.part.mp4` rendering konten Studio.
- Saat outro dimatikan hanya memindahkan file konten secara atomik, tidak menambah durasi; saat ada outro mempertahankan stream video dan audio rasio bingkai sama, serta menambah sekitar 1 detik.

### Sudah Diverifikasi

```text
backend/tests/test_output_branding.py
backend/tests/test_publish_export.py
backend/tests/test_studio.py

99 passed in 69.03s
```

dan menambahkan regresi penerusan parameter branding variant otomatis, akan dikonfirmasi bersama setelah suites backend penuh selesai.

### Paket Berikutnya

Versi tambah platform dan percobaan ulang per variant: memakai ulang ContentProfile/draf kandidat, hanya menurunkan dan merender platform baru, tidak mengunduh, mentranskripsi, atau memanggil pemahaman konten lagi; halaman hasil menyediakan "tambah versi platform" dan percobaan ulang versi gagal.

### Risiko Utama

- Outro saat ini memakai `drawtext` runtime, belum punya aset grafis merek transparan khusus; desain visual dapat mengganti sumber pada paket berikutnya, tetapi semantik output dan versi cache harus tetap stabil.
- API legacy/publish belum membuka saklar outro, saat ini hanya terhubung untuk lapisan layanan dan variant otomatis.
- Masih perlu dilakukan impor desktop nyata, rendering otomatis, unduhan native, dan penerimaan outro per bingkai.

## Paket 4: Versi Tambah Platform dan Percobaan Ulang per Versi

Status: selesai, menunggu penggabungan.

### Konten yang Selesai

- Menambahkan `POST /studio/{project_id}/platforms`: hanya menurunkan versi platform baru dari draf tersimpan proyek otomatis, tidak pernah memanggil `run_content()` atau `analyze()` visual.
- Menambahkan `POST /studio/{project_id}/output-variants/{variant_id}/retry`: hanya mencoba ulang variant gagal, mempertahankan strategi platform dan pengaturan outro versi tersebut sendiri, versi yang selesai tidak berubah.
- Logika tambah dideduplikasi menurut "strategi platform + rentang bidikan", menghindari konten yang sama di-encoding berulang menjadi versi platform yang sama.
- Halaman hasil menyediakan panel "tambah versi platform" dan "coba ulang yang ini" pada kartu gagal, memakai ulang platform picker, polling workspace, dan preferensi outro proyek yang ada.
- Menambahkan regresi untuk API baru, pelarangan pemahaman kedua, retensi status partial, pengikatan endpoint frontend, dan kunci naskah delapan bahasa.

### Sudah Diverifikasi

```text
backend: 156 passed
frontend i18n / quick output / variant actions: 11 passed
```

### Paket Berikutnya

Dapat dijelaskannya output otomatis dan observasi pertumbuhan anonim: halaman hasil menampilkan alasan terstruktur terkendali mengapa platform dipilih/dilewati, dan melengkapi event whitelist anonim origin material, versi platform, outro, unduhan/berbagi. Setelah itu melakukan smoke test desktop nyata.

### Risiko Utama

- API tambah saat ini menurunkan dari draf tersimpan, belum menandai versi ContentProfile secara terpisah; saat strategi pemahaman ditingkatkan nanti perlu ditambahkan analysis version untuk menentukan apakah dapat dipakai ulang.
- Turunan multi-platform masih di-encoding satu per satu; rendering bersama saat strategi ekuivalen dapat menjadi optimasi kinerja, tidak boleh digabung terlalu dini di paket kerja keandalan.
- Berbagi sistem, pengumpulan kasus, dan tautan publik jarak jauh belum diimplementasikan; kemampuan pertumbuhan saat ini tetap outro bermerek dan video jadi yang dapat langsung diunduh.

## Paket 5: Dapat Dijelaskan dan Observasi Pertumbuhan Anonim

Status: selesai, menunggu penggabungan.

### Konten yang Selesai

- Halaman hasil otomatis menampilkan alasan terkendali saat materi tidak cukup untuk menghasilkan konten panjang, misalnya "YouTube tidak dihasilkan: materi tidak punya konten panjang yang cukup utuh", tidak mengekspos ID strategi internal, output model, atau teks materi.
- Skema analitik Studio dinaikkan ke v2, menambahkan dan hanya mengizinkan: enum strategi platform, enum origin material, jumlah platform/variant, saklar outro, alasan generation terkendali, dan nilai boolean pemahaman dipakai ulang.
- Pintu masuk cepat mencatat jumlah platform dan saklar outro; halaman hasil hanya melaporkan sekali hasil agregat dengan deduplikasi lokal saat generation otomatis mencapai `completed/partial/failed`.
- Tambah platform dan percobaan ulang per versi memakai ulang titik ukur request lifecycle yang ada, tambah eksplisit membawa `reused_content_profile=true`, tidak mengunggah ID project/variant/draft.
- Menambahkan regresi whitelist privasi, menegaskan ID proyek, nama file, URL, alasan bebas, dan strategi tak dikenal tidak masuk payload; deduplikasi dan perilaku consent Studio lama tetap dicakup.

### Sudah Diverifikasi

```text
frontend analytics / i18n / quick output: 33 passed
frontend typecheck: passed
```

### Paket Berikutnya

Penerimaan end-to-end desktop nyata: dari halaman depan baru mengimpor materi terkendali, memilih platform, memverifikasi hasil video otomatis, outro, penyimpanan native, tambah platform, percobaan ulang versi gagal, dan mematikan statistik analisis. Sebelum penerimaan, mulai dahulu runtime desktop lokal atau lingkungan pengembangan ekuivalen.

### Risiko Utama

- "Berbagi/pengumpulan kasus" saat ini belum diimplementasikan; jumlah tampilan outro bermerek tidak boleh diartikan sebagai penyebaran eksternal nyata.
- Unduhan browser hanya menyatakan permintaan unduhan; tingkat pengiriman sukses tetap menjadikan penyimpanan native desktop sebagai bukti utama.
- Semua metrik versi baru perlu diverifikasi penerimaan datanya di lingkungan validation independen dan paket instalasi nyata, tidak boleh disimpulkan dari tes lokal bahwa sudah berlaku online.

## Paket 6: Pratinjau Video Jadi Nyata di Halaman Hasil

Status: selesai, menunggu penggabungan.

### Konten yang Selesai

- Setelah variant otomatis selesai, kartu hasil langsung memutar MP4 nyata render job tak berubah, tidak lagi hanya menampilkan gambar pengganti.
- Versi dalam antrean/gagal tetap menampilkan status stabil pengganti, setelah selesai otomatis beralih menjadi pemutar video.
- Mempertahankan pintu masuk unduhan, edit Studio, dan percobaan ulang per versi; pratinjau tidak menambah cache screenshot backend.
- Menambahkan regresi statis, memastikan variant yang selesai memakai `/studio/{project}/exports/{job}/video`.

### Sudah Diverifikasi

```text
frontend: npm run typecheck
frontend: npm run lint
frontend: npm run build
frontend: npm test
```

Semua lulus. Build tetap mempertahankan peringatan impor dinamis dan ukuran bundle utama yang sudah ada.

### Paket Berikutnya

Jalur publikasi dirutekan per variant: saat Upload-Post/Bilibili mempublikasikan, memilih output versi pendek vertikal atau video panjang horizontal yang benar, tidak lagi mengirim buta satu file ke semua platform.

## Paket 7: Jalur Publikasi Dirutekan per Variant

Status: selesai, menunggu penggabungan.

### Konten yang Selesai

- Permintaan publikasi Upload-Post dan Bilibili menambahkan `output_variant_id` opsional. Jika diteruskan, langsung memakai ulang MP4 tak berubah versi yang sudah selesai, tidak lagi memanggil `export_clip` untuk mengekspor ulang; jika tidak diteruskan, mempertahankan perilaku ekspor clip/preset lama.
- Menambahkan `studio.publishing.output_variant_meta()`: hanya menerima variant dengan status completed dan punya render job, hilang atau belum selesai mengembalikan kesalahan semantik 404.
- Menambahkan `platform_strategy.incompatible_transport_platforms()`: variant layar horizontal (YouTube video panjang, Bilibili, original) tidak boleh dikirim ke TikTok / Instagram yang hanya menerima layar vertikal; sebelum mempublikasikan memberi error jelas, tidak akan mengirim permintaan.
- Bilibili hanya menerima variant strategi `bilibili`; variant strategi lain memberi error "pilih versi video jadi Bilibili layar horizontal" di pintu masuk Bilibili.
- Catatan publikasi dan hasil balasan menulis `output_variant_id` dan `strategy_id`, memudahkan statistik pengiriman per versi berikutnya.
- Kartu hasil menambahkan pintu masuk "Publikasikan" untuk variant yang selesai, melompat ke `/project/:id/publish/studio-{job}?variant=&strategy=`; halaman publikasi meneruskan variant ke Upload-Post, hanya meneruskan ke Bilibili jika strateginya Bilibili, selain itu Bilibili tetap memakai ekspor ulang layar horizontal lama.

### Sudah Diverifikasi

```text
backend: 740 passed, 1 skipped
frontend: npm run typecheck && npm run lint && npm run build && npm test (163 passed)
```

### Paket Berikutnya

Penerimaan end-to-end desktop nyata (daftar yang dicatat Paket 5) dan terjemahan resmi naskah baru untuk tujuh direktori bahasa non-Mandarin.

### Risiko Utama

- Publikasi multi-platform sekali tetap hanya dapat memilih satu variant; saat mencentang Bilibili bersamaan dari satu variant vertikal, Bilibili akan memakai ekspor lama untuk menghasilkan ulang versi horizontal, bukan otomatis memilih variant Bilibili proyek yang sama. Berikutnya dapat mencocokkan otomatis variant lain konten yang sama per platform di halaman publikasi.
- Daftar platform layar vertikal saat ini hanya memuat TikTok dan Instagram; jika spesifikasi platform Upload-Post berubah, registry perlu disinkronkan.

## Paket 8: Bug Batas Hasil Video yang Ditemukan Penerimaan Materi Nyata dan Kontrol Sumber Daya Rendering

Status: selesai, menunggu penggabungan.

### Proses Penemuan

Putaran E2E internal pertama memakai materi nyata (WIRED Hideo Kojima 17 menit, YC Sam Altman 39 menit) untuk alur hasil video otomatis. Sistem memilih 8 dan 15 versi secara terpisah sesuai konten, tetapi kedua proyek gagal saat mengirim rendering ke-4: aturan lama "maksimum 3 tugas ekspor bersamaan per proyek" membuat seluruh produksi otomatis dinyatakan gagal, versi lainnya berhenti permanen di antrean. Sekaligus dua jalur ffmpeg total sekitar 880% CPU, kipas berisik jelas.

### Konten yang Selesai

- Menghapus batas 3 tugas ekspor per proyek. Jumlah video jadi hanya ditentukan oleh konten materi; semua versi otomatis masuk antrean rendering sekali dan selesai berurutan. Pengiriman ulang snapshot draf yang sama tetap dikembalikan tugas yang sama oleh deduplikasi yang ada.
- Menambahkan `jobs.render_executor` (worker tunggal): seluruh mesin hanya melakukan satu encoding lokal pada satu waktu; penyaringan materi dan pemahaman tetap memakai thread pool yang ada, tidak diantrekan di belakang antrean rendering.
- Menambahkan `backend/services/render_limits.py`: batas thread decoding ffmpeg, graf filter, dan encoding adalah 1/3 jumlah inti CPU (minimal 2), dan berjalan dengan prioritas rendah (POSIX memakai `nice -n 10`, Windows memakai BELOW_NORMAL; tidak memakai `preexec_fn` yang tidak aman untuk multithread).
- Tambah platform dan percobaan ulang per versi beralih ke fungsi dispatcher yang sama, tidak lagi memberi error karena batas konkurensi.
- Kartu hasil menampilkan "sedang mengurutkan generasi" untuk versi yang belum giliran.
- Tes: 20 versi semuanya masuk antrean dan idempoten; parameter ffmpeg punya batas dan tidak memakai `preexec_fn`; di lingkungan tes `render_executor` mengikuti executor pengganti tes, menghindari thread belakang mencampurkan tes.

### Sudah Diverifikasi

```text
backend: 742 passed, 1 skipped
frontend: typecheck / lint / build / test (163 passed)
```

### Masih Menunggu Penerimaan

- Menjalankan ulang kedua materi nyata dengan kode baru, memastikan 8/15 semuanya selesai, penggunaan CPU dan waktu dapat diterima, serta memeriksa bingkai acak untuk rasio dan outro.
- Apakah 8 versi Douyin dari materi 17 menit terlalu banyak, perlu dinilai ambang penyaringan kandidat bersama kualitas video jadi.

## Paket 9: Timestamp Outro, Aturan Durasi Nyata Platform, dan Deteksi Subtitle Bawaan Video Asli

Status: selesai, menunggu penggabungan.

### Konten yang Selesai

- Outro: basis waktu video video jadi Studio adalah 1/16000, outro lama di-encoding dengan parameter default ffmpeg; setelah penyambungan stream copy, 30 bingkai tertumbuk ke sekitar 2 ms, pemutar hanya tersisa 1 detik hening. Sekarang outro membaca basis waktu, frame rate, dan parameter audio video utama lalu di-encoding; tes baru menegaskan cakupan bingkai outro sekitar 1 detik, dan diverifikasi ulang dengan video jadi nyata.
- Durasi platform (keputusan penanggung jawab: utuhnya konten diutamakan, hanya batas keras platform yang memotong): registry memisahkan `recommended_max_duration_sec` (nilai saran, tidak memotong) dan `max_duration_sec` (batas keras platform). Douyin, TikTok, Reels, Xiaohongshu tidak punya batas keras; batas keras YouTube Shorts diubah dari 60 detik yang sudah ketinggalan zaman menjadi 180 detik, jika terlampaui dipotong di akhir kalimat subtitle terakhir, kartu hasil menjelaskan alasannya. Ekspor publikasi lama tidak lagi memotong Douyin/Xiaohongshu ke 90 detik.
- Subtitle bawaan video asli: menambahkan deteksi lokal `studio/burned_subtitles.py` (tidak memanggil OCR, tidak mengunggah bingkai), mengambil 12 bingkai bagian bawah, mengenali area "teks terang + garis tepi gelap dan berubah seiring waktu", logo stasiun tetap tidak akan salah dideteksi. Saat terdeteksi, versi otomatis tidak lagi menumpuk subtitle AutoClip, tata letak pemotongan vertikal diubah menjadi gambar utuh + latar buram, menghindari memotong subtitle asli. Hasil dicache per proyek, tambah platform memakai ulang.
- Kalibrasi materi nyata: 12 bingkai video asli WIRED Hideo Kojima rasio teks 0,6%–1,0%, tumpang tindih bingkai bersebelahan ≈ 0 → ditentukan ada subtitle; video asli YC Sam Altman ≤ 0,16%, logo stasiun kanan bawah tidak salah dideteksi → ditentukan tidak ada subtitle. Ambang 0,4%.

### Sudah Diverifikasi

```text
backend: 752 passed, 1 skipped
frontend: typecheck / lint / test (163 passed)
```

### Masih Menunggu Penerimaan

- Menjalankan ulang Hideo Kojima dengan kode baru, memastikan 8 semuanya selesai, tanpa subtitle berlapis, outro terlihat, CPU dapat diterima.
- Latar buram vertikal tetap akan menampilkan bayangan subtitle asli yang diperbesar dan diburamkan; jika persepsi buruk, dapat memperbesar blur latar atau mempergelapnya.

## Paket 10: Penguatan Materi Panjang, Pengambilan Bingkai, dan Kontrol Sumber Daya

Status: selesai, menunggu penggabungan.

- Menghapus batas 2 jam pada tahap penyaringan (Dario × Dwarkesh 2j22m dulu ditolak langsung); jalur subtitle memahami per blok, memperluas jumlah entri per jam; analisis per bingkai visual mempertahankan batas biaya 2 jam, jika terlampaui otomatis beralih ke jalur subtitle.
- Versi vertikal otomatis terhubung ke pengambilan bingkai per pembicara (YuNet + gerakan bibir): jika video asli tanpa subtitle bakar dan ada wajah, dipotong menjadi layar vertikal benar; bidikan tanpa wajah beralih per bidikan ke gambar utuh; OpenCV diinstal berdasarkan kebutuhan di latar saat impor; kegagalan atau belum siap tidak menghalangi hasil video.
- Latar buram diubah menjadi blur ukuran 1/8 + dipergelap ke sekitar 35%, menghilangkan bayangan subtitle asli yang diperbesar dan menurunkan CPU.
- Deteksi perpindahan bidikan pengambilan bingkai, pengambilan bingkai, transkod pratinjau video utuh, dan ekspor publikasi lama semuanya terhubung ke `render_limits` (batas thread + prioritas rendah), batas thread rendering diturunkan ke 1/4 jumlah inti.
- Memperbaiki masalah produksi otomatis/tambah/coba ulang menulis status running tanpa penanda proses, dilaporkan salah sebagai "layanan sudah di-restart".
- yt-dlp diubah menjadi `yt-dlp[default]` (memuat komponen validasi JS YouTube yt-dlp-ejs), dan menyerahkan semua deno/node/bun/quickjs yang tersedia di mesin ini ke yt-dlp; jalur unduhan Studio juga diaktifkan, serta mencatat judul video asli dan kanal untuk pencocokan kartu nama.

Penerimaan nyata: Dario 2j22m → 37 segmen × Douyin + Bilibili = 74 versi semuanya masuk antrean dan dirender berurutan; 37 versi Douyin semuanya memakai pengambilan bingkai pembicara.

Risiko: saat mesin pengguna tidak punya runtime JS apa pun, tautan YouTube tetap mungkin gagal; berikutnya dipertimbangkan menanamkan QuickJS bersama paket.

## Paket 11: Templat Pengemasan Otomatis (Gaya Wawancara Mandarin / Gaya Podcast Inggris)

Status: selesai, menunggu penggabungan.

### Konten yang Selesai

- Strategi platform menambahkan `template` dan `audience_language`: Douyin, Xiaohongshu = `interview_zh`; TikTok, Reels, Shorts = `podcast_en`; Bilibili, video panjang YouTube tetap layar horizontal.
- `Draft.packaging`: judul dua baris, subtitle bahasa audiens dan teks asli, kartu nama, label komentar, kata sorotan Inggris, penanda penurunan; menambahkan tata letak `window`.
- `studio/packaging.py`: setiap segmen konten + satu pemanggilan model per templat, hanya mengirim baris subtitle yang dipakai draf tersebut; memvalidasi per item, kartu nama hanya memakai nama orang yang muncul di subtitle atau judul/kanal video asli; anomali apa pun beralih ke subtitle dan judul draf asli, tidak menghalangi hasil video.
- `studio/packaging_render.py`: ASS per adegan (Noto Sans SC bersama paket, `fontsdir` libass), gaya wawancara kanvas hampir hitam hangat + jendela 4:3 mengikuti pembicara + judul dua baris tetap (baris kedua biru tegas) + subtitle bahasa dan teks asli di tepi bawah jendela + label komentar di atas subtitle + garis progres; gaya podcast layar penuh 9:16 mengikuti pembicara + subtitle sorotan kata per kata 1–3 kata + hook pembuka. Keduanya berbagi kartu nama dua lapis kiri bawah (bilah vertikal biru, meluncur masuk saat tokoh pertama berbicara, tidak diulang lintas adegan, tidak menutupi wajah).
- Subtitle bawaan video asli: tidak menggambar lapisan subtitle, jendela wawancara diubah menjadi pas 16:9 utuh.
- Kartu hasil menampilkan nama templat dan peringatan penurunan; Studio untuk draf templat hanya membuka saklar judul dua baris dan label komentar, menyembunyikan pengaturan subtitle/opening/bahasa yang tidak lagi berlaku, saat menyimpan mempertahankan pengemasan apa adanya.
- Palet warna mengikuti keputusan penanggung jawab memakai ketat tema gelap DESIGN.md dan biru merek.

### Sudah Diverifikasi

```text
backend: 776 passed, 1 skipped (perluasan test_packaging / test_packaging_render / test_auto_framing baru)
frontend: typecheck / lint / build / test (169 passed)
Renderer produk memakai fragmen nyata Sam Altman merender gaya wawancara dan gaya podcast secara terpisah, bingkai acak memastikan kartu nama di kiri bawah, label di atas subtitle, peralihan Sam/Garry normal.
```

### Langkah Berikutnya

- Gaya podcast menyediakan tata letak "layar terbagi atas-bawah" opsional (atas keseluruhan, bawah dekat pembicara), perlu menambahkan penentuan jumlah orang dalam satu bingkai ke deteksi pengambilan bingkai.
- Pengemasan animasi penjelasan, jenis rekaman layar: tahap berikutnya dikombinasikan dengan AI generatif.

## Paket 12: Titik Potong Jatuh pada Ungkapan Utuh dan Jeda Nyata, Pengemasan Berubah Sesuai Emosi Konten

Status: selesai, menunggu verifikasi ulang materi nyata dan penggabungan.

### Proses Penemuan

Penerimaan 10 demo: akhir sering berhenti di tengah kalimat ("It seems like") atau menyeret masuk pertanyaan berikutnya; titik potong yang diperkirakan per baris tetap berlebih beberapa ratus milidetik kalimat berikutnya (02, 03); sumber Jepang membakar subtitle Inggris di video asli, versi Douyin kekurangan subtitle Mandarin; gaya pengemasan monoton.

### Konten yang Selesai

- `studio/boundaries.py`: titik potong lebih dahulu diselaraskan ke kalimat utuh (akhir kalimat dalam baris dipotong langsung, transkripsi tanpa tanda baca baru memakai penentuan jeda, akhir kalimat bentuk hormat Jepang, menghapus pertanyaan berikutnya di akhir yang baru dimulai), kemudian opsional membiarkan model teks memilih baris "awal pertanyaan / jawaban selesai diucapkan", hasil tetap divalidasi aturan.
- Menyelaraskan jeda napas nyata dengan ffmpeg silencedetect: titik potong hanya menerima jeda yang cocok dengan kecepatan bicara teks sebelum-sesudahnya (tidak menganggap jeda setelah "It seems like" sebagai akhir kalimat); jika tidak ada jeda di akhir kalimat (pembicara langsung menyambung kalimat berikutnya), diundur ke kalimat utuh berikutnya dengan jeda napas jelas, maksimal 10 detik, dan tidak melampaui pertanyaan berikutnya; jika jeda panjang ≥1,2 detik muncul langsung, diundur hingga akhir ungkapan tersebut. Pembuka dapat mundur 20 detik ke kalimat pertama pertanyaan, dan tidak akan didorong ke kata pertama.
- Pengemasan: sumber bahasa asing + subtitle bahasa asing video asli tetap menghasilkan subtitle bahasa audiens (diletakkan di bawah jendela); subtitle bahasa sama langsung memakai baris subtitle asli untuk menjamin sinkronisasi dengan suara; cinematic diubah menjadi 2–5 kata per baris.
- Variasi templat: kerangka tata letak tetap, model mengembalikan emosi konten `mood` (calm / serious / bold / warm / playful), memilih per benih fragmen dari 7 set palet konten yang cocok (azure / amber / coral / mint / lemon / rose / lilac) dan gaya: fragmen berbeda satu sama lain, fragmen sama konsisten di setiap platform. Palet konten tidak terikat DESIGN.md UI produk (keputusan penanggung jawab); label warna tegas terang memakai teks gelap.

### Sudah Diverifikasi

```text
backend: 973 passed, 2 skipped (17 item test_boundaries, termasuk deteksi jeda ffmpeg nyata)
Titik potong 10 demo materi nyata dibandingkan per item dengan jeda audio: 02 berhenti di jeda setelah "responsible.", 03 diundur hingga setelah "diffusion.", 08 diundur hingga jeda panjang (akhir paragraf).
```

### Langkah Berikutnya

- Saat ada timestamp kata tingkat kata ASR, subtitle dan titik potong memakai waktu kata nyata.
- Batch demo kedua: sumber Mandarin (TIM × Luo Yonghao) → Douyin, tidak diterjemahkan.
