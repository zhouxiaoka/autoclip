# Subtitle Gerak: Tindak Lanjut Berikutnya

2026-09-22 pengguna secara eksplisit meminta "pengemasan video final diselesaikan dulu, subtitle gerak dijadwalkan kemudian". Karaoke, highlight per kata, dan sapuan warna per huruf tidak masuk dalam pengiriman pengemasan putaran ini, juga bukan dependensi baru RC 1.4. Versi dan tanggal spesifik dijadwalkan terpisah, saat ini tidak melanjutkan pengembangan.

Dasar yang ada dipertahankan: permintaan Whisper lokal mengambil waktu kata nyata, menyimpan file samping dengan hash SRT; parsing subtitle membedakan waktu ASR dan estimasi, editing/terjemahan membuat penyelarasan lama tidak berlaku. Saat ini tidak ada saklar efek gerak yang dapat dioperasikan pengguna.

Saat mengembangkan kembali, proses secara berurutan:

1. Petakan waktu kata sumber ke waktu video final sesuai pemotongan dan penyusunan ulang shot, pertahankan jeda dan tangani kata yang melintasi titik potong.
2. Hanya buka efek untuk waktu ASR yang tersedia atau yang dikonfirmasi manual; SRT biasa menyediakan pintu masuk penyelarasan. Suara bahasa target memerlukan penyelarasan independen, tidak dapat menggunakan waktu kata bahasa sumber.
3. Batch pertama mengimplementasikan pencahayaan per kata dan sapuan warna kiri-ke-kanan, independen dari pengaturan template judul, pertahankan konsistensi preview dan ekspor.
4. Evaluasi delay, presisi penyelarasan, kinerja, dan fallback kegagalan dengan bicara Mandarin/Inggris nyata, kemudian tentukan efek kompleks berikutnya seperti bouncing.

Penerimaan harus mencakup penyusunan ulang/penepanan, jeda panjang, tanpa suara, pengubahan kata, terjemahan, suara asli dimatikan, dan proyek historis; waktu kata yang didistribusikan rata tidak dapat ditandai sebagai penyelarasan presisi.
