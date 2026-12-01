# Impor Cerdas dan Konfirmasi Produksi

2026-09-22, cabang fitur `codex/visual-game-ads`.

## Interaksi

1. Beranda menyatukan tempel tautan atau unggah file; persyaratan tambahan, subtitle, dan preferensi bersifat opsional.
2. Setelah impor selesai, masuk ke `/import/:id` untuk penilaian cepat, menampilkan tiga kartu centang content clip, highlight menarik, dan draft video promosi, dengan item rekomendasi yang sudah dicentang. Dasar penilaian dapat diperluas; durasi, bahasa, dan rasio dipadankan secara otomatis, item yang dimodifikasi dilipat default.
3. Centang setidaknya satu, klik "Konfirmasi dan Mulai Produksi" untuk memulai analisis detail. Tidak centang apapun menonaktifkan tombol. Materi yang belum konfirmasi hanya muncul di beranda "Impor yang Belum Selesai", tidak dihitung ke "Proyek Saya"; refresh dan restart layanan tetap mempertahankan konfirmasi.
4. Setelah konfirmasi masuk ke `/project/:id` untuk produksi dan halaman hasil resmi. Halaman proyek tidak menyematkan kartu pilihan; menyesuaikan rencana kembali ke alur konfirmasi, hasil yang ada tetap. Highlight dan promosi yang dicentang bersama menggunakan satu analisis visual; tipe yang tidak dipilih tidak diproduksi; draf lama dan ekspor tetap.

## Implementasi dan Batas

- `POST /studio/import` membuat catatan staging internal dengan `import_staging=true`, untuk mempersist materi sumber dan memulihkan impor, bukan ditampilkan sebagai proyek resmi; hanya mengunggah/mengunduh dan mengantri identifikasi cepat, menghasilkan rencana dengan ID unik, status `awaiting_confirmation`.
- `POST /studio/{id}/start` memvalidasi ID rencana, status saat ini, dan tipe non-kosong/tidak berulang, kemudian secara atomik mengambil tugas dan menghapus penanda staging; konfirmasi kedaluwarsa atau berulang mengembalikan 409.
- `PUT /studio/{id}/plan` dan `/analyze` proyek cerdas hanya merekomendasikan ulang, masih perlu konfirmasi. Proyek visual lama mempertahankan interface kompatibilitas.
- Identifikasi cepat mengekstrak 4 frame statis lebar 384 piksel, timeout permintaan model tunggal tidak melebihi 30 detik, output maksimum 1000 token. Unduhan/masukan/deteksi frame materi tidak termasuk dalam 30 detik ini. Menggunakan interface visual yang dikonfigurasi, bukan biaya model nol.
- Hanya model `doubao-seed` untuk penilaian cepat yang mematikan pemikiran; analisis resmi mempertahankan konfigurasi asli. Parameter berdasarkan: [Volcengine Chat API](https://docs.volcengine.com/docs/ark/chat-api?lang=zh&redirect=1). Interface kompatibel lain tidak mengirimkan field khusus Seed.
- 4 frame statis hanya dapat menilai konten pada granularitas kasar, tidak dapat mengkonfirmasi ucapan, event lengkap, atau kinerja iklan. Ketika interface belum dikonfigurasi, timeout, respons tidak valid, jelas memberikan peringatan dan meninggalkan rekomendasi kosong, memungkinkan pilihan manual.
- Content clip menggunakan kembali pipeline ASR/semantik yang ada; highlight/promosi menggunakan kembali pemahaman visual dan processor draft yang ada. Content clip masih dibagi berdasarkan semantik lengkap, tidak dapat menggambarkan preferensi durasi sebagai titik potong presisi. Unduhan langsung lama dan catatan ekspor baru sepenuhnya disatukan masih menjadi pekerjaan berikutnya.
- Highlight dan promosi saat ini berbagi bahasa proyek, rasio, dan durasi; saat membutuhkan pengemasan berbeda, sesuaikan di editor yang sama atau simpan versi. Yang dihasilkan adalah draft yang dapat diedit, belum setara dengan kualitas pembelian iklan atau validasi publikasi.

## Validasi

Regression otomatis tidak memanggil model berbayar, menggunakan data terisolasi dan respons model yang dikontrol, mencakup impor belum konfirmasi tidak dieksekusi, beberapa tipe berbagi analisis, batal tipe tidak dieksekusi, konfirmasi kedaluwarsa/berulang/kosong ditolak, warisan parameter, fallback gagal, dan draf lama tetap.

Browser nyata: 22 detik rekaman game, penilaian cepat timeout pertama kali tetap di pilihan manual, tidak memulai produksi; setelah mengoptimasi permintaan cepat, Seed nyata merekomendasikan highlight dan promosi dan otomatis centang. Ketika semua dibatalkan, tombol dinonaktifkan, hanya mempertahankan highlight dan baru masuk analisis resmi setelah konfirmasi. Preview real-time: `http://127.0.0.1:8780/`, isolasi data di `/tmp/autoclip-product-review`.

## Highlight Independen dan Konteks

Default satu materi dapat menghasilkan beberapa highlight independen, masing-masing mempertahankan event dan konteks sebelum-sesudah sendirinya. Analisis berbatas saat ini maksimal mengembalikan 6 kandidat, jumlah aktual ditentukan oleh bukti yang terlihat, tidak tetap satu atau tiga; ketika tidak ada event yang dapat dipercaya, tidak memberikan highlight palsu. Prompt model hanya menggabungkan deskripsi berulang yang jelas milik event yang sama, pasca-pemrosesan tidak lagi menggabungkan kandidat karena waktu bersebelahan, scene sama, atau materi pendek. Masing-masing hanya mengisi maksimum 1.5 detik konteks sebelumnya, 2 detik konteks sesudahnya dalam durasi sumber dan durasi yang diharapkan, memungkinkan konteks highlight berbeda tumpang tindih secara moderat; kandidat asli tetap disimpan secara independen.

Hanya kandidat pertama yang memiliki verifikasi densitas, kandidat lain masih dari frame sparse; saat ini tidak dapat menjamin cakupan event video panjang atau integritas semantik semua klip. Integrasi menggunakan sampel 22 detik yang dipotong, tidak dapat menggantikan evaluasi recall multi-event rekaman game lengkap.

Rule sebelumnya "materi pendek prioritaskan tunggal, gabung dalam 2 detik bersebelahan" adalah koreksi berlebihan, telah dihapus. Catatan sample lama di bawah adalah validasi sejarah, bukan strategi rekomendasi saat ini.

Alur nyata baru akhirnya menyelesaikan: 22 detik rekaman yang sama menghasilkan 1 highlight berkelanjutan dan 3 draft pembuka promosi, masing-masing 22 detik; highlight telah diekspor nyata dari halaman dan diverifikasi H.264/AAC 22 detik oleh ffprobe. Promosi saat ini masih hanya varian teks dari proses yang sama, tidak membuktikan struktur iklan baru atau kinerja iklan. Preview proyek baru: `http://127.0.0.1:8780/#/project/c00dc332-819c-4e3c-b14a-08f6aad91c8d`.

Validasi rekaman lengkap nyata: input 347.921 detik, setelah konfirmasi analisis visual resmi sekitar 6 menit 11 detik, menghasilkan 6 kandidat. Batas 2.50-8.00, 10.10-19.40, 33.29-59.99, 92.275-122.275, 149.26-175.96, 231.445-261.445 detik. Empat setelahnya adalah proses gameplay parkour, sekitar 26.7-30 detik; dua pertama menampilkan hadiah/undian, penyaringan nilai masih tidak ideal. Hasil ini membuktikan video lengkap dapat menghasilkan beberapa kandidat independen, tidak mewakili semua kandidat berkualitas tinggi atau lulus penerimaan pembelian iklan. Langkah selanjutnya memprioritaskan filter menu/klaim hadiah konten nilai rendah, urutkan berdasarkan nilai tontonan, verifikasi lebih banyak kandidat dan optimasi durasi video panjang. Preview: `http://127.0.0.1:8780/#/project/2774a912-8c59-4a39-b802-5e3a32f6219c`.

Preview kon Kareng kartu ganda memapar materi 404 sporadis: File SQLite sebelumnya menggunakan StaticPool, beberapa permintaan/tugas latar belakang dapat berbagi koneksi dan transaksi yang sama. Diubah ke koneksi library file independen, library memori mempertahankan StaticPool; isolasi transaksi dan kompatibilitas memori lulus tes, isolasi aplikasi 32 kali pengambilan proyek/rentang video semuanya 200/206. Regresi backend 29 + 9 item lulus; tipe frontend, Lint, build produksi lulus.

## Filter dan Peringkingan Kandidat Gameplay (2026-09-22)

Pindaian resmi masih mengambil maksimum 60 frame, tidak menambah jumlah permintaan. Model dapat mengembalikan maksimum 12 kandidat, dengan `event_type` opsional, `watch_score` (integer 0-100) dan `selection_reason`, pertama kali mengecualikan segment yang jelas ditandai `menu`, `reward_screen`, `loading`, lalu mempertahankan maksimum 6 highlight independen berdasarkan nilai tontonan, yang pertama masuk verifikasi densitas yang ada. Mengambil/menggunakan item gameplay, pencapaian tugas tetap `gameplay` di gameplay nyata; tidak filter berdasarkan kata kunci judul.

Skor ini hanya untuk prioritas editing, bukan prediksi kinerja iklan atau bukti Kasus Emas. Interface kompatibel tanpa field baru mempertahankan urutan asli; ketika tipe tidak pasti, tidak hard filter. Catatan sebelum dan sesudah filter ditulis ke `analysis.coverage.selection`, hanya memengaruhi analisis baru, event sejarah, draft, dan ekspor tidak bermigrasi. Jika verifikasi densitas mengoreksi pilihan pertama ke visual non-gameplay, tarik kandidat tersebut tetapi pertahankan event independen lain; ketika semua kandidat tidak berlaku, jelas error, tidak menggunakan menu untuk memenuhi angka. Rencana promosi menggunakan event pertama setelah filter, masih hanya variasi pembuka, struktur iklan lengkap belum diimplementasikan.

Regression otomatis kali ini mencakup filter sebelum batas 6 segmen, peringkingan nilai tontonan, retained permainan hadiah, kompatibilitas interface lama, validasi scoring, duplikasi ID kandidat, rentang sampling densitas pilihan pertama dan koreksi verifikasi. Keandalan klasifikasi model nyata, deduplicasi event bersebelahan, dan verifikasi densitas setiap kandidat masih memerlukan evaluasi multi-game; kali ini tidak menganggap peningkatan jumlah sebagai recall atau lulus kualitas.

## Batas Gagal Permintaan Visual dan Retry (2026-09-22)

Dalam satu konfirmasi, highlight dan promosi bersama-sama menggunakan satu percobaan analisis visual resmi, termasuk hasil gagal; setelah tipe visual pertama scan/verifikasi gagal, tipe visual kedua tidak mengirim ulang analisis yang sama. Content clip masih dapat berlanjut secara independen. Jika hanya teks promosi gagal, kandidat visual yang sudah ada masih tersedia untuk video hasil highlight; draft sukses tidak rollback. Analisis ulang masih perlu diprakarsakan pengguna melalui alur konfirmasi rencana produksi yang ada, kali ini tidak menambah retry latar belakang otomatis atau permintaan tersembunyi berbayar.

`VisionRequestError` membedakan `timeout`, `connection`, `authentication`, `rate_limited`, `provider_error`, `invalid_response`, `output_truncated` dan `refused`. Mendukung pengemasan timeout langsung/URLError, interupsi koneksi, error HTTP vendor, kesalahan struktur paket respons, dan pemotongan output. Bahkan ketika output terpotong kebetulan JSON valid, tidak dianggap sukses lengkap.

Fallback identifikasi cepat menyimpan diagnosis aman di `plan.diagnostics`, produksi resmi di `analysis.diagnostics` (satu per tipe produksi yang terpengaruh, tidak berarti beberapa permintaan terjadi). Bidang hanya kode error, tahap (screening/scan/refine/hooks/request), waktu permintaan, status HTTP opsional, dan tipe produksi; tidak mengandung URL interface, header permintaan, kunci API, prompt, gambar, body respons vendor, atau exception asli. Untuk troubleshooting dan evaluasi berbatas putaran berikutnya, tidak diunggah ke platform statistik bisnis. Kali ini tidak menambah item pengaturan yang harus diisi pengguna.

Kegagalan 189.72 detik putaran sebelumnya tidak menyimpan error spesifik, tidak dapat menggunakan kelas baru untuk menyimpulkan akar penyebabnya; masih memerlukan verifikasi nyata setelahnya. Tanpa scan/retry pemutusan, retry analisis pengguna masih akan scan ulang, optimasi biaya ini diimplementasikan terpisah.
