# Kontrak Bersama Tingkat Sukses 1.5.7

File ini adalah penjelasan referensi untuk langkah ke-0 versi tingkat sukses. Implementasi hanya menyediakan klasifikasi dan daftar putih field, **tidak mengubah rantai pemanggilan existing, tidak mengirim event baru, tidak retry**. Baris paralel silakan import langsung, jangan lagi masing-masing menciptakan satu set kode sendiri.

| Baris | Referensi |
|---|---|
| #3 Pra-pemeriksaan sebelum bayar / klasifikasi error upstream / backoff | `backend.core.upstream_errors.classify_upstream_error`; `retryable` menentukan apakah di-retry (401/402/403/404 serta saldo, izin, dan salah alamat adalah false) |
| #S Integrasi validasi halaman pengaturan | Fungsi klasifikasi yang sama; petunjuk memakai `hint_key` (katalog kunci delapan bahasa) |
| #9 Pelacakan | Kumpulan field `backend.core.llm_telemetry` dan `sanitize_*`; frontend `frontend/src/analytics/successRateContract.ts` |
| #10 Gerbang regresi rilis | Tipe yang diharapkan injeksi kegagalan memakai `UpstreamErrorType`; kombinasi yang seharusnya diblokir mensyaratkan `billable_calls_before_failure = 0`. Live lebih dahulu fail-closed (gagal salah satu penyedia / laporan hilang / hasil kurang harus merah), lalu ditumpuk tingkat sukses bergulir 5 kali terakhir pustaka kasus setelah genap 20 item. Implementasi: [`scripts/provider_e2e`](../scripts/provider_e2e/matrix.py) |

Sumber:

- Klasifikasi: [`backend/core/upstream_errors.py`](../backend/core/upstream_errors.py)
- Field pelacakan dan penyamaran: [`backend/core/llm_telemetry.py`](../backend/core/llm_telemetry.py)
- Konstanta dan penyamaran frontend: [`frontend/src/analytics/successRateContract.ts`](../frontend/src/analytics/successRateContract.ts)

## Tipe Error Upstream

| `upstream_error_type` | Sumber Tipikal | Dapat Di-retry |
|---|---|---|
| `invalid_key` | OpenAI / DeepSeek 401 `invalid_api_key`; new-api 401 "token tidak valid"; Gemini `API_KEY_INVALID` | Tidak |
| `insufficient_quota` | DeepSeek 402; OpenAI `insufficient_quota`; new-api 403 `insufficient_user_quota` atau 401+kata kunci kuota | Tidak |
| `permission_denied` | new-api 403 izin grup/model; Gemini `PERMISSION_DENIED` | Tidak |
| `model_not_found` | new-api 503 `model_not_found`; OpenAI 404 `model_not_found` | Tidak |
| `bad_endpoint` | 404 (tanpa semantik model) atau isi respons HTML (terlewat `/v1`, diisi sebagai konsol) | Tidak |
| `rate_limited` | 429 / `rate_limit_exceeded` | Ya |
| `upstream_unavailable` | 500 / 502 / 503 (bukan model_not_found) / 504 | Ya |
| `timeout` | Pengecualian timeout tanpa status code | Ya |
| `connection` | Pengecualian koneksi tanpa status code | Ya |
| `output_truncated` | `finish_reason=length` | Tidak |
| `unknown` | Sisa (termasuk 400 yang tidak dikenali) | Tidak |

Kuota token new-api yang habis dan key yang salah ditulis keduanya bisa menjadi 401 "token tidak valid". Hanya menandai `insufficient_quota` ketika isi membawa kata kunci kuota/saldo, selain itu `invalid_key`. Ini ambiguitas upstream; klasifikasi tidak dapat dipisah lagi.

`classify_upstream_error(status_code, body, *, finish_reason, error_name)` hanya mengembalikan `{error_type, retryable, hint_key}`. `hint_key` adalah kunci katalog bahasa Mandarin, sudah ditulis ke locale delapan bahasa.

## Field Pelacakan

`success_rate_schema_version = 1`. Event baru:

- `llm_request_finished`: provider,model,base_url_host,kind (text/vision),stage,http_status (100–599),upstream_error_type,prompt/completion/reasoning_tokens,retry_count,degrade_count,duration_ms,outcome (success/error),finish_reason
- `asr_readiness_checked`: provider (whisper_local / sensevoice_local / cloud),code,has_subtitle,blocked
- `provider_validation_finished`: provider,base_url_host,result (success/failed/skipped),upstream_error_type

`stage` permintaan memakai daftar putih `LLM_REQUEST_STAGES` independen, mempertahankan `clip_finder`,`boundaries`,`packaging`,`post_copy`,`burned_captions`,`cover_frame`,`cover_check`. `FAILURE_STAGES` existing dan atribusi kasar run/Sentry tetap tidak berubah. Tahap yang tidak dikenal tetap `other`; jangan memasukkan teks bebas atau konten materi ke dalam enum. Enum baru adalah inkremen schema 1; `other` historis atau `render` tidak dapat dipulihkan ke tahap rinci berdasarkan ini.

Level run (nanti dipasang ke `studio_generation_finished` / `studio_production_finished` existing dan tag Sentry, **nama event tidak diubah**):

provider,model,base_url_host,http_status (400–599),upstream_error_type,failure_stage,llm_calls,tokens,retry_count,degrade_count,billable_calls_before_failure

Penyamaran: `hostname_of_base_url` hanya mempertahankan domain, lokal/jaringan lokal adalah `local`; `sanitize_model` menolak spasi dan nama super panjang. Hasil sanitize tidak boleh mengandung key,URL lengkap,atau isi pengguna.

Enum provider selaras dengan kontrak experience existing: dashscope / openai / gemini / deepseek / seed / kimi / glm / grok / infistar / api88 / compatible / ollama / lmstudio / other.

Baris A (#9) di atas kontrak mengirim event,menulis field level run ke generation / production,dan menggabungkan field yang diizinkan ke `safeStudioProperties`. Lihat [`docs/analytics/LLM_TELEMETRY.md`](analytics/LLM_TELEMETRY.md).

## Yang Secara Jelas Tidak Dilakukan (Kontrak Langkah Ke-0 Sendiri)

Modul kontrak tidak mengubah `model_call_error_code` / `call_with_retry` / penyimpanan halaman pengaturan,dan tidak sendiri melakukan pelacakan. Klasifikasi dan penyamaran hanya menyediakan kemampuan. Validasi integrasi halaman pengaturan (#S) merujuk klasifikasi ini dan `hint_key`,penerapan `provider_validation_finished` oleh baris B.
