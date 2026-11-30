# Panduan Pemakaian Halaman Status Publikasi

## Ringkasan Fitur

Halaman status publikasi adalah antarmuka yang khusus untuk melihat dan mengelola tugas publikasi Bilibili, menyediakan fungsi pemantauan dan manajemen tugas yang lengkap.

## Akses Halaman

- **URL**: `http://localhost:3000/upload-status`
- **Navigasi**: klik tombol "Status Publikasi" di bilah navigasi atas

## Fungsi Utama

### 1. Tampilan Daftar Tugas

Halaman menampilkan semua tugas publikasi dalam bentuk tabel, berisi informasi berikut:

- **ID Tugas**: pengidentifikasi unik
- **Judul**: judul video yang dipublikasikan
- **Akun Publikasi**: akun Bilibili yang dipakai (menampilkan nama panggilan dan nama pengguna)
- **Kategori**: informasi kategori publikasi
- **Status**: status saat ini tugas (menunggu/berjalan/berhasil/gagal/dibatalkan)
- **Progres**: bilah progres unggahan (0-100%)
- **Ukuran File**: ukuran file video
- **Waktu Dibuat**: waktu pembuatan tugas

### 2. Informasi Statistik

Bagian atas halaman menampilkan kartu statistik:

- **Jumlah Tugas Total**: total semua tugas publikasi
- **Berhasil**: jumlah tugas yang berhasil selesai
- **Gagal**: jumlah tugas yang gagal
- **Berjalan**: jumlah tugas yang sedang diproses atau menunggu

### 3. Operasi Manajemen Tugas

Tiap tugas mendukung operasi berikut:

#### Lihat Detail
- Klik tombol "Detail" untuk melihat informasi lengkap tugas
- Termasuk ID tugas, status, informasi akun, informasi proyek, progres, informasi file, nomor BV/nomor AV, dll.
- Menampilkan informasi error (jika ada)

#### Ulangi Tugas
- Tombol "Ulangi" hanya ditampilkan untuk tugas berstatus gagal
- Setelah diklik, tugas diajukan ulang ke antrean
- Membutuhkan konfirmasi operasi

#### Batalkan Tugas
- Tombol "Batalkan" hanya ditampilkan untuk tugas berstatus menunggu atau berjalan
- Setelah diklik, eksekusi tugas dihentikan
- Membutuhkan konfirmasi operasi

### 4. Penyegaran Otomatis

- Halaman menyegarkan data otomatis tiap 30 detik
- Klik manual tombol "Segarkan" untuk memperbarui segera
- Menampilkan perubahan status tugas secara real-time

## Penjelasan Status

### Status Tugas

| Status | Ikon | Penjelasan | Operasi yang Dapat Dilakukan |
|------|------|------|------------|
| Menunggu | ⏰ | Tugas sudah dibuat, menunggu diproses | Lihat detail, batalkan |
| Berjalan | ▶️ | Tugas sedang dieksekusi | Lihat detail, batalkan |
| Berhasil | ✅ | Tugas berhasil selesai | Lihat detail |
| Selesai | ✅ | Tugas selesai (sama dengan berhasil) | Lihat detail |
| Gagal | ❌ | Eksekusi tugas gagal | Lihat detail, ulangi |
| Dibatalkan | ⏹️ | Tugas dibatalkan | Lihat detail |

### Tampilan Progres

- **0%**: tugas belum mulai atau baru mulai
- **1-99%**: tugas berjalan, menampilkan progres aktual
- **100%**: tugas selesai
- **Abnormal**: status gagal menampilkan bilah progres merah

## Fitur Teknis

### Desain Responsif
- Mendukung berbagai ukuran layar
- Tabel mendukung gulir horizontal
- Ramah perangkat seluler

### Optimasi Kinerja
- Tampilan berpaginasi, default 20 item per halaman
- Mendukung lompatan cepat dan penyesuaian ukuran halaman
- Penyegaran otomatis menghindari permintaan yang sering

### Pengalaman Pengguna
- Penanda dan ikon status yang jelas
- Petunjuk konfirmasi operasi yang rinci
- Tampilan informasi error yang ramah
- Pembaruan status real-time

## Skenario Pemakaian

### 1. Memantau Progres Publikasi
- Melihat status real-time semua tugas publikasi
- Memahami progres eksekusi tugas
- Mendeteksi situasi abnormal tepat waktu

### 2. Mengelola Tugas Publikasi
- Mengulang tugas yang gagal
- Membatalkan tugas yang tidak diperlukan
- Melihat informasi eksekusi yang rinci

### 3. Pemecahan Masalah
- Melihat informasi error untuk melokalisasi masalah
- Menganalisis riwayat eksekusi tugas
- Mengoptimasi strategi publikasi

## Hal yang Perlu Diperhatikan

1. **Koneksi Jaringan**: pastikan layanan frontend dan backend berjalan normal
2. **Manajemen Wewenang**: hanya admin yang dapat melakukan operasi ulang dan batalkan
3. **Penyegaran Data**: halaman menyegarkan otomatis, tidak perlu menyegarkan browser manual
4. **Status Tugas**: perubahan status tugas mungkin ada penundaan, harap bersabar menunggu

## Pemecahan Gangguan

### Halaman Tidak Dapat Diakses
- Periksa apakah layanan frontend berjalan di port 3000
- Pastikan konfigurasi rute benar

### Data Tidak Ditampilkan
- Periksa apakah layanan API backend normal
- Pastikan koneksi database normal
- Lihat informasi error di konsol browser

### Operasi Gagal
- Periksa koneksi jaringan
- Pastikan status layanan backend
- Lihat petunjuk informasi error

## Catatan Perubahan

- **v1.0.0** (2025-09-11): rilis versi awal
  - Tampilan daftar tugas dasar
  - Fungsi manajemen status dan operasi
  - Mekanisme penyegaran otomatis
  - Desain responsif
