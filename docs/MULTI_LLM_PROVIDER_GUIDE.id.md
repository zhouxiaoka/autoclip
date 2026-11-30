# Panduan Konfigurasi Multi Model (Entry Point Kompatibel)

Halaman ini mempertahankan tautan yang ada; petunjuk saat ini dipelihara secara terpusat di [Konfigurasi Model AI](AI_MODEL_CONFIGURATION.id.md). Penyedia yang didukung, variabel lingkungan, dan model mengikuti panduan ini, halaman pengaturan, dan [env.example](../env.example).

SDK Python penyedia telah disertakan dalam `requirements.txt` versi terkunci, tidak perlu menjalankan skrip instalasi terpisah:

```bash
python -m pip install -r requirements.txt
```

Lihat [STARTUP_GUIDE.id.md](STARTUP_GUIDE.id.md) untuk start sumber, [DOCKER.id.md](DOCKER.id.md) untuk penyebaran container. Jangan gunakan `python backend/main.py` dari panduan lama, dan jangan upgrade SDK tanpa batasan secara terpisah.
