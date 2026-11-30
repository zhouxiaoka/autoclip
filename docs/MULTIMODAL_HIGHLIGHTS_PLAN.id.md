# Pencarian Highlight Multimodal: Penyambungan Seed dan Eksperimen Jev

Tanggal: 2026-09-21. Status: riset bahan resmi dan desain penyambungan, model belum dipanggil, evaluasi materi asli belum dijalankan, dan kode produk belum diimplementasikan. Dokumen ini menggantikan urutan "uji visual baru dimulai pada minggu ke-5" dalam rencana lama.

> Persyaratan delivery terbaru: kualitas output harus setara dengan materi UA (user acquisition) gim; standar lengkap lihat [Kualitas dan Skema Produksi Materi UA](GAME_AD_CREATIVE_QUALITY.md). Pencarian highlight dan rencana dua minggu di dokumen ini adalah milestone engineering upstream; menemukan fragmen dan berhasil mengekspor belum berarti delivery kreatif iklan selesai.

## 1. Keputusan Produk

**Langsung menetapkan "menonton layar untuk mencari highlight" sebagai garis utama kemampuan baru; skenario pertama adalah rekam layar gim tanpa subtitle.**

Pengalaman modul pencarian: impor rekam layar gim → pilih "menyelesaikan / gagal / menang tipis / tujuan kustom" → mengembalikan kandidat beserta bukti dan rentang waktu → pratinjau, penyesuaian, ekspor. Subtitle menjadi informasi opsional, bukan lagi prasyarat analisis. Produk lengkap di atas dasar ini juga perlu menyelesaikan pembuatan hook, ekspresi gameplay, ritme, suara, penutup, dan variasi.

Bangun terlebih dahulu closed-loop model tunggal Seed, kemudian membandingkan apakah Jev memperbaiki biaya pengurutan, kecepatan, atau hasil pada kumpulan materi yang sama. Tidak menunggu akses Jev, dan tidak menjadikan monitoring, pembaruan otomatis, serta pembangunan akun sebagai prasyarat prototipe visual; instalasi, peringatan privasi, dan regresi fitur yang ada tetap menjadi persyaratan rilis.

## 2. Verifikasi Model dan Pembagian Tugas

### Seed Pro: Pemahaman Layar dan Penempatan Kejadian

ByteDance secara resmi mengonfirmasi Seed2.0 Pro memiliki kemampuan pemahaman multimodal, pemahaman temporal dan gerak; API serinya disediakan lewat Volcengine. Ini mendukung penetapannya sebagai kandidat pemahaman visual pertama, bukan berarti kualitas penempatan highlight gim telah terbukti. [Perkenalan resmi Seed](https://seed.bytedance.com/en/seed2)

Catatan rilis resmi Volcengine sudah memuat `doubao-seed-2-0-pro-260215`; dokumen LAS juga memuat catatan dukungan `doubao-seed-2-1-pro-260915` yang lebih baru. Saat implementasi, jadikan versi yang benar-benar dapat dipanggil oleh akun, layanan tempatnya, dan penjelasan antarmuka resmi sebagai acuan; parameter operator LAS tidak dapat langsung diterapkan ke antarmuka model asli Ark. [Catatan rilis model](https://docs.volcengine.com/docs/ark/model-release-announcement?lang=zh), [Catatan pembaruan LAS](https://docs.volcengine.com/docs/LakeAIService/VisualContentUnderstandingDoubao-15-vision-pro-32k?lang=zh)

Ronde pertama hanya menjalankan satu versi Pro yang tersedia sebagai baseline kualitas, ID model dapat dikonfigurasi. Baru setelah itu membandingkan Lite atau model lain yang lebih ringan untuk penyaringan awal. Kemampuan audio dari suatu versi Lite tidak boleh otomatis diasumsikan untuk Pro; tiga jenis input — layar, suara, subtitle — diuji kemampuannya masing-masing.

### Jev: Lapisan Keputusan Cepat Opsional

Telah ditemukan TypeSafe Jev yang sesuai dengan deskripsi pengguna: secara resmi mengumumkan early access pada 2026-09-15. Dokumennya saat ini dengan jelas hanya menerima teks dan struktur state yang dibentuk teks, tidak mendukung gambar, audio, atau video; akurasi untuk bahasa CJK seperti bahasa Tionghoa lebih rendah daripada bahasa Inggris, bahasa utama pelatihan. Di sini riset dilakukan berdasarkan model tersebut; jika yang dimaksud pengguna berbeda, eksperimen ini diganti. [Rilis resmi](https://typesafe.ai/blog/introducing-system-one-models-and-jev), [Batasan input](https://docs.typesafe.ai/concepts/state)

Input yang cocok untuk Jev adalah deskripsi kejadian yang sudah dibuat Seed, potongan subtitle, hasil OCR, atau state gim yang dapat diambil — bukan MP4. Dapat dipecah menjadi tiga jenis pertanyaan:

| Jenis | Pertanyaan yang direncanakan diverifikasi di AutoClip | Cara kode menggunakannya |
| --- | --- | --- |
| Choice | Kejadian terutama termasuk menyelesaikan, gagal, menang tipis, operasi biasa, atau tidak diketahui | Tampilkan sebagai klasifikasi; pertahankan opsi tidak diketahui |
| Score | Tingkat kesesuaian dengan tujuan pengguna, kelengkapan kejadian, dan kelayakan ditonton masing-masing berada di tingkat mana | Urutkan dengan kombinasi standar yang jelas |
| Noul | Apakah bukti saat ini cukup untuk mengonfirmasi bahwa kejadian yang ditentukan pengguna terjadi | Sebagai sinyal tonton ulang, jangan langsung dianggap tingkat kemenarikan |

Pertanyaan independen pada kandidat yang sama digabung dalam satu permintaan; pertanyaan berikutnya yang bergantung pada hasil sebelumnya baru dipisah per ronde. Noul mengembalikan probabilitas positif, tidak ada confidence terpisah; nilai numerik Score juga tidak boleh langsung dianggap "probabilitas benar". [Jenis pertanyaan resmi](https://docs.typesafe.ai/primitives)

Jenis yang benar tidak menjamin keputusan semantik benar. Perbandingan latensi, biaya, dan perkalian resmi adalah hasil workload tertentu mereka, tidak boleh dipromosikan secara proporsional sebagai percepatan AutoClip. Ketika Jev tidak menerima fakta layar, ia juga tidak dapat melengkapi deteksi yang terlewat, dan tidak dapat berfungsi sebagai penguji visual independen.

## 3. Arsitektur Versi Pertama dan Lanjutan

### Versi Pertama: Terlebih dahulu membuat gim tanpa subtitle bisa menghasilkan video

```text
Video lokal + tujuan pengguna
  → Periksa durasi dan format, potong menjadi window tumpang-tindih dengan offset waktu absolut
  → Seed Pro menganalisis window, mengoutputkan kejadian dan bukti
  → Validasi waktu, gabung kandidat duplikat, urutkan
  → Pengguna pratinjau dan sesuaikan
  → Kembali gunakan FFmpeg lokal yang sudah ada untuk ekspor
```

Asumsi engineering awal: batas atas materi 3 menit; window sekitar 20–30 detik, jendela berurutan tumpang-tindih 3–5 detik; maksimal menampilkan 5 kandidat. Mereka adalah konfigurasi eksperimen, perlu disesuaikan berdasarkan deteksi yang terlewat dan biaya, bukan batasan resmi model.

Setiap window seharusnya memiliki cakupan dasar. Bandingkan 1 fps dengan sampling lebih rapat yang benar-benar diizinkan antarmuka; jangan menetapkan "sampling kasar tidak menemukan" sebagai "tidak ada kejadian". Input video masih mungkin di-sampling ulang di sisi server; simpan parameter permintaan aktual dan batasan sampling ulang yang diketahui. Kejadian yang lebih pendek dari interval sampling adalah sampel kegagalan khusus.

Dokumen ADK resmi menyediakan jalur Files API untuk input video dan kontrol fps, dapat dijadikan titik awal riset penyambungan; pada akhirnya gunakan antarmuka Ark yang dipilih untuk tes kemampuan minimal, jangan memperkenalkan seluruh kerangka Agent hanya untuk memanggil satu model. [Penjelasan input video ADK Volcengine](https://volcengine.github.io/veadk-python/cn/docs/framework/agent/responses-api/)

### Versi Kedua: Cache Kejadian, Lalu Cari Cepat

```text
Analisis pertama → cache indeks kejadian dengan waktu dan bukti
Kueri berikutnya → recall teks/label → pengurutan opsional Jev → peninjauan kembali Seed bila perlu → ekspor
```

Simpan terlebih dahulu deskripsi kejadian, label, dan waktu di JSON/SQLite lokal, jangan langsung membangun database vektor. Kueri berulang pada materi yang sama adalah jalur yang paling mungkin menunjukkan nilai Jev: hindari membaca ulang video, urutkan ulang cepat kejadian yang sudah dilihat.

Cache harus memuat sidik jari konten materi, window, versi model, versi prompt, pengaturan sampling, dan cakupan indeks. Hasil terkait kueri menyertakan versi query dan aturan penilaian; mengubah tujuan tidak boleh memakai urutan lama secara buta.

Kandidat yang dianalisis pertama kali dengan "menyelesaikan" tidak boleh dianggap sebagai indeks video lengkap. Ketika pertanyaan baru melebihi granularitas deskripsi atau cakupan indeks, tonton kembali video aslinya, dan pahami perbedaan antara "tidak ditemukan" dan "dikonfirmasi tidak ada".

### Versi Ketiga: Tambahkan Sinyal Recall Lagi Jika Ada Bukti

Pilih salah satu dari OCR, puncak audio, perubahan lensa, perubahan gerak, atau embedding teks/video berdasarkan penyebab deteksi yang terlewat. Mereka memberikan petunjuk kandidat; misalnya, musik latar menjadi lebih keras tidak sama dengan highlight, HUD gim berkedip juga tidak sama dengan sukses.

Ambil gabungan dari beberapa sinyal lalu tinjau kembali, dan pertahankan baseline sampling cakupan penuh, agar penyaringan kandidat tidak terlalu dini menghilangkan kejadian. Embedding video adalah kemampuan pencarian kemiripan, Jev adalah kemampuan penilaian, keduanya tidak boleh dicampuradukkan.

## 4. Urutan Skenario Gim

| Urutan | Skenario dan tujuan pengguna | Bukti kunci | Kesulitan fase pertama |
| --- | --- | --- | --- |
| 1 | Hyper-casual/level: gagal, sukses, hadiah beruntun | Perubahan state, layar penyelesaian, penghitung hadiah, hasil aksi | Restart setelah gagal dan duplikasi penyelesaian; jangan memotong kejadian yang sama berulang kali |
| 2 | Aksi/kejar-kejaran: menang tipis, menghindar, menyalip | State sebelum bahaya, proses aksi, hasil sukses | Aksi cepat mudah terlewat sampling; "nyaris" membutuhkan bukti beruntun sebelum-sesudah |
| 3 | FPS/MOBA: multi-kill, balik dari nyaris mati, tim-fight | Notifikasi kill, darah, faksi dan hasil | Aturan gim, HUD, perbedaan perspektif orang pertama/ketiga |
| 4 | Perluas ke olahraga, hewan peliharaan, demonstrasi operasi | Definisi kejadian dan proses lengkap di bidang terkait | Setiap skenario baru menambahkan sampel dan aturan penentuan secara independen |

Versi pertama memilih satu gim yang benar-benar punya materi, default mulai dari hyper-casual/level. Output mempertahankan "setup — aksi kunci — hasil", bukan hanya memotong frame penyelesaian; panjang yang dipertahankan sebelum-sesudah disesuaikan berdasarkan kejadian. Awalnya gunakan rasio gambar asli atau penyesuaian layar penuh; saat layar vertikal, jangan default center-crop sehingga HUD, karakter, atau target hilang.

Tidak mensyaratkan gim memiliki internal tracking untuk memproses rekam layar yang sudah ada. Jika di kemudian hari state gim yang dapat dipercaya dapat diambil, itu dapat menjadi input penguatan independen, catat sumbernya, jangan menganggap perkiraan darah sebagai telemetri asli.

## 5. Titik Penyambungan dalam Kode yang Ada

Berikut adalah hasil pemeriksaan statis pada workspace saat ini. Implementasi perlu diverifikasi ulang pada baseline rilis terbaru.

| Lokasi | Batasan saat ini | Arah modifikasi minimal |
| --- | --- | --- |
| `backend/core/llm_providers.py` | Terutama menyusun input menjadi string, memanggil antarmuka teks | Tambah adapter visual eksplisit dan penanda kemampuan; tidak boleh hanya menambah satu nama model |
| `backend/services/simple_pipeline_adapter.py` | Memasuki outline / timeline / scoring dari subtitle atau transkripsi otomatis | Cabang berdasarkan `pipeline_mode=text/visual` sebelum pemeriksaan subtitle; visual tidak memaksa transkripsi |
| `backend/pipeline/step2_timeline.py` | Bergantung pada chunking SRT dan file outline | Cabang visual menghasilkan kandidat secara independen; jangan membuat SRT kosong palsu untuk melewati langkah lama |
| `backend/pipeline/step6_video.py` | Memotong berdasarkan kandidat dengan judul serta waktu mulai-akhir | Reuse lewat lapisan konversi, periksa id wajib, format waktu, dan metadata |
| `backend/models/clip.py`, `backend/schemas/clip.py`, `backend/services/clip_service.py` | Membuat/mengembalikan field detik integer dan konversi `int()` | Pertahankan waktu sub-detik dan seragamkan pratinjau/ekspor; modifikasi harus kompatibel dengan data yang sudah ada |
| `backend/services/publish_export.py` | Sudah ada re-encoding dan penanganan aspek rasio; ada preset jenis crop | Reuse layout gambar asli/layar penuh, validasi jalur tanpa subtitle dan kelengkapan HUD |
| `backend/eval/metrics.py` | Terutama memeriksa jumlah klip, panjang, dan cakupan | Tambah recall kejadian, Top-K, batas, dan tingkat duplikasi; sampel tanpa highlight mengizinkan hasil nol |

Disarankan menambah modul kecil: `visual_client` (model dan input media), `visual_windows` (sampling/offset), `highlight_candidates` (validasi dan penggabungan), `highlight_ranker` (pengurutan dasar/Jev). Direktori spesifik ditentukan mengikuti baseline terbaru, jangan dulu merefaktur semua provider.

Draf kontrak internal kandidat:

```json
{
  "candidate_id": "event-001",
  "start_sec": 12.25,
  "peak_sec": 15.50,
  "end_sec": 19.10,
  "event_type": "level_failure",
  "summary": "Karakter menabrak rintangan lalu masuk penyelesaian gagal",
  "evidence": [{"at_sec": 15.50, "source": "vision", "observation": "Setelah tabrakan muncul layar gagal"}],
  "uncertainty": "Aksi detail sebelum tabrakan mungkin terpengaruh sampling",
  "window_id": "window-000",
  "ranker": "seed_baseline"
}
```

Di atas adalah data fiktif ilustratif. Waktu semua dikonversi menjadi detik absolut video asli, pertahankan desimal; harus memenuhi `0 <= start <= peak <= end <= duration` dan end > start. Ketika model memberi waktu relatif lebih dulu, kode menambahkan offset window, dan memverifikasi batas window. Deduplikasi window tumpang-tindih tidak sama dengan menggabungkan dua kejadian berdekatan tetapi berbeda.

Ketika tidak ada subtitle, jangan menerapkan aturan subtitle snapping lama, jangan memaksakan "highlight" tambahan untuk mencapai jumlah klip minimal. Semua kandidat dengan kepercayaan rendah dapat dipertahankan sebagai menunggu konfirmasi; tidak ada kecocokan, kegagalan parsing, dan kegagalan pemanggilan dicatat masing-masing.

## 6. Eksperimen Kontrol yang Harus Dilewati Jev

Fase pertama: simpan terlebih dahulu kumpulan kandidat Seed yang sama, bandingkan: A) pengurutan yang dikembalikan Seed; B) pengurutan aturan deterministik; C) penilaian multidimensi Jev. Pertahankan himpunan kandidat tidak berubah, agar perubahan sampling tidak salah dihitung sebagai keuntungan Jev.

Fase kedua baru bandingkan jalur lengkap: alur penuh Pro, ekstraksi model lebih ringan + tinjau kembali Pro, cache kejadian + urutan ulang Jev. Model yang lebih ringan hanya dapat menggantikan penyaringan awal Pro setelah recall kandidat-nya lolos.

Jev diuji bersamaan dengan kejadian asli bahasa Tionghoa dan field struktur/deskripsi bahasa Inggris; jika penerjemahan membutuhkan model tambahan, biaya, waktu, dan kehilangan semantiknya harus dimasukkan. Versi pertama tidak default diam-diam mengubah konten pengguna bahasa Tionghoa menjadi bahasa Inggris untuk memperindah hasil.

Ketika Jev bermasalah atau tidak ada akses, gunakan pengurutan baseline, pertahankan kandidat. Fungsi awalnya sebagai scoring jalur samping, tidak langsung memfilter konten; baru pertimbangkan penyortiran otomatis setelah ada penandaan yang membuktikan ambang andal.

Biaya dan waktu dicatat untuk seluruh rantai: unggah + decode/sampling + ekstraksi visual + pengurutan + tinjau kembali + ekspor; indeks pertama dan pencarian kedua dipisahkan. Jika pengurutan hanya menyumbang 10% dari total waktu, meski ia sepuluh kali lebih cepat, seluruh rantai secara teori hanya sekitar 1,10 kali lebih cepat, harus mengoptimasi bottleneck yang sebenarnya.

## 7. Himpunan Evaluasi Minimal dan Penerimaan

Ronde pertama gunakan 3 rekam layar pendek milik sendiri/berlisensi: sukses jelas, gagal jelas, tanpa highlight. Ronde kedua diperluas ke minimal 10, mencakup kejadian cepat, kejadian lintas-window, penyelesaian berulang, terhalang, HUD menyesatkan, framerate rendah, dan tanpa audio. Himpunan uji dan himpunan yang disisihkan dipisahkan per rekam layar/per ronde berbeda; window berurutan dari video asli yang sama tidak boleh dibagi ke dua sisi.

Secara manual tandai per materi: jenis kejadian, saat kritis, dan rentang mulai-akhir yang dapat diterima; izinkan beberapa potongan yang masuk akal. Setiap sampel minimal dua tujuan, mencakup kueri di mana tujuannya tidak ada.

| Metrik | Definisi | Target awal atau keputusan |
| --- | --- | --- |
| Recall kejadian | Dari kejadian bertanda, proporsi yang memiliki kandidat menutupi saat kritis dan jenisnya benar; tiap video maksimal 5 kandidat | Target ronde pertama ≥80%, sekaligus lihat kesalahan per-jenis dan hitungan sampel kecil |
| Precision@3 | Dari 3 kandidat teratas, proporsi yang benar-benar sesuai tujuan; jika kurang 3, penyebut di 3, laporkan terpisah jumlah yang dikembalikan | Target rata-rata kueri ber-highlight ≥2/3 |
| False-alarm tanpa highlight | Dari kueri tanpa kecocokan, proporsi yang mengoutputkan highlight salah | Dilaporkan terpisah, tidak boleh tertutupi metrik sampel positif |
| Batas | Mulai-akhir masuk rentang yang diterima manual, dan mempertahankan proses lengkap kejadian | Minimal 8/10 klip hasil cek acak tidak perlu membetulkan batas; timestamp model tidak sama dengan presisi frame |
| Tingkat duplikasi | Di Top-K, jumlah yang mendeskripsikan kejadian yang sama / jumlah yang dikembalikan | Setelah deduplikasi, satu kejadian tidak menempati beberapa posisi rekomendasi |
| Efisiensi dan biaya | Waktu/biaya per menit video, tunggu hasil pertama, waktu koreksi manual, cache hit | Awal semua diukur nyata; sampel kecil laporkan median dan rentang, jangan melebih-lebihkan p95 |
| Keuntungan Jev | Himpunan kandidat tetap, bandingkan aturan dan pengurutan Seed; catat terpisah biaya per-fase dan end-to-end | Kualitas pencarian tidak mundur jelas, dan biaya/latensi atau kualitas menguntungkan nyata baru default diaktifkan |

Di atas adalah titik awal penerimaan internal, bukan jaminan kinerja. Jalan pintas recall memakai window lebar dibatasi dengan pemeriksaan batas dan kegunaan manual. Batas atas anggaran diatur sebelum pemanggilan pertama berdasarkan harga akun dan panjang sampel; biaya yang tidak diketahui dicatat sebagai tidak diketahui, tidak ditampilkan sebagai nol.

## 8. Urutan Spesifik Dua Minggu Berikutnya

Anggaran berlanjut 5–10 jam per minggu, sekitar 70% untuk multimodal, 20% integrasi dan regresi yang diperlukan, 10% kasus; hanya menangani masalah dasar yang memblokir delivery kali ini.

1. **1–2 sesi pengembangan pertama**: konfirmasi izin model, input video antarmuka yang dipilih dan format pengembaliannya; siapkan 3 materi; bangun skrip yang dapat direproduksi untuk kandidat langsung keluar Seed. Setelah kredensial dan materi siap, kejar hasil pertama dalam 72 jam, tanpa menjanjikan saat itu sudah menjadi fitur desktop.
2. **Target minggu ke-1**: kandidat lulus verifikasi waktu, dapat mengekspor satu fragmen gim yang bisa dipakai dari video tanpa subtitle; simpan hasil dan sampel gagal, membentuk baseline A.
3. **Target minggu ke-2**: sambungkan entri minimal "cari highlight dari tampilan layar", pratinjau dan ekspor; verifikasi paket yang benar-benar dapat dipakai dalam cakupan Windows/Mac; Jev berizin maka gunakan kandidat tersimpan untuk perbandingan, tanpa izin maka selesaikan perbandingan aturan.
4. **Minggu ke-3–4**: prioritaskan perbaikan deteksi terlewat dan batas; cache kejadian mendukung kueri berbeda pada materi yang sama; berdasarkan eksperimen menentukan apakah Jev masuk jalur default.
5. **Minggu ke-5–6**: dengan template kejadian yang jelas perluas satu jenis gim baru atau satu skenario baru, umumkan cakupan dukungan per skenario; tidak menjanjikan untuk gim apa pun.

Jika minggu pertama model belum berjalan atau penempatan kandidat belum berhasil, minggu kedua lanjutkan item ini, UI ditunda; tidak akan kembali ke pembangunan infrastruktur empat minggu. Meski Jev tidak membuktikan keuntungannya, highlight gim Seed tetap dapat di-delivery secara independen.

Batasan penggunaan media: analisis model mungkin mengunggah tampilan/video, tampilkan dengan jelas sebelum pemanggilan; hanya kirim materi yang dipilih pengguna, log tidak mencatat kunci dan alamat media privat. Pembersihan cache, siklus hidup media jarak jauh, dan biaya retry dimasukkan ke implementasi tugas visual. Riset saat ini tidak membaca kredensial atau mengunggah materi apa pun.

## Pelengkap Input Pengguna dan Rendering (2026-09-21)

Telah diperiksa 3 input YouTube, masing-masing mencakup mengemudi, parkour, dan sintetis; judul tidak dapat menggantikan fakta visual. Mulai dari parkour, lalu sintetis dan mengemudi. Ditambahkan pengenalan area gim efektif, rantai kejadian beruntun, peran kreatif kamera, dan pemisahan ronde permainan. HyperFrames sebagai adapter rendering opsional dari solusi editing terpadu, lakukan verifikasi klip tunggal terlebih dahulu; tidak memikul pemahaman video atau prediksi efek. Lihat detail di [Video Panjang ke Video Pendek UA](GAMEPLAY_TO_UA_WORKFLOW.md).
