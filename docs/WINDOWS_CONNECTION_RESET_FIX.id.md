# Perbaikan Connection Reset Windows (Menunggu Rilis)

Tanggal: 2026-09-27; masalah: [PYTHON-FASTAPI-3](https://autoclip-ts.sentry.io/issues/PYTHON-FASTAPI-3).

## Bukti dan Cakupan

Snapshot kueri 7 hari terakhir backend resmi `autoclip-backend@1.4.0` sebanyak 121 kali, semuanya dalam grup error yang sama, lingkungan desktop; grup tersebut terakumulasi sekitar 9.079 kali lintas versi, angka akumulasi tidak dapat dianggap sebagai jumlah 1.4.0 atau jumlah pengguna. Versi penerimaan `1.4.0-telemetry-validation` tidak termasuk dalam statistik ini. Data akan terus berubah.

Stack peristiwa representatif adalah `events.py:_run` → `proactor_events.py:165:_call_connection_lost`. Paket desktop mengunci CPython 3.13.13; pada baris ke-165 implementasi standard library yang sama memanggil socket.shutdown. Implementasi asli jika melempar ConnectionResetError di sini akan melewati close, server._detach, dan penanda _called_connection_lost. Pengujian memanggil transport standard library nyata dipadukan dengan socket reset simulasi, sudah mereproduksi gangguan pembersihan ini.

Masih belum dapat ditentukan dari stack yang disamarkan permintaan spesifik, operasi pengguna, jumlah orang yang terdampak, atau tingkat kegagalan tugas bisnis, dan reproduksi simulasi juga tidak dapat dianggap sebagai reproduksi operasi lengkap pengguna asli.

## Perbaikan

Saat aplikasi desktop dibuat, pasang satu patch kompatibilitas hanya untuk Windows CPython 3.13, pertahankan urutan pembersihan Proactor asli, hanya tolerir ConnectionResetError pada shutdown itu sendiri, kemudian jalankan penutupan dan pelepasan. Error callback protokol (termasuk ConnectionResetError) dan error shutdown lainnya tetap dilempar. Kemampuan Proactor dan subprocess async dipertahankan, aturan filter Sentry tidak diubah.

Patch bergantung pada metode transport privat CPython, wajib ditinjau ulang saat Python yang di-package di-upgrade; versi lain seperti 3.14 tidak memasang patch ini. Referensi [Implementasi Standard Library CPython](https://github.com/python/cpython/blob/v3.13.13/Lib/asyncio/proactor_events.py).

## Verifikasi dan Pemeriksaan Pra-Rilis

- Backend lokal penuh: 631 lulus, 1 dilewati (tes integrasi Windows IOCP dilewati di macOS), 33 peringatan deprekasi yang sudah ada; direktori data terisolasi, Sentry DSN dinonaktifkan. Tes tertarget 12 lulus.
- Mencakup gangguan pembersihan implementasi asli, penutupan/pelepasan/idempoten setelah perbaikan, socket/pipe normal/tersudah ditutup, preservasi exception protokol, preservasi exception tak dikenal, dan cakupan platform dan versi.
- CI Windows independen menggunakan versi Python 3.13.13 yang sama dengan paket instalasi (distribusi GitHub Actions, bukan paket instalasi portabel final): 20 TCP RST nyata, penutupan server selesai, tidak ada exception event loop yang tidak ditangani, dan output subprocess async. [CI run 36308742972](https://github.com/zhouxiaoka/autoclip/actions/runs/36308742972) pada commit perbaikan `c6979acf` **13 lulus, tanpa yang dilewati**.
- Sebelum rilis tetap perlu smoke paket instalasi Windows: mulai, impor/produksi, batal dan keluar, buka ulang; CI tidak dapat menggantikan jalur perangkat Tauri/WebView2.
- Setelah rilis minor, amati error ini pada release baru untuk melihat apakah terjadi lagi, dan bandingkan dengan peristiwa kegagalan Studio. Saat ini belum ada rilis, penandaan tag, atau penutupan manual issue Sentry.
