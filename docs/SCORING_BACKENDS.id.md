# Backend Penilaian Step 3

`backend/pipeline/scoring_backend.py` mendefinisikan `ScoringBackend.score(clips) -> list[ScoreResult]` (#117). Default `LLMScoringBackend` menggunakan `LLMClient` existing, penyedia terpilih, dan perilaku retry/cache. Tidak ada layanan penilaian eksternal baru yang disertakan.

Setiap input mengandung `id`, `outline`, `content`, `start_time`/`end_time` absolut, dan ekstrak `transcript` yang sesuai. Kembalikan satu objek per klip yang dinilai dengan `id` yang tidak berubah (diutamakan) atau `outline` lengkap, `final_score` 0–1, dan `recommend_reason`. Backend menilai konten; pipeline bertanggung jawab atas penyelarasan identitas, koreksi durasi, pemilihan ambang batas, dan pembuatan video.

Suntikkan implementasi ke `ClipScorer(..., scoring_backend=backend)` atau `run_step3_scoring(..., scoring_backend=backend)` dari Python. Backend kustom tidak menginisialisasi `LLMClient` atau memerlukan key LLM. Ini adalah kontrak ekstensi dalam-proses, bukan marketplace plugin atau pengaturan untuk memuat kode sembarang.

Hasil dapat diurutkan ulang atau hilang sebagian. Penyelarasan menggunakan ID sebelum outline lengkap; identitas duplikat ambigu, dan hasil bernama yang tidak terkait tidak ditugaskan berdasarkan posisi. Hasil yang hilang, exception, dan skor tidak valid/tak hingga menerima fallback 0.5 yang eksplisit. Respons numerik 0–10/0–100 existing tetap diterima; backend baru sebaiknya menggunakan 0–1. Hasil kustom yang dinilai memiliki `score_source=backend`, hasil default `llm`, dan hasil tanpa penilaian `fallback`.

Semua prompt rekomendasi kategori menerima skema skor final umum yang menimpa contoh hanya-alasan lama mereka. Ini memperbaiki ketidakcocokan prompt/parser yang menyebabkan sampel qwen-plus nyata sebelumnya hanya mengembalikan hasil tanpa skor. Penerimaan perilaku di `backend/tests/test_scoring_backend.py` memverifikasi runner Step 3 aktual, input transkrip, penyelarasan identitas, perilaku kegagalan, dan setiap prompt kategori yang disertakan tanpa panggilan model berbayar.
