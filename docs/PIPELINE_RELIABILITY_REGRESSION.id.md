# Regresi keandalan permintaan dan transkripsi

Diagnosis v1.5.8 menemukan error penyedia permanen di-retry sebagai output model cacat, lalu dirutekan ke pipeline analisis legacy. Ditemukan pula file subtitle kosong melewati kesiapan ASR dan dipakai ulang saat retry; error runtime dan berhenti dapat menjadi hasil `transcription_empty` yang salah.

## Batas Permintaan

- Hanya output model tidak valid yang boleh masuk perbaikan format / analisis legacy. Error HTTP, transmisi, dan runtime yang tidak diketahui mempertahankan pengecualian dan atribusi permintaan aslinya. Kegagalan kuota, kunci, dan endpoint berhenti setelah satu pemanggilan.
- Jendela klip memiliki maksimal dua callback permintaan, dipakai bersama perbaikan format dan transmisi. Kegagalan sementara mempertahankan backoff terbatas; retry transmisi yang habis tidak pernah memulai analisis legacy. Batas level SDK existing dan anggaran waktu tugas pembungkus tetap berlaku, sehingga jumlah callback bukan pernyataan tentang jumlah tepat paket HTTP yang dikirim setiap SDK.
- Kegagalan jendela terminal pertama menghentikan jendela dalam antrean dan membangunkan penantian retry saudara. Permintaan penyedia yang sudah berjalan dibersihkan; ini tidak mengklaim pembatalan jarak jauh atau pembatalan biaya yang sudah timbul.
- Pembatalan, penghapusan, shutdown, dan anggaran yang habis bertahan melewati batas error aman. Persistensi tugas mempertahankan status, status HTTP, dan tipe upstream; Studio tetap memiliki hasil generation pembungkus.

## Batas Transkripsi

- Kesiapan, perencanaan lokal, lanjut, dan adapter memerlukan cue SRT terparse non-kosong dengan rentang waktu positif. Sekadar file, header, atau teks tidak valid bukan transkrip yang dapat dipakai. Teks bicara numerik tetap valid.
- Tahap impor HTTP mengatur byte subtitle yang benar-benar diunggah untuk pra-penerbangan, bukan penanda kehadiran kosong. Subtitle terlampir yang valid melewati ASR yang hilang; konten tidak valid tidak dapat melewatinya. Unduhan yang ditolak tetap tidak meninggalkan file tersusun.
- Subtitle impor yang tidak dapat dipakai dipertahankan; ketika ASR siap, teks yang dihasilkan masuk ke metadata proyek. ASR yang hilang memblokir sebelum kerja model.
- SRT yang dihasilkan kosong ditolak sebelum stempel lanjut atau analisis. Kegagalan runtime yang tidak terduga memakai kode `subtitle_setup` existing, bukan asersi sumber hening. Pesan UI delapan bahasa dan enum event existing dipakai ulang.
- Progres Whisper, unduhan/muat, dan transkripsi meneruskan sinyal berhenti; berhenti tidak memicu fallback VAD/GPU atau menjadi kegagalan setup.

## Bukti dan Penerimaan Sisa

Regresi offline mencakup error penyedia mentah dan tersanitasi, retry sementara terbatas, penghentian antrean, hasil tugas SQLite, persistensi/pemakaian ulang subtitle, dan perilaku berhenti Whisper. Regresi anggaran framing lokal didokumentasikan di `FRAMING_BUDGET_REGRESSION.md`. Tidak ada panggilan layanan berbayar yang dibutuhkan oleh tes ini.

Sebelum rilis apa pun, uji paket final Windows x64 dan macOS arm64 dengan penyedia nyata dan Whisper lokal: subtitle terlampir/platform kosong, runtime/model hilang, kegagalan runtime, input benar-benar hening, input bicara valid, berhenti, shutdown, restart, dan retry setelah perbaikan. Verifikasi pemutaran output dan file yang dipertahankan. Rekam hash paket dan SHA sumber di bawah `TESTING_ACCEPTANCE.md`.

Validasi telemetri harus mempertahankan kode error kasar existing dan tipe upstream melalui persistensi tugas dan generation. Tidak ada pembilang event/skema/kueri baru yang diperkenalkan. Eksekusi yang berhenti harus tetap berhenti, bukan kegagalan penyedia atau tanpa-bicara; gunakan SQL validasi rilis existing dan kontrak upaya terdeduplikasi untuk memverifikasi resi paket instalasi aktual. Regresi offline dan gerbang sumber tidak membuktikan peningkatan produksi.
