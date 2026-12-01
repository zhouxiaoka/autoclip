# 🏗️ Dokumen Desain Arsitektur Backend

## 📋 Ringkasan

Backend alat pemotong video otomatis mengadopsi desain modular, mendukung pemrosesan paralel multi-proyek, dilengkapi dengan mekanisme penanganan error, manajemen konfigurasi, dan keamanan yang lengkap.

## 🏛️ Lapisan Arsitektur

### 1. Lapisan Manajemen Konfigurasi (Configuration Layer)

```
src/config.py
├── ConfigManager          # Manajer konfigurasi terpadu
├── Settings              # Kelas pengaturan aplikasi
├── APIConfig             # Konfigurasi API
├── ProcessingConfig      # Konfigurasi parameter pemrosesan
└── PathConfig           # Konfigurasi jalur
```

**Fitur:**
- Dukungan variabel lingkungan
- Validasi konfigurasi
- Kompatibilitas mundur
- Konfigurasi multi-proyek

### 2. Lapisan Penanganan Error (Error Handling Layer)

```
src/utils/error_handler.py
├── AutoClipsException    # Kelas exception dasar
├── Kelas exception khusus            # APIError, NetworkError, dll.
├── ErrorHandler         # Penangan error
├── CircuitBreaker       # Circuit breaker
└── RetryConfig          # Konfigurasi retry
```

**Fitur:**
- Penanganan error bertingkat
- Mekanisme retry otomatis
- Pola circuit breaker
- Manajemen konteks error

### 3. Lapisan Keamanan (Security Layer)

```
src/utils/api_key_manager.py
├── APIKeyManager        # Manajer kunci API
├── Penyimpanan terenkripsi             # Enkripsi Fernet
├── Rotasi kunci             # Pembaruan kunci
└── Statistik penggunaan             # Monitoring penggunaan
```

**Fitur:**
- Penyimpanan terenkripsi kunci API
- Validasi format kunci
- Manajemen kedaluwarsa otomatis
- Pelacakan statistik penggunaan

### 4. Lapisan Pipeline Pemrosesan (Pipeline Layer)

```
src/pipeline/
├── step1_outline.py     # Ekstraksi outline
├── step2_timeline.py    # Pemosisian timeline
├── step3_scoring.py     # Penilaian konten
├── step4_title.py       # Pembuatan judul
├── step5_clustering.py  # Klaster topik
└── step6_cutting.py     # Pemotongan video
```

**Fitur:**
- Desain modular
- Langkah pemrosesan independen
- Cache hasil antara
- Mekanisme pemulihan error

### 5. Lapisan Utilitas (Utilities Layer)

```
src/utils/
├── llm_client.py        # Klien LLM
├── text_processor.py    # Pemrosesan teks
├── video_processor.py   # Pemrosesan video
└── file_manager.py      # Manajemen file
```

**Fitur:**
- Interface panggilan LLM terpadu
- Segmentasi dan penggabungan teks
- Wrapper pemrosesan video
- Abstraksi operasi file

## 🔄 Alur Data

### Alur Pemrosesan

```
File input → Validasi konfigurasi → Pemrosesan chunk → Panggilan LLM → Parsing hasil → Pembuatan file → Output
    ↓         ↓         ↓         ↓         ↓         ↓         ↓
  Validator   Manajemen konfigurasi   Pemrosesan teks   Manajemen API   Penanganan error   Manajemen file   Metadata
```

### Alur Penanganan Error

```
Exception terjadi → Klasifikasi error → Penanganan error → Retry/circuit breaker → Pencatatan log → Feedback pengguna
    ↓         ↓         ↓         ↓         ↓         ↓
  Catcher   Classifier    Handler     Recover   Logger     Feedbacker
```

## 🛡️ Desain Keamanan

### 1. Manajemen Kunci API

- **Penyimpanan terenkripsi**: Menggunakan enkripsi simetris Fernet
- **Rotasi kunci**: Mendukung pembaruan dan rotasi kunci
- **Kontrol akses**: Akses kunci berbasis peran
- **Monitoring penggunaan**: Statistik dan audit penggunaan kunci

### 2. Validasi Input

- **Validasi tipe file**: Membatasi tipe file upload
- **Batas ukuran**: Mencegah serangan file besar
- **Validasi konten**: Memverifikasi integritas konten file
- **Keamanan jalur**: Mencegah serangan traversal jalur

### 3. Penanganan Informasi Error

- **Filtering informasi sensitif**: Tidak mengekspos detail error internal
- **Klasifikasi error**: Membedakan error pengguna dan sistem
- **Penyamarkan log**: Tidak mencatat informasi sensitif di log

## 📊 Optimasi Kinerja

### 1. Pemrosesan Konkuren

- **Pemrosesan async**: Menggunakan asyncio untuk mendukung konkurensi
- **Antrian tugas**: Mendukung pemrosesan tugas latar belakang
- **Resource pool**: Manajemen connection pool dan thread pool

### 2. Mekanisme Cache

- **Cache hasil**: Cache hasil panggilan LLM
- **Cache konfigurasi**: Cache informasi konfigurasi
- **Cache file**: Cache hasil antara pemrosesan

### 3. Manajemen Resource

- **Optimasi memori**: Pemrosesan streaming file besar
- **Optimasi disk**: Pembersihan file sementara
- **Optimasi jaringan**: Reuse koneksi dan kontrol timeout

## 🔧 Manajemen Konfigurasi

### Variabel Lingkungan

```bash
# Konfigurasi wajib
DASHSCOPE_API_KEY=your_api_key_here
AUTO_CLIPS_MASTER_PASSWORD=your_master_password

# Konfigurasi opsional
MODEL_NAME=qwen-plus
CHUNK_SIZE=5000
MIN_SCORE_THRESHOLD=0.7
MAX_CLIPS_PER_COLLECTION=5
LOG_LEVEL=INFO
```

### File Konfigurasi

```json
{
  "api_config": {
    "model_name": "qwen-plus",
    "max_tokens": 4096,
    "timeout": 30
  },
  "processing_config": {
    "chunk_size": 5000,
    "min_score_threshold": 0.7,
    "max_retries": 3
  },
  "paths": {
    "project_root": "/path/to/project",
    "uploads_dir": "/path/to/uploads",
    "temp_dir": "/path/to/temp"
  }
}
```

## 🧪 Strategi Pengujian

### 1. Unit Test

- **Test konfigurasi**: Test loading dan validasi konfigurasi
- **Test penanganan error**: Test exception handling dan retry
- **Test API**: Test klien LLM
- **Test utilitas**: Test berbagai fungsi utilitas

### 2. Integration Test

- **Test pipeline**: Test alur pemrosesan lengkap
- **Test pemrosesan file**: Test upload dan download file
- **Test integrasi API**: Test integrasi dengan API eksternal

### 3. Performance Test

- **Test beban**: Test kemampuan pemrosesan konkuren
- **Test memori**: Test penggunaan memori
- **Test jaringan**: Test kinerja permintaan jaringan

## 📈 Pemantauan dan Logging

### 1. Sistem Logging

```python
# Konfigurasi logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('auto_clips.log'),
        logging.StreamHandler()
    ]
)
```

### 2. Pemantauan Kinerja

- **Waktu pemrosesan**: Catat waktu pemrosesan tiap langkah
- **Penggunaan resource**: Monitor penggunaan CPU, memori, disk
- **Tingkat error**: Statistik frekuensi terjadinya error
- **Tingkat keberhasilan**: Statistik tingkat keberhasilan pemrosesan

### 3. Health Check

- **Status layanan**: Periksa apakah semua layanan berjalan normal
- **Cek dependensi**: Periksa apakah dependensi eksternal tersedia
- **Cek resource**: Periksa apakah resource sistem mencukupi

## 🚀 Arsitektur Deployment

### Lingkungan Development

```
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│   Streamlit     │    │   React Dev     │    │   FastAPI Dev   │
│   (Antarmuka prototipe)    │    │   (Frontend development)     │    │   (Backend development)     │
└─────────────────┘    └─────────────────┘    └─────────────────┘
```

### Lingkungan Produksi

```
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│   Nginx         │    │   React Build   │    │   FastAPI       │
│   (Reverse proxy)     │    │   (Frontend production)     │    │   (Backend production)     │
└─────────────────┘    └─────────────────┘    └─────────────────┘
         │                       │                       │
         └───────────────────────┼───────────────────────┘
                                 │
                    ┌─────────────────┐
                    │   Redis Cache   │
                    │   (Lapisan cache)       │
                    └─────────────────┘
```

## 🔄 Kontrol Versi

### Versi Semantik

- **Versi utama**: Modifikasi API yang tidak kompatibel
- **Versi minor**: Penambahan fitur yang kompatibel mundur
- **Versi patch**: Koreksi masalah yang kompatibel mundur

### Strategi Migrasi

- **Kompatibilitas mundur**: Versi baru mempertahankan kompatibilitas dengan versi lama
- **Migrasi bertahap**: Mendukung migrasi fitur secara bertahap
- **Mekanisme rollback**: Mendukung rollback cepat ke versi lama

## 📚 Praktik Terbaik

### 1. Standar Kode

- **PEP 8**: Mengikuti standar kode Python
- **Tipe anotasi**: Menggunakan type hints
- **Dokumentasi string**: Dokumentasi lengkap fungsi dan kelas
- **Penanganan error**: Cara penanganan error yang konsisten

### 2. Praktik Keamanan

- **Hak minimum**: Menggunakan hak yang diperlukan minimum
- **Validasi input**: Validasi ketat semua input
- **Transmisi terenkripsi**: Enkripsi transmisi data sensitif
- **Pembaruan rutin**: Pembaruan rutin package dependensi

### 3. Praktik Kinerja

- **Pemrosesan async**: Gunakan pemrosesan async untuk meningkatkan kinerja
- **Strategi cache**: Gunakan cache dengan tepat
- **Pembersihan resource**: Bersihkan resource sementara tepat waktu
- **Monitoring alert**: Setup monitoring kinerja dan alert

---

**Catatan**: Dokumen ini akan terus diperbarui seiring perkembangan proyek, silakan perhatikan versi terbaru.
