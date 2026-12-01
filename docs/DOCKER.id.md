# Penyebaran Docker dan Pemecahan Masalah

[English](DOCKER.en.md) · [Kembali ke Beranda](../README.id.md) · [Pertanyaan Umum](FAQ.id.md)

Cocok untuk Linux, Mac Intel, server, atau pengguna yang ingin menggunakan antarmuka web. Memerlukan Docker dan Docker Compose v2; perintah menggunakan `docker compose`. Video, model, cache, dan file ekspor akan menghabiskan disk tambahan, sisakan ruang sesuai skala materi.

## Mulai Pertama

```bash
git clone https://github.com/zhouxiaoka/autoclip.git
cd autoclip
cp env.example .env
```

Edit `.env`, atur `LLM_PROVIDER`, `API_MODEL_NAME` dan API Key yang sesuai, atau konfigurasi di halaman pengaturan web setelah mulai. Contoh:

```dotenv
LLM_PROVIDER=dashscope
API_MODEL_NAME=qwen-plus
API_DASHSCOPE_API_KEY=api_key_anda
```

Ketersediaan model bergantung pada penyedia dan izin akun. Konfigurasi model yang disimpan di halaman pengaturan mungkin mengutamakan variabel lingkungan; setelah mengganti penyedia, periksa koneksi dan simpan.

```bash
mkdir -p data logs uploads
docker compose build
docker compose run --rm --no-deps --user root --entrypoint sh autoclip -c 'chown -R autoclip:autoclip /app/data /app/logs /app/uploads'
docker compose up -d
docker compose ps
```

Perintah kepemilikan direktori memungkinkan pengguna `autoclip` di dalam image menulis ke tiga direktori bind proyek, terutama untuk Linux. Perintah ini mengubah kepemilikan file direktori dan isinya; penyebaran baru dapat diselesaikan terlebih dahulu di direktori kosong. Tidak perlu menetapkan izin `777`.

| Pintasan | Alamat Default |
| --- | --- |
| Antarmuka web | [http://localhost:3000](http://localhost:3000) |
| Dokumentasi API | [http://localhost:8000/docs](http://localhost:8000/docs) |
| Pemeriksaan kesehatan | [http://localhost:8000/api/v1/health/](http://localhost:8000/api/v1/health/) |
| Pemantauan tugas Flower | [http://localhost:5555](http://localhost:5555) |

Orkestrasi default memulai aplikasi utama, Redis, Celery Worker, Celery Beat, dan Flower secara bersamaan. Ini ditujukan untuk penggunaan lokal atau jaringan tepercaya; jika disebar ke internet publik, perlu pengaturan kontrol akses dan isolasi jaringan terpisah, terutama jangan buka Redis dan Flower secara langsung.

## Model dan Subtitle

Penyedia dan variabel lingkungan yang didukung mengikuti [env.example](../env.example) dan [docker-compose.yml](../docker-compose.yml). Halaman pengaturan web dapat menyimpan konfigurasi model, tidak hanya bergantung pada variabel lingkungan.

Model lokal perlu dimulai di host host. Contoh Docker Desktop mengakses Ollama host host:

```dotenv
LLM_PROVIDER=ollama
OPENAI_BASE_URL=http://host.docker.internal:11434/v1
API_MODEL_NAME=qwen2.5:7b
```

Linux Docker Engine mungkin perlu menambahkan ke kedua layanan `autoclip` dan `celery-worker`:

```yaml
extra_hosts:
  - "host.docker.internal:host-gateway"
```

Kemampuan hostname untuk terurai tidak menjamin model dapat terhubung: layanan model host host juga perlu mendengarkan antarmuka yang dapat diakses container, firewall mengizinkan koneksi yang sesuai. `localhost` di dalam container tidak dapat mengakses layanan model host host. Jalankan `docker compose up -d` untuk membangun ulang container yang terpengaruh setelah mengubah variabel lingkungan atau orkestrasi; jika pengaturan halaman menyimpan alamat lama, juga perlu diubah.

Video tanpa subtitle perlu menyiapkan komponen dan model transkripsi lokal. Instalasi pertama memakan waktu, disarankan untuk memverifikasi alur utama terlebih dahulu dengan video lokal ditambah SRT, lihat [Panduan Instalasi](USER_INSTALLATION_GUIDE.id.md).

## Pemecahan Masalah

```bash
docker compose ps
docker compose logs --tail=100 autoclip celery-worker
curl -f http://localhost:8000/api/v1/health/
```

| Gejala | Item Pemeriksaan |
| --- | --- |
| Halaman tidak dapat dibuka | Apakah `autoclip` berjalan, apakah port 3000 / 8000 digunakan proses lain |
| Proyek terus mengantri | Apakah `celery-worker` dan Redis sehat, apakah parameter antrian khusus dari orkestrasi dipertahankan |
| Permission denied / database read-only | Apakah `data/`, `logs/`, `uploads/` dapat ditulis pengguna container |
| Pengujian model gagal | Penyedia, nama model, API Key dan Base URL yang disimpan; apakah model lokal dapat diakses dari container |
| Tidak menghasilkan klip | Telusuri subtitle, analisis, skor, tahap ekspor, lihat [FAQ](FAQ.id.md) |

Saat mengubah port host host, hanya ubah sisi kiri pemetaan, misalnya `"3001:3000"`, lalu akses dengan port host host yang baru. Jangan hapus database untuk mengatasi masalah mulai.

## Data dan Cadangan

Compose default menggunakan direktori bind, bukan volume data video bernama `autoclip_data`:

| Host Host | Container | Isi |
| --- | --- | --- |
| `./data` | `/app/data` | Database, proyek, konfigurasi, dll. |
| `./logs` | `/app/logs` | Log |
| `./uploads` | `/app/uploads` | File yang diunggah |

`redis_data` adalah volume bernama untuk Redis, tidak dapat menggantikan cadangan file proyek. Tunggu tugas selesai dan hentikan layanan sebelum mencadangkan, lalu salin tiga direktori dan `.env`:

```bash
docker compose stop
tar -czf "../autoclip-backup-$(date +%Y%m%d-%H%M%S).tar.gz" data logs uploads .env
docker compose start
```

Cadangan berisi video lokal dan konfigurasi yang mungkin mengandung kunci, simpan di lokasi terkendali. Hentikan layanan sebelum pemulihan, simpan salinan direktori saat ini, lalu kembalikan data dan periksa kepemilikan file; jangan timpa satu-satunya data secara langsung.

## Skrip Kompatibilitas

Skrip di direktori root masih dapat digunakan, logika aktual secara terpusat di `scripts/runtime/docker.sh`:

```bash
./docker-start.sh               # Orkestrasi produksi, bangun lalu mulai
./docker-start.sh dev           # Orkestrasi pengembangan
./docker-status.sh dev          # Periksa semua layanan proyek pengembangan yang sama
./docker-stop.sh dev            # Hentikan container pengembangan, pertahankan data
./docker-stop.sh dev --cleanup  # Hapus container dan jaringan pengembangan, tetap pertahankan data bind dan volume bernama
```

`--no-build` dapat digunakan untuk memulai dengan image yang sudah ada. Pemeriksaan status mengembalikan nilai non-nol saat hilang, keluar, atau belum sehat. Entrypoint pembersihan global `--force` lama telah dihapus; skrip tidak membersihkan container, image, atau volume proyek lain. Mulai sukses hanya berarti container telah dibuat, kesehatan layanan perlu dikonfirmasi lagi dengan perintah status.

## Pembaruan dan Hentikan

Cadangkan sebelum memperbarui sumber dan membangun ulang. Saat terdapat perubahan lokal, periksa `git status` dan tangani perubahan terlebih dahulu, jangan timpa secara paksa.

```bash
git pull --ff-only
docker compose up -d --build
```

Gunakan `docker compose stop` untuk berhenti sementara; gunakan `docker compose down` untuk menghapus container tetapi mempertahankan data bind. Jangan tambahkan `--volumes` untuk restart harian.

## Mode Pengembangan

[Orkestrasi pengembangan](../docker/docker-compose.dev.yml) digunakan untuk pengembangan sumber; ini mungkin menggunakan port yang sama dengan orkestrasi produksi, jangan mulai secara bersamaan:

```bash
docker compose -f docker-compose.dev.yml up -d --build
docker compose -f docker-compose.dev.yml logs -f
```

Lihat [FAQ](FAQ.id.md) untuk pemecahan masalah lebih lanjut, [Releases](https://github.com/zhouxiaoka/autoclip/releases) untuk perubahan versi.
