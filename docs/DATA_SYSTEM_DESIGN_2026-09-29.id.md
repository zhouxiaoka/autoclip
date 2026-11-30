# Skema Desain Sistem Data AutoClip

**Versi: v0.2 / 2026-09-30 / menunggu review bersama.**

> Pembaruan garis dasar 2026-09-30: sudah menyetujui main terbaru `c2625752` (#232). Pengarahan model pertama kali, proyek contoh yang benar-benar dapat diekspor, pengaturan AI seragam, dan pengambilan bingkai per bidikan sudah diimplementasikan, tetapi observasi terkaitnya belum tertutup. Bukti kode, cakupan event, dan urutan revisi ada di [peninjauan ulang titik ukur main terbaru](TELEMETRY_REVIEW_MAIN_2026-09-30.md). Event target dan arsitektur baru dalam desain ini masih perlu diimplementasikan; peluncuran fitur versi baru tidak boleh disamakan dengan peluncuran kontrak data baru.

### Persyaratan Inkremental v0.2

- `processing_config.example` / `example_version` sudah ada, utamakan memetakannya ke kegunaan materi seluruh rantai; edit, rendering, dan penyimpanan contoh tidak boleh dihitung sebagai aktivasi nyata, kemudian tugas nyata harus dihitung terpisah.
- Pengarahan pertama kali menambahkan fakta terlihat aktual, nanti/ke pengaturan, dan intersepsi konfigurasi; kelayakan pengarahan berasal dari status konfigurasi, bukan berarti identitas instalasi baru.
- Penyimpanan konfigurasi seragam, penemuan model, dan pengujian koneksi didefinisikan masing-masing; UI baru sudah beralih ke `/settings/ai-models/*`, tidak boleh bergantung `provider_test_*` lama untuk membuktikan cakupan jalur baru. Penyimpanan yang mengirim event lama ke semua connection tidak dapat menjadi jumlah orang yang dikonfigurasi.
- Section pengaturan memakai partisi terlihat terkendali, tidak mengumpulkan query asli; penemuan model otomatis dan muat komponen tersembunyi tidak dapat dihitung sebagai adopsi proaktif.
- Area pengambilan bingkai membedakan otomatis/manual/preset layar vertikal, nol deteksi/gagal, hasil dipertahankan/disesuaikan manual; merevisi daftar putih fase Sentry. Efek pengambilan bingkai diamati lewat adopsi dan pengantaran akhir, tidak diganti dengan jumlah klik tombol.
- Prioritas implementasi: lebih dahulu klasifikasi materi dan gerbang privasi, pengarahan dan jalur konfigurasi baru, kemudian menyelesaikan korelasi eksekusi seragam dan analisis adopsi pengambilan bingkai; tingkat konversi yang presis masih berprasyarat penutupan identitas dan status akhir.

Skema ini bermula dari kebutuhan keputusan pemimpin proyek dan pemimpin pertumbuhan. Ini adalah desain target, tidak berarti sudah diimplementasikan, sudah online, atau data sejarah sudah punya kemampuan yang sesuai. Kali ini hanya menambahkan dokumen.

## Navigasi Membaca dan Review

| Yang dilihat lebih dahulu | Bagian yang sesuai | Yang perlu diputuskan |
|---|---|---|
| Tujuan bisnis dan halaman depan | 1–3 | Apakah yang diukur adalah hal yang benar-benar ingin kami perbaiki |
| Kaliber metrik | 4–5 | Apa yang dihitung sukses pertama kali, penggunaan ulang, kualitas, dan pertumbuhan efektif |
| Bagaimana data dihasilkan dan disampaikan | 6–10 | Apakah korelasi, persistensi, cakupan persetujuan, dan biaya pemeliharaan wajar |
| Bagaimana memakai dan mempercayai data | 11–14 | Apakah dasbor, pemeriksaan kualitas, retrospeksi, dan penerimaan dapat membimbing tindakan |
| Bagaimana dilaksanakan | 15–17 | Apakah cakupan, urutan, dan pilihan yang ditunda diterima |

Dasar: [kebutuhan bisnis](ANALYTICS_BUSINESS_REQUIREMENTS_2026-09-29.md) yang sudah dikonfirmasi sebelumnya, [pemetaan kebutuhan ke titik ukur](ANALYTICS_MEASUREMENT_PLAN_2026-09-29.md), [audit kondisi saat ini](ANALYTICS_SYSTEM_REVIEW_2026-09-29.md). Ketiga dokumen ini dipertahankan sebagai dasar; naskah ini menjadi pintu masuk review terpadu. Jika ada konflik, saran yang dinyatakan jelas di naskah ini yang berlaku; setelah persetujuan akhir, kamus metrik dan kontrak implementasi disinkronkan.

## 1. Tujuan Proyek, Batasan, dan Prinsip Desain

### 1.1 Tujuan Bisnis

AutoClip ingin menjadi proyek edit sorotan AI open source yang benar-benar membantu pengguna, punya pengaruh komunitas yang terus-menerus, dan mampu memperoleh dukungan yang terus-menerus. Alur utama jangka dekat adalah mengubah video yang sudah ada menjadi video pendek yang berguna; sorotan permainan adalah salah satu skenario yang sesuai, alur tertutup operasional iklan berbayar untuk saat ini tidak dimasukkan.

Sistem data perlu terus mendukung tiga penilaian:

1. **Nilai:** berapa banyak pengguna yang menyelesaikan pekerjaan aktual, apakah video jadi dapat dipakai, apakah terus digunakan.
2. **Pertumbuhan:** segmen, kanal, dan konten mana yang membawa keberhasilan aktual, bukan sekadar perhatian.
3. **Keberlanjutan:** apakah investasi pemeliharaan efektif, apakah komunitas dan dukungan mendukung pengembangan jangka panjang.

### 1.2 Batasan Sumber Daya

- Dirancang untuk pemeliharaan individual dengan investasi terbatas per minggu, utamakan memakai ulang PostHog, Sentry, penyimpanan lokal yang ada, dan buku catatan sederhana.
- Tidak ada akun wajib, memakai kaliber perangkat anonim; tidak menjanjikan deduplikasi orang alam lintas perangkat.
- Desktop offline, menutup jendela, restart, dan pengguna mematikan pengumpulan semuanya kondisi normal.
- Sudah ada pengguna versi lama dan beberapa kontrak event; data sejarah tidak bisa otomatis menjadi kaliber baru.
- Tidak bisa mengumpulkan dari dalam aplikasi pengamatan lengkap untuk orang yang "mengunduh tetapi instal/mulai gagal".

### 1.3 Prinsip

Setiap item data harus sesuai dengan satu keputusan; setiap rasio harus punya penyebut yang jelas; fakta, inferensi, dan laporan sendiri dipisahkan. Statistik tidak boleh memengaruhi alur utama hasil video, tidak boleh melewati pilihan pengguna demi kelengkapan data. Yang tidak diketahui dipertahankan sebagai tidak diketahui, tidak dilengkapi menjadi alasan sukses, gagal, atau churn.

## 2. Panorama Kebutuhan Keputusan

| Nomor | Pertanyaan yang harus dijawab pemimpin | Kebutuhan data | Keputusan |
|---|---|---|---|
| B1 | Siapa yang membutuhkan kami, dipakai untuk apa | Skenario, cara kerja yang sudah ada, keberhasilan dan penggunaan ulang, biaya dukungan | Segmen yang dilayani lebih dahulu, preset, kasus |
| B2 | Dari mana asal lalu lintas, apakah investasi efektif | Asal, konten, percobaan, sukses pertama kali yang dapat diatribusikan, waktu investasi | Alokasi kanal dan konten penyiaran |
| B3 | Mengapa penggunaan pertama tidak berhasil | Hasil per tahap, penantian, coba ulang, hambatan konfigurasi dan impor | Prioritas perbaikan dan pengarahan |
| B4 | Apakah video jadi benar-benar berguna | pengantaran teknis, penilaian kegunaan, kategori masalah, waktu yang dihemat | Perbaikan pemilihan segmen/subtitle/komposisi/suara/ritme |
| B5 | Setelah berhasil, apakah akan kembali | pengantaran ulang tugas produksi berbeda, frekuensi penggunaan | Penilaian nilai terus-menerus dan ritme akuisisi |
| B6 | Apakah versi baru ada perbaikan | Hasil per versi/sistem, waktu, jumlah tidak diketahui, kualitas sampel tetap | Perluasan, perbaikan, penundaan, dan retrospeksi rilis |
| B7 | Apakah komunitas terus berpartisipasi | Umpan balik efektif, kontribusi pertama/terus-menerus, respons, penumpukan, kasus | Dukungan kontributor dan alur pemeliharaan |
| B8 | Apakah dukungan berkelanjutan | Penerimaan kas, jatah sumber daya, investasi dukungan, efek penggunaan Provider aktual | Pemilihan kerja sama dan perpanjangan |

## 3. Sistem Metrik dan Halaman Depan Pemimpin

### 3.1 Metrik Inti

**Jumlah perangkat teramati yang berhasil menghasilkan video per minggu, dipecah menjadi sukses pertama kali dan yang sudah punya pengalaman sukses.**

Hal ini mencerminkan cakupan proyek yang benar-benar membantu menyelesaikan pekerjaan. Dilengkapi dengan tingkat sukses pertama kali, hasil video ulang, dan pengakuan pengguna, mencegah hanya mengejar kuantitas. Fase pertama menggunakan penyimpanan native sebagai bukti kuat; niat menghasilkan dan pengantaran Web dicantumkan terpisah.

Star, tayangan, dan jumlah unduhan adalah sinyal perhatian dan percobaan, tetap dipantau, tetapi bukan menjadi satu-satunya standar sukses. Dukungan kas adalah metrik keberlanjutan, bukan pengganti nilai pengguna.

### 3.2 Enam Kelompok Informasi Halaman Depan

| Kartu | Konten yang ditampilkan | Drill-down default |
|---|---|---|
| Entregan aktual | Perangkat sukses per minggu; sukses pertama kali/sudah punya pengalaman | Sistem, versi, skenario, tingkat bukti |
| Pengalaman pertama | Tingkat hasil video pertama 7 hari kohort perangkat baru yang matang | Konfigurasi, impor, penyaringan, produksi, rendering, penyimpanan |
| Penggunaan terus-menerus | Tingkat hasil video ulang 28 hari kohort sukses pertama yang matang; observasi awal 7 hari | Skenario, versi sukses pertama |
| Hambatan terbesar | Tiga masalah utama yang menghalangi sukses pertama kali | Perangkat/tugas terpengaruh, klasifikasi, kasus yang dapat didiagnosis |
| Kegunaan video jadi | Langsung dapat dipakai/perbaikan kecil/perbaikan besar/tidak dapat dipakai; tiga masalah kualitas utama | Jumlah sampel balasan, tingkat balasan, skenario |
| Pertumbuhan efektif | Sukses pertama kali yang dapat dikonfirmasi per asal, investasi promosi | Kode sandi konten, bukti asal, atribusi yang tidak diketahui |

Bagian atas halaman depan menyatakan minggu statistik, waktu per data, cakupan platform/kontrak, dan status kesehatan data. Setiap rasio menampilkan pembilang/penyebut. Tanpa sampel menampilkan "tidak ada data", jendela belum berakhir menampilkan "sedang diobservasi", yang tidak dapat dikonfirmasi menampilkan "tidak diketahui".

## 4. Kamus Metrik Inti

### 4.1 Kaliber Umum

- Periode: Asia/Shanghai, Senin hingga Minggu; hanya membandingkan minggu lengkap. Metrik jendela menggunakan 7×24 / 28×24 jam aktual setelah titik awal.
- Cakupan: production, kontrak baru, catatan yang diizinkan dikumpulkan dan benar-benar disampaikan; mengecualikan tes dan contoh yang jelas. Yang tidak dapat dikonfirmasi kegunaan materinya adalah unknown, tidak dihitung sebagai sukses materi nyata.
- Deduplikasi: lebih dahulu deduplikasi per event_id, kemudian agregasi per butir metrik perangkat/flow/attempt/artefak.
- Agen pengguna baru: perangkat baru dengan bukti eksekusi pertama kali lokal; upgrade instalasi yang sudah ada atau yang tidak dapat ditentukan dicantumkan terpisah, tidak boleh disebut pengguna baru.
- Tidak diketahui: hasil yang tidak dapat dipulihkan dipisahkan dari yang jelas masih berjalan. Tidak masuk langkah berikutnya tidak otomatis ditetapkan sebagai penarikan diri proaktif.
- Keterlambatan: dikaitkan sesuai waktu kejadian, menampilkan keterlambatan masuk data/observasi; data terbaru dapat direvisi sesuai pelaporan tambahan. Arsip mingguan mempertahankan snapshot saat itu dan waktu revisi.

### 4.2 Metrik Bisnis

| Metrik | Definisi | Batasan penggunaan |
|---|---|---|
| Perangkat hasil video sukses per minggu | Perangkat eligible yang mengirim pengantaran valid video non-contoh setidaknya sekali pada minggu statistik, deduplikasi | Fase satu native_saved; Web dicantumkan terpisah |
| Perangkat sukses pertama kali | Perangkat di mana pengantaran eligible paling awal terjadi pada minggu tersebut | Jika sejarah tidak lengkap, tulis "sukses observasi pertama di bawah kontrak baru", jangan mengklaim seumur hidup pertama kali |
| Tingkat hasil video pertama 7 hari | Perangkat dengan pengantaran nyata pertama dalam 7 hari setelah mulai eligible / kohort perangkat baru eligible yang sudah penuh 7 hari | Termasuk perangkat yang sudah mulai tetapi belum diproduksi; jangan hanya mengambil pengimpor sebagai penyebut |
| Tingkat hasil video ulang 7/28 hari | Perangkat dengan pengantaran eligible pada flow lain di dalam jendela setelah pengantaran nyata pertama / perangkat sukses pertama yang sudah penuh jendela | Unduhan ulang, salin draf, rendering ulang tidak dihitung sebagai flow baru |
| Tingkat sukses pertama per tahap | Jumlah attempt pertama yang diterima dan sukses pada tahap tersebut di setiap flow / jumlah attempt pertama yang diterima pada tahap tersebut yang sudah penuh batas observasi | partial/cancelled/ongoing/unknown ditampilkan bersama; jangan hanya melaporkan satu "tingkat sukses keseluruhan" di antara status akhir yang diketahui |
| Tingkat penyelamatan coba ulang | Flow yang gagal tahap pertama kali dan secara eksplisit memulai coba ulang, tahap tersebut sukses di dalam jendela tetap 7 hari / flow semacam itu yang sudah penuh jendela | Yang tidak dicoba ulang oleh pengguna dilaporkan terpisah, tidak dimasukkan ke penyebut penyelamatan |
| Operasi ditolak/tidak pasti | Distribusi rejected, transport_unknown operasi | Timeout API tidak sama dengan kegagalan worker |
| Cakupan status akhir | Proporsi status akhir yang diketahui di antara attempt yang diterima penuh 24 jam; masih berjalan dan tidak diketahui dicantumkan terpisah | 24 jam adalah ambang observasi awal, bukan timeout bisnis; tugas panjang dicantumkan terpisah |
| Waktu pengantaran pertama | Mulai interaktif pertama kali → pengantaran nyata pertama kali; dicantumkan terpisah permintaan impor → pengantaran, p50/p90 | Distribusi bersyarat hanya sampel sukses; harus dilihat bersama proporsi yang tidak berhasil |
| Distribusi kegunaan | Proporsi empat tingkat umpan balik terstruktur yang valid | Deduplikasi per undangan/revisi umpan balik; tampilkan jumlah balasan dan cakupan pengambilannya, jangan mengekstrapolasi ke semua pengguna |
| Sukses pertama per asal | Jumlah sukses pertama kali eligible di bawah asal pertama tetap masing-masing | Laporan sendiri, catatan tautan, dan tidak diketahui dipisahkan; tanpa rantai penghubung tidak menghitung tingkat konversi lintas sumber |

Penanda "eksekusi pertama kali" tidak termasuk sejarah statistik: jika pengguna mematikan pengumpulan saat instalasi pertama kali lalu membukanya kemudian, hanya bisa masuk observation_only, tidak boleh melaporkan eksekusi sebelumnya atau menyamar sebagai fresh_install. Kasus instalasi ulang/pembersihan data yang tidak dapat dikenali perlu terus diungkapkan sebagai batasan kaliber perangkat.

### 4.3 Metrik Operasional Proyek

| Bidang | Metrik | Sumber |
|---|---|---|
| Perhatian | Star baru, kunjungan kanal, tutorial/sebutan eksternal, niat unduhan | Agregasi GitHub/kanal, buku catatan penyiaran manual |
| Komunitas | Umpan balik efektif, kontribusi pertama/terus-menerus eksternal, waktu respons, penumpukan PR | GitHub dan klasifikasi umpan balik; mengecualikan pemelihara/bot |
| Pemeliharaan | Jam dukungan/perbaikan/fitur baru/penyiaran minggu ini, masalah berulang utama | Tabel ringkas privat, catat kasar per minggu |
| Dukungan | Penerimaan kas, janji yang belum diterima, jatah yang tersedia dan kedaluwarsa, perpanjangan, waktu dukungan integrasi | Buku catatan kerja sama privat, kas dan jatah tidak dikonversi dan dicampur |
| Efek Provider | Klik keluar, konfigurasi, koneksi, hasil video aktual, registrasi/pembayaran dicantumkan terpisah | Fakta aplikasi, laporan rekan kerja sama yang dapat dipercaya; tanpa pengembalian data berarti tidak diketahui |

## 5. Perjalanan Pengguna dan Tingkat Bukti

```mermaid
flowchart LR
  A[Jangkauan kanal dan repositori] --> B[Niat unduhan]
  B -.Asosiasi asal mungkin terputus.-> C[Mulai interaktif]
  C --> D[Menyiapkan model dan kemampuan berdasarkan kebutuhan]
  C --> E[Impor materi]
  D --> E
  E --> F[Penyaringan dan konfirmasi]
  F --> G[Membuat kandidat]
  G --> H[Rendering video valid]
  H --> I[Konfirmasi pengantaran]
  I --> J[Pengakuan dan penggunaan aktual pengguna]
  I --> K[Produksi dan pengantaran lainnya]
```

Konfigurasi bukan langkah yang wajib dilewati setiap kali; konfigurasi yang sudah ada, jalur model berbeda, dan pengarahan contoh dicatat masing-masing, tidak boleh meminta semua pengguna melewati satu corong linier yang ketat.

| Tingkat | Apa yang dapat dibuktikan | Apa yang tidak dapat dibuktikan |
|---|---|---|
| L0 Permintaan/diterima | Pengguna mengirim atau layanan menerima operasi | Pemrosesan berhasil |
| L1 Produksi selesai | Ada kandidat atau hasil produksi | Sudah punya video jadi yang dapat diputar |
| L2 Video valid | Output tidak kosong dan lulus pemeriksaan media dasar | Sudah diterima/disimpan/puas |
| L3 Pengantaran dikonfirmasi | Bukti jelas seperti penyimpanan native sukses | Sudah dipublikasikan atau memenuhi persyaratan pengguna |
| L4 Laporan sendiri berguna | Pengguna secara eksplisit memberi umpan balik dapat dipakai/dipakai | Semua pengguna puas, menghemat waktu yang sama secara objektif |

Klik unduhan Web tetap pada tingkat niat; menerima Blob adalah bukti transmisi, tidak boleh menyamar sebagai penyimpanan. Laporan sendiri tentang penyimpanan dapat dicantumkan sebagai bukti lemah, tidak dicampurkan ke metrik penyimpanan native.

## 6. Arsitektur Keseluruhan

```mermaid
flowchart TB
  UI[Operasi antarmuka dan siklus hidup eksekusi] --> Gate[Gerbang pengumpulan dan kontrak field yang ber-versi]
  Worker[Eksekusi bisnis sisi lokal atau deployment] --> Ledger[Catatan eksekusi bisnis dan ringkasan status akhir tak berubah]
  Ledger --> Adapter[Adapter hasil hanya untuk pekerjaan yang sudah didaftarkan]
  Adapter --> Gate
  Gate --> Queue[Antrean terkirim persisten frontend]
  Queue --> PH[Event bisnis PostHog]
  Worker --> SG[Gerbang laporan crash independen dan desensitisasi]
  SG --> SE[Diagnostik Sentry]
  Feedback[Umpan balik proaktif pengguna] --> Inbox[Catatan umpan balik independen]
  External[Buku catatan operasional kanal GitHub] --> Ops[Agregasi mingguan]
  PH --> Metrics[Kueri metrik ber-versi]
  Inbox --> Review[Retrospeksi pemimpin mingguan]
  SE --> Review
  Metrics --> Review
  Ops --> Review
```

### 6.1 Pilihan yang Disarankan

| Lapisan | Saran fase satu | Alasan dan batasan |
|---|---|---|
| Catatan bisnis | Perluas catatan eksekusi proyek JSON Studio saat ini, diperbarui dalam satu kali penulisan atomik bersamaan dengan status | Sudah punya `store.change/write`; lebih dahulu menjamin batas transaksi satu instance backend, menghindari sekaligus memperkenalkan database fakta utama kedua |
| Impor awal | Klien lebih dahulu persistensi flow/operation; backend mengembalikan accepted hanya setelah proyek dibuat dan catatan diterima ditulis | Penolakan sebelum proyek dibuat dicatat oleh lapisan operasi; pemulihan impor sejarah tanpa proyek adalah batasan, tidak boleh menebak hasil dari timeout permintaan |
| Pemetaan pengumpulan/terkirim | IndexedDB frontend, menyimpan payload terkendali, pemetaan daftar, generasi persetujuan, dan status pengiriman | Lebih cocok untuk antrean transaksi berbatas dibanding localStorage; dukungan WebView aktual perlu penerimaan paket instal |
| Transmisi | Adapter transport event bisnis khusus, memakai ulang proyek PostHog dan sumber identitas anonim yang ada | Jangan menganggap balasan capture SDK sebagai konfirmasi jarak jauh; semantik konfirmasi transmisi spesifik harus divalidasi |
| Analisis | Hasil SQL/analisis tetap PostHog dan kueri ber-versi di repositori | Fase satu tidak membangun data warehouse atau platform ETL independen |
| Monitoring teknis | Sentry, mempertahankan saklar independen, desensitisasi, dan klasifikasi kesalahan terkendali | Bukan penyebut tingkat sukses bisnis |
| Pelengkap operasional | Tabel privat + direktori kasus yang diizinkan dipublikasikan | Jangan memasukkan kontak, kontrak, dan pendapatan ke repositori publik |

`analysis` pada `studio.json` saat ini adalah satu slot yang dapat diubah, jobs punya dasar penyimpanan per tugas. Desain meminta melengkapi ringkasan eksekusi sejarah; tidak boleh hanya memperpendek interval polling yang ada. Database yang ada dapat menjadi opsi perluasan berikutnya, tetapi fase satu tidak menulis ganda ke JSON dan SQL sebagai dua sumber status berwibawa bersamaan.

### 6.2 Keatomikan dan Isolasi Kegagalan

Ringkasan hasil eksekusi termasuk catatan bisnis yang dapat dipulihkan, ditulis dalam satu kali `store.change` yang sama dengan status terkait. Begitu penulisan status akhir berhasil, fakta tersebut tidak diubah lagi; koreksi memakai catatan koreksi baru yang jelas beserta revision, tidak memakai ulang event_id yang sama untuk mengirim konten berbeda.

Ketika file bisnis sudah dihasilkan tetapi penulisan status gagal, tidak boleh menyatakan "tidak ada artefak". Saat pemulihan berikutnya periksa output tugas yang pasti dan keabsahan media, menghasilkan fakta dengan sumber recovery; jika tidak dapat dikonfirmasi, pertahankan unknown. Penulisan file dan penggantian atomik JSON bukan transaksi lintas sumber daya, di sini harus ada penerimaan pemulihan.

Kegagalan adaptasi statistik hanya memengaruhi pengumpulan, tidak boleh membuat penyimpanan/produksi yang sukses pengguna menjadi gagal. Penyimpanan native juga punya jendela "file berhasil ditulis, frontend belum mendaftarkan lalu keluar"; fase satu mengungkapkan celah ini, tidak mengklaim exactly-once atau tidak pernah hilang; jika dampak nyata jelas, baru kembangkan tanda terima penyimpanan native.

## 7. Model Data Logis dan Aturan Asosiasi

| Entitas | Konten kunci | Hubungan/aturan |
|---|---|---|
| Pengamatan perangkat | Identitas anonim, waktu teramati pertama, tipe bukti first-run, lingkungan | Penghapusan penyimpanan mungkin menghasilkan perangkat baru; tidak mengidentifikasi orang alam |
| Flow | flow_id acak, kegunaan materi, tipe asal, waktu dibuat | Satu pekerjaan produksi; edit, salin draf, dan render ulang dipakai terus |
| Operation | operation_id, stage, waktu permintaan, diterima/ditolak/transmisi tidak diketahui | Coba ulang pengguna membuat operation baru; transmisi ulang jaringan yang sama mempertahankan ID |
| Attempt | attempt_id, stage, queued/start/end, hasil, kode kesalahan, jumlah target | Satu eksekusi yang diterima backend; coba ulang membuat attempt baru; dapat dirujuk oleh beberapa operation setelah deduplikasi |
| Artefak | artifact_id, attempt rendering, validasi media, revision | Unduhan beberapa kali untuk artefak yang sama tetap satu artifact |
| Pengantaran | operation unduhan, artefak, cara, hasil, dan bukti | Jumlah pengantaran, jumlah artefak, dan jumlah perangkat dihitung masing-masing |
| Umpan balik | prompt_id, feedback_id, revision, pilihan, cakupan pengumpulan | Revisi umpan balik yang sama mengambil revision valid tertinggi, tidak boleh dianggap beberapa pengguna |
| Atribusi asal | Kategori asal, kode sandi kegiatan, bukti, waktu asal pertama | Asal pertama ditetapkan; titik kontak kegiatan berikutnya dapat disimpan terpisah tetapi tidak menimpa asal pertama |

ID asosiasi ke luar adalah nilai acak, hanya dipetakan lokal dengan penanda proyek/file internal. Tanpa hash video, path, atau judul. Saat proyek dihapus, bersihkan pemetaan dan catatan terkirim yang sesuai; data yang sudah disampaikan ke sistem eksternal tidak sama dengan penghapusan proyek lokal, ada kebijakan retensi jarak jauh terpisah.

Idempoten backend: transmisi ulang permintaan yang sama harus mengembalikan hasil diterima yang sama atau konflik yang jelas; saat tugas rendering yang sudah ada dipakai ulang, satu attempt dapat sesuai beberapa operasi, tetapi hanya dapat menghasilkan satu fakta status akhir. Pengumpulan harus tunduk pada hasil deduplikasi bisnis, tidak boleh sendiri menciptakan satu eksekusi baru.

## 8. Kontrak Event

### 8.1 Envelope Umum

Disarankan kontrak baru memakai `business_schema_version=3`, dipisahkan dari saat ini schema_version=2/studio_schema_version=1; penomoran akhir diperiksa konfliknya sebelum implementasi.

Field wajib: event_id, event_name, versi kontrak, occurred_at, observed_at, app_version, environment, runtime, entrypoint, os. Field tidak diketahui di sisi eksekusi seperti arch boleh unknown, tidak ditebak. distinct_id perangkat disediakan oleh adapter identitas tunggal; kode bisnis tidak boleh menimpa envelope.

Event flow menambahkan flow_id, material_origin (user/sample/unknown), source_type. Membawa operation_id, attempt_id, artifact_id sesuai kebutuhan event. stage, outcome, error_code, Provider, dan skenario semuanya memakai daftar putih runtime; tidak mendukung ekspansi properti arbitrer.

Properti yang mungkin ditambahkan SDK juga perlu diterima: pengumpulan halaman otomatis, rekaman layar, URL bebas, referrer, perilaku person profile harus konsisten dengan batasan privasi yang ada. Saat mengirim event bisnis langsung, terutama tidak boleh hanya menyalin key SDK, tetapi mengabaikan konfigurasi event anonim. Penjelasan resmi PostHog membedakan event anonim dan teridentifikasi; mode anonim harus diterima sesuai kontrak server saat ini, bukan menganggap semantik dua jalur pengiriman itu sama. [Sumber penjelasan resmi](https://github.com/PostHog/posthog.com/blob/master/contents/docs/data/anonymous-vs-identified-events.mdx)

### 8.2 Event Inti

| Event | Sumber fakta tunggal | Pemicu dan field khusus |
|---|---|---|
| app_session_started | Modul siklus hidup | UI interaktif; session_id, observation_start_kind=fresh_install/existing_install/observation_only/unknown |
| workflow_operation_requested | Pembungkus operasi seragam | Pengguna mengirim operasi valid; flow/operation, stage |
| workflow_operation_resolved | Respons operasi atau adapter pemulihan | accepted/rejected/transport_unknown; attempt asosiasi diterima, request_duration_ms, kode kesalahan |
| workflow_attempt_started | Catatan eksekusi persisten | Titik awal eksekusi aktual; flow/attempt, stage |
| workflow_attempt_finished | Ringkasan status akhir persisten | completed/partial/failed/cancelled; kode kesalahan terkendali, jumlah target requested/succeeded/failed, durasi eksekusi |
| artifact_generated | Hasil rendering dan pemeriksaan media | flow/attempt/artifact, media_kind=video, revision |
| artifact_delivery_requested | Adapter unduhan | flow/artifact/operation, native/browser |
| artifact_delivery_resolved | Tanda terima jelas adapter unduhan | completed/failed/cancelled; evidence=native_saved/bytes_received, kode kesalahan, durasi |

Stage fase satu adalah import/screen/produce/render. Detail Provider, transkripsi, subtitle, dan lain-lain lebih dahulu dipakai untuk klasifikasi kesalahan, tidak dibuat mekanis menjadi corong belasan tingkat.

Setelah transport_unknown operation, jika pemulihan mengonfirmasi accepted, tambahkan fakta resolved dengan resolution_revision yang bertambah; analisis mengambil revision valid tertinggi. Konten event_id tidak pernah berubah. Status akhir tidak diketahui adalah status laporan, bukan failed yang dipalsukan worker.

Event tambahan: provider_configuration_saved, provider_connection_tested, quality_feedback_prompted/submitted, use_case_reported, acquisition_source_recorded; klik dukungan memakai ulang sponsor_link_opened. Masing-masing sesuai kebutuhan bisnis, daftar putih spesifik ada di naskah pemetaan sebelumnya.

### 8.3 Contoh: Berhasil Setelah Coba Ulang

```text
flow F1 (materi nyata)
  produce operation O1 → diterima attempt A1 → failed(authentication)
  produce operation O2 → diterima attempt A2 → completed
  render operation O3 → diterima attempt A3 → completed → artefak V1
  delivery operation O4 → V1 native_saved
  delivery operation O5 → V1 native_saved

Kesimpulan: 1 flow sukses; tahap produksi gagal pertama kali lalu diselamatkan coba ulang;
      1 video jadi, 2 operasi penyimpanan, 1 perangkat sukses; tidak membentuk hasil video ulang.
```

## 9. Pemulihan Lokal, Transportasi, dan Idempoten

### 9.1 Pendaftaran dan Pemulihan

1. Saat persetujuan diaktifkan, operasi menghasilkan ID terkendali, dan setelah mendaftarkan flow/operation ke lokal baru memanggil antarmuka bisnis.
2. Backend menyimpan catatan eksekusi. Adapter pengumpulan hanya membaca pekerjaan dalam cakupan pendaftaran saat ini, tidak memindai seluruh proyek riwayat.
3. Setiap fakta lokal diubah menjadi event terkendali dengan event_id tetap, cursor "sudah masuk antrean" baru maju setelah penulisan transaksional ke IndexedDB.
4. transport mengirim secara terpisah; banyak jendela memakai sewa antrean/klaim transaksional, sewa kadaluarsa dapat dipulihkan; meskipun pengiriman berulang, hilir tetap deduplikasi menurut event_id.
5. Pemulihan membaca pendaftaran dan antrean, melengkapi fakta terdaftar yang belum diamati; generasi persetujuan yang dicabut tidak dapat dipulihkan untuk dikirim.

Saat proses aplikasi keluar, tidak mengandalkan keberhasilan flush terakhir. Backend dapat terus menyelesaikan setelah frontend ditutup, tetapi fase satu hanya melapor ulang saat dibuka lagi; tidak pernah kembali, data lokal dibersihkan, penghapusan, antrean kadaluarsa semuanya akan membentuk celah.

### 9.2 Status Antrean

`pending → sending(dengan sewa) → transport_accepted`; jaringan dapat dicoba ulang/batas laju/kelayakan layanan kembali ke pending; payload tidak valid masuk karantina berbatas, tidak boleh dicoba ulang tanpa batas.

SDK mengembalikan "capture diterima" hanya berarti SDK menerima; keberhasilan HTTP hanya berarti titik masuk menerima permintaan, juga tidak berarti sudah dapat ditanyakan di sisi analisis. Membedakan local_enqueued, transport_accepted, dan ingestion_verified. Penerimaan nyata melalui query validation independen memeriksa penyimpanan akhir, klien produk tidak membawa kredensial kueri.

Fase satu disarankan adapter transport independen memberikan hasil permintaan yang dapat dijelaskan, tidak mengandalkan metode privat SDK. Sebelum memilih jalur pengumpulan resmi yang dipublikasikan, verifikasi penanda anonim, stempel waktu, ID duplikat, respons kesalahan/batas laju, dan perilaku jaringan WebView; sebelum diverifikasi tidak boleh menjanjikan keandalan transportasi. Antarmuka server saat ini sudah ada implementasi dan dukungan timestamp, tetapi tidak menganggap antarmuka internalnya atau fieldnya sebagai kontrak publik stabil. [Referensi implementasi resmi](https://github.com/PostHog/posthog/blob/master/posthog/api/capture.py)

### 9.3 Batas Awal, untuk review

| Item | Nilai awal yang disarankan | Penanganan saat batas tercapai |
|---|---|---|
| Antrean terkirim klien | 7 hari, maksimal 5.000 item atau 10 MiB, yang lebih dulu tercapai | Simpan status akhir utama lebih dulu; catat jumlah klasifikasi buangan lokal, jangan tumbuh tanpa batas secara diam-diam |
| Coba ulang | Mundur eksponensial plus guncangan acak, selang maksimal 1 jam | Hormati Retry-After valid; coba lagi saat pemulihan offline; dibatasi TTL antrean |
| Ringkasan hasil bisnis | Disimpan selama siklus hidup proyek, catatan status akhir disimpan ringkas | Saat ukuran mencapai anggaran rancang arsip yang jelas, jangan hapus tugas berjalan tanpa pemberitahuan |
| Pengiriman sekali | Batch kecil, konkurensi rendah, hindari jalur file besar | Batas ukuran dan jumlah ditentukan setelah diverifikasi dengan ukuran event nyata |

Ini adalah saran anggaran teknis, bukan kapasitas terverifikasi. Kehilangan karena melampaui batas akan memengaruhi statistik, harus menampilkan risiko kualitas data. Tidak boleh mempromosikan "pelaporan ulang andal dalam batas waktu" sebagai tidak pernah kehilangan event.

## 10. Privasi, Izin, dan Mode Operasional

- Statistik anonim dan pelaporan crash memakai saklar independen; umpan balik aktif adalah tindakan terpisah. Pengaturan statistik mengutamakan pilihan memori saat ini, kegagalan persistensi tidak boleh membuat gerbang pengumpulan tetap aktif.
- Setiap pendaftaran, transformasi, dan pengiriman memeriksa generasi persetujuan. Saat nonaktif, hentikan permintaan yang belum keluar, kosongkan antrean dan pemetaan pengumpulan; permintaan jaringan yang sudah keluar mungkin sudah diterima, tidak boleh menjanjikan penarikan.
- Pengaktifan kembali membangun generasi baru, tidak mengumpulkan perilaku selama periode nonaktif, tidak memakai pendaftaran lama untuk melanjutkan pemutaran ulang. Proyek bisnis dan video jadi tidak dihapus hanya karena statistik dimatikan.
- Umpan balik kualitas masih dapat diajukan secara aktif saat statistik nonaktif, tetapi tidak melekatkan asosiasi perilaku device/flow/artefak; dipisahkan dari umpan balik yang dapat menghitung tingkat respons terekspos.
- Telemetri biasa tidak mengunggah video, subtitle, judul, path, URL, Key, kesalahan mentah, atau kontak. Enumerasi yang diizinkan harus diverifikasi mesin; umpan balik teks bebas mempertahankan cakupan akses terpisah.
- Tidak mengumpulkan riwayat penelusuran secara otomatis, tidak melakukan asosiasi lintas perangkat melalui sidik jari media/sidik jari perangkat keras, tidak mengasosiasikan identitas GitHub dengan perangkat anonim aplikasi.

**Batas penerapan:** Desktop pengguna tunggal adalah cakupan dukungan penuh fase satu. Antrean dan persetujuan sisi browser dimiliki browser tersebut; backend bersama tidak boleh menganggap saklar satu browser sebagai persetujuan semua orang. API hasil harus memakai ulang izin akses proyek, tidak boleh membangun antarmuka "catatan eksekusi seluruh situs" tanpa izin. CLI/MCP untuk saat ini tidak mengirim analisis produk secara default, baru dihubungkan setelah subjek operasi dan titik masuk persetujuan ditetapkan.

**Retensi dan akses data:** Disarankan event mentah analisis produk maksimal 12 bulan, diagnostik maksimal 90 hari, memakai kembali target dokumen yang ada, tetapi harus memverifikasi konfigurasi/fitur paket layanan aktual sebelum dapat menjanjikan. Kontak umpan balik disimpan terpisah sesuai kebutuhan pemrosesan; kontrak pendapatan ada di buku besar privat. Tidak boleh menyimpan ekspor data tingkat pengguna atau kredensial di repositori publik.

Penanda anonim hanya berarti tidak terikat langsung pada identitas nyata, bukan berarti server mustahil memperoleh informasi sumber koneksi; naskah ini tidak membuat penentuan kepatuhan hukum. Penghapusan data jarak jauh dan kebijakan retensi adalah operasi pengelolaan terkendali, tidak dicampur dengan penghapusan proyek lokal.

## 11. Lapisan Analisis dan Dasbor

### 11.1 Lapisan Fakta Logis

Mempertahankan query berversi di PostHog, membentuk pandangan logis berikut secara logis, fase awal tidak mewajibkan pembangunan gudang data fisik baru:

1. `event_validated`: memproses event valid menurut lingkungan, kontrak, daftar putih, dan event_id; konflik masuk laporan kualitas.
2. `attempt_fact`: status terverifikasi terbaru setiap attempt, mengasosiasikan operation; mempertahankan unknown/ongoing.
3. `artifact_delivery_fact`: artefak dan bukti penyerahan, menghindari pengunduhan berulang memperbesar jumlah video jadi.
4. `device_cohort`: kelayakan observasi pertama, penyerahan layak pertama, jendela kedewasaan.
5. `flow_fact`: hasil setiap tahap pekerjaan yang sama, coba ulang, artefak, penyerahan aktual.
6. `feedback_fact`: revision terbaru umpan balik, jangkauan undangan dan respons.

Perhitungan metrik bergantung pada lapisan fakta, bukan setiap grafik menulis definisi sukses sendiri. Event dengan asosiasi kunci yang hilang dihitung sebagai anomali coverage, tidak menebak pasangan dengan mendekatkan perangkat dan waktu.

### 11.2 Struktur Dasbor

| Pandangan | Pemakai dan frekuensi | Konten utama |
|---|---|---|
| Ringkasan penanggung jawab | proyek/pertumbuhan, mingguan | enam kelompok informasi inti + kesehatan data + keputusan minggu ini |
| Pengalaman pertama dan penggunaan ulang | produk, mingguan/setelah revisi | corong per jalur, cohort matang, hambatan tahap, hasil video ulang |
| Kualitas dan keandalan | produk/teknik, saat rilis dan anomali | sukses/partial/unknown tahap, p50/p90, versi sistem, umpan balik kualitas dan standar |
| Pertumbuhan dan komunitas | pertumbuhan, mingguan | efektivitas kanal dan konten, atribusi tidak diketahui, Star/kontribusi/kasus |
| Kesehatan data | teknik, penerimaan rilis dan mingguan | cakupan kontrak, duplikat, asosiasi hilang, tunda, adopsi versi, penerimaan data |
| Operasional kemitraan | penanggung jawab, bulanan, privat | kas/kota/penyegaran, biaya investasi, efek kemitraan yang dapat diverifikasi |

Fase satu menyelesaikan ringkasan, pengalaman pertama, dan kesehatan data; umpan balik dasar kualitas juga dihubungkan, yang lain dapat berupa tabel tetap dan laporan mingguan, tidak mewajibkan semuanya menjadi dasbor. Grafik agregasi Studio yang ada dipertahankan sebagai sinyal riwayat, dengan dasar dan waktu penghentian pembaruan yang jelas.

### 11.3 Laporan Mingguan Harus Mengandung Penilaian

Setiap minggu menghasilkan: perubahan penyerahan aktual, performa cohort matang, hambatan terbesar, bukti pengguna, sumber efektif, batasan data; di akhir hanya memilih satu perbaikan utama, menuliskan dampak yang diharapkan dan cara verifikasi. Suplemen bulanan mencakup keberlanjutan komunitas dan dukungan.

Perbandingan periode sama/mingguan dahulu memeriksa komposisi sampel dan adopsi versi. Durasi pengguna sukses memendek bisa karena tugas rumit semuanya gagal, harus dilihat bersama tingkat sukses. Perbandingan sebelum-sesudah rilis hanya menunjukkan korelasi, sampel tetap atau eksperimen dengan kondisi yang cukup dapat memperkuat penentuan kausal.

## 12. Perolehan Data Non-Telemetri

| Kebutuhan | Cara perolehan minimum | Persyaratan kualitas |
|---|---|---|
| Perolehan pengguna | penanda sumber kanal, niat unduh situs, pelaporan sumber yang dapat dilewati; buku besar penyebaran manual | tautan/laporan sendiri/tidak diketahui dipisahkan; kode kegiatan terkontrol tanpa data pribadi |
| Kegagalan pemasangan | titik masuk umpan balik halaman pemasangan, percobaan pemasangan platform nyata, wawancara sukarela | tidak boleh menyimpulkan semua penguunduh dari orang yang masuk aplikasi |
| Kualitas video jadi | materi berlisensi tetap, dimensi penilaian, perbandingan versi, penilaian buta manual; umpan balik penggunaan sukarela | cakupan skenario dan perbedaan pendapat penilai terlihat; tidak memungut video jadi pengguna secara default |
| Penghematan waktu | kisaran laporan sendiri dan wawancara alur kerja lama | ditandai perkiraan subjektif, tidak dihitung langsung dari durasi eksekusi otomatis |
| Komunitas | agregasi/kontribusi GitHub yang tersedia dan direktori kasus tutorial | mengecualikan bot, kasus pengguna dipublikasikan setelah diizinkan |
| Dukungan | tabel kas/kota/kontrak/investasi dukungan privat, laporan mitra yang tepercaya | terekspos, klik, registrasi, pembayaran dipisahkan; tidak ada data tidak diluruskan |

Penembusan sumber tidak dijadikan syarat peluncuran fase satu: agregasi situs resmi dan GitHub, perilaku aplikasi anonim tidak memiliki identitas bersama alami. Lebih dahulu membuat fakta per segmen, tidak membangun pelacakan lintas situs untuk atribusi yang tepat.

## 13. Kualitas Data dan Manajemen Operasional

### 13.1 Invarian yang Harus Diperiksa

- Konten event_id yang sama konsisten; konten berbeda dianggap konflik kontrak.
- Satu attempt hanya dapat memiliki satu status akhir tak ubah; koreksi memiliki versi dan alasan yang jelas.
- Artefak harus mengasosiasikan attempt rendering; native_saved harus mengasosiasikan artefak yang diketahui.
- Jumlah target completed/partial memenuhi hubungan total yang disepakati; jumlah kandidat tidak dianggap jumlah video jadi.
- Terima mungkin sementara hilang karena pengiriman berurutan; baru dicatat sebagai yatim jika melewati jendela pelaporan ulang yang diizinkan, jangan langsung menghapus hasil.
- Waktu eksekusi memakai jam monoton; waktu dinding lintas proses/perangkat tidak dikurangkan langsung sebagai durasi yang tepat. Selisih waktu negatif dan jam anomali diisolasi.
- production dengan validation, sample dengan user tidak dicampur; kategori sumber/Provider tidak boleh mengandung string arbitrer.

### 13.2 Pemeriksaan Harian dan Saran Peringatan

Dahulu jalankan 1–2 minggu penuh untuk membangun dasar. Fase satu tidak menetapkan target bisnis seperti "tingkat sukses harus 95%" dari angan.

- **Syarat blok rilis:** data penerimaan tercampur produksi, event baru masih dikirim saat pengumpulan dimatikan, rantai lintas tugas tercampur, pemutaran ulang duplikat memperbesar metrik inti, mengandung field yang dilarang.
- **Perlu investigasi teknis:** status akhir tidak diketahui/asosiasi hilang naik jelas, versi kunci hanya menerima permintaan tidak menerima hasil, antrean dibuang, validasi lama tanpa penerimaan data.
- **Perlu penilaian bisnis:** penurunan aktivasi/ penggunaan ulang, peningkatan penilaian negatif kualitas. Cocokkan dengan penyebut dan skenario, baru memutuskan tindakan.

Ambang batas notifikasi resmi dan jumlah sampel minimum ditentukan setelah periode dasar, pengingat digabung menurut masalah; rancangan ini tidak membuat aturan notifikasi. Peringatan kesehatan data dipisahkan dari peringatan kegagalan produk, agar "tidak ada data" tidak disalahartikan sebagai kegagalan bisnis pengguna.

### 13.3 Tanggung Jawab

Penanggung jawab proyek memiliki makna metrik, prioritas, dan penilaian mingguan; tanggung jawab pertumbuhan menangani sumber kegiatan, investasi, dan buku besar operasional; tanggung jawab teknis menangani kontrak event, pemulihan, kualitas data, dan penerimaan rilis. Meskipun ditangani satu orang, tetap pertahankan tiga jenis tanggung jawab ini, mengubah kode tidak boleh sendiri mengubah definisi bisnis.

## 14. Rencana Penerimaan

| Lapisan | Konten verifikasi | Standar lulus |
|---|---|---|
| Kontrak | daftar putih field, enumerasi, asosiasi wajib, konten tubuh terlarang | field ilegal ditolak; event legal dapat diserialisasi stabil |
| Status dan penyimpanan | penulisan atom, coba ulang, pemulihan, kadaluarsa, kapasitas, banyak jendela | tidak tercampur tugas, tidak memalsukan status akhir; cakupan pemulihan terdaftar jelas |
| Persetujuan | kegagalan penulisan penyimpanan, nonaktif saat dalam perjalanan, aktif kembali, umpan balik independen | pilihan saat ini berlaku; tidak ada pemutaran ulang riwayat atau asosiasi tersirat |
| Transportasi | jaringan putus, melebihi batas waktu, 429/5xx, payload tidak valid, pengiriman duplikat | coba ulang berbatas; semantik masuk antrean/transportasi/penyimpanan tidak dicampur |
| Metrik | perhitungan manual sampel yang diketahui | setiap pembilang, penyebut, item pengecualian, jumlah tidak diketahui konsisten |
| Paket terpasang nyata | platform desktop utama, dari startup hingga penyimpanan native; batas niat Web | tanda bangun produksi benar, query validation terlihat nyata |

**Sampel penerimaan manual:** 4 perangkat fresh layak semuanya memenuhi 7 hari: A menyimpan nyata dan menyimpan berulang; B hanya menyelesaikan contoh; C tugas nyata gagal; D hasil tidak diketahui. Aktivasi nyata 1/4, sukses contoh tidak dihitung, D tidak diketahui tetap dalam penyebut dan ditampilkan. Perangkat existing E lain yang sukses tidak masuk penyebut aktivasi perangkat baru. A kemudian hanya mengunduh artefak yang sama tidak dianggap penggunaan ulang; hanya penyerahan ulang dari flow berbeda yang dihitung. Semua data uji dibatasi validation.

Tambahan yang harus dicakup: dua materi paralel satu sukses satu gagal, coba ulang setelah kegagalan pertama sukses, sukses parsial multi-target, permintaan melebihi batas waktu backend sukses, penulisan status gagal setelah file dihasilkan, upgrade dari versi lama, jendela belum matang, hanya ada penerimaan data validation, pembersihan penyimpanan, pelaporan ulang saat dibuka lagi setelah penutupan utama.

Penerimaan bisnis diselesaikan penanggung jawab dengan memeriksa sampel metrik; "uji lulus" dan "event muncul" adalah bukti yang diperlukan, tidak dapat menggantikannya sendiri.

## 15. Migrasi dan Balik

1. Catat kontrak lama, versi yang sudah dirilis, dan dasar dasbor; metrik baru hanya membaca kontrak baru, grafik riwayat tidak diganti namanya untuk menyamar sebagai basis baru.
2. Validasi menerima event dan sampel baru, baru diaktifkan di versi baru; secara default tidak melakukan pengiriman ganda produksi jangka panjang.
3. Saat versi baru/lama berdampingan, tampilkan cakupan versi, jangan menganggap perbedaan event sebagai perbedaan penggunaan. Observasi pertama pengguna baru dan pengguna yang ada dipisahkan.
4. Selama penerimaan data, verifikasi kelengkapan dahulu, lalu tunggu cohort 7/28 hari matang; jika tidak ada data matang jangan melaporkan kesimpulan retensi lebih awal.
5. Balik hanya menghentikan pengumpulan/dasbor baru, tidak merusak proyek bisnis. Versi lama yang ada harus dapat mengabaikan catatan baru; lakukan uji kompatibilitas dan penurunan sebelum mengubah format data.
6. Data tidak valid diisolasi dalam query menurut kontrak/versi rilis, tinggalkan penjelasan insiden; jangan mengubah penyebut secara sementara untuk membuat angka terlihat bagus.

Daftar rilis: commit, versi paket, versi kontrak, versi SQL, platform validasi, bukti penerimaan data, batasan yang diketahui, cara balik. Perbedaan antarmuka versi saat eksekusi tidak boleh hanya ditulis di riwayat obrolan.

## 16. Implementasi Bertahap dan Paket Kerja

| Tahap | Hasil | Syarat keluar |
|---|---|---|
| P0 pembekuan definisi | review rancangan ini, kamus metrik resmi, sampel event legal, dataset perhitungan manual | sukses bisnis dan penyebut tanpa ambiguitas, pertukaran penting jelas |
| P1 loop yang tepercaya | perbaikan persetujuan, identitas tugas, catatan status akhir, asosiasi penyerahan native, antrean berbatas | satu alur materi desktop nyata beserta uji pemulihan/privasi lulus, validasi menerima data nyata |
| P2 dapat mengambil keputusan | query fakta, beranda, aktivasi/penggunaan ulang, dasbor kesehatan dan buku besar rilis | metrik konsisten dengan pemeriksaan sampel; cohort nyata berangsur matang |
| P3 kualitas dan pertumbuhan | umpan balik kualitas minimum, sumber/skenario, evaluasi materi tetap, buku besar penyebaran/operasional | dapat menghasilkan laporan mingguan dengan tindakan minggu depan yang jelas |
| P4 ekstensi | bukti penyerahan Web yang lebih kuat, model persetujuan CLI/MCP, pengembalian data mitra, lebih banyak otomasi | baru masuk jika ada kebutuhan dan manfaat yang jelas |

Urutan PR kecil yang disarankan: kontrak dan sampel → gerbang persetujuan → catatan eksekusi bisnis → pendaftaran/antrean → transport → titik gantungan desktop → query/penerimaan → umpan balik dan sumber. Setiap PR memiliki verifikasi dan balik independen, jangan memasukkan seluruh sistem dalam satu perubahan besar.

Perkiraan waktu resmi dilakukan setelah P0; ketidakpastian utama adalah konfirmasi transportasi, penyimpanan WebView, pemulihan impor awal, dan jendela penyerahan native. Penjadwalan berdasarkan tonggak yang dapat diterima, tidak menjanjikan semua delapan jenis kebutuhan selesai dalam satu minggu. Saat ini tidak menambah gudang data independen, platform identitas, rekaman layar, atau platform eksperimen.

## 17. Enam Pertukaran untuk Review Bersama

| Nomor | Saran | Biaya / arah alternatif |
|---|---|---|
| R1 sukses inti | Fase pertama memakai materi nyata + penyimpanan terkonfirmasi sebagai sukses kuat, Web dipisahkan | angka lebih konservatif; jika diubah menjadi penyelesaian generasi, cakupan perangkat lebih banyak tetapi bukti pengguna menerima hasil melemah |
| R2 kelompok fase pertama | loop penuh UI desktop, titik masuk lain bertahap | tidak dapat segera menjelaskan penggunaan semua penerapan open source; menukar cakupan tepercaya yang dapat dipelihara |
| R3 asosiasi dan privasi | menambah asosiasi tugas/coba/artefak acak, melarang konten mentah dan ID internal | perlu memperbarui penjelasan privasi dan kontrak field; jika tetap hanya agregasi tidak dapat menjawab konversi tingkat tugas |
| R4 anggaran keandalan | ringkasan status akhir lokal + antrean berbatas 7 hari, pemulihan terbatas jelas | lebih kompleks dari pengamat saat ini; tanpa ini celah akibat penutupan jendela/offline tetap sulit dijelaskan |
| R5 umpan balik pengguna | sedikit, dapat dilewati, tanya kelayakan setelah penyerahan; jangan menumpuk kuesioner saat startup pertama | perlu merancang frekuensi gangguan; tanpanya hanya melihat penyelesaian teknis, tidak dapat menilai nilai produk |
| R6 ritme pelaksanaan | lebih dahulu loop tepercaya dan tiga jenis laporan inti, lalu ekstensi kualitas/sumber dan otomasi operasional | tidak membangun seluruh dasbor besar sekaligus; lebih cepat memperoleh satu hasil yang dapat dipercaya |

R1–R6 adalah saran saat ini, bukan meminta pengguna meneliti detail teknis setiap item. Saat review bersama, utamakan diskusi definisi sukses inti, cakupan fase satu, dan investasi yang dapat diterima; penamaan field spesifik diturunkan dari keputusan ini.

## Lampiran: Batas Rancangan Ini dan Implementasi Saat Ini

- Sudah ada: PostHog/Sentry, siklus hidup, alur lama dan event Studio, deduplikasi lokal sebagian, penyimpanan native sukses, umpan balik aktif, SQL agregasi, uji dan audit riwayat.
- Perlu dibangun: identitas bisnis seragam, status akhir eksekusi tak ubah, antrean transport dengan keandalan jelas, cohort layak, query fakta penanggung jawab, umpan balik kualitas terstruktur, dan tinjauan ulang operasional.
- Belum diverifikasi: penerimaan data seluruh jalur paket resmi, konfigurasi retensi server, detail konfirmasi akhir/deduplikasi API transport, perilaku penyimpanan semua sisi eksekusi; dimasukkan sebagai item verifikasi sebelum implementasi, rancangan tidak diisi dengan tebakan.
- Kali ini tidak ada migrasi database, perubahan pengumpulan, pengiriman data pengguna, publikasi dasbor, atau perubahan pengaturan notifikasi. Ambang batas, nama event, dan tahap dalam dokumen semuanya adalah saran rancangan.
