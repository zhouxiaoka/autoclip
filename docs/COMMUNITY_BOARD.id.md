# Papan Komunitas AutoClip

Ide publik masuk GitHub Discussions, hal yang sudah diputuskan untuk dikerjakan masuk GitHub Issues, roadmap publik menggunakan GitHub Projects.
Ketiga ini ada di kuota gratis repositori publik. Fase kedua mempertimbangkan Quackback sendiri, tidak dibangun sekarang.

Lihat [HANDOFF.id.md](HANDOFF.id.md) untuk status produk saat ini, lihat [ROADMAP.id.md](ROADMAP.id.md) untuk fase komersialisasi.
`docs/PROJECT_MANAGEMENT.md` adalah rencana refactor 2024, tidak digunakan sebagai dasar penjadwalan.

## Mengapa Menetapkan Set Ini Sekarang

Pengguna AutoClip sudah ada di GitHub. Unduhan v1.2.1 didominasi paket instalasi Windows, repositori memiliki pengguna desktop, Docker, dan CLI secara bersamaan.
Memperkenalkan set akun, voting, dan papan baru berarti satu orang memelihara dua produk.

Feedback saat ini tersebar: satu kalimat di aplikasi, banyak di GitHub Issue, Discussions dibuka tapi masih kategori default, tidak ada roadmap publik. Tabel Feishu tidak lagi menerima feedback: antarmuka memiliki delapan bahasa, satu tabel Mandarin tidak dapat mengikuti.
Area Issue pernah dicampur "tidak bisa digunakan" dan "menurut saya seharusnya". Setelah entry dipisahkan, Agent baru memiliki tempat stabil untuk dibaca.

| Skema | Saat Ini | Alasan |
| --- | --- | --- |
| GitHub Discussions + Projects | Gunakan ini | Repositori publik gratis, Agent dapat membaca dan menulis via `gh` |
| Quackback Buatan | Catat dulu, tidak mulai proyek | Tunggu hingga feedback non-pengembang melimpah di Discussions |
| Featurebase / Productlane | Tidak digunakan | Versi gratis tidak memiliki API untuk Agent, berbayar mulai dari biaya bulanan |
| Linear | Tidak digunakan | Tidak cocok sebagai tempat publik mengajukan permintaan |

Pengguna yang tidak membuka GitHub menggunakan feedback dalam aplikasi. Mengikuti bahasa antarmuka. Klik kirim tidak melihat sakelar statistik anonim: kalimat masuk PostHog terlebih dahulu, ditulis ke GitHub setiap jam oleh `.github/workflows/ingest-feedback.yml`. Masalah buka Issue, ide buka Ideas, lainnya buka Q&A. Postingan ini membawa `from-app` atau nomor feedback, hanya kotak masuk, tidak langsung menjadi kartu roadmap. Email tidak ditulis ke postingan publik. Ketika tidak ada konfigurasi atau kegagalan jaringan, aplikasi membuka halaman GitHub yang telah diisi.

## Tiga Saluran

```text
Pengguna
  │
  ├─ Ide, penggunaan, model, pertanyaan → Discussions
  ├─ Bug yang dapat direproduksi → Issue (template bug)
  └─ Tidak ingin menggunakan GitHub → Feedback aplikasi (otomatis ditulis ke Issue atau Discussions)
          │
          ▼
     Produk Agent klasterisasi, deduplikasi, peringkingan
          │
          ├─ Tidak diproses dulu
          └─ Manusia konfirmasi layak diteliti
                 │
                 ▼
            GitHub Issue
                 │
                 ▼
         AutoClip Roadmap
     Exploring → Researching → Planned → Building → Testing → Shipped
                 │
                 ▼
           Pull Request → Release
```

Postingan di Discussions bukan komitmen. Issue adalah permintaan yang masuk backlog. Satu kartu di Project sesuai dengan satu Issue.

## Kategori Discussions

Hanya lima kategori ini yang diarahkan ke publik. General, Polls, Show and tell yang ada di repositori dibiarkan, penjelasan diubah untuk mengarahkan orang ke kategori di bawah.

| Kategori | Siapa yang menulis | Apa yang ditulis |
| --- | --- | --- |
| Ideas | Siapapun | Apa yang ingin didukung AutoClip. Tuliskan skenario dulu |
| Use Cases | Siapapun | Menggunakan untuk klip game, podcast, kuliah, drama pendek |
| AI Models | Siapapun | Model mana yang ingin didukung, sekarang kurang di daftar atau hasilnya tidak bagus |
| Q&A | Siapapun | Cara menggunakan. Bug yang dapat direproduksi tetap buka Issue |
| Announcements | Maintainer | Versi, masalah yang diketahui, perubahan arah |

Formulir di `.github/DISCUSSION_TEMPLATE/`. GitHub tidak mengikat otomatis ke kategori berdasarkan nama file, setelah menginstal kategori harus dipilih satu per satu di pengaturan repositori.

Polls ditinggalkan untuk maintainer memulai voting, bukan entry harian.

## Enam Kolom Roadmap

Project bernama **AutoClip Roadmap**, ditetapkan publik. Status hanya enam kolom ini:

| Kolom | Arti | Siapa yang memasukkannya |
| --- | --- | --- |
| Exploring | Muncul di komunitas, belum decided dikerjakan atau tidak | Agent dapat menyarankan, dimasukkan setelah manusia mengangguk |
| Researching | Layak memastikan cara dan ruang lingkup | Harus dikonfirmasi manusia |
| Planned | Sudah berkomitmen, belum ditulis | Harus dikonfirmasi manusia |
| Building | Sedang dikerjakan, atau kode sudah di main, belum rilis | Harus dikonfirmasi manusia |
| Testing | Ada paket atau versi dapat dijalankan, menunggu manusia melihat | Harus dikonfirmasi manusia |
| Shipped | Sudah ada di Release tertentu | Baru dihitung jika catatan rilis menulisnya |

Label `status:exploring` hingga `status:shipped` adalah mirror enam kolom ini, memudahkan skrip yang hanya membaca Issue. Halaman publik mengikuti Status Project.

Agent tidak dapat mendorong kartu sendiri ke Planned, Building, Testing, atau Shipped.
Menggabungkan Pull Request tidak sama dengan Shipped, baru dihitung saat rilis.

## Apa Kata Manusia, Apa yang Dilakukan Agent

Setiap hari atau setiap kali Anda bertanya "minggu ini komunitas sedang membahas apa":

```bash
python3 scripts/feature_signals.py --days 30
```

Skrip mengurutkan berdasarkan persetujuan, komentar, dan reaksi, serta menandai kemungkinan duplikat tumpang tindih kata. Tidak membuat kesimpulan semantik.
Setelah Agent membaca, tulis sinyal minggu ini: mana yang satu hal, mana yang sudah punya Issue, mana yang masih sekadar seru.

Ketika Anda mengatakan "masukkan pengenalan highlight game ke Researching", Agent melakukan lima langkah ini lalu berhenti:

1. Buat Issue sesuai [issue-body.md](community/issue-body.md), judul `[Feature] …`
2. Beri label `feature` dan `status:*` yang sesuai
3. Tautkan ke Discussions terkait di body
4. Masukkan Issue ke AutoClip Roadmap, Status diatur ke kolom yang Anda sebut
5. Balas postingan diskusi, tautkan ke Issue

Ketika Anda mengatakan "tindakan yang paling didorong tinggi 30 hari terakhir, belum masuk roadmap", Agent hanya menganalisis, tidak membuka Issue.

## Papan Awal

Di bawah adalah versi pertama yang diurutkan sesuai status repositori 2026-09-21, bukan hasil voting komunitas.
Testing kosong: belum ada entri "ada paket, sedang diverifikasi pengguna". Sejarah versi yang telah dirilis ditulis di deskripsi Project, tidak membuka Issue terpisah.

Field lengkap di [roadmap-seed.json](community/roadmap-seed.json).

v1.3.0, v1.3.1, v1.3.2, dan v1.3.3 telah dirilis. Antarmuka delapan bahasa, laporan crash, pembaruan dalam aplikasi, halaman publikasi, sampul otomatis, teks gagal, stasiun internasional Tongyi, halaman pengaturan Docker, ekspor portrait, dan CLI / MCP dihitung Shipped, ditulis di deskripsi Project, tidak membuka kartu.
Building dan Testing sekarang kosong: tidak ada entri "selesai ditulis, belum dirilis" atau "ada paket sedang diverifikasi pengguna" di log rilis.

**Researching**

- Penambahan model ASR lokal ( #67: SenseVoiceSmall sesuai permintaan, Whisper tetap default; protokol plugin umum masih dievaluasi)
- Kontras kualitas klip (video nyata 5 menit dan 60 menit)
  Backend scoring step 3 yang dapat dicolok

**Planned**

- Validasi mesin nyata paket instalasi Windows
- Notarisasi Apple dan penandatanganan kode Windows (pembaruan dalam aplikasi sudah di v1.3.1, penandatanganan belum)
- Beranda dan kartu proyek redesign sesuai sistem desain
- CLI / MCP end-to-end video nyata
- Paket instalasi Intel Mac
- Ukuran chunk dan jumlah koleksi terhubung ke pipeline
- Tinjauan manual tiga preset portrait

**Exploring** (diajukan, tetapi tidak ada komitmen)

- Ekspor 1080p60
- Cropping pembicara di tengah dan gambar sampul

## Penjadwalan

Menggabungkan ke main dan merilis adalah dua hal berbeda. Versi saat ini berhenti di **v1.3.3**. Selanjutnya gabungkan perubahan ke main, pindahkan kartu ke Building, kumpulkan beberapa lalu buat tag. Tidak ada hotfix terpisah untuk satu feedback.

Rilis berikutnya melihat apa yang sudah terkumpul di Building, tidak menentukan berdasarkan PR tunggal. Ide komunitas baru secara default berhenti di Exploring, tidak menyelip ke urutan yang sudah dijadwalkan, kecuali itu adalah replikasi salah satunya.

1. **Papan adalah jadwal itu sendiri.** Enam kolom dipasang di Project publik "AutoClip Roadmap". Issue seed dimasukkan ke kolom sesuai `docs/community/roadmap-seed.json`.
2. **Setelah v1.3.1 ikuti urutan produk ini, ide komunitas baru default berhenti di Exploring:**
   - Validasi mesin nyata Windows. Paket instalasi sudah menjadi utama unduhan, catatan serah terima masih tanpa kesimpulan mesin bersih yang berhasil berjalan.
   - Notarisasi Apple dan penandatanganan kode Windows. Pembaruan dalam aplikasi dan laporan crash sudah di v1.3.1, tanpa tanda tangan masih akan memblokir instalasi.
   - Beranda dan kartu proyek redesign sesuai sistem desain. Antarmuka delapan bahasa sudah diluncurkan, dua tempat ini masih Ant Design default.
   - Video nyata CLI, dan tinjauan manual tiga preset portrait.
3. **Antarmuka plugin identifikasi dan scoring umum masih dievaluasi.** #67 sudah mengimplementasikan SenseVoiceSmall opsional sesuai persyaratan integrasi maintainer 2026-09-30, lihat [PR #244](https://github.com/zhouxiaoka/autoclip/pull/244) dan [Konfigurasi Model](AI_MODEL_CONFIGURATION.id.md#sensevoice-lokal-67); entry transkripsi saat ini bertanggung jawab untuk routing seragam, timestamp kata harus lengkap, monoton, dan tidak melampaui audio. Pengiriman ini tidak mewakili semua model FunASR atau kerangka plugin umum selesai. Akun masih menunggu notarisasi dan penandatanganan kode selesai, tidak membuka karena bahasa antarmuka sudah diluncurkan.
4. **Permintaan komunitas baru tidak menyelip di depan keempat hal ini** kecuali itu replikasi salah satunya, misalnya klip hasil kosong.

Quackback hanya dimulai proyek ketika memenuhi ketiga kondisi berikut, tidak memenuhi satu kondisi lanjut gunakan GitHub:

- Selama empat minggu berturut-turut, postingan baru dari non-kontributor di Ideas dan Use Cases melimpah sehingga triage mingguan tidak tertangani
- Di feedback aplikasi, pengguna tanpa GitHub menjadi mayoritas, sementara PostHog sudah tidak dapat membuat roadmap publik
- Membutuhkan halaman independen untuk non-pengembang: `/feedback`, `/roadmap`, `/changelog`

Jalur saat itu adalah: Quackback mengumpulkan dan voting, Agent membaca API-nya, permintaan yang dikonfirmasi tetap ditulis ke GitHub Issue dan Project ini, kode tetap berjalan di repositori.

## Instalasi

Preview:

```bash
python3 scripts/setup_community_board.py
```

Antarmuka GitHub tidak dapat membuat kategori Discussions. Skrip akan mencetak kategori apa yang masih kurang, menjelaskan cara mengubahnya; kategori itu sendiri diklik sekali di pengaturan Discussions repositori.
Label dan Project publik ditulis oleh skrip:

```bash
python3 scripts/setup_community_board.py --apply
```

Ketika izin Project tidak cukup:

```bash
gh auth refresh -s project,read:project
```

Konfirmasikan daftar seed sebelum membuka Issue:

```bash
python3 scripts/setup_community_board.py --apply --seed-issues
```

Lalu di pengaturan repositori GitHub Discussions, tautkan formulir ke kategori:

| Kategori | Formulir |
| --- | --- |
| Ideas | `.github/DISCUSSION_TEMPLATE/ideas.yml` |
| Use Cases | `.github/DISCUSSION_TEMPLATE/use-cases.yml` |
| AI Models | `.github/DISCUSSION_TEMPLATE/ai-models.yml` |
| Q&A | `.github/DISCUSSION_TEMPLATE/q-a.yml` |
| Announcements | `.github/DISCUSSION_TEMPLATE/announcements.yml` |

## Yang Jelas Tidak Dilakukan

- Tidak memungkinkan pengguna biasa mengajukan "saya ingin" via Issue. Bug tetap menggunakan template bug.
- Tidak membuat dinding voting di aplikasi, tidak menyinkronkan Discussions ke database.
- Tidak menggunakan tabel Feishu untuk menerima feedback. Pengguna tanpa GitHub menggunakan feedback aplikasi.
- Tidak membuka kembali Issue "tidak bisa digunakan" yang sudah ditutup.
- Tidak menggunakan Featurebase, Linear, Productlane.
