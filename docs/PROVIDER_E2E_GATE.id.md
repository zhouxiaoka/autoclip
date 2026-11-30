# Gerbang End-to-End Penyedia Pra-Rilis

> **Penerimaan beku:** fail-closed sudah dicocokkan di verify live (Actions `38514864277`). Gemini default `gemini-3.5-flash-lite` sudah lulus. Satu probe 88API (Actions `38516691310`, `https://api.88api.ai/v1` + `deepseek-v4-flash`) sudah lulus. Rilis penuh tetap harus melalui live berjenjang, **jangan hanya mengandalkan satu probe ini untuk meloloskan**. Suite mock itu sendiri masih dapat dipakai menahan regresi.

Sejak 1.5.7, Desktop Build harus lulus [`.github/workflows/provider-e2e-gate.yml`](../.github/workflows/provider-e2e-gate.yml) setelah `candidate-gate`, sebelum Release Acceptance. Ia menjalankan desktop backend tanpa antarmuka (`backend.desktop_main`) di Linux, menjalankan "impor → produksi otomatis" lewat Studio HTTP, tanpa membuka UI.

Workflow yang sama juga dapat dipicu sendiri (PR / push cabang / tag kandidat / cron malam / `workflow_dispatch`). **PR dari fork tidak menjalankan gerbang ini sama sekali**, menghindari paparan kunci environment ke repositori eksternal.

## Berjenjang: Siapa yang Menjalankan Penyedia Nyata

| Pemicu | Menjalankan Apa | Penyedia Nyata |
| --- | --- | --- |
| PR, push cabang fitur, Desktop Build tanpa tag | Hanya mock | Tidak memanggil |
| `17 18 * * *` malam | `nightly`: DeepSeek + Gemini tier gratis/rendah harga, 2–3 materi pendek (dialokasikan berputar per minggu ISO) | Hanya dua penyedia ini |
| Tag kandidat / `workflow_dispatch` dengan `full=true` | `prerelease`: 10 materi dibagi ke 5 penyedia, masing-masing 2; pasangan berputar per minggu ISO | Kelima penyedia dijalankan saat kunci lengkap |
| `workflow_dispatch` dengan `include_live=true` (default) | Skala `nightly` | DeepSeek + Gemini |
| `workflow_dispatch` dengan `live_mode=verify` | Subset malam + 88API / DashScope / Infistar masing-masing 1 kasus sukses minimum | Kelima penyedia masing-masing minimal diuji sekali |
| `workflow_dispatch` dengan `live_mode=api88` | Hanya 1 probe `talk_zh` 88API | Hanya penyedia ini |

**PR / push tidak pernah menyentuh penyedia nyata.** Saat `*_MODEL` hilang, pakai model live default dari [`matrix.py`](../scripts/provider_e2e/matrix.py), tidak terpengaruh model default katalog produk, tidak dilewati. Saat satu penyedia pun belum dikonfigurasi kunci, job live mencatat `skipped` dan ditulis ke ringkasan, workflow tidak gagal.

## Sumber Data Matriks

Alamat live chat dan model cadangan mengacu pada `LIVE_PROVIDERS` di [`matrix.py`](../scripts/provider_e2e/matrix.py), **jangan menulis default live gerbang ke JSON produk**. Di katalog produk, default Gemini adalah `gemini-3.8-flash`, alamatnya `https://generativelanguage.googleapis.com/v1beta` (untuk `/models` native); live produksi memakai akar kompatibel OpenAI `…/v1beta/openai`. Default live DashScope adalah `qwen-plus`. Saat `backend/presets/provider_presets.json` ada, hanya nama tampilan dan input alamat chat yang dibaca, mempertahankan model live default; alamat chat tetap dilengkapi lewat `locked_chat_url`. Dapat memakai `AUTOCLIP_PROVIDER_PRESETS` menunjuk ke JSON lain. `*_MODEL` tetap dapat menimpa model. Log, laporan, dan pustaka kasus terus disamarkan, tidak mencetak kunci.

## Penilaian

| Kombinasi | Gerbang |
| --- | --- |
| Mock harus sukses (naskah bicara, wawancara, podcast Inggris, bersubtitle, layar vertikal, gim, olahraga, musik murni) | Laju sukses **kali itu** ≥ 95%. Saat 8 materi, semuanya harus lulus. |
| Harus diintersepsi (terlalu pendek, tanpa track suara) | 100% diintersepsi sebelum mulai, medan kontrak `billable_calls_before_failure = 0` (dihitung dari `llm_usage.jsonl`) |
| Injeksi gangguan (mock lokal: 429 + `Retry-After`, 503, putus koneksi, matikan backend di tengah) | Tipe harapan pakai [`UpstreamErrorType`](SUCCESS_RATE_CONTRACT.md): `rate_limited` / `upstream_unavailable` / `connection` (semuanya dapat diulang, produksi setelah backoff). Mematikan backend bukan error upstream, setelah mulai ulang harus jatuh jadi `service_restarted`. Tidak ada pergantian penyedia otomatis. |
| Live harus sukses | **fail-closed.** Gagal satu penyedia mana pun, laporan hilang / laporan kosong / tidak dapat diurai, atau jumlah aktual kurang dari matriks rencana, job `provider-e2e` bernama harus merah. Jendela bergulir (5 terakhir pustaka kasus, ≥ 95% setelah 20 sampel harus sukses lengkap) adalah gerbang tambahan, sampel tak cukup tidak boleh menilai gagal kali itu jadi hijau. Gagal keras sekali (tipe `UpstreamErrorType` tak dapat diulang atau gagal produk) menghentikan kasus sisa penyedia itu. |

Produknya adalah artifact `provider-e2e-report` dan `provider-e2e-cases` (`report.json` / `report.md` / `cases.jsonl`), tanpa kunci, isi pengguna, teks penuh subtitle, atau URL lengkap (hanya host yang dipertahankan).

## Dua Suite

**Mock (wajib dijalankan, tidak berbiaya)**
Layanan kompatibel OpenAI lokal menjawab outline / timeline / penilaian / judul. Materi dihasilkan `ffmpeg` lavfi di tempat (±70 detik, dengan SRT), ukuran kecil, dapat didistribusikan ulang. Dua yang harus diintersepsi tidak membawa SRT.

**Penyedia Nyata (hanya dijalankan saat ada kunci, dan hanya pada pemicu yang diizinkan tabel di atas)**
88API, DeepSeek, Gemini, DashScope (Alibaba Cloud Bailian), Infistar. Kunci hanya dibaca dari GitHub Environment `provider-e2e`. Kuota habis atau gagal produk akan gagal, dan dibedakan di laporan lewat kode error / `error_class`.

Tautan Bilibili / YouTube diterima terpisah, tidak dihitung ke gerbang ini.

## Konfigurasi Environment dan Kunci

1. Settings repositori → Environments → buat baru `provider-e2e`.
2. Deployment branches: hanya izinkan `main` dan tag `v*`. Cron malam dan `workflow_dispatch` juga harus dapat dideploy ke environment itu; jangan menambah required reviewers pada repositori yang belum dikonfigurasi kunci, selain itu Desktop Build akan berhenti di persetujuan.
3. Environment secrets (jangan ditulis ke Secrets repositori, kecuali Anda paham risiko fork):

| Secret | Kegunaan |
| --- | --- |
| `API88_API_KEY` | token CI khusus 88API, tetapkan batas kuota dan batasi model. Alamat dibaca dari JSON preset (gerbang sudah diverifikasi `https://api.88api.ai/v1`); tanpa JSON pakai default `matrix.py` |
| `API88_MODEL` | Opsional. Saat tidak disetel, pakai model default JSON preset; jika baris itu kosong, mundur ke `deepseek-v4-flash` |
| `DEEPSEEK_API_KEY` | kunci proyek independen DeepSeek resmi |
| `DEEPSEEK_MODEL` | Opsional, default `deepseek-flash` |
| `GEMINI_API_KEY` | kunci proyek independen Gemini (malam memakai tier gratis) |
| `GEMINI_MODEL` | Opsional. Saat tidak disetel, pakai model default JSON preset (katalog produk `gemini-3.8-flash`); tanpa JSON, gerbang mundur ke `gemini-3.5-flash-lite` yang sudah diverifikasi. Alamat chat ditetapkan `…/v1beta/openai`, jangan memakai alamat katalog produk yang kehilangan `/openai`. Jangan lagi memakai `gemini-2.0-flash` / `gemini-2.0-flash-lite` yang sudah ditarik |
| `DASHSCOPE_API_KEY` | Alibaba Cloud Bailian / DashScope. Alamat `https://dashscope.aliyuncs.com/compatible-mode/v1` |
| `DASHSCOPE_MODEL` | Opsional, default `qwen-plus` |
| `INFISTAR_API_KEY` | Infistar. Alamat `https://infistar.ai/v1` |
| `INFISTAR_MODEL` | Opsional, default `gpt-4o-mini` |

Harness hanya membaca variabel lingkungan. Log dan artifact akan menyamarkan `sk-` / `Bearer` / `api_key`. Diputar ulang tiap kuartal. GitHub juga akan otomatis menyamarkan secrets.

Jalankan mock di tempat (tanpa kunci):

```bash
sudo apt-get install -y ffmpeg fonts-noto-cjk
pip install -r requirements.txt
PYTHONPATH=scripts python -m provider_e2e --suite mock --out /tmp/provider-e2e-mock
```

Penyedia nyata: export variabel di atas ke shell saat ini dulu baru jalankan `--suite live --mode nightly`. Jangan menulis kunci ke skrip yang terlihat di riwayat baris perintah.

## Pustaka Kasus

Tiap selesai live, tulis satu catatan tersamar (provider, clip id, model, pass/fail, `error_class`, duration_ms, estimasi biaya, run id / commit). Jangan tulis kunci, konten pengguna, transkripsi, URL lengkap.

- Artifact: `provider-e2e-cases` (`cases.jsonl` + `cases.json`), dipertahankan 90 hari, untuk jendela bergulir dan playback anggaran bulanan.
- Cabang tambahan: `provider-e2e-cases` (cabang yatim, **jangan digabung ke main**). Job live menambah bila ada `contents: write`; gagal hanya dicatat ke log, tidak menghalangi mock.

## Anggaran dan Sekring

| Batas | Nilai | Perilaku |
| --- | --- | --- |
| Batas atas bulanan keras | **¥300** | Sebelum mulai: estimasi biaya pustaka kasus bulan ini + estimasi putaran ini. Jika melebihi, **jangan memulai pemanggilan nyata apa pun**, live mencatat `budget_blocked`, job gagal, tulis step summary; saat punya wewenang, buka satu GitHub issue. |
| Satu putaran | nightly ¥15 / verify ¥25 / prerelease ¥40 | Jika melebihi, hentikan kasus sisa |
| Satu penyedia | nightly ¥8 / verify ¥10 / prerelease ¥12 | Jika melebihi, hentikan kasus sisa penyedia itu |
| Gagal keras pertama | Error upstream tak dapat diulang atau gagal produk | Hentikan kasus sisa penyedia itu |
| job live | 60 menit | Timeout Actions |

**Mohon Kris menambah batas tagihan lagi di konsol tiap penyedia** (¥300 di repositori ini adalah sekring milik CI sendiri; hanya batas konsol yang mampu menahan kebocoran atau pemutaran ulang):

- 88API: batas token / kuota, batasi model yang dapat dipakai
- DeepSeek: peringatan pemakaian atau saldo
- Gemini: anggaran AI Studio / Cloud dan kuota harian
- DashScope (Bailian): peringatan biaya dan kuota
- Infistar: kredit / whitelist model

## Skala Biaya (estimasi bulanan ¥80–180, batas atas keras ¥300)

Angka berasal dari estimasi tinggi harga publik, ikuti tagihan tiap penyedia. Asumsi: jalur subtitle, lavfi ±70 detik, tiap kasus sukses ±15 ribu + 4 ribu token, model termurah default.

| Cakupan | Skala | Asumsi |
| --- | --- | --- |
| DeepSeek flash satu materi pendek | ±¥0,05–0,2 | andalan malam |
| Gemini flash-lite satu | ±¥0–0,1 | sering lewat tier gratis, tetap dihitung berbayar dalam anggaran |
| 88API `deepseek-v4-flash` satu | ±¥0,05–0,3 | hanya di prerelease atau probe verify / `api88` |
| Infistar `gpt-4o-mini` satu | ±¥0,3–1,5 | hanya di prerelease atau probe verify |
| DashScope `qwen-plus` satu | ±¥0,1–0,5 | sama |
| Satu malam late nightly (2–3 materi) | ±¥0,2–0,8 | 30 malam ≈ ¥6–24 |
| Satu prerelease (10 materi dibagi 5 penyedia) | ±¥4–20 | ±4 kali per bulan ≈ ¥16–80 |
| Satu verify (subset malam + 3 penyedia masing-masing 1) | ±¥1–8 | jarang dipakai |
| **Total bulanan** | **±¥80–180** | termasuk buffer retry 1,5×; batas atas keras ¥300 |

Suite mock bernilai 0. Gerbang ini hanya lewat subtitle + SRT bawaan, tidak menjalankan Whisper, dan tidak default menyentuh visual. Matriks penuh "5 penyedia × 10 materi" sebelumnya sudah dibatalkan, menghindari satu bulan menembus ¥300.

## Integrasi ke Jalur Rilis

- Job `provider-e2e` di [`desktop-build.yml`](../.github/workflows/desktop-build.yml) `needs: candidate-gate`, paralel dengan pengemasan dual-platform. Tanpa tag hanya mock; tag `v*` yang menjalankan live `prerelease`.
- `release` dan `internal-provenance` keduanya mensyaratkan job `provider-e2e` bernama sukses. fail-closed sudah dicocokkan di `38514864277`; satu probe 88API sudah lulus di `38516691310`. Jendela bergulir live tidak menambah penghalang saat sampel belum 20; gagal penyedia kali itu tetap merah.
- `BUILD_JOBS` di [`scripts/release_acceptance.py`](../scripts/release_acceptance.py) memuat `provider-e2e`, Release Acceptance akan mencocokkan job ini dalam Desktop Build.

Matriks, rotasi, dan definisi gangguan lihat [`scripts/provider_e2e/matrix.py`](../scripts/provider_e2e/matrix.py). Penilaian dan injeksi gangguan mengutip `UpstreamErrorType` dan `billable_calls_before_failure` dari [kontrak bersama laju sukses](SUCCESS_RATE_CONTRACT.md), tidak membuat set kode terpisah.

## Akar Gagal live 2026-10 (Konfigurasi, Bukan Pipeline)

Di Actions `38508586808` (matriks penuh) dan `38511841070` (verify), pipeline analisis yang sama dapat dilewati DeepSeek / DashScope / Infistar; 88API dan Gemini 0 kali tagihan di tahap analisis, `error_code=provider_error`. Produk menjatuhkan semua gagal berstatus HTTP selain 401/403/429 menjadi `provider_error`, jadi `error_class` di laporan saat itu `unknown`. Keduanya diperbaiki sebagai **konfigurasi**, tanpa mengubah rantai pemanggilan:

| Penyedia | Klasifikasi | `error_type` kontrak | HTTP khas | Petunjuk tersamar | Perbaikan |
| --- | --- | --- | --- | --- | --- |
| 88API | Konfigurasi | Default lama `gpt-4o-mini` tidak ada di `/v1/models` token itu, jatuh jadi `upstream_unavailable` | 503 (`38514864277`) | `Ekstraksi outline gagal: 1/1 blok teks panggilan model semuanya gagal`; 0 kali tagihan | Base default CI `https://api.88api.ai/v1` (`GET /v1/models` 200); model default `deepseek-v4-flash`. `API88_MODEL` sudah disetel nilai sama di Environment |
| Gemini | Konfigurasi (sudah diperbaiki) | Default lama `model_not_found`; default saat ini sudah lulus | Lama 404 | Lama: `Pemanggilan Gemini gagal` / `gemini-2.0-flash*`; baru: `gemini-3.5-flash-lite` 3 kali tagihan menghasilkan video | Default diubah ke yang termurah dalam katalog, `gemini-3.5-flash-lite`; dapat ditimpa `GEMINI_MODEL` |

Fixture reproduksi: [`scripts/provider_e2e/testdata/live_24_of_40.json`](../scripts/provider_e2e/testdata/live_24_of_40.json). Penilaian lama (hanya melihat jendela bergulir, sampel kurang langsung hijau) akan meloloskan; fail-closed harus merah.
