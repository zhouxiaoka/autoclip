# Regresi framing lokal / anggaran model

Tugas produksi berbagi anggaran permintaan model 1.200 detik. Whisper lokal
dan encoding menghentikan jam tersebut; deteksi pembicara sebelumnya tidak
menghentikan. Setelah 1.000 detik kerja model, 300 detik deteksi lokal
menghabiskan jam tersebut dan panggilan model/pengemasan berikutnya memicu
`JobDurationExceeded`, bahkan ketika deteksi dengan aman jatuh ke frame
penuh.

`backend/tests/test_framing_job_budget.py` mereproduksi batas menggunakan
jam terkendali, tanpa panggilan penyedia nyata. Mencakup pemindaian sukses,
kegagalan/fallback detektor, tenggat waktu tunggu instalasi yang independen,
timeout penyedia tersisa, dan tugas yang sudah kedaluwarsa. Ini adalah
regresi offline, bukan bukti penerimaan paket instalasi atau peningkatan
produksi terukur.

Sebelum rilis, jalankan paket terinstal Windows x64 dan macOS arm64 dengan
output potret dan pemindaian lokal lambat. Catat waktu tahap model aktual,
durasi framing, timeout permintaan berikutnya, hash paket, dan SHA sumber.
Verifikasi output diputar, fallback detektor mempertahankan frame, dan
anggaran model yang benar-benar habis masih menghentikan tugas. Sertakan
regresi ini di `failure_recovery` dan `output_delivery`; pertahankan
persyaratan pengujian dan rilis existing di `TESTING_ACCEPTANCE.md`.
