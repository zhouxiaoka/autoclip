# Diagnosis Lengkap dan Penilaian Iterasi AutoClip

Tanggal: 2026-09-30. Baseline kode: `c2625752` (main / #232). Laporan ini diselesaikan di worktree terisolasi `worktree-project-diagnosis`; analisis hanya-baca, tidak mengubah kode produk, remote, Issue, atau Release.

## Kesimpulan Satu Kalimat

Yang paling langka di AutoClip saat ini bukan fitur, melainkan **membuat pengguna yang mengunduh versi desktop secara stabil memperoleh video jadi yang dapat dipakai di tugas materi nyata pertama, dan membuktikan bahwa hal itu sedang terjadi**.

Proyek sudah punya sisi produk yang cukup kuat: Studio, konfigurasi model, proyek contoh, jalur subtitle dan visual, editing, ekspor, publikasi, CLI/MCP. Terus memperluas model, membuat workflow iklan akuisisi gim, atau menambah lebih banyak kemampuan editing akan memperlebar permukaan validasi, tetapi tidak akan menyelesaikan sinyal pengguna utama saat ini: pengguna Windows yang gagal di tahap impor, transkripsi, pemrosesan, dan pratinjau hanya menerima umpan balik yang umum.

Enam minggu ke depan seharusnya hanya melayani satu metrik bintang utara:

> Di antara perangkat desktop yang menyetujui statistik anonim, proporsi yang berhasil menyimpan satu video jadi dalam 24 jam setelah memulai tugas pertama kali dengan **materi milik pengguna sendiri**.

Proyek contoh, proyek preset, niat unduhan browser, dan keberhasilan permintaan jaringan tidak boleh dihitung sebagai sukses metrik ini. Telemetri saat ini belum cukup untuk menghitungnya secara andal; standar dan korelasi harus lebih dahulu dilengkapi.

## Snapshot Bukti

| Sinyal | Pengukuran / Fakta yang Diketahui | Penilaian |
| --- | --- | --- |
| Jangkauan komunitas | GitHub 14 hari terakhir 43,130 views, 18,268 unik; 6,558 clones, 2,747 peng-clone unik; bintang 9,050, fork 1,668 | Akuisisi bukan hambatan saat ini, trafik sudah cukup untuk memperlihatkan masalah keandalan produk |
| Struktur sumber | GitHub, X, Google adalah tiga sumber teratas; ringkasan README punya 16,070 pengunjung unik | README dan rantai unduhan adalah entri bernilai tinggi, layar pertama beranda harus lebih dahulu melayani keberhasilan pertama |
| Unduhan versi | Setelah v1.4.0 dirilis 9/27 sudah ada 911 unduhan installer Windows, 200 unduhan DMG | Unduhan Windows sekitar 82% dari unduhan paket instalasi yang diketahui, harus memakai Windows sebagai baseline rilis |
| Struktur umpan balik | 40 Issue terbuka: 18 Windows, 18 bug, 24 from-app, 11 duplikat, 5 needs-triage; banyak judul baru-baru ini "processing failed" "tidak bisa impor" "not working" | Umpan balik bukan kasus tepi yang sporadis, melainkan sinyal berulang kegagalan alur utama |
| Tes engineering | Tes backend lengkap worktree saat ini: `721 passed, 1 skipped`, 92 detik | Proteksi regresi backend kuat, tetapi tidak bisa menggantikan verifikasi perangkat pengguna, paket instalasi, dan jaringan nyata |
| Pemeriksaan statis | `ruff check backend` melaporkan 3,943 item, di antaranya 2,503 item dapat diperbaiki otomatis; CI mengatur Ruff sebagai `continue-on-error` | Utang statis sangat tinggi. Saat ini tidak seharusnya membersihkan seluruh repo, lebih dahulu memasukkan kode baru dan aturan berisiko tinggi ke gerbang |
| Alur rilis | `RELEASE_CHECKLIST.md` sudah menyatakan jelas Pre-release → smoke perangkat asli dual-platform → periode observasi → promote | v1.4.0 pada 9/27 sudah dirilis langsung sebagai latest; sesudahnya umpan balik impor/pemrosesan Windows terus muncul. Alur sudah ditulis, tetapi belum menjadi kebiasaan eksekusi yang keras |

Trafik GitHub hanya mempertahankan jendela 14 hari terakhir; hitungan unduhan memuat unduhan duplikat dan unduhan `latest.json` updater, tidak boleh dianggap jumlah pengguna aktif.

## Status Produk Saat Ini

### Bagian yang Sudah Dilakukan Benar

1. **Arah interaksi Studio benar.** Entri saat ini terpadu `CreativeImport → /studio/import → rekomendasi/konfirmasi → produksi → editing draft → ekspor`, dan produksi formal tidak dimulai sebelum konfirmasi, lihat [HANDOFF.md](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/HANDOFF.md:8) dan [CreativeImport.tsx](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/frontend/src/features/studio/CreativeImport.tsx:24). Ini lebih mendekati alur editing nyata dibanding yang lama "setelah satu-klik proses baru ternyata hasilnya tidak benar".
2. **Halaman kosong pemula sudah terisi.** Jendela konfigurasi pertama dan proyek contoh yang dapat diedit menurunkan ketidakpastian "langkah berikutnya saya apa". Proyek contoh adalah entri pengalaman, tidak boleh dijadikan bukti aktivasi nyata.
3. **Sudah ada perbaikan tertarget untuk gangguan Windows baru-baru ini.** Sudah dilengkapi ffprobe timeout, ekstraksi thumbnail, thumbnail impor lokal, preview kompatibilitas, pembersihan subprocess, detail lihat [Triage Umpan Balik](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/docs/FEEDBACK_TRIAGE_2026-09-28.md:7). Arahnya benar, tetapi perbaikan ini belum divalidasi jalur end-to-end di perangkat Windows asli.
4. **Penilaian produk auto-frame masuk akal.** Implementasi baru memilih crop berdasarkan perpindahan lensa, wajah, dan aktivitas mulut berbicara; saat tidak mengenali orang, mundur ke layar penuh + latar blur, bukan memaksa memotong layar/materi ajar, lihat [framing.py](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/backend/services/studio/framing.py:1). Ini peningkatan kualitas, bukan pengganti masalah keandalan saat ini.
5. **Batas privasi secara keseluruhan hati-hati.** PostHog tidak menangkap DOM otomatis, tidak merekam layar, URL/referrer dinonaktifkan; medan eksternal Studio memakai whitelist, lihat [posthog.ts](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/frontend/src/analytics/posthog.ts:73) dan [workflow.ts](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/frontend/src/analytics/workflow.ts:8). Perluasan telemetri selanjutnya harus terus mempertahankan batas ini.

## Diagnosis Penting

### P0: Disiplin Rilis Terpisah dari Rilis Aktual

`RELEASE_CHECKLIST.md` mensyaratkan tag lebih dahulu menjadi Pre-release, Windows dan macOS keduanya selesai instal/impor/produksi/simpan, observasi 24 jam baru promote, lihat [RELEASE_CHECKLIST.md](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/RELEASE_CHECKLIST.md:40) dan [RELEASE_CHECKLIST.md](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/RELEASE_CHECKLIST.md:47). Tetapi v1.4.0 sudah latest; sesudahnya masih muncul umpan balik kegagalan alur utama from-app #224, #225, #230, #231, dan lainnya.

Ini tidak berarti v1.4.0 pasti punya akar penyebab yang sama, tetapi menunjukkan penilaian rilis "build dan CI lulus" masih menggantikan "perangkat pengguna nyata dapat menyelesaikan tugas". Windows menyumbang sekitar 82% unduhan paket instalasi yang diketahui, Windows bukan platform sekunder.

**Penilaian: hentikan rilis fitur ronde berikutnya.** Hanya gabungkan perbaikan S1/S2 yang meningkatkan produksi pertama Windows, diagnostik error, dan gerbang rilis. Rilis rutin berikutnya harusnya batch keandalan `1.4.x`, tidak menyisipkan kemampuan produk baru.

### P0: Alur Utama Pengguna Tidak Punya Loop Kegagalan yang Dapat Dijelaskan

Saat beranda mengintersepsi impor pengguna yang belum dikonfigurasi, hanya ditampilkan "lebih dahulu hubungkan layanan AI, baru impor video", lihat [CreativeImport.tsx](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/frontend/src/features/studio/CreativeImport.tsx:24). "Koneksi dan Simpan" di jendela konfigurasi pertama hanya memanggil simpan, tidak melakukan tes koneksi; Key yang salah baru terungkap saat produksi aktual, lihat [FirstRunSetup.tsx](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/frontend/src/features/settings/FirstRunSetup.tsx:46) dan [useModelSettings.ts](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/frontend/src/features/settings/useModelSettings.ts:108).

Ini juga tidak konsisten dengan yang tertulis di README "simpan setelah tes koneksi", lihat [README.md](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/README.md:156). Pengguna secara alami akan memahami "sudah disimpan" sebagai "sudah dapat dipakai".

Jalur kegagalan umum saat ini setidaknya: backend belum dimulai, kredensial model tidak valid, model tidak mendukung kemampuan yang dipilih, Whisper belum dipasang, unduhan dibatasi Cookie/wilayah/situs, ffprobe atau encoding macet, materi asal tidak dapat didekode WebView, respons terstruktur LLM gagal, render gagal, unduhan sistem tidak tersimpan. Semua itu tidak boleh terus dipadatkan jadi "pemrosesan gagal".

**Penilaian: versi berikutnya harus memberi satu aksi untuk tiap jenis kegagalan.** Misalnya tes ulang koneksi, pasang komponen suara, ganti ke SRT, pilih Cookie browser, hasilkan preview kompatibilitas, lihat paket diagnostik lokal, ulang tahap saat ini. Jangan hanya menambah lebih banyak kode error atau lebih banyak toast.

### P0: Metrik Sukses Inti Belum Dapat Diukur, dan Akan Terkontaminasi Proyek Contoh

main menambah `example_project_opened`, tetapi event hanya dikirim setelah API create sukses, sebelum lompat halaman; tidak dapat membedakan dibuat/dipakai ulang, dan tidak menyatakan halaman benar-benar terlihat. Lebih penting lagi, proyek contoh dapat diedit, dirender, diunduh, tetapi `sample/user/unknown` tidak dijalanikan ke draft Studio, ekspor, dan event simpan.

Workflow Studio existing demi privasi tidak mengunggah ID proyek/tugas; ini membuat produksi konkuren, retry, ekspor lagi, dan pemulihan status akhir tidak dapat dikorelasikan secara andal. `workflow.ts` juga langsung mencatat `analysis.status=failed` saat ini sebagai kegagalan saringan, tanpa memvalidasi apakah milik production, lihat [workflow.ts](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/frontend/src/analytics/workflow.ts:144).

**Penilaian: telemetri bukan "menambah klik tombol lagi".** Harus lebih dahulu memperbaiki kontrak data: `flow_id / attempt_id / artifact_id` acak lokal, `material_origin` terkontrol, ringkasan status akhir yang tidak dapat diubah, dan `unknown` yang jelas. Jangan mengunggah nama file, URL, subtitle, teks bebas model, atau ID internal proyek.

### P1: Dokumen Strategi Produk Saling Bertentangan, Mudah Menghabiskan Waktu Pemeliharaan yang Terbatas

Puncak `ROADMAP.md` masih menganggap akuisisi gim, Seed, Jev, dan sample enam minggu sebagai "arah saat ini", lihat [ROADMAP.md](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/ROADMAP.md:3) dan [PRODUCT_PLAN_2026_Q4.md](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/docs/PRODUCT_PLAN_2026_Q4.md:1). Tetapi penanggung jawab kemudian sudah menyatakan jelas: tujuannya pengaruh open source, sepuluh ribu bintang, dan sponsor; hanya 5–10 jam per minggu; akuisisi gim ditunda; lebih dahulu membuat lebih banyak orang berhasil memotong video yang dapat dipakai di awal.

Dua jalur ini melayani pengguna berbeda, standar kualitas berbeda, dan jalur bisnis berbeda. Trafik publik dan Issue saat ini juga mengarah ke masalah pemakaian pertama desktop kreator konten, bukan kekurangan orkestrasi kampanye gim.

**Penilaian: bekukan jalur akuisisi gim.** Pertahankan nilai penelitian existing dan auto-frame yang umum, jangan terus menginvestasikan Seed/Jev/HyperFrames/varian materi akuisisi, sampai dua ambang berikut terpenuhi bersamaan:

- Jalur produksi pertama materi nyata Windows punya bukti stabil;
- Data empat minggu berturut menunjukkan pengguna utama memang punya kebutuhan highlight rekaman gim, dan bukan hanya sekali diskusi.

### P1: Batas Engineering Terlalu Besar, Entri Lama dan Utang Desain Terus Menaikkan Biaya Perbaikan

Kode sekitar 78,921 baris, di antaranya backend sekitar 63,317 baris, frontend sekitar 14,327 baris, Rust sekitar 1,047 baris. Entri utama sudah beralih ke Studio, tetapi `BilibiliDownload.tsx` lama (506 baris), `FileUpload.tsx` (493 baris), `ProjectCard.tsx` lama yang rumit (692 baris), serta beberapa modal publikasi/koleksi masih mempertahankan banyak antarmuka default Ant Design dan logika duplikat.

`HANDOFF.md` sudah mengakui komponen impor lama tidak punya referensi frontend, lihat [HANDOFF.md](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/HANDOFF.md:23). Sistem desain justru mensyaratkan jelas menghindari gradien, chip berwarna, dan status multi-warna, lihat [DESIGN.md](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/DESIGN.md:13). Saat ini `CreateCollectionModal.css`, `AddClipToCollectionModal.css`, `index.css` lama masih punya gradien, warna cyan, dan UI yang berubah warna per skor.

**Penilaian: jangan refactor menyeluruh.** Lebih dahulu, setelah batch keandalan selesai, lakukan satu kali pembersihan terkontrol untuk menghapus entri frontend lama yang tak terjangkau, dan pindahkan beranda, kartu proyek, serta komponen error/progress berfrekuensi tinggi ke primitif `ui/`. Sebelum menghapus, harus mencocokkan dependensi API/CLI/deep link; tidak boleh hanya karena "komponen tidak di-import" menghapus jalur backend.

### P2: Utang Kualitas Statis Benar-benar Ada, tetapi Tidak Boleh Merebut Alur Utama Pengguna

`ruff check backend` saat ini melaporkan 3,943 item, CI menjalankan Ruff dengan `continue-on-error`, lihat [.github/workflows/ci.yml](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/.github/workflows/ci.yml:37). Di antaranya banyak yang dapat diperbaiki secara mekanis: import, modernisasi typing, dan masalah format, juga terselip blind exception, variabel tak terpakai, closure yang berpotensi error, dan sebagainya.

**Penilaian: jangan `ruff --fix` seluruh repo.** Buka satu batch pembersihan berisiko rendah terpisah:

1. CI lebih dahulu mengaktifkan subset `F`, `E9`, `F821`, `F811`, `B` yang memblokir untuk file baru/termodifikasi;
2. Baru kemudian dirapikan secara mekanis, jangan mencampurkan ribuan baris diff format ke perbaikan produk;
3. Saat memperbaiki tiap gangguan Sentry/pengguna berfrekuensi tinggi, sekaligus menghilangkan blind exception dan keluaran error umum di jalur itu.

### P2: auto-frame Eksperiment Bernilai, tetapi Runtime dan Observabilitas Saat Ini Belum Lengkap

auto-frame menjalankan `pip install opencv-python-headless` sesuai kebutuhan di mesin pengguna, tercantum sekitar 45 MB, lihat [framing.py](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/backend/services/studio/framing.py:12). Ini menambah permukaan kegagalan jaringan, proxy, disk, dan instalasi baru. API sudah memakai `auto_frame` memanggil Sentry, lihat [studio.py](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/backend/api/v1/studio.py:352), tetapi whitelist phase Sentry versi yang dikirim tidak memuat nilai itu, lihat [sentry_setup.py](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/backend/core/sentry_setup.py:131), jadi phase akan dilepas.

Frontend juga tidak membedakan perilaku pemicu otomatis, pemicu manual pengguna, deteksi tanpa orang, framing sukses, koreksi manual, dipertahankan akhir, atau ekspor.

**Penilaian: fitur ini tidak memperluas cakupan.** Lebih dahulu melengkapi rantai observasi minimum untuk instalasi runtime, hasil auto-frame, dan adopsi akhir, baru berdasarkan pemakaian nyata menilai apakah terus mengoptimasi algoritma wajah/pembicara.

## Rencana Single-Thread Enam Minggu ke Depan

Maksimal 5–10 jam per minggu, didorong berurutan; penerimaan yang tidak lulus memblokir item berikutnya. "Minggu" di sini adalah wadah beban kerja, bukan komitmen kalender.

| Urutan | Paket Kerja | Hasil Pengguna | Standar Penerimaan | Skala |
| --- | --- | --- | --- | --- |
| 0 | Segera: hentikan pendarahan rilis dan triage | Pengguna baru tidak terus didorong versi yang belum divalidasi | Audit apakah v1.4.0 mengikuti Pre-release/periode observasi; kelompokkan umpan balik from-app baru-baru ini jadi 1–3 Issue pelacakan akar penyebab; nyatakan jelas apakah latest saat ini perlu di-halt | S |
| 1 | Paket penerimaan produksi pertama Windows | Di Windows nyata dapat instal, konfigurasi model, impor, produksi, simpan | Upgrade overwrite di VM atau perangkat asli Windows + instalasi bersih; satu MP4 lokal dan satu tautan; MP4 yang disimpan decode utuh; bukti ditulis ke dokumen rilis | M |
| 2 | Diagnostik dan pemulihan kegagalan | Pengguna tahu langkah berikutnya apa, bukan hanya melihat gagal | Tiap tahap jalur pertama memberi kategori error terkontrol, tombol yang dapat dieksekusi, ringkasan diagnostik tersamar yang dapat dilampirkan ke Issue; minimal mencakup model, Whisper, impor, kompatibilitas video, render, simpan | L |
| 3 | Kontrak data pengguna baru | Dapat menilai benar apakah pengguna benar-benar produksi pertama | material_origin, flow/attempt/artifact, pemanduan first-run, simpan/tes konfigurasi, status akhir/unknown; proyek contoh sama sekali tidak masuk pembilang produksi pertama nyata | L |
| 4 | Pre-release keandalan `1.4.x` | Perbaikan dapat divalidasi dulu di lingkup kecil baru memengaruhi seluruh pengguna | smoke dua platform, penguji Windows, observasi Sentry dan from-app 24–48 jam; baru promote saat sesuai daftar | M |
| 5 | Penutupan layar pertama dan kartu proyek | Pengguna setelah unduh dari README lebih paham dan lebih dapat bertindak | Beranda menyatakan jelas "sample pendek milik sendiri prioritas", contoh hanya entri pengalaman; kartu proyek menyatukan status nyata, pemulihan gagal, dan diagnostik; per DESIGN.md buang gaya AntD lama di layar berfrekuensi tinggi | M |
| 6 | Baseline kualitas dan konvergensi | Meningkatkan kualitas produksi tidak lagi berdasarkan perasaan | 3–5 sample nyata yang dapat didistribusikan ulang dan berlisensi; lembar penilaian manual mencakup batas, judul, subtitle, komposisi, kegunaan; tiap perubahan produk minimal meregresi satu kelompok | M |

### Jeda Eksplisit

- Produksi akuisisi Seed/Jev/gim, integrasi HyperFrames, dan varian iklan.
- Provider, model, platform publikasi, akun, kredit, dan komersialisasi baru.
- 1080p60, Intel Mac, penyegaran UI seluruh repo, penghapusan Ruff seluruh repo.
- Mengganti korelasi bisnis dan bukti status akhir dengan "event telemetri lebih banyak".

Jeda bukan penghapusan. Masuk ke kulkas, tunggu produksi pertama materi nyata, gerbang rilis Windows, dan standar data stabil, baru diurutkan ulang.

## Lima Angka yang Perlu Dilihat Penanggung Jawab Tiap Minggu

1. **Laju produksi pertama nyata tingkat perangkat**: flow independen native saved dalam 24 jam setelah user material import pertama / flow user material pertama yang layak.
2. **Laju kegagalan per tahap**: tes konfigurasi, Whisper, impor, penyaringan, produksi, render, simpan; unknown dicantumkan terpisah.
3. **Laju status akhir tidak diketahui**: dari attempt yang terdaftar dan matang, proporsi yang tidak punya bukti status akhir. Saat nilai ini tinggi, dilarang menafsirkan laju konversi.
4. **Kepadatan kegagalan per versi Windows dan macOS**: memakai jumlah flow atau perangkat gagal nyata, bukan total event exception.
5. **Laju lompatan dari contoh ke materi nyata**: setelah mencoba contoh, dalam 7 hari flow user material lain berhasil diantar. Ekspor contoh itu sendiri tidak dicatat sukses.

Lebih dahulu menganalisis per perangkat, jangan berpura-pura tahu "pengguna" atau "orang alami". Unduhan browser hanya menyatakan sudah diminta, tidak boleh dihitung native saved; tidak melihat status akhir hanya boleh dihitung `unknown`, tidak boleh diduga gagal.

## Keputusan yang Disarankan Saat Ini

1. Kunci ulang posisi luar jalur utama sebagai alat kreator "membuat video panjang cepat menjadi highlight yang dapat dipakai". Posisi README saat ini sesuai, lihat [README.md](/Users/zhoukk/autoclip/.claude/worktrees/project-diagnosis/README.md:7); jangan biarkan eksperimen akuisisi gim mendominasi narasi produk utama.
2. Jadikan perbaikan umpan balik PR #221 sebagai kandidat batch keandalan, lebih dahulu code review, baru penerimaan di perangkat/VM Windows asli, setelah itu baru memutuskan apakah masuk Pre-release `1.4.x`.
3. Kelompokkan umpan balik setelah v1.4.0 per tahap, lebih dahulu memperoleh bahan diagnostik #230/#231. Tanpa materi, log, versi, dan langkah, jangan menganggapnya bug yang sama, dan jangan ditutup.
4. Perencanaan produk lengkap berikutnya memakai enam paket kerja laporan ini sebagai entri, menggantikan atau secara eksplitis mengarsipkan dokumen "arah saat ini" akuisisi gim lama. Pastikan README, ROADMAP, HANDOFF, dan dashboard komunitas hanya mempertahankan satu prioritas saat ini.

## Catatan Verifikasi dan Batasan

- Baseline worktree ini `c2625752`, workspace tidak punya perubahan kode produk sebelum laporan ini ditulis.
- Eksekusi lokal: `/Users/zhoukk/autoclip/venv/bin/pytest backend/tests -q`, hasil `721 passed, 1 skipped in 92.05s`.
- Frontend `tsc`, ESLint, dan `node --test` tidak dapat dijalankan independen di worktree ini karena worktree tidak punya `frontend/node_modules`; saat mencoba memakai ulang biner direktori utama, resolusi modul Node tetap mencari dependensi dari worktree, jadi muncul error paket hilang. Ini tidak dijadikan kesimpulan kegagalan sumber kode. Pemeriksaan frontend GitHub #232 sukses.
- Tidak menjalankan operasi tulis di Windows nyata, jaringan pengguna nyata, model berbayar, atau data online PostHog/Sentry. Data traffic/release/issue GitHub adalah snapshot saat kueri.
- Laporan ini tidak menyatakan bahwa umpan balik spesifik v1.4.0 pasti disebabkan segmen kode tertentu. Untuk gangguan spesifik, lebih dahulu peroleh input dan log yang dapat direproduksi, baru lakukan perbaikan akar penyebab.
