# Konfigurasi Model AI

Pengaturan → Model AI default hanya perlu memilih penyedia prasetel dan mengisi Kunci API. Daftar penyedia membedakan mitra sponsor, layanan resmi, interface kompatibel kustom, dan layanan lokal; mitra sponsor menampilkan penjelasan kerja sama.

- Analisis highlight: Setelah model yang tersedia diperoleh, dipilih secara otomatis, juga dapat diganti secara manual.
- Pemahaman visual: Secara default menggunakan ulang model analisis highlight; pengaturan lanjutan dapat menentukan koneksi dan model lain.
- Pembuatan sampul: Secara default menggunakan ulang penyedia dan kunci, model pembuatan gambar yang telah disesuaikan dipilih; jika tidak ada model yang cocok, menggunakan frame video. Pengaturan lanjutan dapat mengonfigurasi penyedia lain.
- Transkripsi subtitle: Dapat memilih Whisper atau SenseVoiceSmall lokal, atau mengikat layanan cloud secara terpisah. Satu operasi "siapkan model" menyelesaikan instalasi komponen dan unduhan model yang diperlukan; instalasi dan unduhan dilaksanakan segera, pilihan disimpan dengan pengaturan. Tugas impor baru menggunakan model yang dipilih, layanan lokal tidak otomatis fallback ke cloud.

Memasukkan kunci dari clipboard atau `autoclip://` terlebih dahulu dikonfirmasi, lalu ditulis ke penyedia yang sesuai. Lihat [Panduan Kunci](KEY_GUIDE.id.md) untuk aturan, konfigurasi baris "Chat Application" New API, dan perbedaan registrasi protokol macOS / Windows.

Konfigurasi biasa tidak memerlukan penamaan atau pembuatan koneksi, juga tidak menggunakan dialog konfigurasi. Secara internal berbagi alamat dan kunci melalui referensi koneksi, dan mempertahankan konfigurasi yang telah diisi oleh setiap penyedia. Menyediakan penggantian penyedia sampul berdasarkan tujuan dan model visual pelengkap opsional; penyedia prasetel tidak menampilkan alamat interface, alamat hanya muncul dalam layanan kustom atau lokal. Hanya model kustom yang belum dikenal menampilkan pilihan kemampuan. Cara analisis ditentukan secara otomatis, preferensi eksisting dipertahankan, setelah memilih ulang model analisis cara otomatis dipulihkan. Mengubah alamat layanan harus mengisi ulang kunci yang disimpan, untuk menghindari mengirim kunci lama ke alamat baru. Input kosong mempertahankan kunci yang disimpan.

Pilihan otomatis hanya memilih dari daftar model yang dikembalikan kali ini. Refresh tidak mengganti model yang dipilih pengguna, juga tidak mengaktifkan kembali frame video yang dipilih pengguna ke pembuatan gambar; ketika diperlukan pengguna mengganti model secara aktif.

## Persistensi dan Kompatibilitas

Konfigurasi baru disimpan di `ai-model-settings.json` dalam direktori data, termasuk connections, analysis, vision, cover, preferensi analisis, dan parameter klip. Koneksi memiliki `base_url_source`, binding tujuan memiliki `model_source` (`preset` atau `user`). Model yang telah diisi di file lama dicatat sebagai `user`; tujuan yang tidak dapat dimigrasikan mempertahankan kunci dan kembali ke default rekomendasi prasetel, halaman pengaturan menampilkan satu peringatan. Tabel prasetel yang diperbarui hanya memengaruhi koneksi baru, alamat dan model yang disimpan tidak diubah. Validasi menyeluruh sebelum menyimpan, ditulis sekali menggunakan file sementara dan penggantian atom, kunci tidak dikembalikan ke frontend. Proses API dan worker membaca konfigurasi baru pada panggilan berikutnya.

Saat membuka halaman pertama kali, membaca settings.json, vision-settings.json, cover.json, dan variabel lingkungan yang ada untuk menghasilkan draf; hanya mengaktifkan format baru ketika disimpan. File lama dipertahankan. Setelah format baru ada, memiliki prioritas; perubahan file lama dan variabel lingkungan tidak menimpa konfigurasi baru yang disimpan. Interface visual independen, interface sampul independen, dan model OCR eksplisit semuanya dipertahankan.

## Direktori Model Dinamis

Pratinjau model juga ditampilkan ketika Key tidak diisi, dan secara eksplisit ditandai sebagai direktori publik. Infistar membaca secara real-time plaza model publik `https://infistar.cc/api/pricing`, membedakan analisis, pembuatan gambar, dan pengeditan gambar berdasarkan `supported_endpoint_types`; penyedia prasetel lainnya menampilkan direktori referensi dan direktori kemampuan. Pratinjau tidak secara otomatis menulis ke rekomendasi model, setelah mengisi Key daftar akun secara otomatis dipilih.

Daftar akun `/v1/models` Infistar dikaitkan secara tepat dengan direktori publik, melengkapi jenis interface dan label pemahaman gambar, tidak mencampur model yang publik tetapi tidak tersedia di akun ke daftar akun. Direktori publik di-cache 1 jam, refresh manual dapat diperbarui; gagal jaringan mempertahankan cache, penggunaan offline pertama menggunakan snapshot ringkas yang disertakan versi dan menampilkan peringatan. Snapshot hanya berisi model publik, jenis interface, dan kemampuan, tidak berisi kunci atau data akun.

`POST /settings/ai-models/discover` menerima draf koneksi, mengembalikan ID model, tujuan, dan kemampuan. Daftar penyedia berhasil menggunakan hasilnya sebagai acuan, tidak mencampur prasetel yang tidak terdaftar oleh layanan tersebut; gagal refresh mempertahankan daftar terakhir, hanya kegagalan pertama yang menampilkan direktori referensi bawaan. Apapun apakah direktori mencantumkannya, ID model dapat dimasukkan secara manual.

Informasi kemampuan mengikuti: pengaturan eksplisit pengguna, metadata modal layanan saat ini, koreksi model yang tepat yang telah diverifikasi, profil vendor/model models.dev. Model yang tidak dikenal tidak ditandai sebagai "teks saja"; kemampuan dapat dideklarasikan secara manual atau diuji pemahaman gambar. Alias gateway apapun tidak menebak model asli berdasarkan string.

- Daftar model di-cache 5 menit, mendukung refresh manual, terisolasi berdasarkan hash lengkap vendor, alamat, dan kunci.
- Direktori kemampuan publik models.dev di-cache 24 jam, gagal mempertahankan versi lama; hanya mengambil materi publik, tidak mengirim kunci atau konfigurasi pengguna.
- Ollama membaca kemampuan vision model lokal melalui `/api/show`.
- Model yang dipilih tidak akan diganti secara otomatis oleh versi baru, model baru, atau gagal refresh.
- Frontend dan backend route visual berbagi materi kemampuan model. Hanya teks atau cara otomatis yang tidak diketahui kemampuan menggunakan analisis subtitle.

Sumber data publik: https://models.dev/api.json . Koreksi multimodal Qwen3.8 Max/Flash berdasarkan: https://www.alibabacloud.com/help/en/model-studio/text-generation (diverifikasi 2026-09-29).

## Batasan Protokol Pemanggilan

Koneksi model menggunakan interface kompatibel OpenAI Chat Completions; daftar resmi Gemini menggunakan Models API native. Pembuatan gambar disesuaikan dengan OpenAI Images, Seedream, Qwen sinkron / Wanxiang asinkron, output gambar native Gemini, Grok Images, dan Zhipu Images sesuai penyedia. Penyedia prasetel secara otomatis memilih protokol pembuatan gambar; layanan kompatibel dapat mengisi alamat sendiri.

Direktori referensi pembuatan gambar resmi berada di `backend/core/image_model_catalog.py`, mempertahankan tanggal verifikasi dan tautan dokumen resmi masing-masing, digunakan bersama metadata kemampuan dinamis models.dev dan daftar akun real-time. ID resmi Seed dan alias situs agregasi dikelola secara terpisah; model yang telah dinonaktifkan tidak direkomendasikan sebagai pratinjau tanpa Key. Hanya model pengeditan tidak dimasukkan ke daftar teks-ke-gambar. Direktori model tidak setara dengan izin akun, juga tidak mewakili validasi pembuatan berbayar nyata.

Menemukan satu model tidak menjamin akun memiliki izin pemanggilan, juga tidak mewakili bahwa AutoClip telah mengadaptasi semua protokol khusus model tersebut. Model kustom dapat dipilih secara manual, tetapi layanan harus kompatibel dengan protokol yang dipilih. Pengujian gambar menghasilkan panggilan kecil, refresh daftar tidak menjalankan pengujian generatif. Perubahan ini tidak menambah protokol transkripsi suara cloud.

## Model Default dan ASR (Pengaturan → Penyedia dan Model)

Navigasi halaman pengaturan disebut "Penyedia dan Model". Model default dibagi menjadi empat slot berdasarkan tujuan (analysis, visual, ucapan ke subtitle, pembuatan sampul). Tidak ada sakelar "pengenalan visual".

Pemahaman visual dapat mengikuti model analisis, atau ditentukan secara terpisah. Ketika model hanya dapat memproses teks, tidak dapat melihat gambar, pengaturan dapat disimpan, akan dicegah sebelum mulai menghasilkan, dan memberikan petunjuk untuk mengganti ke model yang dapat melihat gambar di "Pengaturan → Penyedia dan Model". Transkripsi ucapan menggunakan Whisper / SenseVoice lokal, atau transkripsi cloud yang diikat secara terpisah. Whisper lokal tidak mengunggah audio; transkripsi cloud hanya mengunggah audio yang diekstrak ketika tidak ada subtitle. Verifikasi protokol menggunakan HTTP mock.

`analysis_mode` masih ditulis di konfigurasi, untuk proyek yang telah disimpan. Halaman pengaturan tidak lagi membuatnya sebagai sakelar; apakah menggunakan visual ditentukan oleh slot pemahaman visual. Lanjutan masih memiliki ambang batas skor minimum.

### Verifikasi Sumber dan Batasan Integrasi

| Penyedia | ASR Terverifikasi | Dapat Menghasilkan Subtitle Bertanda Waktu |
| --- | --- | --- |
| Lokal | Whisper tiny/base/small/medium/large-v3 | Ya, melanjutkan runtime lokal |
| Lokal FunASR | SenseVoiceSmall | Ya, konsumsi timestamp kata tingkat CTC; instalasi opsional, berjalan sebagai proses independen |
| OpenAI | whisper-1, gpt-4o-transcribe-diarize, gpt-4o-transcribe, gpt-4o-mini-transcribe | Dua pertama; output teks murni transcribe biasa tidak dapat menggantikan timeline subtitle |
| Alibaba Cloud Bailian | Qwen-Audio-3.1/3.0-ASR-Flash, Fun-ASR-Flash, Qwen-ASR-Filetrans, Fun-ASR, Paraformer | Seri sinkron Flash; SSE mengumpulkan semua kalimat yang selesai, milidetik ke detik. Filetrans memerlukan alamat audio publik, tidak membangun object storage |
| Infistar | Direktori publik saat ini mencantumkan qwen-audio-3.0-asr-flash-streaming / filetrans | Direktori dapat pratinjau, tetapi protokol unggahan/timestamp spesifik belum dikonfirmasi, ditandai belum terintegrasi, tidak dapat dipilih sebagai nilai default yang tersedia |
| Zhipu | GLM-ASR-2512 | Direktori dapat pratinjau, adaptasi timestamp subtitle belum selesai |
| Volcengine | Doubaon Recording Recognition (Model Besar) | App/Token/Resource ID produk suara independen, berbeda dengan Kunci API Ark Seed, belum terintegrasi |
| Layanan kompatibel kustom | ID model input pengguna | `/audio/transcriptions` + `verbose_json.segments`, tanpa timestamp langsung error, tidak menebak timeline |

Sumber:
- [OpenAI File Transcription](https://developers.openai.com/api/docs/guides/speech-to-text): Format timestamp verbose_json dan diarized_json Whisper berbeda.
- [Ringkasan Model ASR Alibaba](https://help.aliyun.com/zh/model-studio/asr-model)
- [Interface HTTP Flash Sinkron Alibaba](https://www.alibabacloud.com/help/zh/model-studio/fun-asr-flash-recorded-speech-recognition-http-api): Domain DashScope asli masih dapat digunakan; Audio Base64 dan timestamp tingkat kalimat SSE.
- [Direktori Model Publik Infistar](https://infistar.cc/api/pricing), [Interface API Publik](https://doc.infistar.cc/api-overview)
- [Zhipu GLM-ASR](https://docs.bigmodel.cn/cn/guide/models/sound-and-video/glm-asr-2512)
- [Pengakuan File Rekaman Volcengine](https://docs.volcengine.com/docs/DoubaoVoice/AudioFileRecognitionStandardEdition?lang=zh)

Implementasi menggunakan `asr_model_catalog.py` untuk mendefinisikan protokol yang telah diadaptasi secara eksplisit; penemuan model menambahkan `asr/asr_supported/asr_note`, daftar akun tidak akan diperluas oleh direktori publik. ASR yang tidak dikenal hanya muncul di pratinjau, tidak dapat dipilih secara otomatis. Vendor baru harus melengkapi protokol permintaan dan pemetaan timestamp nyata, tidak hanya mengisi nama model.

Tugas cloud dibagi setiap 180 detik dengan channel mono 16 kHz (5.76 MB asli, di bawah 10 MB setelah Base64), timestamp digabungkan menggunakan offset sampel akurat. Batas pembagian tetap mungkin memotong kata, ini adalah keterbatasan metode pembagian saat ini. SRT hanya diterbitkan ketika seluruh tugas berhasil; gagal permintaan tidak secara diam-diam mengganti penyedia atau model lokal, tidak menulis kredensial atau badan error server ke log.

Alur pemula: Ketika tidak ada koneksi yang tersedia, halaman utama menampilkan dialog "Hubungkan Layanan AI" sekali (FirstRunSetup.tsx, "Nanti saja" setelah ditampilkan tidak akan muncul lagi dalam sesi ini), atau klik "Lebih Banyak Opsi" untuk masuk ke "Pengaturan → Penyedia dan Model". Konfigurasi kosong default sampul adalah "AI Generate" dan "Video Referensi Visual" aktif; pemahaman visual mengikuti model analisis. Kelompok penyedia menempatkan mitra sponsor di "Direkomendasikan" dan mempertahankan penjelasan kerja sama; konfigurasi yang ada tidak dipaksa diubah. Ketika tidak terhubung ke layanan AI, impor video akan dicegah dan memberikan petunjuk untuk menghubungkan terlebih dahulu. Ketika model sampul hilang, fallback ke frame video. Penggunaan model pilihan tunggal, ketika pencarian tidak cocok memungkinkan pemilihan model kustom secara eksplisit. Model teks murni tidak akan mengirim gambar dalam pengujian koneksi.

## Sumber Unduhan Model Whisper Lokal

Model Whisper (Systran/faster-whisper-*) diunduh ke `whisper-models/hub` dalam direktori data oleh `whisper_model_manager.py`, transkripsi hanya memuat snapshot lokal yang telah diunduh, tidak lagi membiarkan faster-whisper menyambung ke internet berdasarkan nama model.

- Sumber unduhan ditentukan oleh variabel lingkungan `AUTOCLIP_WHISPER_MODEL_SOURCE`, belum ada opsi antarmuka:
  - `auto` (default): Coba `https://huggingface.co` terlebih dahulu; gagal (timeout, tidak dapat terhubung, xet 401, dll.) **secara otomatis menggunakan mirror pihak ketiga `https://hf-mirror.com`**. hf-mirror bukan layanan resmi HuggingFace, hanya digunakan untuk mengunduh model publik, tidak mengirim audio, Kunci API, atau data pengguna lain.
  - `huggingface`: Hanya menggunakan sumber resmi, gagal tidak fallback.
  - `hf-mirror`: Hanya menggunakan mirror.
- Ketika pengguna telah mengatur `HF_ENDPOINT`, unduhan mengikuti alamat tersebut, tidak lagi beralih secara otomatis.
- Alamat non-resmi akan menutup hf_xet (`HF_HUB_DISABLE_XET=1`, dan `huggingface_hub.constants` sinkron): xet transfer langsung ke `cas-server.xethub.hf.co`, tidak melalui `HF_ENDPOINT`.
- Sumber aktual akan muncul di bidang `source` `GET /api/v1/whisper-models` dan `/whisper-models/{name}/status` (`huggingface` / `hf-mirror` / `custom`); gagal kedua sumber, `errorMessage` akan menulis error kedua sisi.
- `POST /api/v1/whisper-models/download` hanya bertanggung jawab memulai unduhan: telah diunduh secara lokal mengembalikan 200 `installed`, mulai atau sedang mengunduh mengembalikan 202 `downloading`, hasil mengikuti antarmuka status. Pemeriksaan kesiapan sebelum impor memeriksa apakah model yang dipilih telah diunduh (`whisper_model_missing` / `whisper_model_downloading` / `whisper_model_failed`).

## SenseVoice Lokal (#67)

Pengaturan → Subtitle → Cara Transkripsi pilih **SenseVoice · Lokal**, klik "Siapkan Model", setelah siap simpan pengaturan. Pertama kali memerlukan koneksi internet untuk mengunduh komponen FunASR/PyTorch dan model SenseVoiceSmall/FSMN-VAD, sisakan minimal 8 GB ruang disk (validasi instalasi nyata Windows sekitar 5.8 GB, plus ruang instalasi sementara). Saat transkripsi menggunakan jalur lokal yang telah diunduh, tidak mengunggah audio, tidak meminta transkripsi cloud, tidak memerlukan Kunci API. Whisper default dan pilihan yang ada tetap tidak berubah.

Ini adalah adapter SenseVoiceSmall FunASR 1.3.14, tidak menambahkan semua model dalam kotak alat FunASR ke daftar. Mendukung Mandarin, Kanton, Inggris, Jepang, Korea, dan deteksi bahasa otomatis. Versi awal menggunakan CPU, dibatasi dua thread komputasi; tidak memuat pemisah pembicara CAM++ atau model tanda baca tambahan, juga tidak mengklaim angka kecepatan umum di issue. Spasi dan tanda baca yang dihasilkan model akan dipertahankan. Analisis highlight masih menggunakan model analisis yang dikonfigurasi secara terpisah.

Runtime berada di `sensevoice/runtime` dalam direktori data, cache model di `sensevoice/models`. Subproses Python independen mengimpor komponen ini, menghindari konflik dependensi PyTorch/NumPy dengan Whisper, backend API. Kesiapan background yang gagal dapat dicoba ulang; setelah restart operasi persiapan yang terputus dapat diidentifikasi. Instalasi, penghapusan, dan transkripsi berbagi lock lintas proses, tidak dapat mengubah komponen saat sibuk. Lanjutan dapat menghapus komponen dan model.

Permintaan eksplisit `output_timestamp=True`, memasangkan secara ketat `words` dengan millidetik `timestamp`, pertama kembalikan spasi dan tanda baca asli, lalu generate subtitle berdasarkan tanda baca, batas 42 karakter, batas atas 8 detik, dan jeda. Informasi tingkat kata ditulis ke `.words.json` dengan verifikasi konten SRT, untuk proses penyesuaian subtitle yang ada. Timestamp yang hilang, tidak lengkap, mundur, tumpang tindih, atau secara jelas melampaui audio akan menghentikan tugas dan menampilkan saran penanganan SenseVoice; tidak akan memalsukan timeline berdasarkan proporsi teks, juga tidak akan menganggap satu segmen VAD kasar sebagai subtitle presisi. Gagal tidak akan menimpa subtitle yang sudah ada.

Referensi integrasi [#67 discussion](https://github.com/zhouxiaoka/autoclip/issues/67), [branch feature/dev 123mlly](https://github.com/123mlly/autoclip/tree/feature/dev), dan [PR perbaikan timestamp LauraGPT](https://github.com/123mlly/autoclip/pull/1). Ide agregasi tingkat kata diadaptasi berdasarkan lisensi MIT tersebut, mempertahankan [lisensi proyek](../LICENSE); tidak memindahkan perubahan lain dan fallback subtitle proporsi dari fork.

Lisensi kode sumber FunASR/SenseVoice MIT dan lisensi bobot model berbeda. Sebelum menggunakan bobot, harap baca [SenseVoiceSmall model card dan tautan lisensi](https://huggingface.co/FunAudioLLM/SenseVoiceSmall); paket instalasi tidak menyertakan atau mendistribusikan ulang bobot ini. Model SenseVoice cloud SiliconFlow masih memerlukan adaptasi timestamp cloud independen, tidak dapat dicampur dengan implementasi lokal ini.

Regresi pengujian output terstruktur: `backend/tests/test_sensevoice.py`. Validasi suara nyata: `.github/workflows/sensevoice.yml` menginstal secara nyata, mengunduh model di lingkungan Python 3.13 tiga sistem, lalu mentranskripsi 45 detik pertama wawancara publik repositori dalam subprocess yang diblokir jaringan, memeriksa informasi kata lengkap, urutan subtitle dan batas, isolasi dependensi, dan penghapusan. Pengujian ini merupakan validasi ASR nyata, tidak mewakili perbandingan kualitas video panjang atau validasi paket desktop mesin nyata.
