# Menggunakan 88API di AutoClip

[English](88API_SETUP.en.md) · [Kembali ke README](../README.md)

Token 88API Platform adalah mitra sponsor AutoClip, dapat digunakan untuk analisis subtitle dan pembuatan gambar cover melalui interface kompatibel OpenAI.

## Pendaftaran dan Mendapatkan API Key

Daftar melalui [Tautan Promosi Eksklusif AutoClip](https://88api.ai/sign-up?aff=2PIc), buat API Key di dashboard. Pengguna baru mendapatkan kuota uji saat pendaftaran, jumlah spesifik, syarat pengambilan, dan ketentuan layanan mengacu pada halaman platform; layanan pelanggan manual tersedia di situs. Tautan promosi termasuk afiliasi untuk mendukung pemeliharaan proyek.

## Konfigurasi AutoClip

### Versi Baru: Pilih 88API Langsung

1. Buka "Pengaturan → Penyedia dan Model", pilih **88API** di grup "Direkomendasikan"; dapat juga dikonfigurasi di halaman utama saat pertama kali digunakan.
2. Isi 88API Key. Alamat interface sudah disetel ke `https://api.88api.ai/v1`, tidak perlu diisi manual. `https://88api.ai/v1` yang sudah disimpan masih dapat digunakan, tidak akan diubah.
3. Tunggu daftar model akun dimuat, pilih model untuk analisis subtitle; jika perlu melihat gambar, pilih model visual di "Pemahaman Visual".
4. Klik "Tes Koneksi", lalu simpan. Verifikasi efek analisis aktual dengan materi pendek terlebih dahulu.

Tidak ada default model teks atau daftar akun yang disetel, ID model akurat dan hak akses mengacu pada daftar yang dikembalikan akun. Tanpa Key, gambar dan direktori suara yang ditampilkan hanya referensi, tidak mewakili hak akun.

- **Cover**: Dapat menggunakan Key layanan AI yang sama, pilih model yang mendukung interface OpenAI Images, misalnya `gpt-image-1`, `dall-e-3` di daftar akun. Apakah model gambar lain tersedia bergantung pada interface aktual dan informasi kemampuan yang dikembalikan.
- Platform juga menyediakan generasi video dan TTS; kemampuan platform ini tidak berarti AutoClip sudah menyediakan fungsi yang sesuai. Transkripsi cloud menggunakan Alibaba Cloud Bailian atau OpenAI.

### Versi Lama: Masuk Melalui Interface Kompatibel OpenAI

Jika daftar penyedia belum menampilkan 88API, pilih "Custom OpenAI Compatible Interface", isi konten berikut:

| Item Konfigurasi | Konten |
| --- | --- |
| Penyedia | Custom OpenAI Compatible Interface |
| Alamat Interface (Base URL) | `https://api.88api.ai/v1` |
| API Key | API Key yang dibuat di dashboard 88API |
| Model | ID model akurat yang tersedia dan mendukung Chat Completions untuk akun saat ini |

`/v1` di alamat hanya diisi sekali, jangan tambahkan `/chat/completions`. Setelah memilih model, klik "Tes Koneksi", lalu simpan.

## CLI / MCP

```bash
export API88_API_KEY="API Key Anda"
autoclip run video.mp4 --provider api88 --model "ID model yang tersedia untuk akun"
```

Juga mendukung `API_API88_API_KEY` atau `--api-key`. MCP menggunakan `provider="api88"`.

## Pemecahan Masalah dan Referensi

- 401: Periksa Key, status token, kuota, dan spasi sebelum/sesudah.
- 404: Periksa alamat interface dan ID model, pastikan model mendukung interface yang dipilih.
- Daftar model kosong atau gagal diambil: Periksa hak akun, refresh daftar atau isi ID model akurat dari dashboard.
- Setelah tes koneksi berhasil, verifikasi sekali lagi analisis aktual, cover, atau transkripsi; interface berbeda mungkin memiliki hak berbeda.

[Panduan Integrasi Resmi](https://88api.ai/zh/docs/apps/) · [Interface Gambar](https://88api.ai/zh/docs/api/image/openai-image/) · [Audio dan Format Timestamp](https://88api.ai/zh/docs/api/audio/openai-audio/)

Konten analisis akan dikirim ke penyedia yang dipilih, biaya panggilan diselesaikan oleh akun platform tersebut. Jangan masukkan API Key ke screenshot atau feedback publik.

[Kembali ke README](../README.md)
