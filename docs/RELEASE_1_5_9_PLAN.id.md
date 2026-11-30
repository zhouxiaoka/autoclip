# Rencana 1.5.9: Menarik Balik Perangkat yang Belum Pernah Berhasil

> Disusun: 2026-11-03, baseline `integration/1.5.8-rc @ b706c76d` (= `v1.5.8`).
> Pembaruan status: 2026-11-18. Cabang kandidat `integration/1.5.9-rc` @ `70c3a97a` (#607 sudah digabung).
> Bagian 2–4 di bawah adalah rencana implementasi saat itu, kodenya sudah ada di cabang kandidat. Ikuti status di bagian ini, jangan menulis item produksi yang belum diterima atau belum dicocokkan sebagai sudah online.

## Status Saat Ini (Tiga Hal Dipisahkan)

**Sudah digabung ke cabang kandidat, belum versi resmi.** Tidak ada tag, tidak ada Promote. Perubahan yang terlihat pengguna relatif terhadap 1.5.8 yang sudah digabung tertulis di `[1.5.9]` pada `CHANGELOG.md`. Tidak memuat perbaikan per-kalimat yang sudah ditarik (#598), dan tidak memuat #601 / #604 yang belum diizinkan masuk kandidat ini.

**Bantu Perbaiki (perilaku desktop yang sudah digabung):**

- Saat belum pernah menyimpan pilihan, saklar utama dan kompresi fragmen pendek diunggah sesuai default, tidak perlu lebih dahulu mengkonfirmasi penjelasan. Video asal lengkap default nonaktif. Yang sudah disimpan nonaktif tetap nonaktif. Menutup penjelasan atau menekan Esc hanya melipat penjelasan, tidak mengubah pilihan existing, dan tidak menghentikan unggahan default. Hanya klik "Matikan Pengiriman Otomatis" yang akan ditulis sebagai nonaktif dan membatalkan unggahan yang belum selesai.
- Fragmen terkompres di dekat kegagalan unggahan video lokal (tanpa waktu gagal, pakai bagian pembuka video sekitar 60 detik). Batas fragmen pendek klien 40MB. Video asal lengkap hanya diunggah sesuai file asli setelah pengguna membukanya.
- Impor tautan hanya mengunggah tautan sumber yang sudah dibersihkan dan log tersamar, tidak mengunggah video yang diunduh, dan tidak mentranscode untuk diagnostik. Kunci, tanda tangan, akun, dan jalur lokal tidak dikirim keluar; nomor video biasa boleh dipertahankan.
- Konten yang sudah diunggah dihapus server setelah 14 hari. Tidak dipakai untuk melatih, tidak mengubah pembilang atau penyebut laju sukses produksi. Tidak memakai bucket `autoclip-media`.

**Lingkungan produksi: kompatibilitas dan apakah sudah diperbarui harus dipisahkan.** Alamat penerima diagnostik sudah online, tetapi deployment itu mendahului "tautan hanya kirim alamat, tidak kirim video" dan pembersihan tautan sumber. Belum dicocokkan apakah layanan produksi sudah diperbarui, jadi tidak boleh ditulis sebagai sudah dideploy end-to-end. Kandidat desktop dapat menyiapkan unggahan sesuai aturan baru; apakah produksi menerima medan tautan sumber baru, masih menunggu pencocokan.

**Penerimaan paket instalasi: belum dilakukan di commit ini.** Paket dua sisi di `docs/qa/RELEASE_1_5_9_ACCEPTANCE_REMEDIATION.md` bersesuaian dengan sumber yang lebih awal `001acd8e`, tidak boleh dianggap kandidat final `70c3a97a` atau setelah penggabungan dokumen. Layar vertikal penuh (#593) hanya diverifikasi dengan layar sintetis, pengamatan video jadi pengguna nyata belum diterima secara terpisah. Setelah penggabungan dokumen dan konfirmasi kandidat final, jalankan sekali lagi Desktop Build tanpa tag (macOS arm64 dan Windows x64 dibuka bersamaan), pakai produk kali itu untuk penerimaan dua sisi. Sebelum itu, jangan memberi tag, jangan promosi.

## 0. Tujuan Versi (Diterima dengan Standar yang Sama dari `docs/analytics/success_rate.sql`)

| Metrik | Baseline 1.5.7 | Target 1.5.9 | Penjelasan |
|---|---|---|---|
| Laju sukses attempt (grafik 5, standar penuh) | 45,3% | ≥ 55% | Jendela 7 hari setelah promosi |
| Perangkat yang belum pernah berhasil (grafik 8) | 38,2% | ≤ 30% | Jendela yang sama |
| Jumlah `service_restarted` / seribu attempt | 126‰ (236/1873) | 100% membawa `restart_reason`, 100% `crash` membawa lokasi kejadian; jumlah setengah adalah target 1.5.10 | 1.5.8 sudah punya 9, 8 di antaranya `crash` |
| Proporsi gagal `error_code=unexpected` | 15,2% (149/983) | ≤ 3% | Di antaranya `unexpected_type=other` ≤ 1% |
| Attempt berulang per perangkat `insufficient_quota` | 2,1 (132/63) | ≤ 1,3 | Setelah kegagalan kuota pertama, jangan biarkan pengguna dry-run lagi |

7 hari setelah 1.5.9 dipromosikan, saya periksa data sekali sesuai lima baris ini untuk memberi kesimpulan; baris mana pun yang belum tercapai harus dinyatakan alasannya di 1.5.10.

## 1. Prasyarat Bersama

- Cabang dari `origin/main` (sudah memuat 1.5.8) potong `integration/1.5.9-rc`; `main` lokal lebih dahulu fast-forward.
- Lebih dahulu lengkapi paragraf `[1.5.8] - 2026-11-02` di `CHANGELOG.md` (ganti nama seluruh paragraf "Belum Dirilis", jangan ubah isi), buka `[Belum Dirilis]` baru.
- Menambah / mengubah properti event apa pun, sesuai permintaan AGENTS ubah tiga tempat serentak: `backend/core/event_catalog.json` → `frontend/src/analytics/successRateContract.ts` → `docs/analytics/success_rate.sql` (atau kueri baru) + tes validasi semacam `backend/tests/test_failure_code_catalog.py`.
- Delapan bahasa: semua teks pengguna baru masuk `frontend/src/i18n/locales/{zh,en,ja,ko,es,pt,ru,fr}.json` dan `backend/core/failure_messages.json`.
- Tiap potongan minimal satu tes regresi "gagal sebelum perbaikan, lulus setelah perbaikan", diletakkan di `backend/tests/`; tidak boleh hanya menambah jumlah asersi.

## 2. Potongan 1 · `service_restarted` Membawa Lokasi Kejadian Crash

### Kondisi Saat Ini
- `restart_reason` sudah diterapkan di 1.5.8 (`backend/services/studio/shutdown_marker.py`): penanda hilang → `crash`. Dari 9 di 1.5.8, 8 di antaranya `crash`, bukan pengguna menutup jendela.
- `crash` saat ini hanya menyatakan "proses backend tidak sempat menulis penanda lalu lenyap", tidak diketahui apakah Python sendiri crash (segfault library native / OOM / error fatal tak tertangkap) atau dibunuh sistem.
- `service_restarted` ada di `UNREPORTED_STUDIO_ERROR_CODES` pada `backend/core/sentry_setup.py`, tidak pernah masuk Sentry.
- `health_check_loop` / `restart_if_unexpected_exit` di shell Rust `src-tauri/src/backend_manager.rs` langsung membuang status keluar setelah `try_wait()` mendapatnya, tidak menulis ke disk.

### Perubahan
**1A Shell menulis kode keluar (Rust)**
- Saat `try_wait()` mengembalikan `Ok(Some(status))` dan `!intentional_stop`, asalkan `shutdown_marker_dir/<instance>` tidak ada, tulis `exit:<code>` (sinyal Unix tulis `signal:<n>`, saat `code()` None tulis `exit:unknown`). Reuse aturan "penanda existing tidak ditimpa" dari `record_unacknowledged_intent`.
- Tulis sebelum auto-restart, kegagalan tulis tidak menghalangi restart.

**1B Backend membaca kode keluar dan memetakannya (Python)**
- `shutdown_marker._restart_from_text`: `exit:*` / `signal:*` tetap dihitung `restart_reason=crash` (enum tidak berubah), selain itu parsing `crash_exit`: enum `access_violation` (0xC0000005), `stack_overflow` (0xC00000FD), `heap_corruption` (0xC0000374), `abort` (3 / SIGABRT), `sigsegv`, `sigkill`, `oom` (Linux 137), `nonzero_other`, `zero`, `unknown` (tanpa penanda). Hanya kirim enum, jangan kirim angka mentah.
- `restart_recovery.reconcile_interrupted_projects` menulis `crash_exit` ke catatan gagal generation / analysis; kelompok kunci ekspor di baris 421 `attempts.py` menambah `crash_exit`, `crash_stage`, `crash_uptime_bucket`, `crash_rss_bucket`, `crash_disk_bucket`.

**1C Heartbeat runtime**
- Buat baru `backend/services/studio/run_heartbeat.py`: daemon thread backend yang berjalan terus, tiap 15 detik menulis `<marker_dir>/<instance>.hb` (JSON, ganti atomik): `ts`, `uptime_s`, `rss_mb`, `free_disk_mb`, `stage` (tahap producing terdalam saat ini: `screening/download/subtitle/analyze/render/idle`), `ffmpeg_children` (jumlah subprocess ffmpeg yang berjalan). Saat tidak ada produksi aktif, sekali tiap 60 detik.
- Saat pemulihan baca heartbeat, hasilkan enum berbuket: `crash_stage` sama dengan di atas; `crash_uptime_bucket` ∈ `lt_1m/lt_10m/lt_1h/ge_1h`; `crash_rss_bucket` ∈ `lt_1g/lt_2g/lt_4g/ge_4g`; `crash_disk_bucket` ∈ `lt_1g/lt_5g/ge_5g`. Heartbeat yang lebih dari 120 detik tidak diperbarui juga dianggap `crash` (logika existing tidak berubah, hanya menambah lokasi kejadian).
- File heartbeat dibersihkan bersama `shutdown_marker.release/prune`.

**1D faulthandler**
- Saat `backend/desktop_main.py` mulai, `faulthandler.enable(file=<marker_dir>/<instance>.fault, all_threads=True)`. Di Windows ia menangani access violation, mampu menulis stack Python dari crash native.
- Saat pemulihan jika `.fault` tidak kosong: `crash_exit` tidak berubah, tambahkan `crash_has_fault=true`; `File "..."` di stack hanya pertahankan nama file + nama fungsi + nomor baris (aturan tersamar sama dengan `before_send`), sebagai `stacktrace` event Sentry, isi tetap `[message omitted for privacy]`.

**1E Sentry meloloskan satu**
- `service_restarted` dan `restart_reason=crash`: tiap instance yang mati hanya kirim **satu** event sintetis (`sentry_setup.capture_crash_recovery(instance, fields)`), `fingerprint=['studio','service_restarted',crash_exit,crash_stage]`, tags lewat whitelist existing (tambah `crash_exit`, `crash_stage` masuk `allowed`). Tetap terikat batas harian. Instance yang sama dengan banyak proyek tidak mengirim berulang.

**1F Kandidat yang sudah diketahui (perbaiki saat ada bukti, jangan dipaksakan)**
- `core.database.sqlite_pragmas OperationalError` 834 baris sebelum alur Sentry terputus: periksa pragma mana dan dalam kondisi apa yang melempar (`database is locked` / `disk I/O error`), jika periode start dan konkurensi render berebut SQLite, ubah pengaturan pragma menjadi turun tingkat saat gagal, bukan melempar. Hanya ubah saat dapat menulis tes reproduksi.
- RSS tahap render: jika data heartbeat 1.5.8 menunjukkan `crash_stage=render` dan `rss ≥ 4g` mayoritas, render serial template HTML baru dilakukan di 1.5.10. 1.5.9 hanya mengumpulkan data.

### Penerimaan (A1)
- A1-1 Unit tes `test_shutdown_marker.py`: `exit:3221225477` → `(crash, access_violation)`; `signal:9` → `(crash, sigkill)`; `exit:0` → `(crash, zero)`; saat sudah ada penanda `user_quit`, shell menulis `exit:*` tidak menimpa.
- A1-2 Unit tes `test_studio_restart_recovery.py`: tiga kombinasi file heartbeat + penanda keluar + `.fault`, setelah pemulihan generation membawa lengkap `crash_exit/crash_stage/crash_uptime_bucket/crash_rss_bucket/crash_disk_bucket/crash_has_fault`; saat salah satu file hilang, medan yang bersesuaian `unknown`, tidak melempar.
- A1-3 Unit tes `test_sentry_setup.py`: `restart_reason=crash` mengirim dan hanya mengirim satu / instance; `restart_reason=user_quit|update|unknown` tidak mengirim; stack `.fault` setelah tersamar tidak memuat pemisah jalur dan `Users\|home/`.
- A1-4 Unit tes Rust (`mod tests` di `backend_manager.rs`): `crash_marker_text(status)` mengoutput benar untuk tiga jenis Windows NTSTATUS, sinyal Unix, keluar normal; dan punya asersi sumber kode sesuai gaya existing "menulis penanda setelah penilaian `should_auto_restart`, sebelum `start()`".
- A1-5 Perangkat asli (Windows x64 + macOS arm64 masing-masing sekali, pasang paket): saat produksi, bunuh backend dengan `taskkill /F /PID <python>` / `kill -9` → otomatis mulai lagi → kartu beranda menampilkan "aplikasi baru saja restart" + retry; lingkungan validation PostHog menerima `studio_generation_finished`, `restart_reason=crash`, `crash_exit=sigkill` (Win adalah `nonzero_other`, kode keluar taskkill 1), `crash_stage` adalah tahap saat dibunuh; Sentry validation menerima satu event `service_restarted`.
- A1-6 Perangkat asli: keluar normal (Cmd+Q / keluar dari tray, pilih "tetap keluar") → `restart_reason=user_quit`, Sentry tidak menerima.
- A1-7 Direktori event: `event_catalog.json` menambah enam properti dan enum, `successRateContract.ts` tersinkron, `success_rate.sql` menambah "grafik 10: `service_restarted` per `crash_exit × crash_stage`", `test_failure_code_catalog.py` lulus.
- A1-8 Heartbeat menulis ke disk tidak masuk `store.lock`, tidak di thread permintaan; `pytest backend/tests/test_pipeline_concurrency.py` dan baseline kinerja QA tidak menurun (heartbeat sekali 15 detik, satu file < 1 KB).

## 3. Potongan 2 · Membuat `unexpected` Menjadi Kegagalan yang Bernama

### Kondisi Saat Ini
- Dari 150 `unexpected` di 1.5.7, 150 semuanya di `screening` (Win 132 / Mac 18); `production/render` hanya 13.
- `screening` = `_inspect` (`jobs.py:2104`): unduh URL → `recommend` → thumbnail. `download_with_recovery` (`backend/utils/download_recovery.py:98`) hanya mengubah yang cocok dengan `_BLOCKED_HTTP_ERROR` dan `_link_failure` menjadi `PipelineFailure`, `yt_dlp.utils.DownloadError` lainnya dilempar apa adanya, `studio_error_code` tidak mengenalinya dan bukan `ValueError`, jatuh ke `unexpected`. Sebelum alur Sentry terputus ada `DownloadError` 286, `planning.recommend ValidationError` 57, konsisten dengan distribusi ini.
- Yang terlihat pengguna adalah "pemrosesan ini tidak selesai, silakan coba lagi" di `failure_messages.json`, tidak ada langkah selanjutnya.

### Perubahan
**2A Lebih dahulu beri nama (apapun akar penyebabnya)**
- Tempat `studio_error_code` mengembalikan `unexpected`, sekaligus hasilkan `unexpected_type`: nama kelas exception dipetakan lewat whitelist, whitelist `['DownloadError','ExtractorError','ValidationError','KeyError','TypeError','AttributeError','IndexError','OperationalError','RuntimeError','OSError','PermissionError','MemoryError','TimeoutError','JSONDecodeError','UnicodeDecodeError','CalledProcessError','other']`. Implementasi diletakkan di `backend/core/failure_attribution.py`, `build_attribution` membawanya ke snapshot, `export_attribution` mengekspornya.
- Tulis ke catatan gagal store, ekspor attempt, `studio_generation_finished` / `studio_production_finished` / `studio_screen_finished`.

**2B Petakan beberapa jenis yang sudah diketahui ke kode error nyata**
- Akhir `download_with_recovery`: `DownloadError` yang tidak cocok diklasifikasikan per teks menjadi kode existing (prioritas dari atas ke bawah, semuanya memakai substring huruf kecil, tidak mengirim balik teks asli):
  - `sign in to confirm` / `not a bot` / `login required` / `private video` / `members-only` → `source_blocked` (sudah ada `SOURCE_BLOCKED_HINT`, tombol utama "pakai status login browser" di 1.5.8 bisa menyambung)
  - `video unavailable` / `has been removed` / `does not exist` / `404` → `source_not_found`
  - `unable to download webpage` / `timed out` / `connection reset` / `ssl` / `getaddrinfo` / `proxy` → `connection`
  - `ffmpeg` / `postprocess` / `merge` → `frame_extract_failed`
  - `unsupported url` / `no video formats` → kode baru `source_unsupported` (masuk enum `studio_error_code`, `failure_messages.json` delapan bahasa: "tautan ini bukan halaman video yang dapat diunduh, ganti tautan video lain atau unduh dulu lalu impor")
  - lainnya tetap `unexpected`, tetapi `unexpected_type=DownloadError`.
- pydantic `ValidationError` dari `planning.recommend`: ini struktur yang dikembalikan model tidak sesuai, dihitung `invalid_response` (lewat auto-retry 2 kali existing), tidak lagi `unexpected`.
- Kegagalan `ensure_project_thumbnail` di `_inspect` tidak boleh membuat screening gagal: kegagalan thumbnail hanya tercatat warning, lanjut `awaiting_confirmation`.
- `ValueError → validation` di `studio_error_code` dipertahankan, tetapi `pydantic.ValidationError` harus dinilai lebih dahulu menjadi `invalid_response`.

**2C Teks pengguna**
- Kalimat `unexpected` diubah membawa tahap dan pintu keluar: "{tahap} tidak selesai. Coba sekali lagi; jika gagal lagi, klik "Umpan Balik" di kartu gagal, kami akan menerima tahap gagal dan jenis error (tanpa isi video)." Delapan bahasa.
- "Umpan Balik" di kartu gagal sudah otomatis membawa `error_code`, tambahkan membawa `unexpected_type` (`frontend/src/analytics/feedback.ts`).

### Penerimaan (A2)
- A2-1 Unit tes `backend/tests/test_download_recovery_classification.py` (buat baru): tiap contoh teks di atas masing-masing satu asersi (termasuk huruf besar/kecil, teks asli dengan URL), asersi `PipelineFailure.code` yang dilempar benar dan `user_message()` tidak memuat teks asli / URL; contoh yang tidak cocok mempertahankan exception asli tetapi `unexpected_type=DownloadError`.
- A2-2 Unit tes: `recommend` menerima JSON kurang medan → `error_code=invalid_response`, memicu jalur retry existing (reuse fixture `test_result_retry.py`).
- A2-3 Unit tes: saat `ensure_project_thumbnail` melempar `OSError`, `_inspect` tetap masuk `awaiting_confirmation`.
- A2-4 Unit tes `test_failure_code_catalog.py`: `unexpected_type` hanya menerima nilai whitelist, nama kelas lain jatuh `other`; `source_unsupported` masuk enum `studio_error_code`, kalimat delapan bahasa lengkap, daftar atribusi `success_rate.sql` memasukkannya ke `user_x` (masalah sisi materi pengguna).
- A2-5 Perangkat asli: impor tautan YouTube yang sudah dihapus → kartu gagal menampilkan "video tidak ditemukan" bukan "error"; impor tautan yang perlu login → tombol utama "pakai status login browser".
- A2-6 Data: 7 hari setelah 1.5.9 dipromosikan, `error_code=unexpected` dari kegagalan ≤ 3%, `unexpected_type=other` ≤ 1%.

## 4. Potongan 3 · Kuota Habis: Intersepsi di Depan Gerbang, Tidak Dry-run Setelah Gagal, Jelaskan Uang

### Kondisi Saat Ini (Prasyarat Potongan Ini Harus Dikoreksi Dulu)
- Dari 136 `insufficient_quota` di 1.5.7, **135 di antaranya `billable_calls_before_failure=0`**: backend sudah berhenti di pemanggilan pertama, tidak ada "beberapa potong lagi sebelum gagal". "Menunggu blok saudara selesai berjalan" di `pipeline/concurrency.py` tidak punya biaya aktual untuk skenario kuota.
- Masalah sebenarnya: 63 perangkat rata-rata menabrak 2,1 kali; pengguna tidak melihat saldo, tidak melihat "kali ini tidak dipotong", jadi terus-menerus retry ("uang juga terpotong" di #491 kemungkinan besar saldo sisi penyedia memang 0 atau biaya produksi sukses ronde sebelumnya).

### Perubahan
**3A Periksa Saldo Sebelum Pemanggilan Berbayar (Sponsor / Lini New API)**
- `backend/presets/provider_presets.json` menambah `billing_probe: "new_api"` untuk 88API, Infistar (lebih dahulu cocokkan apakah itu New API).
- Buat baru `backend/core/quota_precheck.py`: `GET {base}/dashboard/billing/subscription` baca `hard_limit_usd`, `GET {base}/dashboard/billing/usage?start_date=&end_date=` baca `total_usage` (sen AS), sisa = limit − usage/100. Timeout 3 detik sekali, keseluruhan fail-open (antarmuka tidak ada / timeout / bukan JSON semuanya dianggap `unavailable`, produksi seperti biasa). Hasil di-cache 60 detik.
- Titik integrasi: `readiness.ensure_analysis_usable()` (pemeriksaan sebelum impor) dan sebelum `_submit_production` masing-masing periksa sekali; sisa ≤ 0 → langsung akhiri dengan `error_code=provider_error`, `upstream_error_type=insufficient_quota`, `billable_calls_before_failure=0`, tidak mengirim permintaan model apa pun.
- Properti event baru `quota_precheck` ∈ `skipped/ok/exhausted/unavailable`, digantung di `asr_readiness_checked` (sebelum impor) dan dua status akhir. Tidak melaporkan angka saldo.

**3B Kunci "Retry" Setelah Kegagalan Kuota Pertama**
- Reuse mekanisme "intersepsi sebelum produksi" saat validasi simpan gagal (status failed `provider_validation`): saat kegagalan terakhir `upstream_error_type=insufficient_quota`, provider itu ditandai `quota_exhausted_at`; tombol retry berubah menjadi "Cocokkan saldo dan tes koneksi", baru terbuka saat tes koneksi sukses (jawaban non-kosong). "Isi ulang" di X3 1.5.8 tetap di paling depan.
- Ganti provider tidak terpengaruh kunci.

**3C Jelaskan Uang**
- Kartu gagal (`ProjectCard.tsx`, `StudioResults.tsx`, `failureAction.ts`) saat `insufficient_quota` menetapkan tiga kalimat: "Provider membalas saldo tidak cukup." "Produksi ini tidak mengirim permintaan tagihan ke provider / mengirim N permintaan yang mungkin ditagihkan." "Setelah isi ulang, klik tes koneksi lalu retry." Delapan bahasa. N diambil `billable_calls_before_failure`, saat 0 pakai kalimat pertama.
- Saat 3A cocok `exhausted`, teks ditambah satu kalimat "saldo sudah dicocokkan sebelum mulai".

### Penerimaan (A3)
- A3-1 Unit tes `backend/tests/test_quota_precheck.py` (buat baru, mock HTTP): limit 10 / usage 1000¢ → `exhausted`; usage 500¢ → `ok`; 404 / timeout / bukan JSON → `unavailable` dan tidak melempar; kecocokan cache 60 detik tidak mengirim permintaan kedua; provider non-`billing_probe` → `skipped` dan 0 permintaan.
- A3-2 Unit tes: saat `exhausted`, `_submit_production` tidak memanggil `llm.call` / `vision_call` apa pun (setelah patch asersi 0 kali), status akhir `billable_calls_before_failure=0`, `quota_precheck=exhausted`.
- A3-3 Unit tes (vitest frontend): `failureAction` di dua input `insufficient_quota` dan `billable=0` / `billable=3` memberi kalimat dan tombol utama "Cocokkan saldo dan tes koneksi" yang bersesuaian; setelah tes koneksi sukses, tombol kembali menjadi "Retry".
- A3-4 Matriks mock Provider E2E Gate menambah satu kasus "probe saldo mengembalikan exhausted", diharapkan `billable_calls_before_failure=0`; live tidak menambah jumlah.
- A3-5 Perangkat asli: 88API memakai key dengan saldo 0 untuk impor → pemeriksaan sebelum impor langsung memberi tahu saldo tidak cukup dan memberi "Isi ulang", tidak masuk produksi; setelah isi ulang / ganti key, tes koneksi lulus, retry dapat dipakai.
- A3-6 Data: 7 hari setelah 1.5.9 dipromosikan, attempt per perangkat `insufficient_quota` ≤ 1,3, jumlah `quota_precheck=exhausted` ≥ jumlah status akhir `insufficient_quota` periode yang sama (menunjukkan sebagian besar diintersepsi di pintu).

## 5. Item Sekaligus dan yang Jelas Tidak Dilakukan

- Font Thin subtitle `#434`: `#446` sudah mengubah `FONT = 'Noto Sans SC Medium'` (`packaging_render.py:20`), dirilis bersama 1.5.7. Tidak masuk kode 1.5.9; di issue minta pelapor memverifikasi dengan 1.5.8, tanpa respons lewat alur needs-info.
- Tidak menyentuh semantik blok saudara di `pipeline/concurrency.py` (data membuktikan bukan sumber biaya).
- Tidak mengubah batas harian Sentry (laju buang dipandang terpisah setelah kuota pulih 11-05).

## 6. Gerbang Rilis (Tidak Berubah, Dicantumkan untuk Dicocokkan)

- `python scripts/quality_gate.py --report /tmp/quality-1.5.9.json` seluruh grup lulus.
- Properti event baru / terubah konsisten di empat tempat: `event_catalog.json`, `successRateContract.ts`, SQL, tes validasi.
- Cabang kandidat tanpa tag menjalankan sekali Desktop Build; Internal Acceptance mencakup A1-5, A1-6, A2-5, A3-5 (pasang paket dua platform, catat hash paket / SHA sumber / OS).
- Tag lewat Pre-release → observasi 24 jam → Release Acceptance → Promote. Kejadian `isPrerelease` 1.5.8 kali ini diubah sebelum Promote tidak terulang.

## 7. Yang Akan Saya Lihat Saat Memeriksa

1. Tiap A-nomor berkorespondensi dengan nama tes atau baris catatan penerimaan tertentu, yang tidak berkorespondensi dianggap belum dilakukan.
2. Bukti "gagal sebelum perbaikan": A2-1, A2-2, A3-2 minimal masing-masing ditempel sekali output yang merah saat dijalankan di baseline.
3. Properti event hanya mengirim enum dan buket, tidak mengirim jalur, URL, angka saldo, kode keluar mentah, atau isi exception.
4. Tiga file heartbeat, penanda keluar, `.fault` semuanya di bawah `shutdown_marker_dir`, `prune` mampu membersihkannya, instalasi overwrite Windows tidak terpengaruh.
5. Key delapan bahasa lengkap, `npm run typecheck` dan pemeriksaan i18n lulus.
6. 7 hari setelah 1.5.9 dipromosikan, tarik data sesuai lima baris di bagian 0.
