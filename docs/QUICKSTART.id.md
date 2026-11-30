# Panduan Cepat Desktop AutoClip 2 Menit

> AutoClip adalah **perangkat lunak desktop lokal gratis dan open source** (penginstal macOS / Windows), tidak perlu beli langganan, tidak perlu menulis kode, dan tidak perlu membayar orang untuk konfigurasi. Ikuti 3 langkah ini, 2 menit sudah bisa menghasilkan video pertama.

---

## Langkah 1: Unduh dan Instal Klien Desktop

Kunjungi **[GitHub Releases versi terbaru](https://github.com/zhouxiaoka/autoclip/releases/latest)** (atau [Situs Resmi AutoClip](https://zhouxiaoka.github.io/autoclip_intro/)), unduh penginstal sesuai sistem komputer Anda:

| Komputer Anda | File yang Diunduh | Cara Instal |
| --- | --- | --- |
| **Windows 10 / 11 (64-bit)** | `AutoClip_*_x64-setup.exe` | Instal dengan klik dua kali |
| **macOS (chip M1 / M2 / M3 / M4)** | `AutoClip_*_aarch64.dmg` | Buka dengan klik dua kali, seret ke folder "Aplikasi" |

### Apa yang harus dilakukan jika muncul peringatan sistem?
Karena proyek open source belum membeli tanda tangan komersial yang mahal, saat pertama kali dibuka mungkin muncul peringatan sistem, ini merupakan hal yang normal:
- **Windows (Peringatan layar biru Microsoft Defender SmartScreen)**: Klik **"Info Lainnya"** → klik **"Tetap Jalankan"**.
- **macOS (Pengembang tidak dapat diverifikasi / Tidak dapat dibuka)**: Klik "Selesai", lalu buka **Pengaturan Sistem → Privasi & Keamanan**, gulir ke bawah dan klik **"Tetap Buka"**.

---

## Langkah 2: Konfigurasi Model AI 30 Detik (Pilih Salah Satu)

Perangkat lunak AutoClip sepenuhnya gratis, hanya perlu mengisi satu API Key model untuk memahami konten video (atau gunakan model Ollama lokal gratis). Per estimasi video 1 jam, biaya API cloud biasanya hanya **Rp1.500 – Rp4.500**.

### Cara Direkomendasikan A: API Cloud (Paling Cepat, Tidak Butuh GPU Bagus)
1. Buka salah satu konsol resmi berikut untuk mendaftar dan membuat API Key:
   - **Alibaba Cloud Bailian (Qwen)**: [bailian.console.aliyun.com](https://bailian.console.aliyun.com/) (pengguna baru biasanya memiliki kuota gratis)
   - **DeepSeek**: [platform.deepseek.com](https://platform.deepseek.com/)
   - **Volcengine (Doubao)**: [console.volcengine.com](https://console.volcengine.com/)
   - **OpenRouter / Gemini / OpenAI**: juga sudah memiliki preset bawaan
2. **Salin API Key Anda, langsung kembali ke jendela AutoClip**:
   - AutoClip akan secara otomatis mengenali kunci di clipboard dan menampilkan pop-up **"Isi penyedia"** di bagian bawah, klik sekali untuk mengonfirmasi agar otomatis terisi dan tervalidasi.
   - Atau masuk manual ke **Pengaturan → Penyedia dan Model** di sudut kanan atas, pilih penyedia yang sesuai, tempel API Key, dan klik **Tes dan Aktifkan**, setelah lulus klik **Simpan Pengaturan**.

![AutoClip konfigurasi animasi API Key model AI](./images/quickstart/step2-api-setup-zh.gif)

### Cara Direkomendasikan B: Ollama Lokal (Sepenuhnya Gratis, Bisa Offline)
Jika memori komputer Anda ≥ 16GB atau memiliki GPU dedicated, instal [Ollama](https://ollama.com/) dan ambil model (seperti `qwen2.5:7b`), lalu di AutoClip **Pengaturan → Model AI** pilih **Ollama** untuk berjalan dengan biaya 0.

---

## Langkah 3: Impor Video, Satu Klik Produksi Video

1. **Impor materi**: Seret video panjang lokal (MP4 / MOV / MKV, dll.) langsung ke beranda, atau tempel tautan **Bilibili / YouTube / rekaman siaran langsung**.
2. **Pilih platform target dan template**:
   - **Kirim ke Douyin / Xiaohongshu / Video Account / Reels / Shorts**: Pilih platform portrait, dan pilih template visual yang disukai (mendukung toggle subtitle hasil dan merek akhir secara satu klik).
   - **Kirim ke Bilibili / YouTube landscape**: Pilih platform landscape, secara otomatis mempertahankan rasio gambar 16:9 dan menghasilkan sampul serta teks publikasi.
3. **Klik "Hasilkan Video"**:
   - AutoClip akan secara otomatis menyelesaikan transkripsi suara, memilih bagian highlight, komposisi/pengecropan wajah, menghasilkan judul sampul dan teks publikasi.
   - Setelah selesai, langsung dapat diputar pratinjau, titik mulai/akhir atau teks dapat disesuaikan, lalu diekspor ke direktori default yang Anda inginkan dengan satu klik.

![AutoClip impor video dan cara memilih template platform](./images/quickstart/step3-import-output-zh.gif)

![AutoClip pratinjau kartu hasil generasi](./images/v1.6/zh-05-result-card.jpg)

---

## 4 Pertanyaan Umum Pemula

1. **Kenapa software harus mengisi API Key, apakah berbayar?**
   AutoClip itu sendiri gratis dan open source, API Key Anda daftarkan langsung di situs resmi model, biaya dibayarkan sesuai penggunaan ke produsen model (beberapa ribu rupiah per video), kami tidak menangani biaya apa pun, dan tidak pernah mengotorisasi pihak ketiga untuk mengenakan biaya konfigurasi.
2. **Bagaimana jika unduhan tautan gagal atau sangat lambat?**
   Periksa pengaturan jaringan/proksi lokal terlebih dahulu; jika video memerlukan status login untuk dilihat, centang baca Cookie dari browser di halaman impor, atau unduh video terlebih dahulu sebagai MP4 lokal lalu seret ke AutoClip.
3. **Bagaimana jika hasil video tidak memuaskan, bisa diubah?**
   Bisa. Kartu video hasil mendukung langsung mengubah judul, mengganti template, menyesuaikan waktu mulai/akhir, dan juga dapat mengklik `👎` pada kartu video hasil untuk memilih label masalah dan memberi tahu kami.
4. **Bagaimana cara paling cepat troubleshooting saat error?**
   Cari kata kunci di [FAQ Pertanyaan Umum](./FAQ.id.md), atau kirimkan feedback di [GitHub Issues](https://github.com/zhouxiaoka/autoclip/issues/new/choose) dengan menyertakan versi dan screenshot.
