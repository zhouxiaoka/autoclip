# Panduan Memulai Layanan Web dari Sumber

Pengguna biasa diutamakan menggunakan klien desktop di [README](README.id.md); dokumen ini untuk pengembangan sumber macOS/Linux. Penyebaran container lihat [DOCKER.id.md](DOCKER.id.md), packaging desktop lihat [BUILD_GUIDE.id.md](BUILD_GUIDE.id.md).

## Siapkan Lingkungan

Gunakan Python 3.11, Node.js 20, Redis, dan FFmpeg yang tersedia. CI menggunakan Python 3.11 / Node.js 20; dependensi frontend hanya dikelola di `frontend/`.

```bash
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
(cd frontend && npm ci)
cp env.example .env
```

Edit `.env` untuk mengonfigurasi model dan Redis, lihat [env.example](env.example) untuk item konfigurasi. macOS dapat menggunakan `brew install redis && brew services start redis`; Linux menggunakan manajer layanan distribusi untuk memulai Redis. Ketika Redis remote tidak tersedia, launcher akan error, tidak akan mengganti dengan Redis lokal atau SQLite.

## Mulai dan Kelola

```bash
./start_autoclip.sh             # Jalankan di foreground, Ctrl+C hentikan layanan startup ini
./quick_start.sh                # Proses startup yang sama, setelah pemeriksaan health masuk ke background
./status_autoclip.sh            # Mengembalikan status non-nol sebagai indikasi layanan hilang atau pemeriksaan gagal
./stop_autoclip.sh              # Hentikan layanan dan sub-proses yang dicatat untuk checkout saat ini
```

Skrip dijalankan dari direktori tempatnya berada, dapat dipanggil dari direktori lain. Mode background juga dapat menggunakan `./start_autoclip.sh --detach`. API default `http://localhost:8000`, web `http://localhost:3000`; gunakan variabel lingkungan `BACKEND_PORT` / `FRONTEND_PORT` untuk menyesuaikan. Launcher tidak akan membunuh proses lain yang menggunakan port; konfirmasi layanan yang bersangkutan lalu tangani konflik port.

Catatan operasi disimpan di `backend.pid` / `frontend.pid` / `celery.pid` dan `.pid.json` yang sesuai, log berada di `logs/`. Verifikasi perintah proses, direktori kerja, dan waktu pembuatan sebelum menghentikan; ketika tidak dapat mengonfirmasi kepemilikan akan error, tidak akan mencari global dan menghentikan Vite/Celery. Redis mungkin dibagikan dengan proyek lain, skrip berhenti tidak akan menutupnya.

Database dibuat oleh fungsi inisialisasi bersama. Apabila diperlukan jalankan `python init_database.py`, tidak akan menghapus data yang ada; jangan gunakan penghapusan database untuk mengatasi kegagalan mulai.

## Pengembangan Manual

Setelah mengaktifkan virtual environment dan mengonfigurasi variabel lingkungan, jalankan di terminal terpisah:

```bash
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
celery -A backend.core.celery_app worker --loglevel=info --concurrency=1 -Q celery,processing,video,notification,upload
(cd frontend && npm run dev -- --port 3000)
```

Proses yang dimulai secara manual tidak memiliki catatan PID skrip, hentikan di masing-masing terminal dengan Ctrl+C. Skrip status memeriksa proses yang tercatat dan ketersediaan API/Web/Redis; worker alive tidak menjamin tugas tertentu sudah selesai, antrian tugas dan progress transkripsi harus memeriksa `logs/celery.log` dan halaman proyek.

Lihat [FAQ](FAQ.id.md) untuk troubleshooting, lihat [Direktori Repositori](REPOSITORY_LAYOUT.id.md) untuk entrance dan penjelasan file historis.
