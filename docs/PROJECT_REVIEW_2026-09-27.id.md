# Tinjauan Proyek — 2026-09-27

Baseline tinjauan: `485ad01a`, cabang `codex/recent-feedback-fixes`, berbasis `main@0241198c`.
Perbaikan umpan balik sebelumnya sudah di-commit dan didorong; berikut adalah temuan saat tinjauan, tiga item kini sudah diperbaiki, lihat pelengkap penerimaan perbaikan di akhir dokumen. Putaran ini berfokus pada impor, retry analisis, status dan ekspor Studio, tes, dan catatan rilis — bukan perbaris seluruh repositori atau audit keamanan.

## Temuan yang Perlu Diperbaiki Dulu

### P1: Analisis gagal saat ini masih mengembalikan timeline sebelumnya

Lokasi: `backend/pipeline/step2_timeline.py:187–194`.

Penyelesaian ekstraksi memakai `glob("*.json")` untuk membaca seluruh direktori hasil. Kegagalan/blok subtitle hilang tidak akan menimpa atau mengecualikan `chunk_N.json` sebelumnya, sehingga saat menganalisis ulang proyek yang sama, kegagalan model putaran ini masih mungkin mengembalikan topik lama, melanjutkan penilaian dan produksi video, menutupi kegagalan aktual. Blok lama yang tidak termuat outline saat ini juga akan dibaca.

Sudah direproduksi: lebih dahulu menulis hasil 0–30 detik dengan judul `STALE PREVIOUS RUN`; model putaran ini mengembalikan string kosong; `extract_timeline` tetap mengembalikan judul lama tersebut, bukan hasil kosong.

Saran: hanya merangkum blok yang berhasil di-parse pada putaran ini, mengumpulkan hasil di memori atau memakai manifest putaran ini. File historis dapat dipertahankan untuk diagnostik, tetapi tidak boleh ikut hasil putaran ini; tambahkan regresi "semua gagal pada putaran ini" dan "jumlah blok saat ini berkurang".

### P2: Impor cerdas setelah submit gagal tersangkut pada sedang-berjalan, tidak dapat di-retry

Lokasi: `backend/services/studio/jobs.py:158–165`.

`inspect_project` lebih dahulu menulis analysis sebagai running, lalu memanggil `executor.submit`. Jika submit melempar error (mis. kegagalan pembuatan thread, executor sudah ditutup), tidak ada pemulihan status. Di proses ini `store.read` tidak menganggap status running INSTANCE yang sama sebagai terputus; retry dan modifikasi skema berikutnya semuanya akan terhambat. API impor memang menandai proyek database sebagai failed, tetapi tidak dapat memperbaiki status JSON Studio.

Sudah direproduksi: membuat executor.submit melempar RuntimeError; baca analysis tetap running; inspect_project lagi melempar "tugas saat ini sedang berjalan". Tidak melibatkan pemanggilan model berbayar.

Saran: merujuk penanganan kegagalan submit existing confirm_project/export, meletakkan reservasi status dan submit dalam kunci yang sama; saat gagal, pulihkan skema asal atau tuliskan failed yang eksplisit dapat di-retry; tambahkan dua regresi API impor pertama dan rekomendasi ulang.

### P2: Menyentuh cache respons mentah lama tetapi tidak di-parse

Lokasi: `backend/pipeline/step2_timeline.py:105–111`.

Ketika `chunk_N.txt` ada, hanya membaca raw_response; parsing dan penulisan hasil semuanya ada di cabang else. Ada respons mentah tetapi file hasil parsing hilang, pemanggilan model dilewati tetapi timeline kosong dikembalikan; jika sekaligus ada hasil lama, akan jatuh ke masalah hasil residu di atas.

Sudah direproduksi: hanya meletakkan satu cache mentah JSON legal 0–30 detik, tanpa file hasil; model stub melarang permintaan; output final kosong.

Cakupan: `chunk_N.txt` yang butuh cache lama atau pemulihan manual; permintaan rutin saat ini yang ditulis adalah file attempt; cacat ini tidak berarti setiap impor baru akan memicunya.

Saran: pembacaan cache dan pemanggilan model berbagi jalur parsing/validasi; kegagalan cache ditangani eksplisit, jangan menganggap file ada berarti sudah ada hasil valid. Diperbaiki sebatch dengan item pertama.

## Kondisi Proyek Saat Ini dan Item Pelengkap Pemeliharaan

- Tes backend lengkap **600 passed** (33 peringatan, 90,15 detik), termasuk kasus FFmpeg nyata existing. Frontend putaran sebelumnya **129 passed**, pemeriksaan tipe dan build produksi lulus; putaran ini ESLint tambahan lulus.
- Tiga temuan diverifikasi dengan kasus pytest sementara independen, **3/3 cacat berhasil direproduksi**. Ini bukan "lulus setelah perbaikan"; verifikasi ini tidak ada di suite regresi produk, agar perilaku salah tidak dipakukan sebagai standar sukses. Suite tes lengkap saat ini kekurangan skenario ini.
- `HANDOFF.md` menyebut diri sumber fakta tunggal kondisi saat ini, bagian atasnya masih berhenti di v1.3.3; versi kode aktual sudah v1.4.0. Fakta periode ini harus disatukan ke catatan rilis/penerimaan versi baru; proses historis dipertahankan terpisah.
- Entri 1.4 saat ini memakai impor Studio. Repositori sudah tidak punya referensi ke komponen `BilibiliDownload`; perbaikan tautan #197 putaran sebelumnya menyelesaikan validasi komponen lama yang dipertahankan, tidak boleh diklaim memperbaiki entri Studio baru. Perilaku kegagalan permintaan komponen lama yang selalu menampilkan "mohon masukkan tautan video yang benar" juga masih ada, tetapi saat ini tidak terjangkau; prioritasnya di bawah alur terpakai di atas.
- Unduhan tautan Studio baru tidak memakai ulang logika unduhan subtitle YouTube lama; jalur subtitle default mungkin membutuhkan transkripsi Whisper tambahan. Disarankan menambah satu kasus ujung ke ujung "URL dengan subtitle situs → skema subtitle → produksi video", baru memutuskan apakah menyatukan dua entri unduhan. Putaran ini tidak melakukan unduhan video online nyata; hal ini tidak dicatat sebagai kegagalan online yang sudah direproduksi.
- Ruff backend di CI masih `continue-on-error`; lulus CI tidak berarti lulus pemeriksaan statis. Disarankan lebih dahulu mengumpulkan aturan error runtime kritis, lalu secara bertahap membersihkan utang gaya.
- macOS native dan upgrade/fallback sudah punya bukti terkendali; instalasi/produksi video perangkat Windows nyata, penampilan lengkap multi-gim, dan diferensiasi promosi tetap cakupan belum diterima di catatan rilis. Tidak dapat digantikan dengan tes unit atau build sukses.

## Urutan yang Disarankan

1. Isolasi hasil timeline putaran ini + parsing cache terpadu, satu commit.
2. Pemulihan kegagalan submit tugas impor, commit terpisah.
3. Lengkapi penerimaan jalur subtitle URL Studio saat ini, lalu bersihkan entri lama yang tidak terjangkau dan sinkronkan dokumen status.

Putaran ini tidak memodifikasi logika bisnis yang bersesuaian dengan temuan baru ini; tidak merge main, tidak merilis versi, dan tidak mengubah status issue.

## Pelengkap Penerimaan Perbaikan (2026-09-27, cabang yang sama)

Tiga masalah semuanya sudah diperbaiki:

- Timeline hanya merangkum blok yang berhasil di-parse pada putaran ini; hasil lama/blok subtitle tidak relevan tidak ikut hasil dan koreksi; file lama dipertahankan untuk diagnostik.
- Cache dan respons baru berbagi jalur validasi. Cache mentah legal menghasilkan kandidat; cache rusak/kosong tidak memicu permintaan model implisit.
- Impor cerdas memesan status dan submit tugas di dalam kunci; kegagalan submit pertama menulis status yang dapat di-retry; jika sudah ada skema, pulihkan status asal. Kegagalan submit modifikasi skema juga memulihkan preferensi database. Draf, video jadi, dan materi existing dipertahankan.

15 regresi backend baru mencakup kegagalan di atas, kegagalan parsial blok, cache, retry eksplisit setelah kegagalan impor pertama/analisis ulang/modifikasi skema, serta 6 jenis tautan berbagi YouTube Studio saat ini. Tes tautan menggantikan unduhan aktual, tidak mewakili penerimaan unduhan jaringan.

Verifikasi final: backend lengkap **615 passed** (33 peringatan, 86,00 detik); frontend **129 passed**, TypeScript, ESLint, build produksi lulus. Tes pesan sistem delapan bahasa existing sudah menambah petunjuk baru dan diverifikasi ulang terpisah **2 passed**. Pemberitahuan volume build dan peringatan depresi Python tetap item existing.

`HANDOFF.md` sudah diperbarui ke kondisi saat ini 1.4, konten lama ditandai sebagai snapshot historis; bagian belum-diris `CHANGELOG.md` mencatat perbaikan putaran ini. Tidak merge cabang utama atau merilis paket instalasi; tidak melakukan unduhan YouTube nyata, pemanggilan model berbayar, atau penerimaan perangkat Windows nyata.
