# Konfigurasi Ber tanda Tangan untuk Promosi Sponsor

Ini adalah catatan rilis untuk maintainer, bukan layanan yang sudah online. Klien default tidak meminta alamat apa pun.

## Klien yang Sudah Rilis

Katalog penyedia v1.5.8 dan RC saat ini (`8fb72a745d8080225e371d60ee325f5431b6e195`) semuanya hanya membaca `backend/presets/provider_presets.json` di dalam paket instalasi. `backend/core/provider_presets.py` menyatakan pengambilan jarak jauh berada di luar cakupan pemuat katalog. Saklar fitur hanya mengendalikan fitur eksperimen, tidak mengubah daftar sponsor, urutan, atau item default.

Jadi v1.5.8 terinstal tidak dapat memakai konfigurasi baru ini. Agar pengguna melihat promosi jarak jauh, diperlukan satu upgrade yang membawa klien tersebut. Jangan mengharapkan versi lama mengubah sendiri.

## Apa yang Dapat Diubah Konfigurasi Ini

Hanya mengubah tampilan di pemilih pengguna baru:

- Nama dan urutan sponsor bawaan yang dipromosikan paket instalasi saat ini (`apimart`)
- `api88` dan `infistar` tidak ada di promosi paket instalasi, README, atau pilihan default. Klien tetap mempercayai host pendaftaran asal mereka (`88api.ai`, `www.infistar.cc`). Tanda tangan valid dengan urutan lebih tinggi dapat memasukkan kembali salah satunya ke pemilih berdasarkan host ini, menyusun ulang, atau menetapkannya sebagai default, kemudian menarik kembali menjadi netral dengan urutan lebih tinggi. Penyedia tidak dikenal dan host pendaftaran baru semuanya ditolak
- Notifikasi status penyedia tersimpan, termasuk `infistar` dan `api88` yang saat ini tidak dipromosikan
- Mana yang direkomendasikan sebagai default pengguna baru
- Status: `healthy`, `fault`, `out_of_service`
- Notifikasi singkat dalam delapan bahasa antarmuka
- Pembagian bahasa opsional (`locales`): membatasi seorang sponsor hanya masuk rekomendasi pengguna baru di bahasa antarmuka tertentu (mis. `["zh"]` vs `["en", "ja", "ko", "es", "fr", "pt", "ru"]`); mengizinkan tiap kelompok bahasa menentukan sendiri satu `new_user_default: true`, tetapi dalam bahasa yang sama mana pun maksimal hanya ada satu item default
- Tautan pendaftaran di bawah nama host pendaftaran yang sama (`register_url` atau pemetaan `register_urls` per bahasa, dengan validasi HTTPS dan hostname yang dipercayai yang sama ketat)

`out_of_service` hanya disembunyikan dari pemilih pengguna baru. `fault` tetap ditampilkan, beserta notifikasi.

Tidak dapat mengubah penyedia tersimpan, kunci, alamat antarmuka, proyek, juga tidak dapat mengubah routing model, tugas analisis, atau memperkenalkan antarmuka yang tidak ada di katalog.

## Batas Kepercayaan

Kunci publik dan URL hanya tertulis di `backend/presets/sponsor_promo_config.json` paket instalasi. File jarak jauh tidak dapat mengganti dua item ini. Ketika salah satu dari tiga (`enabled`, URL `https`, kunci publik 32 byte) hilang, klien tidak memulai permintaan, pemilih memakai urutan di paket instalasi.

Repositori saat ini sudah menunjuk ke alamat distribusi statis Cloudflare Worker independen (terisolasi sepenuhnya dari layanan diagnostik); kunci publik tertulis di `backend/presets/sponsor_promo_config.json`; kunci privat hanya disimpan di luar repositori pada mesin maintainer dan dibackup ke pengelola kata sandi. Kunci untuk tes masih dibuat sementara di proses tes, tidak menyentuh kunci privat produksi.

Alamat file statis produksi:

- `v1` (kompatibel dengan klien existing seperti v1.6.0): `https://autoclip-sponsor-promo.autoclip-val-3f71ee83.workers.dev/sponsor-promo.json` (cadangan cermin dalam negeri: `https://autoclip-config-1311545920.cos.ap-shanghai.myqcloud.com/sponsor-promo.json`)
- `v2` (mendukung pengiriman dinamis ber tanda tangan untuk penyedia kompatibel OpenAI baru; ketika alamat utama tidak terjangkau, kembali berurutan ke cermin cadangan dalam negeri lalu kembali ke `v1`): `https://autoclip-sponsor-promo.autoclip-val-3f71ee83.workers.dev/sponsor-promo-v2.json` (cadangan cermin dalam negeri: `https://autoclip-config-1311545920.cos.ap-shanghai.myqcloud.com/sponsor-promo-v2.json`)

Seluruh alamat utama/cadangan berbagi satu kunci publik Ed25519 yang dikemas dan watermark `sequence` yang meningkat; cermin hanya menangani distribusi statis, tidak dapat menghindari verifikasi tanda tangan atau menurunkan versi.

Hanya letakkan JSON ber tanda tangan statis. Tanda tangan ada di dalam file, tidak mengikuti pengalihan. TLS menangani transmisi, Ed25519 menangani konten. Kunci privat tetap di pengelola kata sandi maintainer sendiri, tidak masuk repositori, tidak masuk klien, tidak masuk log.

## `v2` Pembaruan Dinamis Penyedia Kompatibel OpenAI (Tanpa Rilis)

Mulai dari klien yang mendukung `autoclip.sponsor-promo/v2`, beban ber tanda tangan dapat membawa tambahan array `providers` (maksimal 16 item), menyatakan dinamis penyedia kompatibel OpenAI baru, dan langsung menyusun slot rekomendasi, pembagian bahasa, dan item default di `sponsors` pada beban ber tanda tangan yang sama:

- **Batas keamanan**: `id` dinamis tidak boleh sama nama dengan penyedia bawaan (tidak dapat membajak/menimpa preset bawaan apa pun); `base_url`, `register_url`, `docs_url`, dan `icon_url` opsional harus berupa domain publik `https://` (menolak IP internal, `localhost`, kredensial, dan akhiran `/chat/completions`); koneksi pengguna tersimpan, kunci, alamat antarmuka, dan tugas yang sedang berjalan tidak terpengaruh.
- **Cara persistensi**: setelah pengguna menghubungkan penyedia dinamis, disimpan ke disk sebagai koneksi kompatibel OpenAI standar (`provider: "compatible"` + `base_url` + `api_key`), sehingga kemudian bahkan jika offline atau promosi ditarik dari cloud, tetap dapat digunakan normal.
- **Kompatibilitas turun**: klien versi lama (mis. `v1.6.0`) terus membaca `sponsor-promo.json` (`v1`), tidak akan menolak karena field baru atau penyedia baru di `v2`.

## Tanda Tangan dan Rollback

```bash
python scripts/sponsor_promo_sign.py generate --private-key ~/secrets/autoclip-sponsor.pem
python scripts/sponsor_promo_sign.py sign --private-key ~/secrets/autoclip-sponsor.pem \
  --payload promo.json --out envelope.json
```

Perintah pertama membuat kunci privat dengan `O_CREAT|O_EXCL` dan `0600`, menolak file yang sudah ada dan simbolik link. Kunci privat hanya diletakkan di direktori di luar repositori, dan di-backup terpisah ke pengelola kata sandi. Rotasi kunci publik harus mengeluarkan versi klien baru: kunci publik di paket instalasi adalah akar kepercayaan, file jarak jauh tidak dapat mengganti kunci. Jika kunci privat bocor, hentikan penggunaan untuk menandatangani, naikkan `min_sequence` di atas urutan tertinggi yang sudah dikeluarkan, dan ganti dengan kunci publik baru di versi klien berikutnya. Jangan menghasilkan kunci privat produksi di repositori atau CI.

`sequence` harus lebih besar dari urutan tertinggi yang sudah diterima klien. Urutan yang sama hanya digunakan untuk menulis ulang file status rusak ketika tanda tangan dan ringkasan konten identik sempurna dengan yang sudah diterima; mengganti konten dengan urutan sama akan ditolak. Urutan yang lebih rendah semuanya ditolak.

Untuk menarik konfigurasi rusak, terbitkan ulang konten sebelumnya dengan urutan baru yang lebih tinggi. Riwayat aman lebih dahulu ditulis ke `sponsor-promo-checkpoint.json`, lalu file utama dan cadangan. Setiap file lebih dahulu `fsync` file lalu ganti, kemudian `fsync` direktori. Kadaluwarsa tampilan tidak akan mengosongkan riwayat menjadi 0, juga tidak akan menampilkan konten kadaluwarsa. Ketika file utama hilang, pakai checkpoint atau cadangan yang selaras dengannya; tidak menganggap watermark sebagai 0. Cadangan yang lebih lama tidak dapat menurunkan watermark yang sudah terkirim, dan tidak dapat karenanya menerima urutan di antara keduanya. Ketika checkpoint, file utama, dan cadangan semuanya rusak atau tidak dapat dibaca, tolak promosi baru daripada mulai ulang dari 0. Jika tiga file beserta checkpoint dihapus bersama, tidak dapat dibedakan dari tidak pernah ditulis; ini bukan akar kepercayaan disk. `fault` masih dapat muncul di rekomendasi pengguna baru dan mempertahankan notifikasi. `out_of_service` dan sponsor yang dihapus dari daftar rekomendasi tidak lagi masuk rekomendasi pengguna baru; koneksi tersimpan masih dapat diedit.

Instalasi baru yang belum punya cache, penyerang yang dapat mengganti file statis, masih mungkin membuatnya pertama kali mendapatkan file yang lama tetapi ber tanda tangan valid. Versi klien berikutnya menaikkan `min_sequence` di atas urutan yang rusak, dapat menyegel mati file-file lama itu dari sisi paket instalasi.

Kadaluwarsa, tanda tangan salah, versi tidak di antara `min_app`/`max_app`, melebihi batas, bukan 200, terjadi pengalihan — semuanya membuang respons ini. Masih ada hasil sukses terakhir yang belum kadaluwarsa, terus menggunakannya; selain itu kembali ke urutan paket instalasi.

Sisi desktop meminta `GET /settings/sponsor-promo` setelah mulai, saat membuka pengaturan, dan pada siklus menganggur (default 6 jam). Permintaan ini lebih dahulu mengembalikan konten yang sudah diterima saat ini. Ketika hasil masih pending, antarmuka saat ini mempertahankan satu `after` + `wait` (pelayan menunggu maksimal 3 detik). Balikan terlalu cepat, tunggu 250 milidetik lalu tanya lagi, menghindari putaran kosong. Hanya satu penantian pada satu waktu; host dilepas, berhenti. Ketika tugas produksi menduduki, tidak memulai permintaan jaringan luar; tugas terakhir berakhir akan menarik tambahan sendiri, antarmuka yang sedang ditampilkan melihat hasil di penantian berikutnya, tidak perlu dibuka ulang, juga tidak perlu menunggu 6 jam. Ketika belum dikonfigurasi, permintaan ini hanya mengembalikan urutan paket instalasi, tidak mengakses jaringan luar. Notifikasi mempertahankan seluruh bahasa; antarmuka menampilkan sesuai bahasa saat ini. `fault` dan `out_of_service` ditampilkan di analisis, gambar, sampul, dan transkripsi cloud yang benar-benar diaktifkan; tidak mengubah kunci, alamat, atau tugas yang sedang berjalan. `out_of_service` tidak lagi muncul di entri rekomendasi atau pendaftaran. `api88` dan `infistar` dapat muncul di status. Paket instalasi default tidak mempromosikan mereka; hanya urutan lebih tinggi, dan host pendaftaran masih yang semula dipercayai, dapat mengembalikannya ke promosi, lalu menariknya lagi. Kunci, alamat antarmuka, dan tugas tersimpan tidak diubah.
