# Menghubungkan opencode CLI (AutoClip MCP)

[opencode](https://opencode.ai) adalah agent AI di terminal. Setelah menghubungkan AutoClip sebagai local MCP server,
memberikan path video di opencode akan memicu AutoClip memproduksi video—memotong highlight, melihat hasil, mengekspor 9:16, dan memublikasikan ke platform,
tanpa perlu menyusun parameter `autoclip` secara manual.

| Yang ingin dilakukan | Cara melakukannya |
|---|---|
| Hubungkan dalam satu perintah (direkomendasikan) | `autoclip mcp install opencode` |
| Tulis ke satu proyek | `autoclip mcp install opencode --scope project --dir <direktori-proyek>` |
| Hanya tampilkan potongan konfigurasi, tanpa mengubah file | `autoclip mcp install opencode --print` |
| Konfigurasi yang ada memiliki komentar dan perlu ditulis ulang | Tambahkan `--force` (akan membuat cadangan sebagai `opencode.json.bak` terlebih dahulu) |

## 1. Persyaratan

- AutoClip CLI sudah terpasang (MCP server dan CLI memiliki sumber yang sama): `pip install -r requirements.txt && pip install -e .`,
  lihat [Panduan CLI / MCP](CLI_AND_MCP.md) bagian 1; tidak harus memasang paket, bisa juga menggunakan `python -m backend.mcp_server` dari repository
- `ffmpeg` ada di PATH dan model bisa terhubung: periksa dengan `autoclip doctor` (key cloud, atau Ollama / LM Studio lokal)
- opencode sudah terpasang (`opencode --version`)

## 2. Hubungkan dengan satu perintah

```bash
autoclip mcp install opencode
# ✓ Telah ditulis ke ~/.config/opencode/opencode.json (Windows: %USERPROFILE%\.config\opencode\opencode.json)
```

Perintah ini melakukan:

- Mengeksplorasi perintah startup berdasarkan urutan `autoclip` → `autoclip-mcp` → `python -m backend.mcp_server` (hasil ada di `entry` yang dicetak)
- Menulis `mcp.autoclip` **ke dalam konfigurasi yang ada** (`type: local`), menjaga kunci lain apa adanya; membuat cadangan `opencode.json.bak` jika file sudah ada
- Pemasangan ulang **tidak kehilangan bidang kustom di entri yang nama sama**: memperbarui `type` / `command`; saat fallback modul menyegarkan `cwd`,
  dan meletakkan path instalasi saat ini di depan `PYTHONPATH`, menjaga path modul lain, variabel lingkungan, `timeout`, dan `enabled=false` (yang terakhir akan menampilkan peringatan)
- Mengutamakan konfigurasi yang sudah ada: hanya jika `opencode.jsonc` ada, tulis itu; ketika `opencode.json` dan `opencode.jsonc` ada bersamaan dan jsonc sudah memiliki bagian `mcp`,
  **tolak sebelum menulis** (jsonc menimpa json, menghindari "penulisan berhasil tetapi memuat konfigurasi lama")
- Saat konfigurasi memiliki komentar / koma trailing (JSONC, didukung opencode), file **tidak diubah secara default**, hanya mencetak potongan; tambahkan `--force` untuk membuat cadangan dan menulis ulang sebagai JSON murni

| Parameter | Fungsi |
|---|---|
| `--scope global` (default) | Konfigurasi global `~/.config/opencode/opencode.json` |
| `--scope project --dir <direktori>` | Hanya berlaku di proyek ini: `<direktori>/opencode.json` |
| `--name <nama>` | Nama layanan di konfigurasi (default `autoclip`; tool di opencode akan memiliki awalan `autoclip_`) |
| `--print` / `--json` | Hanya cetak potongan /keluaran laporan yang dapat dibaca mesin |

Variabel lingkungan: jika `OPENCODE_CONFIG` diatur, tulis secara ketat ke file yang ditunjuknya, tidak mengubah `.jsonc` di direktori yang sama; jika `XDG_CONFIG_HOME` diatur, gunakan `$XDG_CONFIG_HOME/opencode/opencode.json`.

## 3. Konfigurasi manual

`opencode.json` (atau `opencode.jsonc`):

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "autoclip": {
      "type": "local",
      "command": ["C:\\Users\\<kamu>\\autoclip\\venv\\Scripts\\autoclip.exe", "mcp"],
      "enabled": true
    }
  }
}
```

- macOS / Linux: `"command": ["/path/to/autoclip/venv/bin/autoclip", "mcp"]`
- Tidak memasang paket (berjalan dari repository): `"command": ["<path absolut python>", "-m", "backend.mcp_server"], "cwd": "<direktori-root-repository>", "environment": {"PYTHONPATH": "<direktori-root-repository>"}`

opencode akan menggabungkan konfigurasi dari beberapa sumber (global + proyek), server dengan nama yang sama di proyek menimpa yang global.

## 4. Memproduksi video di opencode

Mulai ulang opencode (atau buka sesi baru) agar memuat MCP, lalu langsung ucapkan:

```text
Potong D:\Videos\lecture.mp4                              # Gunakan model yang dikonfigurasi di aplikasi desktop
Potong C:\Users\me\Downloads\podcast.mp4, pakai ollama    # Model lokal, tanpa key
Ekspor potongan ke 2 menjadi Shorts dari proyek tadi
```

opencode akan memanggil `check_environment`, lalu `clip_video` (video panjang menggunakan `start_clip_job` + polling `get_job_status`),
dan menyusun hasil berdasarkan **skor · rentang waktu · judul** untukmu. Produk berbagi direktori data yang sama dengan aplikasi desktop, dapat dilihat langsung di beranda desktop.

## 5. Agent skill (opsional, direkomendasikan)

`skills/autoclip/SKILL.md` mengajarkan agent kapan menggunakan tool mana, cara mengatur `min_score`, dan cara menampilkan hasil:

```bash
cp -r skills/autoclip ~/.config/opencode/skills/autoclip   # Global (Windows letakkan di %USERPROFILE%\.config\opencode\skills\)
```

Hanya berlaku di satu proyek, letakkan di `.opencode/skills/autoclip/`. opencode juga membaca `~/.claude/skills/`, yang sudah dipasang Claude Code tidak perlu dipasang ulang.

## 6. Pemecahan Masalah

| Gejala | Penanganan |
|---|---|
| Tool `autoclip` tidak ada di opencode | Konfirmasi path file target dengan `--print`; simpan hanya satu `opencode.json` / `.jsonc` di direktori yang sama; coba lagi di sesi baru |
| Error "jsonc sudah memiliki bagian mcp" | `opencode.jsonc` menimpa `opencode.json`: simpan hanya satu konfigurasi, atau gabungkan potongan secara manual ke jsonc |
| Tool dapat terdaftar tetapi error saat dipanggil | Jalankan `autoclip doctor` di terminal dulu: kemungkinan ffmpeg tidak ada di PATH, Whisper belum terpasang (lewati dengan `srt_path`), atau model tanpa key |
| Jumlah klip = 0 | Minta opencode mencoba lagi dengan `min_score=0.5`; musik murni / video tanpa percakapan tidak cocok untuk dipotong highlight |
| Produksi pertama sangat lambat | Transkripsi Whisper lokal pertama kali perlu mengunduh model; jika sudah ada SRT, masukkan, atau gunakan `ollama` |
| Protokol MCP terkontaminasi log | AutoClip telah menyisihkan stdout untuk protokol (print masuk stderr); saat membungkus script sendiri, jangan cetak log ke stdout |

Lihat juga: [Penjelasan lengkap CLI / MCP](CLI_AND_MCP.md) · [Dokumentasi MCP opencode](https://opencode.ai/docs/mcp-servers/) · [Dokumentasi skills opencode](https://opencode.ai/docs/skills/)
