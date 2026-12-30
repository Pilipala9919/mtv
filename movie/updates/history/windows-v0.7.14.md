> 官网首发下载（夸克 / 百度网盘）：https://marco.pilipala9919.com/movie/ —— GitHub 只放源码与校验，国内下载认准官网，完全免费。

<!-- publish-after: 2027-01-02T16:02:37Z -->

# Marco Movie Windows x64 0.7.14

2026 年 12 月 30 日发布，构建号 91。支持 Windows 10 / 11 64 位，提供安装版与绿色便携版。应用不内置影视资源。

## Emby / Jellyfin `.strm` 302 直链播放修复

- **修复 Emby / Jellyfin `.strm` 302 直链资源误走 NAS 转码导致服务端 CPU 满载问题**：在 `PlaybackInfo` 请求中将 `MaxStreamingBitrate` 提高至 `1000000000`，为 `DirectPlayProfiles` 补充 `strm`、主流音视频编码及兜底 Video Profile，并补充内封与外挂字幕 `SubtitleProfiles`，从源头避免服务端因未探测 `.strm` 媒体信息而下发转码流。
- **统一 Emby 与 Jellyfin 客户端直连地址解析与鉴权隔离**：优先使用外部 `DirectStreamUrl`、客户端可达的 HTTP(S) `Path`（自动跳过回环与容器内网单标签主机）、保留反代前缀并剥离凭据参数的同源 `DirectStreamUrl` 与 `/Videos/{id}/stream?Static=true` 直链，仅在命中转码分支时才退回同源 `TranscodingUrl`；同时严格按同源规则附带认证请求头，防止向外部 302 直链透传服务器 Token。

## 验证记录与安装包 SHA-256

- CI 构建提交：[`ba875574`](https://github.com/Pilipala9919/MarcoMovie/commit/ba875574c62457e0c2aca914d5337d31cc6f117e)
- CI 全量验证记录：[Run #52783134540](https://github.com/Pilipala9919/MarcoMovie/actions/runs/52783134540)

| 文件 | 大小（字节） | SHA-256 |
|---|---|---|
| `MarcoMovie-0.7.14-windows-setup.exe` | 64396940 | `364c579143c2a01c08dc9a69576bd29363e5c374a761eca58e4e14dc4c3662ff` |
| `MarcoMovie-0.7.14-windows-x64-setup.exe` | 64396940 | `364c579143c2a01c08dc9a69576bd29363e5c374a761eca58e4e14dc4c3662ff` |
| `MarcoMovie-0.7.14-windows-x64.zip` | 88040372 | `e035a15df21b7fdc26b315117850f426b966b6c95d59f99f1deb4be2abf95f95` |
| `MarcoMovie-0.7.14-windows-x64-portable.zip` | 88040372 | `e035a15df21b7fdc26b315117850f426b966b6c95d59f99f1deb4be2abf95f95` |
| `MarcoMovie-windows-v0.7.14-source.zip` | 69381597 | `5b879983e724c2e7a1eb4b60b7f52d23bee9a695c222e11e89980a7dac3f17bc` |
