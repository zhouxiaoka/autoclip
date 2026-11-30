# Catatan Rilis Versi Desktop AutoClip

> Mulai **v1.4.0**, catatan versi yang terlihat pengguna mengacu pada [CHANGELOG.md](CHANGELOG.md) dan [GitHub Releases](https://github.com/zhouxiaoka/autoclip/releases). Dokumen ini mempertahankan catatan historis versi yang lebih awal, tidak secara berdiri sendiri menjadi cakupan fitur saat ini.

## v1.1.0 - Mei 2026

> Versi ini membuat klien desktop macOS **benar-benar dapat dipasang, dapat dipakai, dan dapat menghasilkan video**. Paket instalasi v1.0.0 sebelumnya punya masalah tidak bisa menghasilkan produk,
> layar hitam saat dibuka, dan pemrosesan macet; v1.1.0 membuka seluruh rantai dari awal dan memverifikasi end-to-end.

### 🚀 Klien Desktop Sudah Dapat Dipakai

- **Instalasi tanpa dependensi**: paket instalasi memuat runtime Python portabel dan ffmpeg/ffprobe statis bawaan, mesin pengguna **tidak perlu memasang
  Python atau ffmpeg terlebih dahulu**, tinggal klik dua kali DMG untuk memakai.
- **Produksi end-to-end**: tempel tautan Bilibili/YouTube → unduhan otomatis → subtitle → outline/timeline/penilaian/judul/klastering AI →
  potongan ffmpeg → menghasilkan potongan dan koleksi, seluruh pipeline langsung berjalan di lokal (mode desktop tidak lagi bergantung Redis).

### 🐛 Perbaikan Penting

- **Memperbaiki layar hitam saat mulai**: masalah urutan pemuatan dependensi dari pengemasan frontend (antd diinisialisasi sebelum React) menyebabkan halaman kosong, sudah dikoreksi.
- **Memperbaiki daftar proyek yang terus "memuat"**: melengkapi dependensi yang hilang di runtime (`pytz` dll.), antarmuka kembali normal.
- **Memperbaiki jendela peringatan muncul terus saat retry**: loop petunjuk saat impor/retry sudah diakhiri dari akar, satu klik berkorespondensi dengan satu operasi.
- **Memperbaiki pemrosesan yang terus macet di 0%**: pipeline di mode desktop diubah berjalan di lokal, tugas benar-benar dapat berjalan.
- ffmpeg/ffprobe bawaan diubah menjadi versi statis mandiri, menyelesaikan masalah tidak dapat memproses video setelah berganti mesin.

### ✨ Fitur Baru: Transkripsi Subtitle Lokal (Sesuai Kebutuhan)

- Untuk **video tanpa subtitle**, di "Pengaturan → Transkripsi Suara" dapat **satu klik memasang Whisper** (memakai faster-whisper,
  sekitar 200–400MB, tidak memuat PyTorch), dan memilih/unduh model sendiri (tiny / base / small / medium / large-v3).
- Dipasang atau tidak, model mana yang dipasang sepenuhnya Anda yang menentukan; saat tidak diperlukan, paket instalasi dasar tetap ramping.

### 🔧 Lainnya

- Provider AI Gemini bermigrasi ke SDK resmi versi baru `google-genai`.
- Alur kerja build desktop CI disatukan menjadi satu alur yang sudah diverifikasi; pembersihan repositori (menghapus banyak skrip historis dan dokumen sekali pakai).

### 📦 Petunjuk Instalasi (macOS, Apple Silicon)

1. Klik dua kali DMG, seret `AutoClip Desktop` ke "Aplikasi".
2. **Saat pertama kali dibuka, klik kanan aplikasi → pilih "Buka"** (tanda tangan ad-hoc, belum dinotarisasi Apple, untuk melewati Gatekeeper).
3. Masuk ke "Pengaturan" dan isi API Key provider AI untuk mulai memakai.

> Saat ini hanya menyediakan versi Apple Silicon (seri M); paket Intel / Windows / Linux menyusul.

---

## v1.0.0 - Desember 2024

### 🎉 Rilis Pertama

AutoClip desktop adalah alat pemotong video cerdas berbasis AI, mendukung pengenalan fragmen menarik secara otomatis dan menghasilkan koleksi.

### ✨ Fitur Utama

#### 🎬 Pemrosesan Video
- **Dukungan multi-platform**: unduhan satu klik video YouTube, Bilibili
- **File lokal**: mendukung unggahan file video lokal
- **Pemotongan cerdas**: AI secara otomatis mengenali fragmen menarik
- **Pembuatan koleksi**: rekomendasi cerdas dan pembuatan manual koleksi video

#### 🤖 Fitur AI
- **Analisis konten**: pemahaman konten video berbasis Tongyi Qianwen
- **Penilaian highlight**: setiap fragmen dinilai AI
- **Produksi judul**: otomatis menghasilkan judul video yang menarik
- **Ekstraksi titik waktu**: secara cerdas mengenali rentang waktu topik

#### 🖥️ Pengalaman Desktop
- **Aplikasi native**: aplikasi desktop lintas platform berbasis Tauri
- **Tray sistem**: mendukung minimalkan ke tray sistem
- **Mulai saat boot**: dapat diatur untuk mulai otomatis saat boot
- **Progres real-time**: dorongan progres real-time via WebSocket

#### 🎨 Antarmuka Pengguna
- **Desain modern**: React + TypeScript + Ant Design
- **Tata letak responsif**: menyesuaikan berbagai ukuran layar
- **Seret untuk mengurutkan**: mendukung pengurutan fragmen video dengan seret
- **Monitoring real-time**: tampilan status tugas yang rinci

### 🛠️ Fitur Teknis

- **Backend**: FastAPI + Celery + Redis + SQLite
- **Frontend**: React 18 + TypeScript + Vite
- **Desktop**: Tauri 2.0 (Rust)
- **AI**: model bahasa besar Tongyi Qianwen
- **Video**: yt-dlp + FFmpeg

### 📦 Persyaratan Sistem

#### Konfigurasi Minimum
- **Sistem operasi**: Windows 10+ / macOS 10.13+ / Linux
- **Memori**: 4GB RAM
- **Penyimpanan**: 10GB ruang tersedia
- **Jaringan**: koneksi internet yang stabil

#### Konfigurasi Direkomendasikan
- **Memori**: 8GB+ RAM
- **Penyimpanan**: 20GB+ ruang tersedia
- **Pemroses**: pemroses multi-core

### 🚀 Mulai Cepat

1. **Unduh dan pasang**: unduh paket instalasi untuk platform yang bersesuaian dari GitHub Releases
2. **Mulai pertama kali**: jalankan aplikasi, sistem akan menginisialisasi secara otomatis
3. **Konfigurasi API**: konfigurasi kunci API Tongyi Qianwen di pengaturan
4. **Mulai memakai**: buat proyek, tambahkan tautan video atau unggah file

### 📋 Langkah Pemakaian

1. **Buat proyek**: klik "Buat Proyek Baru"
2. **Tambah video**: pilih tautan YouTube/Bilibili atau unggah file lokal
3. **Pemrosesan AI**: sistem secara otomatis menganalisis konten video
4. **Lihat hasil**: jelajahi fragmen video yang dihasilkan
5. **Buat koleksi**: pilih fragmen menarik untuk membuat koleksi
6. **Ekspor unduh**: unduh satu fragmen atau koleksi lengkap

### ⚠️ Hal yang Perlu Diperhatikan

- Fungsi AI hanya dapat dipakai setelah kunci API Tongyi Qianwen dikonfigurasi
- Pemakaian pertama kali perlu mengunduh dependensi, pastikan koneksi jaringan stabil
- Pemrosesan video membutuhkan waktu, harap bersabar menunggu
- Disarankan membersihkan file sementara secara berkala untuk menghemat ruang penyimpanan

### 🔧 Pemecahan Gangguan

#### Masalah Umum
- **Gagal mulai**: periksa izin sistem dan pemasangan dependensi
- **Gagal unduh**: periksa koneksi jaringan dan keabsahan tautan video
- **Pemrosesan AI lambat**: periksa konfigurasi kunci API dan kondisi jaringan
- **Penyimpanan tidak cukup**: bersihkan file sementara dan proyek yang tidak diperlukan

#### Memperoleh Bantuan
- Lihat [Panduan Pengguna](docs/USER_GUIDE.md)
- Baca [Masalah Umum](docs/FAQ.md)
- Kirim [GitHub Issue](https://github.com/zhouxiaoka/autoclip/issues)

### 🛣️ Rencana Ke Depan

- **Unggah Bilibili**: otomatis mengunggah video potongan ke Bilibili
- **Editing subtitle**: editing dan sinkronisasi subtitle visual
- **Pemrosesan massal**: mendukung pemrosesan video massal
- **Sinkronisasi cloud**: sinkronisasi data proyek ke cloud
- **Sistem plugin**: mendukung ekstensi plugin pihak ketiga

### 📄 Lisensi

Proyek ini memakai lisensi open source [MIT License](LICENSE).

### 🙏 Ucapan Terima Kasih

Terima kasih untuk dukungan seluruh proyek open source, terima kasih khusus untuk:
- [Tauri](https://tauri.app/) - kerangka aplikasi desktop
- [FastAPI](https://fastapi.tiangolo.com/) - kerangka backend
- [React](https://reactjs.org/) - kerangka frontend
- [Tongyi Qianwen](https://tongyi.aliyun.com/) - layanan AI
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) - alat unduhan video

---

**Alamat unduhan**: [GitHub Releases](https://github.com/zhouxiaoka/autoclip/releases)

**Halaman utama proyek**: [GitHub Repository](https://github.com/zhouxiaoka/autoclip)

**Umpan balik masalah**: [GitHub Issues](https://github.com/zhouxiaoka/autoclip/issues)
