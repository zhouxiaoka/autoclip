# 🎬 Panduan Pemecahan Masalah Unggah Subtitle

## 📋 Ikhtisar

Panduan ini membantu pengguna menyelesaikan masalah kegagalan unduhan subtitle video Bilibili dan YouTube. Kegagalan unduhan subtitle adalah salah satu masalah yang paling banyak dilaporkan pengguna, terutama melibatkan aspek-aspek berikut:

1. **Subtitle Bilibili memerlukan login**
2. **Format subtitle YouTube tidak kompatibel**
3. **Masalah konfigurasi solusi cadangan pengenalan suara**
4. **Masalah jaringan dan izin**

## 🔍 Diagnosa Masalah

### Menggunakan Alat Diagnosa

Kami menyediakan alat diagnosa khusus untuk membantu menelusuri masalah:

```bash
# Periksa pengaturan pengenalan suara
python scripts/debug_subtitle_download.py --check-speech

# Diagnosa unduhan subtitle Bilibili
python scripts/debug_subtitle_download.py https://www.bilibili.com/video/BV1xx411c7mu chrome

# Diagnosa unduhan subtitle YouTube
python scripts/debug_subtitle_download.py https://www.youtube.com/watch?v=dQw4w9WgXcQ chrome
```

### Informasi Error Umum

#### Error Terkait Bilibili

1. **"Subtitles are only available when logged in"**
   - **Penyebab**: Subtitle Bilibili (khususnya subtitle AI) memerlukan login untuk diunduh
   - **Solusi**:
     - Login akun Bilibili di browser
     - Pilih browser yang sesuai (Chrome, Firefox, Safari, dll.)
     - Pastikan browser memiliki status login Bilibili

2. **"File subtitle tidak ditemukan"**
   - **Penyebab**: Video mungkin tidak memiliki subtitle atau unduhan subtitle gagal
   - **Solusi**:
     - Periksa apakah video memiliki subtitle (lihat di halaman web Bilibili)
     - Coba bahasa subtitle berbeda
     - Gunakan pengenalan suara untuk menghasilkan subtitle

#### Error Terkait YouTube

1. **"No subtitles available"**
   - **Penyebab**: Video tidak memiliki subtitle atau subtitle otomatis
   - **Solusi**:
     - Periksa apakah video memiliki track subtitle
     - Coba unduh subtitle yang dihasilkan otomatis
     - Gunakan pengenalan suara untuk menghasilkan subtitle

2. **"VTT format not supported"**
   - **Penyebab**: YouTube mengunduh subtitle format VTT, perlu dikonversi ke SRT
   - **Solusi**: Sistem secara otomatis mengkonversi, jika gagal periksa izin file

#### Error Terkait Pengenalan Suara

1. **"whisper: command not found"**
   - **Penyebab**: Alat pengenalan suara Whisper belum terinstal
   - **Solusi**:
     ```bash
     pip install openai-whisper
     ```

2. **"ffmpeg: command not found"**
   - **Penyebab**: ffmpeg belum terinstal
   - **Solusi**:
     ```bash
     # macOS
     brew install ffmpeg

     # Ubuntu/Debian
     sudo apt update && sudo apt install ffmpeg

     # Windows
     # Unduh ffmpeg dan tambahkan ke variabel lingkungan PATH
     ```

3. **"Pengenalan suara timeout"**
   - **Penyebab**: Video terlalu panjang atau performa sistem tidak memadai
   - **Solusi**:
     - Gunakan model Whisper yang lebih kecil (tiny, base)
     - Tingkatkan waktu timeout
     - Periksa memori dan penggunaan CPU sistem

## 🛠️ Solusi

### 1. Optimasi Unduhan Subtitle Bilibili

#### Konfigurasi Login
```python
# Pastikan login Bilibili di browser
# Pilih browser yang benar
browser = "chrome"  # atau "firefox", "safari"
```

#### Berbagai Strategi Subtitle
Sistem secara otomatis mencoba strategi berikut:
1. **Prioritas Subtitle AI**: Coba unduh subtitle yang dihasilkan AI Mandarin
2. **Strategi Multi Bahasa**: Coba berbagai bahasa seperti Mandarin, Inggris
3. **Strategi Tanpa Cookies**: Coba unduh subtitle publik tanpa cookies

#### Konfigurasi Manual
```python
# Saat mengunggah, tentukan bahasa subtitle
ydl_opts = {
    'subtitleslangs': ['ai-zh', 'zh-Hans', 'zh', 'en'],
    'writeautomaticsub': True,
    'cookiesfrombrowser': ('chrome',)
}
```

### 2. Optimasi Unduhan Subtitle YouTube

#### Dukungan Format Subtitle
```python
# Mendukung berbagai format subtitle
formats = ['srt', 'vtt', 'json3']
languages = ['en', 'zh-Hans', 'zh', 'ja', 'ko']
```

#### Konversi Format Otomatis
Sistem secara otomatis mengkonversi format VTT ke SRT:
```python
# Konversi VTT ke SRT
async def _convert_vtt_to_srt(vtt_path: str, srt_path: str):
    # Konversi otomatis format waktu dan struktur subtitle
```

### 3. Solusi Cadangan Pengenalan Suara

#### Instal Whisper
```bash
# Instal Whisper
pip install openai-whisper

# Verifikasi instalasi
whisper --help
```

#### Pilihan Model
```python
# Pilih model berdasarkan kebutuhan
models = {
    "tiny": "39MB, tercepat, akurasi lebih rendah",
    "base": "74MB, lebih cepat, akurasi menengah (direkomendasikan)",
    "small": "244MB, kecepatan menengah, akurasi lebih tinggi",
    "medium": "769MB, lebih lambat, akurasi sangat tinggi",
    "large": "1550MB, paling lambat, akurasi tertinggi"
}
```

#### Konfigurasi Bahasa
```python
# Tentukan bahasa untuk meningkatkan akurasi
languages = {
    "zh": "Mandarin",
    "en": "Inggris",
    "ja": "Jepang",
    "ko": "Korea",
    "auto": "Deteksi otomatis"
}
```

## 📊 Saran Optimasi Performa

### 1. Optimasi Jaringan
- Gunakan koneksi jaringan yang stabil
- Hindari unduhan selama jam sibuk
- Pertimbangkan menggunakan proxy atau VPN

### 2. Optimasi Sistem
- Pastikan ruang disk yang cukup
- Tutup aplikasi yang tidak diperlukan
- Gunakan disk SSD untuk meningkatkan performa I/O

### 3. Optimasi Konfigurasi
```python
# Optimasi konfigurasi unduhan
ydl_opts = {
    'format': 'best[ext=mp4]/best',  # Pilih kualitas terbaik
    'writesubtitles': True,
    'writeautomaticsub': True,
    'subtitleslangs': ['ai-zh', 'zh-Hans', 'en'],
    'subtitlesformat': 'srt',
    'noplaylist': True,
    'quiet': True,
    'no_warnings': False,  # Tampilkan informasi peringatan
}
```

## 🔧 Pemecahan Masalah Lanjutan

### 1. Periksa Versi yt-dlp
```bash
# Perbarui ke versi terbaru
pip install --upgrade yt-dlp

# Periksa versi
yt-dlp --version
```

### 2. Periksa Cookies Browser
```bash
# Pastikan browser memiliki cookies yang benar
# Kunjungi Bilibili/YouTube di browser dan login
# Periksa apakah cookies valid
```

### 3. Tes Koneksi Jaringan
```bash
# Tes koneksi jaringan
ping www.bilibili.com
ping www.youtube.com

# Tes resolusi DNS
nslookup www.bilibili.com
nslookup www.youtube.com
```

### 4. Periksa Izin File
```bash
# Periksa izin direktori unduh
ls -la /path/to/download/directory

# Pastikan memiliki izin tulis
chmod 755 /path/to/download/directory
```

## 📞 Mendapatkan Bantuan

### 1. Lihat Log
```bash
# Lihat log detail
tail -f backend.log

# Lihat log error
grep "ERROR" backend.log
```

### 2. Gunakan Alat Diagnosa
```bash
# Diagnosa lengkap
python scripts/debug_subtitle_download.py <url> <browser>

# Periksa pengenalan suara
python scripts/debug_subtitle_download.py --check-speech
```

### 3. FAQ Masalah Umum

**Q: Mengapa unduhan subtitle Bilibili selalu gagal?**
A: Subtitle Bilibili memerlukan login untuk diunduh, pastikan login akun Bilibili di browser dan pilih browser yang benar.

**Q: Bagaimana jika unduhan subtitle YouTube gagal?**
A: Coba langkah-langkah berikut:
1. Periksa apakah video memiliki subtitle
2. Coba bahasa subtitle berbeda
3. Gunakan pengenalan suara untuk menghasilkan subtitle

**Q: Bagaimana jika pengenalan suara terlalu lambat?**
A: Dapat:
1. Gunakan model yang lebih kecil (tiny atau base)
2. Tingkatkan waktu timeout
3. Periksa performa sistem

**Q: Bagaimana meningkatkan tingkat keberhasilan unduhan subtitle?**
A: Direkomendasikan:
1. Pastikan koneksi jaringan stabil
2. Gunakan versi yt-dlp terbaru
3. Konfigurasi cookies browser dengan benar
4. Instal Whisper sebagai solusi cadangan

## 🎯 Praktik Terbaik

### 1. Saran Penggunaan Harian
- Prioritaskan penggunaan subtitle asli Bilibili/YouTube
- Konfigurasi pengenalan suara sebagai solusi cadangan
- Perbarui yt-dlp dan Whisper secara berkala
- Jaga status login browser

### 2. Saran Pemrosesan Batch
- Proses video dalam jumlah besar secara bertahap
- Pantau penggunaan sumber daya sistem
- Atur waktu timeout yang wajar
- Simpan hasil diagnosa untuk analisis

### 3. Saran Penanganan Error
- Catat informasi error yang detail
- Gunakan alat diagnosa untuk menganalisis masalah
- Coba berbagai solusi
- Berikan feedback segera kepada tim pengembangan

---

Melalui panduan ini, Anda seharusnya dapat menyelesaikan sebagian besar masalah unduhan subtitle. Jika masalah masih berlanjut, gunakan alat diagnosa untuk menghasilkan laporan detail, dan hubungi tim dukungan teknis.
