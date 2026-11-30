# Catatan Kandidat dan Penerimaan Perbaikan 1.5.1

Status: **NO-GO / belum dirilis resmi**. Ini adalah catatan cakupan dan celah kandidat 1.5.1, bukan `acceptance.json` yang lulus. Build kandidat tidak boleh menjadi bukti sudah dirilis atau penerimaan produk lulus; tidak dipromosikan, umpan balik tidak ditutup.

## Cakupan Kandidat

1. Konfigurasi sampul lama yang tidak valid tidak lagi menghalangi pengaturan model AI; konfigurasi asal dipertahankan dan diperbolehkan dikoreksi, terkait #257 / #258.
2. Permintaan aman seperti GET mempertahankan anggaran retry; 500/503/timeout berkelanjutan maksimal di-retry dua kali; permintaan tulis tidak di-retry otomatis.
3. Kegagalan produksi video otomatis mempertahankan kode error terkendali, dan masuk ke statistik kondisi terminal frontend.
4. Saat SQLite lama diduduki, deteksi journal opsional inisialisasi dapat ditunda; seluruh koneksi tidak dianggap gagal.
5. Konfigurasi analisis/visual lama yang tidak valid diberi petunjuk terpisah, koneksi valid lainnya dipertahankan; file pengaturan baru yang rusak boleh dikoreksi di editor, saat simpan eksplisit file asal di-backup secara privat. Tidak memotong kunci, tidak mengosongkan alamat lalu mengirim kunci asal ke layanan default; pembacaan runtime tetap secara ketat menolak dokumen rusak.
6. Status SenseVoice diubah menjadi file sementara independen dan diganti secara atomik setelah handle ditutup, menghindari file sementara read-only residu; status/ready JSON yang rusak dapat dipulihkan.
7. Pembuat/inferensi detektor YuNet bersama dikunci dan hasilnya disalin, mencegah video yang mendeteksi bersamaan saling menimpa input dan mencampurkan posisi orang yang salah.
8. Layanan sampul Gemini/Grok/GLM lama yang dikonfigurasi independen mempertahankan protokol generate gambar native dan alamat asal, menghindari migrasi ke protokol OpenAI; tiga regresi batas migrasi nyata gagal pada implementasi lama.
9. Job Windows menemukan di regresi baru bahwa file sementara independen tetap tidak menjamin dua penggantian konkuren sukses (WinError 5). Baca/tulis status berbagi lagi kunci dalam proses, ditambahkan regresi baca/tulis 8 thread/100 kali tanpa mock; kunci operasi asal tetap menangani mutual exclusion instalasi/inferensi lintas proses.
10. Dokumen ready persiapan model SenseVoice juga memakai file sementara independen setelah ditutup dan kunci baca/tulis bersama; `ready.tmp` read-only residu tidak lagi menghambat persiapan.
11. Saat alur otomatis gagal di tahap penyaringan, generation diakhiri secara sinkron; kegagalan render/persiapan sesuai kebutuhan mempertahankan kode error terkendali, ringkasan membedakan satu dan beberapa jenis penyebab; retry sukses membersihkan kode lama, partial juga mencatat bagian yang gagal.
12. Produksi sesuai kebutuhan, retry, render, dan analisis visual ketika eksekutor menolak dispatch kembali ke status gagal yang dapat di-retry, video jadi existing dipertahankan, tidak tertinggal di preparing/running/queued; satu kegagalan dispatch tidak menghambat versi platform lain.
13. Konfigurasi rusak tidak lagi ditandai sebagai tersimpan, beranda mengembalikan entri layanan koneksi; regresi tiga jenis dokumen rusak semuanya gagal pada implementasi lama. Penerimaan browser terisolasi menegaskan setelah dikoreksi model dapat ditemukan, uji koneksi, simpan dan segarkan; file rusak asli di-backup per byte, izin 0600.
14. Penerimaan paket kandidat native mereproduksi produksi satu-klik yang salah melompat ke halaman konfirmasi lama: impor otomatis sejak dibuat tidak ditandai menunggu konfirmasi, proyek otomatis lama juga tetap di halaman progres; impor manual tetap menuntut konfirmasi. Regresi API/database nyata penundaan worker penyaringan gagal pada implementasi lama, lulus setelah diperbaiki.
15. Input lokal video jadi qwen-plus nyata tidak punya sumber program, tetapi teks mengisi nama program atau kurung sumber kosong. Prompt menegaskan sumber tidak diketahui tidak ditebak, dan mesin lokal menahan deskripsi sumber tanpa dasar, mempertahankan judul dan deskripsi normal; empat kondisi output aktual gagal pada implementasi lama. Aturan ini tidak menjamin semua fakta model benar, tetap perlu penerimaan konten per video.
16. Saat menyiapkan SenseVoice pada paket kandidat macOS nyata, editdistance di Python 3.13 paket kembali ke kompilasi sumber dan gagal karena tautan SDK; CI sumber membawa alat kompilasi sendiri, tidak mengungkap kondisi instalasi terminal. Build desktop memakai Python portabel nyata membangun dan memverifikasi wheel tersebut lebih awal, dikemas bersama backend; instalasi terminal melarang kompilasi sumber dependensi ini. Dua build desktop menambah pemeriksaan persiapan SenseVoice, unduhan model, dan transkripsi offline di dalam paket instalasi nyata. Mengikuti hasil commit/paket instalasi baru; lampu hijau lama tidak boleh meloloskan.

17. Penyeleksian otomatis native sesaat menampilkan penjelasan konfirmasi manual; status atas setelah kegagalan masih mengklaim AI sedang memproduksi. Alur otomatis tidak lagi menuntut konfirmasi, kegagalan menampilkan kondisi terminal; tiga regresi render komponen nyata mempertahankan penjelasan manual, dua di antaranya gagal pada implementasi lama.

18. Teks penerimaan qwen-plus native baru memberi label Meta / Zuckerberg yang tidak muncul pada subtitle lokal. Materi lokal sumber tidak diketahui hanya mempertahankan kata asal yang muncul di subtitle, tidak menebak identitas dari judul referensi; saring dahulu lalu terapkan batas jumlah platform, kata Inggris dicocokkan per kata utuh. Tiga kondisi output nyata gagal pada implementasi lama; setelah diperbaiki, 17 regresi teks rilis lulus. Sumber yang diketahui mempertahankan aturan topik platform asal; aturan ini tetap tidak menjamin semua fakta model judul dan deskripsi benar.

19. Retry render biasa hanya memeriksa failed di luar kunci; permintaan lain yang sudah mengambil atau menyelesaikan tetap mungkin diubah kembali menjadi queued oleh permintaan lama dan mengosongkan asosiasi tugas. Sama seperti retry persiapan, verifikasi ulang failed di dalam modifikasi kunci yang sama, mempertahankan tugas dan kondisi terminal permintaan lain. Regresi selang terkendali penyimpanan JSON nyata mencakup tiga kasus queued/running/completed, implementasi lama tiga-tiganya gagal, setelah diperbaiki 25 regresi bersebelahan lulus.

Pengguna juga meminta tata letak ulang halaman video jadi: video jadi vertikal ditampilkan utuh dalam pratinjau dengan batas atas tinggi, menghindari kontainer 16:9 yang dipotong lalu salah menampilkan horizontal; judul hanya dipertahankan satu di area teks sampul, label produksi independen dihapus, detail dapat dilihat saat hover. Status tidak selesai tetap di badge pratinjau, penjelasan kegagalan dan penurunan tingkat dipertahankan lengkap. Operasi teks rilis dan pratinjau/publikasi/unduh di bawah dijaga selaras; penambahan platform dan catatan ekspor di toolbar yang sama. Diverifikasi dengan salinan terisolasi video jadi penerimaan nyata pada tiga kolom, dua kolom, satu kolom, dan layar sempit delapan bahasa; tidak mengirim monitoring. Tiga pemanggilan teks nyata selanjutnya memverifikasi dasar label. Overflow toolbar Rusia direproduksi dan dikoreksi dalam penerimaan. Bukti tata letak ini berasal dari pratinjau browser sumber; tetap perlu penerimaan paket kandidat yang sesuai.

Kandidat memakai commit sumber aktual v1.5.0 `e940f5aef485409b13950c405fab6a9344376c88` sebagai baseline, hanya membawa perbaikan, regresi, dan gerbang kualitas yang diperlukan; mengecualikan perubahan README/material demo setelahnya. Perbaikan prasyarat lint kebenaran dan alur kualitas di-commit terpisah, tidak melompati pemeriksaan yang gagal.

Rilis memakai alat versi terpadu untuk memperbarui versi desktop, backend, CLI/MCP, dan CHANGELOG; tag target tetap perlu menjalankan ulang CI dan build dua platform; hasil sumber tidak dapat menggantikan bukti paket instalasi.

## Bukti Existing dan Keterbatasan

Pemeriksaan tertarget perbaikan asal lulus: 172 item backend, 205 item frontend, serta lint/typecheck/build; kasus kegagalan berkelanjutan jalur permintaan Axios nyata gagal di kode lama, lulus setelah diperbaiki. Ini membuktikan kondisi yang sudah dicakup tersebut diperbaiki, tidak membuktikan pengguna Windows sudah pulih.

Pemeriksaan sumber putaran sebelumnya: backend 1112 passed / 2 skipped, frontend 205 passed. Dua skip masing-masing adalah kasus Windows IOCP yang tidak dapat dijalankan di macOS saat ini, dan deteksi Upload-Post eksternal yang opt-in eksplisit. Sebelumnya ditemukan NumPy hilang menyebabkan Whisper skip tambahan; dependensi sudah dilengkapi dan skip tidak dikenal ditetapkan sebagai blokir; putaran ini menambah lagi dependensi tes OpenCV nyata.

Regresi baru review keseluruhan gagal pada implementasi lama: residu read-only SenseVoice/tulis status konkuren/status rusak 6 item, jalur ready rusak 3 item, API analisis/visual lama dan pengaturan rusak 5 item, model transkripsi lama tidak valid 1 item, koreksi analisis UI mempertahankan pengikatan lain 1 item, konkuren layar campuran YuNet nyata 1 item. Setelah perbaikan yang bersesuaian, 68 item pengaturan dan SenseVoice, 30 item framing, 11 item status UI pengaturan semuanya lulus; 19 item validator/runner penerimaan dan actionlint lulus. Job runtime media Windows baru memakai Python versi sama desktop, memverifikasi pemulihan file YuNet dan SenseVoice nyata; tetap tidak menggantikan penerimaan paket instalasi final.

Pemeriksaan sumber penuh putaran ini lulus: backend 1128 passed / 2 allowed skips, frontend 206 passed; lint, types, build, versi/dokumen, dan batasan kualitas offline lulus. Selain itu dilengkapi kontrak versi Cargo.lock, mencegah alat versi melaporkan selaras tetapi meninggalkan file kunci lama. Total 21 regresi penerimaan/runner/alat versi lulus. Setelah beralih ke baseline v1.5.0 dan menyatukan 1.5.1, mengikuti pemeriksaan ulang dan CI remote SHA final; catatan lokal dipertahankan di luar workspace, tidak menjadi bukti penerimaan produk paket instalasi.

Peninjauan ulang juga menemukan workflow penerimaan Whisper/SenseVoice nyata tidak memblokir Desktop Build. Keduanya sudah dipakai ulang ke dependensi build desktop, dan Release Acceptance dituntut memverifikasi job terkait di build tag yang sama; tidak menggantikan dengan lampu hijau lama PR lain.

Lampu merah pertama regresi baru Windows lihat [failed job](https://github.com/zhouxiaoka/autoclip/actions/runs/36965127130/job/110707097871). Lampu hijau lokal tidak dapat menimpa lampu merah platform; setelah diperbaiki harus menunggu CI Windows SHA baru lulus; tidak melompati, tidak dianggap deru lingkungan.

Commit `ca27a556edde08ef304d99ca2cf8f671ce772acb` sudah menyelesaikan pemeriksaan lokal penuh backend 1132 passed / 2 allowed skips, frontend 206 passed, dan semua pemeriksaan PR, termasuk transkripsi SenseVoice nyata tiga platform dan Whisper Windows. Tujuh regresi baru dari review lanjutan gagal di commit tersebut, mencakup file sementara ready read-only, ringkasan kegagalan kehilangan kode, kegagalan penyaringan tidak mengakhiri generation, kegagalan dispatch sesuai kebutuhan tidak dapat di-retry. Build kandidat manual sebelumnya dibatalkan karena itu; perbaikan baru harus diperiksa penuh dan dibangun ulang dengan SHA baru.

Dasbor produksi 02/03/04 sudah memperbaiki penghitungan kurang otomatis, mempertahankan ukuran independen perangkat/flow/artifact dan keterbatasan kode error historis yang hilang. Hanya kontrak kueri tanpa data pengguna yang di-commit; rincian produksi dan screenshot tidak masuk repositori publik.

Regresi tambahan kegagalan dispatch render dan analisis visual semuanya gagal pada implementasi lama; setelah diperbaiki, 22 regresi produksi sesuai kebutuhan, 145 regresi bersebelahan SenseVoice/Studio, dan kontrak privasi produksi otomatis frontend lulus; mengikuti pemeriksaan penuh/CI commit baru selanjutnya sebagai bukti sumber final.

Pemeriksaan lokal penuh commit `e6669eedd16ae637436739fd9330b68c00c5c4bd` adalah backend 1143 passed / 2 allowed skips, frontend 207 passed, semua pemeriksaan PR lulus. Penerimaan browser selanjutnya menemukan kesalahan penanda tersimpan konfigurasi rusak di atas; Desktop Build manual commit tersebut dibatalkan; perbaikan final harus menjalankan ulang pemeriksaan penuh dan build dua platform.

Pengguna sudah mengotorisasi putaran ini memakai konfigurasi layanan existing untuk penerimaan model nyata, batas total biaya 20 yuan. Model, materi, dan biaya aktual dibuktikan terpisah; hasil sukses fixture protokol mesin lokal tidak dihitung sebagai penerimaan model nyata atau paket instalasi final.

## yang Harus Dilengkapi Sebelum Rilis

| Item | Status Saat Ini |
|---|---|
| Commit hotfix final, penyatuan versi, dan CHANGELOG | 1.5.1 kandidat sudah disiapkan dari v1.5.0; SHA penuh lihat commit/CI aktual |
| CI penuh tag target, paket instalasi final dua platform, dan tanda tangan | Menunggu dijalankan |
| Instalasi bersih Windows/upgrade konfigurasi lama/produksi video lengkap/simpan | Menunggu penerimaan paket instalasi aktual |
| Matriks produk paket instalasi macOS bersesuaian | Menunggu penerimaan paket instalasi aktual |
| Komponen Whisper hilang dan kondisi "terinstal tetapi tidak dapat dipakai" | Belum diperlakukan setara; yang terakhir tetap butuh bukti versi/model/log |
| Pemulihan kegagalan/limitasi laju/timeout penyedia visual | Menunggu penerimaan paket instalasi dan layanan nyata |
| Izin file status SenseVoice dan kegagalan instalasi dependensi | File sementara read-only/status rusak yang dapat direproduksi sudah diperbaiki; kegagalan dependensi instalasi nyata tetap butuh penerimaan paket instalasi dan log, tidak boleh digolongkan ke akar penyebab yang sama |
| Pengecualian muat/deteksi detektor OpenCV | Gangguan konkuren yang dapat direproduksi dengan model nyata sudah diperbaiki; penyebab deru tersanitasi masih tidak diketahui, tetap butuh penerimaan runtime bawaan dan penurunan tingkat |
| Penerimaan data aktual success/failure/error_code produksi video otomatis validation | Menunggu verifikasi build baru; kode error historis tidak dapat diisi ulang |
| Observasi minimal 4 jam, peninjauan ulang, dan Acceptance run dengan sampel dua platform | Menunggu dijalankan |

Lebih dahulu tegaskan, perbaiki, atau tetapkan secara eksplisit bahwa degradasi yang dapat diterima untuk blocker yang memengaruhi alur inti, baru putuskan kandidat mencapai standar atau tidak. Tanpa bukti ini, pertahankan NO-GO; otorisasi model berbayar, lingkungan Windows, dan rilis ke luar ditangani terpisah sesuai kebutuhan aktual.
