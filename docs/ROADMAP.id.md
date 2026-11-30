# Peta Jalan Produk AutoClip

> **Pembaruan 2026-09-21: entri eksekusi terdekat adalah [Rencana Produk Enam Minggu ke Depan](docs/PRODUCT_PLAN_2026_Q4.id.md).** Sesuai arah terbaru, segera utamakan koneksi pemahaman multimodal Seed, dengan materi akuisisi gim ultra-casual sebagai skenario pertama, menyerahkan cakupan penyusunan kreatif dan produksi audio-visual, serta meneliti manfaat Jev untuk penyaringan dan pengurutan kandidat; detail lihat [Rencana Koneksi dan Evaluasi](docs/MULTIMODAL_HIGHLIGHTS_PLAN.md). Pembanding efek dan ambang masuk pustaka lihat [Pustaka Golden Case](docs/GAME_AD_GOLDEN_CASES.id.md). Teks di bawah dipertahankan sebagai rencana jangka panjang historis; komersialisasi akun dan credits dievaluasi ulang setelah kebutuhan berulang tervalidasi; status dan durasi fase lama tidak mewakili progres saat ini.

> Berevolusi dari "alat desktop murni lokal" menjadi "produk dengan akun, data, dan dapat dikomersialkan".
> Prasyarat adaptasi: **tagihan credits kuota tertangani · pemrosesan video tetap murni lokal · dalam dan luar negeri keduanya dibutuhkan (dalam negeri lebih dahulu) · developer perorangan + AI**.

---

## 0. Prasyarat Strategis yang Sudah Ditetapkan

| Dimensi | Pilihan | Makna |
|------|------|------|
| Model bisnis | credits kuota tertangani | Anda membayar LLM panggilan sebagai agen, menjual credits per penggunaan/paket |
| Lokasi pemrosesan | Murni lokal | Unduhan/ffmpeg/Whisper berjalan di mesin pengguna, Anda tidak menanggung komputasi |
| Pasar | Dalam dan luar negeri keduanya | **Dalam negeri lebih dahulu, luar negeri baru Phase 3** (menghindari dua kepatuhan sekaligus di awal yang membebani) |
| Sumber daya | Perorangan + AI | Prinsip: **beli > bangun**, sangat bergantung pada layanan tertangani, ritme konservatif |

## 1. Penilaian Arsitektur Inti

- Saat ini tidak ada server apa pun. **Tiga hal — akun, pelacakan, dan pembayaran — semuanya membutuhkan backend cloud** — ini adalah titik balik terbesar; perencanaan berpusat pada "membangun kerangka dengan biaya minimal, lalu bertahap menumbuhkan fitur".
- **Inti credits = proxy LLM yang terukur**: yang satu-satunya naik ke cloud adalah pemanggilan LLM (ditransfer lewat proxy Anda ke Tongyi/Doubao/OpenAI/Gemini, penagihan per token memotong credits). **Pemrosesan video selamanya tetap lokal**; biaya cloud Anda dipaku pada "token LLM + API/DB ringan", terkendali dan dapat diprediksi.
- Dari sini, garis pembatas alami gratis/berbayar:
  - **Gratis**: BYO-key (pengguna membawa key sendiri, membayar sendiri) atau beberapa credits kecil yang diberikan tiap bulan.
  - **Pro**: paket credits + fitur lanjutan (model akurasi tinggi, massal, tanpa watermark, prioritas, dll.).

## 2. Pilihan Teknologi (Developer Perorangan, Beli > Bangun)

| Kemampuan | Pilihan | Alasan |
|------|------|------|
| Backend cloud + autentikasi + DB | **Supabase** (Postgres + Auth + Edge Functions) | Sekalian menyelesaikan akun/data/fungsi, paling hemat untuk solo |
| Proxy LLM + pengukuran | **LiteLLM** (proxy open source) diletakkan di depan backend | Menyatukan banyak penyedia + bawa statistik penggunaan token, dasar penagihan credits |
| Analisis produk + pelacakan + grayout + A/B | **PostHog** | Analisis, saklar fitur, dan eksperimen sekalian; dapat cloud atau self-host |
| Pelaporan crash/error | **Sentry** | Disambungkan di sisi desktop dan backend |
| Pembayaran (dalam negeri) | WeChat Pay / Alipay (langsung atau agregasi seperti Ping++) | Phase 2 |
| Pembayaran (luar negeri) | **Stripe** | Phase 3 |
| Lisensi/keistimewaan | Bangun sendiri (status langganan disimpan di Supabase, validasi saat desktop mulai + toleransi offline) | Ringan saja sudah cukup |

## 3. Rencana Per Fase

### Fase 0 · Memantapkan Dasar (±2–4 minggu, tidak menyentuh uang)
**Tujuan**: benar-benar membuat v1.1 menjadi baseline produk "dapat dirilis, dapat diperbarui, dapat diamati".
- Tanda tangan dan notarisasi (Apple Developer ID + notarize), menghilangkan "klik kanan untuk buka"
- Pengemasan multi-platform (Intel / Windows / Linux; PBS dan faster-whisper memang lintas platform)
- Build CI cloud berjalan (`desktop-build.yml` tervalidasi dijalankan)
- Sambungan pelaporan crash/error **Sentry**
- Sambungan **PostHog**: pelacakan dasar anonim, dapat dimatikan, buffer lokal (event kunci: impor, produksi video, kegagalan, isi key)
- **Kebijakan privasi + saklar pelacakan** (harus ada sebelum pelacakan online)
- **Periksa pembaruan / pembaruan otomatis** dalam aplikasi (Tauri updater)

**Kriteria keluar**: mesin bersih instal satu klik, dapat memperbarui sendiri, crash dan funnel penggunaan dasar terlihat online.

### Fase 1 · Akun + Kerangka Cloud (±4–8 minggu)
**Tujuan**: menegakkan kerangka cloud, akun dapat login tetapi tidak dipaksa.
- Membuat proyek **Supabase** (Auth + Postgres)
- Login sisi desktop (**anonim diprioritaskan**: lebih dahulu dapat dipakai, login membuka sinkron/kuota)
- Model pengguna/perangkat/sesi; PostHog melakukan asosiasi identitas setelah login
- Sinkronisasi item pengaturan ke cloud (API key tetap disarankan disimpan lokal, informasi sensitif tidak naik ke cloud)
- Model data menyediakan tempat untuk buku besar credits dan field status langganan

**Kriteria keluar**: dapat mendaftar/login, dapat melihat "siapa yang memakai, memakai apa" di backend, tetapi belum menagih.

### Fase 2 · Proxy LLM + credits + Pembayaran (dalam negeri lebih dahulu, ±6–10 minggu)
**Tujuan**: menjalankan loop "menagih → menerima uang".
- **Proxy LiteLLM**: pemanggilan LLM sisi desktop diubah lewat "proxy backend Anda" (diteruskan setelah autentikasi), penagihan per token memotong credits; mempertahankan BYO-key sebagai tingkat gratis
- **Buku besar credits**: isi ulang, pemotongan, riwayat, kontrol risiko (frekuensi/anomali)
- **Peringkat Gratis / Pro** + gerbang keistimewaan sisi desktop (model lanjutan, massal, tanpa watermark, dll. dibuka per peringkat)
- **Pembayaran (dalam negeri)**: WeChat/Alipay, paket credits + langganan
- Menetapkan harga dan kemasan dengan data Fase 1; meluncurkan **harga A/B** (eksperimen PostHog)

**Kriteria keluar**: pengguna dapat mengisi ulang, dapat ditagih, dapat upgrade ke Pro; ada batch pertama yang berbayar.

### Fase 3 · Pertumbuhan / Skala / Pasar Kedua (berkelanjutan)
- **Pasar luar negeri**: pembayaran Stripe + deployment wilayah luar + kepatuhan GDPR (baru di langkah ini menyentuh dua wilayah)
- Loop pertumbuhan: undangan/referensi, pustaka template, berbagi potongan (dengan watermark produk untuk penyebaran)
- Retensi: pakai funnel PostHog untuk menemukan titik kehilangan, optimasi tertarget
- Dievaluasi lagi sesuai kebutuhan: opsi pemrosesan cloud (pengguna mesin lemah), pendamping Web, kolaborasi tim

## 4. Kepentingan Melintang (Menembus Tiap Fase)

- **Privasi / kepatuhan**: di model credits, teks subtitle/transkripsi akan melewati proxy LLM Anda = Anda mulai memproses konten pengguna → harus punya kebijakan privasi, strategi retensi data; dalam negeri terikat UU Perlindungan Informasi Pribadi, kepatuhan dahulu sebelum pelacakan/akun online.
- **Keamanan**: backend cloud adalah permukaan serangan yang sepenuhnya baru. Tiap masuk satu fase, jalankan sekali `/cso` (skill audit keamanan): autentikasi, pencegahan penyalahgunaan proxy, validasi tanda tangan callback pembayaran, pengelolaan kunci.
- **Pengawal biaya**: proxy LLM harus punya pembatasan laju per pengguna + batas satu kali/harian + pemutus anomali, menghindari tagihan yang dimakan habis.

## 5. Optimasi UI (Dapat Paralel dengan di Atas, Tidak Bergantung pada Cloud)

Kondisi saat ini: gelap + tampilan default Ant Design, fitur ada tetapi condong "kulit default engineer", kurang daya kenali produk.
Alur yang disarankan:
1. **Menetapkan arah**: beberapa versi perbandingan arah visual dengan `/design-shotgun`, atau `/design-consultation` langsung menghasilkan satu set sistem desain `DESIGN.md` (estetika/font/pewarnaan/jarak/motion).
2. **Menerapkan**: mengerjakan ulang per layar sesuai `DESIGN.md` (beranda / detail proyek / pengaturan / progres), lebih dahulu mengerjakan layar yang paling sering dipakai.
3. **Memvalidasi**: tinjauan "mata desainer" `/design-review` pada antarmuka yang benar-benar berjalan dan iterasi perbaikan.

Prioritas: beranda (kesan pertama) > kartu proyek dan progres > halaman pengaturan > detail/pratinjau potongan.

## 6. Entri Komunitas

Kebutuhan publik tidak membangun sistem terpisah. Fase pertama memakai GitHub Discussions untuk mengumpulkan ide, memakai GitHub Projects "AutoClip Roadmap" untuk mempublikasikan hal yang sudah diputuskan akan dikerjakan; biaya nol. Aturan operasi lihat `docs/COMMUNITY_BOARD.md`.

Quackback adalah fase kedua: dipasang ketika umpan balik non-developer terus berdatangan sehingga Discussions tidak cukup, dan ketika perlu halaman umpan balik, peta jalan, dan catatan pembaruan yang independen. Setelah dipasang, kebutuhan yang dikonfirmasi akan dikerjakan tetap ditulis kembali ke GitHub Issue. Tingkat gratis Featurebase tidak punya antarmuka yang dapat dipanggil agent; Linear tidak cocok untuk permintaan publik; dua jalur ini tidak diambil.

## 7. Saran Urutan (Developer Perorangan Jangan Serakah)

1. **Lebih dahulu melengkapi penyerahan yang belum selesai.** v1.3.1 sudah punya antarmuka delapan bahasa, pelaporan crash, dan pembaruan dalam aplikasi. Fase terdekat lihat `docs/COMMUNITY_BOARD.md`: verifikasi perangkat Windows nyata, notarisasi Apple dan tanda tangan kode Windows, beranda dan kartu proyek. Jangan membuat akun sebelum notarisasi dan tanda tangan kode selesai.
2. Baru menegakkan kerangka cloud Fase 1 (akun/pelacakan), memakai data nyata untuk memutuskan perlu atau tidak, dan bagaimana menagih.
3. Fase 2 **hanya merilis dalam negeri**; pertimbangkan luar negeri (Fase 3) setelah kesediaan membayar tervalidasi.
4. Di fase mana pun, jika dapat memakai layanan tertangani, jangan bangun sendiri.

---

> Dokumen ini hidup; kembali memperbarui sesuai progres tiap fase. Kondisi saat ini pendamping lihat `HANDOFF.md`.
