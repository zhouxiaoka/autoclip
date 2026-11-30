# Penanganan Umpan Balik Terbaru — 2026-09-27

Baseline: `origin/main` / `0241198c` (1.4.0). Umpan balik berasal dari 1.3.3–1.3.5.
Kode di cabang independen `codex/recent-feedback-fixes`, direktori kerja asli tidak diubah.

## Kesimpulan

| Issue | Reproduksi dan Penanganan |
| --- | --- |
| [#217](https://github.com/zhouxiaoka/autoclip/issues/217), [#198](https://github.com/zhouxiaoka/autoclip/issues/198) timeline kosong | Mereproduksi kegagalan deterministik sejenis: 3 topik 10 detik bersebelahan dalam subtitle 30 detik semua dibuang. Perbaikan mencoba lebih dahulu menggabungkan dengan segmen bersebelahan berikutnya, baru memutuskan buang; tetap mematuhi batas interval penggabungan dan durasi maksimum. |
| [#195](https://github.com/zhouxiaoka/autoclip/issues/195) timestamp tidak dapat diselaraskan | Mereproduksi timestamp titik standar, timestamp tanpa milidetik, dan MM:SS ditolak. Sekarang disatukan ke timestamp SRT, dan menolak interval berurutan terbalik, tanpa irisan, serta overflow menit/detik. Kemungkinan juga memengaruhi #198/#217. |
| [#197](https://github.com/zhouxiaoka/autoclip/issues/197) YouTube invalid link | Mereproduksi Shorts, live, m.youtube, music.youtube, dan parameter v watch yang tidak di posisi pertama ditolak frontend. Mengekstrak fungsi parsing URL tunggal dipakai bersama untuk validasi dan identifikasi platform, mendukung format-format ini, mempertahankan Bilibili dan format YouTube existing. |
| [#200](https://github.com/zhouxiaoka/autoclip/issues/200), [#181](https://github.com/zhouxiaoka/autoclip/issues/181) model tidak dikonfigurasi | Error umpan balik termasuk pemeriksaan konfigurasi prasyarat yang kekurangan API Key / alamat layanan. Tes kegagalan dan persistensi konfigurasi yang sudah ada lulus; tanpa bukti konfigurasi pengguna untuk memastikan kegagalan kode seperti hilangnya simpan, tidak diubah kali ini. |
| [#183](https://github.com/zhouxiaoka/autoclip/issues/183) impor lama menampilkan 5% | Mainline sudah mencakup perbaikan persistensi progres unduhan. Tes database dan progres frontend terkait lulus. Tidak dapat berdasarkan ini memastikan penyebab unduhan nyata yang 15 jam tidak selesai. |
| [#182](https://github.com/zhouxiaoka/autoclip/issues/182) iklan pendek tidak dapat menghasilkan video | Perbaikan penghapusan salah fragmen pendek bersebelahan dan format timestamp berlaku sama, tetapi tidak berarti kemampuan tulis ulang/mix iklan sudah terpenuhi; materi kurang dari 20 detik masih dibatasi oleh strategi durasi existing. |

## Verifikasi

Sebelum perbaikan: 6 kasus tautan baru gagal, 7 kasus timeline gagal.
Setelah perbaikan:

- 55 tes backend lulus: `test_recent_feedback.py`, `test_quality.py`, `test_pipeline_failures.py`, `test_llm_provider_config.py`, `test_download_progress_persist.py`, `test_youtube_download_isolation.py`, `test_youtube_subtitle_fallback.py`.
- Frontend `node --test tests/*.test.cjs`: 129 lulus.
- `npm run typecheck` dan `npm run build` lulus. Build memiliki peringatan ukuran bundle existing.
- Alur lengkap step2 divalidasi dengan subtitle sintetis dan respons model tetap, menghasilkan satu kandidat 30 detik dan laporan kualitas.
- Cakupan batas: interval hening panjang, durasi maksimum, seluruh materi kurang dari 20 detik, timestamp di luar batas/berurutan terbalik, domain palsu, dan tautan non-video.

## Batasan dan Verifikasi Berikutnya

Tanpa video, subtitle, respons mentah model pelapor, atau URL asli #197, di atas adalah reproduksi kondisi kegagalan yang sama, bukan konfirmasi akhir akar penyebab setiap umpan balik pengguna.
Tidak melakukan panggilan Gemini/Ollama nyata, unduhan YouTube online, atau verifikasi end-to-end paket instalasi Windows.
Error jaringan pada interface parsing frontend saat ini masih mungkin menampilkan error tautan umum; perbaikan format tautan ini tidak mencakup jaringan, Cookies, pembatasan wilayah, atau perubahan upstream yt-dlp.
Tidak menurunkan durasi minimum default 20 detik, tidak otomatis mengembalikan seluruh materi pendek apa pun untuk menyamarankan sebagai kesuksesan pemotongan.
Tidak merilis versi, menutup issue, atau mengirim pesan ke pelapor.

## Tambahan Tinjauan Proyek Berikutnya

Pintu masuk 1.4 saat ini sudah diubah ke impor Studio, `BilibiliDownload` tidak dirujuk komponen lain. Maka cakupan perbaikan #197 adalah komponen lama yang dipertahankan (berpadanan dengan jalur error versi lama), tidak berarti pintu masuk Studio baru memiliki cacat validasi yang sama. Hasil tinjauan proyek baru dan reproduksi independen lihat [PROJECT_REVIEW_2026-09-27.md](PROJECT_REVIEW_2026-09-27.md).
