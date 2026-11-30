# Rekayasa Kualitas Produksi Video × Hasil Langsung Dapat Dirilis — Skema dan Penyesuaian

> Disusun dan mulai dilaksanakan 2026-09-07. Status lihat "Catatan Penyesuaian" di akhir dokumen; progres harian mengikuti `HANDOFF.md`.

Dua jalur dilihat bersama, karena mereka berbagi satu fakta yang sama: **yang dilihat pengguna bukan "pipeline berjalan sukses", tetapi apakah hasil potongan dapat langsung dipakai**.
Kalimat di #59 "satu video 5 menit, dipotong jadi tiga video masing-masing 2 menit, beberapa bab besar tidak dikenali" sudah menjelaskan dua hal itu sekaligus —
batas dipotong tidak tepat (kualitas), hasil potongan juga hanya materi (rilis).

---

## I. Diagnosis: Mengapa Pipeline Saat Ini Menghasilkan Video Seperti Itu

Setelah membaca `backend/pipeline/step1–6` dan `prompt/*.txt`, masalahnya tidak ada di model, ada di rekayasa:

| # | Gejala | Akar Penyebab | Lokasi Kode |
|---|---|---|---|
| 1 | Video 5 menit dipotong 3×2 menit; video panjang dipotong lumayan | Prompt ditulis mati untuk podcast 60 menit: "minimum keras 90 detik" "target 3–6 menit" "blok 30 menit mengekstrak 2–5 topik". **Tidak ada tempat yang menyadari durasi total video**, video pendek dipaksa memakai parameter video panjang | Bagian pengendalian durasi `prompt/timepoints.txt`; bagian pengendalian jumlah `prompt/outline.txt`; `step1_outline.py:67` pemblokiran 30 menit tetap |
| 2 | Batas jatuh di tengah kalimat / lebih awal beberapa detik | (a) Timestamp sepenuhnya "dihitung" LLM, program hanya clamp dalam blok, tidak menyelaraskan cue subtitle; (b) `-ss` diletakkan sebelum `-i` + `-c:v copy` → titik awal menempel ke keyframe sebelumnya, saat GOP besar bisa maju beberapa detik | `step2_timeline.py:_parse_and_validate_response`; `video_processor.py:159–168` |
| 3 | Potongan 0 (#11) | Tiga tempat "satu salah semua hilang": jumlah balikan penilaian tidak sama dengan input → seluruh blok dibuang; semua di bawah 0,7 → 0 klip; parsing JSON gagal → blok dilewati. Tidak ada fallback sama sekali | `step3_scoring.py:97–99`, `:160` |
| 4 | Penilaian tidak akurat | Penilaian hanya melihat `outline` + daftar poin, tidak melihat teks transkripsi; dimensi seperti "potensi penyebaran" targetnya terlalu kabur | `step3_scoring.py:85–92`, `prompt/recommendation_reason.txt` |
| 5 | Memilih tipe "pengetahuan / bisnis" tidak ada bedanya | `SimplePipelineAdapter` desktop tidak pernah mengirim `prompt_files`, direktori `prompt/<category>/` sama saja tidak ada | `simple_pipeline_adapter.py:122,146,154` |
| 6 | Tumpang-tindih / fragmen duplikat | Tiap blok menentukan posisinya secara independen, tanpa deduplikasi lintas blok; LLM dalam blok yang sama juga mungkin mengembalikan interval tumpang-tindih | `step2_timeline.py:182–208` hanya mengurutkan |
| 7 | Mengubah prompt tidak tahu membaik atau memburuk | Tidak ada set regresi, tidak ada metrik, output LLM tidak dapat direproduksi | — |

Kesimpulan: **lebih dahulu mengambil "hal yang dapat dilakukan program" dari tangan LLM** (menghitung durasi, menyelaraskan batas, deduplikasi, fallback), baru membicarakan prompt dan model.

---

## II. Jalur 1: Rekayasa Kualitas Produksi Video

### Tujuan
- Video 5 menit menghasilkan 3–6 klip 30–90 detik; podcast 60 menit menghasilkan 6–12 klip 2–6 menit (durasi adaptif)
- Titik awal/akhir tiap klip jatuh di batas cue subtitle, tidak memotong setengah kalimat
- "Potongan 0" hanya terjadi saat subtitle kosong; situasi lain minimal menjamin top-K
- Perubahan prompt / ambang apa pun dapat menjalankan angka di set regresi

### Per Tahap

**A. Profil Durasi (DurationProfile)** — `backend/pipeline/quality.py`
- Menghitung tier dari durasi total SRT: `short` (< 8 mnt) / `medium` (8–30) / `long` (> 30)
- Tiap tier memberi satu set parameter: `min_clip_sec / target / max_clip_sec / topics_hint / min_keep / max_clips`
- Menghasilkan satu paragraf "parameter tugas kali ini" yang ditambahkan ke akhir prompt step1 / step2, **menimpa** 90 detik / 3–6 menit yang ditulis mati di prompt
- Menulis ke `metadata/duration_profile.json`, tahap dan laporan kualitas berikutnya memakai ulang

**B. Koreksi Programatik (clip_refiner)** — file yang sama, fungsi murni, dapat di-tes unit
1. Titik awal menempel ke `start` cue terdekat, titik akhir menempel ke `end` cue terdekat (dalam ±3 dtk ambil terdekat, selain itu ambil cue yang memuat titik)
2. Batas bawah durasi: menyusul cue ke belakang sampai `min_clip_sec`, berhenti saat menghantam segmen berikutnya atau akhir video; tetap kurang → gabungkan saat jarak dengan segmen bersebelahan < 5 dtk, selain itu buang
3. Batas atas durasi: potong sesuai batas cue sampai `max_clip_sec`
4. Deduplikasi: urutkan per titik awal, tumpang-tindih > 50% yang lebih pendek → gabungkan (pertahankan outline yang pertama, rangkai content); tumpang-tindih kecil → titik awal yang kedua didorong ke cue tempat titik akhir yang pertama
5. Penomoran ulang; output `metadata/quality_report.json` (distribusi offset penempelan, item penggabungan / pembuangan dan alasannya, distribusi durasi)
- Titik penyambungan: akhir `run_step2_timeline` (semua pemanggil — desktop / Celery / CLI — melewati sini)

**C. Fallback Penilaian + Prompt Kategori**
- Saat jumlah tidak cocok, selaraskan per teks `outline`; yang tidak cocok diberi 0,5 + "belum dinilai (fallback otomatis)", tidak lagi membuang seluruh blok
- Pemilihan klip: semua `>= threshold` dipertahankan; saat kurang dari `min_keep`, lengkapi per skor dan tandai `selected_by: "fallback"`; saat melebihi `max_clips`, potong per skor
- Input penilaian menambahkan teks transkripsi asli segmen tersebut (dipotong ~600 karakter), agar skor jatuh pada konten bukan judul
- `SimplePipelineAdapter` membaca `video_category` proyek → `get_prompt_files(category)` dikirim ke tiap tahap

**D. Set Regresi dan Metrik** — `backend/eval/`
- `LLMClient` menambah rekaman / pemutaran ulang: jika `AUTOCLIP_LLM_CACHE_DIR` disetel, simpan ke disk / baca dari disk per `sha1(prompt+input)`; CI hanya memutar ulang, biaya API nol, hasil dapat direproduksi
- `eval/cases/<name>/{input.srt, expect.json}`: `expect.json` menulis kendala bukan jawaban standar — rentang jumlah klip, rentang durasi, cakupan minimum, `must_not_zero`, (opsional) rentang emas yang diberi label manual
- `eval/metrics.py`: jumlah klip / distribusi durasi / cakupan / offset rata-rata batas terhadap rentang emas / laju klip nol / laju pemicu fallback
- `python -m backend.eval` menjalankan seluruh case, menampilkan tabel + menulis `eval/reports/<date>.json`; `--live` memanggil model nyata dan merekam
- Case batch pertama: direkam maintainer dengan 3 video berbeda durasi di mesin lokal (75 dtk / 3 mnt / 8 mnt); video pengguna tidak masuk repositori, hanya masuk cache yang di-gitignore

**E.** Protokol penilaian Step 3 dan implementasi LLM default sudah tersambung (#117, lihat [SCORING_BACKENDS.md](SCORING_BACKENDS.md)); selanjutnya tetap perlu mengevaluasi layanan penilaian spesifik, ASR yang dapat dicabut-pasang (#67), dan A/B prompt berdasarkan set regresi.

---

## III. Jalur 2: Hasil "Langsung Dapat Dirilis"

### Tujuan
Yang diterima pengguna adalah video jadi yang dapat langsung diunggah ke Douyin / Xiaohongshu / Shorts / Bilibili, tanpa perlu sekali lagi masuk CapCut.

### Prinsip
- **Pipeline default tidak berubah** (tetap menghasilkan potongan asli 16:9, cepat); ekspor rilis adalah **sesuai kebutuhan, per item**, baru di-encode setelah pengguna mengklik
- Satu pemanggilan ffmpeg menghasilkan satu video jadi; filter graph dirangkai oleh kode; tidak memperkenalkan dependensi berat seperti MoviePy
- Preset adalah paket spesifikasi: rasio / resolusi / batas durasi / gaya subtitle / ada-tidaknya kartu judul

### Per Tahap

**A. Layanan Ekspor** — `backend/services/publish_export.py`
- Presisi frame: penempatan `-ss` di depan untuk penentuan posisi cepat + re-encoding `libx264 veryfast crf 20` + `aac 160k` + `+faststart` (sekaligus menyelesaikan masalah penempelan keyframe di Jalur 1)
- Layar vertikal 9:16 dua tata letak: `blur` (video asli rata lebar di tengah + latar blur gauss diperbesar), `crop` (potongan di tengah); `none` mempertahankan 16:9
- Bakar subtitle: memotong interval fragmen dari SRT proyek, menggeser waktu, menulis SRT sementara → filter `subtitles=` + `force_style` (ukuran huruf / garis luar / margin bawah sesuai preset)
- Kartu judul: `drawtext` menampilkan `generated_title` di 4 detik pertama (`textfile=` menghindari escape), bilah latar semi-transparan
- Font: mac memakai `PingFang SC`, Linux / Docker memasang `fonts-noto-cjk`, Windows `Microsoft YaHei`; saat tidak ditemukan kembali ke `sans-serif` dan memberi petunjuk di hasil
- Preset: `douyin` / `xiaohongshu` (1080×1920 blur), `shorts` (1080×1920 crop, memberi petunjuk saat ≤ 60 dtk), `bilibili` (1920×1080 re-encoding + subtitle), `original` (hanya re-encoding presisi frame)
- Output ke `output/exports/{clip_id}_{preset}.mp4`, idempoten (parameter sama sudah ada langsung dikembalikan)

**B. Entri**
- API: `POST /projects/{id}/clips/{clip_id}/export` (thread latar, mengembalikan job), `GET /projects/{id}/exports/{job_id}`, `GET /projects/{id}/exports/{job_id}/download`
- CLI: `autoclip export <project_id> --preset douyin [--clip 2 --clip 5] [--no-subtitles] [--no-title]`
- MCP: `export_clip(project_id, clip_id, preset, ...)`

**C. Sisi Desktop** — "Kirim" placeholder di `ClipCard` diganti "Ekspor Rilis": di dalam `Dialog` memilih preset dengan `Segmented`, saklar subtitle / kartu judul, `ProgressLine` menampilkan progres, setelah selesai satu `Btn` untuk unduhan. Semua memakai primitif `frontend/src/ui`, sesuai `DESIGN.md`.

**D. (Lanjut)** Potongan tengah pembicara (jejak deteksi wajah + perataan), unggah langsung multi-platform (Bilibili sudah punya setengah jadi). Gambar sampul: fase satu sudah mendukung generate gambar + tata letak lokal + fallback potongan frame (pengaturan "Sampul", pratinjau halaman rilis, pengunggahan Bilibili diprioritaskan memakai sampul desain).

---

## IV. Penerimaan

| Item | Cara Memverifikasi |
|---|---|
| Video 5 menit tidak lagi menghasilkan klip 2 menit | eval case `short-*`: jumlah klip 3–6, durasi 10–150 dtk |
| Penyelarasan batas | `quality_report.snap_offsets` p90 < 0,5 dtk; 5 klip diambil sampel manual tanpa setengah kalimat |
| Laju klip nol | Semua case eval `clips >= min_keep`; `fallback_rate` ada angka tetapi bukan 100% |
| Ekspor rilis | Masing-masing preset mengekspor satu: ffprobe resolusi benar, subtitle terlihat, kartu judul muncul di 4 detik pertama, durasi sesuai metadata (±0,1 dtk) |
| Tidak melukai jalur lama | 139 tes unit existing + docker-smoke semuanya hijau; ekspor default tetap 16:9 stream copy |

---

## V. Catatan Penyesuaian

- 2026-09-07: skema disusun dan Jalur 1 A–D, Jalur 2 A–C diterapkan.
  - Sudah digabung: `backend/pipeline/quality.py`, step1/2/3 dan `SimplePipelineAdapter` tersambung; cache LLM; `backend/eval` (`short-synthetic` hijau); `publish_export.py` + API/CLI/MCP + Dialog ClipCard.
  - 149 tes unit lulus (termasuk `test_quality` / `test_publish_export`); frontend `tsc` bersih.
  - Belum dilakukan: pembanding video 5 menit nyata, peninjauan manual preset layar vertikal, pelacakan pembicara, gambar sampul.
