> 官网首发下载（夸克 / 百度网盘）：https://marco.pilipala9919.com/movie/ —— GitHub 只放源码与校验，国内下载认准官网，完全免费。

<!-- publish-after: 2026-12-22T16:47:31Z -->

# Marco Movie Windows x64 0.7.8

发布日期：2026-12-19。应用版本 `0.7.8`（构建号 `85`）；支持 Windows 10 / 11（64 位安装版与绿色便携版）。应用不内置任何影视资源。

> **重要升级说明**：本次版本切换至全新在线更新通道（`windows-ota.json` + 官网代理直连），老版本（`≤ 0.7.7`）需前往官网通过夸克或百度网盘手动下载覆盖安装（保留全部本地配置与记录）；升级到 `0.7.8` 后，自下个版本起恢复应用内与官网网盘同步直连更新，GitHub Release 延迟 72 小时同步公开。

## 核心更新

- **全新双通道 OTA 升级 + 云端远程公告与强升门禁**：
  - 在线更新通道切换至 `windows-ota.json` 与 `/movie/ota/` 官网代理路线，兼容后续应用内与官网网盘同步发布。
  - 新增统一远程通知门禁（`RemoteNoticeService` / `RemoteNoticeGate`），支持按版本范围下发一次性公告或无法关闭的强制升级提示（含离线缓存解锁、Windows 系统代理与死代理直连回退，以及无边框窗口下的模态安全拖动/最小化/关闭顶栏与 `HTMAXBUTTON` 锁定）。
- **TMDB 代理 / DoH、脱敏与防黑边优化**：
  - 新增 Windows 系统代理自动解析（`WindowsSystemProxy`）与 Clash TUN Fake-IP 保护，修复无边框窗口下 `window_manager` 导致的左/右/下边缘黑边问题，并对日志/错误信息中的凭据与密钥做严格脱敏。
- **播放器艺术片名水印与自定义目录**：
  - 播放器新增艺术片名水印叠加层与持久化偏好（常显 / 自动淡出 / 关闭、位置与缩放）。
  - 支持在设置中自定义缓存目录与下载目录（同步覆盖磁盘分块缓存、海报缓存、Hero 艺术图与下载服务）。
- **多仓库片源与网盘凭据兼容增强**：
  - 扩展 `CspRuleEngines`、`CmsParser`、`WoggNetdiskAdapter` 与 CatPaw 宿主凭据同步（支持多仓库 `config_center.json` / `tokenm.json` / `peizhi.json` 及 `ali_token` 自动同步，且不改动 `shared/catpaw/host.cjs` 跨端公共层）。

## 验证记录与安装包 SHA-256

- CI 构建提交：[`47dab65b`](https://github.com/Pilipala9919/MarcoMovie/commit/47dab65baeb2c30f2a00a5fc82fa8f27c0c28e2b)
- CI 全量验证记录：[Run #50510790474](https://github.com/Pilipala9919/MarcoMovie/actions/runs/50510790474)

| 文件 | 大小（字节） | SHA-256 |
|---|---|---|
| `MarcoMovie-0.7.8-windows-setup.exe` | 73323511 | `2dfd4621e8ee567d9251731f93ef0c545f65795c2a9f68c92c1a2aadb6941510` |
| `MarcoMovie-0.7.8-windows-x64-setup.exe` | 73323511 | `2dfd4621e8ee567d9251731f93ef0c545f65795c2a9f68c92c1a2aadb6941510` |
| `MarcoMovie-0.7.8-windows-x64.zip` | 104937489 | `63c51490715e26ab0c14377010716e49b02dbf47bcb223fc5acf5022e1a7f284` |
| `MarcoMovie-0.7.8-windows-x64-portable.zip` | 104937489 | `63c51490715e26ab0c14377010716e49b02dbf47bcb223fc5acf5022e1a7f284` |
| `MarcoMovie-windows-v0.7.8-source.zip` | 66745195 | `90de4568cfa6b9f6c364c8e7d16cda69db85c8ba19d68cf6c050e08dbe27b5ac` |
