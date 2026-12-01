# Unggahan Diagnostik Kegagalan

Status: Worker produksi sudah diaktifkan, tetapi deployment itu terjadi sebelum aturan desktop "hanya kirim URL", apakah produksi sudah diperbarui masih perlu diverifikasi. Alamat bawaan di desktop adalah `https://autoclip-diagnostics-api.autoclip-val-3f71ee83.workers.dev`. Ketika belum pernah menyimpan pilihan, diagnostik kegagalan dan potongan pendek diunggah secara default, video lengkap dalam keadaan mati. Ketika kegagalan tugas pertama kali terjadi, di bagian bawah muncul penjelasan yang hilang sendiri setelah beberapa detik, tidak perlu konfirmasi, juga tidak menghentikan unggahan. Penjelasan ini disimpan di preferensi lokal, bukan saklar diagnostik. Yang sudah disimpan dalam keadaan mati tetap mati.

## Apa yang Dapat Dilakukan Pengguna

- Ketika tidak ada `diagnostics/consent.json`, saklar total dan potongan pendek diperlakukan sebagai terbuka, video lengkap diperlakukan sebagai tertutup. Ini bukan persetujuan terpisah seperti sebelumnya.
- Tidak muncul penjelasan saat impor, tidak ada kartu di startup, juga tidak masuk ke detail hanya untuk notifikasi. Ketika proyek berubah dari berjalan menjadi gagal di layar saat ini (daftar halaman utama, atau halaman pembuatan yang sedang ditonton pengguna), muncul notifikasi ringan di bagian bawah, hilang setelah sekitar 7 detik; ketika mouse di atas atau fokus di dalam, akan ditahan dulu, setelah sekitar 20 detik tetap akan ditutup. Proyek yang sudah gagal saat membuka aplikasi tidak dihitung sebagai kali ini, tidak ada notifikasi tambahan. Notifikasi tidak menghalangi operasi, juga tidak mengubah saklar. Ketika pengumpulan dibuka, hanya mengatakan "Kami akan mengumpulkan informasi error kali ini untuk membantu meningkatkan pengalaman, dapat ditutup di pengaturan." tidak menyebutkan video. Ketika saklar total ditutup, jelas tertulis kali ini tidak akan dikirim secara otomatis. "Pengaturan" di notifikasi membuka "Pengaturan → Aplikasi" yang sudah ada. Potongan pendek, URL, video lengkap, dan penghapusan 14 hari tetap ditulis di pengaturan. Setelah sekali dilihat, disimpan di preferensi lokal `autoclip.diagnostics.failure_hint.v1`, tidak muncul lagi setelah restart. Menutup notifikasi atau membiarkannya hilang tidak dianggap sebagai persetujuan. Yang sudah disimpan sebagai tertutup sebelumnya tidak akan dibuka kembali. Ketika pengguna kemudian membuka saklar total secara manual, hanya pengiriman kegagalan baru setelah dibuka yang dikirim.
- Pilihan yang sudah ditulis sebagai tertutup akan dipertahankan, tidak akan dibuka kembali hanya karena default terbuka kali ini. File persetujuan yang tidak terbaca juga tidak dianggap sebagai pembukaan baru.
- Saat potongan terbuka dan video lengkap tertutup, latar belakang mengunggah potongan yang dienkoding ulang, tidak kembali ke video lengkap, juga tidak mengirim teks subtitle. Ketika pengguna membuka video lengkap, video diunggah sesuai file asli, tidak dienkoding ulang. Menutup saklar total akan membatalkan unggahan yang belum selesai. Ketika hanya mematikan satu jenis materi, membatalkan antrian yang mengandung materi jenis tersebut, tidak membatalkan proyek hanya dengan daftar yang sudah disamarkan.
- Ketika pengguna mengimpor dengan URL, diagnostik hanya menyertakan URL sumber yang sudah dibersihkan, tidak mengunggah video yang diunduh, potongan pendek, atau video lengkap, juga tidak melakukan enkoding untuk diagnostik. File lokal masih mengikuti aturan potongan pendek di atas. Ketika tidak dapat diketahui apakah URL atau file lokal, tidak otomatis mengunggah materi. Layanan diagnostik tidak akan membuka atau meminta URL ini.
-"Submit Diagnosis" di kartu kegagalan masih terlebih dahulu menampilkan field yang akan dikirim, checkbox materi default tidak dicentang.
- Menutup pengaturan akan menghentikan unggahan baru, membatalkan antrian, dan sebisa mungkin menghentikan unggahan yang sedang berjalan. Setelah dibatalkan, tidak akan meminta izin unggah baru.
- Setelah konfirmasi penghapusan atau pembatalan, akan menghapus `excerpts/<id>` milik diagnostik tersebut. Saat penghapusan jauh sudah dikonfirmasi, atau tidak pernah memerlukan penghapusan jauh, sekaligus menghapus token kemampuan dan kredensial pemulihan. Saat penghapusan jauh masih perlu retry, kedua kredensial tetap disimpan. Video asli di proyek tidak dihapus.
- Diagnostik yang sudah diunggah dihapus secara otomatis oleh server setelah 14 hari. Pengguna tidak perlu menghapus sendiri.
- Ketika pengguna memilih menyimpan ke lokal, tidak melalui unggahan. Ketika jaringan gagal, submit yang sama dapat diubah ke lokal. Ekspor lokal bukan jalur utama.

## Yang Tidak Akan Dikirim

Kunci API, Authorization, password, cookie, jalur pribadi, nama proyek, teks transkripsi, direktori log asli, `settings.json`, database. URL sumber hanya menyertakan alamat publik yang sudah dibersihkan, dapat membawa parameter query seperti nomor video umum; kunci, tanda tangan, jalur lokal, dan informasi akun tidak akan dikirim. Log hanya menyertakan baris yang dapat diformat dan kalimat pendek yang sudah disamarkan.

Materi hanya dari `raw/input.*` dan `input.srt` yang sudah ada di proyek tersebut. Symbolic link dan jalur yang keluar dari direktori proyek akan ditolak.

## Hubungan dengan Server

Sumber daya yang sudah dibuat:

- Worker `autoclip-diagnostics-api`: `https://autoclip-diagnostics-api.autoclip-val-3f71ee83.workers.dev`
- Bucket privat `autoclip-diagnostics`, terikat `DIAGNOSTICS_BUCKET`
- D1 `autoclip-diagnostics-meta`, id `91ac62f9-8b47-4f88-af93-08c2706caace`, terikat `DIAGNOSTICS_DB`

Tidak menggunakan bucket `autoclip-media` yang sudah ada. Template dan penjelasan batas ada di `services/diagnostics-api/README.md`.

Prioritas alamat desktop: variabel lingkungan `AUTOCLIP_DIAGNOSTICS_ENDPOINT`, lalu `diagnostics/endpoint.json` di direktori data, akhirnya alamat bawaan di atas. Lingkungan kosong atau nilai file kosong tidak akan mematikan alamat bawaan.

Batas yang sudah diimplementasikan: daftar 256KB, subtitle 2MB, potongan 200MB, video lengkap 2GB, yang sudah disimpan 4GiB, dalam transit 2GiB, disimpan 14 hari, multipart yang belum selesai dibatalkan setelah 1 hari. Lapisan gratis akun 10GB·bulan bukan batas pengeluaran kaku.

## Tingkat Kesuksesan

Jumlah diagnostik bukan pembilang, juga bukan penyebut. Penyebut tetap attempt di `docs/analytics/success_rate.sql`.
