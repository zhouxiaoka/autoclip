# Publikasi ke Platform Luar Negeri (Upload-Post)

Setelah "Ekspor Publikasi" merender klip menjadi video jadi, sebelumnya hanya bisa mengunduh lalu mengunggah manual. Sekarang di aplikasi adalah halaman yang sama: platform luar negeri lewat
[Upload-Post](https://www.upload-post.com), Bilibili memakai Cookie yang tersimpan di mesin untuk mengunggah konten. Douyin, Xiaohongshu, Kuaishou tidak punya antarmuka unggah konten, tidak akan muncul di pilihan.

- **Pemrosesan video tetap semuanya di lokal**: subtitle, analisis, editing, render video jadi tidak berubah, hanya mp4 akhir yang diunggah ke Upload-Post.
- Upload-Post adalah layanan hosting pihak ketiga (paket gratis punya kuota per bulan, pemakaian lebih banyak berbayar per paket), perlu mendaftar sendiri, menghubungkan akun media sosial, dan membuat API Key.
- Satu permintaan mengirim ke beberapa platform; hasil tiap platform (tautan / kesalahan) dikembalikan asinkron, AutoClip bertanggung jawab untuk polling dan merangkum.

Entri: API (`/api/v1/publish/upload-post/...` dan `/api/v1/publish/bilibili/...`), CLI (`autoclip publish`, saat ini hanya mengirim platform luar negeri), MCP (`publish_clip`).
Mode desktop / Docker / skrip semuanya tersedia. Di aplikasi, isi kunci Upload-Post dan Cookie Bilibili di "Pengaturan → Publikasi", klik "Publikasikan" di klip lalu langsung mencentang.

---

## 1. Persiapan

1. Daftarkan di [app.upload-post.com](https://app.upload-post.com), buat satu profile (misalnya `main`) di **Manage Users**,
   hubungkan akun media sosial yang akan dikirim ke profile ini.
2. Buat satu key di **API Keys**.
3. Beri tahu AutoClip (pilih satu dari tiga, variabel lingkungan prioritas tertinggi):

| Cara | Pelaksanaan |
|---|---|
| Variabel lingkungan (Docker / skrip) | Isi `UPLOAD_POST_API_KEY=…`, `UPLOAD_POST_USER=main` di `.env` (`docker-compose.yml` sudah meneruskan) |
| CLI | `autoclip publish --api-key <key> --user main --save` (terlebih dahulu memverifikasi key, lalu menulis ke `<direktori data>/upload_post.json`, izin 0600) |
| API | `PUT /api/v1/publish/upload-post/config` `{"api_key": "…", "user": "main"}` (juga terlebih dahulu memverifikasi) |

Periksa apakah siap, platform apa saja yang terhubung profile:

```bash
autoclip publish --list-profiles
# ● main          tiktok, youtube, instagram
#   brand         linkedin
```

---

## 2. CLI

```bash
# Kirim klip nomor 2 ke TikTok + YouTube Shorts (otomatis render preset 9:16 shorts, ≤ 60 dtk), dan tunggu hasil
autoclip publish <project_id> --clip 2 --platform tiktok --platform youtube --wait

# Beberapa klip, preset dan profile tertentu, judul kustom
autoclip publish <project_id> --clip 2 --clip 5 --platform instagram --preset douyin --user brand --title "Segmen paling menarik minggu ini"

# Platform layar horizontal tidak dipotong
autoclip publish <project_id> --clip 3 --platform linkedin,x --preset original --description "Wawancara lengkap di beranda"

# Coba kirim privat dulu: field khusus platform diteruskan dengan --extra key=value (nama field lihat dokumen Upload-Post)
autoclip publish <project_id> --clip 2 --platform tiktok --extra privacy_level=SELF_ONLY
autoclip publish <project_id> --clip 2 --platform youtube --extra privacyStatus=unlisted

# Publikasi terjadwal
autoclip publish <project_id> --clip 2 --platform tiktok --schedule 2026-10-01T09:00:00 --timezone Asia/Shanghai

# Cek hasil (request_id yang dicetak saat submit)
autoclip publish --status <request_id>
autoclip publish --status <request_id> --wait

# Untuk skrip / agen
autoclip publish <project_id> --clip 2 --platform tiktok --wait --json
```

Konvensi:
- Tanpa `--clip` akan mengirim **seluruh** klip di proyek, perlu `--yes` untuk konfirmasi.
- Tanpa `--preset`: selama platform punya tiktok / instagram / youtube / facebook / threads / pinterest salah satunya, pakai `shorts` (crop 9:16, dipotong 60 detik), selain itu `original` (re-encoding gambar asli).
  Video jadi dengan parameter sama akan memakai ulang cache "Ekspor Publikasi", tidak akan dirender berulang.
- Judul default mengambil judul klip; YouTube wajib punya judul. `--description` hanya dipakai YouTube / LinkedIn / Facebook / Pinterest.
- Kode keluar: `0` submit sukses (saat `--wait` seluruh platform sukses) · `1` ada platform gagal · `2` kesalahan parameter / konfigurasi.
- `--wait` memeriksa tiap 10 detik, default maksimal menunggu 600 detik (`--timeout`).
- Tiap submit meninggalkan catatan di `<direktori proyek>/output/publish/<request_id>.json`, saat cek status akan diperbarui ke dalamnya.

Output `--json` (cuplikan):

```json
{
  "ok": true,
  "published": [
    {
      "ok": true,
      "request_id": "7b2c2f5e-…",
      "clip_id": "2",
      "platforms": ["tiktok", "youtube"],
      "user": "main",
      "title": "Mengapa memilih local-first",
      "preset": "shorts",
      "path": "…/output/exports/2_shorts.mp4",
      "status": "completed",
      "results": [
        {"platform": "tiktok", "success": true, "url": "https://www.tiktok.com/@…/video/…"},
        {"platform": "youtube", "success": true, "url": "https://youtube.com/shorts/…"}
      ]
    }
  ]
}
```

---

## 3. API

| Metode | Jalur | Penjelasan |
|---|---|---|
| `GET` | `/api/v1/publish/upload-post/config` | Apakah sudah dikonfigurasi, key disamarkan, profile default, daftar platform yang didukung |
| `PUT` | `/api/v1/publish/upload-post/config` | `{api_key?, user?}`; saat mengirim key, terlebih dahulu diverifikasi ke Upload-Post, jika tidak valid mengembalikan 401 dan tidak menimpa key lama |
| `DELETE` | `/api/v1/publish/upload-post/config` | Menghapus konfigurasi yang tersimpan di lokal (variabel lingkungan tidak terpengaruh) |
| `GET` | `/api/v1/publish/upload-post/profiles` | Daftar profile dan platform yang masing-masing terhubung |
| `POST` | `/api/v1/publish/upload-post/{project_id}/clips/{clip_id}` | Submit publikasi, mengembalikan `job_id` (di belakang layar, terlebih dahulu mengekspor lalu mengunggah) |
| `GET` | `/api/v1/publish/upload-post/jobs/{job_id}` | Status tugas lokal: `queued / running / submitted / failed`; setelah `submitted` disertai `request_id` dan `remote` (hasil tiap platform) |
| `GET` | `/api/v1/publish/upload-post/requests/{request_id}` | Langsung cek Upload-Post berdasarkan request_id |
| `GET` | `/api/v1/publish/upload-post/{project_id}/records` | Catatan publikasi yang pernah disubmit proyek ini |

Body permintaan publikasi:

```json
{
  "platforms": ["tiktok", "youtube"],
  "user": "main",
  "preset": "shorts",
  "title": "Opsional, default judul klip",
  "description": "Opsional",
  "subtitles": true,
  "title_card": true,
  "scheduled_date": "2026-10-01T09:00:00",
  "timezone": "Asia/Shanghai",
  "extra": {"privacy_level": "SELF_ONLY", "privacyStatus": "unlisted"}
}
```

Frontend hanya perlu polling `jobs/{job_id}`: berakhir saat `status=submitted` dan `remote.final=true`, di `remote.results[]` tiap platform punya
`success / url / error / skipped`. `skipped=true` berarti profile itu tidak menghubungkan platform ini, tidak dihitung gagal.

---

## 4. MCP

| Alat | Penjelasan |
|---|---|
| `list_publish_profiles()` | Apakah konfigurasi siap + daftar profile; saat agen tidak tahu `user` apa yang harus diisi, panggil dulu |
| `publish_clip(project_id, clip_id, platforms, user?, preset?, title?, description?, subtitles?, title_card?, scheduled_date?, timezone?, extra?)` | Ekspor + submit, mengembalikan `request_id` |
| `get_publish_status(request_id, project_id?)` | Hasil tiap platform; `final=true` adalah status akhir |

`skills/autoclip/SKILL.md` punya konvensi penggunaan untuk agen (coba kirim privat terlebih dahulu, jangan mengirim seluruh klip sekaligus, dsb.).

---

## 5. Masalah Umum

- **401 / Invalid or expired token**: key salah disalin atau sudah dihapus di backend Upload-Post. Simpan ulang dengan `autoclip publish --api-key <key baru> --save`.
- **Tidak ada profile yang ditentukan**: `--user` atau `UPLOAD_POST_USER`; lihat yang mana saja dengan `--list-profiles`.
- **Platform tertentu `skipped`**: profile tidak menghubungkan platform ini, hubungkan di Manage Users.
- **Hasil TikTok membawa `fallback_to_inbox`**: publikasi sukses, tetapi karena TikTok mencapai batas pengguna aktif harian, masuk ke draf inbox, perlu dipublikasikan manual di aplikasi TikTok;
  detail lihat dokumen Upload-Post *reached_active_user_cap*.
- **`tiktok_privacy_unavailable`**: akun ini tidak punya `privacy_level` yang diminta (akun privat tidak punya `PUBLIC_TO_EVERYONE`), ganti atau jangan kirim.
- **Video jadi lebih dari 60 detik dipotong**: preset `shorts` punya batas 60 detik, layar horizontal atau konten panjang pakai `--preset douyin` (tidak dipotong) atau `original`.
- **Ekspor gagal / tidak ada font bahasa Tionghoa**: sama dengan "Ekspor Publikasi", lihat `docs/QUALITY_AND_PUBLISH_PLAN.md`; `--no-title` dapat melewati kartu judul.

## 6. Cara Memakai di Aplikasi

1. **Pengaturan → Publikasi**: akun luar negeri dan Bilibili di halaman yang sama. Tempel API Key, saat menyimpan terlebih dahulu diverifikasi ke Upload-Post, lalu pilih profile default. Bilibili tempel Cookie dari header permintaan browser (membutuhkan `SESSDATA`, `bili_jct`, `DedeUserID`), saat menyimpan memverifikasi status login ke Bilibili. Kunci ditulis di `upload_post.json` di direktori data mesin, Cookie ditulis di `bilibili.json`, izin keduanya 0600, tidak masuk repositori. Variabel lingkungan `UPLOAD_POST_API_KEY`, `BILIBILI_COOKIE` lebih diutamakan daripada file.
2. Klik **Publikasikan** di klip. Halaman ini hanya melakukan beberapa hal: kirim sekarang atau pilih waktu, centang akun yang terhubung (termasuk Bilibili), cakupan visibilitas default "hanya sendiri". Jika ada akun layar vertikal, dirender 9:16; jika hanya mengirim Bilibili, mengikuti layar horizontal; jika hanya akun luar negeri layar horizontal, mengikuti gambar asli. Sekali bisa mengirim bersama, aspek rasio dirender terpisah per tujuan. Jika judul tidak diisi, pakai judul klip. Di halaman yang sama juga bisa hanya mengunduh video jadi. Penjadwalan Bilibili harus lebih dari dua jam dari sekarang. Bilibili mengutamakan sampul desain, jika gagal mengambil frame, sampul gagal tidak menghalangi pengunggahan.
3. Kirim sekarang akan terlebih dahulu render video jadi lalu menunggu hasil tiap platform. Terjadwal akan diserahkan ke Upload-Post setelah video jadi diunggah, baru dikirim saat waktunya tiba, saat itu aplikasi boleh ditutup. **Publikasikan** di halaman proyek bisa melihat catatan-catatan ini, juga bisa diganti kalender bulanan; jadwal yang belum dikirim bisa dibatalkan. **Jadwalkan minggu ini** mengisi klip yang belum dikirim ke Senin, Rabu, Jumat 09:00 berdasarkan skor, baru disubmit setelah dikonfirmasi. Jangan tutup jendela selama render video jadi.

Sebelum membuat minor version, lakukan satu kali coba kirim privat riil dengan kunci mesin:

```bash
export UPLOAD_POST_API_KEY=…
export UPLOAD_POST_USER=main          # Opsional
export UPLOAD_POST_PLATFORM=youtube   # atau tiktok
export BILIBILI_COOKIE='SESSDATA=…; bili_jct=…; DedeUserID=…'
python3 scripts/verify_live_publish.py
```

Skrip akan menghasilkan cuplikan tes 3 detik: YouTube memakai `privacyStatus=private`, TikTok memakai `SELF_ONLY`, Bilibili memakai `is_only_self`. Tidak mencetak kunci.

CLI, MCP, API tetap tersedia, lihat di atas.

## 7. Pengecekan Klien

Klien publikasi ditulis ulang mengikuti dokumen publik 2026-09, dan empat alamat online (unggah, verifikasi key, daftar profile, kueri status) sudah diuji dengan key tidak valid. Semuanya mengembalikan HTTP 401, isinya `Invalid API key`, header autentikasi `Authorization: Apikey <key>`.

Hal yang berbeda dari implementasi awal:

- Hanya akun yang membawa `display_name` / `username` / `handle` yang dianggap terhubung. Akun `reauth_required` tidak dipakai untuk mengirim, antarmuka memberi tahu untuk menghubungkan ulang di Upload-Post.
- Reddit saat ini akan mengembalikan `reddit_unavailable`, langsung ditolak, tidak dikirim.
- Judul YouTube lebih dari 100 karakter hanya memendekkan `youtube_title`, platform lain tetap memakai judul lengkap.
- Antarmuka memeriksa status tiap 10 detik setelah video jadi disubmit (saran dokumen untuk `processing`). Tugas lokal ditulis di `publish_jobs/` di direktori data, setelah proses mulai ulang tetap bisa melanjutkan pemeriksaan.
- Platform yang dapat dikirim mengikuti `VideoPlatformEnum` OpenAPI: `x`, bukan `twitter` di contoh. `mastodon` / `wordpress` muncul di contoh halaman unggah, tetapi tidak ada di enumerasi video, tidak dikirim. Memasukkan `twitter` akan diubah menjadi `x`.

Rujukan: [Unggah video](https://docs.upload-post.com/api/upload-video) · [Kueri status](https://docs.upload-post.com/api/upload-status) · [profile](https://docs.upload-post.com/api/user-profiles).
