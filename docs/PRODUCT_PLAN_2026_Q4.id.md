# Rencana Produk AutoClip: Produksi Kreatif Multimodal untuk Akuisisi Gim

Diperbarui: 2026-09-21. Arah saat ini: pengguna menuntut koneksi cepat kemampuan multimodal Seed, riset Jev, dan menyelaraskan kualitas output dengan materi akuisisi gim; pengguna sudah menyediakan input YouTube tiga jenis: mengemudi, parkour, dan komposit; lebih dahulu memakai parkour untuk membuat sample layar vertikal, lalu memverifikasi komposit dan mengemudi. Gim promosi resmi, audiens, dan jalur kampanye tetap perlu ditegaskan di ringkasan produksi; pustaka kasus efek sudah dibangun sendiri, bukti skala per video terus diverifikasi.

Dokumen ini adalah rencana eksekusi produk; koneksi model, produksi sample nyata, atau pembuatan kampanye belum diimplementasi. Sumber daya tetap diperkirakan 5–10 jam per minggu.

## 1. Tujuan Inti dan Penyerahan Pertama

**Mengubah rekaman layar gim nyata menjadi video kreatif yang dapat dipahami gameplay-nya, menimbulkan keinginan mencoba, dan dapat masuk pengujian kampanye.**

Koneksi Seed dimulai segera. Pencarian sorotan adalah kemampuan dasar pertama; penyerahan final juga memuat hook pembuka, penyusunan lensa, ritme, subtitle, suara efek, rasio, dan penutup. Jev sebagai penyaringan dan optimasi penilaian opsional, tidak menghalangi sample pertama.

Milestone produk pertama: satu video jadi dasar yang lulus tinjauan kreatif manusia, plus dua varian dengan hipotesis pengujian yang jelas; sekaligus mempertahankan fragmen sumber, skema editing yang dapat dimodifikasi, dan hasil pemeriksaan kualitas.

Lebih dahulu mengizinkan keterlibatan manusia dalam pemilihan lensa dan penyesuaian ritme. Menetapkan alur sample yang mencapai standar menjadi kemampuan yang dapat dijalankan ulang, baru secara bertahap menaikkan rasio otomasi.

## 2. Pengguna Batch Pertama dan Cakupan

Pengguna inti adalah tim kecil atau individu yang punya materi gim dan perlu terus memproduksi kreatif akuisisi. Tugas produk adalah mengurangi waktu manual mencari materi, mencoba penyusunan, dan membuat varian, sambil mempertahankan tingkat kelengkapan video jadi.

Batch pertama memakai video parkour Subway Princess Runner yang disediakan pengguna sebagai input sample; video komposit dan mengemudi Gossip Harbor masuk verifikasi lanjutan. Output terutama video layar vertikal; saat perlu, gameplay layar mendatar lengkap dimasukkan ke tata letak layar vertikal, mempertahankan operasi dan rintangan; belum menetapkan platform iklan spesifik. Potongan subtitle existing dan CLI/MCP tetap dipertahankan; setelah rantai produksi baru stabil, kemampuan mereka dipakai ulang.

Input versi pertama: rekaman layar nyata, penjelasan gameplay dan daya tarik, audiens, materi merek, suara efek yang tersedia; tiga input nyata sudah diperiksa dan [skema produksi per jenis](GAMEPLAY_TO_UA_WORKFLOW.md) disusun; sebelum produksi ditetapkan gim promosi, event video sumber lengkap, dan referensi visual. Eksperimen kemampuan model awal dapat memakai rekaman layar pendek di bawah 3 menit; durasi sample produk ditentukan oleh kreatif dan jalur final.

Alur versi pertama: impor → isi ringkasan → lihat lensa yang tersedia → pilih struktur kreatif → pratinjau seluruh video dan modifikasi → ekspor video dasar dan varian.

## 3. Pelapisan Kemampuan Produk

| Lapisan | Fungsi | Penyerahan Putaran Ini |
| --- | --- | --- |
| Pemahaman materi | Memahami gameplay, perubahan status, aksi penting, dan hasil | Koneksi multimodal Seed, rentang waktu bukti, jalur tanpa subtitle |
| Penyusunan kreatif | Menata lensa menjadi iklan lengkap dengan motivasi dan umpan balik | Hook—tantangan—tindakan—umpan balik—penyelesaian; tiap segmen memiliki bukti video asal |
| Produksi deterministik | Merender skema menjadi video jadi secara stabil | Potongan, perubahan kecepatan yang diperlukan, rasio, teks, suara, kartu penutup |
| Kualitas dan penyaringan | Menemukan duplikasi, kekurangan, informasi tidak jelas, dan masalah produksi | Pemeriksaan aturan + bantuan model + tinjauan manusia seluruh video; eksperimen pembanding Jev |
| Varian dan umpan balik | Menguji pembuka dan ritme baru dengan waktu lebih sedikit | Satu video dasar + dua varian, ID kreatif, impor manual ringkasan kampanye |

Seed bertanggung jawab atas ekstraksi fakta visual, dapat berpartisipasi bertahap dalam perencanaan kreatif. Dokumentasi resmi Jev saat ini hanya mendukung teks dan struktur status berteks, sehingga mengevaluasi bukti dan skema yang sudah diekstrak, tidak menanggung pemahaman video langsung atau tinjauan visual video jadi final. [Penjelasan Input Resmi Jev](https://docs.typesafe.ai/concepts/state)

## 4. Urutan Penyerahan Enam Minggu

Tiap minggu hanya mendorong satu tema pengembangan utama. Keandalan dan regresi yang diperlukan diselesaikan bersama tema tersebut; monitoring, updater, dan sistem akun tidak menjadi prasyarat prototipe.

| Waktu | Tema Utama | Hasil yang Dapat Diterima |
| --- | --- | --- |
| W1: 09-21—09-27 | Prototipe visual Seed dan standar sample | Setelah izin model/materi siap, usahakan hasil kandidat pertama 72 jam; baseline tiga jenis materi: sukses, gagal, tanpa sorotan |
| W2: 09-28—10-04 | Sample penerimaan pertama | Mulai dari struktur kreatif dengan materi paling lengkap satu jenis, selesaikan seluruh video dengan keterlibatan manusia dan rekam modifikasi; ditinjau dengan kelengkapan akuisisi |
| W3: 10-05—10-11 | Produksi kreatif yang dapat diulang | Pecah sample menjadi skema editing dengan referensi video asal, mendukung reproduksi, ganti pembuka, ganti lensa, dan render ulang |
| W4: 10-12—10-18 | Dua varian dan pembanding Jev | Pertahankan konten utama, uji pembuka atau ritme; bandingkan waktu dan kualitas aturan/Seed/Jev dengan bukti yang sama |
| W5: 10-19—10-25 | Kualitas video jadi dan pemakaian ulang materi | Perbaiki kekurangan kualitas terbesar, pakai ulang cache event, bandingkan manual waktu produksi dan tingkat penerimaan video jadi |
| W6: 10-26—11-01 | Pemakaian ulang umpan balik dan keputusan putaran berikutnya | Saat ada otorisasi dan kondisi kampanye, ambil umpan balik nyata; selain itu selesaikan penerimaan kreatif dan tegaskan efek yang belum tervalidasi; putuskan perluasan skenario kedua |

Ini target internal. Jika tiap minggu hanya 5 jam, utamakan sample dan produksi yang dapat diulang, tunda Jev, cache, dan perluasan skenario; jangan menurunkan standar penerimaan video jadi demi mempertahankan jumlah fitur. Keberhasilan prototipe minggu pertama tidak sama dengan sistem akuisisi selesai.

## 5. Daftar Tugas Dekat

| ID / Prioritas | Pekerjaan | Standar Selesai |
| --- | --- | --- |
| A01 / P0 | Input multimodal Seed dan cabang tanpa subtitle | Input layar nyata, event terstruktur, validasi waktu absolut; presisi sub-detik dipertahankan |
| A02 / P0 | Pustaka materi gim dan referensi efek | 3 rekaman layar awal; pustaka kasus efek sudah dibangun; lengkapi bukti efek/skala per video dan pembongkaran media lengkap, masuk pustaka sesuai ambang Golden |
| A03 / P0 | Sample parkour pertama | Menonton teliti input parkour pengguna, memilih konsep menghindari rintangan kontinu; bukti video asal lengkap, seluruh video lulus tinjauan manusia |
| A04 / P0 | Skema editing dan adaptasi HyperFrames | Pra-pemrosesan FFmpeg, komposit HyperFrames; waktu sumber/waktu video jadi, komposisi, dan suara dapat dilacak, ditonton ulang setelah render nyata |
| A05 / P1 | UI produksi minimum dan varian | Pilih skema, ganti fragmen, ubah hook, pratinjau seluruh video, ekspor satu utama dua varian |
| A06 / P1 | Riset dan keputusan koneksi Jev | Bandingkan kualitas dan biaya ujung ke ujung kandidat/skema yang sama; timeout dapat kembali ke alur dasar |
| A07 / P1 | Indeks event dan umpan balik kampanye | Pemakaian ulang materi yang sama, cakupan kurang ditonton ulang dari video asal; ID kreatif dan hasil dapat diasosiasikan |

Dasar riset lihat [Rencana Koneksi Pencarian Multimodal](MULTIMODAL_HIGHLIGHTS_PLAN.md), dasar video jadi lihat [Standar Kualitas Materi Akuisisi](GAME_AD_CREATIVE_QUALITY.md), pilihan referensi lihat [Pustaka Golden Case](GAME_AD_GOLDEN_CASES.id.md), pembagian kreatif dan alat tiga input lihat [Video Panjang ke Video Pendek Akuisisi](GAMEPLAY_TO_UA_WORKFLOW.md). Workspace saat ini lebih awal dari v1.3 publik dan punya perubahan belum di-commit; sebelum implementasi, periksa integrasi di baseline terbaru, agar tidak menimpa hasil existing.

## 6. Apa yang Dihitung Mencapai Standar Kualitas

Pertama pastikan event, waktu, kausalitas, dan layar benar. Lalu tinjau video jadi lengkap: apakah pembuka menarik, apakah gameplay jelas, apakah ritme mendorong maju, apakah hasil punya umpan balik, apakah subtitle/suara efek/rasio selesai, apakah penutup alami.

Target versi pertama adalah mencapai standar produksi "dapat masuk pengujian kampanye skala kecil". Dapat divalidasi lewat tinjauan berdampingan dengan versi manusia atas materi yang sama dan video referensi jalur yang sama. Kampanye efektif harus punya data nyata; tidak boleh digantikan dengan skor model atau akurasi sorotan.

Metrik inti tiap minggu: jumlah video jadi yang lulus penerimaan kreatif, waktu manual yang dibutuhkan tiap video untuk lulus penerimaan, alasan modifikasi, waktu produksi varian, pemakaian ulang tugas nyata berikutnya. Recall dan false alarm pencarian terus dicatat sebagai metrik diagnostik hulu.

Setelah punya data kampanye, bandingkan tontonan awal, tontonan sampai habis, klik, biaya instalasi, retensi, dan ROAS; putuskan dengan mempertimbangkan jalur, audiens, anggaran, dan window atribusi; tidak hanya melihat CTR.

## 7. Ritme Pembaruan dan Penyebaran

Satu kasus nyata tiap minggu: materi mentah → tujuan kreatif → penyusunan/produksi → video jadi final → modifikasi manusia atau masalah yang diketahui. Pembaruan bertema sample yang selesai dan perbaikan kualitas.

Usahakan versi kecil yang lulus penerimaan tiap 1–2 minggu; saat tidak ada versi yang dapat dirilis, bagikan kasus atau kesimpulan eksperimen. Konten pertama menjelaskan "bagaimana membuat satu materi pengujian akuisisi"; selanjutnya menampilkan modifikasi hook, perbaikan ritme, pembuatan varian dari materi yang sama, dan pembanding terukur.

Status rilis dibedakan sudah dirilis, sedang diuji, sedang dieksplorasi; sample yang belum dikampanyekan ditandai sebagai kreatif menunggu uji. Pembaruan berkelanjutan tidak mengandalkan pembesaran lipat ganda model dan keuntungan konversi yang belum tervalidasi.

## 8. Cakupan Ditunda

Menunda editor timeline lengkap, dukungan gim apa pun, kampanye otomatis, iklan Playable, kolaborasi tim, poin akun, dan pemrosesan video cloud berskala besar. Versi pertama menyelesaikan produksi berkualitas lewat skema terstruktur dan sedikit item yang dapat diedit; tidak membangun ulang perangkat lunak editing profesional.

Saat materi kurang, keluaran berupa saran perekaman tambahan. Kemampuan seperti lensa yang dihasilkan, pembacaan langsung orang, dan sejenisnya hanya ditambahkan setelah ada kebutuhan kreatif yang jelas. Komersialisasi didorong setelah muncul kebutuhan produksi berulang yang stabil, biaya satuan yang dapat diperkirakan, dan kesediaan membayar.

## 9. Catatan Keputusan dan Pemeliharaan

| Tanggal | Keputusan | Status Saat Ini | Langkah Berikutnya |
| --- | --- | --- | --- |
| 2026-09-21 | Multimodal dipercepat, Seed rantai utama, Jev optimasi opsional | Studi statis materi resmi dan kode sudah selesai; tidak ada pemanggilan model nyata | Validasi kemampuan A01 |
| 2026-09-21 | Pengguna menegaskan kualitas materi akuisisi, menerima arah ultra-casual level/layar vertikal | Persyaratan penyusunan kreatif, produksi, dan penerimaan sudah dilengkapi; gim/jalur spesifik masih menunggu penetapan, pustaka referensi sudah dibangun | Standar A02–A03 dan sample pertama |

Keputusan baru: Golden wajib punya data efek dan skala yang terikat materi spesifik; saat bukti kasus publik tidak cukup, pertahankan identitasnya sebagai referensi riset. Saat ini 2 kasus terkait video, 1 referensi kampanye, 0 Golden ketat; detail lihat pustaka kasus.

Keputusan input baru: tiga video pengguna sebagai set verifikasi produksi, tidak otomatis di-upgrade menjadi Golden kampanye; parkour diprioritaskan, komposit dan mengemudi menyusul. Pengambilan sampel browser sudah selesai, dan tiga varian pembuka parkour dirender dengan HyperFrames CLI; Seed Pro 2.1 menyelesaikan verifikasi ulang ekstraksi frame tertib. Belum tersambung ke produk atau memverifikasi efek kampanye.

Setiap minggu memperbarui catatan: input waktu aktual, sample/versi yang selesai, item kualitas, koreksi manual, biaya model, bukti pemakaian ulang/kampanye, satu-satunya tema minggu depan, dan alasan penundaan. Tugas terjadwal belum dibuat, iklan belum dirilis, anggaran kampanye belum dibelanjakan.

2026-09-21 pelengkap interaksi: bahasa teks iklan, subtitle dialog, dan pengisian suara dapat dikonfigurasi terpisah; pengguna menyelesaikan editing, pratinjau, dan ekspor di dalam AutoClip; HyperFrames Studio hanya sebagai entri lanjutan opsional. Detail lihat [Skema Integrasi Editing dan Render](GAME_AD_EDITOR_INTEGRATION.id.md).
