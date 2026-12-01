# Kebijakan Privasi AutoClip

*[Versi Bahasa Inggris →](./PRIVACY.en.md)*

**Tanggal Efektif: 3 Juni 2026**
**Terakhir Diperbarui: 9 Oktober 2026**

> ⚠️ Dokumen ini adalah draf template, silakan tinjau oleh penasihat hukum sebelum peluncuran (lihat "Pasal yang Perlu Tinjauan Hukum" di akhir).

AutoClip (dalam dokumen ini disebut "perangkat lunak kami") adalah alat pemotong video desktop yang **berprioritas lokal**. Kami sangat menghargai privasi Anda. Kebijakan ini menjelaskan bagaimana kami mengumpulkan, menggunakan, menyimpan, dan melindungi informasi Anda, serta hak-hak Anda.

Kebijakan ini disusun berdasarkan undang-undang dan peraturan Republik Rakyat Tiongkok, termasuk Hukum Perlindungan Informasi Pribadi, Hukum Keamanan Siber, dan Hukum Keamanan Data.

---

## I. Prinsip Inti: Prioritas Lokal

- **Pengeditan dan rendering dilakukan di perangkat Anda.** Video, audio, dan file proyek disimpan di perangkat Anda, tidak diunggah ke server kami.
- Ketika Anda menggunakan model cloud, data dikirim langsung ke penyedia tersebut, tidak melalui server kami. Rute subtitle mengirim subtitle atau teks terkait. Ketika Anda secara eksplisit mengaktifkan model visual cloud, frame sampling dan teks yang diperlukan juga dikirim. Biaya bergantung pada penyedia yang dipilih.
- **Kunci API pihak ketiga yang Anda konfigurasi** (Qwen, OpenAI, Gemini, DeepSeek, Doubao Seed, Kimi, GLM, Grok)**hanya disimpan di perangkat Anda**, tidak diunggah, dan tidak muncul dalam statistik apa pun. Ollama / LM Studio menggunakan layanan lokal.
- Kami **tidak mengumpulkan** nama, nomor telepon, atau dokumen identitas Anda. Alamat email hanya diterima ketika Anda mengirim feedback dan secara eksplisit menyertakan informasi kontak, dan tidak ditulis ke postingan GitHub publik.

---

## II. Informasi yang Kami Kumpulkan

### 2.1 Statistik Penggunaan Anonim (Saat Ini Diaktifkan)

Untuk memahami penggunaan fitur, menemukan dan memperbaiki masalah, serta meningkatkan produk, perangkat lunak ini mengumpulkan data penggunaan **anonim** melalui **PostHog**. Data ini **tidak berisi** konten video, subtitle/teks transkripsi, nama file, atau kunci API Anda.

| Kategori | Spesifikasi Khusus | Kegunaan |
|------|---------|------|
| Perangkat dan Lingkungan | Jenis sistem operasi, arsitektur CPU, versi aplikasi, bahasa sistem | Adaptasi dan troubleshooting |
| Perilaku Penggunaan | Acara operasi seperti peluncuran aplikasi, akses halaman, impor materi, ekspor klip, penyimpanan konfigurasi | Mengukur penggunaan fitur dan konversi |
| Hasil Operasi | Pemrosesan berhasil/gagal, tahap kegagalan dan kode error | Meningkatkan stabilitas |
| Identifikator Anonim | Identifikator perangkat yang dihasilkan secara acak (disimpan di perangkat, tidak terkait dengan identitas nyata) | Membedakan perangkat independen, menghitung retensi |

| Relasi Alur | Penanda alur, operasi, percobaan, dan video yang dihasilkan yang dibuat secara acak secara independen; kategori materi contoh/pengguna; pengantar konfigurasi, uji koneksi, kategori pengaturan, dan enumerasi serta jumlah hasil penembakan | Membedakan pengalaman contoh dengan penggunaan nyata, mengaitkan tahap dan hasil; tidak mengirim ID proyek/tugas internal, nama model, alamat, atau konten |

Pemetaan relasi alur hanya disimpan di perangkat, aktivitas terbaru maksimum 500 proyek dalam 35 hari, maksimum 100 penanda video per proyek; dihapus ketika statistik penggunaan ditutup. File proyek Studio juga mempertahankan maksimum 100 keadaan eksekusi ringkas untuk pemulihan keadaan pengamatan, tidak berisi video atau teks prompt; ini adalah data proyek lokal, menutupi statistik tidak akan menghapus file proyek.

- **Anonimitas**: Kami menggunakan identifikator perangkat yang dihasilkan secara acak, tidak membuat profil pengguna yang dapat mengidentifikasi identitas Anda.
- **Penerima data**: PostHog Inc., data disimpan di server wilayah **Amerika Serikat** (lihat Pasal VI "Lintas Batas Data").
- **Penyangga lokal**: Event disanggang secara batch di perangkat sebelum dikirim, gangguan jaringan tidak mempengaruhi penggunaan normal perangkat lunak.
- **Sakelar fitur**: Hanya ketika "Statistik Penggunaan Anonim" diaktifkan, nilai boolean atau enumerasi sakelar fitur akan diminta ke PostHog, untuk menentukan apakah menampilkan antarmuka yang belum sepenuhnya dirilis. Menutup statistik tidak akan mengirim permintaan seperti itu, semua fitur baru menggunakan nilai default build. Nilai sakelar tidak berisi video, subtitle, atau kunci. "Fitur Eksperimental" di perangkat hanya disimpan di komputer ini, dan hanya muncul di pengaturan build pengembangan, tidak ditampilkan di versi resmi.

### 2.2 Laporan Crash (Opsional, Default Aktif)

Untuk memperbaiki crash dan pengecualian yang tidak ditangani, perangkat lunak dapat mengirim stack crash melalui **Sentry**. Hanya dikirim ketika alamat pelaporan dikonfigurasi di build, dan Anda tidak menutupi "Laporan Crash".

| Kategori | Spesifikasi Khusus | Kegunaan |
|------|---------|------|
| Stack Error | Jenis pengecualian, stack, versi aplikasi, sistem operasi | Melokalisasi crash |
| Lingkungan Operasi | Frontend / backend Python, mode desktop atau web | Membedakan proses yang mengalami error |

Laporan crash **tidak berisi** konten video, subtitle/teks transkripsi, nama file, atau kunci API. `send_default_pii` dimatikan, klien tidak secara aktif mengatur identifikator pengguna atau mengirim field IP; penerima masih dapat memperoleh informasi sumber dari koneksi jaringan, dan mungkin menyimpulkan wilayah sekitar berdasarkan itu.

- **Penerima data**: Functional Software, Inc. (Sentry), wilayah server bergantung pada proyek yang kami buat (rencana saat ini Amerika Serikat).
- **Dapat ditutup**: Pengaturan → Aplikasi → "Laporan Crash". Setelah ditutup, ditulis ke `privacy.json` lokal, frontend dan backend memeriksa sakelar sebelum mengirim event error baru; request jaringan yang sudah dikirim tidak dapat ditarik kembali.
- **Ketika alamat pelaporan tidak dikonfigurasi**: Tidak akan membangun koneksi apa pun ke Sentry.

### 2.3 Informasi yang Anda Berikan Secara Aktif

- **Feedback dalam aplikasi**: Teks yang Anda tulis di kotak feedback, jenis yang dipilih, informasi kontak opsional, serta versi, sistem, arsitektur, nama model, tahap kegagalan, dan ringkasan error saat itu, akan **dikirim ke PostHog terlebih dahulu** setelah Anda mengklik "Kirim", lalu kami tulis ke GitHub publik: masalah masuk ke Issue, ide dan lainnya masuk ke Discussions. Email opsional hanya masuk ke catatan penerima maintainer, tidak ditulis ke postingan publik. Ini adalah pengiriman aktif Anda, bukan pengumpulan diam-diam; pengiriman tidak bergantung pada sakelar "Statistik Penggunaan Anonim". Konten video, subtitle, dan kunci API tidak termasuk; jika muncul teks bergaya kunci dalam ringkasan error, akan di-blur sebelum dikirim.
- **Akun/Cookie platform pihak ketiga**: Ketika Anda menggunakan fungsi unduh atau unggah platform seperti Bilibili, YouTube, dll., kredensial login terkait (Cookie, dll.) **hanya disimpan di perangkat Anda**, digunakan untuk menyelesaikan operasi yang Anda inisiasi, kami tidak mengumpulkan atau mengunggah.

### 2.4 Informasi yang Tidak Kami Kumpulkan

- Konten asli video/audio Anda (server kami tidak menerima; model visual cloud yang Anda aktifkan akan menerima frame sampling)
- Konten subtitle, teks transkripsi (server kami tidak menerima; rute subtitle akan mengirim subtitle atau teks terkait ke penyedia yang Anda pilih)
- Teks jelas kunci API pihak ketiga
- Informasi pribadi pengenal seperti nama, nomor telepon, lokasi, dokumen identitas. Email hanya dikumpulkan ketika Anda secara eksplisit mengisinya dalam feedback, dan tidak dipublikasikan ke GitHub

" tidak mengumpulkan" di atas merujuk pada AutoClip dan server kami. Layanan cloud yang Anda konfigurasi secara mandiri akan menerima subtitle, teks yang diperlukan untuk rute tersebut, atau frame sampling dan teks yang diperlukan.

---

## III. Bagaimana Kami Menggunakan Informasi

Kami hanya menggunakan data anonim di atas untuk:

1. Statistik penggunaan fitur dan corong produk (seperti konversi impor ke produksi);
2. Menemukan dan memperbaiki kecacatan, meningkatkan stabilitas dan performa;
3. Menilai efek perubahan desain, merencanakan arah produk.

Kami **tidak akan** menggunakan data tersebut untuk iklan, dan **tidak akan** menjual informasi Anda apa pun.

---

## IV. Pilihan dan Hak Anda

### 4.1 Menutup Statistik Penggunaan dan Laporan Crash

Anda dapat secara terpisah menutupi "Statistik Penggunaan Anonim" dan "Laporan Crash" di **Pengaturan → Aplikasi** kapan saja. Penutupan segera menghentikan pelaporan yang sesuai, pengaturan ini tetap efektif setelah restart. Menutup statistik anonimitas tidak akan lagi meminta sakelar fitur. Menutup statistik anonimitas tidak akan mencegah Anda mengirim secara aktif di kotak feedback; pengiriman terpisah itu adalah aksi terpisah.

### 4.2 Hak Legal Anda

Berdasarkan Hukum Perlindungan Informasi Pribadi, dalam cakupan yang berlaku Anda berhak:

- Mengetahui, memeriksa, menyalin;
- Mengoreksi, melengkapi;
- Menghapus;
- Mencabut persetujuan (yaitu menutup sakelar statistik);
- Membatalkan akun (akan berlaku setelah fitur akun diluncurkan).

Jika perlu exercising hak-hak di atas atau mengajukan komplain, hubungi kami melalui kontak di akhir dokumen.

---

## V. Penyimpanan dan Retensi Data

- **Data lokal** (proyek, video, subtitle, konfigurasi, kunci): Disimpan di perangkat Anda, sepenuhnya dikontrol oleh Anda; menghapus proyek akan membersihkan data proyek tersebut. Uninstal perangkat lunak secara default mempertahankan data ini, memudahkan penggunaan kembali setelah instalasi ulang:
  - Windows: Memilih "Hapus juga data AutoClip (proyek, pengaturan, kunci API)" saat uninstal akan menghapus `%APPDATA%\AutoClip` dan data WebView aplikasi (`%APPDATA%\com.autoclip.desktop`, `%LOCALAPPDATA%\com.autoclip.desktop`); default tidak dipilih. Uninstal diam-diam hanya menghapus ketika `/DELETEAPPDATA` secara eksplisit dikirim, cakupan penghapusan sama dengan ketika dipilih; instalasi upgrade tidak pernah menghapus.
  - macOS / Linux: Silakan hapus direktori data secara manual `~/Library/Application Support/AutoClip` atau `~/.local/share/AutoClip`.
- **Data statistik anonim**: Disimpan di PostHog, periode retensi mengikuti strategi retensi data yang kami tetapkan (default tidak lebih dari **12 bulan**), dibersihkan secara otomatis atau dianonymize setelah kedaluwarsa.
- **Laporan crash**: Disimpan di Sentry, default tidak lebih dari **90 hari**.

---

## VI. Lintas Batas Data

Statistik penggunaan anonim disimpan oleh PostHog, laporan crash disimpan oleh Sentry di server wilayah **Amerika Serikat**, mungkin melibatkan penyediaan informasi pribadi ke luar wilayah Republik Rakyat Tiongkok. Kami telah berusaha membatasi data transmisi yang ditransfer menjadi data teknis yang tidak dapat mengidentifikasi identitas. **[Item Tinjauan Hukum: Jalur kepatuhan untuk penyediaan lintas batas (persetujuan terpisah / kontrak standar / evaluasi keamanan) perlu dikonfirmasi berdasarkan Bab III Hukum Perlindungan Informasi Pribadi]**

---

## VII. Layanan Pihak Ketiga

| Layanan | Penyedia | Kegunaan | Kebijakan Privasi |
|------|--------|------|---------|
| Analisis Produk | PostHog Inc. | Statistik penggunaan anonim | https://posthog.com/privacy |
| Pelaporan Crash | Functional Software, Inc. (Sentry) | Stack crash (dapat ditutup) | https://sentry.io/privacy/ |
| Model AI Pihak Ketiga (dikonfigurasi sendiri) | Qwen, OpenAI, Gemini, DeepSeek, Doubao Seed, Kimi, GLM, Grok; lokal untuk Ollama / LM Studio | Rute cloud subtitle mengirim subtitle atau teks; rute visual cloud mengirim frame sampling dan teks yang diperlukan. Preset lokal tetap di perangkat. Kunci disimpan di perangkat, dipanggil langsung oleh Anda | Lihat kebijakan masing-masing penyedia |
| Platform Video (penggunaan mandiri) | Bilibili / YouTube, dll. | Unduh/unggah yang Anda inisiasi | Lihat kebijakan masing-masing platform |

Ketika Anda secara langsung memanggil layanan AI pihak ketiga dalam perangkat lunak ini, aliran data terkait dan aturan privasi berlaku sesuai kebijakan privasi penyedia layanan tersebut. Kami tidak meneruskan, tidak menyimpan subtitle, teks, atau frame sampling tersebut. Agen model cloud kami sendiri belum diaktifkan, lihat Pasal X.

---

## VIII. Privasi Anak

Perangkat lunak ini ditujukan untuk pengguna profesional dewasa, **tidak ditujukan untuk anak di bawah 14 tahun**, kami tidak secara aktif mengumpulkan informasi pribadi anak.

---

## IX. Langkah Keamanan

Kami mengambil langkah teknis dan manajerial yang masuk akal untuk melindungi keamanan data, termasuk: enkripsi transmisi (HTTPS), minimasi pengumpulan, anonymization, kunci tidak meninggalkan perangkat, dll. Namun mohon dipahami, transmisi internet tidak dapat dijamin sepenuhnya aman.

---

## X. Fitur yang Direncanakan (Saat Ini Belum Diaktifkan)

Fitur-fitur berikut ada dalam perencanaan produk kami, **saat ini belum diluncurkan, tidak mengumpulkan data terkait apa pun**. Sebelum diluncurkan secara resmi, kami akan memperbarui kebijakan ini, memberi tahu secara eksplisit, dan **memperoleh persetujuan terpisah Anda** ketika melibatkan informasi pribadi:

- **Sistem Akun**: Pendaftaran/login opsional di masa depan untuk menyinkronkan konfigurasi, kuota penggunaan, dll. Saat itu, informasi akun yang diperlukan akan dikumpulkan.
- **Agen LLM Cloud**: Jika di masa depan Anda memilih menggunakan agen model yang kami hosting, **subtitle/teks transkripsi akan diteruskan melalui server agen kami** untuk menyelesaikan pemrosesan AI. Fitur ini opsional, sebelum diaktifkan teks tidak meninggalkan perangkat.
- **Pembayaran dan Metrik**: Masa depan mungkin memperkenalkan isi ulang, langganan, dll., yang akan memproses informasi transaksi melalui saluran pembayaran yang sesuai.

---

## XI. Pembaruan Kebijakan

Ketika cara pengolahan data berubah, kami akan memperbarui kebijakan ini dan memodifikasi tanggal "Terakhir Diperbarui"; perubahan besar akan memberi tahu Anda melalui notifikasi dalam aplikasi, dll.

---

## XII. Kontak Kami

Jika ada pertanyaan, komentar, atau komplain mengenai kebijakan privasi ini atau pengolahan informasi pribadi, hubungi:

- Email: **christine95zhouye@gmail.com**
- Situs Web: **https://zhouxiaoka.github.io/autoclip_intro/**

---

---

## Daftar Periksa Kepatuhan (Compliance Checklist)

| Regulasi | Status | Keterangan |
|------|------|------|
| Hukum Perlindungan Informasi Pribadi (PIPL) | ⚠️ Sebagian | Saat ini data anonim, jalur lintas batas dan persetujuan terpisah perlu konfirmasi hukum |
| Hukum Keamanan Data / Hukum Keamanan Siber | ✅ Cukup Sesuai | Prioritas lokal, minimasi pengumpulan |
| GDPR (jika untuk pengguna UE) | ⚠️ Perlu Evaluasi | Saat ini PostHog menggunakan wilayah AS; jika berkembang ke UE perlu evaluasi dasar hukum dan wilayah UE |
| CCPA (jika untuk pengguna California) | ⚠️ Perlu Evaluasi | Evaluasi sebelum rilis luar negeri |
| COPPA / Perlindungan Anak | ✅ Tidak Berlaku | Tidak ditujukan untuk anak |

## Pasal yang Perlu Tinjauan Hukum

| Pasal | Alasan | Prioritas |
|------|------|--------|
| Pasal VI Lintas Batas Data (PostHog AS) | PIPL memerlukan jalur kepatuhan yang jelas untuk penyediaan lintas batas (persetujuan terpisah / kontrak standar / evaluasi keamanan) | Tinggi |
| Kualifikasi "Anonim" | Apakah identifikator perangkat + data perilaku constitutes informasi pribadi yang dapat diidentifikasi, mempengaruhi apakah perlu persetujuan terpisah | Tinggi |
| Pasal V Periode Retensi Data | Perlu mengisi dan memverifikasi durasi retensi spesifik | Sedang |
| Pasal X Fitur Direncanakan (agen cloud memproses teks pengguna) | Perlu ditulis ulang menjadi klausul resmi dan persetujuan terpisah sebelum peluncuran | Sedang (sebelum peluncuran) |
| Rilis Luar Negeri (GDPR/CCPA) | Tambahkan bab yang sesuai sebelum berkembang ke pasar luar negeri | Rendah (Berdasarkan Roadmap Phase 3) |

## Daftar Periksa Implementasi

- [x] Isi email kontak, alamat situs web/repositori, periode retensi data
- [ ] Tinjauan hukum jalur lintas batas dan "persetujuan terpisah"
- [ ] Tampilkan titik masuk kebijakan privasi / prompt persetujuan pada peluncuran pertama dalam aplikasi
- [ ] Publikasikan kebijakan yang sama di situs web dan jaga konsistensi versi
- [ ] Tambahkan tautan kebijakan ini di samping sakelar "Privasi dan Data" di halaman pengaturan
- [ ] Atur strategi retensi data di backend PostHog, konsisten dengan Pasal V
- [ ] Perbarui kebijakan ini dan pemicu persetujuan ulang sebelum peluncuran akun / agen cloud / pembayaran
