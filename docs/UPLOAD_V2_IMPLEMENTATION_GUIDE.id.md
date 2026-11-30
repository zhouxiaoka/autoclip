# Panduan Implementasi Fitur Unggah Konten v2.0

## Ringkasan

Berdasarkan pendekatan proyek [biliup-rs](https://github.com/biliup/biliup-rs), kami telah mengembangkan ulang fitur unggah konten Bilibili, mendukung berbagai jalur unggah, pemilihan jalur cerdas, dan penanganan kesalahan yang lengkap.

## Fitur Baru

### 🚀 Fitur Inti
- **Berbagai jalur unggah**: mendukung jalur bda2, qn, alia, bldsa, tx, txa, bda, dan lain-lain
- **Pemilihan jalur cerdas**: otomatis mengukur kecepatan untuk memilih jalur unggah terbaik
- **Unggah perpotongan**: mendukung unggah file besar perpotongan, meningkatkan kestabilan
- **Penanganan kesalahan lengkap**: informasi kesalahan terperinci dan mekanisme coba ulang
- **Pelacakan progres**: progres unggah real-time dan pembaruan status

### 🔧 Peningkatan Teknis
- **Berdasarkan biliup-rs**: mengambil alur implementasi yang matang
- **Pemrosesan asinkron**: alur unggah asinkron lengkap
- **Manajemen Cookie**: memperbaiki sistem enkripsi, mendukung format kunci yang benar
- **Kecocokan API**: sepenuhnya kompatibel dengan sistem yang ada

## Arsitektur Implementasi

### Struktur File
```
backend/services/
├── bilibili_service.py          # Layanan awal (sudah diperbarui)
├── bilibili_upload_v2.py        # Implementasi unggah v2.0 baru
└── bilibili_service_backup.py   # File cadangan
```

### Kelas Inti
- `BilibiliUploaderV2`: pengunggah inti, menangani logika unggah spesifik
- `BilibiliUploadServiceV2`: layanan unggah, mengelola alur dan status unggah

## Langkah Penggunaan

### 1. Impor Ulang Cookie

Karena sistem enkripsi sudah diperbarui, perlu mengimpor ulang Cookie Bilibili:

1. **Dapatkan Cookie**:
   - Masuk ke versi web Bilibili
   - Buka alat pengembang (F12)
   - Di tab Network, cari permintaan mana pun
   - Salin nilai Cookie

2. **Impor Cookie**:
   - Kunjungi halaman status unggah: `http://localhost:3000/upload-status`
   - Klik tombol "Status Unggah" untuk masuk ke pengelolaan Bilibili
   - Di tab "Manajemen Akun", klik "Tambah Akun"
   - Pilih cara "Login Cookie"
   - Tempel string Cookie lengkap

### 2. Uji Fitur Unggah

1. **Periksa status akun**:
   - Pastikan status akun ditampilkan sebagai "Aktif"
   - Periksa apakah Cookie masih valid

2. **Buat tugas unggah**:
   - Di halaman detail proyek, pilih potongan video
   - Klik tombol "Unggah ke Bilibili"
   - Isi judul, deskripsi, label, dan lain-lain
   - Pilih akun unggah dan bagian

3. **Pantau progres unggah**:
   - Lihat progres tugas di halaman status unggah
   - Pantau status dan informasi kesalahan unggah secara real-time

## Detail Teknis

### Alur Unggah
```
1. Verifikasi status login → 2. Pra-unggah untuk mendapat ID → 3. Pilih jalur terbaik
    ↓
4. Unggah perpotongan → 5. Gabungkan potongan → 6. Kirim unggahan → 7. Kembalikan nomor BV
```

### Jalur Unggah
| Jalur | Penyedia | Keunggulan |
|------|--------|------|
| bda2 | Baidu Cloud | Jalur default, stabilitas baik |
| qn | Qiniu | Kecepatan tinggi |
| alia | Alibaba Cloud luar negeri | Dioptimalkan untuk akses luar negeri |
| bldsa | Dibangun sendiri Bilibili | Jalur resmi |
| tx | Tencent Cloud | Dioptimalkan untuk dalam negeri |
| txa | Tencent Cloud luar negeri | Dioptimalkan untuk luar negeri |
| bda | Baidu Cloud luar negeri | Dioptimalkan untuk luar negeri |

### Penanganan Kesalahan
- **Kesalahan jaringan**: otomatis coba ulang, maksimal 3 kali
- **Kesalahan autentikasi**: beri tahu untuk login ulang
- **Kesalahan file**: periksa format dan ukuran file
- **Kesalahan API**: tampilkan informasi kesalahan terperinci

## Penjelasan Konfigurasi

### Variabel Lingkungan
```bash
# Kunci enkripsi (sudah dibuat otomatis)
export ENCRYPTION_KEY="BekpMhcsOolyI_n9Hz9NxzLqMgll3vfa9qJYPOxtQXM="
```

### Parameter Unggah
```python
metadata = {
    'title': 'Judul video',           # Maksimal 80 karakter
    'description': 'Deskripsi video', # Maksimal 2000 karakter
    'tags': ['Label1', 'Label2'],   # Daftar label
    'partition_id': 3             # ID bagian
}
```

## Pemecahan Gangguan

### Masalah Umum

1. **Gagal dekripsi Cookie**
   - Penyebab: memakai kunci enkripsi lama
   - Solusi: impor ulang Cookie

2. **Unggah gagal**
   - Penyebab: masalah jaringan atau batasan API
   - Solusi: periksa koneksi jaringan, coba jalur berbeda

3. **File terlalu besar**
   - Penyebab: melampaui batasan 8GB Bilibili
   - Solusi: kompres video atau bagi file

4. **Status akun anomali**
   - Penyebab: Cookie kedaluwarsa atau tidak valid
   - Solusi: login ulang untuk mendapat Cookie baru

### Metode Debug

1. **Lihat log**:
   ```bash
   tail -f logs/celery.log
   ```

2. **Periksa database**:
   ```sql
   SELECT * FROM bilibili_upload_records ORDER BY created_at DESC LIMIT 5;
   ```

3. **Uji API**:
   ```bash
   curl -s http://localhost:8000/api/v1/upload/records | jq .
   ```

## Optimasi Kinerja

### Optimasi Kecepatan Unggah
- **Unggah paralel**: mendukung unggah multi-potongan paralel
- **Pemilihan jalur**: otomatis memilih jalur tercepat
- **Mekanisme coba ulang**: coba ulang potongan yang gagal secara cerdas

### Optimasi Stabilitas
- **Pemulihan kesalahan**: otomatis menangani gangguan jaringan
- **Sinkronisasi status**: memperbarui status unggah secara real-time
- **Integritas data**: memastikan file diunggah lengkap

## Catatan Perubahan

### v2.0.0 (2025-09-11)
- ✅ Implementasi ulang fitur unggah berdasarkan biliup-rs
- ✅ Mendukung berbagai jalur unggah dan pemilihan cerdas
- ✅ Memperbaiki sistem enkripsi Cookie
- ✅ Menyempurnakan penanganan kesalahan dan mekanisme coba ulang
- ✅ Menambahkan pelacakan progres unggah terperinci

### Rencana Selanjutnya
- 🔄 Mendukung unggah multi-P
- 🔄 Menambahkan manajemen antrean unggah
- 🔄 Implementasi lanjut unggah terputus
- 🔄 Mendukung unggah massal

## Tautan Terkait

- [Proyek biliup-rs](https://github.com/biliup/biliup-rs)
- [Dokumen API Unggah Bilibili](https://github.com/biliup/biliup-rs)
- [Panduan Penggunaan Halaman Status Unggah](./UPLOAD_STATUS_PAGE_GUIDE.md)
