# Tindak Lanjut issue — 2026-09-30

Baseline: main termerge `48a94357`. Cabang: `codex/issue-recovery-followup-20260930`.

## Cacat yang Direproduksi

- **Kontrak penilaian:** prompt rekomendasi kategori meminta `{id: reason}` sementara Step 3 mengharapkan array yang berisi `final_score`. Akibatnya sampel CLI/MCP nyata yang diotorisasi sebelumnya tidak cocok dengan nol skor. Penilaian default sekarang menambahkan kontrak array umum dan mencakup ID klip stabil. Putaran ini tidak menambahkan panggilan berbayar dan tidak mengklaim perbandingan kualitas model baru.
- **Identitas skor:** main memberikan `[0.9, 0.2]` ke klip 1/2 ketika model mengembalikan skor dalam urutan 2/1; penyelarasan yang diperbaiki memberikan `[0.2, 0.9]`. Outline panjang penuh berfungsi, identitas duplikat ambigu jatuh ke fallback, dan hasil bernama yang tidak dikenal tidak ditetapkan berdasarkan posisi.
- **Skor tidak valid:** main menafsirkan NaN sebagai 1.0; penanganan yang diperbaiki menandakannya tidak dinilai di 0.5. Infinity, skor negatif/di luar jangkauan, dan boolean juga jatuh ke fallback.
- **Pemulihan timeline kosong:** main membuang ekor pendek yang valid karena hanya memperluas ke depan. Jalur yang diperbaiki dapat memperluas ke belakang sepanjang antrean bersebelahan sampai minimum existing, dibatasi oleh topik sebelumnya dan jeda bicara. Tidak memperluas ekor secara parsial hanya untuk menghapus jeda dan menggabungkan topik yang tidak berhubungan. Sebelum/sesudah sintetis: 0 → 1 kandidat.
- **Skema timeline:** satu objek salah format sebelumnya menyebabkan seluruh array yang valid lainnya gagal validasi global privat. Validasi sekarang beroperasi per item, menerima `title` yang dipertahankan, detik numerik, dan format kolom satu-digit-menit/menit-panjang standar, dan masih menolak nilai tidak valid/overflow/bukan berhingga. Batas tetap mutlak dalam chunk subtitle saat ini.
- **Rechunking:** file blok SRT lama tetap ada di proyek dan digabungkan ke ekstrak skor berikutnya. Step 1 sekarang menerbitkan manifest chunk aktif; penilaian hanya membaca blok saat ini sambil mempertahankan file lama sebagai diagnostik. Proyek legacy tanpa manifest mempertahankan pembaca lama.

## Penerimaan issue

- **#117:** protokol penilaian bertipe sudah ada di kode, dengan injeksi di `ClipScorer` / `run_step3_scoring`. Implementasi default masih memanggil LLM yang dikonfigurasi saat ini. Backend kustom menjalankan Step 3 nyata tanpa menginisialisasi klien LLM, termasuk pemilihan ambang dan output tersimpan. Lihat `SCORING_BACKENDS.md`.
- **#120:** impor home saat ini sudah menggunakan `Btn`, `Segmented`, dan `Dialog`. ProjectCard sekarang menggunakan `ac-card`, `ac-card-thumb`, `Btn`, `Icon`, `StatusDot`, dan `Dialog`; menghapus pemetaan kategori gradien/warna emoji dan aksi unduhan yang belum diimplementasikan. Retry, umpan balik, hapus, dan konfirmasi impor tetap ada. Teks status baru mencakup semua delapan bahasa.
- Dialog sekarang menamai modalnya, memfokuskan kendalinya, mempertahankan Tab di dalamnya, dan memulihkan fokus sebelumnya saat Escape/batal; dropdown AntD yang terbuka mempertahankan penanganan keyboard mereka sendiri. Pembaruan thumbnail juga bereaksi ke field thumbnail backend.

## Verifikasi

- Penilaian, timeline, kualitas, dan pemulihan pengaturan: 63 tes tertarget lulus setelah perubahan protokol final dan manifest chunk; jumlah penuh ada di CI. Backend lokal penuh saat itu: 774 lulus / 3 dilewati dan satu kegagalan pengikatan port sandbox; tes integrasi HTTP yang tepat itu lulus secara terpisah dengan listen lokal diizinkan.
- Frontend 171 tes, typecheck, lint, dan build lulus setelah perubahan fokus Dialog final dan integrasi main `eaef5b0e` (#235); kedua set kunci terjemahan yang ditambahkan dipertahankan. Pemberitahuan build bundle besar/importan campuran existing tetap ada.
- `python -m backend.eval` lulus kedua kasus. `public-interview-tail` baru menggunakan antrean subtitle repositori nyata dan kandidat delapan detik yang disuplai secara sengaja (bukan respons model terekam). Dipulihkan ke 21,109 detik di batas antrean; output lokal ffmpeg nyata non-kosong H.264/AAC, sekitar 21,27 detik. Ini adalah regresi batas, bukan perbandingan editorial 5/60 menit yang hilang di #116.
- agent-browser memverifikasi komponen HomePage/ProjectCard nyata terhadap respons API fixture terisolasi: empat status proyek, tidak ada error/overlay runtime, tema terang dan gelap, lebar 820px tanpa overflow horizontal, pembatalan Escape mempertahankan empat proyek, fokus dimulai di batal, Shift+Tab/Tab berputar di dalam modal, Escape memulihkan fokus Hapus; konfirmasi keyboard menghapus tepat fixture yang dipilih, meninggalkan tiga proyek dan tidak ada dialog terbuka. Fixture tidak menggunakan API key dan tidak melakukan panggilan model. Screenshot sementara dan laporan perbandingan baseline ada di bawah `/tmp/autoclip-project-cards-*.png` dan `/tmp/autoclip-followup-repro/report.json`.

#217/#198/#195/#182 memperoleh perbaikan pemulihan konkret tetapi input asli yang tidak tersedia tetap merupakan kesenjangan reproduksi. #159 tidak memiliki isi diagnostik. Merge tidak membuat instaler bertanda tangan, menerbitkan paket Intel, menyediakan peninjau manusia untuk #124, atau menyelesaikan #118/#116; persyaratan penerimaan tersebut tetap eksplisit.
