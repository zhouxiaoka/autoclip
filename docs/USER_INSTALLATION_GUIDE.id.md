# Panduan Instalasi dan Produksi Pertama

[English](USER_INSTALLATION_GUIDE.en.md) · [Kembali ke Beranda](../README.id.md) · [Panduan Pemecahan Masalah](FAQ.id.md)

## Pilih Cara Penggunaan

| Lingkungan | Cara yang Direkomendasikan |
| --- | --- |
| macOS · Apple Silicon (seri M) | [Unduh Desktop](https://github.com/zhouxiaoka/autoclip/releases/latest), pilih `.dmg` yang mengandung `aarch64` di nama |
| Windows 10 / 11 · x64 | [Unduh Desktop](https://github.com/zhouxiaoka/autoclip/releases/latest), pilih penginstal yang mengandung `x64-setup.exe` di nama |
| Mac Intel / Linux / Layanan mandiri | Saat ini tidak ada penginstal desktop. Gunakan [Docker](DOCKER.id.md) atau [CLI](CLI_AND_MCP.id.md) |

Ikuti penginstal dan persyaratan sistem yang sebenarnya disediakan di halaman Release. Jangan anggap arsip `Source code` sebagai penginstal desktop. Versi desktop sudah menyertakan Python dan FFmpeg secara bawaan; model bahasa lokal, komponen transkripsi suara, dan file model perlu disiapkan terpisah.

Memproses file besar dan menjalankan model lokal membutuhkan memori dan ruang disk tambahan. Anggaran ruang harus menyertakan video sumber, model transkripsi, file sementara, klip, dan hasil ekspor; tidak ada janji kecepatan pemrosesan tetap atau hasil pada konfigurasi minimum.

## Instal Versi Desktop

### macOS

Buka `.dmg`, seret AutoClip Desktop ke folder "Aplikasi", lalu buka dari "Aplikasi". macOS 15 ke atas: klik dua kali sekali; jika sistem memblokir, buka **Pengaturan Sistem → Privasi & Keamanan**, gulir ke bawah dan klik **"Tetap Buka"** ([catatan Apple](https://developer.apple.com/news/?id=saqachfa)). Sistem yang lebih lama masih bisa klik kanan aplikasi → "Buka". Konfirmasi terlebih dahulu bahwa penginstal berasal dari Releases repositori ini. Jangan matikan pemeriksaan keamanan global sistem karena alasan ini.

### Windows

Jalankan `x64-setup.exe` dan ikuti wizard instalasi. Penginstal dipasang per pengguna, tidak memerlukan hak administrator untuk penggunaan biasa; ketika WebView2 hilang, installer mungkin perlu mengunduh dari internet. Jika SmartScreen memblokir, klik "Info Lainnya → Tetap Jalankan". Konfirmasi terlebih dahulu bahwa penginstal berasal dari Releases repositori ini.

### Peringatan Belum Ditandatangani dan Verifikasi SHA-256

Penginstal desktop saat ini belum membeli sertifikat penandatanganan kode Windows dan notarisasi Apple (rencana ada di [#119](https://github.com/zhouxiaoka/autoclip/issues/119)), serta menyertakan Python dan FFmpeg portabel, sehingga versi baru mungkin memicu SmartScreen Windows, deteksi heuristik antivirus yang salah, atau pemblokiran Gatekeeper macOS. Semua penginstal resmi dibangun secara otomatis oleh GitHub Actions publik (`Desktop Build`) dari tag yang sesuai, dan Anda dapat memverifikasi commit sumber serta SHA-256 penginstal di `build-provenance.json` lampiran Release yang sesuai:

- PowerShell Windows: `Get-FileHash AutoClip.Desktop_<version>_x64-setup.exe -Algorithm SHA256`
- Terminal macOS: `shasum -a 256 AutoClip.Desktop_<version>_aarch64.dmg`

Jika tidak ingin menjalankan penginstal yang belum ditandatangani, gunakan Docker (`DOCKER.id.md`), CLI/MCP (`uvx autoclip-mcp`), atau mulai dari sumber.

## Penggunaan Pertama

1. **Konfigurasi model terlebih dahulu.** Buka "Pengaturan", pilih Qwen, OpenAI, Gemini, DeepSeek, Doubao Seed, Kimi, GLM, Grok, atau model lokal. Untuk layanan cloud, masukkan API Key dan nama model Anda sendiri, klik uji koneksi, lalu simpan; interface kompatibel dapat mengonfigurasi Base URL. Untuk model lokal, mulai layanan terlebih dahulu di Ollama / LM Studio dan muat model. Rute default adalah analisis subtitle. Analisis visual game tersedia mulai **v1.4.0**: memerlukan model multimodal dan secara eksplisit mengaktifkan inspeksi visual berbayar. Model yang dikonfigurasi tidak berarti setiap panggilan visual telah diizinkan.
2. **Siapkan subtitle (rute default).** Jika ada `.srt` dengan timeline yang akurat, impor bersama video. Jika tidak ada subtitle, Whisper lokal tidak dapat diinstal, atau terlalu lambat, buka "Pengaturan → Model Default → Ucapan ke Subtitle", gunakan transkripsi cloud Bailian (`qwen-audio-3.1-asr-flash`, sekitar 0,1 yuan per jam audio, tagihan Alibaba Cloud adalah biaya aktual). Audio akan diunggah ke cloud. Saat impor diblokir, klik "Gunakan transkripsi cloud". API Key dalam dua langkah: pertama daftar atau klaim penawaran dengan tautan rekomendasi penulis (<https://www.aliyun.com/benefit?userCode=qmyj6jch>), lalu buat di <https://bailian.console.aliyun.com/>. Jika masih menggunakan Whisper lokal: video tanpa subtitle perlu mengunduh komponen transkripsi lokal pertama kali (sekitar 220 MB, sekitar 15 menit pada jaringan Tiongkok).
3. **Impor dan konfirmasi.** Siapkan video pendek yang Anda miliki hak untuk menggunakannya. Di beranda, impor video dan SRT opsional menggunakan "Impor File", atau tempel tautan Bilibili / YouTube menggunakan "Impor Tautan". Konfirmasi jenis produksi terlebih dahulu, atau koreksi secara manual. Impor yang belum dikonfirmasi dapat dipulihkan; pemahaman dan pengeditan resmi dimulai setelah konfirmasi. Lihat persyaratan materi dan contoh di bawah "Lihat contoh terlebih dahulu, lalu gunakan video Anda sendiri".
4. **Periksa di editor bersama.** Lihat batas waktu klip, judul, dan teks. Output masih memerlukan pemeriksaan manual pada batas, crop, dan teks. Jika gagal, ikuti petunjuk halaman untuk menemukan tahap subtitle, analisis, atau ekspor, lihat [FAQ](FAQ.id.md).
5. **Ekspor video hasil.** Gunakan titik masuk ekspor, pilih preset sesuai platform publikasi. Ekspor portrait dapat menyertakan subtitle dan kartu judul; putar dan periksa terlebih dahulu setelah ekspor, lalu publikasikan sendiri.

Rute default adalah analisis subtitle, cocok untuk wawancara, podcast, kuliah, dan video lainnya yang mengandalkan bahasa. Mulai **v1.4.0**, rekaman game dapat mengaktifkan analisis visual secara terpisah, memerlukan model multimodal dan secara eksplisit mengaktifkan inspeksi visual berbayar. Satu sampel tidak mewakili semua game; output masih memerlukan pemeriksaan manual, tidak ada klaim kinerja iklan. v1.4.0 tidak termasuk gerakan CTA, kartu akhir merek generatif, atau subtitle karaoke / per kata.

## Lihat Contoh Terlebih Dahulu, Lalu Gunakan Video Anda Sendiri

Setelah instalasi, saat beranda belum memiliki proyek, klik "Lihat contoh proyek". Contoh ada di penginstal (`source.mp4` dan `source.srt`), tidak memerlukan API Key.

Kemudian gunakan video pendek yang Anda miliki hak untuk menggunakannya:

- Durasi sekitar 3-5 menit, dialog jelas.
- Usahakan menyertakan `.srt` dengan timeline yang akurat. Jika tidak ada subtitle, Whisper lokal tidak dapat diinstal, atau terlalu lambat, ikuti langkah di atas untuk menggunakan transkripsi cloud Bailian; audio akan diunggah ke cloud.
- Sumber menggunakan file lokal atau Bilibili. Konfirmasi bahwa Anda memiliki hak untuk menggunakan media tersebut.

Titikmacet umum pada produksi pertama lihat [Diskusi #128](https://github.com/zhouxiaoka/autoclip/discussions/128).

## Model Cloud dan Lokal

| Cara | Persiapan |
| --- | --- |
| API Cloud | Akun penyedia, API Key yang dapat digunakan, akses model yang sesuai, dan jaringan; biaya panggilan ditagih oleh penyedia |
| Ollama | Mulai Ollama, jalankan `ollama pull qwen2.5:7b`, pilih Ollama di AutoClip; untuk video panjang, atur konteks ke atas 16384 (`OLLAMA_CONTEXT_LENGTH` atau `num_ctx`) |
| LM Studio | Unduh dan muat model, mulai Local Server, lalu pilih model yang tersedia di AutoClip; untuk video panjang, atur Context Length ke atas 16384 saat memuat model |

Preset lokal tidak memerlukan API Key cloud; perangkat keras lokal masih menanggung beban inferensi. Whisper menangani ucapan ke teks. Rute subtitle menggunakan model bahasa untuk menganalisis subtitle atau teks; rute visual memerlukan model multimodal tambahan, dan hanya mengirim frame yang di-sampling setelah secara eksplisit diaktifkan. Keduanya perlu dikonfigurasi secara terpisah.

## Pembaruan dan Cadangan

Tutup tugas yang sedang diproses dan keluar dari aplikasi, cadangkan direktori data, lalu dapatkan penginstal versi baru dari [Releases](https://github.com/zhouxiaoka/autoclip/releases/latest). v1.3.0 dan sebelumnya perlu menginstal v1.3.1 terlebih dahulu secara manual. Mulai v1.3.1, Anda dapat mendapatkan versi selanjutnya di "Pengaturan → Aplikasi → Periksa Pembaruan"; setelah konfirmasi, instal dan mulai ulang. Pemeriksaan otomatis saat mulai mengingatkan maksimal sekali per hari untuk versi yang sama, dapat dimatikan di pengaturan atau pop-up peringatan; setelah dimatikan, pemeriksaan manual masih dapat dilakukan.

Direktori data desktop default:

| Platform | Direktori |
| --- | --- |
| macOS | `~/Library/Application Support/AutoClip` |
| Windows | `%APPDATA%\AutoClip` |
| Linux / CLI | `~/.local/share/AutoClip` |

Saat menggunakan `--data-dir` / `AUTOCLIP_DATA_DIR` CLI kustom, gunakan direktori konfigurasi aktual. Log biasanya di `logs` dalam direktori data. Cadangan harus menyertakan file proyek, database, dan konfigurasi; konfigurasi ini mungkin berisi API Key dan harus disimpan dengan aman. Jangan anggap pembuangan, penghapusan database, atau pengosongan direktori data sebagai langkah pemecahan masalah biasa, dan jangan asumsikan ada cadangan otomatis. Windows secara default mempertahankan direktori data saat pembuangan; hanya menghapus `%APPDATA%\AutoClip` jika kotak centang "Hapus juga data AutoClip (proyek, pengaturan, kunci API)" dicentang di antarmuka pembuangan, instalasi upgrade tidak pernah menghapus.

## Mendapatkan Bantuan

Lihat [Pertanyaan Umum](FAQ.id.md) dan [Masalah yang Diketahui](https://github.com/zhouxiaoka/autoclip/issues/96) terlebih dahulu. Jika terhambat pada produksi pertama (model, tidak ada subtitle, peringatan sistem), buka [Q&A Produksi Pertama](https://github.com/zhouxiaoka/autoclip/discussions/128). Selamat datang dan kategori lihat [Selamat Datang dan Kategori](https://github.com/zhouxiaoka/autoclip/discussions/127). Jika masih belum terselesaikan, kirimkan email dengan sistem, versi aplikasi, model, tahap kegagalan, langkah reproduksi, dan log yang telah dihapus informasi sensitif.

Dikelola sebagai kegiatan waktu luang pribadi. Waktu respons tidak tetap, tidak menyediakan layanan dukungan langsung atau bantuan deployment satu-per-satu.

Email: [christine_zhouye@163.com](mailto:christine_zhouye@163.com)
