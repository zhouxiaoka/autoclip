# Penerimaan Rilis 1.5.0 dan Tes Kolega

Diperbarui: 2026-10-01. Konfigurasi desktop, Cargo, paket Python, CLI, MCP semuanya **1.5.0**.

## Tag Resmi dan Entri Pengantaran

[PR #250](https://github.com/zhouxiaoka/autoclip/pull/250) sudah digabung, tag `v1.5.0` ditetapkan di main `e940f5aef485409b13950c405fab6a9344376c88`. PR dan [CI main penuh](https://github.com/zhouxiaoka/autoclip/actions/runs/36872311072) semuanya hijau, tes khusus pembersihan koneksi asinkron Windows juga lulus.

Paket final dihasilkan oleh [build tag dual-platform](https://github.com/zhouxiaoka/autoclip/actions/runs/36873288668); [Release 1.5.0](https://github.com/zhouxiaoka/autoclip/releases/tag/v1.5.0) sudah dirilis resmi sebagai latest. SHA256 sembilan aset publik sudah dicocokkan, tanda tangan paket pembaruan macOS / Windows semuanya terverifikasi lulus, `releases/latest/download/latest.json` publik sudah dikonfirmasi mengembalikan 1.5.0. Nama paket kandidat di bawah adalah catatan penerimaan historis, paket `ee73e594` belum memuat perbaikan video panjang YouTube terakhir. Pembaruan kandidat versi yang sama harus memaksa pemasangan ulang, tidak boleh hanya memeriksa `--version`.

[CI smoke](https://github.com/zhouxiaoka/autoclip/actions/runs/36876463485) paket instalasi Windows resmi lulus: upgrade overwrite 1.4→1.5, jendela desktop dan backend bawaan, konfigurasi provider, pemrosesan video lokal + SRT, serta deteksi orang/font dari wheel resmi. Sisi model memakai fixture protokol mesin lokal, tidak ada pemanggilan berbayar baru. Backend bawaan paket resmi macOS, enam template teks, serta framing aktual, font, dan kredit penutup dari podcast Tionghoa / podcast Inggris / wawancara Inggris semuanya lulus; wheel publik sudah diterima di cold install di luar checkout.

Putaran ini didorong sesuai permintaan penanggung jawab untuk merilis resmi secepatnya. Windows belum ada penerimaan antarmuka manusia di perangkat asli, periode observasi penuh belum selesai; kedua pembatasan ini sudah dinyatakan eksplisit di Release resmi, situs resmi diperbarui terpisah oleh penanggung jawab. Cabang `worktree-project-diagnosis`, baseline serah-terima `723eefbd`; baseline ini dan status paket kandidat di bawah keduanya adalah catatan historis.

### Penutupan issue komunitas

Sesuai permintaan penanggung jawab, 25 balasan terkait rilis/penerimaan/reproduksi sudah dikirim, melengkapi entri unduhan resmi untuk "sudah digabung tetapi belum dirilis" sebelumnya. [Issue #96 yang dipin](https://github.com/zhouxiaoka/autoclip/issues/96) sudah diperbarui ke 1.5.0; [pemotongan pembicara dan sampul #115](https://github.com/zhouxiaoka/autoclip/issues/115) sudah ditutup sebagai completed dan ditandai shipped, perbaikan lain yang sudah selesai dipertahankan status penutupan aslinya. Umpan balik Whisper baru [#247](https://github.com/zhouxiaoka/autoclip/issues/247) / [#249](https://github.com/zhouxiaoka/autoclip/issues/249) sudah dijelaskan langkah upgrade dan pelengkap log, dipertahankan terbuka dan ditandai needs-info; #116 perbandingan kualitas, #124 peninjauan video manual, #122 paket Intel Mac, dan #119 tanda tangan sistem tetap dipertahankan terbuka, rilis kali ini tidak diklaim menyelesaikan urusan-urusan itu.

## Perbaikan Penerimaan yang Selesai Putaran Ini

- Kartu video jadi hanya mempertahankan "Salin Teks Publikasi", penyalinan aktual tidak menyertakan atribusi AutoClip. Teks pertumbuhan aslinya adalah "Diedit dengan AutoClip · alamat GitHub"; kredit penutup video tetap fitur merek yang independen.
- Pengaturan → Aplikasi menambah saklar kredit penutup merek otomatis, default menyala. Memengaruhi editing/ekspor produksi otomatis, fragmen cadangan, dan draft otomatis berikutnya; video yang sudah dihasilkan tidak ditulis ulang. Hasil penambahan aktual dicatat, saat kredit penutup gagal, video isi dipertahankan.
- Halaman impor menyediakan tata letak layar vertikal: default per platform / gaya wawancara (jendela orang) / gaya podcast (layar penuh). Platform tetap menentukan bahasa, rasio layar, dan batas durasi; platform yang ditambahkan serta fragmen cadangan mewarisi pilihan proyek ini.
- Versi podcast Tionghoa berpaginasi dua baris; versi wawancara Inggris menyaring judul Tionghoa, subtitle, komentar, dan nameplate. Cache template sekaligus membedakan adegan, tata letak, dan bahasa audiens.
- Subtitle panjang layar mendatar berpaginasi; lebar satu baris dihitung dari budget rasio layar dan ukuran huruf, satu subtitle maksimal dua baris per layar. Lebih dahulu berpaginasi di garis waktu asli, baru dipotong jadi video jadi; subtitle template hasil kemasan dan editing juga mengikuti garis waktu sumber.
- Desain ulang sampul AI masuk ke alur platform Studio, mempertahankan rasio platform seperti Xiaohongshu; permintaan yang digabung, status dikembalikan apa adanya, saat gagal sampul asli dipertahankan, penulisan sampul diatomisasi.
- Segmen konten yang sedikit melewati akhir video sumber dipotong ke durasi valid; fragmen tak valid tidak lagi menyeret seluruh produksi.
- Paket publikasi dihasilkan di disk, unduhan desktop ditulis per segmen; unduhan bernama sama tidak menimpa file existing, saat gagal unduhan yang rusak dibersihkan.
- Entri CLI / MCP baru memakai alur produksi satu-klik lengkap dari Studio desktop, mengantar video, sampul, teks, dan paket publikasi; perintah potongan lama tetap kompatibel.
- Mulai CLI / MCP juga memasang perbaikan pembersihan putuskan koneksi Python 3.13 Windows, mempertahankan perilaku pelepasan koneksi jaringan yang sama dengan desktop; platform dan versi Python lain tidak diubah.

## Verifikasi Mesin Lokal

Lingkungan: macOS 26.6.2, Python 3.13.2; render video nyata memakai FFmpeg 7.1.1 dari sumber daya pengemasan desktop.
Ini bukan penerimaan upgrade overwrite paket instalasi, dan tidak bisa menggantikan tes Windows.

| Pemeriksaan | Hasil |
|---|---|
| Regresi backend penuh | PR final 1106 passed, 2 skipped; subtitle / dua tata letak / isolasi bahasa / status dan mulai headless / font Tionghoa aktual / urutan platform video panjang semuanya tercakup |
| Frontend | Final 198 passed; typecheck, lint, build produksi lulus |
| Regresi unduhan Rust | 5 passed, mencakup respons HTTP tersegmentasi nyata, pembersihan unduhan terpotong, dan tidak menimpa file existing |
| `python -m backend.eval` | Dua kasus golden lulus |
| `python scripts/bump_version.py --check` | Lima lokasi versi semuanya 1.5.0 |
| Cek dokumen / runtime ringan | Delapan README konsisten; tes asyncio Windows setelah mengisolasi dependensi aplikasi 13 passed, 1 skipped di mesin lokal (item Windows asli dijalankan CI); regresi bisnis terkait 38 passed, CLI / MCP 23 passed |
| Browser | Kredit penutup default menyala, setelah dimatikan tetap terpelihara saat refresh; tombol salin hanya satu dan tanpa atribusi; opsi layar vertikal dapat diganti |
| CLI model nyata | Input DevDay 181 detik → 3 video jadi Shorts, video / sampul / teks / ZIP lengkap, kredit penutup ditambahkan aktual, tidak ada peringatan render |
| Render jendela wawancara Inggris | Memakai kemasan Inggris yang sudah dihasilkan, merender offline fragmen editing 8 detik, subtitle normal, kredit penutup sukses, tidak ada peringatan |
| MCP model nyata | Handshake klien stdio 1.5.0, memanggil tool baru → total 6 video jadi layar penuh Douyin Tionghoa + Shorts Inggris, paket publikasi lengkap, tidak ada peringatan render |

Penerimaan model nyata mendapat otorisasi penanggung jawab, hanya mengirim subtitle dan frame sampel fragmen OpenAI DevDay publik ke Bailian `qwen-plus` / `qwen3-vl-plus`, pembuatan gambar AI dimatikan.
Durasi video jadi MCP sekitar 45,8 / 17,7 / 87,8 detik (masing-masing dua bahasa), kedua sisi memakai framing orang aktual, Tionghoa tidak dipaksakan sebagai satu kata Inggris memenuhi layar.

### Kasus subtitle layar penuh layar mendatar

Proyek asli `7c3ac491-0047-4eab-b965-45ee5e87a9e3`, output bermasalah `2baf754928874bb8bc3e75e5881b8610`.
Satu cue SRT asli dari 573,520 sampai 668,080 detik, sekitar 95 detik, 1518 karakter; versi layar mendatar lama tidak punya `line_limit`, seluruh paragraf ditampilkan sekaligus.
Celah lain adalah memotong cue lebih dahulu baru berpaginasi, memotong bagian tengah akan membagikan ulang seluruh teks. Sekarang dua jalur disatukan: lebih dahulu berpaginasi sesuai garis waktu sumber, baru memotong.
Materi dan rentang waktu yang sama dirender ulang menghasilkan video jadi 183,07 detik, 1920×1080, termasuk kredit penutup, tidak ada peringatan; peninjauan sampel 0,3, 4, 64,1 detik semuanya berpaginasi dua baris.
Video jadi existing tidak ditulis ulang, perlu dihasilkan / diekspor ulang; cache subtitle ekspor lama memakai kunci versi baru.

Cue panjang tanpa waktu tingkat kata yang andal tetap memperkirakan waktu paginasi berdasarkan panjang teks. Versi ini menyelesaikan masalah tata letak dan pemotongan, presisi sinkronisasi per kata tetap dipengaruhi kualitas waktu ASR asli; pembersihan waktu kata Whisper ditunda sesuai rencana.

## Setelah Kolega Menerima Paket Tes

### Item Penghalang Publikasi Framing Orang Wheel (2026-10-01)

Kolega menemukan wheel tes lama lupa mengemas `face_detection_yunet_2023mar.onnx`, wawancara / gaya podcast karenanya mundur ke layar mendatar penuh.
Sumber kode dan paket desktop memuat file itu; penerimaan model nyata sebelumnya dijalankan dari sumber kode, pemeriksaan wheel lama hanya mencakup entri, font, dan kredit penutup, terlewat deteksi orang setelah pemasangan baru.
Sudah memperbaiki `pyproject.toml`, sekaligus mengemas ONNX dan lisensi MIT; CI menambah pemeriksaan yang mengekstrak frame dari video wawancara nyata setelah memasang wheel, dan menghasilkan dua jalur pemotongan.

Paket asli dipertahankan di `dist/rejected-cli-mcp-e23dc999/`, SHA256 ZIP-nya `543c7f1f819a7d5c3981e2daa9c0b2b7a39a4b4dce3245737e0bcd5c80b2f418`, dinyatakan jelas tidak bisa dijadikan versi yang lulus penerimaan.
Pemeriksaan paket instalasi yang sama melaporkan model hilang untuk wheel asli, lulus untuk wheel yang sudah diperbaiki. Selain itu, memakai materi dan kemasan DevDay yang sudah ada, setelah menghapus semua jalur framing lama, mendeteksi dan merender ulang dari model yang sudah dipasang: tiga sample pendek podcast Tionghoa, podcast Inggris, wawancara Inggris: 1080×1920, kredit penutup aktual sukses, tidak ada peringatan.
Tes pelengkap tidak memanggil model berbayar, biaya model baru nol; catatan dan biaya penerimaan model asli dipertahankan. Bukti tes ulang di `dist/acceptance-1.5/wheel-framing-report.json`, `wheel-portrait/report.json`.

Peninjauan sampel video jadi aktual juga menemukan ketidakcocokan nama family font: CoreText macOS mengubah `Noto Sans SC` asli mundur ke font alfabet Latin, Tionghoa menampilkan kotak; CI Linux bergantung pada font Tionghoa sistem sebagai cadangan, tidak memakai font bawaan paket.
Sudah disamakan memakai nama family dari file, `Noto Sans SC Thin`. Regresi sumber kode dan validasi wheel yang dipasang keduanya menambah render ASS nyata, memastikan cocok dengan font bawaan paket dan tidak ada karakter hilang.

Build kandidat desktop `36860101368` pengemasan macOS / Windows sudah lulus; upgrade overwrite Windows 1.4→1.5 juga sudah sukses.
Pemeriksaan video setelah pemasangannya terputus karena skrip tes menulis salah medan `success` tes koneksi teks menjadi `ok`, skrip sudah diperbaiki, smoke pemasangan penuh masih harus dijalankan ulang, tidak boleh dihitung lulus.

Tes ulang sudah selesai: [CI penuh](https://github.com/zhouxiaoka/autoclip/actions/runs/36865434865) untuk commit kode `ee73e594` semuanya hijau, pemeriksaan deteksi dan font Tionghoa setelah memasang wheel di Linux lulus.
[Tes pelengkap Windows penuh](https://github.com/zhouxiaoka/autoclip/actions/runs/36865502695) juga lulus: upgrade overwrite 1.4→1.5, mulai desktop, produksi video lokal nyata, serta deteksi orang dan pencocokan font Tionghoa dari wheel baru; pemanggilan model memakai fixture protokol mesin lokal, tidak ada pemanggilan berbayar.
Pemeriksaan wheel baru mesin lokal macOS lulus; tiga sample sekitar 46 detik framing / font / kredit penutup aktual ada di `dist/autoclip-1.5.0-portrait-demo-e3e57236.zip`.
Verifikasi entri tes tidak bisa menggantikan penerimaan antarmuka penuh, tautan, dan tanpa subtitle di bagian berikut; build tag resmi tetap harus memakai sumber kode final.

File mesin lokal di `dist/acceptance-1.5/`; paket instalasi CLI / MCP untuk kode yang sudah diterima adalah `dist/autoclip-1.5.0-cli-mcp-test-ee73e594.zip`, `dist/autoclip-1.5.0-cli-mcp-test.zip` menunjuk ke paket baru yang sama.
Isi paket: Python wheel, `requirements.txt` dengan dependensi ditetapkan, penjelasan ini, panduan pemakaian CLI / MCP, dan contoh konfigurasi model tanpa kunci nyata.
Paket tidak memuat konfigurasi model pengembang, database, `node_modules`, atau laporan benchmark. Hash paket tes tercatat di file SHA256 di sampingnya.

```bash
# Setelah mengekstrak ke satu direktori, buat lingkungan virtual milik sendiri. Disarankan Python 3.11, FFmpeg / FFprobe harus di PATH.
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install --force-reinstall --no-deps autoclip-1.5.0-py3-none-any.whl
autoclip --version

# Reuse konfigurasi model desktop yang sudah disimpan; subtitle yang sudah ada dapat melewati pengenalan suara.
autoclip produce /absolute/path/talk.mp4 --srt /absolute/path/talk.srt --platform douyin --portrait-style podcast --json
autoclip outputs PROJECT_ID --export-kits
```

Windows memakai `.venv\Scripts\Activate.ps1` untuk mengaktifkan. `command` klien MCP memakai jalur absolut `autoclip` dalam lingkungan virtual itu, `args`-nya `["mcp"]`.
Versi kandidat masih 1.5.0, memperbarui wheel kandidat lama harus memaksa pemasangan ulang, menghindari pemasangan biasa mempertahankan kode lama. Sebelum demo disarankan memasang `opencv-python-headless>=4.10`; aplikasi juga akan mengunduh runtime pengenalan orang sesuai kebutuhan.
Setelah memanggil `get_version`, gunakan `start_quick_output` + `get_quick_output_status`, contoh lihat [Panduan CLI / MCP](CLI_AND_MCP.md).
Saat butuh data tes independen, setel `AUTOCLIP_DATA_DIR`, ubah contoh menjadi koneksi dan kunci kolega sendiri, simpan sebagai `ai-model-settings.json` di direktori itu.
Pengenalan suara lokal butuh Whisper yang dapat dipakai; verifikasi model nyata putaran ini memakai SRT existing, belum memverifikasi pemanggilan ASR cloud baru atau unduhan ulang dari tautan nyata.
CLI / MCP dan desktop berbagi format proyek; saat memproduksi di direktori data yang sama, pertahankan satu entri berjalan, membuka CLI lain untuk mengkueri progres boleh.
YouTube layar mendatar saat ini menuntut satu fragmen lengkap minimal 180 detik, jadi demo pendek pilih Shorts atau Bilibili; permintaan layar mendatar input pendek putaran ini sudah dikonfirmasi melaporkan eksplisit tidak ada fragmen panjang yang layak.

## Snapshot Penerimaan Saat Memotong Tag

Bagian ini mencatat cakupan saat memotong tag; pemeriksaan produk resmi lanjutan dan apakah beralih ke latest lihat tautan Release dan build di atas.

- [x] PR final dan CI main semuanya hijau, digabung dan diberi tag `v1.5.0` sesuai otorisasi penanggung jawab 2026-10-01, otomatis lebih dahulu menghasilkan Pre-release.
- [ ] Instalasi Windows overwrite upgrade, instalasi bersih, simpan pengaturan, impor lokal dan dari tautan, pratinjau, ekspor, matikan kredit penutup lalu ekspor lagi.
- [ ] Paket instalasi macOS empat item yang sama; cocokkan proyek dan pengaturan model 1.4 terpelihara.
- [ ] Impor tautan nyata dan transkripsi tanpa subtitle: tiap entri desktop / CLI / MCP periksa data dan produk konsisten.
- [x] Paket instalasi tag resmi dual-platform, daftar pembaruan bertanda tangan, dan aset CLI/MCP sudah dicocokkan, sudah beralih ke latest; putaran ini didorong sesuai permintaan penanggung jawab untuk merilis resmi secepatnya, Windows belum ada penerimaan antarmuka manusia dan periode observasi belum selesai sudah dinyatakan di Release. Situs resmi diperbarui terpisah oleh penanggung jawab.

Versi berikutnya tetap dipertahankan: pembersihan waktu tingkat kata, template penjelasan / rekaman layar / layar terbagi, penghindaran palet warna kemasan paralel, optimasi thread desain sampul, verifikasi khusus splicing lintas encoder, dan ikon penutupan umpan balik berdampak rendah.
Putaran ini tidak menghapus softlink `frontend/node_modules` atau `benchmarks/fast_output/reports/` yang original.

## Penutupan Telemetri Pra-Rilis dan Otorisasi

2026-10-01 penanggung jawab sudah mengotorisasi menggabungkan main, memberi tag v1.5.0, dan merilis. Klien melengkapi telemetri paket publikasi, status akhir background sampul AI, retry satu item / produksi cadangan, pemilihan tata letak, pengaturan kredit penutup, serta hasil penambahan aktual / penurunan tingkat; frontend 198 passed, typecheck/lint/build lulus, rincian lihat [Penerimaan Telemetri](analytics/QUICK_OUTPUT_RELEASE_1_5.md). Tag resmi setelah build dual-platform sukses, dibangun dari commit yang sama dan cold install CLI/MCP wheel diterima, ditemani ZIP tanpa kunci dan SHA256.

## Item Penghalang Publikasi Urutan Kandidat Video Panjang YouTube (2026-10-01)

Dari 21 kandidat kasus 03 kolega, satu-satunya fragmen panjang yang layak berada di luar sepuluh besar global; versi original lebih dahulu memilih sepuluh besar baru menyaring per 180 detik, menyisakan satu versi `on_demand` 213,306 detik, tidak ada tugas render, tetapi generation terus `rendering`. Status original, reproduksi, dan patch usulan ada di `fixes/` direktori penerimaan kolega, patch tidak diterapkan ke paket instalasi lama.

Sekarang sudah per platform lebih dahulu menyaring kelayakan, baru memilih sepuluh besar dari kandidat yang layak. Cadangan dipertahankan; saat semua kandidat tidak layak, tetap menolak secara eksplisit, tidak menurunkan persyaratan durasi video panjang YouTube. Saat distribusi gagal atau hanya tersisa cadangan, tidak ada tugas yang dapat dijalankan, status akhir gagal dilengkapi, menghindari CLI/MCP menunggu tak terbatas. 5 regresi baru mencakup fragmen panjang skor rendah satu item, tiap platform memilih sepuluh besar, tidak ada fragmen layak, hanya ada cadangan, dan draft hilang.

Regresi tertarget 126 passed; setelah penyelesaian status terakhir dan penyesuaian aturan kelayakan yang dibagikan, regresi terkait cadangan / impor cerdas 79 passed. Video, subtitle, kandidat lengkap, dan batas yang sudah disempurnakan dari kasus 03 asli diputar ulang di direktori terisolasi, memakai wheel yang baru dipasang dan render nyata, tidak menyentuh catatan gagal original, tidak menambah biaya model. Hasil tes ulang ditulis terpisah ke `dist/acceptance-1.5/`, tidak menjadikan Bilibili 03R sebagai bukti video panjang YouTube lulus.

Replay paket instalasi sudah lulus: 21 kandidat dipertahankan, 20 kandidat pendek dikecualikan, satu-satunya fragmen panjang yang layak otomatis menghasilkan video 1920×1080, 215,13 detik (termasuk kredit penutup 1,8 detik aktual), tidak ada peringatan render; sampul hasil desain otomatis lengkap dengan ZIP video/teks, proses independen CLI dan MCP keduanya mengembalikan `completed`. Analisis kandidat dan reuse batas putaran ini memakai cache original, teks memakai penurunan tingkat offline tanpa model, tidak boleh berdasarkan ini mengklaim penerimaan teks model video panjang baru. Laporan adalah `youtube-long-case03-replay.json` beserta status CLI/MCP terkait, bukti gagal dan biaya original dipertahankan.
