# Pustaka Golden Case Akuisisi Gim v0.1

Tanggal riset: 2026-09-21. Arah batch pertama: ultra-casual/casual level, video layar vertikal. Ditemukan oleh riset produk secara aktif, tidak menjadikan referensi pengguna sebagai prasyarat. Catatan machine-readable pendamping: [registry.json](golden_cases/registry.json).

**Tujuannya adalah menemukan video spesifik dengan efek kampanye nyata dan dapat terus menaikkan volume.** Putaran ini sudah melokalisasi 2 video terkait kasus efek resmi, 1 kampanye iklan dengan data skala. Mereka dapat dipakai untuk riset kreatif; belum ada satu pun yang sekaligus memperoleh bukti lengkap "video spesifik, efek video tersebut, skala video tersebut"; `golden_verified` ketat saat ini 0. Celah ini dipertahankan sebagai item penerimaan, tidak dilengkapi dengan jumlah tayang atau prestasi seluruh kampanye.

## 1. Hasil Riset Batch Pertama

| ID | Kasus dan Entri Langsung | Efek Publik | Level Bukti Saat Ini | Kegunaan Produk |
| --- | --- | --- | --- | --- |
| REF-001 | Voodoo / Deliver It 3D: [kasus](https://ads.tiktok.com/business/creativecenter/quicktok/online/tiktokcasualgamecreativetips/pc/en), [video](https://www.tiktok.com/embed/v2/7137293574655298818) | Eksperimen kreatif resmi: CTR +49%, CPI -52% | Video terkait kasus efek; skala per item tidak diungkapkan | Referensi riset kreatif pilihan utama: ekspresi gameplay dan komentar |
| REF-002 | Mamboo / Idle Green Button: [kasus](https://ads.tiktok.com/business/creativecenter/quicktok/online/tiktokcasualgamecreativetips/pc/en), [video](https://www.tiktok.com/embed/v2/7123190250054159617) | Kasus resmi: CPI -18% | Video terkait kasus efek; skala per item tidak diungkapkan | Titik observasi kedua arah kreatif yang sama |
| REF-003 | HOMA / Attack Hole: [kasus](https://ads.tiktok.com/business/en-US/inspiration/homa-attack-hole?redirected=1) | 6 juta instalasi dalam 6 bulan; dibandingkan benchmark platform gim sejenis AS, iOS CPI -36%, Android CPI -29% | Efek dan skala level kampanye; tidak terikat video spesifik | Referensi produk kemampuan produksi berkelanjutan, lokalisasi, dan varian |

Sumber REF-001/002 dipublikasikan 2022-09-15, termasuk kasus historis, tidak berarti masih menaikkan volume pada 2026. REF-003 termasuk kasus historis yang melibatkan promosi 2023. Kasus publik adalah pengungkapan platform, bukan data mentah akun iklan yang sudah diaudit.

## 2. Asosiasi Video, Konten yang Dapat Diamati, dan Celah Bukti

### REF-001: Prioritas Riset Deliver It 3D

Sudah diperiksa di DOM halaman resmi: ID video `7137293574655298818` berada di bawah judul kasus Voodoo. Membuka halaman embed terlihat split-screen orang dan gim, subtitle komentar bahasa Inggris; putaran ini hanya memeriksa sampul/frame pertama, tidak berhasil memutar lengkap, tidak dapat berdasarkan hal ini mengisi durasi, storyboard per detik, atau ritme suara. Arah eksperimen yang dijelaskan resmi adalah menambahkan komentar manusia nyata ke gameplay.

Masih kurang: jumlah instalasi/pengeluaran video tersebut, siklus tes, wilayah/sistem, detail kelompok kontrol, window atribusi, dan retensi/ROAS. Kenaikan relatif publik tidak dapat diekstrapolasi sebagai ekspektasi keuntungan produk ini.

**Hipotesis produk (menunggu verifikasi):** lebih dahulu membuat audiens memahami tujuan dan tindakan, lalu menggunakan komentar untuk memperbesar emosi, mungkin lebih cocok untuk akuisisi daripada hanya memotong aksi menegangkan. Ditransformasi menjadi kebutuhan pencarian Seed: menemukan materi kontinu "tujuan terlihat—operasi terbaca—umpan balik jelas", dan menunjukkan tempat yang perlu dijelaskan. Versi pertama dapat lebih dahulu menguji narasi suara, tidak memasukkan produksi orang tampil di kamera sebagai kemampuan wajib.

### REF-002: Idle Green Button

Asosiasi halaman antara judul kasus resmi dan ID video `7123190250054159617` sudah diperiksa. Pemutaran video dan pemeriksaan per lensa belum selesai; tidak mengisi awal anotasi visual, audio, atau waktu. Data masih level kasus eksperimen kreatif, kekurangan konsumsi dan skala instalasi per item.

Dipakai untuk memverifikasi apakah "komentar membuat gameplay sederhana lebih mudah dipahami" layak diuji lintas gim. Ia termasuk arah kreatif yang sama dengan REF-001, tidak boleh dianggap tiga template berbeda sudah tervalidasi.

### REF-003: Attack Hole

Resmi secara bersamaan mengungkapkan strategi produksi 500+ kreatif dan 250+ materi kreator tambahan. Ini mendukung kebutuhan iterasi berkelanjutan dan lokalisasi, tetapi tidak dapat mengalokasikan jumlah instalasi seluruh kampanye ke satu video mana pun. Saat ini belum dibangun pemetaan video spesifik ke data efek; tidak dimasukkan ke evaluasi kualitas per klip.

Pemetaan produk: pertahankan ID kreatif, versi hook/bahasa/suara, dan hasil, mendukung pembuatan varian secara bertujuan. Pemetaan ini adalah inferensi produk, bukan kesimpulan kausal yang berlaku untuk semua kreatif.

## 3. Cara Terus Menemukan Video yang Sedang Menaikkan Volume

Memakai "verifikasi dua arah": melacak video dari data bagus, juga melacak data dari video di papan peringkat; hanya menggabungkan saat bukti dapat diasosiasikan.

1. **Entri kasus efek.** Mencari kasus pihak pertama platform, penerbit, dan pembuat; mengombinasikan nama gim, `creative`, `CPI`, `IPM`, `ROAS`, `installs`, `case study`. Lebih dahulu menentukan video/gambar statis/Playable, per item/grup iklan/kampanye, lalu mengekstrak angka; REF-001–003 putaran ini diperoleh lewat jalur ini.
2. **Entri kandidat yang sedang dikampanyekan.** TikTok Top Ads disaring per gim, wilayah, target instalasi, dan rentang waktu yang tersedia; melihat CTR, CVR, Reach masing-masing, merekam satuan dan persentil yang benar-benar ditampilkan platform. Cakupan lebih dahulu 30 hari terakhir, lalu diperluas ke 90 hari; ini saran window pencarian, tidak mengasumsikan antarmuka pasti punya dua opsi cepat ini. Penyaringan, pengurutan, dan performa relatif per detik yang didukung platform lihat [penjelasan operasi resmi](https://ads-useast2a.tiktok.com/resources/help/article/how-to-use-the-top-ads-dashboard). Belum login hanya menampilkan hasil terbatas; putaran ini tidak memperoleh sampel papan peringkat lengkap.
3. **Pencocokan presisi.** Mencocokkan kasus dengan ID video/ID iklan/file versi sama; gim yang sama, sampul mirip, akun yang sama semuanya tidak cukup. Materi yang diubah pembuka, bahasa, atau durasinya dihitung versi berbeda. Estimasi tayangan dan jumlah hari berjalan dari intelijen iklan pihak ketiga hanya untuk menemukan kandidat.
4. **Melengkapi skala dan efek.** Prioritas mencari kasus yang langsung mengungkapkan data materi tersebut; jika informasi publik tidak cukup, pertahankan status kandidat. Nanti setelah punya data kampanye sendiri, asosiasikan ekspor mentah dengan ID iklan. Field yang tidak diketahui dipertahankan kosong; jangan menggabungkan angka dari sumber berbeda atau waktu berbeda.
5. **Menyelesaikan tinjauan media.** Setelah video dapat dilihat lengkap, anotasi hook, gameplay, tindakan, umpan balik, teks, suara, penutup, dan batas waktu nyata; tidak dapat diputar berarti tidak boleh masuk set evaluasi Golden per lensa.

Target pool penemuan putaran pertama disarankan: 20 kandidat satu jalur yang sama → 6 referensi riset dengan bukti efek cukup → usahakan pilih 3 Golden ketat, mencakup minimal dua struktur kreatif. Jumlah adalah target kerja; jangan menurunkan standar bukti demi genap jumlah. Jumlah yang selesai saat ini mengikuti registry.

## 4. Ambang Masuk Pustaka Golden

| Status | Syarat | Dapat Dipakai Bagaimana |
| --- | --- | --- |
| `discovery_candidate` | Menemukan video atau kasus berguna, tetapi efek/asosiasi belum diverifikasi | Petunjuk pencarian, tidak sebagai label sukses |
| `case_linked_reference` | Kasus efek pihak pertama secara jelas mengasosiasikan video spesifik, cakupan data dicatat apa adanya | Meneliti hipotesis kreatif, tidak mengklaim item ini sudah berskala |
| `campaign_reference` | Skala dan efek kampanye pihak pertama, tetapi tidak ada pemetaan per video | Meneliti alur produksi, tidak memberi label efek ke fragmen |
| `golden_verified` | Video spesifik dapat ditinjau lengkap, efek dan skala keduanya terikat versi yang sama, ukuran lengkap, cakupan penerapan jelas | Sebagai pembanding efek di bawah kondisi gim/jalur/audiens tersebut |

Pemeriksaan masuk pustaka ketat sekaligus:

- **Identitas**: ID video/iklan, versi, bahasa, gim, jalur, wilayah, sistem, dan tanggal dapat dilacak.
- **Efek**: minimal satu metrik instalasi atau nilai (mis. CPI, IPM, ROAS) dan benchmark perbandingan yang jelas. Hanya CTR atau tayang banyak tidak cukup membuktikan akuisisi efektif; saat data pasca-instalasi hilang, hanya boleh ditandai akuisisi instalasi efektif, tidak boleh ditandai menguntungkan.
- **Skala**: tayangan/instalasi/pengeluaran versi tersebut dan window observasi punya dasar langsung, cukup untuk membedakan tes kecil kebetulan. Ambang ditetapkan sebelumnya sesuai model ekonomi gim, CPI target, dan error yang dapat diterima; jangan mengarang "garis skala" umum.
- **Keandalan**: rekam ukuran sampel, window atribusi, dan kondisi trafik; kasus publik yang kehilangan field tidak di-upgrade menjadi Golden ketat. Saat data eksperimen tidak jelas, tidak ditandai signifikansi statistik.
- **Transferabilitas**: jalur yang sama diprioritaskan; pemenang historis, lintas jalur, lintas wilayah hanya dipakai di bawah kondisi terbatas. Golden tidak sama dengan selamanya berlaku atau template universal.

## 5. Catatan Eksklusi dan Penurunan Tingkat Putaran Ini

| Petunjuk | Penanganan | Alasan |
| --- | --- | --- |
| [Artik / Magic Sort](https://artik.agency/cases/magic-sort-user-acquisition-case-study) | Belum masuk Golden video untuk saat ini | Hasil optimasi 2025 Q1 mencampur perubahan kreatif, anggaran, dll., memuat tes Playable; tidak memperoleh pemetaan efek/skala per video |
| [Artik / Hidden Objects](https://artik.agency/cases/data-driven-ad-optimization-hidden-objects) | Dikecualikan dari label efek video putaran ini | Data tes inti berasal dari gambar statis, tidak dapat ditransplantasikan ke video kemudian |
| [Supersonic / lessons 2025](https://supersonic.com/?p=106607) | Dipertahankan sebagai petunjuk riset hook | Perbaikan hook rate tidak dapat membuktikan sendiri efek instalasi atau keuntungan |
| Estimasi tayangan, jumlah hari kampanye, dan suka dari situs intelijen iklan | Hanya sebagai sinyal penemuan | Tidak sama dengan konsumsi, instalasi, dan pemulihan nyata, juga tidak otomatis membuktikan skala per item |

## 6. Cara Masuk AutoClip

**Lebih dahulu membangun pustaka referensi dan sampel penerimaan, baru membicarakan model mempelajari pola kampanye.** Sampel saat ini sedikit, sangat historis, dan kekurangan kelompok kontrol gagal; tidak dapat berdasarkan hal ini melatih "prediktor konversi tinggi".

Pustaka referensi menghubungkan bukti dan pembongkaran kreatif dengan `case_id`. Pembongkaran memisahkan "fakta yang diamati", "inferensi model", dan "hipotesis yang menunggu verifikasi"; angka efek tidak dialirkan ke Seed sebagai label yang ditebak. Perlu sekaligus mengumpulkan kreatif biasa/gagal dari gim yang sama dengan kondisi trafik mirip, mengendalikan bias hanya melihat pemenang.

Evaluasi pencarian putaran pertama Seed tetap memakai rekaman layar nyata yang dianotasi manual independen, memeriksa cakupan event, kontinuitas kausal, penentuan posisi, false alarm tanpa event, dan peran produksi. Jev membandingkan pengurutan dan biaya waktu di atas bukti yang sama; tidak boleh hanya berdasarkan dua kasus publik mengklaim dapat memprediksi konversi.

Penerimaan final dipisah: ① tinjauan buta versi manusia dan versi sistem atas materi yang sama; ② efek kelompok kontrol dengan kondisi yang sama di kampanye aktual. Iklan referensi tidak dapat menyediakan hasil kampanye nyata video yang dihasilkan produk ini.

Disarankan pembaruan riset sekali seminggu: menambah kandidat terbaru, memverifikasi tautan yang tidak berlaku, merekam alasan upgrade/penurunan tingkat; tiap versi evaluasi membekukan ID kasus dan versi anotasi, referensi baru masuk versi berikutnya, agar tidak mengubah model sambil mengubah soal ujian. Di sini mendefinisikan alur pemeliharaan, belum membangun tugas terjadwal otomatis.

Celah terbesar saat ini adalah **data skala per video, serta anotasi storyboard setelah pemutaran lengkap**. Pustaka materi sudah dibangun, tetapi penerimaan Golden ketat tetap menunggu bukti ini dilengkapi.
