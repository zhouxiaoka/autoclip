# Pengemasan Video Jadi: Implementasi dan Penyerahan Saat Ini

2026-09-22, cabang `codex/visual-game-ads`. Pengguna sudah menerima enam template sebagai baseline fase pertama, dan meminta pengemasan video jadi diselesaikan dahulu; subtitle animasi dijadwalkan kemudian. Versi template saat ini v6; modul ini masuk integrasi rilis dan perbaikan cacat, tidak melanjutkan penambahan template atau mengubah gaya visual.

Petunjuk penggunaan lihat [Panduan Pengemasan Video Jadi](FINISHING_GUIDE.id.md); proses penyesuaian v1–v6 awal dan bukti setiap putaran tersimpan di [Catatan Iterasi Historis](history/TITLE_TEMPLATE_ITERATIONS.md).

## Cakupan Fase Pertama

| ID | Nama | Efek Saat Ini | Masuk |
| --- | --- | --- | --- |
| comic | Dampak Komik | Mengikuti v5 yang sudah dikonfirmasi, huruf miring tebal, penekanan baris akhir, garis tinta keras dan titik ledak | naik pendek |
| neon | Tantangan Neon | Huruf putih rapat, baris akhir hitam dan papan neon | naik pendek |
| arena | Miring Arena | Huruf miring tebal, papan miring mendekati hitam, sayap biru, baris akhir kuning terang | geser mendatar pendek |
| pixel | Arcade Piksel | Permukaan huruf titik-matriks, garis luar merah beri, bingkai miring; fallback gridifikasi bahasa Mandarin | tetap |
| editorial | Huruf Besar Minimalis | Huruf tebal susu-putih tinggi-sempit, rata kiri, blok warna baseline merah tomat | naik pendek |
| frosted | Kartu Subtitle Embun | Huruf putih tebal, bilah samping cyan, kartu sudut membulat dan blur latar lokal nyata | tetap |

Draf baru default komik v6, menerapkan rekomendasi layar vertikal default 9:16 penuh. Enam template mendukung teks pembuka, baris baru manual, warna penekanan, rasio ukuran huruf 0,75–1,2, posisi vertikal; komik, neon, arena, dan minimalis mendukung saklar animasi masuk. Pembuka hanya tampil di lensa pertama, maksimal 4 detik, berakhir mengikuti lensa pertama saat lebih pendek. Subtitle biasa, pilihan bahasa, audio asli, penyesuaian lensa, simpan/simpan-sebagai versi, dan catatan ekspor mengikuti workspace terpadu.

Gaya lama `plain` / `impact` / `card` tetap dapat digunakan. Naskah tersimpan tidak otomatis upgrade versi template, tidak menimpa ekspor lama. Fase pertama tidak menambahkan highlight per kata, karaoke, sapuan warna per karakter, narasi/musik otomatis, atau timeline lengkap; animasi subtitle lihat [Tindak Lanjut](MOTION_CAPTIONS_BACKLOG.md).

## Render dan Konsistensi

Menggunakan font bawaan → layer huruf Pillow → komposit FFmpeg; pengguna tidak perlu menjalankan HyperFrames Studio. `title_art.py` mendispatch per versi, `title_art_v6.py` mengimplementasi kalibrasi lima template dan delegasi komik. Perubahan visual lanjutan apa pun harus menambah versi secara eksplisit, tidak boleh mengubah makna versi tersimpan.

- Kartu pilihan memakai WebP lokal yang dipotong dari desain, 360×240; hash sumber dan bingkai potong ada di `frontend/src/assets/title-presets/manifest.json`. Kartu secara jelas ditandai sebagai referensi desain.
- `POST /studio/{project_id}/title-preview` mengembalikan PNG dengan teks nyata; tidak menyimpan, tidak memanggil model. Frontend melakukan debounce, membatalkan permintaan kadaluwarsa, dan melepaskan Blob URL.
- Ekspor memakai layer huruf dan snapshot draf yang sama. Pratinjau komposisi adalah tata letak statis; animasi masuk, terjemahan, dan sinkronisasi subtitle mengikuti video render aktual.
- Footer corner badge template pengemasan HTML bergaya majalah (`editorial`) di kiri bawah secara tetap menampilkan `Film asli <src_start_tc>` (jika field `issue` ada, `<issue> · Film asli <src_start_tc>`), untuk menandai timecode awal fragmen dalam materi asli (misalnya saat fragmen diambil dari awal film asli, menampilkan `Film asli 0:00`), merupakan corner badge sumber statis, bukan timecode dinamis yang bergulir mengikuti pemutaran (implementasi lihat `backend/assets/templates/editorial/template.js` dan `backend/services/studio/overlay_fill.py`).
- Layer huruf dan mask latar frosted berasal dari fungsi yang sama; pratinjau memakai CSS backdrop-filter, ekspor memakai FFmpeg RGB maskedmerge. Kedua implementasi blur memiliki perbedaan persepsi halus.
- Parameter masuk ke draf dan snapshot ekspor tak-berubah; `titlePresets.ts` frontend memusatkan daftar template, versi valid, dan thumbnail desain.
- Subtitle hilang/track audio hilang mempertahankan hasil yang dapat diekspor dan menampilkan petunjuk spesifik; tugas gagal dapat di-retry, video jadi lama dipertahankan.

Layer huruf maksimum 16 juta piksel. Tata letak mempertahankan baris baru eksplisit, maksimal tiga baris; terlalu panjang akan mengecilkan ukuran huruf atau melaporkan error dengan jelas. Bahasa Inggris patah baris per kata, bahasa Mandarin per karakter; penekanan baris akhir ditentukan oleh aturan tata letak, tidak mengklaim memahami kata kunci otomatis. Margin aman bukan pengidentifikasi HUD gim; occlusion masih perlu diperiksa per materi.

## Font dan Pengemasan

Bawaan Anton, Barlow Condensed Black/Black Italic, Noto Sans SC, Press Start 2P beserta lisensi OFL masing-masing; sumber tetap dan hash 9 aset font/lisensi tercatat di `backend/assets/fonts/manifest.json`. Tidak bergantung unduhan font oleh pengguna. Latin terutama memakai Anton; Jepang/Cina/Tiongkok memakai fallback Noto; preferensi glyph Jepang masih menunggu konfirmasi dari lebih banyak sampel nyata.

Python wheel memuat font, lisensi, manifest, dan modul render; build frontend mengemas enam thumbnail desain. Path paket instalasi desktop, verifikasi runtime Windows/macOS tetap milik penerimaan integrasi rilis 1.4, tidak ditandai lulus hanya karena build wheel sukses.

## Bukti Existing dan Batasan

- 12 video nyata bahasa Inggris/Mandarin: satu per template, 1080×1920, 30fps, 10 detik, H.264/AAC. Materi sama 8–14 detik dan 16–20 detik, sudah dicocokkan format audio-video dan durasi.
- Perbandingan desain asli/versi lama/versi saat ini, unduhan terpisah, dan halaman beralih: artefak tugas `title-six-review`, alamat tinjauan mesin lokal 8779. Direktori ini adalah artefak tinjauan, bukan entri aplikasi.
- 102 pemeriksaan backend mencakup penyimpanan versi, parameter tidak valid, konsistensi layer pratinjau/ekspor enam template, batas layar mendatar/vertikal Inggris/Mandarin/Jepang, sinkronisasi gerakan frosted nyata, dan hilangnya 4 detik. 12 pemeriksaan frontend, tipe, Lint, build produksi lulus.
- Pengguna mengonfirmasi enam template dahulu mengikuti efek saat ini sebagai baseline fase pertama. Belum selesai: occlusion HUD multi-gim, video jadi lengkap bahasa Jepang, paket instalasi desktop, dan penerimaan akuisisi L2/L3.

## Sample Reproduksi

```sh
python scripts/render_title_six.py --source <gameplay.mp4> --reference <design-six-grid> --baseline <dir-v3> --comic-baseline <dir-v5> --output <dir-review>
```

Skrip memakai proyek sementara terisolasi, tidak memanggil model. Mendukung menghasilkan ulang satu template dengan parameter seperti `--styles arena` setelah direktori tinjauan lengkap ada, dan mempertahankan bukti lain. Direktori perbandingan historis adalah artefak existing tugas ini; tidak dapat mengklaim reproduksi lengkap lulus tanpa mereka.
