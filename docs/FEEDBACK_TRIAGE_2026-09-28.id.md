# Penanganan Umpan Balik Terbaru (2026-09-28, Menunggu Rilis)

Target adalah [#224](https://github.com/zhouxiaoka/autoclip/issues/224) dan [#225](https://github.com/zhouxiaoka/autoclip/issues/225) yang baru muncul. Perbaikan ditambahkan ke `codex/recent-feedback-fixes` / PR #221; tidak mengubah #185, tidak membalas atau menutup umpan balik secara otomatis.

## #224: Upgrade, Impor, dan Pratinjau Windows 1.4.0

### Sudah Direproduksi dan Diperbaiki

- **Thumbnail bukan gambar valid**: Menggunakan MP4 H.264 nyata untuk memanggil `_extract_video_cover` lama, mengembalikan sukses tetapi PIL tidak dapat mengenali. Awalnya `-v codec copy` menulis paket video terkompresi ke `.jpg`. Sekarang hanya attached_pic yang dianggap sebagai cover tertanam dan didekode menjadi JPEG, video biasa memilih frame berdasarkan durasi; memperbaiki pemilihan frame di luar batas untuk materi kurang dari 1 detik, menyatukan dekode UTF-8 dan jalur ffmpeg bawaan.
- **Impor lokal kehilangan thumbnail**: Unduhan URL Studio menulis Project.thumbnail, tetapi unggahan lokal tidak. Sekarang dilengkapi saat skrining latar belakang, kegagalan tidak menghalangi konfirmasi rencana. Tes API impor nyata memverifikasi di dalam database adalah JPEG yang dapat didekode.
- **Deteksi mungkin menunggu tanpa batas**: `_probe` yang dipakai ulang Studio tidak memiliki timeout. Stagnasi ffprobe simulasi sudah dicakup, sekarang maksimum 20 detik kemudian mengembalikan media tidak valid, masuk ke status gagal yang sudah ada, bukan menunggu terus. Ini hanya membuktikan bahwa satu jalur yang dapat menggantung diperbaiki, tidak membuktikan bahwa semua penyebab pengguna macet sama.
- **Format video asli tidak dijamin kompatibel browser**: Editor Studio langsung memainkan video asli, materi AVI/MKV/HEVC dll. tidak dijamin didekode oleh WebView. Ditambahkan pratinjau kompatibel yang berjalan hanya setelah diklik eksplisit: MP4 H.264/yuv420p + AAC lokal independen, tidak mengubah video asli, tidak memanggil model. Tugas tunggal, 2 thread encoding, maksimal 15 menit, maksimum 1280×720, kegagalan dapat dicoba ulang, di-cache berdasarkan stat file sumber, ditulis ke disk secara atomik; tes AVI nyata memverifikasi encoding output, Range 206, penggunaan ulang/invalidasi cache, dan byte video asli tetap dipertahankan.
- **Residu proses latar belakang Windows**: stop Rust lama hanya mengakhiri proses induk Python; keluar dari tray tidak membersihkan secara terpadu. Ditambahkan Windows Job Object, handle non-inheriting ditutup bersama proses desktop, mengelola backend dan proses anak berikutnya; Tauri Exit menyatukan stop, menghentikan backend yang sudah keluar juga membersihkan residu. Regresi CI mencakup perilaku lama "setelah proses induk dibunuh, cucu masih ada" dan pembersihan lengkap setelah Job ditutup. Prinsip lihat [Microsoft Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects).

### Cakupan yang Belum Terbukti

Tanpa materi pelapor, info codec, dan log instalasi, reproduksi di atas tidak dapat dianggap sebagai seluruh rantai kegagalan pengguna. Upgrade in-place paket instalasi Windows di mesin nyata, pemutaran WebView2, dan transkode materi panjang masih perlu smoke. Pintu masuk pratinjau kompatibel selalu dapat dibuka secara manual, otomatis terbuka saat pemain melaporkan error, memudahkan penanganan kasus "ada suara tapi layar hitam" yang tidak dilaporkan browser.

Proses residu dari paket instalasi lama tidak akan diambil alih mundur oleh kode baru. Jika menemui `_asyncio.pyd` sedang digunakan, keluar sepenuhnya dari aplikasi lama, restart Windows jika perlu sebelum menginstal; jangan lewati penimpaan file atau akhiri secara massal proses Python perangkat lunak lain.

## #225: Whisper Windows 1.3.3 Tidak Terinstal

Teks umpan balik dengan jelas menyatakan tidak terinstal saat runtime, belum ada bukti bahwa ini cacat program baru. Tes existing sudah memverifikasi bahwa saat tidak terinstal melempar error konfigurasi yang mudah dibaca, mengarahkan "Pengaturan → Transkripsi" atau impor SRT, dan memisahkan kegagalan instalasi dari tidak terinstal. Putaran ini tidak mengunduh runtime atau model secara otomatis, tidak menyamarankan hilangnya konfigurasi sebagai sukses; #221 sudah memiliki klasifikasi warning terstruktur. Memerlukan pengguna menginstal runtime dan model, atau menyediakan subtitle kemudian mencoba ulang.

## Verifikasi

- Tertarget media/impor/Whisper: 72 lulus; pratinjau kompatibel: 4 lulus.
- 136 item tes frontend, typecheck, lint, build lulus.
- macOS `cargo check` lulus (menggunakan SDK MacOSX15.4 existing; SDK default 27 tidak kompatibel dengan linker mesin ini).
- Backend penuh 639 lulus, 1 dilewati (macOS melewati Windows IOCP); 4 item regresi batas pemulihan penghapusan cache terakhir lulus terpisah.
- [Windows CI](https://github.com/zhouxiaoka/autoclip/actions/runs/36368556991) lulus di `29342b56`: 13 item tes IOCP, 2 item tes proses pohon nyata, `cargo check` desktop lengkap. Kompilasi menggunakan direktori placeholder resource, bukan penerimaan paket instalasi; perubahan berikutnya hanya pemulihan cache pratinjau kompatibel, pintu masuk manual UI, dan dokumentasi.
- Backend, frontend, dan smoke Docker [PR CI](https://github.com/zhouxiaoka/autoclip/actions/runs/36368559552) semua lulus.
- Putaran ini tidak merilis paket instalasi atau menutup issue; versi lama online tidak akan diperbaiki otomatis oleh pembaruan PR.
