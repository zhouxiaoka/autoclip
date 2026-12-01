# 📚 Panduan Pengguna Desktop AutoClip

## 🎯 Memulai Cepat

### Penggunaan Pertama

1. **Mulai Aplikasi**: Klik dua kali ikon desktop atau mulai dari folder aplikasi
2. **Wizard konfigurasi pertama kali**: Sistem akan memandu Anda melalui pengaturan awal
3. **Konfigurasi layanan AI**: Atur kunci API pengenalan suara dan model AI
4. **Mulai digunakan**: Unggah file video, mulai proyek pertama Anda

### Alur kerja dasar

```
Unggah video → Transkripsi suara → Analisis AI → Hasilkan klip → Buat koleksi → Ekspor dan bagikan
```

## 📁 Manajemen Proyek

### Membuat proyek baru

1. Klik tombol **"Proyek Baru"** di beranda
2. Pilih file video (mendukung format MP4, AVI, MOV, MKV, WEBM)
3. Opsional: unggah file subtitle (format SRT, VTT)
4. Masukkan nama dan deskripsi proyek
5. Pilih kategori video (misalnya: pendidikan, hiburan, bisnis, dll.)
6. Klik **"Mulai proses"**

### Keterangan status proyek

- **🔄 Diproses**: Video sedang dianalisis dan diproses
- **✅ Selesai**: Pemrosesan selesai, dapat melihat hasil
- **❌ Gagal**: Pemrosesan gagal, periksa pesan error
- **⏸️ Dijeda**: Pemrosesan telah dijeda

### Operasi proyek

- **Lihat detail**: Klik kartu proyek untuk melihat informasi detail
- **Proses ulang**: Proyek yang gagal dapat dimulai kembali
- **Hapus proyek**: Hapus proyek dan file yang tidak diperlukan
- **Ekspor proyek**: Ekspor data dan hasil proyek

## 🎬 Manajemen Video Klip

### Melihat klip

1. Masuk ke halaman detail proyek
2. Di **"Daftar klip"** lihat semua klip yang dihasilkan
3. Setiap klip menampilkan:
   - Judul dan deskripsi
   - Rentang waktu
   - Skor kualitas
   - Thumbnail pratinjau

### Operasi klip

- **Putar pratinjau**: Klik kartu klip untuk memutar bagian video
- **Edit informasi**: Ubah judul dan deskripsi klip
- **Sesuaikan waktu**: Haluskan waktu mulai dan akhir klip
- **Hapus klip**: Hapus klip yang tidak diperlukan

### Skor kualitas klip

Sistem memberi skor setiap klip berdasarkan kriteria berikut:

- **Konten kualitas**: Kepadatan informasi, kejelasan logika
- **Ekspresi bahasa**: Kecepatan bicara moderat, ekspresi jelas
- **Kualitas visual**: Gambar stabil, pencahayaan cukup
- **Durasi sesuai**: Tidak terlalu pendek atau terlalu panjang

Skor rentang: 0-100 poin, direkomendasikan menggunakan klip di atas 70 poin.

## 📚 Manajemen Koleksi

### Membuat koleksi

1. Di halaman detail proyek, klik **"Buat koleksi"**
2. Pilih klip yang akan disertakan
3. Masukkan judul dan deskripsi koleksi
4. Pilih jenis koleksi:
   - **Rekomendasi AI**: Sistem merekomendasikan klip terkait secara otomatis
   - **Buat manual**: Klip yang dipilih secara manual oleh pengguna
5. Klik **"Buat koleksi"**

### Operasi koleksi

- **Lihat koleksi**: Jelajahi konten koleksi dan daftar klip
- **Edit koleksi**: Ubah judul, deskripsi, dan klip yang disertakan
- **Susun ulang**: Ubah urutan klip di dalam koleksi
- **Ekspor koleksi**: Hasilkan file video lengkap
- **Bagikan koleksi**: Dapatkan tautan atau kode QR berbagi

### Jenis koleksi

- **Koleksi tema**: Kumpulan klip seputar tema tertentu
- **Koleksi waktu**: Klip yang disusun berdasarkan urutan waktu
- **Koleksi kualitas**: Koleksi klip berkualitas tinggi
- **Koleksi kustom**: Kombinasi klip kustom oleh pengguna

## ⚙️ Pengaturan Sistem

### Konfigurasi model AI

#### Pengaturan pengenalan suara

**Model Whisper lokal**
- Kelebihan: Gratis, privasi aman, dapat digunakan offline
- Kekurangan: Perlu mengunduh file model, kecepatan pemrosesan lebih lambat
- Model direkomendasikan:
  - `base`: Menyeimbangkan kecepatan dan akurasi
  - `small`: Kecepatan lebih cepat, cocok untuk pemrosesan real-time
  - `medium`: Akurasi lebih tinggi, cocok untuk konten penting
  - `large`: Akurasi tertinggi, cocok untuk penggunaan profesional

**Layanan API cloud**
- Kelebihan: Kecepatan pemrosesan cepat, akurasi tinggi, tidak memerlukan sumber daya lokal
- Kekurangan: Memerlukan koneksi jaringan, mungkin menimbulkan biaya
- Layanan yang didukung:
  - API OpenAI Whisper
  - Azure Speech Services
  - Google Cloud Speech-to-Text
  - Pengenalan suara Alibaba Cloud

#### Pengaturan model bahasa besar

**Konfigurasi direkomendasikan**
- **Qwen**: Pilih di pengaturan, masukkan API Key Anda sendiri
- **OpenAI**: Pilih di pengaturan, masukkan API Key Anda sendiri; interface kompatibel dapat mengonfigurasi Base URL
- **Google Gemini**: Pilih di pengaturan, masukkan API Key Anda sendiri
- **DeepSeek**: Pilih di pengaturan, masukkan API Key Anda sendiri
- **Doubao Seed**: Pilih di pengaturan, masukkan API Key Anda sendiri
- **Kimi**: Pilih di pengaturan, masukkan API Key Anda sendiri
- **GLM**: Pilih di pengaturan, masukkan API Key Anda sendiri
- **Grok**: Pilih di pengaturan, masukkan API Key Anda sendiri
- **Ollama**: Pilih preset lokal di pengaturan. Mulai layanan di komputer terlebih dahulu dan muat model, tidak memerlukan API Key cloud
- **LM Studio**: Pilih preset lokal di pengaturan. Mulai Local Server dan muat model, tidak memerlukan API Key cloud

### Pengaturan performa

#### Tingkat performa

- **Mode performa rendah**: Cocok untuk perangkat dengan sumber daya terbatas
  - Batas ukuran file: 512MB
  - Pemrosesan konkuren: 1 tugas
  - Penggunaan memori: 2GB

- **Mode performa sedang**: Menyeimbangkan performa dan penggunaan sumber daya (direkomendasikan)
  - Batas ukuran file: 2GB
  - Pemrosesan konkuren: 2 tugas
  - Penggunaan memori: 4GB

- **Mode performa tinggi**: Cocok untuk perangkat dengan sumber daya melimpah
  - Batas ukuran file: 5GB
  - Pemrosesan konkuren: 4 tugas
  - Penggunaan memori: 8GB

#### Pengaturan penyimpanan

- **Direktori data**: Atur lokasi penyimpanan file proyek
- **Manajemen cache**: Bersihkan file dan cache sementara
- **Bersihkan otomatis**: Bersihkan file proyek lama secara berkala

#### Pengaturan aplikasi

##### Mulai otomatis

- Setelah diaktifkan, aplikasi akan berjalan otomatis saat sistem dimulai
- Dapat mengakses aplikasi melalui ikon baki sistem
- Cocok untuk pengguna yang sering menggunakan

##### Pengaturan notifikasi

- Notifikasi pemrosesan selesai
- Notifikasi pengingat error
- Notifikasi status sistem

## 🔧 Fitur Lanjutan

### Pemrosesan massal

1. Pilih beberapa proyek
2. Klik **"Operasi massal"**
3. Pilih jenis operasi:
   - Pemrosesan ulang massal
   - Ekspor massal
   - Hapus massal

### Prompt kustom

Di pengaturan dapat kustomisasi prompt analisis AI:

- **Prompt ekstraksi klip**: Mendefinisikan konten apa yang harus diekstrak menjadi klip
- **Prompt pembuatan judul**: Mendefinisikan aturan dan gaya pembuatan judul
- **Prompt rekomendasi koleksi**: Mendefinisikan logika rekomendasi koleksi

#### Integrasi API

##### Notifikasi Webhook

- Atur notifikasi Webhook setelah pemrosesan selesai
- Mendukung format notifikasi kustom
- Dapat digunakan untuk integrasi dengan sistem lain

##### Ekspor data

- Ekspor data proyek dalam format JSON
- Ekspor informasi klip dalam format CSV
- Mendukung field ekspor kustom

## 🚨 Pemecahan Masalah

### Masalah umum

#### Aplikasi tidak dapat dimulai

**Gejala**: Klik dua kali ikon aplikasi tetapi tidak ada respons

**Solusi**:
1. Periksa apakah persyaratan sistem terpenuhi
2. Unduh dan instal ulang aplikasi
3. Periksa pengaturan izin sistem
4. Lihat pesan error di log sistem

#### Unggah video gagal

**Gejala**: Muncul pesan error saat mengunggah video

**Kemungkinan penyebab**:
- Format file tidak didukung
- Ukuran file melebihi batas
- Masalah koneksi jaringan
- Ruang disk tidak mencukupi

**Solusi**:
1. Periksa format dan ukuran file
2. Periksa koneksi jaringan
3. Bersihkan ruang disk
4. Coba unggah ulang

#### Kecepatan pemrosesan lambat

**Gejala**: Waktu pemrosesan video terlalu lama

**Saran optimasi**:
1. Sesuaikan pengaturan performa ke tingkat yang lebih tinggi
2. Tutup aplikasi lain yang memakan sumber daya
3. Gunakan layanan API cloud
4. Pilih model Whisper yang lebih kecil

#### Koneksi API gagal

**Gejala**: Layanan AI tidak berfungsi dengan baik

**Langkah pemeriksaan**:
1. Verifikasi apakah kunci API benar
2. Periksa koneksi jaringan
3. Konfirmasi status layanan API
4. Periksa saldo atau kuota akun

### Keterangan kode error

| Kode Error | Keterangan | Solusi |
|---------|------|----------|
| ERR_001 | Format file tidak didukung | Gunakan format video yang didukung |
| ERR_002 | Ukuran file melebihi batas | Kompres video atau gunakan unggah terbagi |
| ERR_003 | Kunci API tidak valid | Periksa dan perbarui kunci API |
| ERR_004 | Koneksi jaringan gagal | Periksa koneksi jaringan |
| ERR_005 | Ruang disk tidak mencukupi | Bersihkan ruang disk |
| ERR_006 | Memori tidak mencukupi | Tutup aplikasi lain atau sesuaikan pengaturan |

### Mendapatkan bantuan

#### Bantuan online

- **Buku panduan pengguna**: Lihat penjelasan penggunaan lengkap
- **Video tutorial**: Tonton video operasi demo
- **Pertanyaan umum**: Lihat FAQ dan solusi

#### Dukungan teknis

- **GitHub Issues**: Laporkan bug dan permintaan fitur
- **Komunitas pengguna**: Berbagi pengalaman dengan pengguna lain
- **Dukungan email**: Kirim email untuk mendapatkan dukungan teknis

#### Saran masukan

Kami menyambut masukan dan saran Anda:

- **Saran fitur**: Beritahu kami fitur yang ingin Anda tambahkan
- **Pengalaman penggunaan**: Bagikan perasaan penggunaan Anda
- **Laporan masalah**: Jelaskan masalah yang dihadapi secara detail

## 📊 Praktik Terbaik

### Saran persiapan video

1. **Kualitas video**:
   - Resolusi: 1080p atau lebih tinggi
   - Frame rate: 30fps atau lebih tinggi
   - Audio: Jelas tanpa noise

2. **Struktur konten**:
   - Tema jelas, logika terstruktur
   - Hindari jeda terlalu panjang
   - Kecepatan bicara moderat, ekspresi jelas

3. **Format file**:
   - Direkomendasikan menggunakan format MP4
   - Ukuran file dikontrol di bawah 2GB
   - Pastikan video dapat diputar normal

### Teknik optimasi klip

1. **Optimasi judul**:
   - Singkat dan jelas, soroti poin utama
   - Sertakan kata kunci, memudahkan pencarian
   - Panjang dikontrol di bawah 30 karakter

2. **Penyempurnaan deskripsi**:
   - Jelaskan konten klip secara detail
   - Sertakan titik informasi kunci
   - Memudahkan pencarian dan penggunaan selanjutnya

3. **Penyaringan kualitas**:
   - Prioritaskan penggunaan klip dengan skor tinggi
   - Bersihkan konten berkualitas rendah secara berkala
   - Bangun standar evaluasi kualitas

### Strategi organisasi koleksi

1. **Klasifikasi tema**:
   - Susun berdasarkan tema konten
   - Bangun sistem klasifikasi yang jelas
   - Memudahkan manajemen dan pencarian konten

2. **Manajemen waktu**:
   - Bersihkan dan perbarui koleksi secara berkala
   - Tandai koleksi penting dan sering digunakan
   - Bangun rencana pembaruan konten

3. **Optimasi berbagi**:
   - Tambahkan judul menarik untuk koleksi
   - Tulis deskripsi koleksi yang detail
   - Pilih waktu berbagi yang sesuai

## 🔄 Pembaruan Versi

### Pembaruan otomatis

Aplikasi akan secara otomatis memeriksa pembaruan dan memberi tahu pengguna:

1. Klik **"Perbarui sekarang"** untuk mengunduh versi baru
2. Mulai ulang aplikasi setelah instalasi selesai
3. Fitur baru akan berlaku secara otomatis

### Pembaruan manual

1. Kunjungi [Halaman Releases](https://github.com/autoclip/autoclip/releases)
2. Unduh paket instalasi versi terbaru
3. Ikuti langkah instalasi untuk menginstal ulang

### Catatan pembaruan

Setiap pembaruan akan mencakup:

- **Fitur baru**: Fitur tambahan baru
- **Peningkatan optimasi**: Peningkatan performa dan pengalaman
- **Perbaikan masalah**: Bug dan masalah yang diperbaiki
- **Kompatibilitas**: Pembaruan kompatibilitas sistem

---

## 📞 Hubungi Kami

- **Situs resmi**: https://autoclip.ai
- **Repositori GitHub**: https://github.com/autoclip/autoclip
- **Komunitas pengguna**: https://community.autoclip.ai
- **Dukungan teknis**: support@autoclip.ai

Terima kasih telah menggunakan AutoClip Desktop! 🎉
