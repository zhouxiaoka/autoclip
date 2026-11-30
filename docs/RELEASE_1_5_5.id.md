# Catatan Rilis 1.5.5 (termasuk 1.5.4 yang tidak dipublikasikan)

Status: **dipublikasikan dengan pembebasan oleh penanggung jawab**. Keputusan penanggung jawab produk 2026-10-06: tidak lagi melengkapi matriks penerimaan paket instalasi, langsung dirilis; jika bermasalah, perbaiki ke depan. Sebelumnya latest online berhenti di v1.5.0; 1.5.1–1.5.3 tetap Pre-release.

## Mengapa 1.5.5

1.5.4 (`90edc851`) setelah lulus Internal Acceptance [37429155325](https://github.com/zhouxiaoka/autoclip/actions/runs/37429155325) diberi label `v1.5.4`, tetapi build label [37429280728](https://github.com/zhouxiaoka/autoclip/actions/runs/37429280728) terhenti di candidate-gate: `actions/checkout` pada event label menulis ulang label berannotasi menjadi label ringan dengan `+SHA:refs/tags/$TAG`, sehingga `tag-run` tidak bisa membaca `Internal-Acceptance-Run`. Gerbang ini sejak ditambahkan tidak pernah berjalan pada label nyata; versi apa pun akan terhenti. Label `v1.5.4` dipertahankan, tidak ada Release; mengikuti aturan tidak menulis ulang label bernama sama, setelah diperbaiki dirilis sebagai 1.5.5.

1.5.5 = `90edc851` + workflow yang dipaksa mengambil label berannotasi terlebih dahulu + nomor versi. Kode produk identik dengan 1.5.4.

## Cakupan Perbaikan

Lihat CHANGELOG `[1.5.5]`: penelusuran penyebab kegagalan transkripsi cloud, sinkronisasi penyelesaian sampul, pengawasan jabatan fiktif di deskripsi rilis, encoding deteksi hening Windows, dropdown pop-up yang terhalang, respons lambat saklar privasi, kegagalan tulis cache katalog model, Windows CRT/Whisper, frame ekor frame rate rendah dan kondisi terminal kegagalan visual, label lingkungan Sentry, klasifikasi timeout lokal, status proyek beranda visual, non-inisialisasi saat statistik dimatikan, path portabel SenseVoice, false positive subtitle visual tanpa pembacaan langsung, serta seluruh hotfix 1.5.1–1.5.3.

## Cakupan Pembebasan

Seluruh 20 skenario, 52 regresi, dan periode observasi diberi `waived`, setiap baris mencantumkan cakupan bukti existing (lihat `docs/internal-builds/<commit 1.5.5>/internal-acceptance.json` dan `docs/releases/v1.5.5/acceptance.json`). Pembebasan bukan kelulusan.

Bukti nyata yang sudah ada (dari kandidat paket 1.5.4 dan lebih awal, kode produk sama atau lebih awal): instalasi bersih paket Mac saat ini; upgrade overwrite Mac 1.5.0/1.5.1 dan pemulihan pendudukan SQLite, produksi video cloud ASR/visual/Bilibili/YouTube nyata; identitas instalasi paket Windows saat ini, transkripsi Cloud ASR nyata, produksi video setelah retry proyek sama yang terus 500, verifikasi ZIP native.

Yang belum pernah selesai di paket apa pun: produksi video dua tahap visual nyata Windows, impor tautan nyata Windows, transkripsi audio panjang lintas blok, penangkapan paket alur penuh privasi nonaktif pada paket produksi.

## Sinyal yang Diawasi Setelah Rilis

Hari pertama setelah promosi diamati dengan urutan berikut; jika ada kegagalan terpusat, kembalikan ke v1.5.0 dengan halt dari Promote / Halt Release, lalu terbitkan versi tempel dan perbaiki ke depan:

1. Sentry `release:1.5.5 environment:production`: issue berfrekuensi tinggi baru, terutama startup Windows/CRT, persiapan SenseVoice/Whisper, upgrade SQLite.
2. PostHog `studio_generation_finished`: rasio sukses/gagal produksi video otomatis 1.5.5 dan distribusi kode gagal, dibandingkan periode 1.5.0; fokus pada `provider_error`, `timeout`, kegagalan jalur visual.
3. Issue GitHub `from-app` dan #96: umpan balik kehilangan pengaturan setelah upgrade, impor tautan, produksi video visual Windows.
