# Jalur Produksi Video V2: Dibuat Ulang Sesuai Kemampuan Model Saat Ini

Status: item 1–6 selesai, item 7 ditunda; pengujian ulang dengan materi nyata sedang berjalan (2026-10-01). Setiap item yang selesai dicatat di "Progres"; catatan rilis versi disusun dari sini.

## Mengapa Harus Dibuat Ulang

Jalur lama dirancang saat konteks model masih kecil dan output tidak stabil: satu video dipotong per blok 5.000 karakter, tiap blok menjalankan empat pemanggilan berurutan "outline → timeline → penilaian → judul", ditambah pengelompokan topik dan re-encoding per fragmen; untuk menyesuaikan model, di tengah ada banyak perbaikan JSON, retry, penyelarasan, dan fallback. Model arus utama hari ini punya konteks 128K ke atas dan output terstruktur yang stabil; sebagian besar pembagian ini sudah tidak perlu.

### Baseline Terukur (wawancara MrBeast 2 jam 06 menit → TikTok, jalur lama, pemanggilan model sekuensial)

| Tahap | Waktu | Pemanggilan model | Token input / output |
|---|---|---|---|
| Unduhan + penilaian | ~1 mnt | 0 | — |
| Pengenalan suara (Whisper base lokal) | 9,3 mnt | 0 | — |
| Outline | 10,3 mnt | 33 | 102K / 27K |
| Timeline | 13,4 mnt | 33 | 216K / 36K |
| Penilaian | 10,6 mnt | 32 | 59K / 28K |
| Judul | 0,6 mnt | 30 | 28K / 1K |
| Penyempurnaan titik potong | 0,8 mnt | 33 (sudah paralel) | 67K / 8K |
| Pengemasan | — | 1 per fragmen | kecil |
| Render 33 video | lihat hasil di bawah | 0 | — |

Biaya model sekitar ¥0,6/video (qwen-plus dengan tarif ¥0,8/juta input, ¥2/juta output), **bottlenecknya adalah waktu dan beban mesin lokal, bukan uang**.

## Rencana

| # | Item | Pendekatan | Hasil yang diharapkan |
|---|---|---|---|
| 1 | Paralelisasi pemanggilan model | Pemanggilan per blok paralel (4 jalur; model lokal tetap sekuensial) | ✅ Selesai; analisis 34 mnt → ~9 mnt |
| 2 | **Pemilihan fragmen sekali jalan (gabungan outline / timeline / penilaian / judul)** | Seluruh subtitle dalam format padat "nomor baris｜waktu｜teks" dikirim sekali ke model (video super panjang diparalel per jendela ~60 menit, tumpang-tindih antar jendela), langsung mengembalikan fragmen: nomor baris awal-akhir, judul, alasan rekomendasi, skor; validasi program + reuse `refine_timeline` / `select_clips`; output dengan format sama seperti `titled_clips` lama, hilir tidak berubah. Gagal kembali ke empat langkah lama. Hanya untuk produksi video cepat; jalur halaman proyek lama tidak disentuh | 4 langkah → 1 langkah; waktu dan token turun lagi lebih dari separuh |
| 3 | Aturan titik potong digabung ke pemilihan fragmen | Prompt pemilihan fragmen langsung meminta "dari awal pertanyaan sampai jawaban selesai, jangan diakhiri dengan pertanyaan berikutnya"; membandingkan kualitas titik potong ada/tidaknya pemanggilan penyempurnaan per fragmen (T1), buang T1 bila tidak memburuk | 1 pemanggilan lebih sedikit per fragmen |
| 4 | Encoding hardware | macOS VideoToolbox, Windows NVENC / QSV / AMF, uji encoding saat mulai, fallback libx264 bila tidak tersedia; bitrate disesuaikan kualitas gambar | Render berlipatan kali lebih cepat, kipas diam |
| 5 | Render sesuai kebutuhan | Default hanya otomatis render 10 video dengan skor tertinggi, sisanya diklik "Buat" di halaman hasil baru dirender | Volume render dan pemanggilan pengemasan turun sekitar 2/3 |
| 6 | Subtitle platform dipakai langsung | YouTube dengan subtitle buatan manusia langsung dipakai, lewati pengenalan suara; subtitle otomatis tanpa tanda baca, tetap lewat Whisper | Hemat ~9 mnt per video 2 jam |
| 7 | Subtitle penyelarasan per kata | Whisper sudah menghasilkan waktu per kata, disambungkan ke waktu per kata/per layar subtitle pengemasan | Subtitle dan suara lebih sinkron |
| 8 | Pencatatan dan rilis | Dokumen ini + dokumen progres + CHANGELOG / catatan rilis; Pre-release mengikuti RELEASE_CHECKLIST | — |

### Perbandingan Regresi (sebelum item 2, 3 dirilis)

Dengan 4 proyek nyata existing (Dario 2 jam 22 menit, Sam Altman 39 mnt, Hideo Kojima 17 mnt, MrBeast 2 jam 06 menit), jalankan versi lama dan baru masing-masing sekali, bandingkan: jumlah fragmen, distribusi durasi, tumpang-tindih dengan pilihan lama, kualitas judul dan alasan (baca sampel manual), titik potong (dibandingkan jeda audio), waktu, token.

## Progres

- 2026-10-01: membuang pengelompokan topik dan re-encoding per fragmen; pengemasan bahasa yang sama tidak mengulang teks asli; deteksi framing dipakai bersama; input model JSON padat; pencatatan token per proyek/tahap (`metadata/llm_usage.jsonl`).
- 2026-10-01: item 1 selesai (`pipeline/concurrency.py`).
- 2026-10-01: item 2 selesai (`pipeline/clip_finder.py`). Perbandingan regresi (baru / lama): Kojima 17 menit 1 pemanggilan 15 detik, 9 dari 10 segmen tumpang-tindih dengan pilihan lama; Sam Altman 39 menit 1 pemanggilan 16 detik, semua 10 segmen tumpang-tindih, durasi rata-rata 251 → 109 detik; MrBeast 2 jam 06 menit 4 pemanggilan 38 detik (lama ~35 mnt / 128 kali / 500.000 token → 93.000); Dario 2 jam 22 menit 3 pemanggilan 18 detik, 23 dari 26 segmen tumpang-tindih. Durasi fragmen diubah menjadi 60–300 detik (ideal 90–180 detik) sesuai platform video pendek, membuang pengisian mekanis "minimal 90 detik" versi lama — itu akan menarik pertanyaan berikutnya ke dalam fragmen. Judul wajib bahasa Mandarin, tidak sesuai di-retry sekali.
- 2026-10-01: evaluasi item 3: baris awal-akhir fragmen sering masih setengah kalimat (terutama transkripsi Whisper tanpa tanda baca), penyempurnaan per fragmen (penyelarasan kalimat + jeda audio + konfirmasi model atas awal-akhir tanya-jawab) dipertahankan; biayanya sangat rendah (~¥0,07 untuk 33 segmen).
- 2026-10-01: item 4 selesai (`services/video_encoder.py`). Mesin lokal 30 detik 1080×1920: x264 wall clock 3,6 dtk / CPU 13,4 dtk, VideoToolbox wall clock 4,1 dtk / CPU 3,0 dtk — wall clock nyaris sama, CPU turun ke sekitar 1/4, masalah kipas terpecahkan; bagian besar wall clock render ada di filter dan overlay subtitle, bukan encoding.
- 2026-10-01: item 5 selesai: otomatis hanya render 10 item dengan skor tertinggi, sisanya menjadi "fragmen cadangan", baru framing, pengemasan, dan render setelah diklik; penambahan platform mengikuti pilihan per fragmen.
- 2026-10-01: item 6 selesai: video dengan subtitle bahasa asli yang diunggah pembuatnya langsung dipakai (wawancara Dwarkesh dengan Karpathy, Jensen semuanya punya), lewati pengenalan suara lokal; subtitle otomatis tidak dipakai.
- 2026-10-01: tambahan: paralelisasi pemanggilan pengemasan (sebelumnya ~20 detik per segmen secara berurutan, 25 segmen ~8 mnt).
- 2026-10-01: item 7 ditunda ke versi berikutnya: waktu per kata Whisper sudah diminta, tetapi seluruh file batal bila ada satu pun waktu kata yang tumpang-tindih, terukur belum pernah menghasilkan output; perlu membersihkan waktu kata dulu (monotonisasi, clip ke dalam kalimat) sebelum disambungkan ke subtitle, dikerjakan terpisah.
- 2026-10-01: tambahan pengenalan suara cloud (Bailian `qwen-audio-3.1-asr-flash`, unduhan paralel 8 jalur): TIM 2 jam 52 menit bahasa Mandarin 23 mnt → 3,6 mnt; 9 materi baru set regresi seluruhnya 4,5–22 mnt, model teks ¥0,02–0,17 ([biaya dan waktu](COST_PER_VIDEO.id.md)).
- 2026-10-01: setiap video jadi membawa paket rilis (teks, sampul, ekspor), sampul default desain lokal, sampul AI oleh pengguna memilih layanan generate gambar sendiri; bahasa subtitle mengikuti audiens platform (platform bahasa Inggris sepenuhnya bahasa Inggris). Item 8 (pencatatan dan rilis) sedang berjalan, serah terima lihat [dokumen serah terima 1.5.0](HANDOFF_1_5_FAST_OUTPUT.md).
