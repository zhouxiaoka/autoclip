# 🚀 Panduan Build Desktop AutoClip

Klien desktop hanya memiliki **satu** rute build: python-build-standalone (PBS). Ini memasukkan runtime Python portabel,
sumber backend, dan ffmpeg/ffprobe statis ke dalam `.app`, mesin pengguna **tidak perlu menginstal Python atau ffmpeg** terlebih dahulu.

> Rute PyInstaller / prepare_resources (serta 6+ workflow CI terkait) belum pernah berhasil menghasilkan paket yang dapat digunakan, telah dihapus.

## Build Lokal (macOS Apple Silicon)

```bash
./scripts/build_macos_arm.sh
```

Hasil:
```
src-tauri/target/release/bundle/macos/
├── AutoClip Desktop.app                    # Paket aplikasi (~550M)
└── AutoClip Desktop_1.0.0_aarch64.dmg      # Paket DMG (~260M)
```

Lihat [`scripts/README.md`](scripts/README.md) untuk penjelasan setiap langkah skrip.

### Dependensi Pra

| Alat | Versi | Keterangan |
|------|------|------|
| Node.js | 18+ | Build frontend |
| Rust | stable | Dengan target `aarch64-apple-darwin` |
| cargo-tauri | 2.x | `cargo install tauri-cli` |

Sistem **tidak perlu** menginstal Python / ffmpeg terlebih dahulu — skrip menyertakan versi portabel (unduh pertama kali dan cache ke `build/`).

## CI / Rilis (GitHub Actions)

`.github/workflows/desktop-build.yml` menjalankan `build_macos_arm.sh` yang sama:

```bash
# Picu manual: halaman repositori → Actions → "Desktop Build (macOS arm64)" → Run workflow

# Atau trigger dengan tag, dan otomatis memasang DMG ke GitHub Release:
git tag v1.0.0
git push origin v1.0.0
```

## Instalasi dan Pertama Kali Menjalankan

DMG ditandatangani ad-hoc (belum di-notarisasi Apple), jadi:

1. Buka DMG, seret `AutoClip Desktop` ke Applications
2. **Pertama kali klik kanan aplikasi → pilih "Buka"** untuk melewati Gatekeeper
3. Backend akan otomatis dimulai dan membuat direktori data di `~/Library/Application Support/AutoClip`

## Pemecahan Masalah

Jalankan app di command line untuk melihat output backend:
```bash
'/Applications/AutoClip Desktop.app/Contents/MacOS/autoclip-desktop'
```
Seharusnya terlihat `Backend started on port: XXXXX` dan `Application startup complete`.

| Gejala | penelusuran |
|------|------|
| `ModuleNotFoundError: No module named 'X'` | Tambahkan `X` ke `requirements.txt` dan build ulang (pemeriksaan dependensi saat build seharusnya sudah menangkap, seharusnya tidak terjadi)|
| Jendela layar hitam | Frontend tidak ter-mount, lihat konsol WebView; biasanya masalah build/resource |
| Pemrosesan video gagal | Konfirmasi `Contents/Resources/resources/ffmpeg/{ffmpeg,ffprobe}` ada dan dapat dieksekusi |
| Build gagal ingin mulai ulang | `rm -rf src-tauri/target build/pbs-cache build/ffmpeg-cache` lalu jalankan ulang (akan mengunduh ulang)|

## Keterbatasan yang Diketahui

- Hanya Apple Silicon (arm64), belum ada paket Intel / Windows / Linux
- Ditandatangani ad-hoc, belum di-notarisasi, pertama kali perlu klik kanan buka
