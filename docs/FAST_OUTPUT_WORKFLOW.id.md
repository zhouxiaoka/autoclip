# Alur Kerja Produksi Cepat (Final)

Satu link masuk, hingga video final keluar ke berbagai platform, hanya melalui rantai ini. Setiap langkah menulis: apa yang dilakukan, apakah ada panggilan model, dan biaya berdasarkan skala apa.

Biaya aktual lihat `docs/COST_PER_VIDEO.md`; catatan penggunaan di `metadata/llm_usage.jsonl` setiap proyek (`backend/core/llm_usage.py`).

```text
Impor ─▶ Unduh ─▶ Tentukan metode produksi ─▶ Suara ke subtitle ─▶ Pilih klip (outline → timeline → scoring → judul)
     ─▶ Pemurnian titik potong (pause nyata + konfirmasi Q&A model di awal/akhir)─▶ Setiap platform: framing → packaging ─▶ Render (antrian single-thread) ─▶ Kredit akhir
```

| # | Langkah | Kode | Panggilan Model | Skala |
|---|---|---|---|---|
| 1 | Impor: pilih platform, default mulai otomatis | `api/v1/studio.py` `import_visual` | Tidak ada | — |
| 2 | Unduh ≤1080p, catat judul/channel (untuk verifikasi identitas) | `studio/jobs.py` `download` | Tidak ada | — |
| 3 | Tentukan metode produksi (klip konten / highlight visual) | `studio/planning.py` `recommend` | Hanya goal=auto dan visual model aktif: 1 panggilan visual (4 gambar kecil) | 1 kali per video |
| 4 | Suara ke subtitle (lewati jika sudah ada subtitle) | `utils/speech_recognizer.py` | Whisper lokal (gratis, menggunakan CPU); atau ASR cloud | Berdasarkan durasi audio |
| 5 | Outline | `pipeline/step1_outline.py` | Model teks | Per 5000 kata per chunk |
| 6 | Timeline | `pipeline/step2_timeline.py` | Model teks | 1 kali per chunk |
| 7 | Scoring + pilih klip | `pipeline/step3_scoring.py`, `quality.select_clips` | Model teks | 1 kali per chunk; batas jumlah lihat di bawah |
| 8 | Judul | `pipeline/step4_title.py` | Model teks | 1 kali per chunk |
| 9 | Pemurnian titik potong | `studio/boundaries.py` | Model teks | 1 kali per klip (kecil) |
| 10 | Framing pembicara | `studio/framing.py` | Tidak ada (deteksi wajah lokal) | 1 kali per klip, semua platform potret berbagi |
| 11 | Packaging: judul, subtitle/terjemahan, identitas, tag review, warna emosi | `studio/packaging.py` | Model teks | 1 kali per klip × per template; bahasa sama tidak mengulang sumber |
| 12 | Render + kredit akhir | `studio/render.py`, `packaging_render.py`, `output_branding.py` | Tidak ada (1 kali jika landscape dan perlu terjemahan) | 1 kali encoding per versi platform |

## Yang Dipotong Kali Ini

- **Klaster topik (step 5 asli)**: 1 panggilan model, produksi cepat tidak pernah membaca.
- **Encoding ulang per klip (step 6 asli)**: Setiap klip dan koleksi harus di-encode ulang x264, Studio langsung render dari sumber, tidak digunakan; ini adalah pemborosan CPU terbesar di tahap impor. Klip tetap ditulis ke database berdasarkan hasil step 4, daftar kandidat tidak terpengaruh.
- **Packaging mengulang sumber**: Saat bahasa sama (sumber Mandarin → Douyin, sumber Inggris → TikTok), model tidak menulis ulang subtitle lengkap (output ini asalnya dibuang, adalah output terbesar dalam 1 panggilan).
- **Deteksi wajah berulang**: Window 4:3 Douyin dan crop 9:16 TikTok berbagi 1 deteksi, hanya hitung ulang posisi crop.
- **Indentasi JSON input model**: Setiap baris subtitle menghemat ~10 token.

## Jumlah Klip

Ditentukan oleh durasi video sumber (`pipeline/quality.py` `profile_for`), scoring ≥0.7 semua dipertahankan, kurang dari batas bawah diisi sesuai pembagian, lebih dari batas atas dipotong sesuai scoring:

| Video Sumber | Panjang Per Segmen | Minimal | Maksimum |
|---|---|---|---|
| < 8 menit | 10–150 detik | 2 | 6 |
| 8–30 menit | 45–300 detik | 3 | 10 |
| ≥ 30 menit | 90–480 detik | 3 | max(12, 16 × jumlah jam) |

Jumlah video final = jumlah klip × jumlah platform dipilih (YouTube video panjang lewati segmen di bawah 3 menit; YouTube Shorts potong ke 3 menit).

## Masih Dapat Dioptimasi (Belum Dilakukan)

- Saat unduh langsung dapatkan subtitle platform (YouTube subtitle buatan manusia), dapat melewatkan identifikasi suara; subtitle otomatis tanpa tanda baca, akan mempengaruhi titik potong, perlu dibedakan berdasarkan tipe subtitle.
- Saat template Mandarin/Inggris dipilih secara bersamaan untuk multi-platform, packaging dapat mengembalikan kedua bahasa sekaligus.
- Whisper sudah menghasilkan timestamp tingkat kata, dapat dihubungkan ke sinkronisasi subtitle (sekarang estimasi berdasarkan jumlah kata).
