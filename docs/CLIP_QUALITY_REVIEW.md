# 自动成片质量复盘与主线修复建议

**建议保留当前默认匹配，先修正选段和取景，再评估模板推荐。** 用户按原流程导入、选平台、生成，无需增加选项。一次错误取景会影响所有沿用这条轨迹的模板。双人访谈里，模型甚至选中了裁向听众的版本。

本分支仅交付问题、对照实验和验收建议。主线复现基线为 `31bca19299`（源码 1.8.0，macOS 26.6.2 arm64，25G83）。十条初筛来自 `e16d5d866a` 上带本地实验改动的工作树。只有第 10 条的取景问题在上述 main 单独复跑。其余为待复核线索，不据此归因某个发布版本。

## 先派哪几项

|顺序|问题与证据|建议负责人和交付|
|---|---|---|
|P0-1|切机位后跟错人，主线已复现|构图，按机位重建说话人位置，低置信度保留双人|
|P0-2|5 组疑似截尾，2 组开头残句，结尾检查均缺词级证据|选段与导出，统一边界并复听成片|
|P1-1|原生人名遮挡、投影片缩小、横向作品丢失细节|构图与包装，在最终画幅检查可读性|
|P1-2|指定一条却观察到九条任务，干扰成本和评测|任务调度，明确数量语义并在昂贵步骤前执行|
|P1-3|候选趋同，评审漏判，实验回退混入比较|模板与评测，先筛不可用结果，再比较增益|

## P0-1 说话人标签跨机位失效

[公开访谈来源](https://www.ted.com/talks/bill_and_melinda_gates_why_giving_away_our_wealth_has_been_the_most_satisfying_thing_we_ve_done) 的 932.454–1054.926 秒，英文带角色标签字幕共 655 条。人工对照原画，四处均为右侧 MG 发言。固定视频、画幅、检测结果与切点，仅改变绑定方式。表中为片内时刻对应的最近已开始轨迹段的归一化 `crop_x`，并非人脸坐标。

|片内秒|主线带标签|无标签对照|保留标签，按镜头重算|
|---:|---:|---:|---:|
|31|0.220|0.868|0.868|
|62|0.202|0.854|0.854|
|75|0.200|0.872|0.868|
|88|0.200|0.872|0.868|

[auto_frame](../backend/services/studio/framing_parts/pipeline.py) 汇总全部镜头做一次绑定。有绑定时跳过 dominant 分支。[bind_speakers](../backend/services/studio/framing_parts/speaker_tracking.py) 接受初始票，后续偏离中位数超过 0.18 的投票会被过滤。片内 12.04 秒 MG 票在 0.24 附近，30.7 秒换镜后 31.02 秒的票在 0.75 附近，全局绑定仍为 0.237。当前位置优先级压过了嘴部运动证据。单人正脸也可能只是反应镜头。

**改法**　保留说话人身份，把屏幕位置限制在连续镜头内。切镜后重建位置，按当前标签判断是否有可信绑定。多帧口型、轨迹稳定性和说话时间共同支持时才锁定。反应镜头、抢话或证据冲突时保留双人或原画，避免频繁跳切。保留手动取景优先权。下方实验仅改变绑定范围，尚未实现这些保护。

**验收**　先用合成检测轨迹覆盖左右换位、静默听众特写、标签缺失、同机位对话和误切镜。旧实现须在换位回归中失败。再在实片四处检查发言人，并连续回看切换前后各一秒和全片，核对预览与最终 MP4。四点改善仅证明定位方向，不能当作全片准确率。

<details>
<summary>离线三组对照，可在仓库根目录复跑</summary>

安装项目依赖和本地人脸检测运行时。VIDEO 指向合法取得的同时间轴完整视频，SRT 指向带 MG 等标签的英文字幕。不同剪辑版本、字幕和检测运行时可能改变数值。只读输入，临时目录隔离，进程内替换函数仅用于诊断。此探针不调用云模型、不导出视频。

```bash
python - "$VIDEO" "$SRT" <<'PY'
import os, shutil, sys, tempfile
from pathlib import Path
from unittest.mock import patch

video, srt = [Path(name).resolve(strict=True) for name in sys.argv[1:]]
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp).resolve()
    os.environ.update(AUTOCLIP_DATA_DIR=str(root), AUTOCLIP_APP_DIR=str(root),
                      HOME=str(root), DATABASE_URL="sqlite:///" + str(root / "test.db"))
    from backend.services.studio import jobs, framing, store
    from backend.services.studio.models import Draft
    from backend.services.studio.jobs_parts.framing_packaging import _framing_cues
    from backend.services.studio.framing_parts import pipeline as pipe, speaker_tracking as st
    from backend.services.publish_export import _probe

    raw = store.directory("probe") / "raw"
    assert raw.resolve().is_relative_to(root) and framing.is_installed()
    raw.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(srt, raw / "input.srt")
    cues = _framing_cues("probe")
    print("cues", len(cues))
    start = 932.454
    draft = Draft(id="probe", title="probe", aspect="portrait", layout="crop",
                  scenes=[dict(id="clip", start=start, end=1054.926)])
    info = _probe(video)
    scans = framing.scan_speakers(video, draft.scenes)
    original = pipe.frame_observed

    def local(samples, t, duration, fraction, rows, binding, dominant):
        return original(samples, t, duration, fraction, rows,
                        pipe.bind_speakers(samples, rows), dominant)

    for mode, rows, fn in [("main", cues, original), ("off", [], original),
                           ("shot", cues, local)]:
        with patch.object(pipe, "frame_observed", fn):
            result = framing.auto_frame(video, draft, int(info["width"]), int(info["height"]),
                                        scans=scans, cues=rows)
        track = result["scenes"][0]["crop_track"]
        for t in (31, 62, 75, 88):
            point = [p for p in track if p["start"] <= t][-1]
            print(mode, t, st.speaker_at(rows, start+t), point["mode"], point.get("crop_x"))
PY
```
</details>

## P0-2 先保证一句话能讲完

对照脚本发现 01、03、08、09、10 的末句与同一条源字幕的前缀相符，向后补到字幕结束需要 0.609–2.403 秒。07、08 另去掉开头残句。字幕时间可能含静音，五处都需听原音确认。十组结尾检查均为 `no_words` 跳过，不能计为通过。

- **定位**　在 [content_analysis.py](../backend/services/studio/jobs_parts/content_analysis.py) 的 `_drafts_from_content_clips` 对照 editorial_v2 与普通分支。逐段记录模型区间、完整句修正、草稿时间、实际输出音轨的首尾。核查显式 spans 是否绕过 `_complete_thought_bounds`，目前未证实这是唯一原因。
- **改法**　自动选段统一经过一次边界检查。优先用词时间和停顿，其次用相邻字幕及标点。缺词时记录证据不足，禁止固定加两秒拖入下一句。仅延伸连续源区间，尊重用户范围和手剪边界。确定区间后同步重建字幕、取景和包装时间轴。
- **验收**　保留原始输出，逐条复听前后各三秒，对照源音。覆盖无词级 SRT、说话人交接、断续多段、末尾静音及硬范围。单列跳过数。30–55 秒是本次软目标，原始结果短 2、符合 3、长 5，单独评估时长偏好，避免为达标截断句子。

## P1-1 保护画面里真正要看的东西

从 [取景入口](../backend/services/studio/jobs_parts/framing_packaging.py) 到 [HTML 合成](../backend/services/studio/packaging_html.py) 共用按镜头记录的保护区域，标明脸、手和演示物、投影、原生文字的位置与时间。按实际模板窗口变换坐标，检测最终合成帧。原生字幕与转写内容一致时去重，人名条仅避让。先移位或调整字幕行数，再换轻模板。投影过小时切回原图细节，保留人物表达段的全屏实拍。

验收以 04 人名完整、06 地图可读、09 假肢可见为正例，另测姓名条消失后恢复排版及双语字幕。用手机尺寸复看镜头首中尾和切换点。自动检测无告警仍需抽查，04 已出现漏判。

## P1-2 自动出片数量要在分发前生效

首个样本设置 `max_clips=1` 后观察到 9 个任务。后九组实验进程将 `AUTO_RENDER_LIMIT` 限为 1，无法证明产品行为。先区分生成的草稿、自动渲染任务和平台副本。

核对 `quick_output_runner.start` 的提示和 ImportOptions 存储，再追到 [variants.py](../backend/services/studio/jobs_parts/variants.py) 的 `_render_limit`、`_automatic_drafts` 和 `_initial_derive`。建议以独立选段计数，先按分数截取，再为各平台分发，在包装预取与文案调用之前执行。其余草稿保留按需导出。旧任务无显式限制时保留原行为。

验收用 9 个有效候选测试上限 1、3、未设置，检查单平台、双平台、任务恢复和手动追加。比对持久化配置、入队数及真实调用计数，未入选项不得触发自动包装。

## P1-3 推荐要允许轻包装胜出

1. 先检查输入与渲染能力。区分资源缺失、经典样式字段与 HTML 草稿不兼容、超时和模型不可用。记录请求模板、实际模板、回退原因和耗时。失败结果保留在可靠性统计中，禁止将回退画面记为原模板胜出。
2. 基础字幕常驻候选。对通过保护区域检查的结果按构图差异去重，再比较信息可读性、节奏和视觉增益。无明显收益时保留基础字幕。沿用现有自动匹配，尊重用户指定模板，无新增选择页或默认付费审片。
3. 分两轮验收。先冻结同一未人工修改的选段和音轨，只换包装。再从导入独立跑到导出，保留失败和跳过。新样本按访谈、实操、投影、多人和中文分层，随机左右顺序，全片真人盲评发布意愿，允许都不发。分别报告胜、负、平、弃权、回退及耗时。修正前后不得混算。

## 十条样本索引

区间为首次原始选段的源片秒数。人脸和抖动为旁路检查信号，分别 3 和 5 组，08 重叠。末列为模型抽帧首选，「轻」指「只留原声」模板，「基础」为基础字幕。

|组|内容|源片区间|需复核的画面或实验条件|首选|
|---|---|---|---|---|
|01|童年的蘑菇屋|0.695–20.035|人脸，姓名条残缺，末尾补到 20.746|轻|
|02|鸡皮下的黄油|104.860–122.329|抖动，操作近景太小，云端包装回退|基础|
|03|iPod 开箱|412.420–529.285|抖动，局部切脸，末尾补到 529.894，另清理实验字幕时间码和重复句|轻|
|04|布朗尼试吃|103.445–140.400|人名被压住，群像难辨|都不发|
|05|铃铛工厂|612.670–652.760|检查均跳过，音乐标记进入字幕|未返回|
|06|机器人制图|709.845–814.760|投影地图太小，预选走本地排序|轻|
|07|古典音乐|1132.970–1193.285|抖动，侧脸裁切，开头改至 1135.509|轻|
|08|街头艺术|1254.645–1309.310|人脸及抖动，宽图细节丢失，改为 1255–1310|未返回|
|09|假肢与运动|404.997–519.734|抖动，主体不全，模板超时，末尾补到 520.997|基础|
|10|双人访谈|932.454–1054.926|人脸，跟错人，末尾补到 1057.329|轻|

### 证据范围

7 条 TED 和 3 条其他公开视频，英语、舞台演讲偏多。Studio 后端一键制作，本地视频及字幕输入，TikTok 竖版，未重新做 ASR，未验证安装包 UI。每组取首个入队输出，另做基础字幕、默认包装、三个推荐候选的同音轨对照，统一移除品牌片尾。10 个原始结果和 50 个对照文件均可解码。部分实验导出补齐模板资源、清除旧样式或放宽超时，不能据此认定默认配置可稳定导出。

实验目录 372 项，其中 360 项有视觉档案。30 个推荐位覆盖 17 种模板，轻模板入围 8 组。每组抽 8 帧随机排列，同一模型参与预选与审片，轻模板获选 5 组、基础字幕 2 组、都不发 1 组、未返回 2 组。样本不足以推断整个模板库质量或真实用户留存。原始素材、日志和投票均未随文档上传。
