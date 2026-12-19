> 官网首发下载（夸克 / 百度网盘）：https://marco.pilipala9919.com/movie/ —— GitHub 只放源码与校验，国内下载认准官网，完全免费。

<!-- publish-after: 2026-12-22T16:08:13Z -->
<!-- manual-only-ota -->

# Marco Movie HarmonyOS NEXT 0.2.3

发布日期：2026-12-19 · 构建号 `1000009` · 适用于 HarmonyOS NEXT API 12 及以上的 ARM64 手机、折叠屏、平板、二合一设备与智慧屏。应用不内置任何影视资源。

> **重要升级说明**：本次版本切换至全新在线更新通道（`harmonyos-ota.json` + 官网代理直连），老版本（`≤ 0.2.2`）需前往官网通过夸克或百度网盘手动下载覆盖安装（保留全部本地配置与记录）；升级到 `0.2.3` 后，自下个版本起恢复应用内与官网网盘同步直连更新，GitHub Release 延迟 72 小时同步公开。

## 本次更新

- **切换全新双通道 OTA 升级架构**：
  - 应用内更新通道切换至 `harmonyos-ota.json` 与 `/movie/ota/` 官网代理路线，兼容后续应用内与官网网盘同步发布。
- **新增云端远程公告与不可关闭强升门禁**：
  - 在 `MaterialApp.builder` 顶层接入 `RemoteNoticeGate` 与系统返回键前置拦截器，完整适配手机、折叠屏、平板与智慧屏遥控器返回行为，支持按版本范围定向下发一次性公告或不可关闭的强制升级提示与离线缓存自动解锁。
- **片源与网盘兼容同步增强**：
  - 同步多仓库片源规则引擎（`CspRuleEngines` / `CmsParser` / `WoggNetdiskAdapter`）与网盘凭据解析增强，提升主流社区源兼容性。

## 验证记录与安装包 SHA-256

- CI 构建提交：[`1f5a0b5d`](https://github.com/Pilipala9919/MarcoMovie/commit/1f5a0b5d7700c818b5bc5743e295dbde3a536824)
- CI 全量验证记录：[Run #50505728636](https://github.com/Pilipala9919/MarcoMovie/actions/runs/50505728636)

| 文件 | 大小（字节） | SHA-256 |
|---|---|---|
| `MarcoMovie-0.2.3-harmonyos.hap` | 55633526 | `b885807a0a9f45bd6a9fbd163fd4e5f8abe510386980f27f6adcb3c9dbe57651` |
| `MarcoMovie-0.2.3-harmonyos-universal.hap` | 55633526 | `b885807a0a9f45bd6a9fbd163fd4e5f8abe510386980f27f6adcb3c9dbe57651` |
| `MarcoMovie-harmonyos-v0.2.3-source.zip` | 66755599 | `36f193bbdc8df5591d2a905cd3cfcd9d663b5c857974bdbf7bdc4e5abd9edbbf` |
