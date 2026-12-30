> 官网首发下载（夸克 / 百度网盘）：https://marco.pilipala9919.com/movie/ —— GitHub 只放源码与校验，国内下载认准官网，完全免费。

<!-- publish-after: 2027-01-02T15:21:50Z -->

# Marco Movie Android 手机 / 平板 0.8.8

2026 年 12 月 30 日发布，版本代码 `151`。适用于 Android 6.0 及以上手机、折叠屏和平板，支持 `armeabi-v7a` 和 `arm64-v8a`。沿用正式签名，可直接覆盖安装，保留账号、配置、收藏和观看记录。

## Emby / Jellyfin `.strm` 302 直链播放修复、单剧片头片尾 0 秒记忆与后台生命周期稳定性修复

- **修复 Emby / Jellyfin `.strm` 302 直链资源回退 NAS 转码导致服务端 CPU 高占用问题**：将非旧版播放器的 `PlaybackInfo` `MaxStreamingBitrate` 放宽至 `1000000000`，在 `DirectPlayProfiles` 补充 `strm`、主流音视频编码及兜底 Video Profile，并补充 `SubtitleProfiles`（`Embed` / `External`）；解析播放地址时按「外部直链 `DirectStreamUrl` → 客户端可达的 HTTP(S) `Path`（即使服务器未探测而返回 `SupportsDirectPlay: false`，同时过滤回环与单标签容器内网主机）→ 同源 `DirectStreamUrl`（保留反代子路径并剥离 URL 凭据参数）→ `/Videos/{id}/stream?Static=true` → 转码流」顺序直连，且仅对同源媒体服务器携带鉴权请求头，避免跨域 302 鉴权头泄露。
- **支持单部影片独立关闭自动跳过片头/片尾且不污染全局设置（关联 #364 / PR #405）**：新增 `VideoSkipStore.EXPLICIT_ZERO` 持久化标记，在开启全局片头/片尾时长或 TheIntroDB 自动跳过时，将单部影片设为 `0 秒` 即可在跨集与重启后持续生效并同步屏蔽该剧的 TheIntroDB 自动跳过与无缝切集预跳，不影响其他影片；点击「恢复默认」可随时恢复继承默认跳过策略。
- **修复 Activity 销毁后延迟触发标题词库学习引发的线程池拒绝异常（修复 #326 / PR #399）**：在 `SourceController.learnTitles` / `learnPendingTitles` 与 `TvCuratedHome` 补齐 `isDestroyed()` / `isFinishing()` / `phoneticWork.isShutdown()` 防护及 `RejectedExecutionException` 兜底，并为 `pendingTitles` 读写与清空补齐同步锁保护。
