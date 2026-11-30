# 🎬 Alat Pemotongan Otomatis AI - Rencana Perbaikan Arsitektur Teknis

## 📋 Analisis Kondisi Proyek Saat Ini

### Cakupan Arsitektur Saat Ini
1. **Arsitektur frontend ganda**: prototipe Streamlit + antarmuka produksi React
2. **Layanan backend multi**: layanan utama FastAPI + beberapa file API
3. **Pipeline 6 langkah**: alur lengkap dari ekstraksi outline hingga pemotongan video
4. **Dukungan multi-proyek**: direktori data dan manajemen konfigurasi yang independen

### Masalah Kunci yang Ada

#### 1. **Redundansi dan Kekacauan Arsitektur**
- Ada beberapa file layanan API yang duplikat (`backend_server.py`, `src/api.py`, `simple_api.py`)
- Frontend ganda Streamlit dan React menjadi beban pemeliharaan
- Kurangnya entri layanan terpadu dan manajemen rute

#### 2. **Utang Teknis yang Serius**
- Manajemen dependensi tersebar (`requirements.txt`, `backend_requirements.txt`)
- Kurangnya mekanisme penanganan kesalahan dan pemantauan yang lengkap
- Struktur file tidak cukup jelas, tingkat kopleling antar-modul tinggi

#### 3. **Masalah Performa dan Skalabilitas**
- Kurangnya mekanisme cache dan dukungan database
- Metode penyimpanan file sederhana, tidak mendukung pengolahan file besar
- Kemampuan penanganan konkuren terbatas

#### 4. **Masalah Pengalaman Pengguna**
- Kurangnya umpan balik progres dan mekanisme pemulihan kesalahan
- Manajemen konfigurasi tidak cukup ramah
- Kurangnya log dan pemantauan yang lengkap

## 🚀 Rencana Evolusi Teknis Bertahap

### Tahap Pertama: Pembersihan Arsitektur dan Refaktorasi Dasar (2-3 minggu)

#### Tujuan
Membersihkan kode redundan, membangun arsitektur teknis yang jelas, sebagai dasar untuk evolusi selanjutnya.

#### Tugas Spesifik

**1. Refaktorasi Arsitektur Backend**
```
backend/
├── app/
│   ├── __init__.py
│   ├── main.py              # Entri aplikasi FastAPI
│   ├── config.py            # Manajemen konfigurasi terpadu
│   ├── dependencies.py      # Injeksi dependensi
│   └── middleware.py        # Middleware
├── api/
│   ├── __init__.py
│   ├── v1/
│   │   ├── __init__.py
│   │   ├── projects.py      # API terkait proyek
│   │   ├── processing.py    # API terkait pengolahan
│   │   ├── files.py         # API unggah file
│   │   └── settings.py      # API terkait pengaturan
│   └── deps.py              # Dependensi API
├── core/
│   ├── __init__.py
│   ├── config.py            # Konfigurasi inti
│   ├── security.py          # Terkait keamanan
│   └── exceptions.py        # Penanganan exception
├── models/
│   ├── __init__.py
│   ├── project.py           # Model proyek
│   ├── clip.py              # Model klip
│   └── collection.py        # Model koleksi
├── services/
│   ├── __init__.py
│   ├── project_service.py   # Layanan proyek
│   ├── processing_service.py # Layanan pengolahan
│   ├── file_service.py      # Layanan file
│   └── llm_service.py       # Layanan LLM
├── pipeline/
│   ├── __init__.py
│   ├── base.py              # Kelas dasar pipeline
│   ├── steps/               # Langkah pengolahan
│   └── orchestrator.py      # Orkestrasi pipeline
└── utils/
    ├── __init__.py
    ├── file_utils.py        # Utilitas file
    ├── video_utils.py       # Utilitas video
    └── text_utils.py        # Utilitas teks
```

**2. Optimasi Arsitektur Frontend**
```
frontend/
├── src/
│   ├── components/
│   │   ├── common/          # Komponen umum
│   │   ├── forms/           # Komponen formulir
│   │   ├── layout/          # Komponen tata letak
│   │   └── features/        # Komponen fitur
│   ├── hooks/
│   │   ├── useApi.ts        # Hook pemanggilan API
│   │   ├── useProject.ts    # Hook manajemen proyek
│   │   └── useProcessing.ts # Hook status pengolahan
│   ├── services/
│   │   ├── api.ts           # Klien API
│   │   ├── project.ts       # Layanan proyek
│   │   └── processing.ts    # Layanan pengolahan
│   ├── store/
│   │   ├── index.ts         # Entri manajemen state
│   │   ├── project.ts       # State proyek
│   │   └── settings.ts      # State pengaturan
│   ├── types/
│   │   ├── api.ts           # Definisi tipe API
│   │   ├── project.ts       # Tipe proyek
│   │   └── common.ts        # Tipe umum
│   └── utils/
│       ├── constants.ts     # Definisi konstanta
│       ├── helpers.ts       # Fungsi utilitas
│       └── validation.ts    # Fungsi validasi
```

**3. Penyatuan Manajemen Dependensi**
```toml
# pyproject.toml - Penyatuan manajemen dependensi Python
[tool.poetry]
name = "auto-clip"
version = "1.0.0"
description = "Alat Pemotongan Otomatis AI"

[tool.poetry.dependencies]
python = "^3.9"
fastapi = "^0.104.1"
uvicorn = {extras = ["standard"], version = "^0.24.0"}
pydantic = "^2.11.7"
dashscope = "^1.23.5"
pydub = "^0.25.1"
pysrt = "^1.1.2"
aiofiles = "^23.2.1"
python-multipart = "^0.0.6"
cryptography = "^42.0.5"
redis = "^5.0.1"
celery = "^5.3.4"

[tool.poetry.dev-dependencies]
pytest = "^8.0.0"
pytest-asyncio = "^0.21.1"
black = "^23.12.1"
isort = "^5.13.2"
mypy = "^1.8.0"
```

### Tahap Kedua: Peningkatan Fitur Inti (3-4 minggu)

#### Tujuan
Meningkatkan kemampuan pengolahan inti, memperbaiki pengalaman pengguna dan stabilitas sistem.

#### Tugas Spesifik

**1. Integrasi Database**
```python
# Menggunakan SQLAlchemy + PostgreSQL
from sqlalchemy import create_engine, Column, String, DateTime, JSON
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

Base = declarative_base()

class Project(Base):
    __tablename__ = "projects"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    status = Column(String, default="created")
    video_category = Column(String, default="default")
    metadata = Column(JSON)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
```

**2. Sistem Cache**
```python
# Integrasi cache Redis
import redis
from functools import wraps

redis_client = redis.Redis(host='localhost', port=6379, db=0)

def cache_result(expire_time=3600):
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            cache_key = f"{func.__name__}:{hash(str(args) + str(kwargs))}"
            cached_result = redis_client.get(cache_key)

            if cached_result:
                return json.loads(cached_result)

            result = await func(*args, **kwargs)
            redis_client.setex(cache_key, expire_time, json.dumps(result))
            return result
        return wrapper
    return decorator
```

**3. Antrean Tugas Asinkron**
```python
# Antrean tugas Celery
from celery import Celery
from celery.utils.log import get_task_logger

celery_app = Celery('auto_clips', broker='redis://localhost:6379/1')

@celery_app.task(bind=True)
def process_video_pipeline(self, project_id: str, start_step: int = 1):
    """Pengolahan pipeline video asinkron"""
    try:
        processor = AutoClipsProcessor(project_id)

        # Perbarui status tugas
        self.update_state(
            state='PROGRESS',
            meta={'current_step': start_step, 'total_steps': 6}
        )

        if start_step == 1:
            result = processor.run_full_pipeline()
        else:
            result = processor.run_from_step(start_step)

        return {'status': 'SUCCESS', 'result': result}
    except Exception as e:
        return {'status': 'FAILURE', 'error': str(e)}
```

**4. Optimasi Penyimpanan File**
```python
# Mendukung beberapa backend penyimpanan
from abc import ABC, abstractmethod
import boto3
from pathlib import Path

class StorageBackend(ABC):
    @abstractmethod
    async def upload_file(self, file_path: Path, destination: str) -> str:
        pass

    @abstractmethod
    async def download_file(self, source: str, destination: Path) -> None:
        pass

class LocalStorageBackend(StorageBackend):
    async def upload_file(self, file_path: Path, destination: str) -> str:
        # Logika penyimpanan file lokal
        pass

class S3StorageBackend(StorageBackend):
    def __init__(self, bucket_name: str):
        self.s3_client = boto3.client('s3')
        self.bucket_name = bucket_name

    async def upload_file(self, file_path: Path, destination: str) -> str:
        # Logika unggah S3
        pass
```

### Tahap Ketiga: Optimasi Performa dan Pemantauan (2-3 minggu)

#### Tujuan
Meningkatkan performa sistem, membangun sistem pemantauan dan log yang lengkap.

#### Tugas Spesifik

**1. Pemantauan Performa**
```python
# Pemantauan Prometheus + Grafana
from prometheus_client import Counter, Histogram, Gauge
import time

# Definisikan metrik pemantauan
REQUEST_COUNT = Counter('http_requests_total', 'Total HTTP requests', ['method', 'endpoint'])
REQUEST_DURATION = Histogram('http_request_duration_seconds', 'HTTP request duration')
ACTIVE_PROCESSING = Gauge('active_processing_tasks', 'Number of active processing tasks')

# Middleware pemantauan
@app.middleware("http")
async def monitor_requests(request: Request, call_next):
    start_time = time.time()

    response = await call_next(request)

    duration = time.time() - start_time
    REQUEST_COUNT.labels(method=request.method, endpoint=request.url.path).inc()
    REQUEST_DURATION.observe(duration)

    return response
```

**2. Sistem Log**
```python
# Log terstruktur
import structlog
from structlog.stdlib import LoggerFactory

structlog.configure(
    processors=[
        structlog.stdlib.filter_by_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        structlog.processors.JSONRenderer()
    ],
    context_class=dict,
    logger_factory=LoggerFactory(),
    wrapper_class=structlog.stdlib.BoundLogger,
    cache_logger_on_first_use=True,
)

logger = structlog.get_logger()
```

**3. Peningkatan Penanganan Kesalahan**
```python
# Penanganan kesalahan global
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(
        "Unhandled exception",
        exc_info=exc,
        path=request.url.path,
        method=request.method
    )

    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "message": "An unexpected error occurred",
            "request_id": request.headers.get("X-Request-ID", "unknown")
        }
    )
```

### Tahap Keempat: Optimasi Pengalaman Pengguna (2-3 minggu)

#### Tujuan
Menyempurnakan antarmuka dan pengalaman interaksi pengguna, menyediakan alur operasi yang lebih intuitif.

#### Tugas Spesifik

**1. Umpan Balik Progres Real-time**
```typescript
// Komunikasi real-time WebSocket
import { io, Socket } from 'socket.io-client';

class ProcessingSocket {
  private socket: Socket;

  constructor(projectId: string) {
    this.socket = io('ws://localhost:8000', {
      query: { project_id: projectId }
    });

    this.socket.on('processing_progress', (data) => {
      this.updateProgress(data);
    });

    this.socket.on('processing_complete', (data) => {
      this.handleComplete(data);
    });
  }

  private updateProgress(data: ProcessingProgress) {
    // Perbarui UI progres
  }
}
```

**2. Optimasi Unggah Seret**
```typescript
// Komponen unggah file yang ditingkatkan
import { useDropzone } from 'react-dropzone';

const FileUploadZone = () => {
  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    accept: {
      'video/*': ['.mp4', '.avi', '.mov', '.mkv'],
      'text/plain': ['.srt']
    },
    multiple: true,
    onDrop: handleFileDrop
  });

  return (
    <div {...getRootProps()} className={isDragActive ? 'drag-active' : ''}>
      <input {...getInputProps()} />
      {isDragActive ? (
        <p>Seret file ke sini...</p>
      ) : (
        <p>Klik atau seret file ke sini untuk mengunggah</p>
      )}
    </div>
  );
};
```

**3. Asisten Konfigurasi Cerdas**
```typescript
// Komponen wizard konfigurasi
const ConfigurationWizard = () => {
  const [currentStep, setCurrentStep] = useState(1);
  const [config, setConfig] = useState({});

  const steps = [
    {
      title: 'Konfigurasi API',
      component: <ApiConfigStep config={config} onChange={setConfig} />
    },
    {
      title: 'Parameter Pengolahan',
      component: <ProcessingConfigStep config={config} onChange={setConfig} />
    },
    {
      title: 'Pengaturan Penyimpanan',
      component: <StorageConfigStep config={config} onChange={setConfig} />
    }
  ];

  return (
    <div className="config-wizard">
      <Steps current={currentStep} items={steps} />
      {steps[currentStep - 1].component}
    </div>
  );
};
```

## 🛠️ Pilihan Stack Teknologi Kunci

### Stack Teknologi Backend

**Framework Inti**
- **FastAPI**: framework web asinkron berperforma tinggi, generasi dokumentasi API otomatis
- **SQLAlchemy**: framework ORM, mendukung berbagai database
- **Pydantic**: validasi dan serialisasi data
- **Celery**: antrean tugas terdistribusi

**Penyimpanan Data**
- **PostgreSQL**: database utama, mendukung field JSON dan kueri kompleks
- **Redis**: cache dan penyimpanan sesi
- **MinIO/S3**: penyimpanan objek, mendukung file besar

**Pemantauan dan Log**
- **Prometheus**: pengumpulan metrik
- **Grafana**: panel pemantauan
- **ELK Stack**: analisis log

### Stack Teknologi Frontend

**Framework Inti**
- **React 18**: framework antarmuka pengguna
- **TypeScript**: keamanan tipe
- **Vite**: alat build

**Manajemen State**
- **Zustand**: manajemen state ringan
- **React Query**: manajemen state server

**Komponen UI**
- **Ant Design**: pustaka komponen UI kelas perusahaan
- **Tailwind CSS**: framework CSS atomik

**Komunikasi Real-time**
- **Socket.IO**: komunikasi WebSocket
- **Server-Sent Events**: aliran data real-time satu arah

### Peralatan dan Operasi

**Containerisasi**
- **Docker**: containerisasi aplikasi
- **Docker Compose**: orkestrasi multi-layanan

**CI/CD**
- **GitHub Actions**: deployment otomatis
- **ArgoCD**: deployment GitOps

**Pemantauan**
- **Prometheus**: pemantauan metrik
- **Grafana**: panel visualisasi
- **Jaeger**: penelusuran terdistribusi

## 📅 Garis Waktu Implementasi

```
Minggu 1-2: Pembersihan Arsitektur
├── Refaktorasi kode backend
├── Optimasi kode frontend
└── Penyatuan manajemen dependensi

Minggu 3-5: Peningkatan Fitur Inti
├── Integrasi database
├── Sistem cache
├── Antrean tugas asinkron
└── Optimasi penyimpanan file

Minggu 6-7: Optimasi Performa dan Pemantauan
├── Pemantauan performa
├── Sistem log
└── Peningkatan penanganan kesalahan

Minggu 8-9: Optimasi Pengalaman Pengguna
├── Umpan balik progres real-time
├── Optimasi unggah seret
└── Asisten konfigurasi cerdas

Minggu 10: Pengujian dan Deployment
├── Pengujian integrasi
├── Pengujian performa
└── Deployment produksi
```

## 🎯 Manfaat yang Diharapkan

### Manfaat Teknis
1. **Arsitektur Jelas**: desain modular, mudah dipelihara dan dikembangkan
2. **Peningkatan Performa**: cache dan pengolahan asinkron meningkatkan kecepatan respons
3. **Peningkatan Stabilitas**: mekanisme penanganan kesalahan dan pemantauan yang lengkap
4. **Skalabilitas**: mendukung scale horizontal dan arsitektur microservice

### Manfaat Pengalaman Pengguna
1. **Sederhana dalam Operasi**: antarmuka intuitif dan konfigurasi cerdas
2. **Umpan Balik Real-time**: pembaruan progres pengolahan secara real-time
3. **Pemulihan Kesalahan**: penanganan dan mekanisme pemulihan kesalahan cerdas
4. **Kesadaran Performa**: respons cepat dan interaksi lancar

## 📋 Penilaian Risiko dan Penanganan

### Risiko Teknis
1. **Risiko Migrasi**: fitur yang ada mungkin terdampak selama proses refaktorasi
   - **Penanganan**: menerapkan refaktorasi bertahap, menjaga kompatibilitas mundur

2. **Risiko Performa**: arsitektur baru mungkin memperkenalkan bottleneck performa
   - **Penanganan**: membangun benchmark performa, pemantauan dan optimasi berkelanjutan

3. **Risiko Dependensi**: dependensi baru mungkin membawa masalah kompatibilitas
   - **Penanganan**: pengujian yang memadai, menyusun rencana rollback

### Risiko Proyek
1. **Risiko Waktu**: siklus pengembangan mungkin melampaui ekspektasi
   - **Penanganan**: mengatur checkpoint tonggak pencapaian, menyesuaikan rencana tepat waktu

2. **Risiko Sumber Daya**: sumber daya pengembangan mungkin tidak cukup
   - **Penanganan**: memprioritaskan implementasi fitur inti, penyampaian bertahap

## 🔄 Rencana Peningkatan Berkelanjutan

### Peningkatan Jangka Pendek (1-3 bulan)
- Pengumpulan dan analisis umpan balik pengguna
- Optimasi performa dan perbaikan bug
- Penyempurnaan fitur dan peningkatan pengalaman pengguna

### Peningkatan Jangka Menengah (3-6 bulan)
- Pengembangan dan integrasi fitur baru
- Optimasi arsitektur lebih lanjut
- Peningkatan skalabilitas dan stabilitas

### Perencanaan Jangka Panjang (6-12 bulan)
- Migrasi ke arsitektur microservice
- Peningkatan kemampuan AI
- Pengembangan fitur komersialisasi

---

*Dokumen ini akan menjadi file panduan utama evolusi teknis proyek, dan perlu diperbarui serta disesuaikan secara berkala berdasarkan kemajuan pengembangan aktual dan umpan balik pengguna.*
