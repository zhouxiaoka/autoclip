# Panduan Kunci API (1.5.8)

Masukkan kunci API yang disalin dari situs web mana pun ke pengaturan penyedia yang sesuai setelah dikonfirmasi. Tidak mengikat ke satu stasiun perantara, juga tidak menulis sebelum dikonfirmasi.

Kode terkait: `frontend/src/features/settings/keyGuide.ts`, `KeyGuidePrompt.tsx`, `keyGuideWatch.ts`, protokol desktop di `src-tauri`.

## Clipboard

Membaca clipboard sekali ketika jendela mendapatkan fokus. Konten seperti kunci API akan menampilkan satu prompt di bagian bawah, baru membuka konfirmasi setelah mengklik "Isi Penyedia". "Identifikasi kunci di clipboard" di Pengaturan → Model AI melakukan pemeriksaan yang sama.

Bentuk yang dapat dikenali: kunci dengan prefix vendor (`AIza`, `xai-`, `sk-proj-`, `sk-svcacct-`, `sk-or-v1-`), `sk-` cukup panjang, dan teks dengan label `api key` / `token` / `secret` / `kunci` atau `Bearer`. Kalimat biasa, URL, string pendek, jalur file (mengandung `/` atau `\`), dan nama file berakhiran `.md`, `.json`, dll. tidak dianggap sebagai kunci. Jika jalur memiliki kunci lain dengan prefix atau `sk-`, tetap hanya mengenali satu kunci itu.

Ketika prefix atau host antarmuka cocok dengan satu penyedia prasetel, kotak konfirmasi akan memilihnya. Ketika tidak cocok, atau saling bertentangan, pengguna memilih sendiri. Ketika sumber tidak dapat dikenali, tidak jatuh ke penyedia sponsor. Antarmuka kompatibel kustom harus mengisi alamat sendiri.

Ketika sudah ada kunci, tombol utama adalah "Ganti Kunci Tersimpan". Membatalkan mempertahankan yang asli. Mengetik langsung di kotak kunci penyedia tertentu tidak dihalangi; hanya ketika prefix hasil salinan jelas milik lain, baru bertanya apakah akan mengisi ke sana.

Setelah diabaikan, pemindaian fokus sesi yang sama tidak akan menyebutkan kunci yang sama lagi. Yang diingat adalah hash, bukan kunci itu sendiri.

## autoclip://

Opsional. Jika stasiun perantara mendukung placeholder `{key}` dan `{address}` New API "Chat Application", tambahkan satu baris, tanpa mengubah AutoClip:

```json
{"AutoClip":"autoclip://import?key={key}&base_url={address}/v1"}
```

`{address}` tidak mengandung slash akhir, juga tidak `/v1`. Juga menerima parameter query `api_key` / `token`, serta `url` / `server` / `address`. `provider` opsional adalah id prasetel; ketika bertentangan dengan alamat dan prefix, tetap membutuhkan pilihan pengguna.

Tautan hanya membuka kotak konfirmasi. Kunci tidak masuk routing, tidak masuk log, tidak masuk telemetri. Pelaporan halaman hanya menggunakan `/settings?section=ai`, tambahkan `provider=<id prasetel>` jika diperlukan.

Nama protokol adalah `autoclip`. Cara registrasi:

| Platform | Paket Instal | Jalankan Development |
| --- | --- | --- |
| macOS | Masuk Info.plist `.app` yang dibundel. Sistem hanya mengirimkan tautan ke aplikasi yang terinstal, biasanya di `/Applications`. | `tauri dev` tidak menerima protokol. Verifikasi menggunakan paket setelah instalasi: `open "autoclip://import?key=...&base_url=https://example.com/v1"` |
| Windows | Instal menulis protokol. Peluncuran pertama juga `register_all`. | Proses development `register_all` saat memulai. `start autoclip://import?key=...&base_url=https://example.com/v1` |
| Linux | Didaftarkan saat pembundelan. Runtime juga `register_all`. | `xdg-open "autoclip://import?key=...&base_url=https://example.com/v1"` |

Windows dan Linux memerlukan single-instance untuk mengumpulkan peluncuran kedua ke jendela yang sudah terbuka, jika tidak sistem akan memulai proses lain, tautan tidak mencapai antarmuka saat ini. macOS juga menggunakan plugin yang sama, peluncuran kedua membawa jendela yang ada ke depan. Parameter peluncuran mungkin mengandung kunci, lapisan asli tidak mencetak parameter ini.

## Gagal Validasi

Penyimpanan tetap mencatat status gagal, menghasilkan tetap dihalangi saat gagal validasi. Kunci tidak valid, penolakan izin, atau kuota tidak cukup tidak lagi hanya menampilkan "Tersimpan", tetapi menjelaskan kunci tidak melalui validasi. Keterlambatan jaringan sementara seperti timeout menampilkan bahwa konfirmasi kali ini gagal. Alibaba Cloud Bailian menggunakan jalur penyimpanan yang sama, 401 dicatat sebagai kunci tidak valid.

Antarmuka kustom ketika belum ada model analisis, terlebih dahulu menempatkan id model untuk deteksi, agar dapat mengirimkan permintaan validasi; kemudian dapat diubah di pengaturan.
