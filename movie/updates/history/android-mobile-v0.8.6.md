> 官网首发下载（夸克 / 百度网盘）：https://marco.pilipala9919.com/movie/ —— GitHub 只放源码与校验，国内下载认准官网，完全免费。

<!-- publish-after: 2027-01-02T04:38:45Z -->

# Marco Movie Android 手机 / 平板 0.8.6

2026 年 12 月 30 日发布，版本代码 `149`。适用于 Android 6.0 及以上手机、折叠屏和平板，支持 `armeabi-v7a` 和 `arm64-v8a`。沿用正式签名，可直接覆盖安装，保留账号、配置、收藏和观看记录。

## 杜比视界 MPV 蓝屏有声无画修复与卡包弹窗边缘裁剪修正

- **修复 MPV 播放杜比视界蓝屏（有声无画、HDR10 正常）的问题**：移除 `DolbyVision_P5_ForceIPT.glsl` 中仅 `vo=gpu-next` (`libplacebo`) 才支持的 `linearize()` 宏调用与 `textureLod()`，拆分为纯 GLSL ES 兼容的 PQ 与 SDR 两套强制 IPT 转换着色器并升级缓存文件名，彻底消除在 `vo=gpu`（如 Android 16+ Mali / 天玑 / 麒麟保护路径或 VO 回退路径）下着色器编译失败触发的纯蓝清屏（`RGB(0,13,128)`）；同步修正 `vo=gpu` 路由，避免对携带标准 HDR10 基层的杜比 Profile 7 / 8 误挂 Profile 5 IPT 着色器，并在切换 `vo` 时于 `vo=null` 阶段完成着色器同步。
- **修复源与资源卡包拉起网盘等卡片时左右边缘按钮被裁剪的问题**：重构拉起卡片详情面板的水平宽度与内边距计算（`computePopupPanelMetrics`），使滚动视口严格宽于 4 枚快捷按钮与内容卡片并保留安全侧边留白，彻底消除「扫码授权」「一键同步」等左右两端按钮圆角与描边被裁平的现象。
