# 🎤 Desain Ulang Modul Pengenalan Ucapan

## 📋 Gambaran Umum

Berdasarkan kebutuhan pengguna, kami melakukan desain ulang menyeluruh terhadap modul pengenalan ucapan, dengan perbaikan utama meliputi:

1. **Penghapusan data subtitle pengujian** - kegagalan transkripsi langsung melaporkan kegagalan tugas, tidak lagi memakai data mock
2. **Dukungan pengenalan multibahasa** - mendukung bahasa Mandarin, Inggris, Jepang, Korea, dan banyak bahasa lainnya
3. **Dukungan berbagai integrasi API** - mendukung Whisper lokal, OpenAI API, Azure Speech Services, dan lain-lain

## 🔧 Perbaikan Utama

### 1. Penghapusan Fitur Subtitle Pengujian

**Masalah sebelumnya:**
- Saat pengenalan ucapan gagal, sistem akan menghasilkan file subtitle pengujian
- Isi subtitle pengujian tidak akurat, memengaruhi kualitas pemrosesan selanjutnya
- Pengguna mungkin mengira pemrosesan berhasil

**Perbaikan saat ini:**
- Fitur pembuatan subtitle pengujian dihapus sepenuhnya
- Saat pengenalan ucapan gagal, langsung dilempar pengecualian
- Menjamin kualitas data di lingkungan produksi

```python
# Sebelumnya: mengembalikan None atau subtitle pengujian
result = generate_subtitle_for_video(video_path)
if result is None:
    # membuat subtitle pengujian...

# Sekarang: melempar pengecualian saat gagal
try:
    result = generate_subtitle_for_video(video_path)
except SpeechRecognitionError as e:
    # menangani kegagalan pengenalan ucapan
    logger.error(f"Pengenalan ucapan gagal: {e}")
    raise
```

### 2. Dukungan Multibahasa

**Bahasa yang didukung:**
- Mandarin (sederhana/tradisional)
- Inggris (Amerika/Britania)
- Jepang
- Korea
- Prancis
- Jerman
- Spanyol
- Rusia
- Arab
- Portugis
- Italia
- Deteksi otomatis

**Cara pakai:**
```python
from shared.utils.speech_recognizer import generate_subtitle_for_video, LanguageCode

# Menentukan bahasa
result = generate_subtitle_for_video(
    video_path,
    language=LanguageCode.CHINESE_SIMPLIFIED
)

# Deteksi bahasa otomatis
result = generate_subtitle_for_video(
    video_path,
    language=LanguageCode.AUTO
)
```

### 3. Berbagai Layanan Pengenalan Ucapan

**Layanan yang didukung:**

| Layanan | Ciri | Persyaratan konfigurasi |
|------|------|----------|
| Whisper lokal | Gratis, offline, akurasi tinggi | Instal whisper dan ffmpeg |
| OpenAI API | Akurasi tertinggi, mendukung banyak bahasa | Kunci API OpenAI |
| Azure Speech | Tingkat perusahaan, fitur kaya | Akun Azure dan kunci API |
| Google Speech | Akurasi tinggi, mendukung fitur lanjutan | Akun Google Cloud |
| Alibaba Cloud Speech | Hasil pengenalan Mandarin baik | Akun Alibaba Cloud dan kunci API |

**Strategi pemilihan otomatis:**
1. Whisper lokal (disarankan)
2. OpenAI API
3. Azure Speech Services
4. Google Speech-to-Text
5. Alibaba Cloud Speech Recognition

## 🚀 Antarmuka API Baru

### Kueri Status Pengenalan Ucapan

```bash
GET /api/v1/speech-recognition/status
```

Balasan:
```json
{
  "available_methods": {
    "whisper_local": true,
    "openai_api": false,
    "azure_speech": false,
    "google_speech": false,
    "aliyun_speech": false
  },
  "supported_languages": ["zh", "en", "ja", "ko", "auto"],
  "whisper_models": ["tiny", "base", "small", "medium", "large"],
  "default_config": {
    "method": "whisper_local",
    "language": "auto",
    "model": "base",
    "timeout": 300
  }
}
```

### Pengujian Konfigurasi

```bash
POST /api/v1/speech-recognition/test
```

Isi permintaan:
```json
{
  "method": "whisper_local",
  "language": "zh",
  "model": "base",
  "timeout": 300
}
```

### Panduan Instalasi

```bash
GET /api/v1/speech-recognition/install-guide?method=whisper_local
```

## 📝 Manajemen Konfigurasi

### Konfigurasi Variabel Lingkungan

```bash
# Metode pengenalan ucapan
export SPEECH_RECOGNITION_METHOD="whisper_local"

# Pengaturan bahasa
export SPEECH_RECOGNITION_LANGUAGE="zh"

# Model Whisper
export SPEECH_RECOGNITION_MODEL="base"

# Waktu timeout
export SPEECH_RECOGNITION_TIMEOUT="300"

# Kunci API (sesuai layanan yang dipilih)
export OPENAI_API_KEY="your-openai-key"
export AZURE_SPEECH_KEY="your-azure-key"
export AZURE_SPEECH_REGION="your-region"
export GOOGLE_APPLICATION_CREDENTIALS="path/to/credentials.json"
export ALIYUN_ACCESS_KEY_ID="your-access-key"
export ALIYUN_ACCESS_KEY_SECRET="your-secret-key"
export ALIYUN_SPEECH_APP_KEY="your-app-key"
```

### File Konfigurasi

Di `data/settings.json` dapat dikonfigurasi:

```json
{
  "speech_recognition_method": "whisper_local",
  "speech_recognition_language": "zh",
  "speech_recognition_model": "base",
  "speech_recognition_timeout": 300
}
```

## 🔍 Penanganan Kesalahan

### Tipe Pengecualian Baru

```python
from shared.utils.speech_recognizer import SpeechRecognitionError

try:
    result = generate_subtitle_for_video(video_path)
except SpeechRecognitionError as e:
    # menangani kesalahan pengenalan ucapan
    logger.error(f"Pengenalan ucapan gagal: {e}")
    # dapat memilih mencoba ulang atau memakai metode lain
```

### Tipe Kesalahan

1. **Layanan tidak tersedia** - layanan pengenalan ucapan yang ditentukan belum diinstal atau dikonfigurasi
2. **File tidak ada** - file video tidak ada atau tidak dapat diakses
3. **Timeout eksekusi** - pemrosesan pengenalan ucapan melebihi batas waktu
4. **Eksekusi gagal** - layanan pengenalan ucapan gagal dieksekusi
5. **Kesalahan konfigurasi** - konfigurasi parameter tidak benar

## 📊 Optimasi Kinerja

### Pemilihan Model Whisper

| Model | Ukuran | Kecepatan | Akurasi | Skenario penggunaan |
|------|------|------|--------|----------|
| tiny | 39MB | ⭐⭐⭐⭐⭐ | ⭐⭐ | Pengujian cepat |
| base | 74MB | ⭐⭐⭐⭐ | ⭐⭐⭐ | Penggunaan sehari-hari |
| small | 244MB | ⭐⭐⭐ | ⭐⭐⭐⭐ | Kebutuhan kualitas tinggi |
| medium | 769MB | ⭐⭐ | ⭐⭐⭐⭐⭐ | Penggunaan profesional |
| large | 1550MB | ⭐ | ⭐⭐⭐⭐⭐ | Kualitas tertinggi |

### Pengaturan Timeout

- Video pendek (<5 menit): 60 detik
- Video sedang (5-30 menit): 300 detik
- Video panjang (>30 menit): 600 detik

## 🛠️ Panduan Instalasi

### Instalasi Whisper Lokal

```bash
# Instal dependensi Python
pip install openai-whisper

# Instal dependensi sistem
# Ubuntu/Debian
sudo apt update && sudo apt install ffmpeg

# macOS
brew install ffmpeg

# Windows
# Unduh ffmpeg dan tambahkan ke PATH

# Verifikasi instalasi
whisper --help
```

### Konfigurasi Layanan API

#### OpenAI API
```bash
export OPENAI_API_KEY="your-api-key"
```

#### Azure Speech Services
```bash
export AZURE_SPEECH_KEY="your-api-key"
export AZURE_SPEECH_REGION="your-region"
```

#### Google Speech-to-Text
```bash
export GOOGLE_APPLICATION_CREDENTIALS="path/to/credentials.json"
```

#### Alibaba Cloud Speech Recognition
```bash
export ALIYUN_ACCESS_KEY_ID="your-access-key"
export ALIYUN_ACCESS_KEY_SECRET="your-secret-key"
export ALIYUN_SPEECH_APP_KEY="your-app-key"
```

## 🔄 Panduan Migrasi

### Migrasi dari Versi Lama

1. **Perbarui pernyataan impor**
```python
# Versi lama
from shared.utils.speech_recognizer import generate_subtitle_for_video

# Versi baru
from shared.utils.speech_recognizer import (
    generate_subtitle_for_video,
    SpeechRecognitionError,
    LanguageCode
)
```

2. **Perbarui penanganan kesalahan**
```python
# Versi lama
result = generate_subtitle_for_video(video_path)
if result is None:
    # menangani kegagalan

# Versi baru
try:
    result = generate_subtitle_for_video(video_path)
except SpeechRecognitionError as e:
    # menangani kegagalan
```

3. **Hapus kode terkait subtitle pengujian**
```python
# hapus kode ini
if method == "simple":
    return recognizer.generate_subtitle_simple(video_path, output_path)
```

## 📈 Monitoring dan Log

### Pencatatan Log

```python
import logging
logger = logging.getLogger(__name__)

# Mulai pengenalan ucapan
logger.info(f"Memulai pengenalan ucapan: {video_path}")

# Pengenalan ucapan berhasil
logger.info(f"Pengenalan ucapan berhasil: {output_path}")

# Pengenalan ucapan gagal
logger.error(f"Pengenalan ucapan gagal: {error}")
```

### Monitoring Kinerja

Disarankan untuk memantau metrik berikut:
- Tingkat keberhasilan pengenalan ucapan
- Waktu pemrosesan
- Distribusi tipe kesalahan
- Penggunaan berbagai layanan

## 🎯 Praktik Terbaik

1. **Saran untuk lingkungan produksi**
   - Gunakan model `small` atau `medium`
   - Atur waktu timeout yang wajar
   - Konfigurasikan mekanisme pengulangan kesalahan

2. **Pemrosesan multibahasa**
   - Utamakan penggunaan deteksi bahasa otomatis
   - Untuk konten bahasa tertentu, tentukan kode bahasa secara eksplisit
   - Pertimbangkan penggunaan layanan pengenalan ucapan yang khusus

3. **Penanganan kesalahan**
   - Implementasikan penanganan kesalahan yang anggun
   - Sediakan pesan kesalahan yang ramah pengguna
   - Pertimbangkan strategi degradasi

4. **Optimasi kinerja**
   - Pilih model yang sesuai berdasarkan panjang video
   - Gunakan akselerasi GPU (jika tersedia)
   - Pertimbangkan pemrosesan paralel beberapa video

## 🔮 Rencana Masa Depan

1. **Implementasikan lebih banyak layanan API**
   - Baidu Speech Recognition
   - Tencent Cloud Speech Recognition
   - Huawei Cloud Speech Recognition

2. **Peningkatan fitur**
   - Pemisahan pembicara
   - Pengenalan emosi
   - Ekstraksi kata kunci

3. **Optimasi kinerja**
   - Pemrosesan streaming
   - Mekanisme cache
   - Pemrosesan terdistribusi

## 📞 Dukungan Teknis

Jika menemui masalah, silakan:

1. Periksa pesan kesalahan di file log
2. Verifikasi apakah layanan pengenalan ucapan terinstal dengan benar
3. Pastikan file konfigurasi sudah benar
4. Lihat dokumentasi API dan panduan instalasi

Untuk bantuan lebih lanjut, silakan rujuk:
- [Dokumen resmi Whisper](https://github.com/openai/whisper)
- [Dokumen API OpenAI](https://platform.openai.com/docs/api-reference)
- [Dokumen Azure Speech Services](https://docs.microsoft.com/en-us/azure/cognitive-services/speech-service/)
- [Dokumen Google Speech-to-Text](https://cloud.google.com/speech-to-text/docs)
- [Dokumen Alibaba Cloud Speech Recognition](https://help.aliyun.com/product/30413.html)
