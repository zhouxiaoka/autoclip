# Penanganan Pemulihan Umpan Balik Pengguna — 2026-09-30

Baseline: main `5bae5962`. Putaran ini menangani umpan balik timeline kosong #217 / #198 / #195 / #182, serta masalah transkripsi versi terinstal #238. Materi mentah pengguna dan respons model belum diterima, sehingga yang berikut adalah regresi deterministik, bukan pernyataan bahwa input mentah tersebut sudah diterima.

## Cacat Kode yang Sudah Direproduksi

- Error permintaan model Step 2 ditelan, akhirnya menjadi "timeline kosong / minimum 20 detik". Pra-pemeriksaan hanya memastikan objek penyedia ada, tidak menguji permintaan teks panjang nyata. Setelah outline sukses, permintaan timeline masih mungkin putus jaringan, timeout, 401, 429, atau gagal di sisi server.
- Klien model sudah retry tiga kali, lapisan luar Step 2 lagi retry tiga kali terhadap pengecualian pemanggilan, bisa bertumpuk menjadi sembilan permintaan. Sekarang kegagalan transmisi hanya ditangani retry oleh klien; koreksi format JSON tetap maksimal tiga putaran.
- Ketika dikembalikan satu objek timeline lengkap, `{"timeline":[...]}`, atau bentuk input `{"outline":[...]}`, interval waktu valid ditolak seluruhnya oleh kode lama. Sekarang hanya menerima ketiga bentuk tidak ambigu ini; setiap elemen tetap diperiksa field, format waktu, nilai berhingga, urutan, dan rentang absolut chunk subtitle saat ini.
- Jal ulang gagal mempertahankan quality report Step 2 putaran sebelumnya, seolah masih ada kandidat sukses. Sekarang ringkasan tahap ini dibersihkan setiap kali dimulai, dan diagnostik putaran ini ditulis.
- Saat koreksi batas subtitle terjadi anomali, kode lama meneruskan hasil yang belum divalidasi untuk diekspor. Sekarang gagal dan mempertahankan materi, tidak memintas kendala koreksi.
- Umpan balik kehilangan kode error yang sudah ada di proyek, hanya merekam model analisis konten; kegagalan Whisper karena itu menampilkan merek Gemini. Kode error stabil dan konfigurasi transkripsi saat ini ditambahkan, melewati lengkap alur draf, kirim eksplisit, prefill GitHub, hingga penerimaan; catatan lama tanpa field tetap kompatibel. Pengaturan saat ini hanya untuk membantu investigasi, tidak dipura-pura sebagai konfigurasi saat kegagalan historis.
- Dialog umpan balik mengosongkan isi dan kontak saat proyek induk disegarkan. Sekarang draf hanya diinisialisasi saat dialog dibuka atau proyek diganti; penyegaran konteks error proyek tetap dibawa ke pengiriman aktual.

## Diagnostik Putaran Ini

`step2_extraction` di `metadata/quality_report.json` proyek mencakup jumlah topik, nomor blok subtitle, sumber model atau cache, jumlah upaya lapisan luar, kode error stabil, penghitungan penolakan field/timestamp, jumlah sebelum/sesudah koreksi, dan batas bawah durasi aktual. Bagian ini tidak memuat teks subtitle mentah, judul topik, respons model, kunci, alamat penyedia, atau path lokal. Bagian laporan lain dan file diagnostik mentah yang sudah ada mungkin memuat teks materi; penyamaraan tetap diperlukan sebelum dibagikan publik.

- `call_failed`: periksa kode error stabil dahulu; koneksi/timeout periksa jaringan dan layanan lokal, 401/403 periksa konfigurasi izin, 429 periksa frekuensi atau kuota, error penyedia lain periksa ketersediaan dan kompatibilitas antarmuka.
- `invalid_response` / `no_valid_ranges` / `empty_response`: belum masuk penilaian atau penyaringan durasi minimum. Periksa bentuk respons dan timestamp, jangan menggeser ambang penilaian untuk menyelesaikan masalah format.
- Kandidat valid dinolkan oleh koreksi: tampilkan batas bawah aktual 20 / 45 / 90 detik. Kandidat pembacaan langsung yang terlalu pendek atau terpisah hening panjang mungkin tetap tidak dapat dipakai setelah digabungkan/ditambal.
- `missing_subtitles`: impor ulang video asli beserta SRT pendampingnya, pertahankan proyek lama untuk pelacakan.
- Cache model proyek lama yang tidak valid: tidak mengulang permintaan berbayar secara implisit; tawarkan membuat proyek baru dan mengimpor ulang. Kesesuaian bentuk yang aman dapat dipulihkan langsung offline.

## Alur Penanganan untuk Pengguna yang Memberi Umpan Balik

- #182 video pendek iklan: v1.4.0 sudah memiliki "Promotional Output" dan "Analisis Visual"; materi yang mengandalkan gambar dan sedikit pembacaan langsung sebaiknya memilih output promosi dan analisis visual pada konfirmasi skema, serta mengonfigurasi model yang mendukung gambar. Draf promosi satu materi tidak boleh dipersamakan dengan mixing massal multi-materi, pembuatan gambar baru, atau pengulasan suara ulang.
- #198 qwen2.5:7b lokal: layanan lokal terhubung tidak berarti subtitle panjang dapat mengembalikan timeline secara stabil. Setelah memperoleh kode error dan penghitungan putaran ini, pisahkan dahulu kegagalan permintaan dari kegagalan struktur output/timestamp, lalu bandingkan panjang subtitle dengan kemampuan model lokal. Tanpa respons pengguna tersebut, tidak boleh mengklaim mengganti model telah menyelesaikan masalah.
- #195 merek Gemini di bawah antarmuka kompatibel: nama penyedia `openai` bisa berarti protokol kompatibel, tidak boleh menilai salah konfigurasi hanya dari nama model. Perlu memverifikasi gerbang dan ketersediaan model aktual, tanpa menuntut konten privat atau kunci di alamat yang dipublikasikan.
- #217: tentukan berdasarkan penghitungan putaran ini apakah kandidat tidak terparse atau terparse lalu tersaring, jangan secara seragam meminta pengguna mengganti materi yang lebih panjang.
- #238 Whisper sudah terinstal: verifikasi terpisah bahwa runtime dapat diimpor, model pilihan terunduh lengkap, dan track audio dapat didekode; perbaikan cache model / PyAV 19 beberapa putaran main sebelumnya belum hadir di paket v1.4.0 publik. Penerimaan jalur instalasi versi baru tidak dapat menggantikan anomali dasar pengguna tersebut.

## Batas Verifikasi

Regresi baru tidak mengakses model berbayar. Backend lengkap, eval existing, CI Linux, regresi Windows, dan penerimaan paket instalasi baru dicatat terpisah di PR / CI. Pemutaran ulang offline video sumber publik dan SRT nyata hanya membuktikan parsing respons dan jalur media, bukan tes kualitas model nyata baru: putaran ini respons lapisan luar yang sama 0 segmen dengan kode lama, 1 segmen dengan kode baru, 21,109 detik, file H.264/AAC aktual 987259 byte; jumlah pemanggilan model 0.

FeedbackDialog sudah divalidasi di browser nyata: kode error terlihat dan konfigurasi Whisper/tiny terpisah; setelah isi dan email diisi lalu komponen induk disegarkan, draf tetap tersimpan; payload yang dikirim ke fixture lokal mempertahankan kode error/tahap/merek transkripsi, tidak memuat alamat antarmuka; tidak ada error runtime atau overlay. 173 tes frontend, pemeriksaan tipe, lint, dan build lulus; tes fungsi murni penerima lulus.

Paket instalasi Windows memiliki penerimaan Whisper nyata opsional: `verify_whisper` di `windows-install-smoke.yml` akan menjalankan `verify_whisper_recovery.py --resources ...` dengan Python portabel di dalam direktori instalasi setelah instalasi overwrite, jendela desktop, dan pipeline video nyata lulus. Mode ini mengasersi backend yang diimpor berasal dari direktori instalasi, menggunakan ffmpeg bawaan, menginstal runtime nyata/unduh tiny, lalu memverifikasi suara nyata offline serta pemulihan PyAV 19 yang sudah ada. Laporan memisahkan jelas lingkungan pengembangan dan versi terinstal; tidak ada permintaan model berbayar.

Build 36709694204 untuk `fa2e9d22` gagal di pemeriksaan dependensi, tidak menghasilkan paket instalasi yang dapat dipakai: pemeriksa menganggap NumPy yang hanya diimpor lambat pada fallback dekode Whisper sebagai dependensi program utama yang wajib diinstal sebelumnya. NumPy sudah disediakan oleh dependensi Whisper yang diinstal sesuai kebutuhan; pemeriksaan pengemasan sekarang mengizinkan dependensi opsional ini, sedangkan SDK wajib seperti OpenAI yang hilang tetap membuat build gagal. Tes dengan tiga site-packages terisolasi memverifikasi kedua kasus tersebut dan resolusi modul dalam paket. Build 36711513186 cabang gabungan `codex/feedback-installer-20260930` sekaligus mencakup perbaikan timeline/umpan balik #240, pemulihan database #241, dan perbaikan pemeriksaan ini; hasil build dan penerimaan instalasi mengikuti run tersebut dan laporan Whisper berikutnya, keberhasilan lingkungan pengembangan tidak dianggap sebagai kelulusan paket instalasi.

Umpan balik mentah terus dilacak; hanya setelah input terkait diterima dan pulihannya terverifikasi baru ditutup sebagai sudah diperbaiki.
