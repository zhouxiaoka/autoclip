# Dukungan Delapan Bahasa Situs Web dan Desktop

2026-09-21: Cabang desktop `codex/eight-languages` berdasarkan `codex/observability-i18n`, mempertahankan perubahan yang ada Sentry, pengunggahan sourcemap, dan PostHog V2. Cabang repositori terpisah situs web adalah `codex/website-eight-languages`.

## Bahasa dan Perilaku

- Mandarin Sederhana `zh`, Inggris `en`, Jepang `ja`, Korea `ko`, Spanyol `es`, Portugis Brasil `pt`, Rusia `ru`, Prancis `fr`.
- Desktop pertama kali memulai pemilihan bahasa yang didukung berdasarkan daftar preferensi bahasa sistem; ketika tidak ada yang didukung, gunakan Inggris. `zh-TW` sementara menggunakan Mandarin Sederhana, `pt-PT` sementara menggunakan Portugis Brasil, berbagai wilayah Spanyol menggunakan ekspresi umum.
- Pemilih bahasa bilah atas menyertakan "Ikuti Sistem", preferensi manual disimpan di `autoclip.language`. Beralih berlaku segera, tidak memuat ulang halaman, tidak mereset formulir yang belum disimpan, dan tidak mengubah materi.
- Komponen formulir (Ant Design), tanggal relatif (dayjs), format waktu lokal, dan baki asli mengikuti bahasa antarmuka. Baki sementara menampilkan Inggris sebelum inisialisasi WebView, setelah inisialisasi menyinkronkan bahasa yang dipilih.
- Situs web mempertahankan teks Inggris-Mandarin-Jepang-Korea yang ada, menambahkan Spanyol-Portugis-Rusia-Prancis. URL `?lang=es` mengutamakan di atas preferensi tersimpan dan bahasa browser, beralih manual juga memperbarui URL yang dapat dibagikan.

## Ruang Lingkup dan Batas Terjemahan

Setiap bahasa desktop memiliki 618 sumber daya, mencakup beranda yang dimuat secara aktual, impor tautan/file, kategori, tahap proses, detail proyek, klip dan koleksi, edit judul, ekspor, akun/antarmuka posting Bilibili, feedback, pengaturan model, Whisper, sakelar privasi, dan batas error. Setiap bahasa situs web memiliki 89 teks utama, dan label bantuan navigasi.

Nama proyek, judul video pengguna, subtitle, konten yang dihasilkan, identifikasi model, dan URL tetap dalam teks aslinya. Diagnosis dari backend dan pihak ketiga, log, dokumentasi eksternal, dan GitHub tetap ditampilkan dalam bahasa layanan aslinya. Feedback tidak lagi menggunakan tabel Feishu. Bahasa antarmuka tidak mengubah prompt LLM atau bahasa konten yang dihasilkan, dan tidak mengubah deteksi bahasa otomatis pengenalan suara. Halaman demonstrasi lama yang belum dimuat tidak mencakup ruang lingkup antarmuka produk kali ini.

Teks telah diperiksa proses kunci dan terminologi, belum ditinjau oleh penutur asli setiap bahasa. Dapat terus menyesuaikan diksi berdasarkan feedback pengguna nyata.

## Pemeliharaan

- Kamus: `frontend/src/i18n/locales/{zh,en,ja,ko,es,pt,ru,fr}.json`. Saat ini menggunakan teks Mandarin sebagai kunci stabil, `keySeparator` dan `nsSeparator` dimatikan.
- Rendering: Komponen memanggil `useTranslation()` berlangganan perubahan bahasa, kemudian menggunakan `t()` seragam untuk mendapatkan teks saat ini. Konfigurasi modul ditampilkan melalui getter, menghindari mengunci bahasa saat pemuatan pertama.
- Variabel menggunakan interpolasi; penampilan jumlah menggunakan "label: jumlah" menghindari penggabungan kata benda jumlah bahasa berbeda. Data pengguna hanya sebagai teks React rendering, tidak menggunakan `innerHTML`.
- `language.ts` mengelola deteksi dan persistensi, teks baki asli di `src-tauri/src/tray.rs`.
- Tidak menerjemahkan nilai protokol seperti enumerasi status, kunci parameter API, ID model, nama event statistik.
- Teks UI baru harus menyinkronkan delapan kamus; CI memeriksa konsistensi kunci, konsistensi variabel, dan tidak adanya pemanggilan statis.

## Catatan Validasi

- Desktop: 17 pemeriksaan Sentry/PostHog asli dan 5 pemeriksaan internasionalisasi; typecheck, lint, dan build frontend produksi lulus.
- Rust: `cargo check --offline` lulus di macOS, menggunakan SDK macOS 26.5 yang ada.
- Browser: Frontend produksi memasang API simulasi hanya-baca, beralih delapan bahasa satu per satu; pengaturan model, Whisper, detail proyek, dialog pembuatan koleksi dan ekspor normal. Nilai formulir yang belum disimpan dipertahankan setelah beralih bahasa, preferensi bahasa dipertahankan setelah refresh, judul asli pengguna tidak berubah.
- Situs web: Tiga pemeriksaan runtime/sumber daya lulus; skrip sinkronisasi versi mencakup teks versi delapan bahasa; delapan bahasa tanpa overflow horizontal di desktop dan lebar sekitar 400 pixel CSS.
- Klik tray asli, paket instalasi Windows, dan seluruh alur video nyata belum diuji ulang dalam regresi kali ini.
- Delapan bahasa telah digabungkan ke cabang rilis v1.3.1. Verifikasi frontend build menutup kredensial telemetry dan pengunggahan sourcemap; rilis terus menggunakan CI secrets yang ada dan pemeriksaan build Sentry.

## Pemeriksaan Lokal

```bash
cd frontend
npm ci
npm run typecheck
npm run lint
node --test tests/*.test.cjs
SENTRY_UPLOAD_SOURCEMAPS=false npm run build
```

Situs web: `node --test scripts/i18n.test.cjs`. Situs web masih halaman statis zero-build, skrip sinkronisasi Release yang ada terus berlaku.
