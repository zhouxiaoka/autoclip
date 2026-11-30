# Spesifikasi Pengawasan Anti-Regresi Kolaborasi Multi-Agent dan Rilis AutoClip

> Cakupan: semua pengembangan fitur, perbaikan cacat, dan kolaborasi multi-agent paralel yang ditujukan ke `integration/*`, `main`, serta cabang release.

## 1. Prinsip Volume dan Isolasi per Rilis

1. **Kendalikan volume perubahan per rilis**: setiap siklus rilis rutin usahakan tetap di dalam **20–30 file bisnis inti**, hindari menumpuk 5 atau lebih garis refactoring besar secara paralel dalam satu cabang RC, yang menyebabkan tes unit lokal lulus tetapi kontrak lintas modul terputus.
2. **Kemampuan baru besar harus diisolasi**: fitur besar lintas minggu (mis. `obs-post-stream`) dipisahkan dengan cabang independen atau Feature Flag eksplisit, dilarang dicampurkan ke tahap stabilisasi/penerimaan RC.
3. **Perubahan lintas lapisan harus ditutup dalam satu PR**:
   - Saat mengubah event pelacakan, perbarui secara seragam producer, [event_inventory.json](analytics/event_inventory.json), [event_catalog.json](analytics/event_catalog.json), `backend/core/event_catalog.json`, serta kueri HogQL terkait;
   - Saat mengubah atau menambah perintah Tauri, `invoke('...')` frontend dan `generate_handler![...]` di `src-tauri/src/lib.rs` harus selaras dalam PR yang sama;
   - Saat mengubah teks apa pun yang berhadapan dengan pengguna, perbarui secara seragam seluruh 8 paket bahasa (`zh / en / ja / ko / fr / es / pt / ru`).

## 2. Pengawasan Anti-Regresi Otomatis (`scripts/ci_guards.py` + `scripts/quality_gate.py`)

Selain pemeriksaan review dan gerbang kode error yang sudah ada, dua pengawasan lintas lapisan berikut telah disambungkan ke `ci_guards` (item blokir):

- **`tauri_invoke_contracts()`**: pemindaian statis seluruh pemanggilan `invoke('...')` di bawah `frontend/src/`, mewajibkan perintah target sudah terdaftar di `generate_handler![...]` dalam `src-tauri/src/lib.rs`, membasmi masalah tombol yang memanggil perintah yang tidak ada.
- **`orphaned_ui_components()`**: memindai `frontend/src/features/studio/*.tsx` dan `frontend/src/features/settings/*.tsx`, memblokir penambahan file komponen terisolasi dengan 0 referensi apa pun (mencegah regresi seperti mengisolasi komponen operasi pemulihan kegagalan saat refactoring).

## 3. Empat Suite Regresi Ujung ke Ujung "Perjalanan Emas Pengguna" yang Tidak Dapat Dilewati

Empat regresi ujung ke ujung berikut disambungkan ke `quality_gate.py` (`backend_tests` + `redline_frontend` + `frontend_test`); tidak ada PR yang boleh melewatinya atau melemahkannya:

1. **Perjalanan Emas 1 — Penggunaan tanpa konfigurasi dan toleransi kesalahan model berpikir**: konfigurasi baru kosong → isi Key (termasuk model berpikir/penalaran dan kegagalan deteksi visual dalam mode `auto` yang turun tingkat) → simpan sukses → impor langsung dari beranda (tidak pernah masuk jalan buntu `no_model`).
2. **Perjalanan Emas 2 — Pemulihan Cookie untuk teks berbagi dan kontrol risiko**: tempel teks berbagi Bilibili dengan judul atau tautan YouTube terbatas → kena `source_blocked` → di bawah `HashRouter` UI pemulihan Cookie browser memunculkan normal dan dapat melanjutkan impor.
3. **Perjalanan Emas 3 — Pencegahan timeout palsu transkripsi tanpa subtitle dan konsistensi layar vertikal**: video tanpa subtitle memicu unduhan Whisper → progres terus maju tanpa memicu salah timeout 10 menit frontend → menghasilkan beberapa video jadi layar vertikal (termasuk cadangan yang dihasilkan sesuai kebutuhan) semuanya menjaga konsistensi komposisi `9:16`.
4. **Perjalanan Emas 4 — Matriks pemulihan kartu kegagalan semua status**: mencakup `insufficient_quota`, `model_not_found`, `preservedCount > 0`, `generation.status === 'failed'`, dengan asersi pada output render `StudioResults` dan `ProjectCard` nyata bahwa tombol pemulihan terkait ada dan tidak masuk loop retry tanpa batas.

File tes terkait:
- Backend: `backend/tests/test_golden_journeys.py`
- Frontend: `frontend/tests/redline-golden-journeys.test.cjs`

## 4. Daftar Periksa Wajib Verifikasi Dependensi Produksi Eksternal Sebelum Rilis

Sebelum men-tag rilis, pemegang rilis harus memverifikasi satu per satu status layanan produksi eksternal (tidak boleh hanya bergantung tes unit lokal offline):

- [ ] **Layanan penerima diagnostik (`autoclip-diagnostics-api`)**: pastikan Cloudflare Worker online sudah memperbarui protokol payload baru 1.5.9 yang hanya mengirim tautan/metadata tersanitasi, tugas pembersihan R2/D1 berjalan normal (lihat [DIAGNOSTICS_UPLOAD.md](DIAGNOSTICS_UPLOAD.id.md)).
- [ ] **Dasbor PostHog produksi**: pastikan jendela waktu rilis versi (`{release_1_5_9}`) dan penyaringan antrean tes internal (`{internal_cohort_id}`) di [success_rate.sql](analytics/success_rate.sql), [value_funnel.sql](analytics/value_funnel.sql), [ux_results.sql](analytics/ux_results.sql) sudah diperbarui selaras di dasbor produksi.
- [ ] **Ketersediaan penyedia rekomendasi**: pastikan urutan rekomendasi stabil default untuk pengguna baru (DeepSeek, Alibaba Cloud Bailian berada di depan sponsor) selaras dengan status konfigurasi promosi jarak jauh (jika ada), tanpa entri tidak berfungsi atau bocornya teks penanda posisi internal.
