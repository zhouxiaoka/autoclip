# Skema Pemetaan dari Kebutuhan Bisnis ke Telemetri AutoClip

Tanggal: 2026-09-29. Status: draf spesifikasi implementasi; nama event adalah proposal kontrak target, belum diimplementasi atau dirilis.

Dasar: [Kebutuhan Data Bisnis](ANALYTICS_BUSINESS_REQUIREMENTS_2026-09-29.md). Bukti kondisi saat ini lihat [Tinjauan Sistem](ANALYTICS_SYSTEM_REVIEW_2026-09-29.md). Naskah ini hanya mendefinisikan fakta yang harus diperoleh untuk memenuhi kebutuhan, tidak memakai apa yang bisa dikumpulkan SDK existing untuk menentukan tujuan produk.

## 1. Cakupan dan Aturan Penerimaan

Loop tertutup fase pertama: mulai pertama yang teramati → produksi materi nyata → pengantaran dikonfirmasi → produksi ulang. Didampingi diagnostik konfigurasi minimum, umpan balik kualitas, dan informasi sumber; data bisnis komunitas dan sponsor lebih dahulu memakai buku besar independen.

Event baru apa pun harus dijelaskan: metrik yang dilayani, fakta pemicu, pihak yang mencatat, objek statistik, medan yang diizinkan, aturan deduplikasi, dan contoh penerimaan. Tanpa penjelasan itu, telemetri tidak ditambah.

Jangan mengubah tiap klik, tayangan komponen, dan pemanggilan API menjadi event bisnis. Event diagnostik existing boleh dipertahankan, tetapi dashboard penanggung jawab hanya memakai fakta yang lulus penerimaan kontrak.

## 2. Korespondensi Kebutuhan dan Bukti

| Kebutuhan Bisnis | Metrik/Pertanyaan | Fakta yang Harus Diperoleh | Cara Memperoleh | Penanganan Saat Ini |
|---|---|---|---|---|
| Mendapat nilai pertama | Jumlah perangkat pengantaran nyata pertama, aktivasi 7 hari | Waktu mulai pertama yang layak, tujuan materi, video valid, pengantaran terkonfirmasi, perangkat anonim | Siklus hidup + hasil produksi + hasil simpan | Mengubah korelasi siklus hidup dan Studio; memakai ulang bukti simpan native |
| Nilai berkelanjutan | Produksi ulang hari 7/28 | Pengantaran nyata dari tugas produksi berbeda di perangkat yang sama | Diturunkan dari tabel fakta yang sama | Tidak menambah event "retensi sukses" |
| Hambatan pertama | Tahap mana yang gagal, menunggu, atau tak teramati | Masuk tahap, penerimaan eksekusi, status akhir, klasifikasi error, retry, waktu | Lapisan operasi dan ringkasan eksekusi backend | Menyatukan tahap/percobaan; memperbaiki pengatribusian salah snapshot |
| Ambang konfigurasi | Apakah benar-benar dapat dipakai setelah simpan konfigurasi | Kategori konfigurasi, hasil tes koneksi, Provider yang dipakai eksekusi aktual | Pengaturan dan ringkasan eksekusi | Memakai ulang event simpan/tes; melarang menganggap simpan sebagai koneksi |
| Kualitas | Tingkat kegunaan video jadi, masalah utama | Umpan balik yang diundang, jawaban aktual, pilihan kualitas terkontrol | Umpan balik sampel dapat dilewati + evaluasi materi tetap | Menambah umpan balik terstruktur minimum; teks bebas lewat entri umpan balik independen |
| Sumber pertumbuhan | Saluran mana yang membawa keberhasilan aktual | Kategori sumber, cara bukti, penanda aktivitas, keberhasilan pertama | Pencatatan sumber terkontrol + agregasi situs resmi + buku besar | Saat sumber tidak lengkap, pertahankan unknown; jangan memaksa korelasi lintas situs |
| Peningkatan versi | Perubahan keberhasilan, durasi, cakupan dampak | Versi rilis, sistem, adegan, hasil eksekusi | Fakta bisnis yang sama + diagnostik Sentry | Menyatukan dimensi, tidak menambah lagi event khusus versi |
| Komunitas dan sponsor | Kontribusi berkelanjutan, dana masuk, investasi, nilai kerja sama | Catatan GitHub, investasi, laporan kerja sama, efek Provider | Agregasi platform dan buku besar privat | Tidak dimasukkan ke telemetri aplikasi; memakai ulang klik tautan sponsor |

## 3. Lebih Dahulu Menyatukan Objek Statistik

| Objek | Makna | Siklus Hidup |
|---|---|---|
| Perangkat anonim | Penanda statistik acak di penyimpanan aplikasi saat ini, bukan orang alami | Memakai sistem anonim existing, tidak menambah sidik jari baru |
| `flow_id` | Satu kerja produksi yang jelas, dari impor hingga pengantaran video jadi | Retry, revisi, ekspor ulang dipakai ulang; kerja produksi baru dibuat baru; hanya memetakan proyek internal di lokal |
| `operation_id` | Satu operasi tahap yang dipicu pengguna, termasuk kegagalan sebelum penerimaan | Dibuat saat memicu, transmisi ulang permintaan dipakai ulang; operasi pengguna lagi dibuat baru |
| `attempt_id` | Satu eksekusi tahap yang diterima backend | Penyaringan awal, produksi, render masing-masing punya attempt; retry dibuat baru; dikorelasikan dengan operation/flow |
| `artifact_id` | Satu produk video yang dapat diantar | Unduhan lagi produk yang sama dipakai ulang; produk render versi baru dibuat baru |
| `event_id` | Satu fakta yang sudah terjadi | Observasi ulang dan transmisi dipakai ulang, tidak boleh dibangun ulang tiap polling |

Satu flow dapat punya beberapa tahap, attempt, dan video jadi. Produksi ulang pengguna dinilai dengan flow berbeda; itu adalah agen tugas produksi baru, tidak mengklaim mengenali konten video yang berbeda. Menyalin draft, retry, render ulang secara default tetap milik flow asli, menghindari menciptakan retensi palsu.

Semua ID korelasi eksternal dibuat acak, tidak memuat jalur, judul, ID proyek mentah, hash media, atau informasi yang dapat menyimpulkan kembali materi. Menambah medan jenis ini termasuk perubahan kontrak, perlu menyinkronkan whitelist dan penjelasan privasi.

## 4. Direktori Event Target

### 4.1 Event Penting Tahap Pertama

Nama dapat disesuaikan saat implementasi, tetapi definisi fakta tidak boleh bergeser. Keluarga event terpadu di bawah diperoleh dengan mengadaptasi alur existing, tidak menuntut semua kode bisnis menambah satu set pengiriman independen lagi.

| Event | Waktu Pemicu Tepat / Perekam Tunggal | Medan Khusus Utama | Kebutuhan Bersesuaian |
|---|---|---|---|
| `app_session_started` | UI dapat dioperasikan, modul siklus hidup sekali per eksekusi | `session_id`, `observation_start_kind` | Mulai yang teramati, kohort perangkat baru |
| `workflow_operation_requested` | Pengguna sudah mengajukan operasi valid, akan segera memanggil layanan; lapisan adaptasi operasi terpadu | `flow_id`, `operation_id`, `stage` | Jumlah operasi, masuk tahap |
| `workflow_operation_resolved` | Mendapat hasil diterima/ditolak, atau klien tidak dapat menentukan; lapisan adaptasi operasi terpadu | Sama, `result=accepted/rejected/transport_unknown`, `attempt_id` saat diterima, kode error terkontrol, durasi permintaan | Pembatas hambatan permintaan dan eksekusi backend |
| `workflow_attempt_started` | Backend benar-benar mulai eksekusi, dicatat ringkasan eksekusi | `flow_id`, `operation_id`, `attempt_id`, `stage`, waktu aktual | Waktu antrean/eksekusi |
| `workflow_attempt_finished` | Backend mempersistensikan status akhir eksekusi itu, dicatat ringkasan eksekusi | Sama, `outcome=completed/partial/failed/cancelled`, kode error terkontrol, jumlah target, durasi | Sukses, gagal, retry, sukses parsial |
| `artifact_generated` | Video tersimpan dan lulus pemeriksaan non-kosong/terbaca dasar, dicatat hasil render | `flow_id`, `attempt_id` render, `artifact_id`, `media_kind=video` | Hasil berhasil, membedakan kandidat dan video jadi aktual |
| `artifact_delivery_requested` | Pengguna meminta memperoleh video jadi tertentu, dicatat lapisan adaptasi unduhan | `flow_id`, `artifact_id`, `operation_id` unduhan, `delivery_mode` | Niat pengantaran |
| `artifact_delivery_resolved` | Operasi simpan mendapat hasil yang dapat dikonfirmasi, dicatat lapisan adaptasi unduhan | Sama, `evidence=native_saved/bytes_received`, `outcome=completed/failed/cancelled`, kode error terkontrol | Pengantaran sukses; bukti berbeda dicantumkan terpisah |

Tahap `stage` versi pertama dibatasi `import/screen/produce/render`. Langkah internal seperti transkripsi lebih dahulu dipakai untuk klasifikasi gagal terkontrol, baru diperinci saat ada kebutuhan keputusan, menghindari munculnya banyak event tahap. Pembatalan hanya mencatat hasil batal yang jelas; anomali jaringan tidak sama dengan gagal latar belakang, klien tidak mendapat respons memakai transport_unknown.

Render selesai dan produk dihasilkan berasal dari satu bukti hasil lokal yang sama, masing-masing mengekspresikan hasil eksekusi dan objek produk; menghitung sukses tugas tidak boleh menjumlahkan dua event itu. Jumlah target, jumlah kandidat, dan jumlah video jadi didefinisikan terpisah.

Unduhan tautan native browser hanya boleh mengirim delivery_requested; jika respons non-kosong benar-benar dibaca, dapat mencatat bytes_received, tetapi tidak dihitung simpan disk sukses. Saat tidak ada bukti hasil, jangan memalsukan resolved. Tidak teramati hingga timeout ditandai unknown oleh laporan, tidak menambah status akhir "gagal diduga".

### 4.2 Event Pelengkap untuk Keputusan Spesifik

| Event/Kemampuan Existing | Persyaratan | Prioritas |
|---|---|---|
| Simpan konfigurasi, tes Provider | Memakai ulang kemampuan existing api_key_configured/provider_test_finished/vision_provider terkait, menyatukan ke semantik target `provider_configuration_saved`, `provider_connection_tested`; hanya mengizinkan enum Provider, kategori kemampuan, hasil, kode error; HTTP sukses tidak sama dengan tes model sukses | Selesai serentak dengan analisis hambatan pertama |
| Validasi integrasi halaman pengaturan | `provider_validation_finished`: `provider`, `base_url_host`, `result` (success/failed/skipped), `upstream_error_type` (enum tertutup kontrak laju sukses). Jangan laporkan kunci atau URL lengkap. Simpan sukses tetapi validasi gagal tetap akan mengintersepsi sebelum produksi | Baris B 1.5.7 |
| `quality_feedback_prompted` | Dicatat saat petunjuk benar-benar ditampilkan; sampel terkontrol dan pembatasan frekuensi; punya `prompt_id` acak dan dikorelasikan dengan artifact | Umpan balik kualitas minimum |
| `quality_feedback_submitted` | Dicatat saat pilihan terkontrol diajukan aktif; `prompt_id`, empat tingkat kegunaan, kategori masalah; pengajuan berulang diperlakukan sebagai revisi umpan balik yang sama, tidak dihitung jawaban dari banyak orang | Umpan balik kualitas minimum |
| `acquisition_source_recorded` | Dicatat saat pertama kali memperoleh sumber tepercaya; kategori sumber, kode aktivitas terkontrol, `evidence=campaign/self_report`; unknown dipertahankan di laporan | Atribusi sumber dasar |
| `use_case_reported` | Dicatat saat pengguna aktif memilih skenario pemakaian; enum skenario, unknown/other, jangan menganggap spekulasi model sebagai laporan mandiri | Analisis skenario dasar |
| `sponsor_link_opened` | Mempertahankan medan sponsor/posisi/target terkontrol existing, terus hanya menyatakan klik | Pemakaian ulang |

Umpan balik kualitas terstruktur termasuk pengajuan aktif: jika statistik anonim dimatikan tetapi pengguna jelas mengajukan, terima sesuai aturan umpan balik independen, tanpa melampirkan penanda perangkat atau rantai perilaku; tayangan petunjuk tidak melewati saklar statistik. Umpan balik jenis ini mencantumkan sumber terpisah, tidak boleh digabung ke laju jawaban yang punya penyebut tayangan.

## 5. Medan Umum dan Batas Pengumpulan

Tiap event bisnis dikonstruksi oleh satu entri umum menjadi envelope yang tidak dapat ditimpa pemanggil:

- Versi kontrak (tentatif kontrak baru `business_schema_version=3`), event_id, waktu kejadian, waktu observasi.
- app_version, environment (production/development/validation), runtime (desktop/web), entrypoint (ui; CLI/MCP didesain terpisah kemudian), os.
- Event terkait flow mewarisi `material_origin=user/sample/unknown`, `source_type=file/twitch/youtube/bilibili/other_url`. Unduhan langsung sesi Twitch dihitung twitch, rekaman lokal dipilih manual dihitung file. ID sesi tidak masuk properti event. Sumber yang hilang dicatat unknown.
- `observation_start_kind=fresh_install/existing_install/unknown`: fresh butuh bukti eksekusi pertama lokal aplikasi; upgrade ke versi statistik baru tidak dihitung instalasi baru, saat tidak dapat dikonfirmasi, unknown.
- Skenario memakai laporan mandiri pengguna; durasi hanya dikumpulkan sebagai rentang kasar saat analisis penantian/kegagalan membutuhkannya. Provider memakai enum terkontrol, layanan kustom yang tidak dikenali dihitung other, tidak mengunggah Base URL atau string model apa pun.

Envelope umum dan medan tiap event semuanya menjalankan validasi whitelist waktu berjalan, menolak ekspansi objek apa pun. Isi materi bisnis, jalur, judul, Key, dan kontak tidak masuk rantai ini. Isi gagal mentah tetap di lokal; yang diunggah adalah klasifikasi terkontrol.

Catatan eksekusi lokal tidak sama dengan punya wewenang melaporkan. Hanya kumpulkan kerja yang terdaftar jelas selama statistik diaktifkan; saat dimatikan, berhenti segera dan bersihkan catatan analisis/pemetaan yang akan dikirim, pertahankan data bisnis yang diperlukan. Membuka ulang tidak memindai kerja historis untuk pengiriman tambahan. Umpan balik independen diproses sesuai aturan pengajuan aktifnya.

Backend lebih dahulu menyediakan fakta persistensi lokal; pengiriman eksternal tetap lewat lapisan adaptasi yang terikat persetujuan. Tidak boleh secara default mengaktifkan pengiriman penuh backend untuk melengkapi data.

## 6. Perhitungan Metrik: Sebaiknya Diturunkan dari Fakta

| Metrik | Aturan Perhitungan | Apa yang Tidak Ditambahkan |
|---|---|---|
| Perangkat produksi sukses per minggu | Deduplikasi perangkat yang dalam minggu statistik terjadi minimal sekali materi user, video valid, native_saved terkonfirmasi; sisi berjalan/bukti dicantumkan terpisah | Tidak menambah event "pengguna aktif" |
| Keberhasilan pertama | Pengantaran layak paling awal per perangkat yang sama; membedakan riwayat penuh dan "observasi pertama di bawah kontrak baru" | Tidak memakai nilai boolean klien untuk menyatakan pertama-seumur-hidup |
| Aktivasi 7 hari | Kohort fresh_install yang dapat dikonfirmasi, pengantaran layak dalam 7×24 jam setelah mulai dapat-diuoperasi pertama / kohort teramati yang sudah penuh jendela | Tidak memakai jumlah unduhan sebagai penyebut |
| Produksi ulang 7/28 hari | Pengantaran layak lagi dari flow berbeda dalam jendela setelah pengantaran layak paling awal; hanya kohort matang | Tidak menambah "event retensi" |
| Sukses sekali dan pemulihan retry | Urutan eksekusi per stage dalam flow menilai attempt pertama dan hasil kemudian; dilaporkan per tahap | Tidak menganggap tahap berbeda sebagai retry |
| Kelengkapan status akhir | Setelah batas observasi tetap, attempt yang diterima dicantumkan terpisah status akhir dikenal, masih berjalan, tidak diketahui; awal dapat pakai 24 jam, tugas panjang dilaporkan terpisah | Tidak mengekstrapolasi cakupan pengumpulan dari seluruh pengguna |
| Durasi pengantaran pertama | Dari mulai layak ke pengantaran dan dari permintaan impor ke pengantaran masing-masing dihitung; selisih negatif/anomali jam jelas diisolasi | Tidak menganggap durasi eksekusi sebagai durasi seluruh perjalanan |
| Distribusi umpan balik kualitas | Distribusi jawaban per prompt yang dideduplikasi; laju jawaban tayangan hanya dihitung dengan cakupan pengumpulan dan antrean sampel yang sama | Tidak menganggap yang tidak menjawab sebagai puas |
| Efek sumber | Keberhasilan pertama layak di bawah sumber yang tercatat; mencantumkan unknown, laporan mandiri, sumber tautan | Tidak mengatribusikan seluruh peningkatan selama periode aktivitas ke aktivitas |

Kohort adalah sekelompok perangkat yang terbentuk dari titik awal yang sama. Saat data historis tidak lengkap, nama grafik harus menulis "keberhasilan pertama yang teramati"; aktivasi pengguna baru ketat hanya memakai antrean perangkat baru yang layak. Sebelum dan sesudah rilis tidak boleh disambung tanpa penanda.

## 7. Bagaimana Menangani Telemetri Existing

| Event/Implementasi Saat Ini | Keputusan |
|---|---|
| app_installed/app_opened | Pertahankan definisi historis, kontrak baru memakai mulai dapat-diuoperasi nyata dan sumber observasi pertama; jangan menafsirkan ulang app_installed lama sebagai instalasi presisi |
| video_imported/clips_exported/processing_failed | Dibekukan sebagai sinyal historis legacy; dieksklusi dari metrik baru, data lama tidak dihapus |
| operation requested/accepted/request_failed lama | Memakai ulang ide pembungkusan terpadu, menambah tahap bisnis dan transpor tidak-diketahui yang jelas; dipetakan ke keluarga event target |
| studio_* requested/accepted/finished | Memakai ulang titik hook bisnis, melengkapi korelasi dan fakta yang tidak dapat diubah; beralih bertahap ke kontrak terpadu, menghindari mempertahankan selamanya dua logika pengiriman independen |
| studio_download_saved/failed | Memakai ulang hasil native nyata, menambah korelasi video jadi/tugas dan klasifikasi terkontrol |
| media_download_received | Mempertahankan tingkat bukti "menerima byte", tidak dinaikkan jadi "simpan sukses" |
| social_publish_* | Mempertahankan batas existing, fase pertama tidak dijadikan titik akhir aktivasi utama; scheduled/inbox tidak sama dengan sudah dipublikasikan |
| pageview, simpan draft, salin, tulis ulang, dll. | Boleh dipertahankan sebagai diagnostik; saat tidak ada kebutuhan keputusan, jangan terus menambah granularitas tayangan/klik |
| feedback_submitted | Mempertahankan kontrak umpan balik aktif independen, tidak menuntut digabung paksa dengan perilaku anonim |

Migrasi perlu satu matriks kontrak/versi dan tanggal peralihan. Penerimaan sebaiknya dilakukan di validation; jika butuh pengiriman ganda produksi, harus ditetapkan batas waktu jelas dan kondisi filter metrik baru. Dilarang menjumlahkan dua set event langsung.

## 8. Urutan Pengantaran dan Penerimaan

1. **Bekukan metrik dan kamus fakta.** Tulis satu set sampel yang dapat dihitung manual untuk tiap metrik; konfirmasi metrik mana yang fase satu hanya dapat menampilkan unknown.
2. **Satukan identitas dasar dan bukti hasil.** Perbaiki lebih dahulu gerbang privasi, pengatribusian tahap salah; selesaikan flow/attempt/artifact dan ringkasan status akhir lokal.
3. **Hubungkan satu jalur desktop nyata.** Dari materi nyata hingga simpan, mencakup gagal, retry, unduhan berulang; baru mengadaptasi entri lain. Browser mempertahankan batas bukti nyatanya.
4. **Hasilkan metrik penanggung jawab.** Aktivasi/pemakaian ulang diturunkan dari fakta di atas, lebih dahulu validasi kelengkapan; kohort baru menampilkan laju final setelah jendela matang.
5. **Lengkapi umpan balik kualitas minimum, sumber, skenario.** Menyinkronkan situs resmi/komunitas/buku besar privat agar laporan mingguan dapat membimbing aksi nyata.

### Sampel Bisnis Wajib Tes

- Dua materi diproduksi bersamaan: A gagal, B sukses, tidak boleh tercampur jadi A sukses.
- Flow yang sama produksi pertama gagal, retry sukses: satu kali gagal pertama, satu kali pemulihan, satu flow sukses.
- Video yang sama disimpan tiga kali: tiga operasi pengantaran, satu produk, satu perangkat sukses, tidak dihitung produksi ulang.
- Materi contoh selesai lalu materi nyata gagal: pemanduan contoh sukses, aktivasi nyata belum sukses.
- API timeout tetapi latar belakang selesai: hasil permintaan tidak diketahui, hasil eksekusi selesai, tidak boleh mencatat dua kali gagal.
- Frontend ditutup lalu latar belakang selesai, dibuka lagi: pulihkan fakta sesuai attempt asli, tidak boleh memalsukan tugas baru atau kehilangan keanggotaan tahap.
- Tugas selesai setelah statistik ditutup: tidak melapor tambahan; membuka ulang tidak memutar ulang catatan selama periode ditutup.
- Upgrade setelah memasang versi lama: observasi pertama kontrak baru tidak dihitung instalasi baru.
- Browser klik unduh: hanya niat, tidak dihitung simpan desktop sukses.
- Dua target satu sukses satu gagal dan produk sukses sudah disimpan: partial target dan satu pengantaran sukses berdiri berdampingan, tidak saling menimpa.
- Jendela 7/28 hari belum penuh: tampilkan sedang diobservasi, tidak masuk penyebut konversi matang.
- Hanya development/validation yang menerima data: dashboard produksi menampilkan tidak ada data, tidak menampilkan laju sukses bisnis nol.

Penerimaan final dilakukan penanggung jawab dengan mencocokkan metrik memakai sampel yang diketahui, bukan hanya memeriksa "PostHog muncul event baru." Putaran ini hanya menghasilkan spesifikasi, tidak menambah pengumpulan, tidak mengubah dashboard online, dan tidak mengaktifkan pengiriman balik apa pun.
