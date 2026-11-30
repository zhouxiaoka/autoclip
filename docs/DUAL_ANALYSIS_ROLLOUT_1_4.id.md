# Rencana Rollout Dual Analisis dan Peluncuran 1.4

2026-09-26, disesuaikan dengan konfirmasi pengguna terbaru. Tujuannya adalah menyatukan pengalaman, memilih cara pemrosesan berdasarkan kemampuan dan biaya; tidak memaksa pengguna lama untuk meningkatkan pipeline visual. Rencana ini mencakup pengembangan, verifikasi, dan materi peluncuran, peluncuran eksternal tetap memerlukan penerimaan dan otorisasi pengguna. Dorongan otomatis yang ada hingga 27 September, tidak memperpanjang secara mandiri karena rencana ini.

## Keterbatasan Produk Tetap

Di底层 mempertahankan dua jalur analisis subtitle dan visual, pintu masuk/konfirmasi/proyek/editing/pengemasan/ekspor bersama. Preferensi pengguna adalah「analisis subtitle/harga rendah/pilihan cerdas/analisis visual」. Model memiliki kemampuan multimodal hanya berarti tersedia, tidak berarti diotorisasi untuk dipanggil setiap kali.

- Pengguna lama yang kekurangan field preferensi baru default ke analisis subtitle; menyimpan konfigurasi visual saja tidak mengubah preferensi.
- Panduan pengguna baru dapat merekomendasikan pilihan cerdas, pengguna menerima lalu menyimpan; hanya model teks masih dapat menyelesaikan alur kerja subtitle.
- Mode subtitle tidak boleh memanggil interface visual untuk skrining awal impor, rekomendasi, analisis正式; terlebih dahulu memeriksa kemampuan subtitle/transkripsi lokal, ketika hilang jelaskan langkah selanjutnya, pertahankan materi. Hanya konfigurasi model teks sudah cukup, tetapi tanpa sumber subtitle masih memerlukan transkripsi yang tersedia atau SRT dari pengguna.
- Pilihan cerdas terlebih dahulu menggunakan informasi sumber, ketersediaan subtitle, rasio dan permintaan pengguna; jika memerlukan skrining visual berbayar, perlu dijelaskan terlebih dahulu dan diaktifkan oleh pengguna dengan skrining terbatas. Tidak boleh diam-diam memanggil model visual hanya untuk menentukan apakah menggunakan visual.
- Halaman konfirmasi menampilkan cara yang direkomendasikan, dasar, model, dan informasi biaya yang diketahui. Ketika tidak ada estimasi penggunaan yang andal, tidak menampilkan jumlah fiktif. Memungkinkan mengubah cara produksi/membatalkan jenis produksi; pemahaman正式 masih memerlukan konfirmasi eksplisit.
- Ketika visual tidak tersedia atau tidak sesuai, berikan peringatan jelas, tidak melakukan upgrade model diam-diam atau beralih ke jalur berbayar lain. Analisis subtitle tidak menjamin pengidentifikasi aksi game tanpa dialog.
- Pemotongan konten/highlight/edit draft promosi adalah jenis output, subtitle/visual adalah cara analisis, tidak dapat menggunakan枚举 yang sama. Template, komposisi, subtitle, editing, dan ekspor terbuka untuk kedua sumber; panggilan model tambahan seperti penulisan ulang teks perlu dipicu secara eksplisit.

## Eksekusi Berdasarkan Ketergantungan

| Urutan | Pekerjaan dan Pengiriman | Standar Lulus | Status Saat Ini |
| --- | --- | --- | --- |
| 1 | Perbaikan dasar impor 1.3.5: Scope Path, isolasi file sementara tugas | Tanpa subtitle dapat masuk ke transkripsi; unduhan konkuren nama sama dan file sisa tidak mencampur proyek; regresi impor lama | Sudah diperbaiki; 23 item regresi terkait lulus |
| 2 | Kontrak konfigurasi dan kompatibilitas mundur: preferensi analisis, kemampuan model, sumber/rekomendasi/konfirmasi hasil disimpan terpisah | Proyek lama/konfigurasi lama perilaku field hilang不变; menyimpan model multimodal tidak otomatis mengubah mode; API menolak nilai ilegal | Sudah diimplementasikan: #201-202; konfigurasi lama default subtitle, rekomendasi dan snapshot konfirmasi terpisah |
| 3 | Rute dual backend dan batas biaya | Matriks 3 preferensi×visual config ada/tidak×subtitle ada/tidak; mode biaya rendah panggilan visual adalah 0; jumlah analisis正式 sebelum konfirmasi adalah 0; retry tidak memanggil biaya ganda | Sudah diimplementasikan: #202, #204-208; otorisasi offline/matriks gagal lulus,链路 model nyata masih待 penerimaan |
| 4 | Impor/konfirmasi interaksi bersama, pengaturan dan teks 8 bahasa | Tidak ada pintu masuk game baru; dapat melihat rekomendasi dan koreksi; model/subtitle hilang dapat pulih; kedua sumber berbagi editing dan pengemasan | Sudah diimplementasikan: #203, #205, #209; preferensi 8 bahasa/konfirmasi, bukti subtitle lokal dan editing unified, alur原生 lengkap待 penerimaan |
| 5 | Efek sampel nyata dan catatan biaya | Baseline subtitle wawancara dipertahankan; pertama terima parkour, lalu perluas synth/driving; catat batas event, salah pilih, waktu modifikasi, waktu pakai, dan usage; setidaknya satu set复看 pengguna | Sedang berjalan: sampel visual nyata 347.921 detik ungkap timeout dan kandidat panjang batch gagal, masing-masing diagnose/perbaiki; kreativitas multi-game dan usage masih待 penerimaan |
| 6 | Kandidat final, proyek lama dan回归 desktop | Repack submit final; import→konfirmasi→editing→download disk macOS dan Windows nyata; versi upgrade dan rollback; versi/artifact konsisten | Sedang berjalan: #210 internal RC1 macOS包运行时/签名通过; Windows build,原生 save dan upgrade待 penerimaan |
| 7 | Sinkronisasi website, README dan materi release | Copy对应已验收能力; demo dari produk nyata; versi download, versi rilis fitur pertama terpisah; aliran data privacy akurat | Sudah ada naskah review LAUNCH_1_4_REVIEW.md; demo nyata dan上线 masih bergantung pada 5, 6 |

Sesuai persyaratan pengguna terbaru, setiap perbaikan atau fitur independen branch dan PR terpisah; ketika bergantung pada kandidat 1.4 yang belum di-merge,建立依赖PR dengan baseline codex/1.4-integration, tidak langsung menumpuk commit atau auto-merge. Pertahankan materi workspace utama. Periksa dua branch kemampuan konfigurasi yang ada terlebih dahulu, hindari pekerjaan ulang. Switch fitur tidak dapat「import langsung otomatis正式分析」.

## Paket Pekerjaan Pendukung Website dan Release

Asumsi homepage:「Ubah yang terbaik dari video panjang menjadi video pendek yang dapat dibagikan.」Copy sekunder menjelaskan cara produksi yang direkomendasikan setelah impor, pengguna konfirmasi menghasilkan potongan, highlight, atau draft promosi, editing dan export di workspace yang sama. Pertahankan scenario wawancara/kuliah, tambah halaman scenario game; tidak mengubah produk hanya untuk iklan game.

Pengiriman simultan:

1. Tiga langkah alur homepage,对照 subtitle/visual kemampuan dan biaya, halaman scenario game; sinkronisasi versi website hanya memperbarui informasi download, tidak otomatis mengubah versi rilis fitur pertama.
2. Material入门 dengan hak penggunaan, panduan konfigurasi model visual dan tutorial subtitle biaya rendah; menampilkan kandidat choice dari original yang sama, koreksi manual dan export nyata.
3. Penjelasan privacy,提示 halaman pengaturan, FAQ dan README sinkronisasi: editing lokal; analisis subtitle cloud mengirim teks, analisis visual cloud mengirim frame sample dan teks terkait; hanya saat publish mengunggah video final ke platform target. Hapus komitmen biaya rendah tetap umum.
4. Tampilan 8 bahasa, bahasa website existing, link install/download, changelog dan batasan known对应同一发布范围; 6 template tidak perlu perluas, karaoke tunda.
5. Lanjutkan saklar privacy untuk统计 import, rekomendasi, konfirmasi, draft, editing dan export sukses, bedakan klik download dan save actual; tidak boleh mencatat content materi, kunci, URL dan field sensitif baru.

## Penjadwalan dan Ambang Keputusan

26 September pertama selesai langkah 1 dan fix kontrak dual pipeline; kemudian develop 2→3→4, persiapan sample 5 dan draft copy 7 dapat berjalan simultan. Setiap langkah lulus lalu lanjutkan依赖项, jangan gunakan tanggal menggantikan penerimaan. Jendela 27 September评估 dengan evidence届时: scope dual pipeline baru belum diimplementasikan, kualitas nyata dan跨platform acceptance juga belum selesai, tidak menjanjikan kondisi release正式发布 dalam satu hari.

Jika tidak dapat memenuhi L2 dan ambang install 1.4 original, laporkan gap aktual dan sarankan menyesuaikan tanggal atau tentukan scope versi test yang terkontrol; versi test juga tidak dapat mengklaim「one-click scale」. Tanpa konfirmasi scope tidak otomatis turunkan target kualitas buy volume hanya menjadi dapat export. Final发布/website上线前提供可审阅产物，按届时用户授权执行。

## 26 September: Peninggalan Dasar Preferensi Analisis Independen

`codex/analysis-preferences` menambah kontrak analysis-preferences.json independen: subtitle / auto / visual, default subtitle, persetujuan skrining visual default tertutup. Konfigurasi model tidak mengubah preferensi; mode subtitle menolak membuka skrining visual. Validasi ketat nilai ilegal, simpan atomik, file rusak jelas error dan pertahankan file asli.

Ini hanya storage internal dan判断权限 murni, tidak mengekspos API atau mode selector, tidak mengubah rute import dan analisis正式 existing; tidak dapat mengklaim produk sudah memenuhi zero visual call mode subtitle. PR berikutnya akan接入 rute, snapshot konfirmasi dan API, lalu接入 pengaturan dan interaksi impor.

Verifikasi: 19 item test preferensi baru dan 31 item test smart import existing semuanya lulus; file baru Ruff E9/F63/F7/F82 lulus. Test menggunakan direktori terisolasi dan model simulated, tidak memanggil interface berbayar.

## 26 September: Rute Otorisasi Backend (Draft PR independen,依赖#201)

`codex/analysis-routing`接入偏好API、导入方案偏好快照、recommended_analysis和确认时confirmed_analysis。字幕模式不执行视觉初筛；无初筛许可的auto使用本地保守建议，不伪称AI识别。确认可显式校正subtitle/visual，校验失败保留待确认状态；修改全局偏好不改变已生成方案。正式视觉制作检查已确认路线。

当前适配范围：内容切片仍走原字幕管线，高光/推广仍使用视觉事件管线。字幕来源的高光/推广适配、更加准确的本地证据推荐、前端模式校正和八语文案尚未完成。本PR须保持草稿，不能单独合入供用户使用；旧视觉专用端点也尚未纳入全局偏好治理，不能把统一导入测试泛化为全产品零视觉调用。

已有视觉导入测试显式启用视觉偏好；新增测试覆盖3种模式×2种配置×2种字幕状态下未授权初筛调用数为0，以及导入→确认的字幕执行、配置变更不升级、非法选择保留暂存、偏好API严格校验。均不调用付费接口。

验证结果：首次相关+Studio回归156通过，1个旧用例缺少显式视觉确认而失败；更新该用例后相关65项全部通过（涵盖此前64项及修正用例）。其余Studio用例未改动。变更文件关键Ruff规则通过，jobs.py的5处异常闭包F821在基线中同样存在，不宣称全文件Lint通过。

## 26 September: UI Pengaturan Mode dan Konfirmasi Impor (依赖#202)

`codex/analysis-mode-ui` menambah kategori pengaturan「Cara Analisis」, dapat menyimpan preferensi subtitle/auto/visual, skrining berbayar check terpisah, kembali ke subtitle hapus persetujuan. Halaman konfirmasi impor menampilkan rute kali ini, model visual dan penjelasan data/billing, dapat mengoreksi rute; tidak cocok dengan jenis produksi atau konfigurasi visual hilang mencegah submit dan memberi peringatan, pertahankan konten dipilih. API konfirmasi secara eksplisit membawa analysis_mode. 8 bahasa mencakup copy UI baru.

Verifikasi: 108 item test frontend lulus, type, ESLint dan production build lulus. Browser nyata lokal front-end verifikasi pengaturan baca, mode auto save dan refresh persist, skrining berbayar off; data di /tmp/autoclip-mode-ui-check, tidak menggunakan proyek pengguna atau memanggil model. Screenshot /tmp/autoclip-analysis-settings.png. Mode mismatch, capability missing dan konfirmasi parameter halaman konfirmasi ditutupi oleh component interaction test, belum selesai video nyata browser end-to-end acceptance.

Masih memerlukan adaptasi highlight/promosi sumber subtitle,治理端点 biaya rendah lengkap, rekomendasi bukti lokal dan sampel nyata/跨platform acceptance. Item ini tetap draft, tidak dapat mengklaim dual pipeline selesai atau kandidat dapat release.

## 26 September: Adaptasi Highlight Subtitle (依赖#203)

`codex/subtitle-highlights`复用本次字幕管线的titled_clips，不读取旧项目残留候选，不增加视觉或文案模型调用。按已有final_score选择最多6个完整语义范围，过滤非法/越界和高度重叠范围；不按目标时长拆碎。生成origin=subtitle-highlight草稿，进入相同编辑/导出模型。内容切片与字幕高光同选时共享一次字幕管线，失败也不重复尝试。原字幕管线包含转写、文字模型和已有切片渲染，不代表整个任务免费或免渲染。

确认页允许字幕+高光，八语提示同步范围；推广仍明确要求视觉。字幕高光依据讲话语义，不承诺识别无对白游戏动作。

验证：49项字幕/路由/导入相关测试通过；补充真实导入→确认字幕高光→编辑保存API测试后新增模块5项全部通过（与前述4项重叠）。108项前端测试、类型、Lint和生产构建通过。模型与字幕分析结果模拟，源视频为测试夹具；不视为真实文字模型或真实样本效果验收。下一步补旧端点授权治理、本地推荐证据和真实样本对照，推广字幕来源仍未适配。

## 26 Malam: Batas Konfirmasi Entri Re-analisis Lama

Cabang independen codex/legacy-analysis-confirmation,依赖#204。旧项目POST /studio/{id}/analyze此前根据是否存在smart_import直接调用视觉分析，绕过新偏好及确认。现统一转换ImportOptions并进入inspect_project，沿用旧创意输出类型但不将它当作视觉授权；字幕模式无视觉初筛，正式制作等待确认。保留旧草稿、原素材与输出偏好。相关48项离线回归通过，新增3种旧项目目标的真实API测试，模型调用与确认前生产均设为失败哨兵。未调用付费模型。

自动执行提示已同步独立PR依赖链和最新双链路范围，仍在9月27日结束，不自行延期。此修复仅关闭旧重分析入口；文案重写、翻译等模型费用边界仍需逐项审计，不宣称所有付费端点已完成治理。

## 26 Malam: Penyelesaian回归 CI Lengkap

Periksa remote #204/#205 temukan backend gagal: test_stage_annotation_and_quick_fallback_preserve_diagnostics masih default config visual即初筛，新契约下实际local，因此超时断言不成立。独立修复分支codex/vision-consent-ci让该超时用例显式授权auto+visual_screening；新增未授权时零provider调用且不伪造超时诊断的反向用例，不回退产品权限规则。其余远程前端、Docker及文档检查通过。完整后端本地回归结果见本次PR记录，远程新提交需单独核验。

下一项成本边界：text_json在文字模型不可用时自动使用视觉接口，影响文案重写及导出翻译。需先移除隐式回退或设计明确授权，再增加字幕推广生成；不能沿用该隐式升级路径。剩余大项包括本地推荐证据、真实模型样本质量/成本、最终原生安装/升级/Windows、官网材料及依赖PR集成。依赖草稿尚未合并，不以单项测试代替RC验收。

本轮完整backend/tests回归549项通过（32项既有弃用等警告），修改测试的关键Ruff规则通过。新远程CI仍需核验；旧PR提交的红灯不会因子PR修复自动变绿。

## 26 Malam: Tugas Teks Dilarang Upgrade Implisit ke Interface Visual

Cabang independen codex/text-model-no-fallback,依赖#206。text_json用于文案重写及导出翻译，此前文字模型不可用会自动调用视觉接口。现在缺文字模型明确失败，模型调用失败也不切换provider；正常文字请求保持原行为。视觉模型配置不再影响文字任务路由。27项相关测试通过（新增可用性矩阵/失败不回退、视觉诊断与现有翻译测试）。此变更尚未增加字幕推广，后续基于明确文字模型调用开发，不称买量质量已达标。

## 27 September: Draft Promosi Sumber Subtitle (依赖#207)

Cabang independen codex/subtitle-promo。字幕确认现在支持promo，沿用本次文字管线的完整语义候选；最多6个候选、每个仅传1500字的对应字幕证据，一次额外文字模型调用返回最多3条草稿。不发送无关字幕，不调用视觉接口；缺字幕证据先失败，模型不能更改边界或引用无效候选，同片段重复方案去重。生成subtitle-promo进入共同编辑/导出模型，使用既有v6模板。不将标题变体或可编辑草稿称为买量质量完成。

确认界面八语提示额外文字调用和人工复核；两种来源均可制作推广草稿。文字模型不可用沿#207明确失败，不回退视觉。高光与推广同选复用一次字幕分析。目标仍待真实样本评测，文案事实准确性只能由提示约束和人工复核，不能保证模型绝无虚构；模型不改变源片段边界由结构化验证保证。

针对性后端26项、前端108项、类型和Lint已通过；完整后端及构建结果见该PR。测试模拟文字模型，无付费调用。尚未完成真实输入到导出的视频观感、实际费用及跨平台安装验收。后续继续本地快速推荐证据、真实样本对照、集成候选/安装与官网材料，9月27日窗口不替代验收。

最终本地验证：完整backend/tests 561项通过（32项既有警告）、前端108项、类型、ESLint、生产构建通过；新增后端关键Ruff通过。远程CI需在提交后单独核验。

## 27 September: Rekomendasi Subtitle Lokal Terbatas (依赖#208)

Cabang independen codex/local-import-evidence。低成本/未授权视觉初筛的自动推荐读取视频同目录input.srt，最多256KiB；解析有效且位于原视频范围内的非空字幕，合并覆盖时长、按时间范围去重。不调用文字/视觉模型、不启动转写、不将文件名猜作游戏类型。可用字幕建议content；至少3个不同范围且联合覆盖5秒才额外建议highlight，这是可制作性的保守启发式，不是质量评分。推广不因存在字幕自动勾选，用户仍可补选。

缺失字幕说明需要转写或用户提供字幕（不声称已确认有语音）；损坏、读取失败、过大或全越界不自动勾选，保留手动选择和素材。返回local_evidence仅含状态/数量/覆盖时长，不带字幕正文或本地路径。手动明确目标优先，保持原画幅与原语言，不虚构内容类型。旧项目字幕保存在其他目录的发现，以及转写模型准备情况仍需后续结合项目上下文扩展。

73项针对性回归通过；补重复字幕防膨胀后模块8项通过；前端108项、类型、Lint、生产构建通过，后端变更关键Ruff通过。完整回归结果在PR记录。所有验证为隔离测试，不调用模型，不作为真实素材质量验收。

完整后端回归568项通过；最后重复字幕去重调整另跑模块8项通过。新提交线上完整CI需独立核验，不沿用#208的绿色结论。

## 27 September: Pembaruan Scope Penerimaan

Pengguna konfirmasi暂无Windows验收电脑，先推进macOS，Windows原生安装/导入/保存保留待验收。macOS官方1.3.5非空受控夹具升级、旧片进入共享编辑器导出、停机完整备份回退及原生列表复核通过；候选DMG挂载/隔离空数据启动通过。六条真实高光已全部竖屏渲染和解码。详细证据与范围限制见 [RC_ACCEPTANCE_1_4.md](RC_ACCEPTANCE_1_4.md)，仍未批准外部发布。

## 27 September: Perbaikan Rasio Otomatis Didorong Penerimaan Native (#213)

Rantai原生 nyata生成6段高光与3条推广并成功导出保存；发现切换分析方式后推广自动参数沿用原画幅，另开#213修复。按目标冻结参数，高光遵从建议、自动推广9:16，用户指定优先，确认摘要同步。587后端/108前端、类型、Lint及代码提交5项远程CI通过；新macOS包原生确认→本地结果回放→竖屏导出下载与解码/哈希/签名通过，无新增付费调用。明细见RC_ACCEPTANCE_1_4.md。Windows仅构建通过，用户明确后置实际验收。多游戏和创意质量、集成与发布批准仍未完成。
