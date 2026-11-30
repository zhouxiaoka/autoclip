# Dari Video Gim Panjang ke Video Pendek Akuisisi: Tiga Input Nyata dan Skema Produksi

Diperbarui: 2026-09-21. Pengambilan sampel browser untuk tiga input sudah selesai, dan tiga varian pembuka 22 detik dibuat dari 226,5–248,5 detik video parkour asli. Seed Pro 2.1 dipanggil nyata untuk memverifikasi ulang 11 frame ekstraksi tertib, dirender dengan HyperFrames CLI; belum menganalisis seluruh input per detik, menyelesaikan anotasi event presisi, atau tersambung ke produk AutoClip. Skrip kreatif di bawah dipertahankan sebagai proposal; hasil aktual lihat [Catatan Sample](../artifacts/game-ads/run-20260921/README.md). Pengaturan bahasa dan interaksi dalam aplikasi mengikuti [Skema Integrasi Editing dan Render](GAME_AD_EDITOR_INTEGRATION.id.md).

## 1. Koreksi Produk dari Tiga Input

Tiga ini adalah input materi, bukan Golden akuisisi yang sudah tervalidasi. Membangun proyek materi masing-masing, tidak merangkai gim berbeda menjadi iklan satu gim. Iklan sukses historis tetap dibaca dari [pustaka referensi efek](GAME_AD_GOLDEN_CASES.id.md); kecocokan referensi existing untuk parkour dan komposit perlu dinilai terpisah.

| Input | Konten yang Diperiksa | Arah Kreatif Pilihan Utama (Hipotesis) | Fokus Pemilihan Materi dan Komposisi |
| --- | --- | --- | --- |
| [mBq90bmSx44](https://www.youtube.com/watch?v=mBq90bmSx44) | Judul Tiny Cars Driving Adventure, ±7:36; ±0:17 dan 3:48 terlihat mengemudi motor kota, ±6:05 terlihat mengemudi mobil | Tantangan mengemudi, pengalaman kendaraan; lebih dahulu mengkonfirmasi gim spesifik dan tujuannya dari layar | Mempertahankan kendaraan, rute depan, dan rintangan secara bersamaan; tidak boleh mengasumsikan mainan anak atau level tetap dari judul |
| [jzccuci8znM](https://www.youtube.com/watch?v=jzccuci8znM) | Subway Princess Runner, ±5:48; ±1:44 lintasan dengan koin dan rintangan, ±4:03 parkour terowongan; media pemutar 1920×1080 | Menghindari rintangan kontinu, pilihan penting, lewat batas | Mempertahankan jalur pilihan dan rintangan depan; halaman menu/reward sebagai area eksklusi kandidat, ditentukan ulang berdasarkan video lengkap |
| [I1lxqd5HNz8](https://www.youtube.com/watch?v=I1lxqd5HNz8) | Gossip Harbor / Lory's Dough Derby, ±14:09; layar pertama dan ±4:30 terlihat papan komposit dan umpan balik item, gim layar vertikal tertanam di latar layar mendatar | Upgrade komposit, papan mengosong, tujuan tercapai | Lebih dahulu mengenali area gim valid, lalu mempertahankan pesanan/tujuan dan papan; tidak boleh hanya memperbesar satu item dan membuang tujuan |

Waktu di atas adalah titik pemeriksaan browser, bukan rekomendasi titik masuk/keluar potongan; setelah melompat, sudah menunggu layar ter-update sebelum mengamati. Ketiga video tidak punya data efek kampanye yang dapat diverifikasi putaran ini. Nama gim spesifik video pertama belum dikonfirmasi.

**Sample pertama prioritas memilih parkour**: gameplay dapat dipahami intuitif, dapat menguji pemahaman urutan waktu, retensi rintangan, dan mendatar ke vertikal. Komposit sebagai skenario verifikasi kedua, menguji item kecil, tujuan, dan rantai kausalitas panjang; mengemudi sebagai yang ketiga, menguji ketidakselaras judul dan visual, kendaraan berbeda, dan ruang horizontal.

## 2. Apa yang Benar-benar Diterima Pengguna

Memasukkan satu atau lebih tautan/rekaman layar gim yang sama, serta gim apa yang dipromosikan, audiens, bahasa, jalur, dan materi merek yang tersedia. Awal dapat memakai nilai default ringkasan yang menunggu konfirmasi untuk pratinjau riset; ekspor resmi harus bersesuaian dengan produk yang eksplisit. Gim berbeda dikelompokkan otomatis.

Output satu paket kreatif:

- Satu video utama ±15–30 detik, dapat masuk tinjauan kampanye manual; panjang ditentukan oleh lensa dan kreatif.
- Dua varian pembuka dengan subjek yang sama, masing-masing menjelaskan apa yang ingin diuji.
- Pratinjau, MP4, skema yang dapat diedit, bukti video asal, laporan kualitas, dan daftar yang perlu direkam tambahan.
- ID independen tiap kreatif, memudahkan aliran balik data kampanye.

Interaksi produk berpusat pada "kartu kreatif": satu kalimat daya tarik, mengapa lensa ini dipilih, hipotesis efek perkiraan, hook dapat diganti, teks/suara dapat diubah, dapat dipratinjau. Frekuensi ekstraksi frame, routing model, HTML, dan teknis lainnya diletakkan di layer eksekusi internal.

## 3. Pipeline Produksi

```text
Tautan/rekaman layar + ringkasan kreatif + referensi efek
  → Integrasi materi: pengelompokan per gim, deteksi media, area layar valid
  → Seed melihat kasar seluruh video: gameplay, adegan, kandidat event, interval tidak berguna
  → Seed melihat teliti kandidat: tujuan—aksi—hasil, batas waktu, komposisi yang dapat dipakai
  → Pustaka materi bukti: peran fragmen, hubungan sebelum-sesudah, informasi yang hilang
  → Perencanaan kreatif: mengusulkan 3 arah, memilih 1 dengan bukti paling lengkap
  → Skema editing: fragmen sumber + waktu video jadi + komposisi + teks + suara
  → Pra-pemrosesan FFmpeg + komposit dan render HyperFrames
  → Peninjauan ulang visual/suara video jadi + pemeriksaan aturan + penerimaan manual
  → Satu utama dua varian → pengujian kampanye kondisi sama → iterasi
```

### Integrasi Materi dan Pemahaman Dua Kali Lewat

Tautan lebih dahulu dicatat sebagai sumber; pemrosesan media memakai ulang kemampuan unduhan/impor lokal existing; saat unduhan tidak tersedia, status dipertahankan eksplisit, tidak membiarkan judul webpage menggantikan layar aktual. Aset untuk kampanye aktual perlu merekam sumber dan cakupan yang dapat dipakai. Titik koma bahasa Mandarin di akhir tautan ketiga sudah dihapus.

Lebih dahulu mendeteksi resolusi, frame rate, durasi, track suara, dan tepi hitam/latar. Video ketiga harus membedakan "kanvas file" dan "kanvas gim aktual"; versi mendatar video kedua juga tidak dapat langsung menganggap potongan tengah aman.

Melihat kasar lebih dahulu membangun peta seluruh video, memotong per adegan dan kontinuitas gameplay, mempertahankan tumpang-tindih window; memakai sampling frekuensi rendah untuk mengendalikan biaya, menambah cakupan di bagian bergerak cepat. Rasio sampling dan panjang potongan ditetapkan berdasarkan batas API aktual dan tes deteksi terlewat, tidak ditetapkan sebelumnya sebagai parameter universal.

Melihat teliti hanya memproses kandidat dan konteks sebelum-sesudahnya; parkour cepat membutuhkan video pendek kontinu atau sampling lebih rapat, menghindari menarik kesimpulan "hampir menabrak" hanya dari beberapa screenshot. Waktu lokal dipetakan terpadu ke waktu absolut video asal; batas diverifikasi dengan penentuan posisi video dan frame; ASR/OCR hanya sebagai bantuan. Gim murni tanpa dialog juga harus dapat diselesaikan.

Tiap event merekam: file sumber, gim/ronde, awal-akhir, tujuan prasyarat, aksi, hasil, peran sebagai hook/jelasan/upgrade/penyelesaian, bukti yang terlihat, area subjek/rintangan/HUD, item yang hilang, dan keyakinan. Model data menyimpan detik floating point atau waktu rasional, menghindari pemotongan detik bulat existing.

### Pemilihan Kreatif Perlu Tujuan dan Bantahan

Model menjawab per arah: mengapa audiens berhenti? Apakah dapat memahami apa yang dapat dilakukannya? Mengapa mau mencoba? Apakah video asal dapat menepati janji? Segmen mana yang harus dipertahankan, segmen mana hanya berulang?

Ambang sebelum skor: konsep tanpa tujuan, hasil, kausalitas nyata, atau komposisi aman yang bersesuaian langsung ditolak. Setelah melewati ambang, diurutkan per kejelasan tujuan, antisipasi, dorongan, umpan balik, keterbacaan, dan kelengkapan bukti; melampirkan alasan dan celah. Skor hanya menyatakan penilaian produksi, tidak disebut "probabilitas naik volume".

Jev dapat membantu deduplikasi, klasifikasi, dan perbandingan kandidat di atas event teks yang sudah tervalidasi; putaran pertama lebih dahulu membangun baseline dengan aturan/Seed. Jev tidak menonton video asal, dan tidak menilai pemulihan iklan nyata. Batas teknis mengikuti [Rencana Integrasi Model](MULTIMODAL_HIGHLIGHTS_PLAN.md).

## 4. Proposal Spesifik Sample Parkour Pertama

Klaim kreatif: **satu segmen menghindari rintangan kontinu yang dapat dipahami dan diprediksi langkah selanjutnya oleh audiens.** Tidak mengasumsikan sudah menemukan kegagalan tertentu, menghindari tiga kali, atau reward final; lebih dahulu membaca teliti video asal mencari bukti lengkap. Waktu di bawah semuanya adalah draf ritme video jadi.

| Interval Video Jadi | Tujuan Layar | Kondisi Pencarian | Penanganan Produksi |
| --- | --- | --- | --- |
| 0–2 detik | Langsung melihat pilihan yang akan terjadi | Protagonis, rintangan, dan jalur pilihan satu layar, hasil belum terungkap | Masuk cepat ke gameplay aktual; dapat ditambah teks pendek sesuai layar seperti "ke mana langkah ini?" |
| 2–7 detik | Membuat audiens memahami aturan aksi | Operasi kontinu yang sama, pilihan dan hasil dapat dicocokkan | Operasi penting pertama sebisa mungkin kecepatan asli, jika perlu satu petunjuk singkat |
| 7–14 detik | Menaikkan antisipasi | Rintangan lebih rapat atau kombinasi aksi lebih kompleks; jika tidak ada di video asal, diperpendek | Mengurangi perjalanan tanpa kejadian, mempertahankan sebab-akibat tiap aksi penting |
| 14–18 detik | Menepati satu hasil | Salah satu dari lewat nyata, reward, atau kegagalan | Mempertahankan umpan balik dan suara gim; tanpa kegagalan, tidak membuat subtitle kegagalan |
| 18–21 detik | Memberi langkah selanjutnya | Bersesuaian dengan gim dan entri unduhan aktual | CTA singkat; tidak boleh mempromosikan laju menang/perangkingan tanpa dasar |

Putaran pertama tiga versi hanya mengubah ekspresi pembuka, sebisa mungkin mempertahankan subjek, panjang, audiens, dan kondisi suara yang sama: A langsung masuk gameplay; B layar yang sama ditambah teks pertanyaan; C layar yang sama ditambah satu kalimat penjelasan. Jika sekaligus mengganti layar, BGM, dan ritme, tidak akan tahu alasan pemenangnya.

Jika ada kegagalan nyata dan retry yang menyusul, dapat dibuat konsep kedua "bisakah lewat kali ini". Jangan merangkai lintas ronde menjadi lolos kontinu palsu. Jika video asal kekurangan pembuka yang terbaca atau umpan balik yang jelas, outputkan status awal, aksi, dan akhir yang perlu direkam tambahan; prioritas melengkapi konten.

## 5. Cara Kreasi Dua Jenis Materi Lain

**Mengemudi.** Lebih dahulu mengkonfirmasi identitas gim yang dipromosikan, lalu mencari segmen dengan tujuan mengemudi dan umpan balik operasi yang jelas. Pemilihan kendaraan, tantangan rute, dan pengalaman mengemudi adalah arah kandidat. Motor dan mobil dapat dipakai untuk demonstrasi gameplay dengan penandaan yang jelas, tetapi tidak boleh dipotong menjadi satu pengemudian yang berganti kendaraan tanpa alasan. Berkendara di jalan datar, menu, dan memutar berulang biasanya tidak seharusnya menanggung hook utama. Sebelum memeriksa video asal lengkap, tidak mengklaim sudah ada fragmen lompat/drift/tabrakan.

**Komposit.** Menemukan kebutuhan atau tujuan yang terbaca, memilih satu rantai kausalitas dari menghasilkan/komposit/upgrade ke penepian. Jika item terlalu kecil, pakai close-up lokal untuk menjelaskan sekali, lalu kembali ke keseluruhan yang dapat dipahami tujuannya; menunggu dapat dihapus tetapi perubahan status penting dipertahankan. Jika hanya menemukan merapikan papan, dapat juga dibuat arah pelepasan stres, tidak boleh dikemas sebagai pesanan yang sudah selesai. Nama aktivitas di judul tidak membuktikan ada cerita dramatis di materi, tidak boleh otomatis menambah alur fiktif seperti "menyelamatkan ibu dan anak" hanya berdasarkan IP gim.

Ketiga jenis harus membedakan: memilih, menyusun ulang, dan kemasan audio-visual dari video asal; kreatif yang baru dapat diwujudkan dengan rekaman layar baru; narasi/lensa hasil baru yang perlu diproduksi terpisah. Model menyatakan batas konten secara eksplisit.

## 6. Posisi dan Cara Integrasi HyperFrames

Sudah meneliti [Proyek Resmi HyperFrames](https://github.com/heygen-com/hyperframes) dan [pengenalan resmi](https://hyperframes.heygen.com/introduction). Ia dapat merender HTML/CSS, media, dan animasi menjadi proyek video yang dapat diedit dan dapat diulang keluarannya, cocok untuk layer teks, penekanan lokal, tata letak, track suara, dan kartu penutup tugas ini. Ia tidak menggantikan pemahaman gim, dan tidak ada bukti bahwa memakai renderer ini sendiri meningkatkan CPI atau ROAS.

Saran putaran pertama: FFmpeg menangani deteksi media, materi proxy, pra-pemrosesan fragmen yang perlu; HyperFrames bertanggung jawab atas komposit seluruh video dan render final. Menunjuk satu eksekutor tunggal untuk tiap jenis pengolahan, menghindari pemotongan/perubahan kecepatan diterapkan dua kali di dua layer. Ekspor FFmpeg existing dipertahankan sebagai versi dasar, lebih dahulu memverifikasi satu video lalu menentukan kedalaman integrasi.

Entri adaptasi skill resmi adalah `hyperframes → general-video` (penyusunan ulang materi existing), memakai core, keyframes, audio, media-use, cli sesuai kebutuhan; bukan membungkus rekaman layar gim menjadi halaman promosi situs web. Sudah memasang dan mengeksekusi workflow general-video, secara aktual menyelesaikan tiga sample lokal. [Penjelasan Routing Resmi](https://raw.githubusercontent.com/heygen-com/hyperframes/main/skills/hyperframes/SKILL.md)

Saran menambah renderer adapter independen untuk AutoClip: skema editing internal stabil, output dapat memilih FFmpeg dasar atau HyperFrames, menghindari format vendor menjadi satu-satunya penyimpanan bisnis.

| Medan Skema Editing AutoClip | Pemetaan/Penanganan HyperFrames |
| --- | --- |
| Titik masuk fragmen sumber | `data-media-start` |
| Waktu mulai video jadi / durasi video jadi | `data-start` / `data-duration` |
| Kecepatan konstan | `data-playback-rate`; durasi sumber yang dikonsumsi = durasi video jadi × kecepatan |
| Komposisi/zoom | Animasi yang dapat diposisikan pada kontainer visual dalam; mempertahankan area aksi dan tujuan |
| Suara asli, narasi, BGM | Track suara eksplisit dan pemetaan waktu yang konsisten, menghindari suara asli bercampur ganda |
| Subtitle/annotation/kartu penutup | Layer independen dan rentang waktu; tidak boleh menutupi operasi penting |

Perhitungan medan dan waktu mengacu pada [resep editing resmi](https://raw.githubusercontent.com/heygen-com/hyperframes/main/skills/hyperframes-core/references/creator-editing-recipes.md). Tabel ini adalah pemetaan desain, bukan implementasi yang sudah lulus tes render. Saat integrasi, tetapkan versi dan dependensi, pakai aset dan font lokal, periksa hasil ekspor nyata.

## 7. Penerimaan dan Validasi "Naik Volume"

Lakukan penerimaan video jadi lebih dahulu: lacak balik tiap lensa ke video asal; aksi penting tidak terpotong; terbaca di layar kecil; tanpa bingkai hitam, audio terputus, track suara ganda, dan subtitle salah; tonton ulang seluruh video setelah render nyata. Pemeriksaan struktur HyperFrames lulus hanya membuktikan kepatuhan proyek, tetap perlu pemeriksaan konten dan audio-visual.

Video pertama dievaluasi secara buta terhadap versi manual dengan materi yang sama, catat waktu produksi, waktu revisi, dan alasan penolakan. Masuk kampanye hanya setelah mencapai ambang uji manual. Volume tayang alami tiga video YouTube asal tidak menjadi label efektif akuisisi.

Kampanye dikelompokkan per saluran/wilayah/sistem/audiens/waktu/jendela atribusi; putaran pertama hanya menguji satu variabel pembuka. Lebih dahulu lihat tayangan dan klik sebagai diagnostik, baru lihat CPI/IPM serta retensi pasca-unduhan atau ROAS. Gunakan sampel yang cukup dan penilaian ketidakpastian, tetapkan anggaran/kondisi berhenti di muka, tidak boleh mengumumkan sukses berdasarkan juara CTR satu hari. Anggaran dan tujuan nyata belum ditentukan, kali ini tidak ada kampanye.

Setelah ada hasil, lacak alasan per `creative_id → concept_id → hook_version → edit_spec → source_event_ids`. Dengan membandingkan pembuka di bawah kondisi video asal dan kreatif yang sama, bisa pelan-pelan tahu struktur mana yang berguna untuk audiens mana; tidak boleh hanya mengoptimasi berlingkar dengan skor subjektif model.

## 8. Urutan Pengembangan dan Batas Pengantaran Putaran Ini

1. Dengan input parkour, selesaikan daftar event seluruh video dan peninjauan teliti kandidat, pilih satu konsep yang memiliki bukti lengkap.
2. Dengan konsep itu buat satu sample dapat diedit dengan keterlibatan manusia, validasi mendatar-ke-vertikal, teks, dan track suara; versi awal boleh mempertahankan rasio layar gameplay mendatar yang tertanam di tata letak vertikal, dengan prioritas memastikan semua jalur terlihat.
3. Hubungkan adaptasi skema editing terpadu ke HyperFrames dan peninjauan ulang video jadi, lalu outputkan dua varian pembuka.
4. Dengan Gossip Harbor validasi pemotongan area layar valid dan rantai kausalitas komposit, baru diperluas ke mengemudi.
5. Setelah baseline kualitas stabil, bandingkan keuntungan efisiensi Jev, dan setelah memperoleh hasil kampanye nyata, perbarui pustaka Golden.

Putaran ini sudah selesai: peninjauan sampel input, desain kreatif dan arsitektur, serta tiga varian pembuka lokal; efek kampanye belum tervalidasi. Milestone implementasi berikutnya adalah produksi dan ekspor dalam aplikasi AutoClip dengan bahasa/subtitle yang dapat dikonfigurasi, tanpa mengharuskan pengguna membuka Studio.
