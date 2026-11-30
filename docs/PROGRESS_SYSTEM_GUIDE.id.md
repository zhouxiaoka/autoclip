# Panduan Penggunaan Sistem Progres yang Ditingkatkan

## 📋 Ringkasan

Proyek ini sudah mewujudkan sistem progres yang ditingkatkan, menyediakan fungsi pelacakan progres, manajemen status, dan penanganan kesalahan yang seragam. Sistem ini mengintegrasikan cache Redis, persistensi database, dan cache memori, memastikan keandalan dan keaktualan informasi progres.

## 🏗️ Arsitektur Sistem

### Tahap Progres

```python
class ProgressStage(Enum):
    INGEST = "INGEST"          # Unduh/Siap (10%)
    SUBTITLE = "SUBTITLE"      # Subtitle/Selaraskan (15%)
    ANALYZE = "ANALYZE"        # Analisis Semantik/Outline (20%)
    HIGHLIGHT = "HIGHLIGHT"    # Penentuan Segmen/Peringkat (25%)
    EXPORT = "EXPORT"          # Ekspor/Pengemasan (20%)
    DONE = "DONE"              # Validasi/Arsip (10%)
    ERROR = "ERROR"            # Status Kesalahan
```

### Status Progres

```python
class ProgressStatus(Enum):
    PENDING = "PENDING"        # Menunggu
    RUNNING = "RUNNING"        # Berjalan
    COMPLETED = "COMPLETED"    # Selesai
    FAILED = "FAILED"          # Gagal
    CANCELLED = "CANCELLED"    # Dibatalkan
```

### Lapisan Penyimpanan

1. **Cache Memori**: akses cepat, menyimpan informasi progres aktif saat ini
2. **Cache Redis**: cache terdistribusi, mendukung berbagi multi-instan
3. **Persistensi Database**: penyimpanan jangka panjang, sinkron dengan status proyek

## 🚀 Cara Penggunaan

### 1. Pelacakan Progres Dasar

```python
from backend.services.enhanced_progress_service import (
    start_progress, update_progress, complete_progress, fail_progress,
    ProgressStage, ProgressStatus
)

# Mulai pelacakan progres
progress_info = start_progress(
    project_id="project_123",
    task_id="task_456",
    initial_message="Mulai memproses video"
)

# Perbarui progres
progress_info = update_progress(
    project_id="project_123",
    stage=ProgressStage.SUBTITLE,
    message="Sedang membuat subtitle",
    sub_progress=50.0  # 50% selesai di tahap saat ini
)

# Selesaikan progres
progress_info = complete_progress(
    project_id="project_123",
    message="Pemrosesan video selesai"
)

# Tandai gagal
progress_info = fail_progress(
    project_id="project_123",
    error_message="File video rusak"
)
```

### 2. Penggunaan dalam Layanan

```python
from backend.services.enhanced_progress_service import (
    progress_service, ProgressStage
)
from backend.core.error_middleware import handle_errors, ErrorCategory

class VideoProcessingService:

    @handle_errors(ErrorCategory.PROCESSING)
    async def process_video(self, project_id: str, video_path: str):
        try:
            # Mulai pelacakan progres
            progress_service.start_progress(
                project_id=project_id,
                initial_message="Mulai memproses video"
            )

            # Tahap unduh
            progress_service.update_progress(
                project_id=project_id,
                stage=ProgressStage.INGEST,
                message="Unduh file video",
                sub_progress=100.0
            )

            # Tahap pembuatan subtitle
            progress_service.update_progress(
                project_id=project_id,
                stage=ProgressStage.SUBTITLE,
                message="Buat subtitle",
                sub_progress=0.0
            )

            # Simulasikan proses pembuatan subtitle
            for i in range(10):
                await asyncio.sleep(1)  # Simulasikan waktu pemrosesan
                progress_service.update_progress(
                    project_id=project_id,
                    stage=ProgressStage.SUBTITLE,
                    message=f"Progres pembuatan subtitle: {i*10}%",
                    sub_progress=i * 10.0
                )

            # Tahap analisis
            progress_service.update_progress(
                project_id=project_id,
                stage=ProgressStage.ANALYZE,
                message="Analisis konten video",
                sub_progress=0.0
            )

            # Lanjutkan tahap lainnya...

            # Selesaikan pemrosesan
            progress_service.complete_progress(
                project_id=project_id,
                message="Pemrosesan video selesai"
            )

        except Exception as e:
            # Tandai gagal
            progress_service.fail_progress(
                project_id=project_id,
                error_message=str(e)
            )
            raise
```

### 3. Penggunaan dalam API

```python
from fastapi import APIRouter, HTTPException
from backend.services.enhanced_progress_service import get_progress

router = APIRouter()

@router.get("/projects/{project_id}/progress")
async def get_project_progress(project_id: str):
    """Dapatkan progres proyek"""
    try:
        progress_info = get_progress(project_id)
        if not progress_info:
            raise HTTPException(status_code=404, detail="Progres proyek tidak ada")

        return {
            "project_id": project_id,
            "progress": progress_info.to_dict()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
```

### 4. Tambahkan Callback Progres

```python
from backend.services.enhanced_progress_service import progress_service

def progress_callback(progress_info):
    """Fungsi callback progres"""
    print(f"Progres proyek {progress_info.project_id} diperbarui: {progress_info.progress}%")

    # Logika lain dapat ditambahkan di sini, seperti:
    # - Kirim notifikasi
    # - Perbarui status frontend
    # - Catat log
    # - Aktifkan layanan lain

# Daftarkan callback
progress_service.add_progress_callback(progress_callback)
```

## 📊 Struktur Informasi Progres

```python
@dataclass
class ProgressInfo:
    project_id: str                    # ID Proyek
    task_id: Optional[str]             # ID Tugas
    stage: ProgressStage               # Tahap saat ini
    status: ProgressStatus             # Status
    progress: int                      # Progres total (0-100)
    message: str                       # Pesan saat ini
    error_message: Optional[str]       # Pesan kesalahan
    start_time: Optional[datetime]     # Waktu mulai
    end_time: Optional[datetime]       # Waktu selesai
    estimated_remaining: Optional[int] # Estimasi waktu tersisa (detik)
    metadata: Optional[Dict[str, Any]] # Metadata
```

### Aturan Perhitungan Progres

- **Tahap INGEST**: 0-10%
- **Tahap SUBTITLE**: 10-25%
- **Tahap ANALYZE**: 25-45%
- **Tahap HIGHLIGHT**: 45-70%
- **Tahap EXPORT**: 70-90%
- **Tahap DONE**: 100%

Di dalam setiap tahap, progres dapat dibagi lebih rinci melalui parameter `sub_progress` (0-100).

## 🔧 Konfigurasi dan Optimasi

### 1. Konfigurasi Redis

```python
# Konfigurasikan di backend/core/unified_config.py
redis:
  url: "redis://localhost:6379/0"
  max_connections: 10
  socket_timeout: 5
```

### 2. Konfigurasi Pembersihan

```python
# Bersihkan informasi progres lama secara berkala
progress_service.cleanup_old_progress(max_age_hours=24)
```

### 3. Penanganan Kesalahan

```python
from backend.utils.error_handler import AutoClipsException, ErrorCategory

try:
    progress_service.update_progress(project_id, stage, message)
except AutoClipsException as e:
    if e.category == ErrorCategory.SYSTEM:
        # Kesalahan sistem, catat log tetapi jangan hentikan pemrosesan
        logger.error(f"Pembaruan progres gagal: {e}")
    else:
        # Kesalahan lain, lempar ulang
        raise
```

## 📝 Praktik Terbaik

### 1. Penulisan Pesan Progres

```python
# ✅ Pesan progres yang baik
progress_service.update_progress(
    project_id=project_id,
    stage=ProgressStage.SUBTITLE,
    message="Sedang membuat subtitle, diperkirakan masih butuh 2 menit",
    sub_progress=60.0
)

# ❌ Pesan progres yang buruk
progress_service.update_progress(
    project_id=project_id,
    stage=ProgressStage.SUBTITLE,
    message="Memproses...",
    sub_progress=60.0
)
```

### 2. Penanganan Kesalahan

```python
# ✅ Penanganan kesalahan yang lengkap
try:
    # Logika pemrosesan
    result = await process_video(video_path)
    progress_service.complete_progress(project_id, "Pemrosesan selesai")
except Exception as e:
    # Catat informasi kesalahan detail
    error_message = f"Pemrosesan gagal: {str(e)}"
    progress_service.fail_progress(project_id, error_message)
    raise
```

### 3. Penggunaan Metadata

```python
# ✅ Gunakan metadata untuk menyampaikan informasi tambahan
progress_service.update_progress(
    project_id=project_id,
    stage=ProgressStage.ANALYZE,
    message="Analisis konten video",
    metadata={
        "video_duration": 1200,  # Durasi video (detik)
        "analysis_method": "ai",  # Metode analisis
        "estimated_clips": 5      # Estimasi jumlah klip
    }
)
```

### 4. Optimasi Performa

```python
# ✅ Perbarui progres secara batch
for i, item in enumerate(items):
    if i % 10 == 0:  # Perbarui progres setiap 10 item
        progress_service.update_progress(
            project_id=project_id,
            stage=ProgressStage.PROCESSING,
            message=f"Progres pemrosesan: {i}/{len(items)}",
            sub_progress=i / len(items) * 100
        )
```

## 🧪 Uji Sistem Progres

### 1. Unit Test

```python
import pytest
from backend.services.enhanced_progress_service import (
    start_progress, update_progress, complete_progress,
    ProgressStage, ProgressStatus
)

def test_progress_tracking():
    project_id = "test_project"

    # Mulai progres
    progress = start_progress(project_id, initial_message="Mulai pengujian")
    assert progress.project_id == project_id
    assert progress.status == ProgressStatus.RUNNING
    assert progress.progress == 0

    # Perbarui progres
    progress = update_progress(
        project_id=project_id,
        stage=ProgressStage.SUBTITLE,
        message="Uji pembuatan subtitle",
        sub_progress=50.0
    )
    assert progress.stage == ProgressStage.SUBTITLE
    assert progress.progress > 0

    # Selesaikan progres
    progress = complete_progress(project_id, "Pengujian selesai")
    assert progress.status == ProgressStatus.COMPLETED
    assert progress.progress == 100
```

### 2. Integration Test

```python
async def test_progress_integration():
    project_id = "integration_test"

    # Simulasikan alur pemrosesan lengkap
    start_progress(project_id, "Mulai integration test")

    for stage in [ProgressStage.INGEST, ProgressStage.SUBTITLE,
                  ProgressStage.ANALYZE, ProgressStage.HIGHLIGHT,
                  ProgressStage.EXPORT]:
        update_progress(project_id, stage, f"Uji tahap {stage.value}")
        await asyncio.sleep(0.1)  # Simulasikan waktu pemrosesan

    complete_progress(project_id, "Integration test selesai")

    # Verifikasi status akhir
    final_progress = get_progress(project_id)
    assert final_progress.status == ProgressStatus.COMPLETED
    assert final_progress.progress == 100
```

## 🔍 Pemantauan dan Pemecahan Masalah

### 1. Pemantauan Progres

```python
# Dapatkan semua progres aktif
active_progress = progress_service.get_all_active_progress()
for progress in active_progress:
    print(f"Proyek {progress.project_id}: {progress.progress}% - {progress.message}")
```

### 2. Informasi Pemecahan Masalah

```python
# Dapatkan informasi progres detail
progress_info = get_progress(project_id)
if progress_info:
    print(f"ID Proyek: {progress_info.project_id}")
    print(f"Tahap saat ini: {progress_info.stage.value}")
    print(f"Progres total: {progress_info.progress}%")
    print(f"Status: {progress_info.status.value}")
    print(f"Pesan: {progress_info.message}")
    print(f"Waktu mulai: {progress_info.start_time}")
    print(f"Estimasi tersisa: {progress_info.estimated_remaining} detik")
    if progress_info.metadata:
        print(f"Metadata: {progress_info.metadata}")
```

### 3. Pencatatan Log

```python
import logging

# Konfigurasikan log progres
progress_logger = logging.getLogger('progress')
progress_logger.setLevel(logging.INFO)

def progress_log_callback(progress_info):
    progress_logger.info(
        f"Progres proyek {progress_info.project_id} diperbarui: "
        f"{progress_info.progress}% - {progress_info.message}"
    )

progress_service.add_progress_callback(progress_log_callback)
```

## 🚨 Masalah Umum

### 1. Kegagalan Koneksi Redis

```python
# Sistem akan turun ke cache memori secara otomatis
# Periksa konfigurasi dan koneksi Redis
if not progress_service.redis_client:
    logger.warning("Redis tidak tersedia, gunakan cache memori")
```

### 2. Kehilangan Informasi Progres

```python
# Pembersihan berkala dapat menyebabkan kehilangan informasi progres
# Disarankan mengatur waktu pembersihan yang wajar
progress_service.cleanup_old_progress(max_age_hours=48)  # 48 jam
```

### 3. Frekuensi Pembaruan Progres Terlalu Tinggi

```python
# Sistem memiliki mekanisme throttle bawaan, menghindari pembaruan terlalu sering
# Disarankan mengontrol frekuensi pembaruan dalam loop
for i, item in enumerate(items):
    if i % 10 == 0:  # Perbarui setiap 10 kali
        update_progress(project_id, stage, message, i/len(items)*100)
```

## 📚 Dokumen Terkait

- [Panduan Penanganan Kesalahan](./ERROR_HANDLING_GUIDE.md)
- [Panduan Manajemen Konfigurasi](./CONFIGURATION_GUIDE.md)
- [Dokumentasi API](./API_DOCUMENTATION.md)
