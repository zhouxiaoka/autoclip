# Pembersihan Kode Historis Frontend dan Refactoring Ekspor

Tanggal: 2026-09-21. Cabang: `codex/visual-game-ads`. Commit sebelum refactoring: `cc0a2fb4`.

## Cakupan Selesai

Berdasarkan tiga rute existing, membersihkan kode yang tidak masuk ke aplikasi, mempertahankan alur pengguna saat ini, menyediakan cakupan pemeliharaan yang lebih kecil untuk desain interaksi selanjutnya.

- Menghapus 50 file historis, total 12.547 baris: demo/halaman lama yang tidak dirutekan, dialog kumpulan duplikat, komponen progres/akun/kirim yang tidak tersambung, primitif UI lama, serta modul bantuan dan gaya yang kehilangan referensi.
- Memisahkan `features/exports/ClipExportDialog.tsx`, `useClipExport.ts`, dan `pollExportJob.ts` dari kartu potongan; masing-masing bertanggung jawab atas panel, status tugas, dan polling.
- Pelepasan halaman menghentikan polling frontend, timer menunggu, dan kueri dalam perjalanan; respons telat tidak akan memperbarui progres lagi. Render latar tidak dibatalkan karenanya. Mempertahankan window observasi polling satu detik existing, maksimal 180 kali.
- Menghapus 10 dependensi langsung yang hanya dirujuk UI lama. File kunci menghapus 46 entri paket; versi paket yang dipertahankan tidak di-upgrade; npm sekaligus melengkapi 6 entri pohon dependensi opsional Tailwind WASM existing.
- Menghapus `apiConfigCheck.ts` / `.tsx` bernama sama: jalur utama asal sebenarnya memuat implementasi lolos-langsung langsung dari `.ts`; pemeriksaan konfigurasi `.tsx` tidak berlaku. Penghapusan tidak berarti menambah validasi konfigurasi; deskripsi dalam audit antarmuka sudah dikoreksi.

## Verifikasi

- Pelacakan resolusi modul TypeScript mulai dari `src/main.tsx`, mencakup impor statis, re-ekspor, dan impor dinamis string. Setelah pembersihan, 42 dari 43 file TS/TSX terjangkau; satu-satunya yang tidak ada di grafik impor adalah deklarasi lingkungan `vite-env.d.ts` yang harus dipertahankan.
- `npm run lint`, `npm run typecheck`, `npm run build` semuanya lulus. Build masih punya pemberitahuan chunk besar existing.
- `npm test`: 7 tes regresi lulus, mencakup dari antrean sampai selesai, kegagalan render, timeout observasi, pembatalan sebelum permintaan, pembatalan dalam perjalanan, pembatalan selama menunggu, dan anomali jaringan.
- Memeriksa ulang beranda, halaman proyek, panel ekspor satu klip, dan pratinjau kumpulan di browser dengan antarmuka contoh read-only; platform ekspor dapat diganti, opsi subtitle dan kartu judul tetap ada, entri urutan/tambah-hapus kumpulan tetap ada.
- Verifikasi browser tidak terhubung ke media video nyata atau submit tugas render, tidak dapat menggantikan tes ujung ke ujung impor→analisis→render nyata. Verifikasi dependensi memakai ulang dependensi terinstal di mesin lokal, tidak menjalankan instalasi baru.

## Batas Desain Lanjutan

Baseline interaksi saat ini lihat [Pemecahan Antarmuka dan Interaksi](CURRENT_UI_INTERACTION_AUDIT.md). Pengaturan bahasa, workspace video jadi independen, objek kreatif iklan, dan ekspor terpadu masih menunggu desain berdasarkan baseline tersebut. Commit ini tidak mengubah rute backend, pipeline model, atau perubahan lain seperti update/Sentry di workspace lain.

Tombol "Kirim" yang terlihat existing masih berupa pemberitahuan sedang dikembangkan; yang dihapus adalah panel kirim lama yang tidak dapat dibuka pengguna; pembersihan ini tidak boleh dipahami sebagai kemampuan rilis yang sudah diimplementasi.

## Daftar Penghapusan

Semuanya dapat dipulihkan dari commit sebelum refactoring:

- `frontend/src/assets/background.svg`
- `frontend/src/components/AccountHealthMonitor.tsx`
- `frontend/src/components/BilibiliAccountManager.tsx`
- `frontend/src/components/BilibiliManager.css`
- `frontend/src/components/BilibiliManager.tsx`
- `frontend/src/components/ClipDetailModal.tsx`
- `frontend/src/components/CollectionPreviewModal_fixed.tsx`
- `frontend/src/components/CookieHelper.tsx`
- `frontend/src/components/DesktopSettings.tsx`
- `frontend/src/components/FirstRunWizard.tsx`
- `frontend/src/components/InlineProgressBar.tsx`
- `frontend/src/components/NotificationList.tsx`
- `frontend/src/components/OfflineModeIndicator.tsx`
- `frontend/src/components/PipelineControl.tsx`
- `frontend/src/components/ProjectStatusIndicator.tsx`
- `frontend/src/components/RealTimeStatus.tsx`
- `frontend/src/components/SimpleProgressBar.tsx`
- `frontend/src/components/SimpleProjectCard.tsx`
- `frontend/src/components/TaskProgress.tsx`
- `frontend/src/components/TaskProgressDisplay.tsx`
- `frontend/src/components/TaskProgressModal.tsx`
- `frontend/src/components/UploadModal.tsx`
- `frontend/src/components/UploadQueueManager.tsx`
- `frontend/src/components/UploadTaskManager.tsx`
- `frontend/src/components/UploadToBilibili.tsx`
- `frontend/src/components/clipcard.module.css`
- `frontend/src/components/ui/alert.tsx`
- `frontend/src/components/ui/badge.tsx`
- `frontend/src/components/ui/button.tsx`
- `frontend/src/components/ui/card.tsx`
- `frontend/src/components/ui/input.tsx`
- `frontend/src/components/ui/label.tsx`
- `frontend/src/components/ui/progress.tsx`
- `frontend/src/components/ui/select.tsx`
- `frontend/src/components/ui/slider.tsx`
- `frontend/src/components/ui/switch.tsx`
- `frontend/src/config/bilibiliPartitions.ts`
- `frontend/src/hooks/useFirstRun.ts`
- `frontend/src/hooks/useNotifications.ts`
- `frontend/src/hooks/useTaskProgress.ts`
- `frontend/src/lib/utils.ts`
- `frontend/src/pages/DebugPage.tsx`
- `frontend/src/pages/ProcessingPage.tsx`
- `frontend/src/pages/SimpleProgressDemo.tsx`
- `frontend/src/pages/UploadStatusPage.tsx`
- `frontend/src/services/uploadApi.ts`
- `frontend/src/utils/apiConfigCheck.ts`
- `frontend/src/utils/apiConfigCheck.tsx`
- `frontend/src/utils/apiUtils.ts`
- `frontend/src/utils/statusUtils.tsx`
