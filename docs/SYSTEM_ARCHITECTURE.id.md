# Penjelasan Arsitektur Sistem AutoClip

## 🏗️ Arsitektur Sistem Keseluruhan

AutoClip adalah sistem pemotongan video otomatis dan pembuatan koleksi berbasis Python + React, memakai arsitektur frontend-backend terpisah.

### **Komponen Arsitektur**

```
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│   Frontend (React) │  │   Backend (FastAPI)│ │   Sistem File     │
│                 │    │                 │    │                 │
│ - Manajemen proyek│◄──►│ - Layanan API     │◄──►│ - File proyek    │
│ - Pratinjau video │    │ - Logika bisnis   │    │ - File output    │
│ - Monitoring status│   │ - Pemrosesan data │    │ - Metadata       │
└─────────────────┘    └─────────────────┘    └─────────────────┘
                                │
                       ┌─────────────────┐
                       │   Database (SQLite) │
                       │                 │
                       │ - Info proyek    │
                       │ - Metadata klip  │
                       │ - Metadata koleksi │
                       │ - Status tugas   │
                       └─────────────────┘
```

## 📁 Arsitektur Penyimpanan Data

### **1. Lapisan Database (SQLite)**

**Struktur tabel inti:**
- `projects`: informasi dasar proyek
- `clips`: metadata klip
- `collections`: metadata koleksi
- `tasks`: status tugas pemrosesan
- `bilibili_accounts`: informasi akun Bilibili
- `upload_records`: catatan unggahan file

**Relasi data:**
```
projects (1) ──► (N) clips
projects (1) ──► (N) collections
projects (1) ──► (N) tasks
```

### **2. Lapisan Sistem File**

**Struktur direktori:**
```
data/
├── projects/                    # File proyek asli
│   └── {project_id}/           # Satu direktori per proyek
│       ├── raw/                # File video asli
│       ├── step1_outline/      # Hasil pembuatan outline
│       ├── step2_timeline/     # Analisis timeline
│       ├── step3_scoring/      # Penilaian konten
│       ├── step4_title/        # Pembuatan judul
│       ├── step5_clustering/   # Klasterisasi konten
│       └── step6_video/        # Pembuatan video
│           ├── clips_metadata.json    # Metadata klip
│           └── collections_metadata.json # Metadata koleksi
├── output/                      # File output akhir
│   ├── clips/                  # File video klip
│   │   └── {project_id}/       # Diorganisir per proyek
│   ├── collections/            # File video koleksi
│   │   └── {project_id}/       # Diorganisir per proyek
│   └── metadata/               # Metadata global
├── temp/                       # File sementara
├── cache/                      # File cache
├── uploads/                    # File unggahan
└── backups/                    # Cadangan database
```

## 🔄 Alur Data

### **1. Alur Pembuatan Proyek**

```
Pengguna unggah video → buat catatan proyek → simpan file asli → mulai alur pemrosesan
     ↓
Database: tabel projects menambah catatan
Sistem file: data/projects/{project_id}/raw/ menyimpan video
```

### **2. Alur Pemrosesan Video**

```
Video asli → ekstraksi subtitle → analisis konten → pembuatan klip → pembuatan koleksi → output akhir
    ↓           ↓         ↓         ↓         ↓         ↓
step1_outline → step2_timeline → step3_scoring → step4_title → step5_clustering → step6_video
```

### **3. Alur Sinkronisasi Data**

```
Pemrosesan sistem file selesai → metadata dibuat → sinkronkan ke database → tampilan frontend
        ↓              ↓           ↓           ↓
   clips_metadata.json → parsing metadata → tulis ke tabel clips → API mengembalikan
collections_metadata.json → parsing metadata → tulis ke tabel collections → API mengembalikan
```

## 🔧 Implementasi Teknologi Kunci

### **1. Mekanisme Sinkronisasi Data**

- **Sinkronisasi otomatis**: setelah pemrosesan selesai, metadata otomatis disinkronkan ke database
- **Sinkronisasi manual**: menyediakan skrip sinkronisasi untuk data historis
- **Sinkronisasi incremental**: hanya menyinkronkan data yang baru atau diubah

### **2. Manajemen Path**

- **Pengelola path terpadu**: `backend/core/unified_paths.py`
- **Deteksi path dinamis**: otomatis mendeteksi path output terbaik
- **Validasi path**: secara berkala memeriksa konsistensi konfigurasi path

### **3. Manajemen State**

- **State proyek**: pending → processing → completed
- **State tugas**: pending → running → completed/failed
- **Pembaruan real-time**: WebSocket + mekanisme polling

## 🚨 Masalah Umum dan Solusi

### **1. Masalah Data Tidak Konsisten**

**Gejala**: sistem file punya data, tetapi database tidak ada
**Penyebab**: sinkronisasi data gagal atau belum dijalankan
**Solusi**: jalankan `scripts/sync_complete_metadata.py`

### **2. Masalah Path Berantakan**

**Gejala**: file tersebar di beberapa direktori
**Penyebab**: path hardcode bertabrakan dengan path konfigurasi
**Solusi**: gunakan pengelola path terpadu

### **3. Anomali Tampilan Frontend**

**Gejala**: API backend normal, tampilan frontend anomali
**Penyebab**: cache frontend atau masalah manajemen state
**Solusi**: hapus cache browser, restart layanan frontend

## 📋 Perawatan dan Monitoring

### **1. Pemeriksaan Berkala**

- **Konsistensi data**: memeriksa konsistensi antara sistem file dan database
- **Konfigurasi path**: memverifikasi kebenaran konfigurasi path
- **Ruang penyimpanan**: memantau penggunaan ruang disk

### **2. Strategi Cadangan**

- **Cadangan database**: secara berkala mencadangkan database SQLite
- **Cadangan file**: mencadangkan file proyek penting
- **Cadangan konfigurasi**: mencadangkan file konfigurasi sistem

### **3. Monitoring Log**

- **Log aplikasi**: memantau status eksekusi aplikasi
- **Log kesalahan**: menemukan masalah tepat waktu
- **Log kinerja**: memantau kinerja sistem

## 🚀 Praktik Terbaik

### **1. Manajemen Data**

- Jalankan skrip sinkronisasi data secara berkala
- Bersihkan file sementara dan cache tepat waktu
- Pertahankan struktur sistem file yang jelas

### **2. Alur Pengembangan**

- Bersihkan data tes sebelum mengembangkan fitur baru
- Gunakan konfigurasi path yang terpadu
- Perbarui dokumen dan komentar tepat waktu

### **3. Perawatan Pemasangan**

- Lingkungan produksi mencadangkan data secara berkala
- Memantau penggunaan sumber daya sistem
- Perbarui dependensi tepat waktu dan perbaiki kerentanan keamanan
