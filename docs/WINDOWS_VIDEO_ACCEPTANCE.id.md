# Penerimaan Jalur Video Paket Instalasi Windows (#118)

`scripts/verify_windows_install.py` hanya dapat dieksekusi oleh Python portabel di direktori instalasi. CI menggunakan `--launch-desktop` untuk memulai exe desktop terinstal, yang memulai backend bawaan, menggunakan direktori data sementara baru, dan tidak memuat backend dari lingkungan pengembangan.

Selain pemeriksaan instalasi/upgrade overwrite, penjaga sumber, ffmpeg bawaan, dan yt-dlp yang sudah ada, `scripts/installed_video_acceptance.py`:

1. Menyimpan provider, model, dan mode analisis subtitle kompatibel di API backend nyata, kemudian membaca kembali konfigurasi persisten dan menguji koneksi. Paket instalasi lama menggunakan API konfigurasi lamanya, paket baru menggunakan API koneksi bernama.
2. Mengunggah video dan SRT melalui `POST /api/v1/studio/import` dengan 45 detik pertama wawancara publik dari repositori dan subtitle aslinya (`auto_start=true`, `platforms=douyin`), masuk ke generasi otomatis Studio.
3. Polling `GET /api/v1/studio/{id}` hingga `generation.status` menjadi `completed` atau `partial`; jika `failed` atau timeout, assertion menyertakan body respons tersebut. Video final di `output/studio/{job_id}.mp4` direktori proyek, ffprobe bawaan memverifikasi H.264/AAC, dan durasi tidak kurang dari 20 detik.
4. Memastikan koneksi, outline, timeline, penilaian, dan judul benar-benar melewati panggilan protokol model HTTP.

Sisi model adalah fixture protokol OpenAI tetap yang hanya mendengarkan loopback, tanpa API key nyata, tanpa panggilan atau biaya model eksternal. Menyediakan balasan legal yang pasti, digunakan untuk memverifikasi dependensi paket instalasi, pengaturan persisten, penugasan tugas, dan output video; tidak membuktikan kualitas editing model nyata, tidak menggantikan perbandingan 5/60 menit #116, dan tidak menggantikan penayangan video manual #124.

`Windows Install Smoke` dapat dijalankan dari branch dan memuat ulang paket instalasi `Desktop Build`; laporan mencakup Python, direktori resource instalasi, hasil tiap tahap, dan spesifikasi output aktual. Penerimaan resmi mengacu pada laporan Windows workflow yang berhasil.
