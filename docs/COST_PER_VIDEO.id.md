# Biaya dan Waktu per Video (Real 2026-10-01)

Mesin lokal: Apple Silicon Mac, rendering prioritas rendah, antrian single-thread; model teks qwen-plus (DashScope), harga perkiraan ¥0.8 per juta token input, ¥2 per juta token output (harga agregat pihak ketiga, mengacu pada situs resmi Alibaba Cloud Bailian). Identifikasi suara menggunakan Whisper base lokal (gratis, menggunakan CPU mesin). Penggunaan berasal dari `metadata/llm_usage.jsonl` setiap proyek. Ini adalah catatan historis selama iterasi dengan materi berbeda, jumlah output, dan pengaturan pemrosesan, bukan perbandingan performa input yang sama atau pengukuran kecepatan terpadu paket resmi. Biaya hanya perkiraan model teks saat itu, tidak termasuk transkripsi cloud, model visual, pembuatan gambar AI, dan layanan penerbitan; sebenarnya dihitung berdasarkan tagihan penyedia yang dipilih.

## Empat Materi Nyata

| Video | Durasi | Pipeline | Link → Selesai | Potongan → Video Otomatis | Panggilan Model | Tokens (Input / Output) | Biaya Model |
|---|---|---|---|---|---|---|---|
| MrBeast (Inggris → TikTok) | 2j06m | Pipeline lama | **65 menit** | 33 → 33 | 194 kali | 531K / 106K | ¥0.64 |
| Karpathy (Inggris → Douyin) | 2j26m | Transisi (pilih potongan sekali + encoding hardware) | 34 menit | 25 → 25 | 53 kali | 143K / 25K | ¥0.16 |
| Jensen Huang (Inggris → Xiaohongshu) | 1j43m | **Pipeline baru** | **7.5 menit** | 21 → 10 (sisanya cadangan) | 34 kali | 77K / 12K | **¥0.09** |
| TIM × Luo Yonghao (Mandarin → Douyin) | 2j52m | Pipeline baru, tanpa subtitle | 29.5 menit | 18 → 10 | 32 kali | 222K / 11K | ¥0.20 |

## Waktu Diadakan Pada

| Tahap | Lama (MrBeast) | Baru (Jensen, ada subtitle penulis) | Baru (TIM, tanpa subtitle) |
|---|---|---|---|
| Unduhan | ~1 menit | ~1 menit | ~1 menit |
| Identifikasi Suara | 9.3 menit | 0 (langsung menggunakan subtitle penulis) | **23 menit** (Mandarin 2j52m, Whisper lokal) |
| Pemilihan Potongan | 35 menit (4 langkah, 128 panggilan berurutan) | 25 detik (2 panggilan) | ~40 detik (4 kali) |
| Pemurnian Titik Potong + Bingkai + Kemasan | ~6 menit | ~2.5 menit (paralel) | ~3 menit |
| Rendering | 14 menit (33 clip) | 3 menit (10 clip, encoding hardware) | 2.8 menit (10 clip) |

## Pasca-Identifikasi Suara Cloud (Regresi, 2026-10-01)

Identifikasi suara diganti ke Bailian `qwen-audio-3.1-asr-flash` (8 jalur unggah paralel), sisanya sama seperti di atas. Data berasal dari `benchmarks/fast_output/reports/20261001-1453` (Dafoe, DevDay mengambil `20261001-1722` yang dikoreksi). Biaya hanya menghitung model teks; identifikasi suara cloud dihitung terpisah berdasarkan durasi audio Bailian, tidak termasuk dalam tabel di bawah.

| Materi | Durasi | Platform | Link → Selesai | Identifikasi Suara | Pilih Potongan | Rendering | Potongan → Video Otomatis | Biaya Model |
|---|---|---|---|---|---|---|---|---|
| Stallone × NYT | 1j17m | Douyin | 4.5 menit | 104 detik | 8 detik | 71 detik | 5 → 5 | ¥0.02 |
| Dafoe × Hot Ones | 23m | TikTok + Douyin | 5.7 menit | 37 detik | 11 detik | 136 detik | 14 → 14 | ¥0.07 |
| Keynote Dreamforce | 1j48m | Douyin | 6.1 menit | 0 (subtitle platform) | 22 detik | 132 detik | 13 → 10 | ¥0.11 |
| Lu Yu × Guo Keyu | 2j45m | Douyin | 8.7 menit | 233 detik | 23 detik | 186 detik | 23 → 10 | ¥0.13 |
| Li Dan × Wang Zuxian | 2j00m | Douyin + Xiaohongshu | 9.3 menit | 168 detik | 24 detik | 281 detik | 42 → 20 | ¥0.10 |
| Druski × DOAC | 1j48m | TikTok | 10.0 menit | 153 detik | 37 detik | 182 detik | 22 → 10 | ¥0.10 |
| OpenAI DevDay | 53m | TikTok + Bilibili | 13.2 menit | 62 detik | 17 detik | 419 detik | 22 → 20 | ¥0.08 |
| Rubin × DOAC | 2j46m | Douyin + Shorts | 18.2 menit | 199 detik | 24 detik | 456 detik | 66 → 20 | ¥0.15 |
| Neumann × DOAC | 2j15m | Douyin + TikTok | 22.4 menit | 889 detik* | 15 detik | 241 detik | 42 → 20 | ¥0.17 |

\* Identifikasi suara Neumann jelas terlalu lambat (889 detik), alasan belum dikonfirmasi (mungkin antrian unggah saat itu), akan diuji ulang di regresi berikutnya; materi serupa 2–3 jam lainnya semuanya 2.5–4 menit. TIM × Luo Yonghao (2j52m Mandarin) identifikasi suara 23 menit (Whisper lokal) → 3.6 menit.

Dalam kumpulan catatan ini, menambah platform menambah waktu rendering, versi horizontal Bilibili lebih lambat. Saat ini setelah penyaringan sesuai aturan kelayakan setiap platform, secara otomatis membuat maksimal 10 kandidat berkualitas terbaik; jumlah aktual bergantung pada materi dan platform, menambah platform juga dapat menambah panggilan model untuk terjemahan dan kemasan.

## Menggunakan Catatan Ini

- Subtitle penulis dapat melewatkan transkripsi; tanpa subtitle, transkripsi lokal menggunakan sumber daya mesin, transkripsi cloud dihitung terpisah berdasarkan durasi audio atau aturan penyedia. Kumpulan cloud ini mencakup contoh yang secara signifikan lebih lambat, tidak dapat menjamin waktu pemrosesan berdasarkan ini.
- Jumlah potongan, cara bingkai, subtitle, platform target, pengaturan konkurensi, dan hardware semua mempengaruhi waktu. Perkiraan harga dan kecepatan ini hanya sesuai dengan kondisi pengujian di tabel.
- Setiap platform melakukan filtering kelayakan terlebih dahulu, kemudian memilih maksimal 10 yang paling berkualitas untuk produksi otomatis; kandidat sisanya dibuat sesuai permintaan. Menambah platform atau membuat cadangan menambah rendering dan penggunaan model, tidak boleh dijanjikan sebagai biaya tetap atau "jumlah clip berlipat".
- Status penerimaan paket instalasi resmi lihat [1.5.0 Penerimaan dan Rilis](RELEASE_1_5.md). Saat mengukur ulang, catat tanggal, versi sumber atau paket, input, model, dan jumlah output, simpan catatan asli.
