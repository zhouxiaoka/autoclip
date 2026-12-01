# Rencana Rollout Dual Analisis dan Peluncuran 1.4

2026-09-26, disesuaikan dengan konfirmasi pengguna terbaru. Tujuannya adalah menyatukan pengalaman, memilih cara pemrosesan berdasarkan kemampuan dan biaya; tidak memaksa pengguna lama untuk meningkatkan pipeline visual. Rencana ini mencakup pengembangan, verifikasi, dan materi peluncuran, peluncuran eksternal tetap memerlukan penerimaan dan otorisasi pengguna. Dorongan otomatis yang ada hingga 27 September, tidak memperpanjang secara mandiri karena rencana ini.

## Keterbatasan Produk Tetap

Di lapisan inti mempertahankan dua jalur analisis subtitle dan visual, pintu masuk/konfirmasi/proyek/editing/pengemasan/ekspor bersama. Preferensi pengguna adalah "analisis subtitle/harga rendah/pilihan cerdas/analisis visual". Model memiliki kemampuan multimodal hanya berarti tersedia, tidak berarti diotorisasi untuk dipanggil setiap kali.

- Pengguna lama yang kekurangan field preferensi baru default ke analisis subtitle; menyimpan konfigurasi visual saja tidak mengubah preferensi.
- Panduan pengguna baru dapat merekomendasikan pilihan cerdas, pengguna menerima lalu menyimpan; hanya model teks masih dapat menyelesaikan alur kerja subtitle.
- Mode subtitle tidak boleh memanggil antarmuka visual untuk skrining awal impor, rekomendasi, analisis resmi; terlebih dahulu memeriksa kemampuan subtitle/transkripsi lokal, ketika hilang jelaskan langkah selanjutnya, pertahankan materi. Hanya konfigurasi model teks sudah cukup, tetapi tanpa sumber subtitle masih memerlukan transkripsi yang tersedia atau SRT dari pengguna.
- Pilihan cerdas terlebih dahulu menggunakan informasi sumber, ketersediaan subtitle, rasio dan permintaan pengguna; jika memerlukan skrining visual berbayar, perlu dijelaskan terlebih dahulu dan diaktifkan oleh pengguna dengan skrining terbatas. Tidak boleh diam-diam memanggil model visual hanya untuk menentukan apakah menggunakan visual.
- Halaman konfirmasi menampilkan cara yang direkomendasikan, dasar, model, dan informasi biaya yang diketahui. Ketika tidak ada estimasi penggunaan yang andal, tidak menampilkan jumlah fiktif. Memungkinkan mengubah cara produksi/membatalkan jenis produksi; pemahaman resmi masih memerlukan konfirmasi eksplisit.
- Ketika visual tidak tersedia atau tidak sesuai, berikan peringatan jelas, tidak melakukan upgrade model diam-diam atau beralih ke jalur berbayar lain. Analisis subtitle tidak menjamin pengidentifikasi aksi game tanpa dialog.
- Pemotongan konten/highlight/edit draft promosi adalah jenis output, subtitle/visual adalah cara analisis, tidak dapat menggunakan enumerasi yang sama. Template, komposisi, subtitle, editing, dan ekspor terbuka untuk kedua sumber; panggilan model tambahan seperti penulisan ulang teks perlu dipicu secara eksplisit.

## Eksekusi Berdasarkan Ketergantungan

| Urutan | Pekerjaan dan Pengiriman | Standar Lulus | Status Saat Ini |
| --- | --- | --- | --- |
| 1 | Perbaikan dasar impor 1.3.5: Scope Path, isolasi file sementara tugas | Tanpa subtitle dapat masuk ke transkripsi; unduhan konkuren nama sama dan file sisa tidak mencampur proyek; regresi impor lama | Sudah diperbaiki; 23 item regresi terkait lulus |
| 2 | Kontrak konfigurasi dan kompatibilitas mundur: preferensi analisis, kemampuan model, sumber/rekomendasi/konfirmasi hasil disimpan terpisah | Proyek lama/konfigurasi lama perilaku field hilang tidak berubah; menyimpan model multimodal tidak otomatis mengubah mode; API menolak nilai ilegal | Sudah diimplementasikan: #201-202; konfigurasi lama default subtitle, rekomendasi dan snapshot konfirmasi terpisah |
| 3 | Rute dual backend dan batas biaya | Matriks 3 preferensi×visual config ada/tidak×subtitle ada/tidak; mode biaya rendah panggilan visual adalah 0; jumlah analisis resmi sebelum konfirmasi adalah 0; retry tidak memanggil biaya ganda | Sudah diimplementasikan: #202, #204-208; otorisasi offline/matriks gagal lulus, jalur model nyata masih menunggu penerimaan |
| 4 | Impor/konfirmasi interaksi bersama, pengaturan dan teks 8 bahasa | Tidak ada pintu masuk game baru; dapat melihat rekomendasi dan koreksi; model/subtitle hilang dapat pulih; kedua sumber berbagi editing dan pengemasan | Sudah diimplementasikan: #203, #205, #209; preferensi 8 bahasa/konfirmasi, bukti subtitle lokal dan editing unified, alur native lengkap menunggu penerimaan |
| 5 | Efek sampel nyata dan catatan biaya | Baseline subtitle wawancara dipertahankan; pertama terima parkour, lalu perluas synth/driving; catat batas event, salah pilih, waktu modifikasi, waktu pakai, dan usage; setidaknya satu set tinjauan ulang pengguna | Sedang berjalan: sampel visual nyata 347.921 detik ungkap timeout dan kandidat panjang batch gagal, masing-masing diagnose/perbaiki; kreativitas multi-game dan usage masih menunggu penerimaan |
| 6 | Kandidat final, proyek lama dan regresi desktop | Repack submit final; import→konfirmasi→editing→download disk macOS dan Windows nyata; versi upgrade dan rollback; versi/artifact konsisten | Sedang berjalan: #210 internal RC1 runtime/tanda tangan paket macOS lulus; Windows build, penyimpanan native dan upgrade menunggu penerimaan |
| 7 | Sinkronisasi website, README dan materi release | Copy sesuai kemampuan yang sudah diterima; demo dari produk nyata; versi download, versi rilis fitur pertama terpisah; aliran data privacy akurat | Sudah ada naskah review LAUNCH_1_4_REVIEW.md; demo nyata dan peluncuran masih bergantung pada 5, 6 |

Sesuai persyaratan pengguna terbaru, setiap perbaikan atau fitur independen branch dan PR terpisah; ketika bergantung pada kandidat 1.4 yang belum di-merge, buat PR dependensi dengan baseline codex/1.4-integration, tidak langsung menumpuk commit atau auto-merge. Pertahankan materi workspace utama. Periksa dua branch kemampuan konfigurasi yang ada terlebih dahulu, hindari pekerjaan ulang. Saklar fitur tidak dapat "import langsung otomatis dengan analisis resmi".

## Paket Pekerjaan Pendukung Website dan Release

Asumsi homepage: "Ubah yang terbaik dari video panjang menjadi video pendek yang dapat dibagikan." Copy sekunder menjelaskan cara produksi yang direkomendasikan setelah impor, pengguna konfirmasi menghasilkan potongan, highlight, atau draft promosi, editing dan export di workspace yang sama. Pertahankan scenario wawancara/kuliah, tambah halaman scenario game; tidak mengubah produk hanya untuk iklan game.

Pengiriman simultan:

1. Tiga langkah alur homepage, bandingkan kemampuan dan biaya subtitle/visual, halaman scenario game; sinkronisasi versi website hanya memperbarui informasi download, tidak otomatis mengubah versi rilis fitur pertama.
2. Material pemula dengan hak penggunaan, panduan konfigurasi model visual dan tutorial subtitle biaya rendah; menampilkan kandidat pilihan dari materi yang sama, koreksi manual dan export nyata.
3. Penjelasan privacy, petunjuk halaman pengaturan, FAQ dan README sinkronisasi: editing lokal; analisis subtitle cloud mengirim teks, analisis visual cloud mengirim frame sample dan teks terkait; hanya saat publish mengunggah video final ke platform target. Hapus komitmen biaya rendah tetap umum.
4. Tampilan 8 bahasa, bahasa website existing, link install/download, changelog dan batasan yang diketahui sesuai cakupan rilis yang sama; 6 template tidak perlu perluas, karaoke tunda.
5. Lanjutkan saklar privacy untuk statistik import, rekomendasi, konfirmasi, draft, editing dan export sukses, bedakan klik download dan save actual; tidak boleh mencatat konten materi, kunci, URL dan field sensitif baru.

## Penjadwalan dan Ambang Keputusan

26 September pertama selesai langkah 1 dan perbaikan kontrak dual pipeline; kemudian develop 2→3→4, persiapan sample 5 dan draft copy 7 dapat berjalan simultan. Setiap langkah lulus lalu lanjutkan item dependensi, jangan gunakan tanggal menggantikan penerimaan. Jendela 27 September dinilai berdasarkan bukti saat itu: scope dual pipeline baru belum diimplementasikan, kualitas nyata dan penerimaan lintas platform juga belum selesai, tidak menjanjikan kondisi rilis resmi dalam satu hari.

Jika tidak dapat memenuhi L2 dan ambang install 1.4 original, laporkan gap aktual dan sarankan menyesuaikan tanggal atau tentukan scope versi test yang terkontrol; versi test juga tidak dapat mengklaim "one-click scale". Tanpa konfirmasi scope tidak otomatis turunkan target kualitas buy volume hanya menjadi dapat export. Rilis final/peluncuran website harus menyediakan artefak yang dapat ditinjau sebelumnya, dilaksanakan sesuai otorisasi pengguna saat itu.

## 26 September: Peninggalan Dasar Preferensi Analisis Independen

`codex/analysis-preferences` menambah kontrak analysis-preferences.json independen: subtitle / auto / visual, default subtitle, persetujuan skrining visual default tertutup. Konfigurasi model tidak mengubah preferensi; mode subtitle menolak membuka skrining visual. Validasi ketat nilai ilegal, simpan atomik, file rusak jelas error dan pertahankan file asli.

Ini hanya penyimpanan internal dan penilaian izin murni, tidak mengekspos API atau mode selector, tidak mengubah rute import dan analisis resmi yang ada; tidak dapat mengklaim produk sudah memenuhi zero visual call mode subtitle. PR berikutnya akan menghubungkan rute, snapshot konfirmasi dan API, lalu menghubungkan pengaturan dan interaksi impor.

Verifikasi: 19 item test preferensi baru dan 31 item test smart import existing semuanya lulus; file baru Ruff E9/F63/F7/F82 lulus. Test menggunakan direktori terisolasi dan model simulated, tidak memanggil antarmuka berbayar.

## 26 September: Rute Otorisasi Backend (Draft PR independen, dependensi #201)

`codex/analysis-routing` menghubungkan API preferensi, snapshot preferensi rencana impor, recommended_analysis, dan confirmed_analysis saat konfirmasi. Mode subtitle tidak menjalankan praseleksi visual; auto tanpa izin praseleksi menggunakan saran konservatif lokal, tidak berpura-pura sebagai identifikasi AI. Konfirmasi dapat secara eksplisit mengoreksi subtitle/visual, kegagalan validasi mempertahankan status menunggu konfirmasi; perubahan preferensi global tidak mengubah rencana yang sudah dihasilkan. Produksi visual resmi memeriksa rute yang sudah dikonfirmasi.

Cakupan adaptasi saat ini: potongan konten tetap mengikuti pipeline subtitle asli, highlight/promosi tetap menggunakan pipeline event visual. Adaptasi highlight/promosi sumber subtitle, rekomendasi bukti lokal yang lebih akurat, koreksi mode frontend, dan teks delapan bahasa belum selesai. PR ini harus tetap draf, tidak dapat digabung sendiri untuk digunakan pengguna; titik akhir khusus visual lama juga belum dimasukkan ke tata kelola preferensi global, tidak dapat menggeneralisasi uji impor seragam menjadi nol panggilan visual untuk seluruh produk.

Uji impor visual yang ada secara eksplisit mengaktifkan preferensi visual; uji baru mencakup 3 mode × 2 konfigurasi × 2 status subtitle dengan jumlah praseleksi tidak diotorisasi bernilai 0, serta eksekusi subtitle impor→konfirmasi, perubahan konfigurasi tidak upgrade, pilihan ilegal tetap ditampung sementara, dan validasi ketat API preferensi. Semua tidak memanggil antarmuka berbayar.

Hasil verifikasi: pertama kali terkait + regresi Studio 156 lulus, 1 kasus lama gagal karena tidak ada konfirmasi visual eksplisit; setelah kasus itu diperbarui, 65 item terkait semuanya lulus (mencakup 64 item sebelumnya dan kasus yang dikoreksi). Kasus Studio lainnya tidak diubah. Aturan Ruff penting file yang diubah lulus, 5 penutupan exception F821 di jobs.py juga ada di baseline, tidak diklaim Lint seluruh file lulus.

## 26 September: UI Pengaturan Mode dan Konfirmasi Impor (dependensi #202)

`codex/analysis-mode-ui` menambah kategori pengaturan "Cara Analisis", dapat menyimpan preferensi subtitle/auto/visual, skrining berbayar check terpisah, kembali ke subtitle hapus persetujuan. Halaman konfirmasi impor menampilkan rute kali ini, model visual dan penjelasan data/billing, dapat mengoreksi rute; tidak cocok dengan jenis produksi atau konfigurasi visual hilang mencegah submit dan memberi peringatan, pertahankan konten dipilih. API konfirmasi secara eksplisit membawa analysis_mode. 8 bahasa mencakup copy UI baru.

Verifikasi: 108 item test frontend lulus, type, ESLint dan production build lulus. Browser nyata lokal front-end verifikasi pengaturan baca, mode auto save dan refresh persist, skrining berbayar off; data di /tmp/autoclip-mode-ui-check, tidak menggunakan proyek pengguna atau memanggil model. Screenshot /tmp/autoclip-analysis-settings.png. Mode mismatch, capability missing dan konfirmasi parameter halaman konfirmasi ditutupi oleh component interaction test, belum selesai video nyata browser end-to-end acceptance.

Masih memerlukan adaptasi highlight/promosi sumber subtitle, tata kelola titik akhir biaya rendah lengkap, rekomendasi bukti lokal dan sampel nyata/penerimaan lintas platform. Item ini tetap draft, tidak dapat mengklaim dual pipeline selesai atau kandidat dapat release.

## 26 September: Adaptasi Highlight Subtitle (dependensi #203)

`codex/subtitle-highlights` memakai titled_clips dari pipeline subtitle putaran ini, tidak membaca kandidat sisa proyek lama, tidak menambah panggilan model visual atau naskah. Berdasarkan final_score yang ada, pilih maksimal 6 rentang semantik utuh, saring rentang ilegal/di luar batas dan yang sangat tumpang tindih; tidak memecah sesuai durasi target. Hasilkan draf origin=subtitle-highlight, masuk model editing/ekspor yang sama. Potongan konten dan highlight subtitle yang dipilih bersama berbagi satu pipeline subtitle, gagal juga tidak dicoba ulang. Pipeline subtitle asli mencakup transkripsi, model teks, dan rendering potongan yang ada, tidak berarti seluruh tugas gratis atau bebas render.

Halaman konfirmasi memungkinkan subtitle + highlight, cakupan sinkronisasi petunjuk delapan bahasa; promosi tetap secara eksplisit membutuhkan visual. Highlight subtitle berdasarkan semantik ucapan, tidak menjanjikan identifikasi aksi game tanpa dialog.

Verifikasi: 49 item uji terkait subtitle/perutean/impor lulus; setelah melengkapi uji API impor nyata→konfirmasi highlight subtitle→simpan editor, 5 item modul baru semuanya lulus (tumpang tindih dengan 4 item sebelumnya). 108 item uji frontend, tipe, Lint, dan build produksi lulus. Model dan hasil analisis subtitle disimulasikan, video sumber berupa fixture uji; tidak dianggap penerimaan efek model teks nyata atau sampel nyata. Langkah berikutnya melengkapi tata kelola otorisasi titik akhir lama, bukti rekomendasi lokal, dan perbandingan sampel nyata, sumber promosi subtitle belum teradaptasi.

## 26 Malam: Batas Konfirmasi Entri Re-analisis Lama

Cabang independen codex/legacy-analysis-confirmation, dependensi #204. POST /studio/{id}/analyze proyek lama sebelumnya berdasarkan ada/tidaknya smart_import langsung memanggil analisis visual, melewati preferensi dan konfirmasi baru. Sekarang secara seragam mengubah ke ImportOptions lalu masuk inspect_project, mempertahankan jenis keluaran kreatif lama tetapi tidak menganggapnya sebagai otorisasi visual; mode subtitle tanpa praseleksi visual, produksi resmi menunggu konfirmasi. Mempertahankan draf lama, materi asli, dan preferensi keluaran. 48 item regresi offline terkait lulus, ditambah 3 jenis uji API nyata untuk tujuan proyek lama, panggilan model dan produksi sebelum konfirmasi keduanya diset sebagai sentinel kegagalan. Tidak memanggil model berbayar.

Petunjuk eksekusi otomatis sudah disinkronkan dengan rantai dependensi PR independen dan cakupan jalur ganda terbaru, tetap berakhir 27 September, tidak memperpanjang sendiri. Perbaikan ini hanya menutup titik masuk reanalisis lama; batas biaya model seperti penulisan ulang naskah dan penerjemahan masih perlu audit per item, tidak diklaim semua titik akhir berbayar selesai ditata kelola.

## 26 Malam: Penyelesaian Regresi CI Lengkap

Periksa remote #204/#205 menemukan backend gagal: test_stage_annotation_and_quick_fallback_preserve_diagnostics masih default config visual yang berarti praseleksi, di bawah kontrak baru sebenarnya local, sehingga asersi timeout tidak valid. Cabang perbaikan independen codex/vision-consent-ci membuat kasus timeout itu secara eksplisit mengotorisasi auto+visual_screening; ditambah kasus terbalik yang saat tidak diotorisasi nol panggilan provider dan tidak memalsukan diagnostik timeout, tanpa membatalkan aturan izin produk. Sisa pemeriksaan frontend, Docker, dan dokumen remote lulus. Hasil regresi backend lokal lengkap ada di catatan PR ini, commit remote baru perlu diverifikasi terpisah.

Batas biaya berikutnya: text_json saat model teks tidak tersedia secara otomatis memakai antarmuka visual, memengaruhi penulisan ulang naskah dan penerjemahan ekspor. Harus lebih dahulu menghapus fallback tersirat atau merancang otorisasi eksplisit, baru menambah generasi promosi subtitle; tidak dapat melanjutkan jalur upgrade tersirat itu. Item besar tersisa mencakup bukti rekomendasi lokal, kualitas/biaya sampel model nyata, instalasi/upgrade native final/Windows, materi situs resmi, dan integrasi PR dependensi. Draf dependensi belum digabung, tidak memakai uji tunggal menggantikan penerimaan RC.

Regresi lengkap backend/tests putaran ini 549 item lulus (32 item peringatan deprekasi dan sejenisnya yang sudah ada), aturan Ruff penting pada uji yang diubah lulus. CI remote baru masih perlu verifikasi; lampu merah commit PR lama tidak akan otomatis jadi hijau karena perbaikan PR turunan.

## 26 Malam: Tugas Teks Dilarang Upgrade Implisit ke Antarmuka Visual

Cabang independen codex/text-model-no-fallback, dependensi #206. text_json dipakai untuk penulisan ulang naskah dan penerjemahan ekspor, sebelumnya saat model teks tidak tersedia otomatis memanggil antarmuka visual. Sekarang saat model teks tidak ada langsung gagal eksplisit, kegagalan panggilan model juga tidak beralih provider; permintaan teks normal mempertahankan perilaku asli. Konfigurasi model visual tidak lagi memengaruhi perutean tugas teks. 27 item uji terkait lulus (baru matriks ketersediaan/gagal tanpa fallback, diagnostik visual dan uji penerjemahan yang ada). Perubahan ini belum menambah promosi subtitle, pengembangan berikutnya berdasarkan panggilan model teks eksplisit, tidak diklaim kualitas akuisisi sudah memenuhi standar.

## 27 September: Draft Promosi Sumber Subtitle (dependensi #207)

Cabang independen codex/subtitle-promo. Konfirmasi subtitle sekarang mendukung promo, memakai kandidat semantik utuh dari pipeline teks putaran ini; maksimal 6 kandidat, masing-masing hanya mengirim bukti subtitle sesuai maksimal 1500 karakter, satu panggilan model teks tambahan mengembalikan maksimal 3 draf. Tidak mengirim subtitle tidak terkait, tidak memanggil antarmuka visual; kurang bukti subtitle lebih dahulu gagal, model tidak boleh mengubah batas atau merujuk kandidat tidak valid, skema duplikat pada fragmen yang sama dideduplikasi. Hasilkan subtitle-promo masuk model editing/ekspor bersama, memakai template v6 yang ada. Tidak menyebut varian judul atau draf dapat diedit sebagai penyelesaian kualitas akuisisi.

Antarmuka konfirmasi, petunjuk delapan bahasa untuk panggilan teks tambahan dan tinjauan manual; kedua sumber dapat membuat draf promosi. Model teks tidak tersedia mengikuti #207 gagal eksplisit, tidak fallback ke visual. Highlight dan promosi yang dipilih bersama memakai ulang satu analisis subtitle. Target masih menunggu evaluasi sampel nyata, akurasi faktual naskah hanya dapat dijaga oleh batasan prompt dan tinjauan manual, tidak dapat menjamin model bebas sepenuhnya dari fiksi; model tidak mengubah batas fragmen sumber dijamin oleh validasi terstruktur.

26 item backend tertarget, 108 item frontend, tipe, dan Lint sudah lulus; hasil backend dan build lengkap ada di PR tersebut. Uji mensimulasikan model teks, tanpa panggilan berbayar. Belumlah selesai penerimaan tampilan video dari input nyata hingga ekspor, biaya aktual, dan instalasi lintas platform. Selanjutnya melanjutkan bukti rekomendasi cepat lokal, perbandingan sampel nyata, kandidat integrasi/instalasi dan materi situs resmi, jendela 27 September tidak menggantikan penerimaan.

Verifikasi lokal final: backend/tests lengkap 561 item lulus (32 item peringatan yang sudah ada), 108 item frontend, tipe, ESLint, build produksi lulus; Ruff penting backend yang baru lulus. CI remote perlu diverifikasi terpisah setelah commit.

## 27 September: Rekomendasi Subtitle Lokal Terbatas (dependensi #208)

Cabang independen codex/local-import-evidence. Rekomendasi otomatis untuk biaya rendah/praseleksi visual tidak diotorisasi membaca input.srt di direktori yang sama dengan video, maksimal 256KiB; memparse subtitle non-kosong yang valid dan berada dalam rentang video asli, menggabungkan cakupan durasi, deduplikasi menurut rentang waktu. Tidak memanggil model teks/visual, tidak memulai transkripsi, tidak menebak jenis game dari nama file. Subtitle yang tersedia mengusulkan content; baru mengusulkan highlight tambahan jika minimal 3 rentang berbeda dengan cakupan gabungan 5 detik, ini heuristik konservatif kelayakan produksi, bukan penilaian kualitas. Promosi tidak otomatis dicentang karena ada subtitle, pengguna tetap dapat memilih tambahan.

Subtitle yang hilang berarti memerlukan transkripsi atau subtitle dari pengguna (tidak diklaim sudah dikonfirmasi ada suara); rusak, gagal dibaca, terlalu besar, atau semuanya di luar batas tidak otomatis dicentang, mempertahankan pilihan manual dan materi. local_evidence yang dikembalikan hanya berisi status/jumlah/cakupan durasi, tanpa isi subtitle atau path lokal. Tujuan yang ditetapkan manual diprioritaskan, mempertahankan rasio gambar dan bahasa asli, tidak mengarang jenis konten. Temuan subtitle proyek lama yang disimpan di direktori lain, serta kesiapan model transkripsi masih perlu diperluas kemudian dengan konteks proyek.

73 item regresi tertarget lulus; setelah melengkapi cegah pembengkakan subtitle duplikat, 8 item modul lulus; 108 item frontend, tipe, Lint, build produksi lulus, Ruff penting perubahan backend lulus. Hasil regresi lengkap ada di catatan PR. Semua verifikasi berupa uji terisolasi, tidak memanggil model, tidak dianggap penerimaan kualitas materi nyata.

Regresi backend lengkap 568 item lulus; penyesuaian deduplikasi subtitle duplikat terakhir dijalankan lagi 8 item modul lulus. CI lengkap online untuk commit baru perlu verifikasi independen, tidak memakai kesimpulan hijau #208.

## 27 September: Pembaruan Scope Penerimaan

Pengguna konfirmasi belum ada komputer penerimaan Windows, lebih dahulu lanjutkan macOS, instalasi/impor/penyimpanan native Windows tetap menunggu penerimaan. Upgrade fixture terkontrol non-kosong macOS 1.3.5 resmi, ekspor film lama masuk editor bersama, rollback cadangan lengkap saat berhenti, dan pemeriksaan ulang daftar native lulus; pemasangan DMG kandidat/startup data kosong terisolasi lulus. Enam highlight nyata semuanya sudah dirender dan didekode vertikal. Bukti detail dan batasan cakupan ada di [RC_ACCEPTANCE_1_4.md](RC_ACCEPTANCE_1_4.md), peluncuran eksternal belumlah disetujui.

## 27 September: Perbaikan Rasio Otomatis Didorong Penerimaan Native (#213)

Rantai native nyata menghasilkan 6 highlight dan 3 promosi dengan sukses diekspor dan disimpan; ditemukan bahwa setelah mengganti cara analisis, parameter otomatis promosi masih mengikuti rasio gambar asli, dibuka #213 terpisah untuk perbaikan. Parameter dibekukan sesuai target, highlight mengikuti saran, promosi otomatis 9:16, penunjukan pengguna diprioritaskan, ringkasan konfirmasi disinkronkan. 587 backend/108 frontend, tipe, Lint, dan 5 item CI remote untuk commit kode lulus; paket macOS baru konfirmasi native→pemutaran ulang hasil lokal→unduhan dan dekoding ekspor vertikal/hash/tanda tangan lulus, tanpa penambahan panggilan berbayar. Detail ada di RC_ACCEPTANCE_1_4.md. Windows hanya build lulus, pengguna secara eksplisit menunda penerimaan aktual. Kualitas multi-game dan kreatif, integrasi, serta persetujuan rilis belumlah selesai.
