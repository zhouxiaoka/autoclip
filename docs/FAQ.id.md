# Pertanyaan Umum dan Pemecahan Masalah

[Bahasa Inggris](FAQ.en.md) · [Panduan Instalasi](USER_INSTALLATION_GUIDE.id.md) · [Kembali ke Beranda](../README.id.md)

## Biaya, Model, dan Data

### Apakah AutoClip berbayar? Apakah saya memerlukan API Key?

AutoClip itu sendiri tetap gratis dan open source (MIT). Penggunaan model cloud ditagih oleh penyedia layanan yang Anda pilih; hubungi penyedia untuk informasi harga, kuota, dan ketersediaan model. Preset Ollama / LM Studio tidak memerlukan API Key cloud, tetapi membutuhkan model yang sudah diunduh dan perangkat keras yang memadai. Whisper lokal membutuhkan komponen suara dan file model terpisah.

Sejak **v1.3.2**, penerbitan ke luar negeri memerlukan akun [Upload-Post](https://www.upload-post.com) Anda sendiri. Tier gratis dan berbayar, serta batas harian untuk TikTok, YouTube, Instagram, dan platform lainnya, mengikuti halaman Upload-Post. Ini bukan jaminan dari AutoClip.

### Apakah video diunggah? Apakah saya bisa bekerja secara offline?

Pengeditan dan rendering tetap di perangkat Anda, dan video tetap disimpan di sana. Rute subtitle mengirim subtitle atau teks terkait ke penyedia cloud yang Anda pilih. Model visual cloud juga mengirim frame yang di-sampling dan teks yang diperlukan. Biaya bergantung pada penyedia tersebut. Video hasil hanya meninggalkan mesin setelah Anda mengklik Publikasikan, dan hanya ke platform yang Anda hubungkan. Anda juga bisa mengunduhnya tanpa memublikasikan. Analitik penggunaan dan pelaporan error bergantung pada versi, konfigurasi build, dan pengaturan; lihat [catatan privasi](PRIVACY.md). Halaman Publikasikan tersedia di **v1.3.2**.

Setelah Anda memiliki rekaman lokal, model bahasa lokal, dan model suara yang diperlukan, pemrosesan lokal inti tidak memerlukan layanan model cloud. Unduhan video, instalasi komponen, unduhan model, dan pembaruan masih memerlukan akses internet. Pemrosesan lokal tidak berarti semua fitur dapat tanpa koneksi internet.

### Rekaman apa yang paling cocok?

Analisis subtitle adalah default, sehingga wawancara, podcast, kuliah, komentar lisan, dan rekaman siaran langsung dengan ucapan yang jelas adalah pilihan yang bagus. Gameplay dapat diedit dari gambar: di Pengaturan → Penyedia dan model, beralih ke model yang mampu melihat gambar. Frame yang di-sampling dikirim ke model tersebut dan ditagih oleh penyedia. Satu game contoh tidak mewakili semua game. Tinjau batas, crop, dan salinan Anda sendiri. Tidak ada klaim tentang kinerja iklan. Musik atau rekaman yang mengandalkan gambar, tanpa model yang mampu melihat gambar, mungkin tidak memiliki cukup informasi subtitle untuk mengidentifikasi highlight. Tidak ada jaminan jumlah atau kualitas klip.

Untuk melihat hasil sebelum mengonfigurasi apa pun: saat beranda belum memiliki proyek, klik "Lihat contoh proyek". Contoh termasuk dalam installer (`source.mp4` dan `source.srt`) dan tidak memerlukan API Key. Ini bukan unduhan sampel terpisah.

Setelah itu, gunakan klip 3–5 menit Anda sendiri dengan ucapan yang jelas, preferably dengan `.srt` yang tepat waktunya. Gunakan file lokal atau Bilibili, dan pastikan Anda memiliki hak untuk menggunakannya.

Langkah pengaturan ada di [panduan instalasi](USER_INSTALLATION_GUIDE.id.md#lihat-contoh-lalu-gunakan-klip-anda-sendiri); titik yang macet ada di [Diskusi #128](https://github.com/zhouxiaoka/autoclip/discussions/128).

## Instalasi dan Pemulaan

### File mana yang harus saya unduh?

Di [Releases](https://github.com/zhouxiaoka/autoclip/releases/latest), pilih `aarch64.dmg` untuk Mac Apple Silicon atau `x64-setup.exe` untuk Windows x64. Tidak ada build desktop Intel Mac; gunakan Docker atau CLI, sama seperti Linux. Periksa aset rilis aktual; `Source code` bukan installer desktop. Untuk tampilan pertama, gunakan "Lihat contoh proyek" di aplikasi. Contoh ada di dalam installer.

Di macOS 15 dan selanjutnya, klik sekali. Jika macOS memblokir aplikasi, buka Pengaturan Sistem → Privasi & Keamanan → Buka Tetap ([catatan Apple](https://developer.apple.com/news/?id=saqachfa)). Di macOS lama, klik kanan aplikasi dan pilih Buka. Jika SmartScreen Windows muncul, pilih Info Lainnya → Tetap Jalankan. Penggunaan rutin tidak memerlukan hak administrator. Detail ada di [panduan instalasi](USER_INSTALLATION_GUIDE.id.md).

### Bagaimana jika aplikasi kosong atau tidak dapat terhubung ke backend?

1. Keluar sepenuhnya dan mulai ulang sekali, menjaga direktori data Anda.
2. Periksa ruang disk gratis dan catat error pasti dan tahap yang gagal.
3. Port backend desktop dikelola oleh launcher; periksa log startup daripada mengasumsikan port 8000. Docker menggunakan port 3000 untuk web UI dan 8000 untuk API secara default.
4. Di mode web, nonaktifkan terjemahan halaman browser dan muat ulang jika diaktifkan.
5. Untuk Docker, jalankan `docker compose ps` dan `docker compose logs --tail=100 autoclip celery-worker`; lihat [panduan Docker](DOCKER.id.md).

### Mengapa pengujian koneksi model gagal?

Periksa bahwa penyedia, nama model, API key, Base URL, dan region cocok, dan bahwa akun Anda memiliki akses ke model. Mulai Ollama / LM Studio dan muat model terlebih dahulu. Endpoint default adalah `http://localhost:11434/v1` dan `http://localhost:1234/v1` masing-masing.

Di dalam Docker, `localhost` mengacu pada container. Lihat [panduan Docker](DOCKER.id.md) untuk akses model host. Untuk error proxy, TLS, atau timeout, periksa tujuan aktual dan konfigurasi jaringan. Jangan pernah menyertakan API key lengkap dalam laporan.

## Subtitle, Analisis, dan Ekspor

### Bagaimana cara memilih analisis subtitle atau analisis visual game?

Sejak **v1.4.0** ada dua rute. Analisis subtitle tetap default, termasuk untuk pengaturan yang ada. Untuk mengedit dari gambar, pilih model yang mampu melihat gambar di Pengaturan → Penyedia dan model. Setelah Anda mengonfirmasi, rute visual menemukan event terpisah dalam rekaman gameplay, menghasilkan highlight dan draft promosi yang dapat diedit, dan Anda mengeditnya di editor bersama. Impor yang belum dikonfirmasi dapat dilanjutkan. Pemahaman dan pemotongan hanya dimulai setelah konfirmasi.

Satu game contoh tidak mewakili semua game. Tinjau batas, crop, dan salinan Anda sendiri. Tidak ada klaim tentang kinerja iklan. v1.4.0 tidak termasuk gerakan CTA, kartu akhir merek generatif, atau subtitle karaoke / per kata.

### Bagaimana visual analysis ditagih? Apakah frame dikirim?

Pemotongan dan rendering tetap di mesin Anda. Rute subtitle mengirim subtitle atau teks terkait. Model visual cloud mengirim frame yang di-sampling dan teks yang diperlukan. Biaya bergantung pada penyedia yang Anda pilih; tidak ada harga tunggal. Preset Ollama / LM Studio lokal tidak ditagih oleh penyedia cloud, tetapi mereka masih membutuhkan model dan perangkat keras Anda sendiri. Impor yang belum dikonfirmasi tidak memulai pemahaman atau pemotongan.

### Bagaimana jika saya tidak memiliki subtitle? Format apa yang dapat saya impor?

Impor file lokal menerima `.srt` opsional. Ketika sumber tidak memiliki subtitle, atau Whisper lokal tidak dapat diinstal atau terlalu lambat, beralih ke transkripsi cloud Bailian (`qwen-audio-3.1-asr-flash`, sekitar 0,1 yuan per jam audio; tagihan Alibaba Cloud adalah biaya aktual). Audio diunggah ke cloud.

Buka Pengaturan → Model default → "Ucapan ke subtitle" dan pilih model tersebut. Jika impor diblokir, klik "Gunakan transkripsi cloud".

Buat API Key Bailian dalam dua langkah:

1. Daftarkan atau klaim penawaran dengan tautan rekomendasi penulis: <https://www.aliyun.com/benefit?userCode=qmyj6jch>
2. Kemudian buat API key di <https://bailian.console.aliyun.com/> dan tempel ke Pengaturan.

Anda masih dapat menggunakan Whisper lokal. Video tanpa subtitle harus mengunduh komponen transkripsi lokal pertama kali (sekitar 220 MB, sekitar 15 menit pada jaringan lambat). Jika Anda tidak ingin menunggu, beralih ke transkripsi cloud. Pengguna CLI dapat menginstal `faster-whisper`. Konversi format subtitle lain ke SRT yang tepat waktunya daripada mengasumsikan setiap format diterima.

### Bagaimana jika menginstal Whisper di Windows masih mengatakan mlx-whisper hanya mendukung Apple Silicon?

Jika menginstal Whisper lokal dari Pengaturan → Model default → "Ucapan ke subtitle" masih menampilkan error merah "mlx-whisper hanya mendukung Apple Silicon (macOS)" di Windows atau sistem non-Mac lainnya, perbarui ke **v1.3.3** atau lebih baru (termasuk [#145](https://github.com/zhouxiaoka/autoclip/pull/145)). Di desktop, gunakan Pengaturan → Aplikasi → Periksa pembaruan, atau unduh dari [Releases](https://github.com/zhouxiaoka/autoclip/releases). Build lama menampilkan pesan itu dan memblokir instalasi secara keliru. Setelah Anda memperbarui, instal lagi. Lihat [#141](https://github.com/zhouxiaoka/autoclip/issues/141).

### Mengapa tidak ada klip yang dihasilkan?

Baca error proyek terlebih dahulu, lalu periksa tahap yang gagal:

| Tahap | Periksa terlebih dahulu |
| --- | --- |
| SUBTITLE | Subtitle kosong, mismatch waktu, atau komponen/model Whisper yang hilang |
| ANALYZE | Konektivitas model, output yang dapat di-parse, dan konten subtitle yang cukup. Timeline kosong masih memerlukan pemeriksaan subtitle dan respons model. Sejak **v1.3.5**, kasus itu tidak lagi hanya mengarahkan Anda ke pengaturan model |
| Scoring | Apakah kandidat ada dan ambang batas terlalu tinggi; coba kurangi dari 0,7 menjadi 0,5 dan proses lagi |
| EXPORT | Ketersediaan FFmpeg, ruang disk gratis, dan izin tulis pada direktori output |

Periksa lingkungan CLI, lalu coba ambang batas yang lebih rendah:

```bash
autoclip doctor --provider ollama
autoclip run talk.mp4 --provider ollama --srt talk.srt --min-score 0.5 --json
```

Ganti filename dan provider dengan pengaturan aktual Anda. Tanpa SRT, hapus `--srt talk.srt` dan siapkan transkripsi terlebih dahulu. Pengurangan ambang batas mengubah seleksi; ini tidak menjamin klip. Untuk pemeriksaan pertama, gunakan "Lihat contoh proyek" di beranda, atau klip yang Anda berikan. Jika penggunaan masih tidak jelas, lanjutkan di [Q&A klip pertama](https://github.com/zhouxiaoka/autoclip/discussions/128). Bug yang dapat direproduksi masih milik Issues.

### Mengapa pemrosesan lambat atau menggunakan terlalu banyak memori?

Identifikasi apakah mengunduh, transkripsi, analisis model, atau ekspor FFmpeg yang lambat. Coba video pendek, kurangi job concurrent, coba model lokal yang lebih kecil, dan periksa memori dan ruang disk gratis. Unduhan model suara awal dapat memakan waktu. Sebelum mencoba lagi, periksa apakah job sebelumnya masih berjalan. Tidak ada waktu pemrosesan tetap per jam video.

### Mengapa unduhan YouTube / Bilibili gagal?

Periksa bahwa tautan terbuka di browser Anda dan bahwa akun Anda memiliki akses. Konfigurasi kredensial login platform ketika diperlukan. Pengguna CLI / source dapat memeriksa versi yt-dlp mereka; pengguna desktop harus memeriksa rilis terbaru. Anda juga dapat mengimpor file lokal yang Anda berhak untuk mendapatkannya. Jangan kirim Cookies di issues atau email.

### Bagaimana cara klip sumber berbeda dari ekspor publikasi?

Klip adalah segmen yang dipotong dari video sumber menggunakan rentang waktu. Ekspor publikasi menerapkan preset, seperti tata letak vertikal, subtitle yang dibakar, dan kartu judul. Setelah menghasilkan klip, jalankan ekspor dan putar hasilnya untuk memeriksanya.

```bash
autoclip export PROJECT_ID --preset shorts
```

Ganti `PROJECT_ID` dengan ID proyek aktual. Preset lain termasuk `douyin`, `xiaohongshu`, `bilibili`, dan `original`; lihat [referensi CLI / MCP](CLI_AND_MCP.md) (Bahasa Mandarin).

### Bagaimana halaman publikasi v1.3.2 bekerja?

Tersedia di **v1.3.2**.

Setelah klip siap, buka Publikasikan pada klip. Platform luar negeri dan Bilibili berbagi halaman itu:

- Platform luar negeri menggunakan akun Upload-Post Anda sendiri dan platform yang Anda hubungkan di sana: TikTok, Instagram, YouTube, Facebook, LinkedIn, X, Threads, Pinterest, Bluesky, Discord, Telegram, dan Google Business, seperti yang tersedia di akun tersebut.
- Bilibili adalah satu akun. Tempel Cookie sekali di Pengaturan. Itu harus menyertakan `SESSDATA`, `bili_jct`, dan `DedeUserID`.

Publikasikan sekarang atau sesuai jadwal. Jadwal Bilibili harus lebih dari dua jam ke depan. Judul dan deskripsi opsional dan default ke judul klip. Subtitle yang dibakar default on. Kartu judul, sekitar empat detik di awal, default on. Visibilitas default ke private / self di mana platform mendukungnya. AutoClip menjanjikan itu hanya untuk TikTok, YouTube, dan Bilibili. Anda dapat mengunduh file tanpa memublikasikan.

Halaman proyek menunjukkan riwayat publikasi dan kalender, dan dapat membatalkan jadwal yang belum keluar. "Jadwalkan minggu ini" hanya untuk luar negeri: itu mengisi klip yang belum dipublikasikan ke Senin, Rabu, dan Jumat pada pukul 09:00. Itu tidak termasuk Bilibili.

Aspect mengikuti akun yang Anda kirim. Akun vertikal merender 9:16 tanpa pemotongan 60 detik. Bilibili saja merender landscape. LinkedIn atau X saja menjaga frame asli. Vertikal dan Bilibili dalam batch yang sama dirender secara terpisah.

Ketika Anda memublikasikan, cover dapat dihasilkan secara otomatis sehingga Bilibili tidak menolak cover kosong. Detail cover dan kartu judul default mengikuti catatan installer rilis tersebut. Tersedia di **v1.3.2**.

## Pembaruan, Cadangan, dan Dukungan

### Di mana data saya? Bagaimana cara mencadangkannya?

Lihat [panduan instalasi](USER_INSTALLATION_GUIDE.id.md) untuk default desktop. Docker menggunakan `data/`, `logs/`, dan `uploads/` repository bind mounts. Keluar dari aplikasi atau hentikan layanan sebelum mencadangkan database, file proyek, dan pengaturan; jangan hanya menyalin file SQLite utama saat job berjalan. Jangan mengasumsikan cadangan otomatis ada, atau hapus data sumber untuk troubleshoot.

### Daftar proyek gagal setelah upgrade

Desktop dan Docker menyimpan status proyek dan tipe di kolom teks SQLite. Layanan membaca enum **nama** (`PENDING`, `KNOWLEDGE`). Nilai yang tidak dikenal oleh versi saat ini gagal seluruh daftar. Satu sisa yang dikenal adalah `cancelled` / `CANCELLED`, dihapus dari kode sebelumnya. Nilai huruf kecil seperti `pending` juga gagal lookup itu.

Mulai dengan **v1.3.3**, startup menulis ulang dua kolom itu. Baris proyek tetap di tempat:

- Nilai yang cocok menjadi nama enum, misalnya `pending` → `PENDING`
- Status yang tidak dikenal, termasuk `cancelled`, menjadi `FAILED`
- Tipe proyek yang tidak dikenal menjadi `DEFAULT`

Buka kembali aplikasi setelah upgrade dan daftar proyek harus muat. Proyek yang ditulis ulang ditampilkan sebagai gagal atau sebagai tipe default. Untuk memeriksa sebelum upgrade:

```sql
SELECT status, COUNT(*) FROM projects GROUP BY status;
SELECT project_type, COUNT(*) FROM projects GROUP BY project_type;
```

### Di mana masalah yang diketahui? Bagaimana saya bisa mendapatkan bantuan?

Periksa [masalah yang diketahui](https://github.com/zhouxiaoka/autoclip/issues/96) dan [catatan rilis](https://github.com/zhouxiaoka/autoclip/releases) terlebih dahulu. Ide fitur dan cara Anda menggunakan AutoClip menuju ke [Diskusi](https://github.com/zhouxiaoka/autoclip/discussions): [selamat datang dan kategori](https://github.com/zhouxiaoka/autoclip/discussions/127), [Q&A klip pertama](https://github.com/zhouxiaoka/autoclip/discussions/128), dan [ide](https://github.com/zhouxiaoka/autoclip/discussions/129). Bug yang dapat direproduksi menuju ke Issues. Aturan papan ada di [papan komunitas](COMMUNITY_BOARD.md) (Bahasa Mandarin). Jika diperlukan, kirim satu email ke [christine_zhouye@163.com](mailto:christine_zhouye@163.com) dengan:

- OS dan arsitektur CPU, versi AutoClip, dan mode desktop / Docker / CLI.
- Penyedia model dan nama, sumber video dan durasi aproximatif, dan apakah subtitle disediakan.
- Langkah reproduksi, tahap gagal, dan screenshot error atau log terbaru yang relevan.
- API keys, Cookies, jalur pribadi, dan teks transcript pribadi dihapus dari log.

Dikelola oleh individu di waktu luang mereka. Waktu respons bervariasi; dukungan langsung dan bantuan deployment satu-per-satu tidak disediakan.
