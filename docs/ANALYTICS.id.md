# Sistem Analytics AutoClip (Historis)

> **2026-10-14**: Halaman ini dan [ANALYTICS_V2.md](ANALYTICS_V2.md) adalah dokumentasi historis, bukan acuan lagi. Spesifikasi terkini ada di [analytics/TRACKING_PLAN.md](analytics/TRACKING_PLAN.md) dan [analytics/event_inventory.json](analytics/event_inventory.json). Bintang utama bukan `clips_exported`. Teks asli di bawah hanya untuk referensi dashboard 1.3.x.

> Alat: **PostHog** (wilayah AS, `https://us.i.posthog.com`)
> Prinsip (lihat `ROADMAP.md` Fase 0): **Anonim · Dapat ditutup · Buffer lokal**. Tidak mengumpulkan PII, konten video, teks subtitle, atau API key plaintext.

## 1. Kerangka Metrik

| Lapisan | Metrik | Sumber Data |
|------|------|---------|
| 🌟 Bintang Utama | Jumlah pengguna mingguan yang berhasil menghasilkan video | `clips_exported` |
| Akuisisi | Jumlah unduhan / jumlah instalasi | Halaman unduh / `app_installed` |
| Aktivasi | Konversi impor→produksi, waktu produksi pertama | Event funnel |
| Retensi | D1/D7/D30, aktif mingguan | `app_opened` (otomatis dihitung PostHog) |
| Partisipasi | Rata-rata video per pengguna, penetrasi fitur | Event tiap fitur |
| Siap Monetisasi | Distribusi model, tingkat konfigurasi key, tingkat kegagalan | `api_key_configured` / `processing_failed` |

## 2. Funnel Inti

```
Unduh .dmg → app_installed → video_imported → clips_exported(★Aktivasi) → Kunjungan ulang (Retensi)
```

## 3. Kamus Event

Spesifikasi penamaan: `objek_aksi`, snake_case. Kode seragam melalui `src/analytics/events.ts`, otomatis no-op ketika key belum dikonfigurasi atau pengguna menutup.

### Siklus Hidup (`src/analytics/lifecycle.ts`)
| Event | Pemicu | Atribut |
|------|------|------|
| `app_installed` | Pertama kali perangkat dinyalakan | `version, os, arch` |
| `app_opened` | Setiap kali aplikasi dibuka | `version, session_number` |
| `app_updated` | Perubahan versi | `from_version, to_version` |

### Funnel Aktivasi
| Event | Lokasi Pemicu | Atribut |
|------|------|------|
| `video_imported` | `api.ts` `uploadFiles` / `createDownloadTask` / `createYouTubeDownloadTask` | `source(unduh/url), fileType, sizeBytes` |
| `clips_exported` ★ | `api.ts` `downloadVideo` | `clipCount, exportType(clip/koleksi/proyek)` |

### Konfigurasi
| Event | Lokasi Pemicu | Atribut |
|------|------|------|
| `api_key_configured` | Setelah berhasil menyimpan di `SettingsPage` | `provider, hasKey` (**tidak mengirim plaintext**) |

### Error
| Event | Lokasi Pemicu | Atribut |
|------|------|------|
| `processing_failed` | `api.ts` catch impor/ekspor | `stage(imp/ekspor/...), code, message` |

> Crash/stack trace diserahkan ke **Sentry** (`frontend/src/desktop/sentry.ts`, `backend/core/sentry_setup.py`), PostHog hanya mencatat kegagalan bisnis. Panduan integrasi lihat `docs/UPDATES_AND_SENTRY.md`.

## 4. Atribut Global (Super Properties)

Membawa secara otomatis setiap event, terdaftar di `trackLaunch()` dalam `lifecycle.ts`:
`app_version` (Tauri `getVersion()`) · `os` · `arch` · `app_locale`.

## 5. Model Identitas

- Sekarang: ID perangkat anonim (otomatis PostHog, `localStorage` persisten).
- Fase 1 setelah akun online: Login `identifyUser(userId)`, logout `resetUser()` (`src/analytics/posthog.ts` sudah disiapkan).

## 6. Jumlah Unduhan (Luar App)

Dalam app menggunakan `app_installed` sebagai jumlah instalasi. Jika ada website, tambahkan snippet PostHog untuk mencatat `download_clicked`, membentuk funnel lengkap "landing page → unduh → instal".

## 7. Privasi / Kepatuhan

- Halaman pengaturan → Pengaturan aplikasi → Saklar **Privasi dan Data** (`setAnalyticsEnabled`), status persisten, berlaku setelah restart.
- Default tutup layar, tidak mengumpulkan PII, key hanya mencatat `hasKey`.
- Sebelum peluncuran perlu **Kebijakan Privasi** (persyaratan "Undang-undang Perlindungan Informasi Pribadi").

## 8. Konfigurasi

Variabel lingkungan (`frontend/.env.local`, sudah gitignore):
```
VITE_PUBLIC_POSTHOG_KEY=phc_xxx
VITE_PUBLIC_POSTHOG_HOST=https://us.i.posthog.com
```
Saat default, seluruh proses pencatatan no-op. Template lihat `frontend/.env.example`.

Sentry DSN (juga dapat dimasukkan ke nilai publik frontend):
```
VITE_PUBLIC_SENTRY_DSN=https://...@....ingest.sentry.io/...
```

## 9. Langkah Menambah Event Baru

1. Tambah konstanta + fungsi bertipe di `AnalyticsEvent` dalam `events.ts`.
2. Import dan panggil di titik panggilan (lebih baik letakkan di lapisan terpusat seperti `services/api.ts`).
3. Perbarui kamus event dalam file ini.
