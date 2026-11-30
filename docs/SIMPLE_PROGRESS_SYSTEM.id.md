# Panduan Implementasi Sistem Progres Sederhana

## Ringkasan

Ini adalah sistem sinkronisasi progres sederhana berbasis filosofi "buat sederhana, buat stabil", memakai tahap tetap + bobot tetap untuk mendorong progres, tidak lagi bergantung pada mekanisme langganan yang rumit.

## Fitur Inti

- **Tahap tetap**: 6 tahap predefined, tiap tahap punya bobot tetap
- **Polling sederhana**: frontend polling lewat API HTTP untuk memperoleh progres, tanpa perlu WebSocket
- **Penyimpanan Redis**: backend memakai Redis untuk menyimpan snapshot progres, mendukung persistensi
- **Kejadian minimal**: setiap tahap beralih mengirim satu kali kejadian, maksimal 6 kali

## Arsitektur Sistem

### Komponen Backend

1. **`backend/services/simple_progress.py`** - layanan progres inti
   - Definisi tahap dan perhitungan bobot
   - Penyimpanan Redis dan penerbitan kejadian
   - Manajemen snapshot progres

2. **`backend/api/v1/simple_progress.py`** - antarmuka API
   - `/api/v1/simple-progress/snapshot` - ambil snapshot progres secara batch
   - `/api/v1/simple-progress/snapshot/{project_id}` - progres proyek tunggal
   - `/api/v1/simple-progress/stages` - ambil konfigurasi tahap

3. **`backend/services/simple_pipeline_adapter.py`** - adapter pipeline
   - Mengintegrasikan pelaporan progres ke pipeline yang sudah ada
   - Otomatis mengirim kejadian perpindahan tahap

### Komponen Frontend

1. **`frontend/src/stores/useSimpleProgressStore.ts`** - manajemen state
   - Manajemen state Zustand
   - Kontrol polling
   - Cache data progres

2. **`frontend/src/components/SimpleProgressBar.tsx`** - komponen bar progres
   - Tampilan progres proyek tunggal
   - Tampilan progres proyek batch
   - Integrasi polling otomatis

3. **`frontend/src/components/SimpleProjectCard.tsx`** - kartu proyek
   - Integrasi tampilan progres
   - Manajemen state
   - Tombol operasi

## Definisi Tahap

```python
STAGES = [
    ("INGEST", 10),        # Unduhan/ready
    ("SUBTITLE", 15),      # Subtitle/penyelarasan
    ("ANALYZE", 20),       # Analisis semantik/outline
    ("HIGHLIGHT", 25),     # Penempatan fragmen/penilaian
    ("EXPORT", 20),        # Ekspor/pengemasan
    ("DONE", 10),          # Validasi/arsip
]
```

## Perhitungan Progres

```python
def compute_percent(stage: str, subpercent: Optional[float] = None) -> int:
    # Akumulasi bobot tahap sebelumnya
    done = 0
    for s in ORDER:
        if s == stage:
            break
        done += WEIGHTS[s]

    # Tahap saat ini
    cur = WEIGHTS.get(stage, 0)

    if subpercent is None:
        return min(100, done + cur) if stage == "DONE" else min(99, done)
    else:
        return min(99, done + int(cur * subpercent / 100))
```

## Format Kejadian

```json
{
  "project_id": "46ab50a6-....",
  "stage": "HIGHLIGHT",
  "percent": 70,
  "message": "Penempatan fragmen selesai, total 12 segmen kandidat",
  "ts": 1640995200
}
```

## Cara Memakai

### Integrasi Backend

1. **Kirim kejadian progres di dalam pipeline**:
```python
from backend.services.simple_progress import emit_progress

# Perpindahan tahap
emit_progress(project_id, "ANALYZE", "Mulai analisis konten")

# Dengan progres sub
emit_progress(project_id, "ANALYZE", "Sedang menganalisis (50%)", subpercent=50)
```

2. **Gunakan adapter pipeline yang disederhanakan**:
```python
from backend.services.simple_pipeline_adapter import create_simple_pipeline_adapter

adapter = create_simple_pipeline_adapter(project_id, task_id)
result = adapter.process_project_sync(video_path, srt_path)
```

### Integrasi Frontend

1. **Gunakan manajemen state progres**:
```typescript
import { useSimpleProgressStore } from '../stores/useSimpleProgressStore'

const { startPolling, stopPolling, getProgress } = useSimpleProgressStore()

// Mulai polling
startPolling(['project-1', 'project-2'], 2000)

// Ambil progres
const progress = getProgress('project-1')
```

2. **Gunakan komponen bar progres**:
```tsx
import { SimpleProgressBar } from '../components/SimpleProgressBar'

<SimpleProgressBar
  projectId="project-1"
  autoStart={true}
  pollingInterval={2000}
  showDetails={true}
  onProgressUpdate={(progress) => console.log(progress)}
/>
```

3. **Gunakan komponen kartu proyek**:
```tsx
import { SimpleProjectCard } from '../components/SimpleProjectCard'

<SimpleProjectCard
  project={project}
  onStartProcessing={handleStart}
  onViewDetails={handleView}
  onDelete={handleDelete}
  onRetry={handleRetry}
/>
```

## Antarmuka API

### Ambil Snapshot Progres

```bash
# Ambil batch
GET /api/v1/simple-progress/snapshot?project_ids=project-1&project_ids=project-2

# Ambil tunggal
GET /api/v1/simple-progress/snapshot/project-1
```

### Ambil Konfigurasi Tahap

```bash
GET /api/v1/simple-progress/stages
```

## Opsi Konfigurasi

### Interval Polling
- Default: 2000ms (2 detik)
- Rentang disarankan: 1000-5000ms
- Bisa disesuaikan sesuai kondisi jaringan

### Bobot Tahap
- Bobot total: 100
- Bisa menyesuaikan bobot tiap tahap agar cocok dengan waktu pemrosesan aktual
- Distribusi bobot perlu mempertimbangkan durasi aktual tiap tahap

## Penanganan Gangguan

### Kegagalan Koneksi Redis
- Sistem akan mencatat log peringatan
- Pengiriman kejadian progres akan dilewati
- Polling frontend akan mengembalikan data kosong

### Putus Jaringan
- Polling frontend akan otomatis mencoba ulang
- Data progres akan di-cache di state lokal
- Setelah jaringan pulih, sinkronisasi otomatis

### Anomali Tahap
- Mendukung deteksi status gagal
- Otomatis ditandai sebagai status gagal
- Menyediakan mekanisme coba ulang

## Optimasi Kinerja

1. **Polling batch**: satu permintaan mengambil progres beberapa proyek
2. **Cache cerdas**: hindari permintaan berulang untuk data yang sama
3. **Polling bersyarat**: mulai polling hanya saat diperlukan
4. **Pembersihan otomatis**: berkala membersihkan data progres yang kedaluwarsa

## Kemudahan Perluasan

1. **Tahap baru**: cukup memodifikasi konfigurasi STAGES
2. **Penyesuaian bobot**: distribusi ulang bobot tiap tahap
3. **Pesan kustom**: mendukung format pesan spesifik per tahap
4. **Dukungan multi-lingkungan**: mendukung lingkungan berbeda lewat konfigurasi

## Monitoring dan Debug

1. **Pencatatan log**: log kejadian progres terperinci
2. **Pemeriksaan state**: kueri status progres real-time
3. **Pelacakan kesalahan**: pencatatan informasi kesalahan lengkap
4. **Metrik kinerja**: monitoring frekuensi polling dan waktu respons

## Panduan Migrasi

Migrasi dari sistem progres lama yang rumit ke sistem yang disederhanakan:

1. **Migrasi backend**:
   - Ganti callback progres dengan pemanggilan emit_progress
   - Gunakan SimplePipelineAdapter untuk menggantikan adapter lama
   - Hapus penerbitan progres WebSocket yang rumit

2. **Migrasi frontend**:
   - Gunakan useSimpleProgressStore untuk menggantikan manajemen state lama
   - Gunakan SimpleProgressBar untuk menggantikan komponen progres lama
   - Konfigurasikan polling sebagai pengganti langganan WebSocket

3. **Migrasi data**:
   - Bersihkan data progres lama
   - Inisialisasi penyimpanan progres Redis baru
   - Perbarui pemetaan status proyek

## Ringkasan

Sistem progres sederhana ini melalui desain filosofi "buat sederhana, buat stabil" menyediakan:

- ✅ **Keandalan**: berbasis polling HTTP, tidak bergantung WebSocket
- ✅ **Kesederhanaan**: tahap tetap, mudah dipahami dan dipelihara
- ✅ **Kinerja**: meminimalkan permintaan jaringan, cache cerdas
- ✅ **Kemudahan perluasan**: mudah menambah tahap dan fitur baru
- ✅ **Kemudahan debug**: log dan pelacakan state lengkap

Dibandingkan sistem rumit sebelumnya, skema ini lebih stabil dan andal, mudah dipelihara dan dikembangkan.
