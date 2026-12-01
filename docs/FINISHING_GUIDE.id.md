# Panduan Penggunaan Pengemasan Video

Fase pertama mendukung enam template pengemasan judul pembuka, langsung beroperasi di halaman edit video hasil AutoClip.

## Dari Draf ke Video Hasil

1. Buka draf video hasil, tentukan terlebih dahulu batas waktu shot, urutan, dan framing. Promosi portrait dapat klik "Terapkan Rekomendasi Portrait", lalu sesuaikan framing kiri-kanan, periksa karakter dan HUD.
2. Isi "Teks Pembuka", dapat enter manual. Pilih Comic Impact, Fluorescent Challenge, Competitive Diagonal, Pixel Arcade, Minimalis Besar, atau Kartu Subtitle Frosted. Kartu menggunakan gambar desain untuk membantu memilih gaya, tata letak teks aktual ditampilkan di kiri.
3. Buka "Sesuaikan Gaya Teks", atur warna penekanan, ukuran, posisi sesuai kebutuhan; pertahankan "Versi Optimasi Pertama" saja. Draf lama dapat tetap seperti semula, atau dapat ditingkatkan secara aktif. Pixel dan Frosted tidak menyediakan tombol animasi perpindahan.
4. Pilih bahasa teks output, tentukan apakah mempertahankan suara asli, membakar subtitle yang sudah ada. Setelah memilih bahasa terjemahan, teks akan diterjemahkan saat rendering, memerlukan konfigurasi model teks yang tersedia. Tanpa subtitle asli tidak akan secara otomatis menghasilkan subtitle.
5. Simpan dan klik "Render Pratinjau", putar hasil actual lengkap; periksa judul, subtitle, framing subjek, suara, dan titik potongan shot. Setelah modifikasi perlu render ulang.
6. Klik "Ekspor Video Hasil", konfirmasi pengemasan, rasio, bahasa, suara asli, dan subtitle. Setelah tugas selesai unduh MP4. Output yang ada tetap di catatan ekspor; untuk mempertahankan bahasa atau pembuka berbeda, dapat "Simpan sebagai Versi Baru".

Teks pembuka hanya ditampilkan di **shot pertama maksimal 4 detik**, tidak berlanjut antar shot; kosong berarti tidak ditambahkan. Gambar pilihan template adalah referensi desain, pratinjau video asli adalah referensi komposisi, pada akhirnya mengikuti "hasil render aktual".

## Cara Memilih 6 Template

| Template | Ekspresi Visual yang Cocok |
| --- | --- |
| Comic Impact | Pembuka kuat untuk petualangan, twist, tantangan |
| Fluorescent Challenge | Menonjolkan satu tantangan atau hasil |
| Competitive Diagonal | Konfrontasi, operasi, suasana kompetitif |
| Pixel Arcade | Retro, arcade, suasana game santai |
| Minimalis Besar | Menyampaikan informasi langsung dengan teks besar yang jelas |
| Kartu Subtitle Frosted | Informasi lebih banyak, menginginkan visual lebih restrained |

Ini adalah Kegunaan visual, tidak mewakili jaminan kinerja iklan. Template tidak secara otomatis membedakan gameplay asli/palsu atau mengidentifikasi semua HUD, perlu ditinjau satu per satu.

## Kasus Umum

- **Masih ada margin**: Periksa apakah "Framing" adalah "Framing Layar Penuh"; rasio 9:16 hanya menentukan ukuran video hasil.
- **Judul terlalu panjang**: Perpendek teks atau enter manual, maksimal tiga baris. Panjang mungkin berubah setelah terjemahan, render ulang untuk konfirmasi.
- **Judul menghilang lebih awal**: Saat shot pertama kurang dari 4 detik, pembuka berakhir dengan shot tersebut; dapat menyesuaikan panjang shot pertama.
- **Subtitle atau suara asli tidak muncul**: Lihat petunjuk hasil ekspor. Tanpa subtitle/track audio yang tersedia di materi sumber, tidak akan mengisi kekosongan.
- **Pratinjau teks gagal**: Klik "Coba Lagi"; gagal rendering mempertahankan draf dan video hasil lama, dapat melihat alasan sebelum ekspor.
- **Menginginkan perubahan warna per kata**: Fase pertama tidak menyediakan karaoke atau animasi per karakter, telah dimasukkan ke jadwal berikutnya.
