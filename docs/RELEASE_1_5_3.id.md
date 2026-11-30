# 1.5.3 Kandidat Hotfix dan Penerimaan

Status: **NO-GO / telah dibangun sebagai Pre-release, tidak dipromosikan secara resmi**. Pengguna telah secara eksplisit mengotorisasi rilis 1.5.3; promosi resmi tetap memerlukan penerimaan paket final dua platform, penutupan masalah blokir, observasi, dan Release Acceptance. Label dan file existing v1.5.1, v1.5.2 tetap tidak berubah.

## Cakupan Perbaikan

Dari label v1.5.2 dibuat kandidat minimal, hanya membawa perbaikan dan regresi yang diperlukan dari PR #263:

- Video potret gaya wawancara yang bertemu kartu referensi/slide yang sudah ditandai mempertahankan frame penuh, mempertahankan konten di kedua sisi; lensa pembicara terus membingkai berdasarkan orang.
- Melengkapi kemampuan visual Bailian qwen3-vl-flash dan snapshot terverifikasi; model dengan kemampuan tidak dikenal dapat dikonfirmasi di pengaturan, tidak menebak kemampuan berdasarkan nama model apa pun.
- Setelah deteksi layar dimatikan secara global, pemilihan frame sampul otomatis dan penentuan bahasa subtitle keras tidak mengirim gambar materi ke layanan visual; otorisasi untuk secara eksplisit menghasilkan sampul AI tetap ditangani secara terpisah.
- Pemindaian dan penyempurnaan visual kompatibel dengan model yang mengembalikan daftar objek event secara langsung, tetap memvalidasi batas event dan menolak daftar campuran, terpotong, dan format error lainnya.
- Mencakup hotfix yang diperlukan dari [1.5.2](RELEASE_1_5_2.id.md) dan [1.5.1](RELEASE_1_5_1.id.md), tidak membawa perubahan demo dan dokumentasi yang tidak relevan dengan cabang utama. Pemilihan subjek orang sampul terus diiterasi lanjutan.

## Reproduksi dan Verifikasi

Empat masalah tersebut semuanya muncul di lingkungan terisolasi paket 1.5.2 final atau alur materi nyatanya; kegagalan tidak dapat disembunyikan dengan mengganti paket instalasi versi yang sama. Regresi sebelum/sesudah perbaikan existing mencakup pergantian frame, pengaturan dan routing model, pengikatan yang dipertahankan saat deteksi layar dimatikan, array event valid dan jawaban error. Regresi FFmpeg nyata juga ditambahkan ke Windows CI.

Pemeriksaan sumber lengkap PR #263 lulus: 1.204 tes backend lulus, 2 tes dengan pengskipan terdefinisi jelas dilengkapi pemeriksaan Windows/jaringan khusus; 223 tes frontend lulus, seluruh 11 kelompok ambang lulus. Pemindaian dan penyempurnaan visual nyata telah mengembalikan kandidat valid, tetapi ini adalah bukti tambahan sumber; kualitas konten dan produksi video paket instalasi final tetap menunggu penerimaan. Kandidat baru akan menjalankan ulang pemeriksaan lengkap dan build tag.

Kesenjangan berasal dari pengujian yang hanya mencakup pemotongan orang, model yang dikenal, objek JSON normal, dan jalur utama analisis; tidak menelusuri pemanggilan sampul otomatis dan penentuan subtitle terhadap pengikatan visual yang dipertahankan, dan tidak memeriksa kombinasi template lensa frame penuh. Regresi baru langsung mencakup batas di atas; paket final tetap harus memverifikasi tugas pengguna yang sesuai.

## Blokir Pendudukan File Status Berkelanjutan

Desktop Build 37094900488 label v1.5.3 telah selesai, paket dua platform, runtime instalasi, dan pemeriksaan upgrade lulus, tetapi pemeriksaan lanjutan kemudian menemukan: ketika konflik file sharing Windows berkelanjutan melebihi anggaran retry existing, tugas render itu sendiri berakhir, bahkan penulisan untuk merekam kegagalan juga ditolak; pembacaan status lama dari backend instance yang sama masih queued. Reproduksi offline sepuluh upaya penggantian, sekitar 0,79 detik kemudian masih dalam antrean, tanpa permintaan model atau telemetri. Reproduksi ini membuktikan cacat sejenis, tidak dapat berdasarkan hal ini mengasumsikan inilah penyebab pemicu spesifik PermissionError jarak jauh dalam sejarah.

Cabang perbaikan merekam patch kondisi terminal tanpa isi yang terhubung dengan path proyek, membuat tugas render, analisis, persiapan, dan sampul yang benar-benar gagal terlihat di antarmuka baca; mempertahankan file persisten asli, materi asli, dan video selesai. Penulisan kondisi terminal setelah izin pulih melalui retry eksplisit dan memulai tugas baru, tidak otomatis memutar ulang operasi bisnis asli. Alur analisis dipertahankan dengan video yang sudah selesai; kegagalan pembersihan file sementara tidak meng-overwrite pengecualian asli, pesan dukungan delapan bahasa.

Regresi fokus lokal mencakup pendudukan berkelanjutan, kondisi terminal antarmuka baca, retry setelah pelepasan izin, preservasi video/sampul selesai, kegagalan analisis/persiapan, penolakan tugas baru, dan isolasi direktori data. Commit perbaikan runtime 68eed71ab9319bc141c0e7e6711bbe89553aaa54 dari PR #265 telah lulus seluruh 11 kelompok ambang sumber lokal (1.213 backend, 223 frontend, 2 skip terdefinisi), 15 regresi pemulihan status fokus lulus. Regresi media termasuk pendudukan handle file Windows nyata 50 item lulus, tiga regresi FFmpeg frame penuh lulus. Batas multi-tugas baru dapat menolak logika perbaikan sebelumnya, video selesai lain yang menunggu tidak berakhir dini karena satu kegagalan. Kegagalan baca encoding default dari pengujian Windows awal telah diperbaiki dengan UTF-8 eksplisit; baca aplikasi sudah menggunakan UTF-8. Pemeriksaan blokir lain PR dan pengujian ulang GUI paket instalasi final masih menunggu selesai. **Perbaikan sumber ini tidak ada di file v1.5.3 yang sudah dipublikasikan; label dan aset dengan nama sama tetap tidak berubah, 1.5.3 tidak boleh dipromosikan secara resmi.**

## Ambang Rilis yang Masih Perlu Selesai

- Pemeriksaan sumber lengkap kandidat baru dan Desktop Build exact tag, hash paket instalasi dua platform, dan sumber build.
- Desktop UI Windows x64, layanan nyata, impor/transkripsi/produksi video/simpan, upgrade overwrite, dan pemulihan kegagalan; lingkungan saat ini adalah simulasi perangkat lunak x86_64 di UTM pada macOS arm64, tidak dapat ditandai sebagai perangkat Windows fisik.
- Seluruh skenario wajib Mac dan verifikasi empat perbaikan baru di paket final baru; hasil paket lama dijalankan ulang sesuai cakupan dampak, tidak ditulis ulang sebagai lulus paket baru.
- Penyebab pemicu jarak jauh yang tepat untuk RuntimeError/PermissionError Sentry lama belum dikonfirmasi; batas yang direproduksi dan klasifikasi error baru tidak dapat langsung membuktikan akar penyebab kejadian lama, terus mempertahankan catatan blokir.
- Observasi hotfix minimal empat jam dengan perangkat dan alur selesai di kedua platform, manifest penerimaan tersanitasi, Release Acceptance, dan Promote; tanpa sampel atau skenario wajib yang belum selesai tetap NO-GO.

Respons model mentah, screenshot, error produksi, dan materi hanya dipertahankan lokal. Biaya terikat oleh anggaran sesi 20 yuan existing; VM lokal dibatasi oleh pengendalian throttle dan thermal throttling, penggunaan ulang file besar dan cache model untuk mengurangi lalu lintas.
