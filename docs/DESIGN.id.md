# Sistem Desain — AutoClip

> Standar desain satu-satunya untuk AutoClip. Baca sebelum membuat keputusan UI/visual apa pun.
> Arah: **Restrained Professional / Calm Premium** (referensi Dia Browser). Tenang, presisi, banyak ruang putih, hampir seluruhnya monokrom,
> hanya menggunakan satu biru yang restrained sebagai aksen. Untuk "orang yang serius membuat konten", bukan gaya mainan, bukan gaya teknologi dingin.

## Konteks Produk
- **Apa**: Alat pemotong video desktop berbasis AI. Tempel tautan Bilibili/YouTube atau video lokal → otomatis hasilkan klip dan koleksi.
- **Untuk siapa**: Kreator konten / editor.
- **Tipe**: Aplikasi desktop macOS (Tauri + React + TypeScript). Saat ini menggunakan Ant Design, perlu dilakukan redesign per layar sesuai sistem ini.
- **Pembeda**: Berkelas, restrained, profesional — membuat orang merasa "ini alat bagus yang serius".

## Arah Estetika
- **Arah**: Calm Premium / nuansa editor yang restrained.
- **Level dekorasi**: minimal (tipografi dan ruang putih melakukan semua pekerjaan, tidak menumpuk dekorasi).
- **Karakter**: Tenang, presisi, percaya diri, premium. Banyak ruang putih, kepadatan informasi rendah, pemisahan setipis rambut.
- **Referensi**: Dia Browser (diabrowser.com) — campuran sans+serif, hampir seluruhnya monokrom, sentuhan aksen biru yang restrained.
- **Jelas TIDAK diinginkan**: Warna mencolok mainan, chip berwarna, gradien ungu, neon, grid ikon 3 kolom, tumpukan di tengah, hitam pekat `#000`.

## Warna

Dua tema (utama terang, setara gelap). Aksen **sangat restrained**: hanya untuk status sedang berlangsung, aktif, tautan; selebihnya monokrom.

### Terang (Default)
```css
--bg: #F6F5F3; /* abu-abu hangat terang, bukan putih murni */
--card: #FFFFFF;
--ink: #1A1A19; /* teks hampir hitam lembut, bukan hitam murni */
--sub: #6E6B66; /* teks sekunder */
--muted: #A8A59F; /* dilemahkan / placeholder */
--line: #EBE9E4; /* border setipis rambut */
--line-2: #F0EEEA; /* pemisah lebih lemah */
--accent: #2D6BFF; /* satu-satunya aksen biru, digunakan restrained */
--thumb: #EEECE8; /* latar placeholder thumbnail */
--cta-bg: #1A1A19; /* tombol utama: tinta padat */
--cta-fg: #FFFFFF;
```

### Gelap
```css
--bg: #19181A; /* hampir hitam hangat, bukan hitam murni */
--card: #211F22;
--ink: #ECEAE6; /* teks putih hangat */
--sub: #A6A29B;
--muted: #76726C;
--line: #2C2A2D;
--line-2: #232124;
--accent: #5A8BFF; /* biru lebih terang di tema gelap */
--thumb: #262428;
--cta-bg: #ECEAE6; /* tombol utama: tinta terang */
--cta-fg: #19181A;
```

### Warna semantik (untuk kedua tema, digunakan restrained)
```css
--ok: #5BB36A; /* selesai (titik kecil) */
--warn: #E6B23C;
--error: #E66A5C; /* gagal */
--info: var(--accent);
```
- **Strategi gelap**: Bukan membalik warna terang, tetapi menyusun ulang tingkat permukaan; aksen biru dinaikkan sekitar 10-15% untuk memastikan kontras.

## Tipografi

Campuran sans + serif adalah sumber kesan premium: serif hanya untuk **momen merek Latin** (wordmark, angka besar), Cina dan UI seluruhnya sans-serif bersih.

- **Merek/Serif (Latin saja)**: `Instrument Serif` (termasuk italic). Digunakan untuk wordmark `AutoClip`, angka besar Inggris, dll.
- **Cina**: `PingFang SC` (asli mac, paling restrained) diutamakan, fallback cross-platform `Noto Sans SC`.
- **UI / Teks utama (Latin)**: `Geist` (400/500/600). **Jangan gunakan Inter/Roboto**.
- **Data / Angka / Timecode**: `Geist Mono` (tabular).
- **Font stack**:
 ```css
 --font-sans: "Geist", "PingFang SC", "Noto Sans SC", system-ui, sans-serif;
 --font-serif: "Instrument Serif", Georgia, serif; /* Latin saja */
 --font-mono: "Geist Mono", ui-monospace, monospace;
 ```
- **Ukuran font step** (rem, dasar 16px):
 | Peran | Ukuran | Weight | Line height |
 |------|------|------|------|
 | wordmark (serif) | 28px | 400 | 1.1 |
 | Judul blok h2 | 16px | 600 | 1.3 |
 | Judul kartu | 15px | 500 | 1.45 |
 | Teks utama | 14-15px | 400 | 1.5 |
 | Sekunder/metadata | 12.5-13px | 400/500 | 1.4 |
 | Label/uppercase | 11px / letter-spacing .8px | 500 | — |

## Spacing
- **Dasar**: 4px.
- **Kepadatan**: spacious (banyak ruang putih, sedikit informasi).
- **Step**: `2(2) xs(4) sm(8) md(16) lg(24) xl(32) 2xl(40) 3xl(56)`.
- **Umum**: Padding jendela 56px; jarak blok 56px; gap grid kartu 24px; padding kartu 20-22px; ruang besar antara kotak impor dan area proyek pertama.

## Layout
- **Cara**: grid-disciplined (grid restrained), tidak bermain pecahan editorial.
- **Grid proyek**: 3 kolom (jarak besar, kartu besar), layar sempit turun ke 2/1 kolom.
- **Lebar konten maksimum**: Mengikuti jendela, margin keamanan kiri-kanan 56px.
- **Radius**: Kartu/input/thumbnail `16px`; elemen kecil `10px`; tombol/badge/penggantian segment `999px` (kapsul).
- **Border**: Setipis rambut `1px solid var(--line)`, mengandalkan border bukan bayangan berat untuk pemisahan.

## Komponen

- **Tombol utama**: Kapsul tinta padat (terang=hitam/gelap=tinta terang), teks 14.5px/500, padding ~14×26px.
- **Tombol sekunder**: Kapsul border setipis rambut, teks `--sub`.
- **Penggantian segment** (tautan/file): Kontainer kapsul `--line-2` background, item terpilih `--card` background + bayangan sangat ringan.
- **Ekspresi status (restrained)**: Titik kecil kiri atas thumbnail + label teks (`Mengunduh`/`Menganalisis`=accent, `Selesai`=ok, `Gagal`=error). Progress menggunakan garis tipis 4px (accent), persentase kanan menggunakan mono.
- **Metadata selesai**: Angka mono abu-abu murni + pemisah tengah, contoh `7 klip · 1 koleksi · 8 bulan lalu`, **jangan gunakan chip berwarna**.
- **Bayangan**: Sangat ringan. `0 1px 2px rgba(0,0,0,.03), 0 8px 24px rgba(0,0,0,.04)` (turunkan transparansi di tema gelap).

## App Layer (Konvensi Implementasi Produk, 2026-09-07)
UI produk diutamakan menggunakan primitif asli di `frontend/src/ui/` (`index.tsx` + `ac.css`), AntD hanya untuk interaksi kompleks (Select / Validasi Form / message). Halaman baru, halaman redesign **jangan** lagi menggunakan AntD `Card` / `Tag` / `Tabs` / `Alert` / `Button` untuk membuat layout.

| Primitif | Peran | Aturan |
|------|------|------|
| `ac-page` / `ac-back` / `ac-title` / `ac-meta` | Shell halaman dan header | Judul 22px/600; metadata 12.5px `--muted`, angka mono, pemisah `.dot`; kembali adalah `‹ Proyek` di dalam halaman, bukan tombol global |
| `Section` | Blok | Judul 15px/600 + mono counter (`--muted`) + satu baris penjelasan; paling kanan satu aksi atau satu penggantian segment |
| `Row` | Baris pengaturan | Label kiri + penjelasan, kontrol kanan, dipisahkan border setipis rambut (gaya pengaturan macOS); input angka unit kanan menggunakan `.ac-unit` lebar tetap |
| `Segmented` | Dua/empat pilihan | Kapsul; item terpilih `--card` background + bayangan sangat ringan; jangan gunakan Tabs |
| `Btn` | Tombol | `cta` (tinta padat) / default (border setipis rambut) / `text` (teks tenang) / `danger` (hanya teks merah, jangan gunakan background merah); aksi dalam kartu menggunakan `text` dan hanya muncul saat hover |
| `StatusDot` | Status | Titik bulat 6px + teks: `--accent` sedang berlangsung / `--ok` selesai / `--error` gagal; **tanpa chip berwarna** |
| `ProgressLine` | Progress | Garis tipis 4px + persentase mono di kanan |
| `ac-card` + `ac-card-thumb` + `ac-tag` | Kartu media (klip / koleksi / proyek) | Thumbnail 16:9; label kaca mono kiri atas (durasi / skor / jumlah); judul 14px terpotong dua baris; metadata mono |
| `Dialog` | Dialog ringan | Portal ke body; 520px; judul + satu baris penjelasan + konten + footer rata kanan; Esc / klik background untuk menutup |
| `ac-empty` | State kosong / gagal | Border setipis rambut putus-putus, `b` satu baris + satu hal yang bisa dilakukan; state gagal menggunakannya untuk teks mono error, jangan gunakan Alert merah |
| `Icon.*` | Ikon | SVG inline, garis 1.5px; jangan gunakan emoji, jangan gunakan font ikon |

- **Label kategori**: Jangan gunakan emoji + berwarna (tabel warna `getCategoryInfo` lama sudah dihapus), hanya gunakan chip kaca netral di thumbnail untuk menulis teks.
- **Entrance feedback**: Area "Feedback" di halaman pengaturan + semua state gagal (coba ulang · feedback di kartu proyek, "Laporkan masalah" di halaman detail, state kosong klip 0). Dialog otomatis membawa versi / OS / arsitektur / model, pengguna hanya menulis satu baris.

## Motion
- **Cara**: minimal-fungsional + sebagian kecil intentional. Hanya transisi bermakna, tidak pamer.
- **Easing**: Masuk `ease-out`, keluar `ease-in`, perpindahan `ease-in-out`.
- **Durasi**: Micro 80-120ms, Short 150-250ms.
- **Mikro-interaksi**: Kartu hover bergerak naik 2px + bayangan sangat ringan; transisi smooth progress line.
- **Satu highlight yang layak**: "Video berhasil" memberikan transisi restrained namun ceremonial (tanpa confetti, tanpa bouncing), melayani "ingin berbagi".

## Layer Web / Marketing (Situs autoclip_intro)
Situs web berbagi token yang sama dengan produk (nama variabel konsisten: `--ac-*`, lihat `autoclip_intro/tokens.css`), hanya menambahkan satu layer spesifikasi display "marketing". Prinsip: **situs web adalah versi diperbesar produk, bukan merek terpisah**.

- **Step ukuran display** (khusus web, tidak digunakan dalam produk):
 | Peran | Ukuran | Weight | Catatan |
 |------|------|------|------|
 | hero h1 | `clamp(44px, 1.6rem+3.6vw, 72px)` | Sedang 600 / Inggris 400 | Serif: Latin `Instrument Serif`, Cina `Noto Serif SC` (situs web sejak 2026-10-01 pengecualian judul, lihat catatan keputusan); line height 1.06 |
 | hero wordmark | 28-40px serif | 400 | Di atas h1, menggantikan gambar logo besar |
 | section h2 | `clamp(28px, 1.3rem+1.5vw, 36px)` | Sedang 600 / Inggris 400 | Serif hero yang sama; eyebrow uppercase 11px di atasnya (`--muted`). Teks utama, tombol, dalam produk seluruhnya tanpa serif |
 | lede | 17px | 400 | `--sub`, maksimum 56ch |
 | Teks utama | 16px | 400 | Dalam produk 14-15px |
- **Ritme**: Kontainer 1120px; jarak vertikal blok `clamp(72px, 6vw+40px, 128px)`; pemisah blok menggunakan border setipis rambut, tanpa ganti background.
- **Frame produk**: Jendela aplikasi yang dibangun dengan HTML/CSS di bawah hero (frame tiga titik `--line` abu-abu, bukan merah/kuning/hijau), di dalamnya secara ketat mengikuti spesifikasi produk (kotak impor, penggantian segment, 3 kolom kartu proyek, titik status kecil, progress line 4px). Ini merupakan situs web visual utama, sekaligus acuan desain UI produk — ketika produk redesign, gunakan ini sebagai perbandingan. **Jangan tampilkan screenshot versi lama**.
- **Tiga langkah**: Teks kiri gambar kanan (5:7), setiap langkah dilengkapi snippet UI minimal (kotak impor / daftar penilaian / kartu klip), jangan gunakan ilustrasi, jangan gunakan ikon.
- **Mengapa / FAQ**: Teks murni + nomor mono + border setipis rambut; FAQ menggunakan `details`, kanan simbol mono `+ / –`.
- **Unduh**: Dua kartu setinggi (macOS / Windows), nomor versi mono + ukuran, tips awal dimulai dilipat; CTA utama otomatis mengganti platform berdasarkan UA.
- **Pengaturan bahasa**: Penggantian kapsul (Cina / EN / Jepang / Korea), teks tanpa ikon bendera.
- **Gelap**: Mengikuti `prefers-color-scheme` sistem, tidak menyediakan switch manual; placeholder thumbnail secara keseluruhan diredupkan di gelap bukan ganti warna.
- **Bentang tampilan video (Stage)**: Satu-satunya blok penuh lebar gelap di halaman utama situs web, hanya digunakan untuk menampilkan video asli dan template packaging, blok lainnya mempertahankan bagian utama yang terang. Spesifikasi:
 - Warna: `--stage-bg #141315` / `--stage-card #1E1C1F` / `--stage-line #2A282B` / teks melanjutkan tema gelap `--ink` `--sub` `--muted`; di sistem gelap `--stage-bg` turun lagi ke `#111012`, memastikan tingkatan dengan dasar halaman. Jangan gunakan hitam murni, jangan tambahkan gradien.
 - Konten: Kartu video 9:16 scroll horizontal (radius 14px, border setipis rambut), label kaca mono kiri atas menulis "Platform · Template", kanan bawah menulis durasi; judul 14px terpotong dua baris, satu baris mono di bawah menulis sumber.
 - Dinamis: Kartu hanya memuat loop preview 8 detik sunyi ketika masuk viewport; klik membuka video lengkap dengan suara. Di `prefers-reduced-motion` hanya menampilkan poster, tidak autoplay.
 - Warna: Palet warna video (7 set palet konten) hanya muncul dalam frame video dan satu baris titik warna sample, tidak menyebar ke kontrol UI; aksen UI tetap hanya `--accent`.
 - Hanya output nyata setiap kali, nyatakan sumber video asli; jangan menggambar konsep, jangan mendemonstrasikan kemampuan yang belum dirilis.
- **Ritme halaman utama (2026-10-01)**: Mengacu pada Granola "produk di atas gambar" dan ganti background blok. Layar pertama teks kiri gambar kanan: kiri judul dan unduh, kanan frame video asli ditekan sebagai dasar, di atasnya jendela aplikasi dibangun HTML, loop demo "tempel tautan → pilih platform → satu klik produksi → hitung waktu → video muncul" (`prefers-reduced-motion` langsung menampilkan state akhir). Background blok berganti `--bg` / `--card` (putih) / Stage, tidak menambah warna.
- **Area perbandingan**: "Software editing / AI chat / AutoClip" tiga kolom. Dua kolom pertama adalah ilustrasi desaturasi (timeline, chat bertanya terus), kolom ketiga tinta padat + satu tombol, mengekspresikan "satu klik"; jangan menggambar antarmuka kompetitor, jangan gunakan ilustrasi.
- **Narasi langkah**: Daftar langkah sticky kiri (nomor mono, langkah saat ini `--accent`), panel setiap blok kanan, konten diambil dari pustaka kasus dengan data nyata (klip kandidat, video template, paket publikasi); tanpa teks nyata di paket publikasi menggunakan skeleton bar, jangan tulis teks palsu.
- **Layer seni (Art)**: Materi seni gaya screenprint situs web (`autoclip_intro/assets/art/`, dapat dihasilkan AI, prompt dicatat bersama file): tanda editing, beam halftone, kolase film, dll. motif terkait editing/proyeksi. Tinta hanya diambil dari 7 set palet konten, kertas putih hangat atau kuning lemon; tidak menampilkan teks, orang, dan merek. Hanya untuk kolase layar pertama dan banner, di atasnya tekan `--bg` / `--card` kartu memuat teks dan tombol; jangan buat full-page background, jangan letakkan di belakang teks utama.
- **Bukti angka**: Angka besar menggunakan `Instrument Serif`, satuan Cina dipisah menjadi `<small>` tanpa serif, penjelasan sekunder 14px `--sub`; tabel data menggunakan angka mono + border setipis rambut, baris terbaru menggunakan titik kecil `--accent` menandai. Angka harus berasal dari catatan pengukuran nyata Tiongkok (situs web `data/benchmarks.json`), kondisi tes ditulis di footnote blok yang sama. Durasi tahap menggunakan baris tumpuk horizontal: tahap gradiasi abu-abu, hanya "pilih klip" menggunakan `--accent`.

## Catatan Keputusan
| Tanggal | Keputusan | Alasan |
|------|------|------|
| 2026-05-31 | Sistem desain v1 | Output `/design-consultation`. Arah beberapa iterasi (editor hangat → gaya mainan → ditolak) akhirnya mengunci Dia-style "restrained professional", terang/gelap dual tema, hapus judul besar, kepadatan rendah, satu biru restrained. |
| 2026-09-06 | Redesign situs web menggabungkan sistem yang sama; tambah spec lapisan web | Situs web lama adalah gaya template Tailwind 2025 (gradien ungu, grid ikon berwarna, screenshot lama), terputus dari arah produk. Redesign tidak membuat visual kedua, tetapi membawa token produk apa adanya ke situs web, melengkapi step ukuran display dan ritme blok; hero menggunakan frame produk built kode menggantikan screenshot, tidak akan kedaluwarsa, juga sebagai acuan desain untuk iterasi UI produk berikutnya. Bentuk teknis tetap single file `index.html` + `tokens.css` (GitHub Pages zero build). |
| 2026-09-07 | Redesign layar frekuensi tinggi dalam produk (detail / pengaturan / kartu); tambah primitif App Layer | Produk utama masih terasa "generasi sebelumnya alat AI" yang ditumpuk AntD default: Tag berwarna, kartu bersarang, tombol hijau/merah padat, emoji kategori. Mengacu pada alat desktop "tenang, ruang putih, satu aksen, pengaturan sistematis" seperti Granola / Raycast / Dia, ganti halaman detail, halaman pengaturan, kartu klip/koleksi/proyek dengan primitif asli `frontend/src/ui/`; AntD hanya simpan Select / Form / message. Entrance feedback masuk ke pengaturan dan semua state gagal sesuai spec yang sama. |
| 2026-10-01 | Halaman utama situs web menambah Stage gelap "tampilan video" dan area bukti angka (disetujui maintainer) | Setelah jalur produksi V2, yang paling meyakinkan dari produk adalah video nyata dan angka kecepatan/biaya. Mengacu pada tembok video dan perbandingan template umum produk video sejenis, tetapi mempertahankan bagian utama terang Calm Premium: hanya membuka satu band gelap menampung 9:16 video, membiarkan materi menyediakan warna sendiri; sisanya tetap tipografi dan ruang putih. Jangan ubah seluruh situs ke gelap, jangan perkenalkan aksen kedua. |
| 2026-10-01 | Judul situs web ganti ke serif (termasuk Songtia Cina); tambah lapisan art dan footer besar (disetujui maintainer) | Menyaingi Granola / Anthropic / OpenAI website: judul serif besar + ilustrasi tekstur membuat tata letak restrained memiliki kehangatan dan gaya. AutoClip adalah alat konten, bahan diambil dari editing dan proyeksi (tanda editing, halftone, film), tinta melanjutkan palet konten produk, mencerahkan tetapi tidak memperkenalkan merek kedua. Dalam produk seluruhnya tanpa serif. |
