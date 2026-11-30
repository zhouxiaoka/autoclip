# Panduan Unggah File SRT Opsional

## Ikhtisar

AutoClip sekarang mendukung dua cara unggah:
1. **Video + File Subtitle**: Pengguna mengunggah video dan file subtitle SRT secara bersamaan
2. **Hanya File Video**: Pengguna hanya mengunggah file video, sistem secara otomatis menggunakan pengenalan suara untuk menghasilkan subtitle

## Fitur Fitur

### ✅ Mode Unggah Cerdas
- **Prioritas Pengguna**: Jika pengguna menyediakan file subtitle, gunakan subtitle pengguna terlebih dahulu
- **Bantuan AI**: Jika pengguna hanya mengunggah video, panggil secara otomatis pengenalan suara untuk menghasilkan subtitle
- **Penanganan Error**: Ketika pengenalan suara gagal, laporkan informasi error secara jelas kepada pengguna

### ✅ Dukungan Multi Bahasa
- Mendukung pengenalan suara 15 bahasa
- Memilih bahasa pengenalan secara cerdas berdasarkan kategori video:
  - Bisnis/Pengetahuan: Prioritas penggunaan pengenalan Mandarin
  - Hiburan: Deteksi bahasa otomatis
  - Lainnya: Deteksi bahasa otomatis

### ✅ Berbagai Cara Pengenalan Suara
- Whisper Lokal (Direkomendasikan)
- API OpenAI
- Azure Speech Services
- Google Speech-to-Text
- Pengenalan Suara Alibaba Cloud

## Cara Penggunaan

### Perubahan Antarmuka Frontend

1. **Pembaruan Pengunggahan**
   - Asli: Harus mengimpor file subtitle (.srt) secara bersamaan
   - Baru: Dapat memilih mengimpor file subtitle (.srt) atau menggunakan AI untuk membuat otomatis

2. **Petunjuk Cerdas**
   - Unggah video + subtitle: Menampilkan dua file
   - Hanya unggah video: Menampilkan "Akan menggunakan pengenalan suara AI untuk membuat file subtitle secara otomatis"

3. **Logika Tombol Unggah**
   - Sebelumnya: Memerlukan video + subtitle + nama proyek
   - Sekarang: Hanya memerlukan video + nama proyek

### Perubahan Interface API

#### Interface Unggah `POST /api/v1/projects/upload`

**Perubahan Parameter:**
```python
# Sebelumnya: srt_file wajib
srt_file: UploadFile = File(...)

# Sekarang: srt_file opsional
srt_file: Optional[UploadFile] = File(None)
```

**Contoh Permintaan:**

1. **Unggah video dan subtitle secara bersamaan**
```python
files = {
    'video_file': ('video.mp4', video_content, 'video/mp4'),
    'srt_file': ('subtitle.srt', srt_content, 'application/x-subrip')
}
data = {
    'project_name': 'Proyek Saya',
    'video_category': 'knowledge'
}
```

2. **Hanya unggah video**
```python
files = {
    'video_file': ('video.mp4', video_content, 'video/mp4')
}
data = {
    'project_name': 'Proyek Saya',
    'video_category': 'knowledge'
}
```

**Contoh Respons:**

Respons sukses tetap sama, tetapi deskripsi proyek akan mencerminkan cara pemrosesan:
```json
{
    "id": "project-id",
    "name": "Proyek Saya",
    "description": "Video: video.mp4 (Akan menghasilkan subtitle menggunakan pengenalan suara)",
    "settings": {
        "auto_generate_subtitle": true,
        "video_category": "knowledge"
    }
}
```

**Penanganan Error:**

Mengembalikan error 400 ketika pengenalan suara gagal:
```json
{
    "detail": "Pengenalan suara gagal: Tidak ada layanan pengenalan suara yang tersedia, silakan install whisper atau konfigurasi kunci API. Silakan unggah file subtitle secara manual atau periksa konfigurasi layanan pengenalan suara."
}
```

## Implementasi Teknis

### Implementasi Backend

1. **Validasi Parameter**
   ```python
   # Validasi file video (wajib)
   if not video_file.filename.lower().endswith(('.mp4', '.avi', '.mov', '.mkv', '.webm')):
       raise HTTPException(status_code=400, detail="Format file video tidak valid")

   # Validasi file subtitle (opsional)
   if srt_file and not srt_file.filename.lower().endswith('.srt'):
       raise HTTPException(status_code=400, detail="Format file subtitle tidak valid")
   ```

2. **Logika Pemrosesan Subtitle**
   ```python
   if srt_file:
       # Simpan file subtitle yang disediakan pengguna
       srt_path = save_user_subtitle(srt_file)
   else:
       # Gunakan pengenalan suara untuk menghasilkan subtitle
       srt_path = generate_subtitle_with_speech_recognition(video_path, language, model)
   ```

3. **Strategi Pemilihan Bahasa**
   ```python
   # Tentukan bahasa berdasarkan kategori video
   language = "auto"  # Default deteksi otomatis
   if video_category in ["business", "knowledge"]:
       language = "zh"  # Konten Mandarin
   elif video_category == "entertainment":
       language = "auto"  # Konten hiburan mungkin multi-bahasa
   ```

### Implementasi Frontend

1. **Modifikasi Logika Unggah**
   ```typescript
   // Hapus validasi wajib file subtitle
   if (!files.video) {
       message.error('Pilih file video')
       return
   }
   // if (!files.srt) {  // Hapus pemeriksaan ini
   //     message.error('Harus mengimpor file subtitle (.srt) secara bersamaan')
   //     return
   // }
   ```

2. **Pembaruan Petunjuk UI**
   ```typescript
   // Petunjuk cerdas
   {files.video && !files.srt && (
       <div>Akan menggunakan pengenalan suara AI untuk membuat file subtitle secara otomatis</div>
   )}
   ```

3. **Modifikasi Panggilan API**
   ```typescript
   const formData = new FormData()
   formData.append('video_file', data.video_file)
   if (data.srt_file) {  // Hanya tambahkan jika ada file subtitle
       formData.append('srt_file', data.srt_file)
   }
   ```

## Persyaratan Konfigurasi

### Konfigurasi Layanan Pengenalan Suara

Untuk menggunakan fungsi pengenalan suara otomatis, perlu mengonfigurasi setidaknya satu layanan pengenalan suara:

#### 1. Whisper Lokal (Direkomendasikan)
```bash
# Instal Whisper
pip install openai-whisper

# Instal FFmpeg
# macOS
brew install ffmpeg
# Ubuntu/Debian
sudo apt install ffmpeg
```

#### 2. API OpenAI
```bash
export OPENAI_API_KEY="kunci-api-anda"
```

#### 3. Azure Speech Services
```bash
export AZURE_SPEECH_KEY="kunci-api-anda"
export AZURE_SPEECH_REGION="region-anda"
```

#### 4. Google Speech-to-Text
```bash
export GOOGLE_APPLICATION_CREDENTIALS="jalur/ke/credentials.json"
```

#### 5. Pengenalan Suara Alibaba Cloud
```bash
export ALIYUN_ACCESS_KEY_ID="access-key-anda"
export ALIYUN_ACCESS_KEY_SECRET="secret-key-anda"
export ALIYUN_SPEECH_APP_KEY="app-key-anda"
```

### Periksa Status Konfigurasi

Dapat memeriksa status layanan pengenalan suara melalui titik akhir API baru:

```bash
# Periksa metode pengenalan suara yang tersedia
GET /api/v1/speech-recognition/status

# Contoh Respons
{
    "available_methods": {
        "whisper_local": true,
        "openai_api": false,
        "azure_speech": false,
        "google_speech": false,
        "aliyun_speech": false
    },
    "supported_languages": ["zh", "en", "ja", "ko", "fr", "de", ...],
    "whisper_models": ["tiny", "base", "small", "medium", "large"],
    "default_config": {
        "method": "whisper_local",
        "language": "auto",
        "model": "base",
        "timeout": 300
    }
}
```

## Praktik Terbaik

### 1. Optimasi Pengalaman Pengguna
- **Petunjuk Jelas**: Beritahu pengguna dengan jelas bahwa file subtitle adalah opsional
- **Waktu Pemrosesan**: Beritahu pengguna bahwa pengenalan suara mungkin memerlukan waktu lebih lama
- **Pemulihan Error**: Menyediakan alternatif unggah subtitle manual

### 2. Pertimbangan Performa
- **Pilihan Model**: Gunakan model `base` default untuk menyeimbangkan kecepatan dan akurasi
- **Optimasi Bahasa**: Pilih bahasa pengenalan yang sesuai berdasarkan jenis konten
- **Pengaturan Timeout**: Atur timeout pengenalan suara secara wajar (default 5 menit)

### 3. Penanganan Error
- **Pemeriksaan Layanan**: Periksa ketersediaan layanan pengenalan suara saat start
- **Strategi Fallback**: Coba layanan pengenalan suara berbeda secara berurutan
- **Ramah Pengguna**: Menyediakan informasi error yang jelas dan saran solusi

## Pemecahan Masalah

### Masalah Umum

1. **"Tidak ada layanan pengenalan suara yang tersedia"**
   - Periksa apakah Whisper telah terinstal: `which whisper`
   - Periksa apakah kunci API telah dikonfigurasi
   - Periksa status layanan: `GET /api/v1/speech-recognition/status`

2. **"Pengenalan suara timeout"**
   - Periksa ukuran file video (direkomendasikan <100MB)
   - Tingkatkan pengaturan timeout
   - Coba gunakan model yang lebih cepat (tiny/base)

3. **"File subtitle tidak ditemukan"**
   - Periksa apakah Whisper telah terinstal dengan benar
   - Lihat log backend untuk error detail
   - Coba jalankan perintah Whisper secara manual untuk tes

### Langkah Debugging

1. **Periksa Status Layanan**
   ```bash
   curl http://localhost:8000/api/v1/speech-recognition/status
   ```

2. **Lihat Log Backend**
   ```bash
   tail -f backend/backend.log
   ```

3. **Tes Instalasi Whisper**
   ```bash
   whisper --help
   ffmpeg -version
   ```

## Catatan Pembaruan

### v1.0.0
- ✅ Mendukung unggah file SRT opsional
- ✅ Mengintegrasikan berbagai layanan pengenalan suara
- ✅ Pemilihan bahasa cerdas
- ✅ Penanganan error yang lengkap
- ✅ Petunjuk antarmuka ramah pengguna

---

## Dokumentasi Terkait

- [Dokumen Redesain Pengenalan Suara](./SPEECH_RECOGNITION_REDESIGN.id.md)
- [Panduan Pengaturan Pengenalan Suara](./SPEECH_RECOGNITION_SETUP.id.md)
- [Dokumen Arsitektur Backend](./BACKEND_ARCHITECTURE.id.md)
