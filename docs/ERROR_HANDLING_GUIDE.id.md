# Panduan Penanganan Error Terpadu

## 📋 Ikhtisar

Proyek ini telah mengimplementasikan mekanisme penanganan error terpadu, menyediakan format respons error yang konsisten dan fitur penanganan error otomatis.

## 🏗️ Arsitektur Penanganan Error

### Klasifikasi Error

```python
class ErrorCategory(Enum):
    CONFIGURATION = "CONFIGURATION"  # Error konfigurasi
    NETWORK = "NETWORK"              # Error jaringan
    API = "API"                      # Error API
    FILE_IO = "FILE_IO"              # Error I/O file
    PROCESSING = "PROCESSING"        # Error pemrosesan
    VALIDATION = "VALIDATION"        # Error validasi
    SYSTEM = "SYSTEM"                # Error sistem
```

### Tingkat Error

```python
class ErrorLevel(Enum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"
```

## 🚀 Cara Penggunaan

### 1. Melempar Custom Exception

```python
from backend.utils.error_handler import AutoClipsException, ErrorCategory

# Melempar error konfigurasi
raise AutoClipsException(
    message="Kunci API belum dikonfigurasi",
    category=ErrorCategory.CONFIGURATION,
    details={"config_key": "DASHSCOPE_API_KEY"}
)

# Melempar error file
raise AutoClipsException(
    message="File tidak ditemukan",
    category=ErrorCategory.FILE_IO,
    details={"file_path": "/path/to/file.mp4"}
)
```

### 2. Menggunakan Decorator Penanganan Error

```python
from backend.core.error_middleware import handle_errors
from backend.utils.error_handler import ErrorCategory

@handle_errors(ErrorCategory.PROCESSING)
async def process_video(video_path: str):
    # Exception apa pun di dalam fungsi akan otomatis dikonversi ke AutoClipsException
    if not os.path.exists(video_path):
        raise FileNotFoundError("File video tidak ditemukan")

    # Logika pemrosesan...
    return result
```

### 3. Menggunakan Context Manager Error

```python
from backend.core.error_middleware import error_context
from backend.utils.error_handler import ErrorCategory

def upload_file(file_path: str):
    with error_context(ErrorCategory.FILE_IO, {"file_path": file_path}):
        # Exception apa pun yang dilempar di konteks ini akan dikonversi ke AutoClipsException
        with open(file_path, 'r') as f:
            content = f.read()
        return content
```

### 4. Menggunakan di Route API

```python
from fastapi import APIRouter, HTTPException
from backend.utils.error_handler import AutoClipsException, ErrorCategory

router = APIRouter()

@router.get("/projects/{project_id}")
async def get_project(project_id: str):
    try:
        # Logika bisnis
        project = await get_project_from_db(project_id)
        if not project:
            raise AutoClipsException(
                message=f"Proyek tidak ditemukan: {project_id}",
                category=ErrorCategory.VALIDATION,
                details={"project_id": project_id}
            )
        return project
    except AutoClipsException:
        # Lempar ulang, biarkan handler exception global menangani
        raise
    except Exception as e:
        # Exception lain akan dikonversi ke AutoClipsException
        raise AutoClipsException(
            message="Gagal mengambil proyek",
            category=ErrorCategory.SYSTEM,
            original_exception=e
        )
```

## 📊 Format Respons Error

Semua respons error mengikuti format terpadu:

```json
{
  "error": {
    "code": "AUTOCLIPS_VALIDATION",
    "message": "Proyek tidak ditemukan: abc123",
    "details": {
      "project_id": "abc123"
    },
    "request_id": "req_123456",
    "timestamp": 1640995200.0
  }
}
```

### Penjelasan Field

- `code`: Kode error, format `AUTOCLIPS_{CATEGORY}` atau `HTTP_{STATUS_CODE}`
- `message`: Pesan error, deskripsi ramah pengguna
- `details`: Detail error, mencakup informasi debug
- `request_id`: ID permintaan, untuk pelacakan
- `timestamp`: Timestamp ketika error terjadi

## 🔧 Pemetaan Status HTTP

| Klasifikasi Error | Status HTTP | Keterangan |
|---------|-----------|------|
| CONFIGURATION | 500 | Error konfigurasi |
| NETWORK | 503 | Error jaringan |
| API | 502 | Error API |
| FILE_IO | 500 | Error I/O file |
| PROCESSING | 500 | Error pemrosesan |
| VALIDATION | 400 | Error validasi |
| SYSTEM | 500 | Error sistem |

## 📝 Praktik Terbaik

### 1. Menulis Pesan Error

```python
# ✅ Pesan error yang baik
raise AutoClipsException(
    message="Format file video tidak didukung, gunakan format MP4",
    category=ErrorCategory.VALIDATION,
    details={"supported_formats": ["mp4", "avi", "mov"]}
)

# ❌ Pesan error yang buruk
raise AutoClipsException(
    message="Error: Invalid file",
    category=ErrorCategory.VALIDATION
)
```

### 2. Menyertakan Detail Error

```python
# ✅ Menyertakan informasi debug yang berguna
raise AutoClipsException(
    message="Gagal memproses video",
    category=ErrorCategory.PROCESSING,
    details={
        "project_id": project_id,
        "step": "video_cutting",
        "error_code": "FFMPEG_ERROR",
        "file_size": file_size
    }
)
```

### 3. Memilih Klasifikasi Error

```python
# ✅ Pilih klasifikasi yang benar sesuai sifat error
if not api_key:
    raise AutoClipsException(
        message="Kunci API belum dikonfigurasi",
        category=ErrorCategory.CONFIGURATION  # Masalah konfigurasi
    )

if response.status_code == 429:
    raise AutoClipsException(
        message="Batas frekuensi panggilan API terlampaui",
        category=ErrorCategory.API  # Masalah API
    )

if not os.path.exists(file_path):
    raise AutoClipsException(
        message="File tidak ditemukan",
        category=ErrorCategory.FILE_IO  # Masalah file
    )
```

### 4. Menjaga Rantai Exception

```python
# ✅ Menjaga informasi exception asli
try:
    result = some_risky_operation()
except Exception as e:
    raise AutoClipsException(
        message="Operasi gagal",
        category=ErrorCategory.SYSTEM,
        original_exception=e  # Menjaga exception asli
    )
```

## 🧪 Menguji Penanganan Error

### 1. Menguji Custom Exception

```python
import pytest
from backend.utils.error_handler import AutoClipsException, ErrorCategory

def test_custom_exception():
    with pytest.raises(AutoClipsException) as exc_info:
        raise AutoClipsException(
            message="Error tes",
            category=ErrorCategory.VALIDATION
        )

    assert exc_info.value.category == ErrorCategory.VALIDATION
    assert exc_info.value.message == "Error tes"
```

### 2. Menguji Respons Error API

```python
from fastapi.testclient import TestClient
from backend.main import app

client = TestClient(app)

def test_api_error_response():
    response = client.get("/api/v1/projects/nonexistent")

    assert response.status_code == 400
    assert "error" in response.json()
    assert response.json()["error"]["code"] == "AUTOCLIPS_VALIDATION"
```

## 🔍 Pemantauan dan Logging Error

### 1. Format Log Error

Semua error akan otomatis dicatat ke log, format sebagai berikut:

```
2024-01-01 12:00:00 - ERROR - Exception tidak ditangani: AutoClipsException: Proyek tidak ditemukan: abc123
request_id: req_123456
path: /api/v1/projects/abc123
method: GET
traceback: [stack trace lengkap]
```

### 2. Statistik Error

Dapat menganalisis statistik error melalui alat analisis log:

```bash
# Statistik jenis error
grep "AUTOCLIPS_" backend.log | cut -d' ' -f4 | sort | uniq -c

# Statistik frekuensi error
grep "ERROR" backend.log | wc -l
```

## 🚨 Skenario Penanganan Error Umum

### 1. Error Operasi File

```python
@handle_errors(ErrorCategory.FILE_IO)
async def save_file(file_path: str, content: bytes):
    try:
        with open(file_path, 'wb') as f:
            f.write(content)
    except PermissionError:
        raise AutoClipsException(
            message="Tidak ada izin penulisan file",
            category=ErrorCategory.FILE_IO,
            details={"file_path": file_path}
        )
    except OSError as e:
        raise AutoClipsException(
            message="Error sistem file",
            category=ErrorCategory.FILE_IO,
            details={"file_path": file_path, "os_error": str(e)}
        )
```

### 2. Error Panggilan API

```python
@handle_errors(ErrorCategory.API)
async def call_external_api(url: str, data: dict):
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=data) as response:
                if response.status == 429:
                    raise AutoClipsException(
                        message="Batas frekuensi panggilan API terlampaui",
                        category=ErrorCategory.API,
                        details={"url": url, "status": 429}
                    )
                return await response.json()
    except aiohttp.ClientError as e:
        raise AutoClipsException(
            message="Permintaan jaringan gagal",
            category=ErrorCategory.NETWORK,
            details={"url": url, "error": str(e)}
        )
```

### 3. Error Pemrosesan Data

```python
@handle_errors(ErrorCategory.PROCESSING)
async def process_video_data(video_path: str):
    try:
        # Logika pemrosesan
        result = await video_processor.process(video_path)
        return result
    except VideoProcessingError as e:
        raise AutoClipsException(
            message="Pemrosesan video gagal",
            category=ErrorCategory.PROCESSING,
            details={
                "video_path": video_path,
                "error_code": e.code,
                "step": e.step
            },
            original_exception=e
        )
```

## 📚 Dokumentasi Terkait

- [Dokumentasi API](./API_DOCUMENTATION.md)
- [Panduan Manajemen Konfigurasi](./CONFIGURATION_GUIDE.md)
- [Panduan Manajemen Log](./LOGGING_GUIDE.md)
