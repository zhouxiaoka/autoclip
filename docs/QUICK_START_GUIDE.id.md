# Panduan Memulai Cepat Pengembangan (Entrypoint Kompatibel)

Lingkungan sumber saat ini, Redis, perintah start dan stop dipelihara secara terpusat di [STARTUP_GUIDE.id.md](../STARTUP_GUIDE.id.md). Instalasi desktop lihat [Panduan Instalasi Pengguna](USER_INSTALLATION_GUIDE.id.md), penyebaran container lihat [DOCKER.id.md](../DOCKER.id.md), packaging desktop lihat [BUILD_GUIDE.id.md](../BUILD_GUIDE.id.md).

Dependensi frontend menjalankan `npm ci` di `frontend/`, dependensi Python mengikuti `requirements.txt` root. Root tidak lagi memelihara set dependensi Node/Tauri CLI terpisah.
