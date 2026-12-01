# Panduan Manager Bilibili

## Ringkasan Fitur

Fitur manajer Bilibili baru dirancang untuk pengguna pemula, menyediakan pengalaman manajemen akun dan submit yang paling sederhana dan intuitif.

## Fitur Utama

### 1. Manajemen Akun
- **Tambah Akun**: Mendukung impor Cookie, aman dan terpercaya
- **Dukungan Multi-Akun**: Dapat menambahkan beberapa akun Bilibili
- **Status Akun**: Menampilkan kesehatan akun secara real-time
- **Hapus Cepat**: Hapus akun yang tidak diperlukan dalam satu klik

### 2. Submit Clip
- **Submit Detail Clip**: Submit langsung dari halaman detail clip
- **Submit Batch**: Mendukung upload beberapa clip secara bersamaan
- **Pilihan Akun**: Pilih akun submit secara fleksibel
- **Pengaturan Kategori**: Mendukung semua kategori Bilibili

## Alur Penggunaan

### Langkah Pertama: Tambah Akun Bilibili

1. **Masuk ke Halaman Pengaturan**
   - Klik navigasi kiri "Pengaturan"
   - Pilih tab "Manajemen Akun Bilibili"

2. **Tambah Akun**
   - Klik tombol "Kelola Akun Bilibili"
   - Pilih tab "Manajemen Akun"
   - Klik tombol "Tambah Akun"

3. **Dapatkan Cookie**
   - Buka situs Bilibili dan login
   - Tekan F12 untuk membuka developer tools
   - Klik tab Network
   - Refresh halaman
   - Temukan permintaan apa saja, klik untuk lihat
   - Di Request Headers temukan field Cookie
   - Copy nilai Cookie (tidak termasuk prefix "Cookie: ")

4. **Impor Akun**
   - Isi nama akun (untuk identifikasi)
   - Paste konten Cookie
   - Klik "Tambah Akun"

### Langkah Kedua: Submit Clip

1. **Pilih Clip**
   - Masuk ke halaman detail proyek
   - Temukan clip yang akan disubmit
   - Klik tombol "Submit" di kartu clip

2. **Konfigurasi Info Submit**
   - Pilih akun Bilibili yang akan digunakan
   - Pilih kategori video
   - Isi judul video
   - Tambahkan deskripsi dan tag (opsional)

3. **Mulai Submit**
   - Klik tombol "Mulai Submit"
   - Sistem akan memproses submit di latar belakang
   - Setelah submit selesai akan menampilkan notifikasi sukses

## Tips Penggunaan

### Tips Mendapatkan Cookie
- **Browser Direkomendasikan**: Chrome, Edge, Firefox
- **Lokasi**: Developer Tools → Network → Permintaan apa saja → Request Headers
- **Format**: String Cookie lengkap, dipisahkan titik koma
- **Masa Berlaku**: Cookie biasanya berlaku 7-30 hari, perlu diperbarui setelah expired

### Tips Manajemen Akun
- **Pengaturan Nama**: Gunakan nama bermakna, seperti "Akun Utama" "Akun Cadangan"
- **Cek Rutin**: Disarankan cek status akun secara rutin, perbarui Cookie expired tepat waktu
- **Strategi Multi-Akun**: Dapat set akun dengan fungsi berbeda, seperti "Akun Tes" "Akun Formal"

### Tips Optimasi Submit
- **Optimasi Judul**: Gunakan judul menarik, hindari terlalu panjang
- **Pilihan Kategori**: Pilih kategori yang sesuai, tingkatkan efek rekomendasi
- **Pengaturan Tag**: Tambahkan tag terkait, tingkatkan eksposur
- **Submit Batch**: Untuk beberapa clip terkait, dapat submit batch

## Catatan Penting

### Peringatan Keamanan
- **Keamanan Cookie**: Cookie berisi info login, jaga dengan baik
- **Keamanan Akun**: Jangan login di perangkat publik
- **Perbarui Rutin**: Disarankan rutin perbarui Cookie, hindari expired

### Batasan Penggunaan
- **Batas Upload**: Patuhi aturan dan batasan upload Bilibili
- **Norma Konten**: Pastikan konten sesuai norma komunitas Bilibili
- **Kontrol Frekuensi**: Hindari submit terlalu sering, hindari trigger risk control

### Pemecahan Masalah
- **Cookie Tidak Valid**: Cek format dan masa berlaku Cookie
- **Upload Gagal**: Cek koneksi jaringan dan status akun
- **Kategori Salah**: Pastikan ID kategori benar

## Penjelasan Teknis

### Login yang Didukung
- **Impor Cookie** (Direkomendasikan): Paling aman, tidak akan trigger risk control
- **Login Username/Password**: Cara tradisional, mungkin ada captcha
- **Login Scan QR**: Memerlukan APP Bilibili, mungkin trigger risk control

### Mekanisme Upload
- **Panggilan API Langsung**: Menggunakan API resmi Bilibili, stabil dan terpercaya
- **Upload Segmen**: Mendukung upload file besar secara segmen
- **Mekanisme Retry**: Otomatis retry upload yang gagal
- **Pelacakan Progres**: Tampilkan progres upload secara real-time

## Dukungan Teknis

Jika mengalami masalah, dapat:
1. Cek log sistem untuk info error detail
2. Cek koneksi jaringan dan status akun
3. Dapatkan Cookie ulang dan perbarui akun
4. Hubungi dukungan teknis untuk bantuan

---

*Terakhir diperbarui: Desember 2024*
