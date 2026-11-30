# Pembongkaran Antarmuka dan Interaksi AutoClip Saat Ini

Tanggal pencocokan: 2026-09-21. Cabang kerja: `codex/visual-game-ads`.

Penjelasan pembersihan lanjutan: file historis yang tidak tersambung sudah dihapus di cabang ini; file ini mempertahankan snapshot antarmuka sebelum pengubahan. Item pemeriksaan konfigurasi API sudah dikoreksi berdasarkan hasil parsing TypeScript aktual, tidak boleh hanya mengasumsikan perilaku dari file `.tsx` bernama sama.

## 0. Baseline dan Cakupan Bukti

Putaran ini memakai baseline kode produk cabang fitur `aaf863bb` sebagai acuan, cabang saat ini `62a5301b` hanya menambah perencanaan fitur dan proyek sample ini, tidak mengubah frontend produk. Juga dibandingkan increment antarmuka belum terkirim dari workspace awal: notifikasi pembaruan global, pemeriksaan versi di pengaturan, dan saklar laporan crash; ini termasuk fitur lain, belum dipindahkan ke cabang ini, dan tidak mengubah alur inti di bawah.

Cara pencocokan: penelusuran statis rute, referensi komponen, penanganan event, dan pemanggilan API; memulai komponen frontend asli, memakai API contoh hanya-baca untuk mencocokkan di browser beranda, halaman proyek selesai, pratinjau koleksi, publikasi/ekspor, dan halaman pengaturan. Proyek contoh dan dua potongannya bukan proyek nyata pengguna, tidak punya pemutaran media atau hasil AI nyata. Tidak menjalankan impor, pemanggilan model berbayar, ekspor, unggahan, penghapusan, atau simpan pengaturan. Karena itu di bawah dibedakan antara struktur halaman yang sudah diamati, operasi yang didukung kode, dan verifikasi end-to-end yang masih harus dilakukan.

File ini menggambarkan kondisi saat ini dan mengusulkan item diskusi, tidak menyetujui desain navigasi atau editor baru.

## 1. Objek Dasar Produk Saat Ini

| Objek | Isi yang Ditanggung Saat Ini | Mentalitas Pengguna |
| --- | --- | --- |
| Proyek | Satu impor tautan atau video lokal, klasifikasi, status pemrosesan, hasil produksi | Satu video yang saya proses |
| Potongan | Rentang waktu video asal, judul, skor rekomendasi, alasan rekomendasi, video yang dihasilkan | Fragmen yang dapat dipakai yang ditemukan AI untuk saya |
| Koleksi | Daftar ID potongan berurutan, judul, deskripsi, sumber rekomendasi AI atau manual | Merangkai beberapa fragmen |
| Tugas ekspor | Terapkan preset platform ke satu potongan, bakar subtitle, kartu judul pembuka | Simpan salinan video yang cocok untuk diunggah |

Saat ini tidak ada objek "kreatif iklan", "versi video jadi", "versi bahasa", atau "paket materi merek" yang dapat dioperasikan pengguna. Mengubah judul potongan tidak otomatis menjadi editing teks iklan lengkap.

## 2. Peta Halaman dan Floating Layer

Rute aktual hanya tiga, lihat [App.tsx](../frontend/src/App.tsx):

```mermaid
flowchart TD
    H[Beranda: impor dan daftar proyek] --> I[Impor tautan / impor file]
    I --> P[Unduhan dan pemrosesan proyek]
    P --> D[Detail proyek: koleksi dan potongan]
    D --> C[Jendela pemutaran satu potongan]
    C --> DL[Unduh potongan existing]
    C --> E[Jendela publikasi ekspor]
    D --> E
    E --> R[Rasio platform / subtitle asal / kartu judul → ekspor unduh]
    D --> N[Jendela buat koleksi baru]
    D --> L[Jendela pratinjau dan urutan koleksi]
    N --> L
    L --> O[Hasilkan dan unduh koleksi lengkap]
    H --> S[Pengaturan]
    D --> S
    S --> M[Model / transkripsi / aplikasi / umpan balik]
```

Sebagian besar operasi adalah membuka jendela di atas detail proyek; saat ini bukan struktur editor dengan halaman produksi independen, halaman timeline, atau halaman pustaka materi.

## 3. Pembongkaran per Antarmuka

### A. Bilah Global

- Entri merek AutoClip di kiri kembali ke beranda; di kanan ganti tema, pengaturan.
- Tidak ada navigasi global untuk pustaka materi, pustaka kreatif, pusat ekspor, atau pusat tugas.
- Halaman dalam menyediakan sendiri entri kembali. Spesifikasi desain memakai abu hangat, biru terkendali, kartu, dan margin besar.
- Referensi: [Header.tsx](../frontend/src/components/Header.tsx), [DESIGN.md](../DESIGN.md).

### B. Beranda: Impor di Atas, Proyek Saya di Bawah

- Default "Impor Tautan", mendukung Bilibili dan YouTube; beralih ke "Impor File" memakai area seret.
- Bawahnya mengatur kartu proyek per waktu pembuatan terbalik, mendukung saringan semua/selesai/berjalan/gagal.
- Kartu proyek menampilkan sampul, klasifikasi, waktu, status, jumlah potongan dan koleksi; menyediakan unduh, hapus, saat gagal ulangi dan umpan balik.
- Pencocokan browser: klik ikon pemutaran di sampul masuk ke proyek; klik judul menampilkan petunjuk, tidak masuk ke detail.
- Di sini sekaligus menanggung entri pembuatan, manajemen proyek, dan monitoring pemrosesan, tidak ada pemilihan tujuan kreatif terpisah.
- Referensi: [HomePage.tsx](../frontend/src/pages/HomePage.tsx), [ProjectCard.tsx](../frontend/src/components/ProjectCard.tsx).

### C. Area Impor: Dua Jalur per Sumber

| Jalur | Operasi dan Kondisi Pengguna | Yang Terjadi Selanjutnya |
| --- | --- | --- |
| Impor tautan | Tempel URL; input kehilangan fokus memicu parsing; setelah parsing sukses muncul nama proyek, sumber Cookie browser opsional, klasifikasi | Klik mulai impor, buat proyek dan unduh di latar belakang; setelah berhasil dibuat, reset area input, dapat terus menambah |
| Impor file | Pilih satu video, SRT opsional; isi nama proyek, klasifikasi | Klik "Mulai Impor dan Proses"; saat tidak menyediakan SRT, diberi tahu otomatis pengenalan suara |
| Konfigurasi API | Kode impor asli memanggil fungsi bantu pemeriksaan bernama sama, tetapi parsing ke implementasi `.ts` langsung mengembalikan true | Tidak dapat dianggap sudah memvalidasi konfigurasi model; pemeriksaan `.tsx` yang tidak berlaku tidak termasuk entri aktual |

Kotak input file memang mengizinkan pemilihan multi-file, tetapi struktur data hanya punya satu slot `video` dan satu slot `srt`, tidak sama dengan kolam materi video massal. Klasifikasi saat ini condong ke pengetahuan, bisnis, opini, pidato, dan sebagainya; itu adalah kategori konten, bukan tujuan tugas "ekstraksi highlight / produksi iklan".

Referensi: [BilibiliDownload.tsx](../frontend/src/components/BilibiliDownload.tsx), [FileUpload.tsx](../frontend/src/components/FileUpload.tsx).

### D. Status Pemrosesan: Dibagi Kartu Proyek dan Detail

- Kartu beranda menampilkan status dan progres impor, unduh, proses, gagal; saat gagal dapat diulang.
- Halaman detail bercabang sesuai status: selesai menampilkan hasil; gagal menampilkan error dan ulangi; belum selesai menampilkan area tugas dan "masih diproses".
- Tidak ada workspace proyek yang terus dapat diedit; penantian dan hasil adalah status halaman yang berbeda.
- "Hentikan Monitoring" jalur respons tautan lama hanya menghentikan monitoring klien, tidak boleh dipahami sebagai membatalkan tugas latar belakang.
- Progres unggahan file lokal ditingkatkan frontend secara terjadwal sampai 85%, kembali ke 100% setelah permintaan selesai, bukan progres unggahan aktual tingkat byte.
- Putaran ini tidak memulai tugas pemrosesan nyata; urutan tahap pemrosesan, pembaruan otomatis setelah selesai, dan pemulihan retry perlu diuji terpisah.

### E. Detail Proyek: Koleksi di Atas, Potongan di Bawah

- Kepala halaman: nama proyek, jumlah potongan/koleksi, durasi total potongan, waktu pembuatan.
- Layar pertama lebih dahulu menampilkan kartu koleksi berjajar dan "Buat Koleksi Baru".
- Bawahnya adalah grid potongan, mendukung urutan per skor rekomendasi atau waktu sumber.
- Kartu potongan: thumbnail, skor rekomendasi, rentang waktu sumber, judul dapat diedit, alasan rekomendasi, durasi, putar/unduh/ekspor.
- Tidak ada pemutar video asal lengkap dan timeline kandidat seluruh video; entri saat ini juga tidak punya titik masuk/keluar fragmen yang dapat diseret, penggantian lensa, layer teks, atau editing narasi.
- Halaman mengandalkan kartu hasil untuk mengekspresikan produk, belum memisahkan "materi cadangan" dan "kreatif yang sudah selesai".
- Referensi: [ProjectDetailPage.tsx](../frontend/src/pages/ProjectDetailPage.tsx), [ClipCard.tsx](../frontend/src/components/ClipCard.tsx).

### F. Satu Potongan: Putar, Edit Judul, Unduh, Publikasi Ekspor

- Jendela pemutaran menampilkan video, judul, rentang waktu, durasi, dan skor rekomendasi; dapat masuk ke jendela edit judul.
- Edit judul mendukung ubah manual, hasilkan dengan AI baru simpan; tidak mendukung mengubah langsung gaya subtitle di video di sini.
- "Unduh" mengambil potongan yang sudah dihasilkan saat ini.
- "Publikasi Ekspor" membuka jendela konfigurasi independen, saat ini hanya menyediakan: platform (Douyin, Xiaohongshu, Shorts, Bilibili, original), saklar bakar subtitle asal, saklar kartu judul pembuka sekitar empat detik.
- Setelah dikirim, polling progres di jendela, setelah sukses unduh video jadi; selama render, batal/tutup dibatasi. Tidak ada pratinjau hasil video jadi real-time, pengaturan bahasa, konfigurasi suara, atau daftar versi ekspor.
- "Publikasi" di nama ekspor tidak sama dengan memublikasikan ke platform, aksi aktual adalah ekspor video jadi lokal.
- Referensi: [ClipCard.tsx](../frontend/src/components/ClipCard.tsx), [EditableTitle.tsx](../frontend/src/components/EditableTitle.tsx), [publish_export.py](../backend/services/publish_export.py).

### G. Koleksi: Orkestrasi Ringan Existing yang Dapat Dipakai Ulang

- Jendela buat koleksi baru: judul, deskripsi opsional, pilih potongan existing, pilih semua/kosongkan.
- Jendela pratinjau: kiri pemutar fragmen saat ini dengan pindah depan/belakang, kanan daftar putar.
- Operasi yang sudah tersambung: seret untuk mengurutkan, tambah/hapus potongan, ubah judul potongan, hapus koleksi, hasilkan dan unduh video lengkap.
- Judul koleksi dapat diedit langsung di kartu eksternal.
- Pratinjau memakai pemutaran fragmen satu per satu; bukan pratinjau timeline terpadu atas video jadi yang sudah dikemas.
- "Publikasikan" "Publikasikan ke Bilibili" terlihat, tetapi tombol saat ini hanya memberi tahu sedang dikembangkan. Tidak boleh menganggap komponen unggah yang ada sebagai kemampuan publikasi jalur utama yang dapat dipakai.
- Ekspor lengkap koleksi dan publikasi ekspor satu potongan adalah dua jalur, saat ini tidak punya panel konfigurasi bahasa/tata letak/suara yang dipakai bersama.
- Referensi: [CollectionCard.tsx](../frontend/src/components/CollectionCard.tsx), [CollectionPreviewModal.tsx](../frontend/src/components/CollectionPreviewModal.tsx), [CreateCollectionModal.tsx](../frontend/src/components/CreateCollectionModal.tsx).

### H. Pengaturan: Konfigurasi Alat Global

| Grup | Isi Saat Ini |
| --- | --- |
| Model | Provider, API Key, model, alamat antarmuka beberapa provider, tes koneksi; pemotongan teks, skor minimum, jumlah potongan koleksi |
| Transkripsi | Instalasi runtime Whisper, unduh/hapus model dan status; bukan panel bahasa subtitle video jadi |
| Aplikasi | Tema, mulai saat desktop menyala, statistik anonim; akun Bilibili menampilkan segera hadir |
| Umpan balik | Umpan balik dalam aplikasi, formulir eksternal, entri Issue dan masalah yang sudah diketahui |

Increment belum terkirim workspace awal juga punya pemeriksaan versi, jendela pembaruan, laporan crash; jangan menganggapnya sudah termasuk di cabang ini. Pengaturan model dan preferensi kreatif saat ini juga belum diatur per "default pengguna → proyek → satu kreatif".

Referensi: [SettingsPage.tsx](../frontend/src/pages/SettingsPage.tsx), [SpeechRecognitionConfig.tsx](../frontend/src/components/SpeechRecognitionConfig.tsx).

## 4. File yang Ada tetapi Tidak Bisa Dihitung Kemampuan Alur Utama

Melalui pencocokan rute dan referensi, `ProcessingPage`, `UploadStatusPage`, `DebugPage`, `SimpleProgressDemo` tidak tersambung ke rute App saat ini; `FirstRunWizard`, `ClipDetailModal`, `PipelineControl`, `TaskProgressModal` tidak tersambung di antarmuka utama saat ini. Tidak boleh karena nama file saja menyimpulkan pengguna sudah punya wizard pertama, editor subtitle, atau kontrol tugas lengkap.

Sama halnya, ada komponen atau API `BilibiliManager`/`UploadModal` tidak berarti antarmuka utama membuka publikasi. Harus berpegang pada entri nyata dan penanganan event.

## 5. Titik Putus Interaksi yang Dikonfirmasi dan Item Verifikasi

| Kondisi Saat Ini/Masalah | Dampak ke Pengguna | Tingkat Bukti |
| --- | --- | --- |
| Unduh, publikasi ekspor, ekspor koleksi punya tiga semantik berbeda | Tidak mudah menilai mana yang mendapat video jadi final | Browser + kode event |
| Koleksi ditampilkan sebelum potongan | Pengguna lebih dahulu melihat hasil yang sudah dirangkai, baru lihat fragmen cadangan | Observasi browser; apakah disesuaikan belum ditentukan |
| Impor langsung masuk pemrosesan otomatis, kekurangan ringkasan tujuan | Tidak dapat lebih dahulu menyatakan audiens, durasi, bahasa, apa yang ingin ditonjolkan | Kode impor dan halaman |
| Saklar subtitle hanya membakar subtitle sumber | Tidak dapat mengatur terjemahan, dwibahasa, teks iklan, atau narasi | Browser + permintaan ekspor |
| Pratinjau dan kemasan ekspor terpisah | Setelah mengubah rasio layar/subtitle/judul, sebelum ekspor tidak melihat hasil final | Browser + kode komponen |
| Perubahan tersebar di banyak jendela | Tidak ada area kerja video jadi yang terus menyimpan | Rute + browser |
| Tombol publikasi sedang dikembangkan | Sekilas tampak dapat dipublikasikan, aktual hanya mendapat petunjuk | Kode event; tidak memulai unggah |
| Nilai saringan gagal beranda adalah `error`, detail proyek menerima `failed` dan `error` | Proyek `failed` mungkin terlewat saringan "pemrosesan gagal" | Konfirmasi kode statis, reproduksi proyek nyata belum diuji |
| Jalur utama tidak menyediakan penyesuaian manual batas potongan | Saat batas highlight tidak tepat, tidak ada entri koreksi langsung | Pemeriksaan komponen terjangkau |
| Progres aktual, pembatalan, dan perilaku pemulihan tahap pemrosesan | Tidak pantas berjanji langsung pusat tugas yang andal | Menunggu verifikasi tugas nyata khusus |

## 6. Urutan Diskusi Desain Berdasarkan Kondisi Saat Ini

1. **Lebih dahulu definisikan apa yang akhirnya dikelola pengguna.** Pertahankan proyek sebagai wadah kerja; diskusikan apakah potongan secara jelas diposisikan sebagai materi, serta apakah menambah objek video jadi/kreatif independen. Jangan lebih dahulu langsung mengganti nama koleksi menjadi iklan.
2. **Baru definisikan aksi pertama.** Impor lalu otomatis memotong langsung, atau lebih dahulu pilih tujuan highlight/potongan konten/produksi iklan; apakah mengizinkan lebih dahulu melihat hasil rekomendasi baru mengubah tujuan.
3. **Baru definisikan halaman proyek.** Terus menganggapnya sebagai pajangan hasil, atau membiarkannya menanggung pemilihan materi, versi kreatif, dan status tugas. Kartu dan visual sederhana existing dapat dipertahankan.
4. **Baru definisikan loop editing minimum.** Prioritas menyambung pemilihan lensa, mengubah teks bahasa, pratinjau, dan ekspor; tambah/hapus/urutan koleksi existing dapat dipakai ulang, jangan buru-buru memenuhi fitur timeline profesional.
5. **Terakhir satukan ekspor.** Jelaskan perbedaan unduhan fragmen mentah dan output video jadi, dan biarkan satu potongan, koleksi, iklan baru memakai pengaturan output dan catatan versi yang konsisten.

Putaran ini hanya merapikan antarmuka, tidak mengubah interaksi produk. Di atas adalah kerangka diskusi putaran berikutnya, bukan skema rombakan yang sudah dikonfirmasi.
