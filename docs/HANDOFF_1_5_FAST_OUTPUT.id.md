# Iterasi Output Cepat 1.5.0 · Dokumen Serah Terima

> Aturan pemeliharaan: setiap selesai satu paket kerja, membuat satu keputusan produk, atau menemukan satu jebakan, perbarui sub-bagian yang sesuai, dan ubah tanggal di bagian atas. Orang yang mengambil alih baca dulu "halaman satu status saat ini" dan "tindakan yang tertunda", baru lihat detail di belakang sesuai kebutuhan.
>
> Pembaruan terakhir: 2026-10-01 (rilis resmi dan penutupan issue) · branch `worktree-project-diagnosis` (worktree `.claude/worktrees/project-diagnosis`). Baseline serah terima `723eefbd` saat itu lebih 69 commit dari `origin/main`; ronde ini sudah digabung ke main, **1.5.0 telah dirilis resmi sebagai latest**, tag tetap `v1.5.0` menunjuk ke `e940f5ae`.

## Halaman Satu Status Saat Ini

- **Tujuan**: tempel satu tautan video, pilih platform → otomatis menghasilkan video jadi yang bisa langsung dipublikasikan, setiap video jadi membawa "paket publikasi" (video + sampul + judul/deskripsi/topik untuk tiap platform).
- **Tingkat penyelesaian**: alur backend, halaman hasil frontend / kartu paket publikasi / halaman pengaturan sudah diimplementasikan dan punya tes; set regresi 17 materi asli sudah dijalankan; demo hasil akhir di `/private/tmp/autoclip-e2e/demos` (direktori sementara mesin ini, berisi key tes, harus dihapus setelah tes selesai).
- **Efek** (detail di [Biaya dan Waktu](COST_PER_VIDEO.md)): wawancara 2 jam dari tautan ke video jadi 65 menit → dengan subtitle penulis 7–8 menit, pengenalan suara cloud 5–18 menit; biaya model ¥0,64 → ¥0,02–0,2.
- **Tes**: hasil full CLI / MCP asli ronde ini lihat [Catatan penerimaan 1.5](RELEASE_1_5.md). Frontend 198 passed, typecheck / lint / build lulus; regresi unduhan Rust 5 passed.
- **Entri rilis**: PR #250 sudah digabung ke main, tag `v1.5.0` tetap di `e940f5ae`, CI PR / main akhir semua hijau, backend 1106 passed, 2 skipped. Build dua platform, penandatanganan, instalasi pembaruan dan aset CLI/MCP yang bersumber sama sudah dicocokkan, Release sudah diubah ke latest, pembaruan dalam aplikasi mengembalikan 1.5.0. Bukti lihat [Catatan penerimaan](RELEASE_1_5.md) dan [Release](https://github.com/zhouxiaoka/autoclip/releases/tag/v1.5.0). Windows kekurangan penerimaan antarmuka manual dan periode observasi belum selesai sudah dinyatakan jelas di Release; situs resmi diperbarui oleh penanggung jawab.

## Keputusan Produk yang Sudah Ditetapkan Penanggung Jawab (jangan diubah tanpa izin)

| Topik | Keputusan |
|---|---|
| Alur | Empat langkah lama "outline / timeline / penilaian / judul", serta langkah 5 dan 7, digabungkan menjadi satu pemotongan klip (konteks model saat ini cukup). Alur halaman proyek lama dipertahankan tidak diubah |
| Jumlah video jadi | Otomatis hanya merender 10 teratas dengan penilaian tertinggi, sisanya "fragmen cadangan", diklik baru dihasilkan |
| Bahasa subtitle | Douyin / Xiaohongshu / Bilibili: bahasa Tionghoa atau dwibahasa Tionghoa-Inggris; jika video asli sudah punya subtitle keras, jangan ditambah. TikTok / Reels / Shorts / YouTube: **semua bahasa Inggris**, jika video asli tidak ada subtitle wajib melengkapi subtitle bahasa Inggris. **Platform mana pun tidak boleh campur Tionghoa-Inggris** (platform bahasa Inggris tidak boleh ada judul atau subtitle bahasa Tionghoa) |
| Sampul | Garis minimalnya jelas, tidak ada orang salah atau papan nama salah; tujuannya ada nuansa desain, bisa menaikkan tingkat klik. **Default pakai desain lokal gratis**; sampul AI pengguna harus sendiri memilih layanan dan model pembuatan gambar |
| Rekomendasi model | Kebebasan memilih model dikembalikan ke pengguna. Tes internal GPT Image hasilnya terbaik, tetapi di produk tidak merekomendasikan model spesifik; **di produk tidak merekomendasikan fal** (posisi rekomendasi hanya untuk sponsor, seperti 88API, Infistar) |
| Skema warna | UI produk mengikuti `DESIGN.md`; skema warna konten video jadi mengikuti perubahan emosi, tidak dibatasi DESIGN.md (dikonfirmasi penanggung jawab) |
| Penutup video | Pakai animasi 1,8 detik yang disediakan penanggung jawab (file sumber di `design/outro-v5/`); Pengaturan → Aplikasi ada saklar, default aktif, ekspor setelah mengedit draft otomatis juga mewarisi |
| Salin teks | Hanya sisakan "salin teks publikasi", tidak menandatangani AutoClip; penutup video dipertahankan terpisah |
| Layout vertikal | Default masih mengikuti platform; versi ini menambah pilihan "gaya wawancara (jendela orang) / gaya podcast (layar penuh)", platform tetap menentukan bahasa dan spesifikasi, CLI / MCP juga mendukung bersamaan |
| CLI / MCP | Versi ini menyambungkan output cepat satu-klik 1.5 lengkap, pengemasan platform dan paket publikasi, bukan hanya memperbarui nomor versi |
| Paket publikasi | 1.5.0 dirilis bersama versi |

## Proses Iterasi (berdasarkan waktu)

Detail dan verifikasi tiap langkah di [Progres Refaktor Output Cepat](FAST_OUTPUT_REFACTOR_PROGRESS.md) (paket 1–12) dan [Rencana Alur V2](PIPELINE_V2_PLAN.md).

1. **Paket 1–10 (setelah 1.4)**: registri strategi platform, kontrak data Studio v2, output video otomatis + versi platform, penutup video merek, tambah platform / retry per item, pengukuran, pratinjau halaman hasil, publikasi dirutekan per versi, pengendalian sumber daya rendering, materi panjang dan pengambilan bidikan pembicara.
2. **Paket 11: dua set template pengemasan**. `interview_zh` (Douyin / Xiaohongshu: judul dua baris, jendela pembicara 4:3, subtitle dwibahasa, papan nama kiri bawah, label ulasan), `podcast_en` (TikTok / Reels / Shorts: bidikan layar penuh, penyorongan per kata, hook).
3. **Paket 12: titik potong dan gaya**. Akhir fragmen jatuh setelah kalimat selesai diucapkan, di jeda audio asli; skema warna dan efek gerak dipilih sesuai emosi konten (7 set).
4. **Alur V2: dibuat ulang mengikuti kemampuan model saat ini**.
   - Setiap blok pemanggilan model paralel (`pipeline/concurrency.py`, default 4 jalur, model lokal serial).
   - Satu kali pemotongan klip (`pipeline/clip_finder.py`): seluruh subtitle diparalel per window 60 menit, sekali mengembalikan fragmen; durasi 60–300 detik (terbaik 90–180 detik).
   - Encoding perangkat keras (`services/video_encoder.py`).
   - Otomatis menghasilkan 10, sisanya cadangan; subtitle YouTube yang diunggah penulis dipakai langsung, lewati pengenalan suara; prefetch pengemasan paralel.
   - Catat tokens dan waktu per proyek dan tahap (`core/llm_usage.py` → `metadata/llm_usage.jsonl`).
5. **Biaya dan waktu** diukur nyata, ditulis ke [COST_PER_VIDEO.md](COST_PER_VIDEO.md).
6. **Paket publikasi** (`studio/post_copy.py`, `cover_design.py`, `publish_kit.py`, frontend `PublishKit.tsx`).
   - Aturan teks per platform.
   - Desain sampul lokal: pemotongan tengah wajah, baris judul, tata ulang judul bahasa Inggris panjang.
   - Model visual memilih frame tamu, papan nama hanya untuk tamu yang dikonfirmasi.
   - Sampul AI dihasilkan di belakang layar, model visual memeriksa teks judul.
   - Kemas zip; saat ke publikasi bawa teksnya.
7. **Animasi penutup video baru**: disesuaikan per spesifikasi output, hasil di-cache.
8. **Perbaiki blur 360p**: eksperimen SABR YouTube hanya memberi 360p, ganti klien pemutar untuk unduh ulang ke 720p ke atas.
9. **Set regresi**: `benchmarks/fast_output/cases.json` (17 item), skrip `scripts/fast_output_benchmark.py`, penjelasan di [FAST_OUTPUT_BENCHMARK.md](FAST_OUTPUT_BENCHMARK.md).
10. **Pengenalan suara cloud**: Bailian `qwen-audio-3.1-asr-flash`, unggah paralel 8 jalur. Audio bahasa Tionghoa 2 jam 52 menit dari Whisper lokal 23 menit turun ke 3,6 menit; koneksi DashScope mendukung alamat antarmuka khusus.
11. **Aturan subtitle diterapkan**.
    - Deteksi subtitle keras: ambil sampel pita 960×192, abaikan 15% di kiri dan kanan (menghindari logo stasiun dan PPT).
    - Model visual `qwen3-vl-plus` menentukan subtitle berbahasa apa, bisa menolak (menjawab none); saat tidak bisa menentukan, fallback mengikuti bahasa judul.
    - Pengemasan menentukan menambah subtitle atau tidak berdasarkan "penonton tidak bisa paham subtitle asli baru tambah subtitle".
    - Judul dan teks fallback platform bahasa Inggris sama sekali tidak memunculkan bahasa Tionghoa.
12. **Iterasi kualitas sampul**.
    - Perbaiki blur: pilih frame wajah paling jelas lalu tajamkan.
    - Perbaiki orang salah: pemilih frame visual, jika tidak, jangan taruh papan nama.
    - Perbaiki komposisi 3:4 yang memotong wajah.
    - AI tidak lagi menulis nama orang, papan nama ditumpuk oleh kami.
    - Tidak memotong: minta per ukuran, setelah dihasilkan lengkapi tepian.
13. **Perbandingan model pembuatan gambar** (frame sama, prompt sama, hasilnya di `demos/_cover-compare/`):
    - qwen-image dan Seedream teksnya sering salah; Seedream akan memblokir frame orang terkenal.
    - GPT Image 2.5 teks 6/6 semua benar, tiap gambar 22–37 detik.
    - Kesimpulan: desain lokal dan GPT paling stabil.
14. **Penyambungan layanan pembuatan gambar**.
    - Produk menambah antarmuka pembuatan gambar fal: `image_api: fal`, saat diisi `fal.run` dikenali otomatis. Tidak direkomendasikan di produk.
    - File pengaturan yang menemukan `image_api` yang tidak dikenal fallback ke `auto`, tidak membuat seluruh pengaturan batal (server lama membaca pengaturan baru pernah menyebabkan seluruh tugas gagal karena ini).
    - Sampul default dikembalikan ke desain lokal (`cover_enabled: false`), teks petunjuk tidak menamai layanan mana pun.
15. **88API menjalankan GPT Image**: `gpt-image-2.5-flare`, 37 detik, 1024×1536, judul dan papan nama benar.
    - Sebelumnya tidak jalan, karena token ada di grup "relay resmi Claude", tidak ada jalur pembuatan gambar; butuh token grup "model pembuatan gambar".
    - Produk memakai preset `api88`, otomatis lewat antarmuka OpenAI images (`https://88api.ai/v1`), tidak perlu konfigurasi tambahan.

## Peta Kode Penting

| Titik perhatian | Lokasi |
|---|---|
| Strategi platform (aspek rasio, durasi, template, bahasa audiens) | `backend/services/platform_strategy.py` |
| Satu kali pemotongan klip / paralel | `backend/pipeline/clip_finder.py`, `concurrency.py`; titik penyambungan `services/simple_pipeline_adapter.py` (`clips_only`) |
| Alur utama Studio | `backend/services/studio/jobs.py`: `_automatic_drafts`, `produce_variant`, `_prefetch_packaging`, `_burned_caption_language`, `_ensure_source_resolution`, `_fetch_platform_subtitles`, `request_ai_cover` |
| Pengemasan (subtitle, terjemahan, judul, gaya emosi) | `backend/services/studio/packaging.py`, `packaging_render.py` |
| Paket publikasi | `studio/post_copy.py` (`RULES`), `cover_design.py` (`pick_frame`, `design`), `publish_kit.py` (`ai_prompt`, `ai_cover`, `kit_zip`) |
| Pembuatan gambar | `backend/core/image_providers.py` (`generate_image`, `generate_fal`) |
| Pengaturan model | `backend/services/ai_model_settings.py` (`image_endpoint` menentukan pembuatan gambar lewat antarmuka yang mana) |
| Penggunaan dan waktu | `backend/core/llm_usage.py` |
| Deteksi subtitle keras | `backend/services/studio/burned_subtitles.py` |
| Encoding / penutup video | `services/video_encoder.py`, `services/output_branding.py`, `backend/assets/outro/` |
| API | `backend/api/v1/studio.py`: `/output-variants/{id}/produce`, `/cover`, `/cover/ai`, `/post`, `/kit` |
| Frontend | `frontend/src/features/studio/PublishKit.tsx`, `OutputVariantCard.tsx`, `StudioResults.tsx`; pengaturan di `features/settings/` |

## Cara Mereproduksi / Menguji

- **Unit test**: `/Users/zhoukk/autoclip/venv/bin/pytest backend/tests -q`; frontend `cd frontend && npm run typecheck && npm run lint && npm test && npm run build`.
- **End-to-end**: mengikuti [FAST_OUTPUT_BENCHMARK.md](FAST_OUTPUT_BENCHMARK.md), pakai direktori data independen untuk menjalankan backend (`nice -n 15`, port 18765), jalankan `scripts/fast_output_benchmark.py --cases ...`.
- **Direktori E2E mesin ini** `/private/tmp/autoclip-e2e`:
  - Data: `ai-model-settings.json` sudah dikonfigurasi Bailian (analisis `qwen-plus`, ASR, visual `qwen3-vl-plus`) dan sampul (saat ini 88API `gpt-image-2.5-flare`).
  - Skrip alat: `collect_demos.py` (mengumpulkan demo), `cover_compare.py` (perbandingan sampul multi-model), `set_bailian_models.py` / `set_fal_cover.py` / `set_88api_cover.py` (mengganti konfigurasi), `cost_report.py`, `try_88api.py`.
  - Log: `bench1.log`, `bench3.log`.
  - `.env` adalah file lingkungan lengkap proyek lain, **hanya baca beberapa item yang diperlukan** (`88API_*`, `FAL_KEY`, Ark), jangan mencetak key apa pun.
  - Setelah tes selesai harus menghapus seluruh direktori (di dalamnya ada key).
  - `settings.json` aslinya sudah ditimpa penanggung jawab, model teks sekarang disediakan oleh koneksi Bailian di `ai-model-settings.json`.

## Jebakan yang Sudah Dilalui

- Penjaga worktree akan menghadang perintah shell yang kompleks: mengubah file pakai Edit atau skrip python kecil.
- Jangan menyentuh WIP di checkout repositori utama; git stash dipakai bersama worktree lain, jangan pakai `git stash` telanjang.
- File pengaturan kompatibel ke depan untuk versi: nilai enumerasi baru harus ditoleransi versi lama (lihat `known_image_api`). Setelah mengubah backend harus **restart server tes**, jika tidak proses lama membaca pengaturan baru akan error.
- Setelah paralel, tes yang bergantung urutan pemanggilan sesekali gagal: mock harus cocokkan berdasarkan konten, tidak boleh berdasarkan urutan pemanggilan.
- Waktu kata tingkat Whisper: selama ada tumpang-tindih waktu kata apa pun di seluruh file, semuanya batal, dalam pengujian nyata tidak pernah menghasilkan apa pun. Harus membersihkan waktu kata dulu baru menyambungkan (sudah ditunda).
- Deteksi subtitle keras terlalu sensitif akan menganggap logo stasiun dan PPT sebagai subtitle: dipecahkan dengan pengecualian tepi + penolakan visual, setelah mengatur parameter lakukan regresi dengan tiga item Dafoe, DevDay, TIM.
- Pembuatan gambar: nama orang yang ditulis model sendiri sering salah → jangan biarkan model menulis nama; pemotongan akan memotong judul → minta per ukuran lalu lengkapi tepian.
- Pengguna pernah menolak `rm -rf` seluruh direktori untuk membangun ulang demo: membangun ulang harus timpa di tempat atau ganti direktori baru, konfirmasi dulu sebelum menghapus.

## Tinjauan Pra-Rilis (2026-10-01)

Cara: gstack `/review`, empat tinjauan paralel (kebenaran dan konkurensi, keamanan, frontend dan DESIGN.md, red team adversarial). Mesin ini tidak punya Codex, jadi hanya satu pihak Claude saja. QA frontend dengan gstack `/browse` melewati halaman hasil, fragmen cadangan, dan halaman pengaturan pada data tes.

Sudah diperbaiki (commit `0fc14a61`, `a0108d88`, `3b8088c8`, `6931bc1c` dan satu commit setelahnya):
- **Platform bahasa Inggris tidak lagi memunculkan bahasa Tionghoa**. Pengemasan, teks publikasi, subtitle dan pembuka YouTube layar horizontal, judul platform tambahan dan fragmen cadangan, fallback judul publikasi, nama file paket publikasi, tanda tangan berbagi — jalur ini semuanya akan menahan bahasa Tionghoa atau mencoba ulang. Tes regresi di `backend/tests/test_english_only.py`.
- **Fragmen cadangan**: tambah status `preparing`, penjadwalan rendering tidak melihatnya, tidak akan lagi merender video jadi yang tidak diambil bidikannya dan tidak dikemas; klaim adalah operasi atom, klik dua kali tidak akan mempersiapkannya duplikat; setelah persiapan gagal, status seluruh pembuatan akan ditutup, mencoba ulang akan mempersiapkan ulang; setelah layanan restart, versi yang terputus bisa dicoba ulang, tidak akan selamanya mengantre; halaman hasil terus menyegarkan selama persiapan dan rendering.
- **Frontend**: thumbnail 16:9 akan memotong sampul layar vertikal, di paket publikasi diubah menampilkan sampul lengkap; proyek output cepat satu-klik menghilangkan kartu potongan asli yang tidak bisa dibuka; timeout sampul AI tidak lagi menampilkan sukses; setelah teks disimpan langsung ditampilkan; saat judul diisi dua baris tidak melompat posisi.
- **Ketahanan**:
  - Unduhan pembuatan gambar AI: tolak alamat mesin lokal dan jaringan dalam, periksa setiap lompatan, batas atas 40 MB.
  - Pengenalan suara cloud: satu segmen menemui 429 atau 5xx mundur dan coba ulang, setelah gagal tidak lanjut mengirim segmen sisanya.
  - Encoding perangkat keras: saat macet fallback ke encoding perangkat lunak; materi rusak tidak akan mematikan encoding perangkat keras.
  - Penutup video: saat gagal, serahkan video jadi tanpa penutup, jalur font Windows juga sudah diperbaiki.
  - Saat tidak diizinkan mengirim tampilan, tidak memanggil sampul AI, agar model tidak mengarang satu wajah lalu memasang papan nama tamu.
  - Alamat relay yang dikonfigurasi pengguna 1.4 untuk Bailian tidak lagi ditulis ulang.

Penanggung jawab sudah memutuskan dan mengimplementasikan:
- **Sampul AI pengguna lama 1.4**: saat upgrade dikembalikan ke desain lokal. `ai_model_settings.cover_choice_version`: mulai 1.5, setiap penyimpanan akan menulis 1; file tanpa penanda ini (ditulis 1.4) saat dibaca sampul AI-nya mati, model dipertahankan, di pengaturan pilih "AI generate" lalu simpan untuk memulihkan.
- **Video asli sudah dibakar subtitle bahasa Tionghoa, dipublikasikan ke platform bahasa Inggris**: kaburkan pita subtitle asli, lalu tambah subtitle bahasa Inggris. Saat mendeteksi, sekaligus catat posisi pita subtitle (`generation.burned_caption_band`), `Draft.caption_mask` versi bahasa Inggris akan mengaburkan pita ini sebelum penanganan tata letak apa pun (`render._mask_captions`); pengambilan bidikan dan subtitle diperlakukan seperti video asli tanpa subtitle. Diuji pada materi Li Dan × Wang Zuxian: pita subtitle menempati sekitar 74%–98% tinggi layar, subtitle asli sudah tidak bisa dibaca jelas. Tepian atas blok pengaburan adalah tepi keras, perlu dilihat efeknya saat uji asap perangkat asli.

Ditunda (dampak kecil, dicatat):
- Di bawah pengemasan paralel, penghindaran skema warna per fragmen tidak berfungsi (perbedaan gaya mengecil).
- Potongan storyboard video jadi yang sama mungkin mencampur pengkode berbeda, lalu disambung dengan salinan alur (diuji pada mesin ini ffmpeg 7.1 bisa decode normal, ffmpeg versi paket belum diuji).
- Desain sampul menempati thread rendering, memperlambat video jadi berikutnya.
- Tombol tutup popup penilaian memakai karakter ×, bukan ikon.

## Pelengkap Penerimaan Codex (2026-10-01)

Ronde ini memperbaiki berdasarkan umpan balik penanggung jawab: tombol salin duplikat, penutup video otomatis global dan warisan ekspor edit, paginasi subtitle panjang layar horizontal / pemotongan sumber timeline, alur platform dan status tugas sampul AI, toleransi ekor video sumber, dan penggunaan memori paket publikasi serta unduhan.
CLI / MCP menambah entri lengkap output cepat satu-klik; default berbagi pengaturan desktop, mengizinkan direktori data demo independen, kueri tidak akan salah mendeteksi proses produksi lain sebagai restart layanan.
Pilihan layar vertikal sudah dipisahkan dari bahasa, cache template dipisahkan per skenario / tata letak / bahasa, subtitle layar penuh bahasa Tionghoa dipaginasi dua baris, ulasan wawancara bahasa Inggris menyaring bahasa Tionghoa.
Kasus asli DevDay dirender ulang dan lulus; CLI menghasilkan 3 Shorts, MCP menghasilkan 6 item yaitu Douyin bahasa Tionghoa + Shorts bahasa Inggris, semuanya punya video / sampul / teks / ZIP dan penutup video aktual. Cakupan otorisasi dan penerimaan sisanya lihat [RELEASE_1_5.md](RELEASE_1_5.md).
Item yang sudah diperbaiki ronde ini tidak lagi dilacak sebagai tindakan tertunda versi berikutnya; penghindaran skema warna paralel, verifikasi khusus penyambungan lintas pengkode, optimasi thread desain sampul, dan ikon tutup umpan balik tetap ditunda.

Tes tambahan rekan menemukan **CLI / MCP wheel melewatkan ONNX deteksi orang**, dua jenis pengambilan bidikan layar vertikal paket asli fallback; penerimaan sumber kode sebelumnya tidak menutupi celah pengemasan ini.
Model dan lisensi MIT sudah dilengkapi, CI baru ditambahkan: memasang wheel dari luar direktori sumber, mengambil frame ulang dengan materi wawancara asli dan memverifikasi dua jalur pemotongan.
Paket asli dan catatan kegagalan dipertahankan terpisah; setelah diperbaiki, model yang diinstal ulang mengambil bidikan ulang, merender tiga sampel DevDay dan lulus, tes tambahan tidak memanggil model berbayar.
Sampel asli macOS juga memperlihatkan masalah pencocokan font bahasa Tionghoa CoreText, nama keluarga font sudah diperbaiki dan ditambah pemeriksaan huruf hilang ASS aktual; build tag resmi desktop juga perlu memuat perbaikan ini.
Kandidat desktop Windows sudah menyelesaikan upgrade penimpaan, setelah instalasi tes video terputus karena skrip pemeriksaan salah memakai field yang dikembalikan, setelah diperbaiki perlu dijalankan ulang; detail lihat [Catatan item terblokir wheel di RELEASE_1_5.md](RELEASE_1_5.md).
Penutupan tes ulang: kode `ee73e594` CI penuh semua hijau (1101 passed, 2 skipped); upgrade penimpaan lengkap Windows / video lokal / deteksi orang wheel instalasi baru dan pemeriksaan font bahasa Tionghoa semua lulus.
Rekan perlu memperbarui ke `dist/autoclip-1.5.0-cli-mcp-test-ee73e594.zip`, versi yang sama harus diinstal ulang paksa; catatan paket asli dipertahankan, biaya model tes tambahan nol. Sumber kode kandidat desktop macOS baru adalah `e3e57236`, commit berikutnya hanya menerapkan nama font yang sama ke platform lain, perilaku macOS konsisten; tag resmi memakai sumber kode akhir.

## Tindakan Tertunda (berurutan)

1. [x] Direktori demo sudah dibangun ulang (2026-10-01): 10 materi 42 set hasil akhir, semua sampul dihasilkan 88API GPT.
2. [x] Tepian hitam sampul AI layar vertikal: GPT Image 2.x langsung menghasilkan gambar per rasio platform; saat rasio tidak cocok, lengkapi dengan perpanjangan tepi gambar.
3. [x] QA frontend (`/browse`), masalah sudah diperbaiki.
4. [x] `origin/main` tidak ada commit baru, tidak perlu sinkronisasi. Backend 1032 passed, frontend 198 passed, typecheck, lint, build semua lulus; `/review` sudah selesai (lihat bagian di atas).
5. [x] Penutupan dokumen: CHANGELOG, COST_PER_VIDEO (data pengenalan suara cloud), PIPELINE_V2_PLAN sudah diperbarui.
6. [x] Dua hal yang diputuskan penanggung jawab sudah diimplementasikan (lihat bagian di atas).
7. [x] Versi desktop / Python / CLI / MCP diseragamkan ke 1.5.0, paket kandidat dan penjelasan penerimaan lihat [RELEASE_1_5.md](RELEASE_1_5.md).
8. [ ] **Tanya penanggung jawab dulu**, baru tag dan rilis Pre-release; Windows + macOS uji asap → periode observasi → `promote-release.yml` menjadi resmi.
9. [ ] Konfirmasi penanggung jawab sebelum membersihkan konfigurasi tes yang sensitif; ronde ini sesuai permintaan penanggung jawab tidak menghapus / mengommit link lunak `frontend/node_modules` dan `benchmarks/fast_output/reports/`. Konfigurasi sementara penerimaan model asli baru ada di `/private/tmp/autoclip-1.5-cli-demo`, paket serahan tidak memuat kunci.
10. Ditunda ke versi berikutnya: waktu kata tingkat Whisper; template kategori animasi penjelasan, rekam layar, dan split-screen jualan.

## Penutupan Rilis 2026-10-01

Penanggung jawab sudah mengotorisasi melengkapi pengukuran klien lalu menggabungkan main, menandai v1.5.0 dan merilis; tidak meminta lagi otorisasi gabungan/tag. Tinjauan ulang alur baru lihat [Penerimaan Pengukuran](analytics/QUICK_OUTPUT_RELEASE_1_5.md). Build tag resmi secara serentak merilis wheel CLI/MCP dan ZIP tanpa kunci, agar rekan tidak terus memakai paket kandidat lama.

P1 baru dari rekan (video YouTube panjang tidak ada tugas tapi terus rendering) sudah diperbaiki: setiap platform dulu memfilter kelayakan durasi, baru memilih sepuluh kandidat layak, saat distribusi tidak ada tugas tentukan status akhir dengan jelas. Ditambah 5 regresi, kasus asli 03 diulang independen terpisah dari catatan biaya/kegagalan asli; detail lihat [Catatan item terblokir video panjang](RELEASE_1_5.md). Paket kandidat lama `ee73e594` tidak memuat perbaikan ini, tes rekan resmi harus memasang wheel tag akhir yang baru.
