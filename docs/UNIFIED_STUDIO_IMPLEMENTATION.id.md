# Workspace Video Jadi Terpadu (Versi Pertama)

Cabang: `codex/visual-game-ads`. Implementasi berbasis skema antarmuka terpadu yang sudah dikonfirmasi, mempertahankan fungsi potongan konten dan kumpulan existing.

## Alur Pengguna

1. Beranda memilih tautan/file dan potongan konten, sorotan, atau video jadi promosi. Mode gim melipat durasi, bahasa teks, dan rasio ke pengaturan lebih lanjut.
2. Halaman proyek menampilkan terpusat draf video jadi bersama potongan dan kumpulan asli. Proses analisis ditampilkan di dalam halaman; materi asli dan event kandidat dikembangkan sesuai kebutuhan.
3. Membuka video jadi memungkinkan mengubah nama, teks pembuka, bahasa output, audio asli, subtitle, rasio, komposisi, serta urutan lensa dan titik awal/akhir. Saran teks diterapkan setelah konfirmasi, dapat dibatalkan (undo).
4. Ekspor dikonfirmasi di dialog, dirender latar dengan FFmpeg, hasil aktual dapat dipratinjau dan diunduh; catatan ekspor dipertahankan lintas halaman, tanpa perlu menjalankan HyperFrames Studio.

## Pengaturan Model Visual

Masuk "Pengaturan → Pemahaman Visual", isi alamat akar antarmuka image Chat Completions kompatibel OpenAI, API Key, dan ID model/endpoint inferensi; timeout dapat disetel 10–300 detik.

Uji koneksi mengirim satu gambar merah bawaan dan memvalidasi hasil pengenalan, tidak mengirim materi proyek. Uji dan simpan dipisah; kunci tidak ditampilkan kembali, dikosongkan berarti dipertahankan, hanya dicentang eksplisit untuk menghapus. Konfigurasi disimpan di `vision-settings.json` dalam direktori data saat ini, izin tulis file 0600, independen dari pengaturan model teks.

Tanpa konfigurasi tersimpan, kompatibel dengan `.env` / variabel lingkungan proses `AUTOCLIP_VISION_BASE_URL`, `AUTOCLIP_VISION_API_KEY`, `AUTOCLIP_VISION_MODEL`, serta `SEEDANCE_BASE_URL`, `SEEDANCE_API_KEY` existing. Konfigurasi antarmuka tersimpan diprioritaskan, termasuk kasus kunci dihapus secara aktif.

## Data dan Modul

- `backend/services/studio/` memisahkan konfigurasi, model, penyimpanan atomik, analisis visual, tugas, dan render.
- `backend/api/v1/studio.py` menyediakan antarmuka `/api/v1/studio`.
- `frontend/src/features/studio/` menangani impor, hasil, editing, catatan ekspor, dan pengaturan visual.
- Draf proyek, event, dan catatan ekspor disimpan di `projects/<id>/metadata/studio.json`; output video per ID tugas di `output/studio/`.
- Potongan/kumpulan lama dikonversi menjadi draf independen sesuai urutan sumber, tidak mengubah video dan metadata lama. Draf memakai pemeriksaan versi untuk menolak simpan kadaluwarsa; browser menahan sementara modifikasi yang belum disimpan.
- Setiap catatan ekspor merekam snapshot draf tak-berubah; permintaan duplikat saat berjalan di-dedup; tugas yang belum selesai setelah restart proses ditampilkan gagal dan mengizinkan retry.

## Verifikasi (2026-09-22)

- 22 pemeriksaan backend: FFmpeg nyata, urutan multi-lensa dan hening, pemanggilan konversi bahasa, retensi data asli, konflik versi, batas path/waktu, uji koneksi gambar, sembunyikan/pertahankan/hapus kunci, API impor dan ekspor.
- 9 pemeriksaan frontend, serta TypeScript, ESLint, dan build produksi.
- Penerimaan browser dengan database terisolasi: simpan dan segarkan konfigurasi visual, simpan potongan lama sebagai draf, ganti bahasa, simpan modifikasi teks, ekspor dan putar nyata.
- Menggunakan antarmuka Seed nyata sesuai konfigurasi pengguna, menguji gambar bawaan dan sample gim 22 detik existing, memperoleh 2 event dan 3 draf pembuka, menyelesaikan render video 1080×1920 sekitar 10 detik. Regresi biasa tidak memanggil model berbayar.

## Batas yang Ditetapkan

Pemahaman visual memakai pra-saringan frame statis ber-timecode, maksimal 60 frame; untuk kandidat pertama maksimal menambah 25 frame verifikasi ulang. Saat ini dibatasi materi asli 1 detik hingga 2 jam, setiap segmen video jadi maksimal 30 menit. Mungkin terlewat aksi singkat; batas waktu dan gaya main tetap perlu menonton film asli untuk dikonfirmasi.

Mode promosi versi pertama memakai ulang event yang sama untuk menghasilkan pembuka berbeda; sudah memuat enam kemasan pembuka, animasi masuk pendek, dan frosted dinamis lokal, detail lihat [Implementasi Kemasan](TITLE_TEMPLATE_IMPLEMENTATION.id.md); tidak mencakup pengambilan gambar otomatis, pengisian suara, musik, subtitle animasi per kata, atau editing timeline lengkap. Pengaturan bahasa menerjemahkan teks pembuka dan subtitle existing; tanpa subtitle diberi petunjuk eksplisit, tidak memalsukan transkripsi. Modifikasi AI saat ini hanya untuk teks.

Tugas desktop memakai thread pool dalam proses, sesuai untuk operasi satu proses lokal; penjadwalan terdistribusi multi-proses atau lanjut dari titik terputus belum disediakan. Efek penempatan iklan nyata, siklus tertutup evaluasi Golden Case, serta pencarian model aksi lengkap tetap perlu diverifikasi di iterasi berikutnya.

## Korespondensi Antarmuka Frontend-Backend (tambahan 2026-09-22)

| Operasi Halaman | Antarmuka Backend (prefiks `/api/v1/studio`) | Balikan dan Kendala |
| --- | --- | --- |
| Pengaturan dan uji visual | `GET/PUT /vision-settings`, `POST /vision-settings/test` | Kunci hanya ditulis; uji mengirim gambar bawaan |
| Impor file/tautan | `POST /import` | Multipart, mengembalikan ID proyek; file kosong mengembalikan 422, tidak membuat proyek tidak valid |
| Status dan hasil analisis | `GET /{project_id}` | Polling status aktual, draf, event kandidat, catatan ekspor |
| Pemilihan lensa editor | `GET /{project_id}/candidates` | Hanya sorotan visual dan potongan asli proyek saat ini; mengembalikan durasi film asli; mengecualikan titik awal/akhir tidak valid |
| Simpan konfigurasi lensa/teks | `PUT /{project_id}/drafts/{draft_id}` | Mempersistenkan seluruh draf; memvalidasi versi, batas film asli, dan durasi |
| Versi bahasa/pembuka independen | `POST /{project_id}/drafts/{draft_id}/duplicate` | Menyalin snapshot editing saat ini; naskah asli dan ekspor tidak berubah |
| Saran teks | `POST /{project_id}/rewrite` | Mengembalikan saran; diterapkan setelah pengguna konfirmasi; tidak mengubah lensa |
| Render draf saat ini | `POST /{project_id}/drafts/{draft_id}/export` | Frontend mengirim revision yang dilihat; tidak sesuai mengembalikan 409, mencegah ekspor draf baru dari jendela lain |
| Putar/unduh hasil | `GET /{project_id}/exports/{job_id}/video` | MP4 nyata setelah selesai; `download=true` mengembalikan respons unduhan |

"Penyesuaian Lensa" di editor dapat menambah dan mengganti kandidat, mendukung pratinjau film asli dan undo. Memakai ulang sumber yang sama menghasilkan ID lensa independen, dapat mengatur titik awal/akhir masing-masing; satu item maksimal 30 lensa, 30 menit. Setelah diganti, judul/teks pembuka asal dipertahankan, dengan petunjuk verifikasi ulang apakah selaras dengan gambar baru. Setelah disimpan harus dirender ulang; output lama dipertahankan di catatan.

Tambahan alur penuh nyata (2026-09-22): impor file memicu analisis Seed nyata, memperoleh 3 event dan 3 skema; halaman editing mengganti/menambah dan menyimpan beberapa kali, setelah segarkan dipertahankan V4, bahasa Inggris, dua rentang sumber (8–14 detik, 16–20 detik). Output render aktual 10,02 detik 1080×1920/30 fps H.264/AAC, judul bahasa Inggris sudah dibakar, pratinjau video jadi browser, event unduhan, dan riwayat ekspor semuanya terverifikasi. Putaran pertama permintaan 180 detik timeout; halaman pengaturan diubah 300 detik lalu retry sukses (analisis lengkap sekitar 270 detik); keterlambatan tersebut dan margin default/tata letak bahasa Inggris tetap masuk daftar optimasi lanjutan. Regresi otomatis total 41 item lulus.
