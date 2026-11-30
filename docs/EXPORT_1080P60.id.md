# Spesifikasi Ekspor 1080p60 (#114)

Di "Ekspor Video Hasil" klip pilih **1080p60**, atau kirim `preset: "1080p60"` ke `POST /api/v1/projects/{project_id}/clips/{clip_id}/export`.

- Landscape tetap 1920×1080, 60 fps frame rate konstan, H.264 (libx264 / CRF 20), AAC 160 kbps (ketika video sumber memiliki track audio), MP4 / faststart.
- Scale proporsional, centering mengisi margin hitam, tidak meregangkan atau memotong landscape. Spesifikasi ini tidak menerima override `layout`.
- Tidak ada batas durasi; tombol subtitle dan kartu judul mengikuti fungsional yang ada. Preset default dan klip pipeline asli tidak berubah.
- Materi sumber di bawah 60 fps diadaptasi dengan pengulangan frame; tidak menghasilkan detail gerakan baru, tidak melakukan interpolasi frame AI. Materi resolusi rendah yang diperbesar juga tidak memulihkan detail yang hilang.
- Video hasil Studio di-encode ulang dari video yang sudah di-render, mempertahankan teks dan suara asli, tidak menumpuk subtitle/judul secara berulang. Preset Studio lainnya tetap menggunakan video hasil yang ada.
- Menggunakan file cache independen dari preset lain; pertama kali dan pengembalian cache mencakup `width` / `height` / `fps` / `video_codec` yang terdeteksi aktual.

Validasi: `backend/tests/test_publish_export.py` mengekspor dari materi landscape 24 fps ke 1920×1080 / 60 fps / H.264/AAC menggunakan ffmpeg nyata, memeriksa satu detik video memiliki 60 frame, ekspor frame asli tetap 24 fps, konsistensi spesifikasi cache, Studio tidak menambahkan teks berulang. Tidak ada pengujian beralih bahasa antarmuka atau PR eksternal #82.
