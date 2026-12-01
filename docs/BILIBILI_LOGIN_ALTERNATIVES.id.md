# Panduan Alternatif Login Bilibili

## Latar Belakang Masalah

Metode login scan mudah memicu mekanisme kontrol risiko Bilibili, menyebabkan login gagal atau akun dibatasi. Untuk mengatasi masalah ini, kami menyediakan berbagai metode login alternatif.

## Metode Login yang Didukung

### 1. Login Impor Cookie ⭐⭐⭐⭐⭐ (Direkomendasikan)

**Keuntungan:**
- Tidak memicu kontrol risiko Bilibili
- Tingkat keberhasilan login tinggi
- Operasi sederhana
- Keamanan baik (penyimpanan terenkripsi lokal)

**Kekurangan:**
- Perlu mendapatkan Cookie secara manual
- Cookie memiliki masa berlaku, perlu diperbarui secara teratur

**Skenario Penggunaan:**
- Penggunaan sehari-hari
- Manajemen akun batch
- Kebutuhan menghindari kontrol risiko

**Cara Penggunaan:**
1. Login Bilibili di browser
2. Tekan F12 untuk membuka developer tools
3. Beralih ke tab Network
4. Refresh halaman, temukan permintaan apa saja
5. Salin nilai field Cookie dari header permintaan
6. Tempel ke kotak input Cookie di AutoClip

### 2. Login Akun dan Password ⭐⭐⭐

**Keuntungan:**
- Operasi intuitif
- Tidak memerlukan alat tambahan

**Kekurangan:**
- Mungkin perlu menangani captcha
- Ada risiko memicu kontrol risiko
- Perlu memasukkan informasi sensitif

**Skenario Penggunaan:**
- Login pertama pengguna baru
- Situasi tidak dapat mendapatkan Cookie

**Cara Penggunaan:**
1. Masukkan nama pengguna/nomor ponsel Bilibili
2. Masukkan password
3. Atur nama panggilan
4. Klik Login

### 3. Login Scan QR ⭐⭐

**Keuntungan:**
- Operasi sederhana
- Tidak perlu memasukkan password

**Kekurangan:**
- Mudah memicu kontrol risiko Bilibili
- Tingkat keberhasilan rendah
- Memerlukan APP Bilibili di ponsel

**Skenario Penggunaan:**
- Pengujian sementara
- Situasi semua metode lain tidak tersedia

**Cara Penggunaan:**
1. Klik "Mulai Login Scan QR"
2. Gunakan APP Bilibili untuk scan kode QR
3. Konfirmasi login di APP

### 4. Login Pihak Ketiga ⭐⭐

**Keuntungan:**
- Tidak perlu password akun Bilibili
- Cukup aman

**Kekurangan:**
- Memerlukan akun pihak ketiga
- Alur kompleks
- Dukungan terbatas

**Skenario Penggunaan:**
- Pengguna dengan akun WeChat/QQ
- Situasi tidak ingin menggunakan password akun Bilibili

## Strategi Penggunaan yang Direkomendasikan

### Rekomendasi Penggunaan Sehari-hari
1. **Prioritas: Impor Cookie**
   - Metode paling stabil dan andal
   - Tidak memicu kontrol risiko
   - Disarankan perbarui Cookie secara teratur

2. **Cadangan: Login Akun dan Password**
   - Gunakan saat Cookie kadaluarsa
   - Perhatikan penanganan captcha

### Manajemen Akun Batch
- Gunakan metode impor Cookie secara seragam
- Buat mekanisme pembaruan Cookie
- Periksa status akun secara teratur

### Panduan Pengguna Baru
1. Berikan tutorial perolehan Cookie yang detail
2. Buat panduan operasi visual
3. Sediakan fungsi salin satu klik

## Catatan Keamanan

### Keamanan Cookie
- Cookie berisi kredensial login, jaga dengan baik
- Jangan bagikan kepada orang lain
- Ganti Cookie secara teratur
- Hapus segera setelah selesai digunakan

### Keamanan Akun
- Jangan login di perangkat publik
- Periksa status akun secara teratur
- Tangani anomali segera saat ditemukan

## Implementasi Teknis

### API Backend
```python
# Validasi Cookie
async def validate_bilibili_cookies(cookies: dict) -> dict:
    """Validasi validitas Cookie Bilibili"""
    # Akses API informasi pengguna menggunakan Cookie
    # Kembalikan hasil validasi dan informasi pengguna

# Login akun dan password
async def bilibili_password_login(username: str, password: str) -> dict:
    """Login akun dan password Bilibili"""
    # Tangani captcha dan alur login
    # Kembalikan hasil login
```

### Komponen Frontend
```typescript
// Dukungan berbagai metode login
const loginMethods = [
  { id: 'cookie', name: 'Impor Cookie', recommended: true },
  { id: 'password', name: 'Akun dan Password', recommended: true },
  { id: 'qr', name: 'Login Scan QR', recommended: false },
  { id: 'wechat', name: 'Login WeChat', recommended: false },
  { id: 'qq', name: 'Login QQ', recommended: false }
]
```

## Pemecahan Masalah

### Masalah Umum

1. **Cookie Tidak Valid**
   - Periksa apakah Cookie kadaluarsa
   - Pastikan format Cookie benar
   - Dapatkan Cookie ulang

2. **Login Akun dan Password Gagal**
   - Periksa kebenaran nama pengguna dan password
   - Konfirmasi apakah captcha diperlukan
   - Coba gunakan impor Cookie

3. **Login Scan QR Timeout**
   - Periksa koneksi jaringan
   - Konfirmasi versi APP Bilibili
   - Coba metode login lain

### Metode Debug
1. Periksa informasi error di konsol browser
2. Periksa status permintaan jaringan
3. Periksa log backend
4. Gunakan developer tools untuk analisis

## Log Pembaruan

### v1.0.0
- Tambahkan login impor Cookie
- Tambahkan login akun dan password
- Optimasi alur login scan QR
- Tambahkan antarmuka pemilihan metode login

### Rencana Selanjutnya
- Tambahkan fungsi pembaruan Cookie otomatis
- Dukungan lebih banyak login pihak ketiga
- Optimasi pengalaman pengguna
- Tingkatkan keamanan

## Dokumen Terkait

- [Tutorial Perolehan Cookie Detail](./COOKIE_GETTING_GUIDE.md)
- [Dokumen API Bilibili](./BILIBILI_API_DOCS.md)
- [Praktik Keamanan Terbaik](./SECURITY_BEST_PRACTICES.md)
