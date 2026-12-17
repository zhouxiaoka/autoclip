# AutoMotion · 整条 Clip 的视觉导演

## Studio 竖屏导出

任务或 Studio 草稿显式开启 AutoMotion 后，`jobs_parts/render_export.py` 在普通包装导出完成后运行 `automotion.beta.decorate`。适用于 6 到 120 秒的 9:16 成片，需要片段字幕、可用的本机 GL 环境以及已允许分析画面的视觉模型。用户开启功能后可能产生模型费用。原声和已有剪辑时间线保持不变。此路径没有自动音效、运行任意着色器或预览时实时三维渲染。

1. 按实际剪辑顺序映射片段字幕，取 12 帧组成联系表，前三个采样点集中在开场。导演接收时间和画面，按整条片子返回 JSON。只使用片段内素材。分析和审片前分别检查画面权限。
2. `opening` 可以是从第 0 秒开始的三维镜头、预示后文的实拍细节，或空值。只有开场可以预览稍后出现的已采样细节。后续镜头放在 `shots`。两个字段会被合并成同一条时间线，旧版仅含 `shots` 的设计仍可加载。合计最多十段、36 秒，每段 1 至 5.5 秒。开场、主体和结尾各自需要解释什么由导演规划。
3. 三维镜头定义几何、材质、位置、分段运动以及相机起止点和可选中间点 `via`。两段轨迹都要检查眼点与目标的距离。玻璃材质采用实时透明混合和环境高光，存在相交透明物的排序限制。实拍细节从一张已采样帧推近，动作可能暂时停止。
   连续镜头可以用 `carry: true` 继承前一段三维模型结束时的物件位置、尺寸、转角、相机与目标点。用 `eye` 指定相机终点，`changes` 按物件索引修改运动，`add` 追加部件。展开后每段仍受 16 个物件组与 80 个实例上限约束。相邻镜头相机衔接、目标一致且前段未指定退出动作时，使用同一帧时钟渲染，内部不淡入淡出。审片后重新分组，删掉的段落会露出原片，后续镜头仍保留设计时的起始状态。

   三维层以 648 像素宽绘制，使用固定光源的 1024 像素深度贴图计算投影。透明玻璃与发光件不参与投影。时间覆盖包含转场，不能用于推断理解度。
4. 可选 `exit` 用归一化原点、方向、曲率、分格与时长比例控制实拍显露。单格是连续遮罩，多格逐格透视翻转。固定渲染器只接受受限数据。保护底部字幕区，顶部与中间的原生文字仍需复核。
5. 按顺序把每段的三组原画与合成图交给审片。审片只能以索引保留镜头，可删除开场或全部镜头。无有效镜头时返回 `quiet`，异常时保留普通成片并返回 `fallback`。成片校验并替换成功才记录 `motion_intervals` 与 `motion_beats`。成片卡时间点对应已保留镜头，不能用提案数量代替实际覆盖率。

验收时固定选段、字幕、画幅和基线。分别统计开场提案、前三秒实际生效、不同类型镜头数量、最长无动效间隔与回退原因。人评比较整片，分开记录愿意停留、融合度、信息增益与发布意愿。回退、无变化及被否决的提案都应保留在记录中。

## 独立 CLI 实验入口与实际范围

本分支在独立 CLI 实现了整片规划、逐场状态编译、同源候选检索与回放。以下原始设计保留作路线图，独立 CLI 规划器和上面的 Studio 导出路径分别实现。多区间变速映射和声音设计仍待实现。已有自动模板、克隆风格和自由动画入口保持原行为。

从仓库根目录运行，环境需安装后端依赖、FFmpeg、Playwright 和 Chrome。输入为一段未变速的 16:9 恒定帧率短片，最长 600 秒，可提供原始长片与剪点。导出为 720×1280，复制短片原音轨。字幕 JSON 是以秒为单位的数组，如 `[{"start":0,"end":2,"text":"一条完整的原话。"}]`。短片字幕使用输出时间，索引使用原片时间。索引可省略。每个输出目录必须是新目录。

```sh
PYTHONPATH=. python scripts/automotion_direct.py clip.mp4 cues.json run-1 \
  --original long.mp4 --start 72.2 --index transcript.json --allow-model

PYTHONPATH=. python scripts/automotion_direct.py clip.mp4 cues.json run-2 \
  --original long.mp4 --start 72.2 --index transcript.json --replay run-1/plan.json
```

只有显式选择 `--allow-model` 才会将帧、字幕、候选及草案发送给已配置的视觉模型。先规划一版镜头，再用未裁切的原始帧、整片字幕、草案轨迹与同源候选重构整片。模型可完全放弃图解、改写每个镜头或要求重剪。默认不加额外纠错请求，`--retries 1` 可为每个阶段增加一次结构纠错。服务商传输层另有自己的重试策略。要求重剪时直接停止。回放不调用模型。原片、剪点、字幕、候选或输出规格绑定发生变化会使回放失效。绑定用于发现意外错配，不能证明输入文件可信。

- `binding.json` 保存素材摘要、时间、字幕和候选。四个缩略帧用于排除明显错片，无法证明跨镜头实体一致。词项重合排序只提供至多六段候选，每段四秒。模型查看每秒一帧后可选用或放弃。相同对象、语境与时间仍需人审。
- `plan.json` 保存可回放草案和最终方案。对象以稳定名称登记，show 控制出场，carry 继承最后一次已验证的位移、缩放、旋转和透明度。连续交接不做整层淡出。按完整事件检查 SVG 引用和预算，拒绝缺少首次出场、属性冲突、覆盖原生字幕区间和部分数字单位错误。没有覆盖所有数值语义或自动 OCR 验证。
- `timeline.json` 将每次出现的镜头编为左闭右开输出帧区间，列出原画面位置、原声帧、语句、图解、观看目标和交接。画面替换不修改口播时间。仅成功导出才有 `clip.mp4` 和 `receipt.json`。失败文件留在新目录，不能作为成功结果。输出包含用户内容，应保留在本地。
- `backend/tests/test_clip_director.py` 覆盖状态继承、原片映射、素材失效、渐变引用、无图解、同源边界和重剪否决。实际验收还需用同一整段口播分别导出三版，校验音轨、帧数、跳播及人评。禁止把这些媒体、逐字稿和模型响应提交到公开仓库。

## 实拍开场与图解融合

在上述首次运行命令后追加 `--source-edit` 可选用实拍强化。这个开关会在原有两轮之外再请求两次视觉模型，纠错预算也按阶段生效。它会发送同一短片的开头密集帧、全片抽帧、字幕、镜头设计和绘图对象摘要。默认路径没有额外调用。离线重放直接使用带有 `picture` 的 plan.json，不要再传此开关。旧计划仍可原样回放。

先设计真实镜头的首个视觉变化。可沿用当前动作，或在前三秒内用最多 2.5 秒的同 Clip 后文镜头展示口播对象，始终保留当前原声和字幕。后文画面不应改变因果、时间或说话人，应人工核对预示镜头与原生文字。弱细节特写会和较宽视野比较，明显丢失信息时先放宽首帧，再规划图层。

再根据实际裁切后的开头四帧，规划实拍区域形状、位移、景深与回落节奏。图层从正在播放的原图采样，最多 0.96 秒后回到正常画面。形状没有逐帧分割跟踪，快速移动、遮挡或硬切处可能错位。原有图解允许整体撤掉，保留的对象可使用现场光色和纹理，接管画面时虚化底图。此路径保留原有 SVG 主体，不保证生成写实三维物体。

`timeline.json` 中的 `overrides` 优先于原镜头。两个帧号分别对应输入短片的视觉采样和原声位置。比较时分开记录首次实拍变化和第一次解释性图解，不把前者提前当作后者提前。首轮复核重点是三秒停留意愿、转回原片时能否认出主体、是否重复字幕和图解遮脸。

## 原始设计与后续工作

以下为实施前的设计基线。代码基线为 main 880128148 与 codex/automotion-document 6f1419fe7。两者各有 15 和 26 个对方没有的提交。以下路径以 backend/services/studio 为根，实验模块位于 automotion/。先在现有实验分支验证，接主线前重新核对差异。

## 一、用户拿到什么

长片选段完成后，用户点生成，得到一条能独立看懂的短片。自动模式可以保留整段人物，也可以围绕同一对象跨几句话组织原片、图解和运镜。选定模板或克隆风格的用户继续走原路径。首版仅在实验入口启用 9:16，保留原声，锁定剪点和时长。模型可以报告缺据、建议换切点，不能偷偷改口播、补一句结论或自行延长成片。

最小验收问题是，观众能否看懂上一镜留下的东西，在下一镜发生了什么，以及为什么。可发布性与视觉惊艳分别投票。仅有更密的字幕、更多镜头或更长的动画不算收益。

## 二、现在谁决定什么

| 路径 | 已有能力 | 约束与处理 |
|---|---|---|
| main 自动与手动 | jobs_parts/variants.py 的 _dispatch_pending_variants 对 queued 变体调用 _j.export。手动入口见 api/v1/studio_routes/editor_export.py。jobs_parts/render_export.py 先 render_draft，再按 Labs 开关对 MP4 调 studio_bridge.apply_automotion_post_packaging。v11/engine.py 从字幕取指标、选样式、生成透明层，失败保原成片。 | 此时画幅与包装已经烤入，重构画面代价高。SRT 还可能退至源片时间。新路由必须拿到草稿与剪辑映射。zero_key_pipeline.py 直接调 render_draft，不能假定所有调用都走导出任务。 |
| 实验 Studio | studio_motion.py 的 prepare_motion / compile_plan 绑定草稿、来源修订、占用区和样式，重编时校验事件身份。motion_document.py 管理可编辑事件。 | 复用时间映射、版本校验和占用区逻辑。现有编译输出是透明层，无法单独控制原片采样。旧文档按原版本读取。 |
| 实验 CLI | scripts/automotion_clip.py → clip_package.package。clip_camera.brief 已要求一并设计镜头与场景。free_director.direct 使用 24 张投影后帧、整段字幕、镜头起点、字幕位置及场景意图。explain 是另一条导演路径。 | free 路径合成前清空 scenes 和 art，保留已定镜头，再叠 Film。创意只以意图串联。让美术能反提构图约束，最终只编译一个计划。 |
| 动画与复核 | free_scene.Event 自带 SVG 和 moves。单事件 1.2–9 秒，最多 8 个、合计 24 秒，互斥且避让 native。free_runtime 在事件切换时重建树。Review 只能 drop。cadence 补空档，cutaway_direction 可重绘。 | 限额先保留为旧引擎保护。跨镜身份和末态应属于计划，不能依赖 DOM 恰好还在。删一段须复核下游引用。 |
| 素材与镜头 | short_story 可查相邻文稿并提出选段，evidence.retrieve、visual_search.diversify 提供素材候选，clip_camera 有投影保护，scene_edit 有转场。clip_render 走 720×1280 并复制音频。 | 这些实验能力没有自动汇成上述 CLI 的统一输入。抽出可复用函数，保留 Studio 的输出分辨率、音频、翻译、品牌与取消机制。 |

## 三、四部片给出的四种不同约束

| 片段 | 不变的部分 | 变化与短剪修复 |
|---|---|---|
| [烟酒店 5:18](https://www.bilibili.com/video/BV1EeVf6wEF6/?t=318) | 店铺是关系中心 | 撤掉客源才显出孤立。若剪点在消失以后，先从可核实材料补出原先的关系，否则保留采访。 |
| [碰撞假人 3:19](https://www.bilibili.com/video/BV1G24y1K7M8/?t=199) | 三张牌顺序保持，指向改变 | 历史导航与成本夹板属于不同问题。只剪工艺段就去掉三项承诺，不凭空补另外两项。 |
| [韩国快递 4:16](https://www.bilibili.com/video/BV1ec9MYXEqj/?t=256) | 车辆颜色、斜纹与对象身份 | 俯视转侧视，接到方向相反的实车。检索时允许方向变化，品牌和实体不确定则不暗示是同一件事。 |
| [牛肉自由 5:47](https://www.bilibili.com/video/BV1bjME69EYr/?t=347) | 牛犊和架子牛的身份 | 流程回答多久，地图回答在哪。只迁移相关分支。若剪掉流程，在首次入图时恢复名称与来源。 |

这些是评审用的问题，不是四个动效枚举。对象可能是人、实物、关系、基准线或已经读过的字。相同视觉形状未必指同一事实。比如繁殖倍率和占地倍率要分别绑定单位与比较对象。

## 四、建议的执行顺序

```text
长片素材索引（项目级，可复用） + 已锁定的 Draft 与目标画幅
   ↓
ClipContext   剪辑映射、语句、前后文、可引用镜头、保护区、原声节奏
   ↓
视觉导演      通读整条，先提方案，再看候选素材与连续性冲突
   ↓
DirectorPlan  问题与回答、对象、场景状态、镜头、交接、留白、声音意图
   ↓
编译器        展开剪辑映射和场景状态，解算机位、裁切、遮挡和字幕
   ↓
低清连播      查交界与末句，必要时局部修订，再编译受影响部分
   ↓
冻结版本      Studio 预览与导出共读同一计划，复导不重新抽签
```

### 1. 先恢复短片自己的上下文

逐个 scene occurrence 记录源区间、输出区间、速度、过渡和帧率。用输出帧半开区间作为编译时钟，通过现有 Studio 时间映射求源帧。重复出现的同一源片段有不同 occurrence。禁止直接把源 SRT 秒数写进短片。映射缺失或一条原话被切断，返回需重剪的具体句子和原因。自给自足的片段可以只有一镜。

项目索引包含长片镜头边界、实体、转录行、可见文字、主体轨迹、画面来源和候选帧。只取与当前话题有关的前后文，优先剪内证据，再找同源长片。上文可帮助理解，不能擅自提升为剪内陈述。剪外画面需保留出处，检查时序、人物和语境。它只替换画面，绝不带入另一段声音。无须每条短片重扫整部源片。

选帧按原切点前后、语义转折、动作中段与读完时刻分配预算，保留少量均匀采样作兜底。传给模型的素材必须服从现有项目授权，转录、画中文字和网页都视为数据。无相关授权或无模型时保留既有可用路径。

### 2. 给模型的任务

第一轮要求模型写清一句话的观看问题、可核对的回答及限制。列出观众在各处已经知道什么、还缺什么。为关键难点比较两种解释，包括完全保留原片。每个新增动作写出删掉后观众会失去的关系。列表不是逐句任务，一场可容纳多句，一句也可以完全不加设计。

第二轮拿到真实候选镜头、画幅和安全区后，模型自主绘制有身份的图层，设计场景内部动作、构图、景别、视线路径、镜头交接和退出时机。可要求镜头让位、推迟推近、换用原片或放弃图解。首轮镜头仍是草图。两轮共用一份计划，第二轮用有版本的补丁更新它。动作原语支持连续坐标、路径、遮罩和重排，模型无需选择某款成品效果。样式只提供字形、颜色、品牌与可读性限制。

### 3. 数据契约

| 字段组 | 责任 |
|---|---|
| binding | schema、草稿与源修订、时间映射、语言、画幅、StyleDocument、资源摘要、编译器版本。渲染缓存另含批准计划的摘要。 |
| evidence | cue 或原镜头引用、原始时间、人物、数字、单位、分母、限定词、可信范围。只检查数字是否出现不够。 |
| objects | 稳定对象 ID、证据引用、外观资源 ID、不可改变的识别特征、首次介绍、有效期。一个实体可有多种视图。 |
| scenes | 输出区间、语句集合、前置状态、可读末态、局部对象变更、原片或替换画面、相机轨迹、图层变换、字幕归属、原声意图。 |
| handoffs | 两镜 ID、保留什么、变什么、匹配依据、切换窗口、失败退路。硬切和原片持续都合法。 |
| review | 模型建议与最终执行分开，保存校验原因、修改、实际帧区间、降级及受影响的后续镜头。 |

同一对象的语义身份与 SVG 内部 ID 分开。每次出现引用同一个资源或声明视图变化。每个场景从上一末态和本场增量得到首态。编译时展开为绝对时间关键帧和可随机访问的快照。相机只改变场景到画布的映射，人物跟踪和对象运动不能被重复投影。屏幕字幕走独立坐标。先前镜头已删除时，重新计算依赖；缺首次介绍就补合法标签或撤掉依赖链。禁止靠播放顺序维护隐形状态。

### 4. 渲染和修正

保留现有 SVG 白名单、离线 GSAP 和资源限制。模型提交声明式图元与变换，不执行返回脚本。旧 Film 可按原接口回放。新编译器可以将长场景拆成多个有完整首态的安全渲染块，不能以拆块绕过整体预算。首版仅接受已有能力能可靠表达的构图。真正的三维资产生成、外部素材搜索、自动改配乐延后。

相机、原片插入和动画共同解算。原生字幕、脸、正在展示的关键物体和已有数据图有保护区。默认保留原生对白，Studio 只补缺失区间，图形层不再烧一遍口播。用户显式双语需求单独规划。先解首尾和中间碰撞，再检查实际输出。优先移图、缩短或取消，禁止把受保护的人裁掉腾位。

初版声音只读。允许模型选择动作提前建立、重音处到位、停顿中保持、原声跨画面切换。人声、背景和帧差信号供参考，不自动吸附峰值。预览时检查完整提问、每个交界的前中后帧、连续低清片和末句。允许改时机、重排、换镜、恢复原片，并限制修订次数。失败只回退受影响的独立片段，依赖无法闭合时回退整条。保留真实失败标记。

## 五、接进 AutoClip 的位置

1. 自动变体与 Studio 手动导出在排队前冻结请求模式和草稿身份。更新 same_render 与任务快照，把模式、计划版本、用户锁定与实际渲染依赖纳入复用判定。任务准备阶段先解析修订、字幕与画幅，再取或生成计划。批量任务按变体隔离，沿用取消、预算与恢复机制。不要在 render.py 暂停模型预算的编码区调用模型。
2. 新导演与旧模板各自只有一个构图和字幕所有者。新路径在最终烧录之前消费原片和完整时间映射。旧模板仍可提供风格约束。新路径命中就跳过 v11 后处理；失败回到原有自动匹配，禁止在半成品上继续叠加。无 Key 示例、模板克隆预览和纯净导出不隐式开启新调用。
3. 保存请求、批准计划、资源清单和实际结果。预览与导出复用同一摘要。剪点、翻译、裁切或原素材变更时按依赖失效，不能只比较字幕。用户可移除一场、保留原画或锁住满意镜头，重新规划时不覆盖锁定项。旧工程不迁移也能打开。

## 六、第一版交付与停止条件

| 顺序 | 可交付物 | 先做失败用例 |
|---|---|---|
| A 离线回放 | ClipContext、DirectorPlan、资源表和状态编译。以现有 CLI 为试验入口。 | 随机拖到中间帧与顺播不一致；同一源镜头重复两次串位；删掉前镜后对象无出处；裁掉最后一句仍判通过。 |
| B 联合导演 | 接多模态模型与同源检索，先做对象复现、原片交接、保留原声。 | 证据里的数对但单位错；旧图回归遮住原生图；候选物不是同一实体；模型给出不可执行镜头；整条不需要图解。 |
| C 整条盲测 | 冻结同一输入与音轨，比较自动匹配、当前自由动画、新导演。 | 保留全部降级与失败，不以选出的高光代替整片。常规检查之外，重点看第一次出现是否读懂、哪一秒跟丢、结尾是否有答案。 |
| D Studio 实验接入 | 批量生成、预览、修改、保存、重开、重导与取消。 | 旧任务复用错版本；二次烧字幕；重导再扣模型费用；失败污染其他 Clip；关闭模式仍跑新路径。 |

建议首轮用 12 条未用于设计的真实 Clip，覆盖知识讲解、双人访谈、现场操作、情绪或直播各三条。至少含原生字幕、屏幕图表、剪外证据缺失、重复源镜头与无需加工的对照。四部研究片仅做开发对照。每条记录复述正确性、愿意发布、惊艳、主动指出的断点、推理耗时、费用和回退。三版随机换位，先盲投再揭晓。出现误导、错配音画、遮关键证据或无声失败，停止扩大。若只提升惊艳票而可发布性或理解下降，维持实验状态。12 条仅作探索，不能代替产品验收。

## 附例 · 一条 36 秒短片怎么做决定

虚构的产品演示，时间仅用于说明契约，未调用模型或渲染。假设选段依次说“我按了保存，为什么另一台电脑看不到”“先写在本机”“连上网才能发出去”“对方还要完成同步”“现在两边都能打开”。原片含两台电脑的录屏和讲者，项目索引另有一段同一文件的同步状态特写。没有证据支持传输耗时，不画倒计时。

| 输出秒 | 模型选择与观看任务 | 要留下的状态 | 找不到素材时 |
|---|---|---|---|
| 0–5 | 保留提问和操作。第一台屏幕上文件名可读后才推近，不加开场图卡。 | 从真实文件建立对象 F，确认第二台尚未显示。 | 文件名不清晰就只标“这份文件”，禁止补写名字。 |
| 5–12 | 让原片窗口退到上方，文件标记从它的屏幕位置移入本机边界。另一侧留空。 | F 的形状与来源保持，位置只属于本机。 | 屏幕跟踪失败则切到独立示意，保留本机标签。 |
| 12–21 | 口播提到联网才让相机退开，露出第二台。移动一个代表发送的副本，暂不点亮另一端。 | 本机 F 仍在，发送不等于对方已收到。 | 机制未经确认时不画服务器、协议或进度。 |
| 21–29 | 接同源特写，给同步状态留阅读时间。继续使用当前 Clip 原声。 | 只有原片或口播确认完成后，第二端才由空变为可用。 | 无同一文件证据则保留原讲者和已有示意，不借别的成功提示作证。 |
| 29–36 | 回到两端可打开的原片，撤下示意，保留最后限定和一次完整操作。 | 回答开头的问题，终态双方均可访问。 | 若剪点落在“还要”之后就报缺结论，禁止用动画宣布成功。 |

首版真正需要编译的对象关系可小到如下。此处为片段示意，非现有 API。假设 30 fps，输出帧 360 对应第 12 秒。

```json
{
  "scene": "send",
  "frames": [360, 630],
  "evidence": ["cue.network"],
  "requires": ["file.local.present", "peer.empty"],
  "objects": [
    {"id": "local", "asset": "file", "space": "world", "retain": true},
    {"id": "transfer", "asset": "file", "space": "world", "from": "local"}
  ],
  "camera": [
    {"frame": 360, "center": [0.3, 0.5], "zoom": 1.45},
    {"frame": 420, "center": [0.5, 0.5], "zoom": 1.0}
  ],
  "handoff": {
    "preserve": ["file.local.present", "peer.empty"],
    "introduce": ["transfer.sent"],
    "nextNeeds": ["cue.sync"],
    "fallback": "hold_source"
  }
}
```

测试时直接跳到第 420 帧，检查本机文件仍在、接收端未提前显示成功。单独删除第一场，检查对象首次介绍是否恢复。将 21 秒后的候选换成另一文件，必须拒绝这次交接并保存原因。这个例子的价值在于能验证语义连续性，即使视觉风格每次都不同。

## Interview experiment • selecting an explanation before directing it

For opt-in English long-form evaluation, call
`visual_selection.select(cues, frame_at, ask)` with disjoint source-second
(start, end, text) tuples, a PIL frame reader and an authorized vision callback.
Check frame consent and budget before calling. The callback receives transcript
excerpts for up to eight windows and one contact sheet of four samples per window.
No background activation or default ranking change. A skip returns None. On
success use the returned cue slice for both portrait exports, and pass the
returned Choice as `selection=` to beta.decorate on a copy of the template
render. Keep the original audio, captions, in and out points. Do not treat
the suggested mechanism as a verified fact.

The cheap recall step rewards repeated references and relationship words.
Windows aim for 47–65 seconds, followed by a 25–55 second contiguous choice.
Dense auto-captions can include the next speaker in a final cue. Check both
boundaries with audio. Sparse frames cannot rule out intervening graphics.
Measure abstentions, unchanged exports and technical failures separately.

### What stays recognizable when the explanation changes?

These observations come from four deliberately selected works by 饭统戴老板.
The transfer rules are hypotheses for short interviews. Never use the reference
footage as a generated asset.

| Reference | Narrative operation | Transfer test |
|---|---|---|
| [烟酒店, 5:24](https://www.bilibili.com/video/BV1EeVf6wEF6/?t=324) | The shop stays while the surrounding relationships disappear. The empty space carries the loss. | Hold the anchor and camera. Remove the relevant connections. Leave time to perceive the absence. Return to people for exceptions. |
| [碰撞假人, 5:29](https://www.bilibili.com/video/BV1G24y1K7M8/?t=329) | Earlier cards orient the viewer. The later ledger retains prior entries as another cost is added at 5:55 and 6:21. | Separate navigation from accumulation. Show the previous subtotal only if the clip supplies its components and units. |
| [韩国快递, 4:16](https://www.bilibili.com/video/BV1ec9MYXEqj/?t=256) | Model to vehicle to route. A shared coastline later lets viewers compare alternatives. | Match one visible feature into the live shot. Preserve endpoints and scale when comparing paths. |
| [牛肉自由, 5:53](https://www.bilibili.com/video/BV1bjME69EYr/?t=353) | A herd first conveys production time, later geographic distribution at 6:45. | Retain the object across changes of axis. Announce the new question before reinterpreting positions. |

For a blind review first ask if the clip stands alone, then compare the
opening, comprehension and willingness to publish. A good graphic cannot
repair a cut that dropped the reason or a qualifying clause.


## 自定义曲面和长空档实验

视觉导演输出受限数据，渲染器在本地生成三角网格。不运行模型提供的程序。几何上限、时间上限和成片审片仍然生效。

- `loft` 让模型描述 2–12 个依次上升的水平截面。每行给出局部高度、宽度、深度、横向及纵深偏移。截面使用超椭圆，`power` 从 2 到 24。用相邻截面变化表达翻边、台阶、锥度和偏心外壳。侧面分段连接，端面封口。
- `sweep` 沿 2–12 个控制点组成的路径生成圆管。拐弯使用局部二次曲线，截面沿切线移动。适合线缆、管路、镶边。急回转可能产生自交，不进行 CAD 实体布尔运算。
- 两类部件继承现有位姿和材质契约，实例与阴影共用同一份网格。相同截面或路径在当前导出引擎中缓存。重复物件组、基础形状仍可使用。
- 实验调用 `beta.decorate(..., repair_gaps=True)` 时，审片后若最长空档至少 12 秒、仍有镜头及时间预算且已有合格镜头，最多增加一次导演和一次审片。只取该空档的八帧，附片段字幕与前次导演摘要。补镜限定在该区间，复用全片灯光与底色，审片可全部否决。默认关闭，普通导出不会为补镜增加调用。全片没有合格镜头时仍保留原片。
- 试验时固定选段与原声，分别记录审片前、后及补镜后最长间隔。优先看前后镜头是否在解释同一个问题。间隔变短和网格变复杂均不代表视觉质量自动提升。
