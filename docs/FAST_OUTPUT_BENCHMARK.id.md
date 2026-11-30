# Set Tes Regresi Produksi Cepat

Setiap optimasi klip, packaging, rendering, atau biaya, gunakan set materi nyata yang sama untuk perbandingan: `benchmarks/fast_output/cases.json` (dipilih oleh penanggung jawab 2026-10-01; id tidak diubah, materi baru ditambahkan ke belakang).

## Cara Menjalankan

1. Jalankan backend dengan direktori data tes (jangan gunakan direktori data nyata Anda), setel model dan identifikasi suara sesuai konfigurasi yang diuji:

   ```bash
   AUTOCLIP_APP_DIR=<dir> AUTOCLIP_DATA_DIR=<dir> DATABASE_URL=sqlite:///<dir>/autoclip.db \
     nice -n 15 python -m backend.main --port 18765
   ```

2. Jalankan set tes (impor per item, tunggu rendering selesai; YouTube menggunakan status login Chrome untuk unduh):

   ```bash
   python scripts/fast_output_benchmark.py --data-dir <dir>                       # Semua
   python scripts/fast_output_benchmark.py --data-dir <dir> --cases kojima-wired  # Item spesifik
   python scripts/fast_output_benchmark.py --data-dir <dir> --baseline benchmarks/fast_output/reports/<terakhir>.json
   ```

3. Hasil ditulis di `benchmarks/fast_output/reports/<waktu>.json` dan `.md`; dengan `--baseline` tabel menampilkan selisih dengan hasil terakhir.

## Isi Laporan

| Field | Sumber |
|---|---|
| Waktu tiap tahap (unduh, identifikasi suara, pilih klip, titik potong, framing, packaging, copywriting, rendering) | Catatan timing di `metadata/llm_usage.jsonl` proyek |
| Jumlah panggilan model, tokens, perkiraan biaya (harga qwen-plus) | Catatan penggunaan file yang sama |
| Jumlah klip → jumlah video otomatis, jumlah cadangan, jumlah gagal, durasi klip | Status Studio |
| Resolusi sumber, sumber subtitle (subtitle penulis / identifikasi suara), apakah ada subtitle burn-in dan bahasanya, jumlah degradasi packaging | Status Studio |
| Beberapa judul pertama dan judul publikasi | Untuk sampling manual |

## Daftar Periksa Manual (Sampling 2 klip per item)

- Mulai dari kalimat pertama pertanyaan atau pandangan, berakhir setelah jawaban selesai ada pause, tidak memasukkan pertanyaan berikutnya.
- Saat sumber memiliki subtitle burn-in, tidak menambah subtitle bahasa yang sama secara berulang; audiens bahasa asing memiliki subtitle bahasa yang sesuai; subtitle sinkron dengan suara.
- Potret menghadap pembicara, bergeser mengikuti pembicara baru; segmen demonstrasi layar (seperti OpenAI DevDay) mempertahankan gambar lengkap.
- Gambar jelas (sumber ≥ 720p); wajah cover tidak tertutup judul, identitas adalah tamu; copywriting sesuai gaya dan panjang platform.
- Animasi kredit akhir lengkap, suara tidak tiba-tiba.

## Karakteristik Materi (Mengapa Memilih Mereka)

Lihat `traits` dan `watch` di setiap baris `cases.json`: wawancara panjang, materi pendek, percobaan dua orang, pidato tema dan demonstrasi layar, materi Mandarin tanpa subtitle, subtitle burn-in (Mandarin / bahasa asing dengan Inggris), hanya subtitle otomatis, sumber yang sebelumnya hanya sampai 360p.
