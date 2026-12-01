# 🎤 Panduan Pengaturan Pengenalan Suara

## 📋 Ikhtisar

AutoClip mendukung berbagai cara pengenalan suara untuk menghasilkan file subtitle. Ketika video tidak memiliki subtitle, sistem secara otomatis menghasilkan subtitle untuk memastikan proses pipeline dapat berjalan normal.

## 🔧 Cara Pengenalan Suara yang Didukung

### 1. Whisper Lokal (Direkomendasikan)

**Kelebihan:**
- ✅ Menjalankan sepenuhnya lokal, tanpa jaringan
- ✅ Tidak memerlukan Kunci API
- ✅ Gratis digunakan
- ✅ Mendukung berbagai bahasa
- ✅ Akurasi relatif tinggi

**Cara Instalasi:**

```bash
# Cara 1: Install menggunakan pip
pip install openai-whisper

# Cara 2: Install menggunakan conda
conda install -c conda-forge openai-whisper

# Cara 3: Install dari sumber
git clone https://github.com/openai/whisper.git
cd whisper
pip install -e .
```

**Verifikasi Instalasi:**
```bash
whisper --help
```

**Pilihan Model:**
- `tiny`: 39MB, tercepat, akurasi lebih rendah
- `base`: 74MB, lebih cepat, akurasi menengah (default)
- `small`: 244MB, kecepatan menengah, akurasi lebih tinggi
- `medium`: 769MB, lebih lambat, akurasi sangat tinggi
- `large`: 1550MB, paling lambat, akurasi tertinggi

### 2. API OpenAI (Direncanakan)

**Kelebihan:**
- ✅ Akurasi tertinggi
- ✅ Mendukung berbagai bahasa
- ❌ Memerlukan Kunci API
- ❌ Memerlukan koneksi jaringan
- ❌ Ada biaya penggunaan

**Cara Pengaturan:**
```bash
# Set variabel lingkungan
export OPENAI_API_KEY="your-api-key-here"
```

### 3. Subtitle Tes (Cadangan)

**Kelebihan:**
- ✅ Tidak perlu menginstal dependensi
- ✅ Siap digunakan segera
- ❌ Hanya konten tes, bukan subtitle nyata
- ❌ Efek pemrosesan pipeline terbatas

## 🚀 Cara Penggunaan

### Mode Otomatis (Default)

Sistem secara otomatis memilih metode terbaik yang tersedia:

```python
from shared.utils.speech_recognizer import generate_subtitle_for_video

# Pilih metode terbaik secara otomatis
result = generate_subtitle_for_video(video_path, method="auto")
```

### Spesifikasi Metode Manual

```python
# Paksa menggunakan Whisper lokal
result = generate_subtitle_for_video(video_path, method="whisper_local")

# Paksa menggunakan API OpenAI
result = generate_subtitle_for_video(video_path, method="openai_api")

# Paksa menggunakan subtitle tes
result = generate_subtitle_for_video(video_path, method="simple")
```

### Periksa Metode yang Tersedia

```python
from shared.utils.speech_recognizer import get_available_speech_recognition_methods

methods = get_available_speech_recognition_methods()
print(methods)
# Contoh output:
# {
#     "whisper_local": True,
#     "openai_api": False,
#     "simple": True
# }
```

## 📝 Opsi Konfigurasi

### Modifikasi Parameter Whisper

Di `shared/utils/speech_recognizer.py` dapat memodifikasi parameter Whisper:

```python
cmd = [
    'whisper',
    str(video_path),
    '--output_dir', str(output_path.parent),
    '--output_format', 'srt',
    '--language', 'zh',  # Bahasa: zh (Mandarin), en (Inggris), auto (deteksi otomatis)
    '--model', 'base'    # Model: tiny, base, small, medium, large
]
```

### Penjelasan Parameter Umum

- `--language`: Spesifikasikan bahasa, meningkatkan akurasi pengenalan
- `--model`: Pilih ukuran model, mempengaruhi kecepatan dan akurasi
- `--output_format`: Format output, mendukung srt, vtt, txt, dll.
- `--task`: Jenis tugas, transcribe (transkripsi) atau translate (terjemahan)

## 🔍 Pemecahan Masalah

### Masalah Instalasi Whisper

**Masalah:** `whisper: command not found`

**Solusi:**
```bash
# Periksa apakah instalasi berhasil
pip list | grep whisper

# Instal ulang
pip uninstall openai-whisper
pip install openai-whisper

# Periksa PATH
which whisper
```

**Masalah:** Dependensi hilang

**Solusi:**
```bash
# Instal dependensi sistem (Ubuntu/Debian)
sudo apt update
sudo apt install ffmpeg

# Instal dependensi sistem (macOS)
brew install ffmpeg

# Instal dependensi Python
pip install torch torchvision torchaudio
```

### Optimasi Performa

**Masalah:** Whisper berjalan terlalu lambat

**Solusi:**
1. Gunakan model yang lebih kecil: `--model tiny`
2. Gunakan akselerasi GPU (jika tersedia)
3. Proses video panjang secara tersegmentasi

**Masalah:** Memori tidak mencukupi

**Solusi:**
1. Gunakan model yang lebih kecil
2. Tambah memori sistem
3. Gunakan mode CPU

## 📊 Perbandingan Performa

| Metode | Kecepatan | Akurasi | Biaya | Tergantung Jaringan | Tingkat Instalasi |
|------|------|------|------|----------|----------|
| Whisper tiny | ⭐⭐⭐⭐⭐ | ⭐⭐ | Gratis | Tidak | Sederhana |
| Whisper base | ⭐⭐⭐⭐ | ⭐⭐⭐ | Gratis | Tidak | Sederhana |
| Whisper small | ⭐⭐⭐ | ⭐⭐⭐⭐ | Gratis | Tidak | Sederhana |
| Whisper medium | ⭐⭐ | ⭐⭐⭐⭐⭐ | Gratis | Tidak | Sederhana |
| OpenAI API | ⭐⭐⭐⭐ | ⭐⭐⭐⭐⭐ | Berbayar | Ya | Sederhana |
| Subtitle Tes | ⭐⭐⭐⭐⭐ | ⭐ | Gratis | Tidak | Tanpa Instalasi |

## 🎯 Konfigurasi yang Direkomendasikan

### Lingkungan Pengembangan
```bash
# Instal model base (menyeimbangkan kecepatan dan akurasi)
pip install openai-whisper
```

### Lingkungan Produksi
```bash
# Instal model small atau medium (akurasi lebih tinggi)
pip install openai-whisper
# Pertimbangkan menggunakan akselerasi GPU
```

### Lingkungan Tes
```bash
# Tidak perlu instalasi, menggunakan subtitle tes
# Sistem secara otomatis menghasilkan file subtitle tes
```

## 📞 Dukungan Teknis

Jika mengalami masalah, silakan:

1. Periksa informasi error di file log
2. Verifikasi apakah Whisper telah terinstal dengan benar
3. Konfirmasi apakah format file video didukung
4. Periksa apakah sumber daya sistem mencukupi

Lebih banyak bantuan lihat:
- [Dokumentasi Resmi Whisper](https://github.com/openai/whisper)
- [Dokumentasi API OpenAI](https://platform.openai.com/docs/api-reference)
