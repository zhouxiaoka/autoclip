# 赞助推广的签名配置

这是给维护者的发布说明，不是已经上线的服务。客户端默认不请求任何地址。

## 已发布客户端

v1.5.8 和当前 RC（`8fb72a745d8080225e371d60ee325f5431b6e195`）的服务商目录都只读安装包里的 `backend/presets/provider_presets.json`。`backend/core/provider_presets.py` 写明远程拉取不在目录加载器的范围内。功能开关只控制实验功能，不改赞助列表、顺序或默认项。

因此已安装的 v1.5.8 不能消费这份新配置。要让用户看到远程推广，需要一次带有该客户端的升级。不能指望旧版本自己改掉。

## 这份配置能改什么

只改新用户选择器里的展示：

- 安装包当前推广的内置赞助商的名字和顺序（`apimart`）
- `api88` 和 `infistar` 不在安装包推广、README 或默认选择里。客户端仍信任它们原来的注册主机（`88api.ai`、`www.infistar.cc`）。更高序号的有效签名可以按这个主机把其中任意一个重新放进选择、重排或设为默认，之后再用更高序号撤回成中性。未知服务商和新的注册主机一律拒绝
- 已保存服务商的状态通知，包括当前没有推广的 `infistar` 和 `api88`
- 新用户默认推荐哪一个
- 状态：`healthy`、`fault`、`out_of_service`
- 八种界面语言的短通知
- 可选的语言分流（`locales`）：限制某个赞助商只在指定界面语言下进入新用户推荐（如 `["zh"]` vs `["en", "ja", "ko", "es", "fr", "pt", "ru"]`）；允许不同语言分组各自指定一个 `new_user_default: true`，但在任意同一语言内至多只能有一个默认项
- 同一注册主机名下的注册链接（`register_url` 或按语言区分的 `register_urls` 映射，同样严格校验 HTTPS 与已信任主机名）

`out_of_service` 只从新用户选择器里隐藏。`fault` 仍显示，并带通知。

它不能改已经保存的服务商、密钥、接口地址、项目，也不能改模型路由、分析任务，或引入目录里没有的接口。

## 信任边界

公钥和 URL 只写在安装包的 `backend/presets/sponsor_promo_config.json`。远程文件不能更换这两项。三者缺一（`enabled`、`https` URL、32 字节公钥）时，客户端不发起请求，选择器使用安装包内的顺序。

当前仓库已指向独立的 Cloudflare Worker 静态分发地址（与诊断服务完全隔离），公钥写在 `backend/presets/sponsor_promo_config.json`，私钥仅保存在维护者本机仓库外并备份到密码管理器。测试用的密钥仍在测试进程里临时生成，不接触生产私钥。

生产静态文件地址：

- `v1`（兼容 v1.6.0 等存量客户端）：`https://autoclip-sponsor-promo.autoclip-val-3f71ee83.workers.dev/sponsor-promo.json`（国内兜底镜像：`https://autoclip-config-1311545920.cos.ap-shanghai.myqcloud.com/sponsor-promo.json`）
- `v2`（兼容 v1.6.1–v1.6.8 客户端，支持签名动态下发新的 OpenAI 兼容服务商）：`https://autoclip-sponsor-promo.autoclip-val-3f71ee83.workers.dev/sponsor-promo-v2.json`（国内兜底镜像：`https://autoclip-config-1311545920.cos.ap-shanghai.myqcloud.com/sponsor-promo-v2.json`）
- `v3`（`v1.6.9+` 客户端优先读取，在 `v2` 基础上支持单个赞助商的定时上线 `starts_at` 与合约到期自动下架 `ends_at`；不可达时依次回退 `v3` 兜底镜像 → `v2` → `v1`）：`https://autoclip-sponsor-promo.autoclip-val-3f71ee83.workers.dev/sponsor-promo-v3.json`（国内兜底镜像：`https://autoclip-config-1311545920.cos.ap-shanghai.myqcloud.com/sponsor-promo-v3.json`）

所有主备地址共享同一把打包 Ed25519 公钥与递增 `sequence` 水位；镜像仅承担静态分发，无法绕过验签或降级。

只放静态签名 JSON。签名在文件内部，不跟随跳转。TLS 负责传输，Ed25519 负责内容。私钥留在维护者自己的密码管理器里，不进仓库、不进客户端、不进日志。

## `v2` 动态上新 OpenAI 兼容服务商（免发版）

从支持 `autoclip.sponsor-promo/v2` 的客户端起，签名载荷可额外携带 `providers` 数组（最多 16 项），动态声明新的 OpenAI 兼容服务商，并在同一份签名载荷的 `sponsors` 里直接编排推荐位、语种分流与默认项：

- **安全边界**：动态 `id` 不允许与内置服务商重名（无法劫持/覆写任何内置预设）；`base_url`、`register_url`、`docs_url` 与可选 `icon_url` 必须是公网 `https://` 域名（拒绝内网 IP、`localhost`、凭据和 `/chat/completions` 后缀）；已保存的用户连接、密钥、接口地址和运行中任务不受影响。
- **置顶排序规则（`v1.6.8+`）**：`sponsors[].order >= 1` 保持默认质量优先（高成功率内置服务商如 DeepSeek / 阿里云百炼排前两位，商业赞助商按 `order` 紧随其后）；当需要将某赞助商配置为全设置页「推荐」总第 1 位（压过内置高成功率项）时，只需在签名配置里将其 `order` 设为 `<= 0`（如 `0` 或 `-1`，按升序排列，支持按 `locales` 分语种生效）。该规则完全复用现有 `order` 整数字段，对旧版 `v1.6.0–v1.6.7` 客户端 100% 向下兼容、不触发 Schema 拒签。
- **持久化方式**：用户连接动态服务商后，以标准 OpenAI 兼容连接（`provider: "compatible"` + `base_url` + `api_key`）落盘，后续即使离线或云端撤下推广也可正常继续使用。
- **向下兼容**：旧版客户端（如 `v1.6.0`）继续读取 `sponsor-promo.json`（`v1`），不会因 `v2` 新增字段或新服务商而拒收。

## `v3` 定时上线与合约到期自动下架（`v1.6.9+`）

针对按月签约合作的赞助服务商，`autoclip.sponsor-promo/v3` 在 `sponsors[]` 每条记录上新增两个可选 UTC ISO-8601 时间戳字段（格式 `YYYY-MM-DDTHH:MM:SSZ`）：

- `starts_at`（可选）：定时上线时间（左闭 `[starts_at, ...)`）。到达前客户端不将该服务商放入新用户推荐、不置顶、不展示角标/通知，且动态服务商不会提前暴露在 `providers[]` 或 `statuses` 中（零偷跑）。
- `ends_at`（可选）：合约到期自动下架时间（右开 `[..., ends_at)`）。到达 `ends_at` 后客户端在视图渲染时按当前时钟实时评估并立即自动下架（即便处于 6 小时缓存窗口内或离线亦无需等待重新拉取）：
  - **新用户/未配置用户**：等效状态转为 `out_of_service`，自动从首页引导、推荐列表和设置目录中移除。
  - **已配置老用户保护**：过期动态服务商仍保留在 `providers[]` 元数据中，且用户本地已保存的连接、API Key、接口地址和余额不受影响，可继续正常使用。
- **按月无缝接力**：支持不同赞助商在互不重叠的时间窗口（含首尾相接 `A.ends_at == B.starts_at`）共用相同的 `order`（例如同为 `order: 0` 置顶总第 1 位）和同语种 `new_user_default: true`；若两个窗口存在重叠，验签/签名阶段直接拒绝。
- **向下兼容护栏**：`v1`/`v2` Schema 严格拒绝 `starts_at`/`ends_at`，防止维护者误把 `v3` 定时字段发到 `sponsor-promo-v2.json` 导致 `v1.6.0–v1.6.8` 旧客户端拒收。旧客户端继续读取仅包含当前生效赞助商的 `v2`/`v1` 文件。

## 签名和回滚

```bash
python scripts/sponsor_promo_sign.py generate --private-key ~/secrets/autoclip-sponsor.pem
python scripts/sponsor_promo_sign.py sign --private-key ~/secrets/autoclip-sponsor.pem \
  --payload promo.json --out envelope.json
```

第一条命令用 `O_CREAT|O_EXCL` 和 `0600` 创建私钥，拒绝已存在的文件和符号链接。私钥只放在仓库外的目录，并另外备份到密码管理器。轮换公钥必须发一个新的客户端版本：安装包里的公钥是信任根，远程文件不能换钥匙。私钥如果泄露，停止用它签名，把 `min_sequence` 提到已发出的最大序号以上，并在下一版客户端里换一把新公钥。不要在仓库或 CI 里生成生产私钥。

`sequence` 必须大于客户端已经接受的最高序号。相同序号只有在签名和内容摘要与已接受的那一份完全一致时，才用来补写损坏的状态文件；换一份同序号内容会被拒绝。更低的序号一律拒绝。

要撤回一份坏配置，用更高的新序号重新发布之前的内容。安全历史先写入 `sponsor-promo-checkpoint.json`，再写主文件和备份。每一份都先 `fsync` 文件再替换，然后 `fsync` 目录。展示过期不会把历史清成 0，也不会把过期内容显示出来。主文件缺失时用检查点或与它一致的备份，不会把水位当成 0。更旧的备份不能把已经提交过的水位降下来，也不能因此接受一个介于两者之间的序号。检查点、主文件和备份都损坏或无法读取时，拒绝新的推广而不是从 0 重新开始。三份文件连同检查点一起被删掉，和从未写入过无法区分，这不是磁盘信任根。`fault` 仍可出现在新用户推荐里并保留通知。`out_of_service` 和从推荐名单移除的赞助商不再进入新用户推荐，已保存的连接仍可编辑。

新鲜安装还没缓存时，攻击者若能换掉静态文件，仍可能让它第一次拿到一份旧但签名有效的文件。下一版客户端把 `min_sequence` 调到坏序号以上，可以从安装包一侧封死那些旧文件。

过期、签名不对、版本不在 `min_app`/`max_app` 之间、超限、非 200、发生跳转，都丢弃这次响应。还有未过期的上次成功结果就继续用它，否则回到安装包顺序。

桌面端在启动后、打开设置时，以及空闲周期（默认 6 小时）请求 `GET /settings/sponsor-promo`。这次请求先返回当前已接受的内容。结果仍 pending 时，当前这个界面保留一次 `after` + `wait`（服务端最多等 3 秒）。返回太快就等 250 毫秒再问，避免空转。同一时刻只有一个等待，宿主卸载就停。生成任务占用时不发起外网请求；最后一个任务结束会自己补拉，正在显示的界面在下一次等待里看到结果，不必重新打开，也不必等到 6 小时。未配置时这次请求只返回安装包顺序，不会访问外网。通知保留全部语言，界面按当前语言显示。`fault` 和 `out_of_service` 会显示在实际启用的分析、画面、封面和云端转写上，不改密钥、地址或正在跑的任务。`out_of_service` 不再出现在推荐或注册入口。`api88` 和 `infistar` 可以出现在状态里。安装包默认不推广它们；只有更高序号、且注册主机仍是原来已信任的那一个，才能把它们放回推广，再撤回。已保存的密钥、接口地址和任务不改。
