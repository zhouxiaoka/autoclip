# 1.5.2 Kandidat Hotfix dan Penerimaan

Status: **NO-GO / telah dibangun dan prarilis, tidak dipromosikan**. Desktop Build v1.5.2 (37046434541) telah lulus, penerimaan paket instalasi final menemukan masalah blokir baru. Pengguna telah mengotorisasi melanjutkan persiapan 1.5.3; label dan paket instalasi existing v1.5.1, v1.5.2 tetap tidak berubah.

## Cakupan Perbaikan

- Kegagalan proses ekstraksi frame, timeout, dan error pembacaan file pada rekomendasi visual cepat opsional tidak lagi mengganggu seluruh impor; mempertahankan peringatan dan jatuh ke skema subtitle, kegagalan ekstraksi frame tidak memanggil layanan visual.
- Ketika tugas konten mengembalikan kegagalan terstruktur dengan tahap tetapi tanpa kode error, mempertahankan tahap PipelineFailure; Sentry hanya mengunggah enum tahap, tidak mengunggah isi error, path materi, atau konten model.
- Ketika seluruh permintaan outline mengalami 429, 500, timeout, atau putus jaringan, mempertahankan kode kegagalan dan petunjuk pemulihan yang sesuai; ketika jawaban model tidak dapat membentuk outline, ditandai invalid_response. Kegagalan tetap mengakhiri produksi ini, tidak menyamaratakan sukses, dan tidak menambahkan permintaan otomatis.
- Baca/tulis status Studio dalam kunci transaksi yang sama; penggantian atomik Windows yang sementara diduduki melakukan retry terbatas pada snapshot yang sama, penolakan berkelanjutan mempertahankan file lama dan melaporkan error, tidak menjalankan produksi atau perubahan status berulang.
- Mencakup hotfix existing 1.5.1, cakupan lihat [catatan kandidat sebelumnya](RELEASE_1_5_1.id.md). Perbaikan lanjutan pemilihan subjek sampul terus diiterasi secara terpisah.

## Reproduksi dan Verifikasi

Paket instalasi 1.5.1 final mereproduksi offline di direktori terisolasi: pelarian anomali ekstraksi frame, serta kegagalan pipeline tanpa kode error yang dibungkus sebagai RuntimeError. Regresi batas baru 5 item gagal sebelum perbaikan; regresi tambahan klasifikasi outline 5 item lain gagal sebelum perubahan. Setelah perbaikan tambahan, 67 regresi terkait lulus, semua tanpa memanggil layanan eksternal.

Kesenjangan berasal dari hanya memverifikasi rekomendasi normal, error model terklasifikasi, dan kegagalan pipeline dengan kode error; tidak mencakup pengecualian proses dan batas kegagalan tanpa kode error. Kasus baru mencakup batas pemanggilan nyata ini dan memeriksa sanitasi privasi; masih perlu paket baru memverifikasi sukses, gagal, dan pemulihan pasca-perbaikan di dua platform.

Regresi file status tambahan 5 item gagal, 1 lulus sebelum perbaikan; setelah perbaikan, bersama skenario Studio terkait, 102 item lulus. Regresi konflik file sharing Windows nyata sudah ditambahkan ke Windows CI, hasil menunggu verifikasi. Peringatan PermissionError file status tidak memiliki nomor error sistem dan izin yang spesifik; batas pendudukan terverifikasi tidak dapat langsung membuktikan akar penyebab kejadian lama.

Penyebab pemicu spesifik dua RuntimeError produksi jarak jauh belum dikonfirmasi karena kejadian lama tidak memiliki isi, tahap, maupun info build klien. Reproduksi batas tidak dapat dianggap pembuktian akar penyebab jarak jauh; kegagalan alur utama tak dikenal ini tetap dipertahankan sebagai blocker, membutuhkan kejadian yang dapat dilacak dari build baru atau bukti nyata kondisi yang sesuai untuk penutupan.

## yang Masih Perlu Selesai

Pemeriksaan sumber dan build tag target telah lulus; paket Mac final menyelesaikan beberapa pemeriksaan instalasi, upgrade, pemulihan kegagalan, dan transkripsi/produksi video nyata, tetapi skenario wajib belum selesai. Penerimaan menemukan empat masalah blokir: potongan layar kartu referensi terpotong, sebagian kemampuan model visual Bailian hilang, penutupan deteksi layar masih mengirim gambar ke sampul otomatis, dan array event visual tidak dapat di-parse. Perbaikan sudah digabung ke PR #263, akan dibangun ulang dan diverifikasi di [kandidat 1.5.3](RELEASE_1_5_3.id.md); lulus sumber tidak menggantikan lulus paket final. Sistem evaluasi Windows masih dalam persiapan, matriks dua platform, peringatan lama tak dikenal, dan observasi sampel belum tertutup, karena itu 1.5.2 tetap prarilis.
