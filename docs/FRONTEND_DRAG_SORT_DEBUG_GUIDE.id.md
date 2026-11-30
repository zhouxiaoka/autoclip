# Panduan Pemecahan Masalah Pengurutan Seret Frontend

## Konfirmasi Masalah

Melalui diagnostik backend, kami mengonfirmasi hal-hal berikut:
- ✅ API backend berfungsi sepenuhnya normal
- ✅ Semua endpoint API merespons dengan benar
- ✅ Data database benar
- ❌ Frontend tidak mengeluarkan permintaan API (tidak ada catatan di log backend)

## Penelusuran Masalah

**Masalah muncul di frontend!** Fitur pengurutan seret frontend tidak memicu pemanggilan API dengan benar.

## Langkah Pemecahan Masalah Frontend

### 1. Buka Alat Pengembang Browser

1. Buka halaman detail proyek di browser
2. Tekan `F12` atau klik kanan → "Periksa Elemen" untuk membuka alat pengembang
3. Beralih ke tab **Network**
4. Pastikan permintaan jaringan tercatat (tombol rekam merah harus dalam keadaan aktif)

### 2. Periksa Apakah Fungsi Seret Tercipta

1. Coba seret fragmen dalam koleksi
2. Amati apakah ada permintaan API baru yang muncul di tab **Network**
3. Jika tidak ada permintaan API, berarti kejadian seret tidak ditangani dengan benar

### 3. Periksa Kesalahan JavaScript

1. Beralih ke tab **Console**
2. Coba lakukan operasi pengurutan seret
3. Lihat apakah ada pesan kesalahan berwarna merah
4. Catat pesan kesalahan untuk diagnostik lanjutan

### 4. Periksa Apakah Komponen Dirender dengan Benar

1. Periksa komponen koleksi di tab **Elements**
2. Konfirmasi bahwa penanganan kejadian terkait seret terikat dengan benar
3. Periksa apakah props dan state komponen benar

## Kemungkinan Penyebab Masalah

### 1. Masalah Perpustakaan Seret

**Gejala**: Operasi seret tidak berdampak, tidak ada umpan balik visual
**Periksa**:
- Konfirmasi apakah perpustakaan seret digunakan (seperti react-dnd, @dnd-kit, dll.)
- Periksa kompatibilitas versi perpustakaan seret
- Periksa apakah konfigurasi perpustakaan seret benar

### 2. Penanganan Kejadian Tidak Terikat

**Gejala**: Bisa diseret tetapi callback tidak terpicu
**Periksa**:
- Periksa apakah fungsi callback seperti `onReorderClips` diteruskan dengan benar
- Konfirmasi props komponen diterima dengan benar

### 3. Masalah Manajemen State

**Gejala**: Setelah diseret, state tidak diperbarui
**Periksa**:
- Periksa apakah metode `reorderCollectionClips` di store dipanggil
- Tambahkan `console.log` di awal metode untuk mengonfirmasi eksekusi

### 4. Pemanggilan API Diintersepsi

**Gejala**: Kode frontend dieksekusi tetapi permintaan API tidak terkirim
**Periksa**:
- Periksa konfigurasi axios
- Periksa apakah ada masalah di pemintersepsi permintaan
- Konfirmasi koneksi jaringan normal

## Kode Pemecahan Masalah Spesifik

### Tambahkan Log Pemecahan Masalah di CollectionPreviewModal.tsx

```typescript
const handleReorderClips = async (newClipIds: string[]) => {
  console.log('🔄 handleReorderClips called with:', newClipIds)

  try {
    console.log('📤 Calling onReorderClips...')
    await onReorderClips?.(collection.id, newClipIds)
    console.log('✅ onReorderClips completed successfully')

    message.success('Urutan koleksi diperbarui')
  } catch (error) {
    console.error('❌ onReorderClips failed:', error)
    message.error('Gagal memperbarui urutan koleksi')
  }
}
```

### Tambahkan Log Pemecahan Masalah di useProjectStore.ts

```typescript
reorderCollectionClips: async (projectId: string, collectionId: string, newClipIds: string[]) => {
  console.log('🎯 reorderCollectionClips called:', { projectId, collectionId, newClipIds })

  // ... kode yang ada ...

  try {
    console.log('📤 Calling projectApi.reorderCollectionClips...')
    await projectApi.reorderCollectionClips(projectId, collectionId, newClipIds)
    console.log('✅ API call successful')
  } catch (error) {
    console.error('❌ API call failed:', error)
    // ... penanganan kesalahan ...
  }
}
```

### Tambahkan Log Pemecahan Masalah di api.ts

```typescript
reorderCollectionClips: (projectId: string, collectionId: string, clipIds: string[]): Promise<Collection> => {
  console.log('🌐 API call: reorderCollectionClips', { projectId, collectionId, clipIds })

  const url = `/projects/${projectId}/collections/${collectionId}/reorder`
  console.log('📡 Request URL:', url)
  console.log('📦 Request data:', clipIds)

  return api.patch(url, clipIds)
}
```

## Metode Tes Cepat

Tes pemanggilan API langsung dari konsol browser:

```javascript
// 1. Uji metode store
window.useProjectStore.getState().reorderCollectionClips(
  '86f9aa12-2f35-4618-b265-74b3d9a4cf2d',
  '5e5dafc8-f29a-4705-8e87-b2bb06f2a5de',
  ['3d0bb0b6-dd8d-4105-9219-b1bce74c7b4a', '678a8c4b-16ac-4893-a8d9-1b28c3bb4c81']
)

// 2. Uji pemanggilan API langsung
fetch('http://localhost:8000/api/v1/projects/86f9aa12-2f35-4618-b265-74b3d9a4cf2d/collections/5e5dafc8-f29a-4705-8e87-b2bb06f2a5de/reorder', {
  method: 'PATCH',
  headers: {
    'Content-Type': 'application/json'
  },
  body: JSON.stringify(['678a8c4b-16ac-4893-a8d9-1b28c3bb4c81', '3d0bb0b6-dd8d-4105-9219-b1bce74c7b4a'])
}).then(r => r.json()).then(console.log)
```

## Hasil yang Diharapkan

Jika semuanya normal, Anda seharusnya melihat:

1. **Tab Network**: muncul permintaan PATCH ke `/projects/.../collections/.../reorder`
2. **Tab Console**: melihat output log pemecahan masalah yang terkait
3. **Response**: menerima `{"message": "Collection clips reordered successfully", "clip_ids": [...]}`
4. **Pembaruan UI**: urutan fragmen dalam koleksi diperbarui seketika

## Langkah Selanjutnya

1. Lakukan pemecahan masalah sesuai langkah di atas
2. Catat pesan kesalahan yang ditemukan
3. Telusuri masalah spesifik berdasarkan pesan kesalahan
4. Perbaiki masalah dalam kode frontend

## Hubungi Dukungan

Jika masalah tetap tidak terpecahkan dengan mengikuti panduan ini, silakan sediakan:
- Pesan kesalahan dari konsol browser
- Tangkapan layar catatan permintaan di tab Network
- Deskripsi langkah operasi yang spesifik
