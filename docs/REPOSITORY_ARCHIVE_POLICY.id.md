# Spesifikasi Arsip Repositori (Repository Archive Policy)

## Tujuan

Spesifikasi ini mengatur cara penyimpanan "backup/arsip/salinan sementara" di repositori AutoClip, untuk menghindari:

- Informasi sensitif tidak sengaja masuk repositori (mis. `.env.backup`)
- Snapshot historis mencemari cabang utama (mis. `cleanup_backup/`)
- Tidak dapat membedakan "kode produksi" dan "file sementara lokal"

## Prinsip Dasar

- Repositori produksi hanya mempertahankan sumber kode dan dokumen yang **dapat dijalankan, dapat dipelihara, dapat diuji**.
- File backup apa pun yang "hanya berguna lokal" sama sekali tidak di-commit ke Git.
- Konten arsip diprioritaskan di luar repositori; jika harus sementara ditempatkan di dalam repositori, harus memakai direktori yang diblokir `.gitignore`.

## Konvensi Direktori dan File

Konten berikut secara default hanya diizinkan ada lokal, tidak boleh di-commit:

- `cleanup_backup/`
- `archive_local/`
- `local_backups/`
- `.env.backup`
- `.env.*.backup`

Penjelasan: aturan di atas sudah tertulis di `.gitignore`. Jika lokal sudah punya file historis, pertahankan di direktori yang diabaikan, jangan `git add`.

## Tipe "Arsip" yang Diizinkan Masuk Repositori

Hanya konten "non-runtime" berikut yang diizinkan masuk repositori:

- Script migrasi yang stabil dan dapat dipakai ulang (ditempatkan di `scripts/`, harus dapat dijalankan dan punya penjelasan)
- Dokumen keputusan untuk tim (ditempatkan di `docs/`, mis. penjelasan migrasi, arsitektur keputusan record)

Tidak diizinkan masuk repositori:

- Direktori snapshot ber-timestamp apa pun (mis. `*_backup_2025xxxx`)
- Salinan konfigurasi berisi kunci/token/informasi akun
- Implementasi paralel `_fixed` sementara yang tidak tersambung ke alur utama (harus digabungkan atau dihapus)

## Daftar Periksa Sebelum Commit

Setiap commit periksa setidaknya:

1. Apakah muncul `cleanup_backup/`, `.env.backup`, `*.backup` di `git status --short`
2. Apakah tidak sengaja meng-commit file konfigurasi berisi field sensitif (API Key, Cookie, Token)
3. Apakah "salinan perbaikan sementara" di-commit sebagai kode resmi (mis. file `_fixed`)

## Saran Pembersihan Historis (Sekali)

Disarankan menyelesaikan pembersihan berikut di PR terpisah:

- Hapus direktori backup historis yang sudah masuk repositori (mis. `cleanup_backup/`)
- Hapus file salinan sensitif seperti `.env.backup`
- Bersihkan file paralel `_fixed` yang tidak dirujuk, gabungkan ke satu-satunya implementasi

## Alur Pengecualian

Jika memang perlu berbagi file arsip jangka pendek (mis. troubleshooting bersama):

1. Letakkan di `archive_local/` (yang diabaikan)
2. Jelaskan cara memperolehnya di deskripsi PR (jangan langsung masuk repositori)
3. Sepakati waktu kedaluwarsa, hapus lokal setelah kedaluwarsa

---

Saran pemeliharaan: lakukan pemeriksaan "arsip dan backup" setiap bulan, pastikan repositori utama terus mempertahankan kumpulan minimum yang dapat dipelihara.
