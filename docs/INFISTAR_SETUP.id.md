# Menggunakan Infistar (Infinity Galaxy) di AutoClip

[English](INFISTAR_SETUP.en.md) · [Kembali ke README](../README.md)

Infistar adalah mitra sponsor AutoClip, dapat dikonfigurasi dan digunakan melalui antarmuka kompatibel OpenAI existing.

## Registrasi dan Mendapatkan API Key

Daftar melalui [tautan promosi khusus AutoClip](https://www.infistar.cc/register?aff=XLK3BCM6&ref_source=link), lalu buat API Key di konsol Infistar. Berdasarkan penjelasan aktivitas dari mitra, kanal ini dapat mengklaim kuota uji coba $5; syarat klaim dan perubahan aktivitas mengikuti halaman mitra.

## Mengonfigurasi AutoClip

### Versi baru (mulai 1.4.1): pilih Infistar langsung

1. Buka "Pengaturan → Penyedia dan Model", pilih **Infistar** sebagai penyedia. Alamat antarmuka sudah disetel awal ke `https://infistar.cc/v1`, tidak perlu diisi.
2. Jika belum ada akun, klik "Daftar dan klaim kuota uji coba", daftar dengan tautan khusus dan buat API Key di konsol.
3. Tempel API Key-nya. Dropdown model akan otomatis menguraikan tipe yang tersedia untuk akun ini, pilih salah satu.
4. Klik "Uji Koneksi", lalu simpan.

CLI / MCP: `autoclip run video.mp4 --provider infistar --api-key sk-… --model <ID model>`, atau setel variabel lingkungan `INFISTAR_API_KEY`.

### Versi lama: isi manual dengan antarmuka kompatibel OpenAI

Buka "Pengaturan → Penyedia dan Model", isi konten berikut:

| Item | Isi |
| --- | --- |
| Penyedia | OpenAI / antarmuka kompatibel |
| Alamat antarmuka | `https://infistar.cc/v1` |
| API Key | API Key yang Anda buat di Infistar |
| Model | ID model nyata yang tersedia untuk akun saat ini dan mendukung Chat Completions |

`/v1` di alamat antarmuka hanya diisi sekali, jangan menambahkan `/chat/completions`. Jaringan internasional juga dapat memakai `https://infistar.ai/v1` (versi baru pilih antarmuka kompatibel OpenAI dan isi manual), lihat [Dokumentasi konfigurasi gerbang Infistar](https://doc.infistar.cc/integration-guides/gateway-config).

Pilih dari daftar model atau ketik manual ID model nyata, jalankan "Uji Koneksi", lalu simpan. Jangan langsung memakai nama model default resmi OpenAI; tipe yang tersedia ditentukan oleh izin akun dan katalog model Infistar.

Pertama selesaikan satu analisis dengan video pendek atau subtitle existing, pastikan dapat menghasilkan fragmen sorotan, judul, dan rentang waktu, baru proses massal video panjang. Uji koneksi sukses hanya berarti permintaan uji lolos, tidak dapat menggantikan verifikasi materi nyata.

## Pertanyaan Umum

- **401 / gagal autentikasi**: periksa apakah API Key valid, apakah milik Infistar, dan apakah ada spasi yang ikut tertinggal saat menyalin.
- **404 / path tidak ada**: periksa apakah alamat antarmuka adalah alamat `/v1` di atas, dan tidak menggabungkan path secara ganda.
- **Model tidak ada atau tidak mendukung antarmuka**: cocokkan ID model dan izin akun, serta pilih tipe yang mendukung Chat Completions. Model berbeda belum tentu mendukung endpoint atau parameter yang sama, lihat [penjelasan kompatibilitas resmi](https://infistar.cc/openai-compatible-api).

Permintaan model akan mengirim konten yang dibutuhkan analisis ke penyedia yang dikonfigurasi; biaya panggilan diselesaikan oleh akun penyedia tersebut. API Key hanya diisi di pengaturan, jangan dimasukkan ke screenshot, dokumentasi publik, atau catatan umpan balik.

[Kembali ke README](../README.md)
