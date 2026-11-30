# Isolasi Pengembangan Fitur Pemahaman Visual dan Video Buy-Volume

- Cabang fitur: `codex/visual-game-ads`
- Baseline: `aaf863bb`, versi main yang sudah dikommit saat cabang dibuat.
- Direktori kerja: `/Users/zhoukk/.codex/worktrees/visual-game-ads/autoclip`
- Cakupan: pemahaman visual Seed, pencarian highlight game, orkestrasi kreatif iklan, bahasa/subtitle yang dapat dikonfigurasi, pratinjau editing dalam aplikasi, rendering latar belakang (saat ini FFmpeg deterministik; pengemasan kompleks diperluas sesuai kebutuhan kualitas).
- Fitur lain: perubahan Sentry, internasionalisasi, updater, statistik analisis, atau perubahan lain yang belum dikommit di workspace asli tidak dimasukkan.
- Workspace video final terpadu dan versi awal model visual yang dapat dikonfigurasi sudah selesai, lihat [Penjelasan Implementasi](UNIFIED_STUDIO_IMPLEMENTATION.md); progres rilis 1.4 mengacu pada [Rencana Rilis](RELEASE_1_4.md).

Perubahan kode, pengujian, dan commit berikutnya hanya dilakukan di worktree ini. Menggunakan [Interaksi dan Konfigurasi Bahasa Dalam Aplikasi](GAME_AD_EDITOR_INTEGRATION.md) serta [Rencana Integrasi Multimodal](MULTIMODAL_HIGHLIGHTS_PLAN.md) sebagai dasar implementasi.

Media dan font yang sudah ada disalin ke worktree lokal, diabaikan dari Git; direktori asli mempertahankan video sampel yang sudah diserahkan, memastikan tautan video historis tetap dapat digunakan. Aset lokal yang dibutuhkan proyek tidak muncul otomatis saat klon Git, harus disiapkan sesuai README sampel. Kunci API tidak disalin atau dikommit; panggilan pengembangan yang diotorisasi dapat membaca `/Users/zhoukk/autoclip/.env`, kunci di dalamnya tidak boleh dicetak.
