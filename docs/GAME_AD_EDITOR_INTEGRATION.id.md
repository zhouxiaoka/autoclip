# Integrasi Editing Kreatif Gim, Pengaturan Bahasa, dan Render

Diperbarui: 2026-09-21. Status: desain produk dan integrasi, editor dalam aplikasi belum diimplementasi. Berbasis kode AutoClip lokal, dokumentasi HyperFrames 0.8.58, dan tiga sample render nyata.

## Keputusan Produk yang Sudah Ditegaskan

Pengguna menyelesaikan produksi, editing, pratinjau, perbandingan varian, dan ekspor di dalam AutoClip. HyperFrames Studio bukan langkah wajib; alur default tidak membuka halaman web eksternal. Studio adalah alat editing lanjutan opsional.

Pengaturan bahasa independen dari bahasa antarmuka AutoClip. Minimal membedakan teks iklan, subtitle dialog, dan pengisian suara; saat perekaman layar murni gim tidak punya dialog, tetap dapat menghasilkan teks iklan, tidak membuat subtitle dialog.

Tiga sample putaran pertama sudah dikeluarkan lewat CLI; pratinjau Studio dijalankan terpisah. Secara teknis render tetap membutuhkan Node, Chromium, dan FFmpeg; menyembunyikan antarmuka interaksi tidak sama dengan menghilangkan dependensi runtime ini. Versi desktop dikelola aplikasi dengan proses kerja lokal versi tetap; deployment Web dijalankan worker sisi server. Versi pertama lebih dahulu menyambungkan CLI, tidak menjadikan SDK atau iframe editing dua arah yang belum tervalidasi sebagai dependensi.

## Alur Pengguna AutoClip

1. Di halaman proyek klik "Buat Iklan", memilih materi gim yang sama, jalur, rasio, durasi, dan bahasa output. Bahasa mendukung pilihan banyak untuk menghasilkan versi terlokalisasi.
2. Menampilkan kartu kreatif yang dihasilkan; masing-masing menyediakan sampul, teks pembuka, daya tarik gameplay, durasi, fragmen sumber, dan pratinjau. Memilih satu arah untuk masuk editing.
3. Halaman editing: kiri adalah materi dan fragmen kandidat; tengah adalah pemutar video jadi dan timeline yang disederhanakan; kanan adalah konfigurasi teks, subtitle, rasio, dan suara fragmen saat ini.
4. Mengklik teks layar atau field kanan untuk modifikasi langsung; dapat memasukkan perintah seperti "ubah pembuka ke bahasa Inggris, pertahankan audio asli", "buang petunjuk bawah", "pendekkan segmen ini dua detik". Perintah diubah menjadi operasi editing yang dapat divalidasi, menampilkan cakupan perubahan, mendukung undo; default mempertahankan lensa dan suara yang tidak terlibat.
5. Mengklik "Hasilkan Varian", memilih jumlah pembuka dan versi bahasa; membandingkan dan mencentang di halaman yang sama. Tiap versi bahasa dapat dimodifikasi terpisah, tidak menimpa versi asal.
6. Sebelum ekspor menampilkan kombinasi dan jumlah aktual bahasa × kreatif × rasio; setelah konfirmasi, render latar, halaman menampilkan progres, batalkan, retry kegagalan, dan unduhan.

MVP tidak meniru ulang lengkap perangkat lunak editing profesional: lebih dahulu mendukung ganti fragmen, penyetelan titik masuk/keluar, penyesuaian urutan, ubah teks, ubah bahasa, pilih gaya, saklar suara, dan ekspor massal. Editing track bebas yang kompleks diiterasi kemudian.

## Item Konfigurasi dan Semantik

| Konfigurasi | Perilaku Versi Pertama |
| --- | --- |
| Bahasa teks iklan | Pembuka, petunjuk gameplay, CTA dihasilkan per wilayah target; mendukung modifikasi manual dan penguncian istilah. Nama resmi gim dapat dipertahankan secara independen. |
| Subtitle dialog | Matikan / bahasa asal / terjemahan / dwibahasa; bahasa sumber dapat dikenali otomatis atau ditentukan. Tanpa dialog ditampilkan "tanpa dialog", mengizinkan impor SRT. |
| Pengisian suara | Default mati; ke depan opsional bahasa, suara, dan kecepatan bicara; setelah dihasilkan periksa ulang durasi dan sinkronisasi subtitle. Tidak boleh menganggap hanya mengubah teks sebagai lokalisasi pengisian suara selesai. |
| Gaya subtitle | Font, ukuran, warna, garis luar, latar, posisi, jumlah baris maksimum, penekanan kata kunci; dapat menyimpan preset proyek. |
| Layer teks | Pembuka, petunjuk, CTA masing-masing punya saklar; saklar subtitle dialog tidak memengaruhi layer ini. |
| Ekspor | Subtitle terbakar / file subtitle terpisah / keduanya; tanpa dialog tidak mengeluarkan file subtitle kosong. |

Prioritas: cakupan versi kreatif > pengaturan proyek > default pengguna. Proyek menyimpan snapshot konfigurasi; pengguna mengubah nilai default kemudian, tidak boleh mengubah video jadi yang sudah disimpan.

Versi pertama lebih dahulu menyelesaikan penerimaan font dan render nyata bahasa Mandarin Sederhana dan Inggris, baru diperluas ke bahasa lain. Opsi bahasa dibuka sesuai kemampuan yang sudah tervalidasi, menghindari hanya mencantumkan bahasa tetapi muncul huruf hilang, baris patah salah, atau pengisian suara tidak didukung.

Terjemahan mengubah panjang teks. Tiap versi target merapikan ulang baris, tata letak, dan memeriksa area aman; saat meluap, prioritas menulis ulang teks pendek, baru menyesuaikan dalam rentang ukuran huruf yang dibatasi. Tidak boleh mengecilkan teks tanpa batas. Tombol platform bawah dan HUD gim ikut berpartisipasi penghindaran.

## Desain Data dan Tugas

Sumber kebenaran bisnis adalah `CreativeSpec` terstruktur AutoClip, bukan HTML yang dihasilkan. Satu kreatif memuat fragmen sumber dan pemetaan waktu, layer teks, subtitle dialog, suara, komposisi, versi bahasa, dan versi template. Proyek HyperFrames adalah output yang dapat dihasilkan ulang.

Konfigurasi ilustratif (kontrak desain, bukan API yang sudah diimplementasi saat ini):

```json
{
  "schema_version": 1,
  "target_locales": ["zh-CN", "en-US"],
  "copy": {
    "localization": "adapt",
    "enabled_roles": ["hook", "support", "cta"],
    "locked_terms": ["Subway Princess Runner"]
  },
  "captions": {
    "mode": "off",
    "source_locale": "auto",
    "output": "burn_in",
    "style_preset_id": "game-safe-v1",
    "max_lines": 2
  },
  "voiceover": {"enabled": false},
  "audio": {"keep_source": true},
  "canvas": {"width": 1080, "height": 1920, "fps": 30}
}
```

`target_locales` dikembangkan menjadi versi masing-masing saat perencanaan massal; tiap versi memegang teks dan bahasa subtitle sendiri. Subtitle bahasa asal, terjemahan, dan dwibahasa punya mode yang jelas dalam konfigurasi; dwibahasa perlu mempertahankan teks dua bahasa dan dasar waktu bersama.

Memodifikasi bahasa atau teks memakai ulang event dan lensa yang sudah dianalisis, tidak menjalankan ulang pemahaman video sepanjang bagian. Hanya tugas lokalisasi, tata letak, pengisian suara, pemeriksaan, dan render terkait yang tidak berlaku. Tugas membentuk kunci cache dari versi kreatif, hash materi, konfigurasi, dan versi font/template/model/renderer, mencegah mengunduh video jadi lama setelah modifikasi.

Rantai eksekusi backend: simpan versi → validasi skema editing → hasilkan template terkendali dan aset lokal → HyperFrames check → CLI render → periksa MP4 → kembalikan pratinjau dan alamat unduhan. Catatan tugas harus persisten, mendukung batalkan dan retry kegagalan; tidak boleh menyalin langsung tabel tugas ekspor existing yang hanya disimpan di memori.

Tidak membuat JavaScript model bebas menjadi input eksekusi default: model prioritas menghasilkan operasi editing terstruktur, template dikendalikan aplikasi, proses render berjalan terisolasi, hanya mengakses aset tugas tersebut. Teks pengguna diikat sebagai teks, tidak boleh dirangkai menjadi eksekusi shell atau skrip.

## Pratinjau dan Batas Studio

Versi pertama menghasilkan pratinjau MP4 resolusi rendah dengan rantai render yang sama, langsung diletakkan di pemutar AutoClip; rasio, waktu, dan tata letak teks dijaga selaras dengan ekspor. Saat editing belum menghasilkan pratinjau baru, tandai jelas "pratinjau menunggu diperbarui"; jangan menganggap screenshot draf sebagai video jadi final.

Kemudian dapat mengintegrasikan pemutar HTML terbatas di dalam aplikasi untuk mempercepat pratinjau teks dan tata letak; perlu lebih dahulu memverifikasi seek, pemuatan media, font, dan kesesuaian dengan render final. Ini berbeda dari menyematkan Studio lengkap; tidak mengasumsikan antarmuka sinkronisasi dua arah yang sudah jadi.

"Editing Lanjutan: Buka di Studio" dapat menjadi entri opsional. Versi awal menganggap produknya sebagai cabang ekspor independen; tanpa penulisan balik HTML → CreativeSpec yang diimplementasi dan diverifikasi, tidak menjanjikan dapat kembali ke AutoClip tanpa kehilangan. Pengguna biasa tidak perlu menyentuh file proyek, CLI, atau pilihan renderer.

## Titik Integrasi dan Penerimaan Kode Existing

- `frontend/src/pages/ProjectDetailPage.tsx`: halaman potongan/kumpulan existing menambah area kreatif iklan dan entri produksi.
- `frontend/src/components/ClipCard.tsx`: rilis ekspor existing hanya punya opsi rasio, subtitle asal, dan kartu judul; pertahankan ekspor sederhana, produksi iklan masuk halaman editing independen.
- `frontend/src/services/api.ts`: perluas pemanggilan versi kreatif dan tugas render, memakai ulang cara tampilan progres existing.
- `backend/services/publish_export.py`: `subtitles: bool` existing tidak dapat mengekspresikan bahasa, dwibahasa, dan gaya; ekspor dasar mempertahankan kompatibilitas, skema terstruktur baru dijalankan lewat adapter renderer independen.
- `backend/api/v1/subtitle_editor.py`: antarmuka hapus fragmen yang digerakkan subtitle existing tidak dapat langsung menjadi antarmuka editing teks iklan.

Penerimaan versi pertama: setelah Studio dimatikan, alur penuh tetap dapat diselesaikan di AutoClip; versi Mandarin dan Inggris disimpan, diedit, dan diekspor masing-masing; menutup subtitle dialog tidak memengaruhi CTA; materi tanpa dialog dapat menghasilkan video jadi; bahasa Inggris panjang tidak meluap; modifikasi teks tidak mengulang pemahaman materi; pratinjau kedaluwarsa terlihat; tugas gagal dapat di-retry dan tidak menimpa versi sukses. Tiga sample existing hanya membuktikan rantai produksi berjalan; interaksi produk di atas masih menunggu diimplementasi.

Referensi: [Proyek Resmi HyperFrames](https://github.com/heygen-com/hyperframes); [Catatan Sample Pertama dan Pemanggilan Aktual](../artifacts/game-ads/run-20260921/README.md).
