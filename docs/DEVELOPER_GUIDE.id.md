# Panduan Pengembang

Repositori proyek: [zhouxiaoka/autoclip](https://github.com/zhouxiaoka/autoclip). Lihat [Dokumentasi Repositori](REPOSITORY_LAYOUT.id.md) untuk direktori, entry point pemeliharaan, dan penanganan file lama.

## Lingkungan dan Verifikasi

Mode web sumber menyiapkan Python 3.11, Node.js 20, dan Redis sesuai [STARTUP_GUIDE.id.md](../STARTUP_GUIDE.id.md). Mode desktop menggunakan Tauri dan entry point backend independen, proses pembundelan mengikuti [BUILD_GUIDE.id.md](../BUILD_GUIDE.id.md) dan [scripts/README.md](../scripts/README.md); jangan menggunakan perintah start Redis/Celery mode web.

```bash
git clone https://github.com/zhouxiaoka/autoclip.git
cd autoclip
python3 -m venv venv
source venv/bin/activate
python -m pip install -r requirements.txt
(cd frontend && npm ci)
python -m pytest backend/tests -q
(cd frontend && npm run lint && npm run typecheck && npm test && npm run build)
```

CI lengkap juga memverifikasi orkestrasi Docker produksi dan orkestrasi development. Rilis desktop harus mematuhi [RELEASE_CHECKLIST.md](../RELEASE_CHECKLIST.md), penggabungan sumber dan rilis paket instalasi adalah langkah berbeda.

## Entry Point Utama

- API Web: `backend/main.py`, mulai cara modul `python -m uvicorn backend.main:app`.
- API Desktop: `backend/desktop_main.py`; dikelola lifecycle-nya oleh klien Tauri.
- CLI / MCP: lihat [CLI_AND_MCP.id.md](CLI_AND_MCP.id.md).
- UI: `frontend/src/`; modifikasi visual baca [DESIGN.id.md](../DESIGN.id.md) terlebih dahulu.
- Model dan transkripsi subtitle lokal: lihat [AI_MODEL_CONFIGURATION.id.md](AI_MODEL_CONFIGURATION.id.md).
- Model data dan inisialisasi: `backend/models/` dan `backend/core/database.py`.

Lihat [Panduan Kontribusi](../CONTRIBUTING.md) untuk alur kontribusi, lihat [ROADMAP.id.md](../ROADMAP.md) untuk perencanaan produk, lihat [HANDOFF.id.md](../HANDOFF.md) untuk batas fakta saat ini dan snapshot sejarah.
