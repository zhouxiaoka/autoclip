# Penjadwalan Pengalaman Terpadu dan Optimasi Efek AutoClip 1.4

2026-09-22. Permintaan eksplisit pengguna: materi gim dan sorotan/potongan konten asli harus konsisten dan koheren dalam pengalaman input, editing, dan rilis/ekspor; kemampuan gim dimasukkan ke produk existing, tidak membuat jalur produk baru. Enam template v6 sebagai baseline fase pertama; subtitle animasi tetap ditunda.

## Prinsip Produk

Pengguna menghadapi satu alur: **impor video → identifikasi cepat dan centang jenis yang disarankan → konfirmasi pengguna → pemahaman dan editing resmi → penyesuaian lensa dan kemasan → pratinjau → ekspor/unduh.**

Pemahaman konten dan pemahaman visual adalah cara analisis latar; depan hanya menampilkan opsi materi/kreasi di posisi yang perlu. Materi yang sama, proyek yang sama, editor dan versi video jadi yang sama; potongan dan kumpulan juga masuk workspace yang sama. Pengguna tidak perlu memahami Studio, routing model, atau membuka alat eksternal. Video existing mempertahankan unduhan langsung, tidak memaksa render ulang atau migrasi data historis.

"Rilis" putaran ini terlebih dahulu menyatukan pengalaman ekspor/unduh existing; tidak menganggap pengiriman otomatis platform, penempatan akun iklan, atau pengembalian data penempatan sebagai sudah diimplementasikan; juga tidak menambahkan kemampuan ini secara sementara demi penutupan.

## Implementasi Interaksi Terbaru 9/22

Form tautan/file terpadu sudah menggantikan tab prasyarat tiga cara produksi. Impor hanya mengekstrak 4 frame resolusi rendah untuk penilaian cepat, lalu berhenti di halaman konfirmasi impor independen: potongan konten / sorotan / video jadi promosi dapat dipilih banyak; item disarankan dicentang otomatis, pengguna dapat membatalkan atau menambah pilihan. Durasi, bahasa, dan rasio dicocokkan otomatis, modifikasi opsional dilipat. Materi yang belum dikonfirmasi hanya dipertahankan di "impor tidak selesai", tidak masuk daftar proyek resmi. Hanya klik eksplisit "Konfirmasi dan mulai produksi" yang masuk halaman proyek dan memicu pemahaman serta editing resmi; segarkan, restart, dan kembali ke beranda tidak memicu produksi. Kegagalan identifikasi tidak memalsukan rekomendasi, mempertahankan pilihan manual.

Penjelasan antarmuka dan verifikasi lihat [Alur Konfirmasi Impor Cerdas](SMART_IMPORT.id.md). Audit lama di bawah dipertahankan sebagai baseline perbedaan; penyatuan hasil hilir dan ekspor tetap berlanjut sesuai jadwal asli.

## Status Produk Sebelumnya (Baseline Modifikasi)

Berbasis `83b6d7c9`, menjalankan pabrik aplikasi nyata dan build produksi frontend saat ini di mesin lokal 8780, memakai database terisolasi yang disalin. Proyek gim berasal dari integrasi Seed historis nyata; proyek potongan lama secara eksplisit ditandai sebagai sampel kompatibilitas manual, hanya untuk memeriksa kartu dan entri editing lama, bukan bukti evaluasi algoritma lama.

- Beranda di area impor yang sama menyediakan "potongan konten / sorotan / video jadi promosi", tetapi setelah beralih masih komponen form berbeda, field dan perilaku belum sepenuhnya konsisten.
- Halaman proyek sudah memakai bersama `/project/:id` dan area "Video Jadi Anda", tetapi tombol, status, pratinjau, dan kepadatan teks kartu potongan/kumpulan lama dengan kartu draf visual masih berbeda.
- Potongan/kumpulan lama dapat membuat draf masuk ke `/project/:id/studio/:draftId`, draf gim juga memakai editor ini; jembatan sudah ada, tidak perlu lagi membuat halaman editing gim independen.
- Potongan lama punya dialog ekspor langsung sendiri; draf baru memakai ekspor video jadi dan riwayat, belum sepenuhnya menyatu.
- Progres tugas lama dan petunjuk tahap analisis visual berbeda; area "video jadi" saat ini mencampur video yang dapat diunduh dan draf yang belum dirender, perlu menampilkan status dengan jelas.
- Pratinjau sumber gim tidak mensimulasikan editing final secara lengkap; pratinjau render aktual sudah dapat dipakai, pembeda status perlu diperkuat.
- Browser putaran ini 실제로 menyelesaikan: memilih draf gim komik v6 → simpan V7 → klik pratinjau render → selesai di latar → beralih ke hasil render aktual. Sekaligus mengklik "Pratinjau dan Produksi" potongan lama, memverifikasi benar-benar masuk editor video jadi yang sama. Tidak memanggil ulang model; tidak mewakili regresi AI nyata lengkap dari materi baru.

## Jadwal dan Penerimaan

| Waktu (waktu Beijing) | Prioritas dan Penyerahan | Kriteria Penerimaan |
| --- | --- | --- |
| 9/22–23 | P0: pengalaman input dan sedang-diproses terpadu | Form file/tautan bersama; rekomendasi cepat setelah impor dan pra-centang jenis yang dapat diproses; baru mulai analisis ulang setelah konfirmasi pengguna; penyesuaian parameter opsional; mempertahankan kemampuan subtitle/Cookie dan proyek lama; penyatuan ekspresi tahap, kegagalan, dan retry. Latar boleh mempertahankan pemroses berbeda |
| 9/23 | P0: hasil proyek dan entri editing terpadu | Kandidat, draf, dan video jadi terekspor dibedakan jelas; potongan/kumpulan lama dan hasil gim memakai operasi utama pratinjau/edit yang konsisten; editor yang sama dapat memperbaiki lensa, teks, bahasa, rasio, dan audio asli; materi/subtitle lama dan output existing tetap dapat dipakai |
| 9/23–24 | P0: ekspor dan riwayat terpadu | Panel ekspor dan status tugas yang sama; file siap lama tetap dapat diunduh langsung; versi setelah editing, subtitle, rasio, dan hasil render bersesuaian; catatan ekspor terkait dapat ditinjau. Ditesuaikan dahulu dengan data lama, tidak merusak file ekspor existing |
| 9/23–24 | P0: optimasi efek video jadi | Parkour lebih dahulu menyelesaikan struktur pembuka—proses—umpan balik/penyelesaian, batas, subjek layar vertikal/HUD, dan pemeriksaan audio asli; ditonton ulang dengan video dasar dan dua varian yang punya hipotesis kreatif berbeda, menghindari hanya judul berubah; lalu uji komposit, mengemudi, tandai skenario tidak lulus |
| 9/24–25 | P0: penerimaan produk lengkap | Sampel konten asli dan sampel gim masing-masing diimpor dari beranda, lewat kerangka operasi yang sama sampai MP4 final; rekam waktu/pemakaian model dan jumlah modifikasi manual; cakupan subtitle ada/hilang, timeout, retry, restart, dan retensi ekspor lama; undang pengguna menonton ulang kualitas seluruh video |
| 9/25 | RC: pembekuan fitur dan paket kandidat | Item lulus/tidak lulus ditetapkan jelas, versi dan penjelasan disatukan; kemampuan tanpa bukti penerimaan tidak dipromosikan sebagai selesai |
| 9/26 | Regresi paket instalasi dan upgrade | macOS ARM64/Windows x64, proyek lama, font, FFmpeg, pengaturan, dan unduhan; diuji ulang setelah terintegrasi dengan perubahan cabang utama |
| 9/27 | Jendela rilis | Tangani rilis berdasarkan paket kandidat dan kesimpulan penerimaan; tanggal tidak sama dengan persetujuan otomatis untuk men-tag atau online |

Tanggal adalah target. Pengalaman terpadu dan jalur inti diprioritaskan di atas template/subtitle animasi baru; jika beban kerja melebihi jendela, kurangi secara jelas kemampuan yang belum tervalidasi atau sesuaikan kesimpulan rilis; jangan menyembunyikan perbedaan untuk mengklaim unifikasi selesai.

## Urutan Implementasi dan Titik Periksa

1. Ekstrak status input dan form bersama dari `CreativeImport` dan `FileUpload/BilibiliDownload` lama; pertahankan adaptasi submit masing-masing; periksa perilaku file, URL, subtitle, Cookie, dan konfigurasi yang hilang.
2. Sesuaikan clip/collection dan draf visual lama menjadi objek hasil yang dapat ditampilkan, satukan operasi utama; pertahankan informasi unik tetapi tampilkan lipat. Tetapkan jelas "menunggu edit / menunggu render / sedang render / dapat diunduh / gagal"; jangan menampilkan keberhasilan pembuatan draf seolah video sudah dihasilkan.
3. Sambungkan output setelah editing ke pengalaman ekspor bersama; jangan hanya mengganti nama dua dialog lama. Riwayat unduhan dan data versi harus dipertahankan secara dapat diverifikasi.
4. Setelah alur bersama stabil, sesuaikan pemilihan segmen otomatis dan struktur kreatif; enam template memakai ulang render yang ditetapkan; subtitle biasa yang hilang dijelaskan di muka; apakah pengenalan ASR otomatis masuk rilis pertama ditetapkan jelas sesuai beban kerja aktual; karaoke tidak dimasukkan.
5. Lakukan regresi browser nyata dengan langkah operasi yang sama untuk kedua sumber, rekam klik aktual dan hasil output, lalu lakukan peninjauan ulang visual/suara seluruh video.

## Peninjauan Lokal

- Beranda: `http://127.0.0.1:8780/`
- Proyek gim: `http://127.0.0.1:8780/#/project/78a0587f-16e2-4b1c-ab58-23aad2165f4b`
- Sampel kompatibilitas manual potongan lama: `http://127.0.0.1:8780/#/project/legacy-flow-review`

Ini adalah pratinjau yang dapat dioperasikan dari implementasi saat ini, bukan draf desain baru. Data ada di `/tmp/autoclip-product-review`, terisolasi dari data proyek workspace utama. Restart layanan perlu menjalankan `/tmp/autoclip-product-review.py`; kode terus hanya dimodifikasi di worktree `codex/visual-game-ads`.

## Progres 23 September: Status Draf dan Video Jadi

Hasil draf Studio sudah menampilkan status sesuai catatan ekspor aktual; file selesai versi yang sama dapat diunduh langsung dan dipakai untuk thumbnail kartu; draf yang dimodifikasi secara jelas perlu ekspor ulang, entri versi lama dipertahankan. Editor dan kartu hasil memakai bersama pencocokan versi; kegagalan ekspor ulang tidak menyembunyikan file sukses versi yang sama. 16 tes frontend, tipe, Lint, dan build lulus.

Perbedaan tersisa: kartu dan riwayat potongan/kumpulan lama belum sepenuhnya memakai tampilan status yang sama; putaran ini tidak mengubah kemampuan unduh lama, tidak menyamakan editor bersama dengan semua pengalaman sudah terunifikasi. Selanjutnya sambungkan delapan bahasa halaman baru dan statistik bisnis, lalu selesaikan penerimaan alur penuh dari dua jenis input nyata ke ekspor.
