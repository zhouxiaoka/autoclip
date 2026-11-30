# Peninjauan Ulang Titik Telemetri main Terbaru: Pemanduan Pertama, Contoh, Pengaturan, dan Studio

> Progres lanjutan: celah putaran ini sudah dilengkapi di cabang lokal; implementasi spesifik, kueri, dan batas lihat [Penjelasan Implementasi](analytics/NEW_USER_STUDIO_V2.md). Dokumen ini mempertahankan bukti tinjauan sebelum perubahan.

Tanggal: 2026-09-30. Baseline kode: `c26257521138ccbe2a0d65a2cc56963b9aa8b356` (#232).

## 1. Sinkronisasi dan Cakupan Tinjauan

Lokal sudah di main, hanya dokumen, materi, dan data lokal yang tak ter-lacak. Setelah fetch SSH time out, fetch melalui alamat HTTPS repositori yang sama berhasil, konfigurasi remote tidak diubah. HEAD sama dengan origin/main yang baru diambil, ahead/behind 0/0, tidak perlu merge. Semua file existing dipertahankan.

Putaran ini memeriksa jalur pemanggilan nyata di kode terbaru, medan event, hasil backend, dan tes terkait; tidak menelusuri ulang penerimaan data online, jadi kesimpulannya adalah "bagaimana main saat ini mengumpulkan", bukan menyatakan pengguna sudah memasang versi itu atau data online sudah diterima. Kali ini hanya memperbarui dokumen tinjauan/desain, tidak mengubah kode telemetri.

## 2. Kesimpulan

Fitur baru melengkapi pengalaman pertama, tetapi sistem pengumpulan tidak secara bersamaan menutupi perjalanan baru ini. Event entri contoh dan medan sumber sponsor yang baru ditambahkan berguna; konfigurasi model terpadu yang baru mengelak telemetri tes lama, identitas contoh tidak menyertai hingga ekspor, framing otomatis tidak punya data adopsi bisnis, dan phase baru Sentry terfilter oleh whitelist lama.

Prioritas implementasi harus disesuaikan atas kebutuhan bisnis yang sudah dikonfirmasi: **lebih dahulu membedakan apakah pengguna sedang mencoba contoh atau produksi nyata, menghubungkan pemanduan ke konfigurasi yang dapat dipakai, baru mengamati apakah kemampuan Studio baru meningkatkan pengantaran aktual.** Jangan mengubah seluruh tombol baru menjadi event klik.

## 3. Matriks Cakupan Terbaru

| Alur Baru | Sinyal yang Sudah Ada | Celah / Pertanyaan yang Tidak Dapat Dijawab |
|---|---|---|
| Pemanduan konfigurasi pertama di beranda | Tautan sponsor di pemanduan membawa placement=home_setup; setelah simpan ada api_key_configured | Tidak ada tampilan pemanduan aktual, nanti, opsi lebih banyak, intersepsi impor, kegagalan validasi simpan; laju selesai pemanduan tidak dapat dihitung |
| Penemuan model terpadu | Respons bisnis punya live/cache/catalog, preview, warning | API baru tidak tersambung ke analitik; tidak tahu apakah penemuan otomatis, pilihan default tersendat |
| Tes koneksi terpadu | UI menampilkan hasil tes berdasarkan success/ok | Jalur tes baru tidak punya provider_test_*; grafik lama bisa turun tetapi tidak berarti pengguna tidak tes |
| Simpan konfigurasi terpadu | Tiap simpan sukses, kirim api_key_configured untuk seluruh connections | Bukan satu kali konfigurasi selesai, tidak membedakan beranda/pengaturan, tujuan, pertama/ubah; simpan bukan koneksi |
| Proyek contoh | example_project_opened | Dikirim setelah API create sukses, sebelum lompat; bukan halaman berhasil tampil; tidak ada pembedaan gagal/dipakai ulang |
| Editing/ekspor contoh berikutnya | Memakai event Studio umum / legacy | Tidak ada material_origin/example_version, contoh dapat tercampur dengan pengantaran nyata |
| Navigasi halaman pengaturan | $pageview masih ada | query section dibersihkan jadi /settings, lompat antar-panel tidak dapat dibedakan |
| Produksi/ekspor existing Studio | requested/accepted/finished, native saved, dll. masih ada | Batas korelasi lama, pemulihan, bukti sukses belum terpecahkan |
| Framing otomatis Studio / persiapan dependensi | Backend menangkap sebagian exception dengan capture_studio_exception | Tidak ada pasang/tersedia, pemicu otomatis atau manual, hasil valid/nol deteksi/gagal, adopsi ke pengantaran |
| Framing dan gaya lensa Studio | Simpan/ekspor draft membawa aspect/subtitle_enabled/title_style | Tidak tahu crop/fit, framing otomatis dipertahankan atau dikoreksi manual; hanya simpan tidak membuktikan fitur valid |

## 4. Temuan Penting

### P1-A: Pemanduan Pertama Menentukan Entri Impor, tetapi Funnel Baru Mulai Setelah Intersepsi

- `frontend/src/pages/HomePage.tsx:158` memuat FirstRunSetup, meneruskan blocked ke CreativeImport.
- `features/settings/FirstRunSetup.tsx:17` menentukan apakah pemanduan diperlukan; "nanti" menyembunyikan untuk sesi ini, opsi lebih banyak melompat ke pengaturan; tidak ada event pemanduan.
- `features/studio/CreativeImport.tsx:25` saat blocked langsung return, studio_import_requested belum terpicu.

Jadi "membuka aplikasi tetapi tidak impor" bisa karena konfigurasi terintersepsi, bisa juga tidak menemukan entri, sementara belum ada materi, atau sengaja keluar; data existing tidak dapat membedakannya. needsSetup adalah status konfigurasi, bukan identitas instalasi: migrasi/reset konfigurasi pengguna existing juga bisa masuk pemanduan, semua tayangan pemanduan tidak boleh dijadikan penyebut pengguna baru.

Saran tambahan minimum: setup_presented (benar-benar terlihat, tiap tayangan satu presentation_id terkontrol), setup_action (later/open_settings), import_blocked (reason=setup_required); operasi konfigurasi merekam placement lewat adapter terpadu. Jangan merekam ketikan keyboard atau proses editing API Key.

### P1-B: Migrasi Telemetri Tes Koneksi Terputus, Semantik Event Simpan Melebar

- get/save/discover/test di `features/settings/modelSettingsApi.ts:37` semuanya memanggil api langsung.
- test di `features/settings/useModelSettings.ts:129` memanggil API baru, tidak ada observeOperation.
- testApiKey lama di `services/api.ts:255` masih membawa provider_test_finished, tetapi pencarian frontend saat ini tidak menemukan pemanggil UI yang menggunakannya.
- `useModelSettings.ts:118` tiap simpan mengirim api_key_configured sekali untuk tiap connections yang dikembalikan, meskipun pengguna hanya mengubah sampul/transkripsi atau parameter lanjutan.
- Tes di `backend/api/v1/settings.py:61` ada yang HTTP 200 + success=false; penerimaan permintaan tidak boleh dianggap koneksi sukses.
- save di `backend/services/ai_model_settings.py:222` bertanggung jawab validasi dan penyimpanan ke disk, tidak melakukan tes koneksi nyata. Tombol "Koneksi dan Simpan" di beranda memanggil jalur save ini.

Saran: satukan requested/resolved configuration_save, satu kali simpan pengguna dihitung satu kali; sertakan changed_roles, placement, initial/update yang terkontrol. Tes Provider merekam success/failed/transport_unknown bisnis secara terpisah. api_key_configured lama diturunkan jadi sinyal kompatibilitas, tidak boleh dibandingkan lintas versi jadi "jumlah konfigurasi baru".

Penemuan model disarankan hanya merekam hasil satu penemuan valid: source=live/cache/catalog, preview, rentang jumlah hasil, apakah pilihan default diterapkan, kategori error terkontrol, dan alasan pemicu. Pemuatan saat ini, perpindahan Provider, dan debounce 650ms semuanya bisa memicu penemuan; bedakan otomatis dari manual dan abaikan respons kedaluwarsa; jangan hitung tiap penemuan latar belakang sebagai adopsi aktif pengguna.

Nama model, nama koneksi, alamat, API Key, dan teks asli warning semuanya tidak diunggah. Bedakan peran chat/visual/transkripsi/sampul, jangan memakai string model bebas sebagai dimensi analitik.

### P1-C: Contoh Sudah Dapat Menghasilkan Ekspor Nyata, Harus Dikecualikan dari Aktivasi Nyata Sepanjang Rantai

- `backend/services/example_project.py:93` menulis processing_config.example=true dan example_version ke proyek, serta membangun file asli/subtitle/klip nyata dari materi bawaan. create dapat mengembalikan contoh existing.
- `pages/HomePage.tsx:113` setelah create kembali, kirim example_project_opened, lalu navigate; membuka berulang dapat mengirim berulang. Membuka langsung dari kartu proyek existing tidak melewati fungsi ini.
- `ProjectDetailPage.tsx:279` dapat mengenali isExample, tetapi mulai `features/studio/api.ts:26` draft/ekspor tidak membawa properti itu, dan whitelist `analytics/workflow.ts:8` juga tidak punya medan tujuan materi.
- `StudioDownloadLink.tsx:24` hanya mengamati simpan, tidak meneruskan konteks contoh. Jalur unduhan lama juga perlu diklasifikasikan.

Risiko: saat ini tidak dapat membuktikan ekspor mana yang berasal dari contoh. Tidak boleh, berdasarkan "perangkat ini pernah membuka contoh", mengecualikan semua produksi nyata berikutnya dari perangkat itu.

Saran membangun material_origin=sample/user/unknown dari penanda contoh eksplisit proyek, diwariskan ke draft, render ulang, unduhan, dan publikasi; sample_version memakai versi terkontrol. Medan backend sudah ada, tetapi bukan pengumpulan yang sudah selesai. Bedakan dengan properti flow/artifact yang sama; properti yang hilang dipertahankan sebagai unknown.

Jalur minimum contoh: permintaan buka → tersedia/gagal (created/reused) → detail benar-benar terlihat → preview/edit opsional → pengantaran contoh → kemudian pengantaran tugas materi nyata independen. Jangan menganggap status proyek preset yang sudah selesai contohnya sebagai keberhasilan produksi model.

`events.ts` dan `services/api.ts` masih punya komentar "tanpa file asli", tidak sesuai dengan implementasi saat ini yang punya file asli dan dapat di-edit/merender ulang; perbaiki serentak saat mengimplementasikan telemetri, mencegah desain statistik selanjutnya terus memahaminya sebagai demo statis.

### P2-D: Seksi Halaman Pengaturan Hilang, tetapi Tidak Perlu Merekam Semua Kontrol

`SettingsPage.tsx:55` menavigasi berdasarkan query section, effect pageview App mendengarkan search, tetapi routeName di `analytics/workflow.ts:58` membuang query, akhirnya semuanya tercatat /settings. Ini menghasilkan beberapa event halaman yang tidak dapat membedakan seksi.

Saran merekam settings_section_viewed (ai/publish/app/feedback) terkontrol sesuai active section yang benar-benar terlihat; deep link lama dipetakan ke role/anchor yang bersesuaian; masuk pengaturan dari pemanduan pertama mempertahankan entry_source. AIModelSettings tetap termuat (hidden) meskipun ada di seksi lain, mount komponen tidak boleh menggantikan pengguna melihat pengaturan AI.

Hanya kumpulkan hasil pengaturan yang dipakai menilai hambatan konfigurasi: mode analisis, transkripsi local/cloud, sampul frame/AI, apakah layanan independen, apakah peran terkait sudah dikonfigurasi. Tidak perlu mengunggah tiap klik saklar; bedakan editing yang belum disimpan dari konfigurasi yang sudah disimpan.

### P2-E: Framing Otomatis Tidak Punya Loop Bisnis, Phase Baru Sentry Dilepas

- framingStatus/install/autoFrame di `features/studio/api.ts:14–16` semuanya permintaan langsung.
- `StudioEditor.tsx:82` memproses hasil framing, effect di baris 104 berjalan otomatis, operasi portrait juga memicu; hanya melihat jumlah permintaan akan menganggap perilaku otomatis sebagai adopsi aktif.
- `backend/api/v1/studio.py:367` menangkap exception dengan phase=auto_frame; whitelist `backend/core/sentry_setup.py:133` tidak memuat auto_frame. Pemanggilan before_send secara offline sudah mengkonfirmasi phase dihapus, tetapi event dan area=studio tetap dipertahankan, bukan exception sama sekali tidak dilaporkan.
- Properti save/export existing tidak memuat layout, asal crop_track, atau informasi koreksi manual.

Saran rantai minimum: hasil persiapan dependensi framing → hasil operasi framing (trigger=auto/manual/portrait_preset) → apakah memperoleh hasil valid/nol deteksi → apakah hasil itu dipertahankan saat simpan atau ekspor. Pertahankan aggregate counts dan enum tata letak, jangan laporkan kotak wajah, lintasan koordinat, tangkapan layar, subtitle, dan ID adegan.

"Wajah tidak terdeteksi" berbeda dari "permintaan gagal"; "jalannya sukses" berbeda dari "pengguna mengadopsi"; adanya penyesuaian manual hanya menunjukkan ada penyesuaian, tidak boleh langsung ditandai sebagai kualitas hasil otomatis buruk. Geser manual tidak dilacak per frame, dapat merangkum has_manual_adjustment saat simpan.

## 5. Apakah Masalah Sistem Putaran Sebelumnya Masih Ada

Putaran ini menjalankan ulang skrip reproduksi cacat lama, tiga skenario masih berlaku: saat penyimpanan dapat dibaca tetapi tidak dapat ditulis, penilaian opt-out lapisan aplikasi gagal; observasi saringan belum ter-setel mengonsumsi kegagalan produksi; setelah plan lama diganti, status akhir produksi tidak dapat dipulihkan. Tetap tidak, berdasarkan ini, menyatakan SDK benar-benar mengalami kebocoran jaringan.

Batas seperti Studio tanpa korelasi bisnis lintas tahap, semantik observasi/antrian frontend, dan niat unduhan browser tidak sama dengan simpan juga masih ada. Pembaruan fitur kali ini tidak mengimplementasikan rencana sistem data lengkap yang sebelumnya.

## 6. Revisi terhadap Desain Data dan Urutan Implementasi

| Urutan | Paket Kerja | Pertanyaan Bisnis yang Dijawab | Penerimaan |
|---|---|---|---|
| 1 | Tujuan materi berjalan sebagai sample/user/unknown, dan perbaiki gerbang privasi | Apakah produksi pertama benar-benar berasal dari materi pengguna | Simpan contoh tidak masuk aktivasi nyata; proyek nyata berikutnya tercatat normal |
| 2 | Pemanduan pertama + simpan/temukan/tes konfigurasi terpadu | Apakah pemanduan meringankan hambatan konfigurasi, tersendat di mana | Beranda dan pengaturan bersumber terpisah; 200+success=false dihitung tes gagal; simpan tidak menyamar sebagai koneksi sukses |
| 3 | flow/attempt/artifact terpadu dan status akhir andal | Apakah dari konfigurasi selesai ke pengantaran nyata dapat dilacak | Konkurensi/retry tidak mencampur rantai; tak ada kehilangan keanggotaan tahap; unknown eksplisit |
| 4 | Framing Studio dan adopsi aktual, phase Sentry | Apakah framing meningkatkan video jadi yang dapat dipakai, gagal di mana | Otomatis/manual terpisah; nol deteksi terpisah; phase dipertahankan; properti pengantaran akhir dapat dikueri |
| 5 | Kueri penanggung jawab dan konversi contoh ke nyata | Apakah pemanduan, contoh, Studio versi baru meningkatkan keberhasilan pertama | Kohort independen untuk kontrak/versi baru; konversi dilihat setelah jendela matang |

Urutan 1–2 lebih dahulu meningkatkan keterjelasan versi baru saat ini, tetapi funnel tugas yang presisi harus menunggu urutan 3 selesai. Tidak boleh lebih dahulu menggambar laju konversi presisi baru melengkapi korelasi. Umpan balik kualitas, saluran, dan buku besar bisnis terus didorong per tahap mengikuti rencana lengkap.

## 7. Catatan Verifikasi dan Tes yang Perlu Dilengkapi

Eksekusi aktual: 53 tes frontend lulus (analytics, model-defaults, model-settings-logic, studio-draft, studio-native-download). Reproduksi offline tiga cacat lama existing tetap lulus; selain itu, memakai fungsi before_send nyata, baca izin terisolasi, dan klasifikasi impor tidak terkait, diverifikasi bahwa phase auto_frame terfilter. Tidak ada yang mengirim telemetri nyata.

Tes ini menutupi jalur existing, tidak membuktikan pemanduan baru sudah dilacak. Khususnya, tes analytics masih memanggil settingsApi.testApiKey lama secara eksplisit; tes lama lulus tidak membuktikan tes UI baru sudah diobservasi.

Implementasi baru harus divalidasi:

- Tayangan pemanduan hanya dicatat saat pemuatan selesai dan benar-benar tampil; render ulang tidak menggandakan; pemicu ulang punya penanda tayangan baru.
- Nanti, opsi lebih banyak, dan intersepsi konfigurasi tidak lengkap masing-masing dapat dikenali; alasan keluar di tengah tetap unknown.
- Simpan pertama dan simpan perubahan sampul/transkripsi tidak tercampur; simpan multi-koneksi tidak menambah "jumlah konfigurasi selesai".
- Respons kedaluwarsa penemuan model tidak menghasilkan event selesai valid; preview cache/katalog tidak menyamar sebagai koneksi langsung.
- created/reused/gagal dari create contoh, dan membuka langsung dari kartu proyek, semuanya dicatat sesuai semantik aktual.
- Contoh tetap sample setelah lewat unduhan lama dan render/simpan Studio; proyek lama yang unknown tidak di-default jadi user.
- Komponen AI yang hidden di halaman pengaturan tidak menghasilkan tayangan terlihat.
- Sumber pemicu framing otomatis, nol deteksi, kegagalan pemasangan dependensi, koreksi manual, dan adopsi akhir masing-masing punya bukti.
- Medan event baru melewati whitelist; event lama diisolasi per versi; penerimaan data aktual paket instalasi baru diverifikasi terpisah.

Entri desain lengkap: [Rencana Desain Sistem Data AutoClip](DATA_SYSTEM_DESIGN_2026-09-29.md). Naskah ini adalah peninjauan ulang inkremental terhadap main baru, tidak menggantikan kebutuhan bisnis.
