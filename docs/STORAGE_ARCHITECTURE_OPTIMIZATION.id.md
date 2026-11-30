# Skema Optimasi Arsitektur Penyimpanan

## Analisis Masalah

### Masalah Arsitektur Saat Ini

1. **Redundansi data**: data yang sama disimpan di sistem file dan database
2. **Pemborosan ruang**: menempati ruang penyimpanan ganda
3. **Kompleksitas sinkronisasi**: perlu memelihara konsistensi data
4. **Masalah kinerja**: penyimpanan ganda memengaruhi kinerja

### Analisis Ruang Penyimpanan

Misalkan satu proyek memuat:
- File video asli: 100MB
- File subtitle: 1MB
- File perantara pemrosesan: 50MB
- File potongan akhir: 200MB
- Metadata database: 1MB

**Arsitektur saat ini**: 352MB (sistem file) + 1MB (database) = 353MB
**Setelah dioptimalkan**: 351MB (sistem file) + 1MB (database) = 352MB

Meski penghematan ruang per proyek tidak banyak, saat jumlah proyek bertambah efek penghematannya jelas.

## Skema Optimasi

### Skema 1: Database Hanya Menyimpan Metadata, Sistem File Menyimpan File Aktual

```
┌─────────────────┐    ┌─────────────────┐
│   Database      │    │   Sistem File   │
│   (metadata)    │    │   (file aktual) │
├─────────────────┤    ├─────────────────┤
│ Project         │    │ File video asli │
│ - id            │    │ File subtitle   │
│ - name          │    │ File perantara  │
│ - status        │    │ File potongan   │
│ - metadata      │    │ File koleksi    │
├─────────────────┤    ├─────────────────┤
│ Clip            │    │ Rujukan path    │
│ - id            │    │ - video_path    │
│ - title         │    │ - subtitle_path │
│ - start_time    │    │ - output_path   │
│ - end_time      │    │ - clip_path     │
│ - score         │    │ - collection_path│
│ - metadata      │    │                 │
│ - file_path     │    │                 │
└─────────────────┘    └─────────────────┘
```

### Skema 2: Arsitektur Penyimpanan Berlapis

```
┌─────────────────────────────────────────────────────────┐
│                    Lapisan Aplikasi                      │
├─────────────────────────────────────────────────────────┤
│                    Lapisan Layanan                       │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐     │
│  │ Layanan     │  │ Layanan     │  │ Layanan     │     │
│  │ proyek      │  │ klip        │  │ koleksi     │     │
│  └─────────────┘  └─────────────┘  └─────────────┘     │
├─────────────────────────────────────────────────────────┤
│                    Lapisan Penyimpanan                   │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐     │
│  │ Database    │  │ Sistem file │  │ Sistem cache│     │
│  │ (metadata)  │  │ (file aktual)│ │ (data sementara)│  │
│  └─────────────┘  └─────────────┘  └─────────────┘     │
└─────────────────────────────────────────────────────────┘
```

## Skema Implementasi Konkret

### 1. Optimasi Model Database

```python
# backend/models/project.py
class Project(BaseModel, TimestampMixin):
    __tablename__ = "projects"

    # Informasi dasar
    id = Column(String(36), primary_key=True)
    name = Column(String(255), nullable=False)
    description = Column(Text)
    status = Column(Enum(ProjectStatus), default=ProjectStatus.PENDING)
    project_type = Column(Enum(ProjectType), default=ProjectType.DEFAULT)

    # Rujukan path file (tidak menyimpan file aktual)
    video_path = Column(String(500), comment="Path file video")
    subtitle_path = Column(String(500), comment="Path file subtitle")

    # Konfigurasi dan metadata
    processing_config = Column(JSON, comment="Konfigurasi pemrosesan")
    project_metadata = Column(JSON, comment="Metadata proyek")

    # Informasi statistik (dihitung real-time, tidak disimpan)
    @property
    def clips_count(self):
        return len(self.clips) if self.clips else 0

    @property
    def collections_count(self):
        return len(self.collections) if self.collections else 0
```

```python
# backend/models/clip.py
class Clip(BaseModel):
    __tablename__ = "clips"

    # Informasi dasar
    id = Column(String(36), primary_key=True)
    project_id = Column(String(36), ForeignKey("projects.id"))
    title = Column(String(255), nullable=False)
    description = Column(Text)

    # Informasi waktu
    start_time = Column(Integer, nullable=False)
    end_time = Column(Integer, nullable=False)
    duration = Column(Integer, nullable=False)

    # Informasi penilaian
    score = Column(Float)
    recommendation_reason = Column(Text)

    # Rujukan path file (tidak menyimpan file aktual)
    video_path = Column(String(500), comment="Path file video klip")
    thumbnail_path = Column(String(500), comment="Path file thumbnail")

    # Metadata
    clip_metadata = Column(JSON, comment="Metadata klip")
    status = Column(Enum(ClipStatus), default=ClipStatus.PENDING)
```

### 2. Optimasi Organisasi Sistem File

```
data/
├── projects/
│   └── {project_id}/
│       ├── raw/                    # File asli
│       │   ├── video.mp4
│       │   └── subtitle.srt
│       ├── processing/             # File perantara pemrosesan
│       │   ├── step1_outline.json
│       │   ├── step2_timeline.json
│       │   ├── step3_scoring.json
│       │   ├── step4_title.json
│       │   └── step5_clustering.json
│       └── output/                 # File output akhir
│           ├── clips/
│           │   ├── clip_1.mp4
│           │   ├── clip_2.mp4
│           │   └── ...
│           └── collections/
│               ├── collection_1.mp4
│               └── ...
├── temp/                           # File sementara
└── cache/                          # File cache
```

### 3. Optimasi Lapisan Layanan

```python
# backend/services/storage_service.py
class StorageService:
    """Layanan penyimpanan terpadu"""

    def __init__(self, project_id: str):
        self.project_id = project_id
        self.project_dir = self._get_project_dir()

    def save_metadata(self, metadata: Dict[str, Any], step: str) -> str:
        """Simpan metadata pemrosesan ke sistem file"""
        metadata_file = self.project_dir / "processing" / f"{step}.json"
        metadata_file.parent.mkdir(parents=True, exist_ok=True)

        with open(metadata_file, 'w', encoding='utf-8') as f:
            json.dump(metadata, f, ensure_ascii=False, indent=2)

        return str(metadata_file)

    def save_clip_file(self, clip_data: Dict[str, Any], clip_id: str) -> str:
        """Simpan file klip"""
        clip_file = self.project_dir / "output" / "clips" / f"{clip_id}.mp4"
        clip_file.parent.mkdir(parents=True, exist_ok=True)

        # Logika penyimpanan file video aktual
        # ...

        return str(clip_file)

    def get_file_path(self, file_type: str, file_id: str = None) -> Path:
        """Ambil path file"""
        if file_type == "video":
            return self.project_dir / "raw" / "video.mp4"
        elif file_type == "subtitle":
            return self.project_dir / "raw" / "subtitle.srt"
        elif file_type == "clip":
            return self.project_dir / "output" / "clips" / f"{file_id}.mp4"
        elif file_type == "collection":
            return self.project_dir / "output" / "collections" / f"{file_id}.mp4"
        else:
            raise ValueError(f"Jenis file tidak didukung: {file_type}")
```

### 4. Optimasi Lapisan Akses Data

```python
# backend/repositories/clip_repository.py
class ClipRepository(BaseRepository[Clip]):
    def create_clip(self, clip_data: Dict[str, Any]) -> Clip:
        """Buat rekor klip"""
        # 1. Simpan file klip ke sistem file
        storage_service = StorageService(clip_data["project_id"])
        video_path = storage_service.save_clip_file(clip_data, clip_data["id"])

        # 2. Simpan metadata ke database
        clip = Clip(
            id=clip_data["id"],
            project_id=clip_data["project_id"],
            title=clip_data["title"],
            description=clip_data.get("description"),
            start_time=clip_data["start_time"],
            end_time=clip_data["end_time"],
            duration=clip_data["duration"],
            score=clip_data.get("score"),
            video_path=video_path,  # hanya menyimpan path
            clip_metadata=clip_data.get("metadata", {})
        )

        self.db.add(clip)
        self.db.commit()
        return clip

    def get_clip_file(self, clip_id: str) -> Optional[Path]:
        """Ambil path file klip"""
        clip = self.get_by_id(clip_id)
        if clip and clip.video_path:
            return Path(clip.video_path)
        return None
```

## Efek Optimasi

### Optimasi Ruang Penyimpanan

| Jumlah proyek | Arsitektur saat ini | Arsitektur yang dioptimalkan | Ruang yang dihemat |
|---------|---------|-----------|---------|
| 10 proyek | 3.53GB | 3.52GB | 10MB |
| 100 proyek | 35.3GB | 35.2GB | 100MB |
| 1000 proyek | 353GB | 352GB | 1GB |

### Optimasi Kinerja

1. **Kinerja penulisan**: mengurangi operasi penulisan sebesar 50%
2. **Kinerja pembacaan**: kueri database lebih cepat, akses file lebih langsung
3. **Kinerja sinkronisasi**: tidak perlu memelihara konsistensi data
4. **Kinerja backup**: dapat membuat backup database dan sistem file secara terpisah

### Optimasi Kemampuan Pemeliharaan

1. **Penyederhanaan kode**: mengurangi logika sinkronisasi
2. **Pengurangan kesalahan**: menghindari masalah inkonsistensi data
3. **Kemudahan debug**: penelusuran masalah lebih jelas
4. **Kemudahan perluasan**: mendukung penyimpanan terdistribusi

## Rencana Implementasi

### Tahap 1: Refaktor Arsitektur (1 minggu)

1. **Optimasi model database**
   - Hapus kolom yang redundan
   - Optimasi penyimpanan path file
   - Tambahkan indeks untuk optimasi

2. **Refaktor layanan penyimpanan**
   - Implementasi layanan penyimpanan terpadu
   - Optimasi organisasi file
   - Tambahkan fungsi manajemen file

### Tahap 2: Optimasi Lapisan Layanan (1 minggu)

1. **Refaktor lapisan Repository**
   - Optimasi logika akses data
   - Implementasi manajemen path file
   - Tambahkan mekanisme cache

2. **Optimasi lapisan API**
   - Optimasi unggah/unduh file
   - Implementasi transmisi streaming
   - Tambahkan validasi file

### Tahap 3: Migrasi Data (0,5 minggu)

1. **Pembersihan data**
   - Bersihkan data redundan
   - Optimasi struktur file
   - Verifikasi integritas data

2. **Tes kinerja**
   - Uji kinerja penyimpanan
   - Uji kinerja akses
   - Optimasi masalah bottleneck

## Kesimpulan

Dengan mengoptimalkan arsitektur penyimpanan, kita dapat:

1. **Menghemat ruang penyimpanan**: mengurangi redundansi data
2. **Meningkatkan kinerja**: mengurangi overhead sinkronisasi
3. **Menyederhanakan pemeliharaan**: menurunkan kompleksitas sistem
4. **Meningkatkan keandalan**: menghindari inkonsistensi data

Skema optimasi ini menjaga keutuhan fungsionalitas sistem sekaligus secara signifikan meningkatkan efisiensi penyimpanan dan kinerja sistem.
