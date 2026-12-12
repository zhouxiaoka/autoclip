# 桌面包管理器清单

`homebrew/autoclip.rb` 与 `winget/*.yaml` 是当前版本的本地快照；在 `templates/` 改配方，再用同步脚本更新快照。WinGet 使用多文件格式：version、installer、en-US 默认语言和 zh-CN 附加语言。生成器只读 GitHub，不创建分支、tag、Release 或 PR。

**同步一个已公开的稳定版。** 在仓库根目录执行（Python 3.11+，PATH 上需有可读取 GitHub Release 的 `gh`）：

```bash
python3 scripts/update_pkg_manifests.py --version 1.7.3
python3 scripts/update_pkg_manifests.py --version 1.7.3 --check
```

v1.7.5 正式发布且目标资产上传完成后，把版本号换成 `1.7.5` 即可。可传 `--output-dir PATH` 在其他目录预演。脚本核对稳定 tag、源码提交、provenance 文件自身的 Release digest，以及两个安装包的准确文件名、官方 URL 与 SHA-256。缺资产、缺 digest、重复、草稿、预发布或校验冲突都会在更新清单前报错；不会沿用上一版哈希。旧版若没有这份 provenance 合同，也会拒绝生成。正常同步生成 `reports/vVERSION-hashes.json`；`--check` 只检查五份清单的字节是否一致。

**复算二进制。** 默认不需要下载两个大文件；要留下字节级证据，从 Release 拉取正式资产，传入目录：

```bash
version=1.7.3
assets=$(mktemp -d)
gh release download "v$version" -R zhouxiaoka/autoclip -p '*.dmg' -p '*-setup.exe' -D "$assets"
python3 scripts/update_pkg_manifests.py --version "$version" --asset-dir "$assets"
```

**规则与验证。**

- Homebrew Cask 是 Ruby DSL，没有独立的 JSON Schema。以 [Cask Cookbook](https://docs.brew.sh/Cask-Cookbook) 和实际 Homebrew 加载、`brew style --cask`、`brew audit --cask --strict` 为准。`livecheck` 跟踪 GitHub 最新稳定 Release。Cask 只支持 macOS arm64；普通卸载移除 app，显式 `--zap` 清桌面 bundle ID 专属状态。共享项目、数据库和 CLI 数据所在的 `~/Library/Application Support/AutoClip` 不列入清理。
- WinGet 四种文件分别用 [微软 1.6.0 JSON Schema 的固定修订](https://github.com/microsoft/winget-cli/tree/36a56314370770cee3d411bf42578909fdfadf70/schemas/JSON/manifests/v1.6.0) 验证。原文和许可证随库提供，pytest 无需在线解析 schema。安装器目标是 x64、NSIS、当前用户。v1.7.3 启用双语安装器选择框，因此静默和非交互请求均使用大写 `/S`；不承诺进度界面。控制面板 Publisher 取已锁定 Tauri 打包器的回退值 `autoclip`，与 WinGet 包 ID `zhouxiaoka.AutoClip` 是两个不同字段。
- 未来更改安装器、安装范围、签名或登记信息时，应先修改模板、重新检查实包，再同步；仅替换版本号不会探测安装方式的变化。

```bash
python3 -m pip install -r packaging/requirements-test.txt
python3 -m pytest -q -rs packaging/tests
```

macOS 上，将生成的 `autoclip.rb` 放入你自己已信任的本地 tap 的 `Casks/a/`，然后设置 `AUTOCLIP_TEST_CASK=owner/tap/autoclip` 再运行 pytest。用 `AUTOCLIP_BREW` 可指定独立 Homebrew 可执行文件；测试会比对 tap 中的文件与工作树字节一致，再执行官方校验。独立检查更新检测：`brew livecheck --cask --json owner/tap/autoclip`。

Windows 上可直接运行 `winget validate --manifest packaging/winget`；若 PATH 上有 winget，pytest 也会自动运行此项。当前目录按本地平铺，若后续决定向社区投稿，四份 YAML 同放在 `manifests/z/zhouxiaoka/AutoClip/<version>/`。关于本轮哪些项目已实测，见 [v1.7.3 校验报告](reports/v1.7.3-validation.md)。
