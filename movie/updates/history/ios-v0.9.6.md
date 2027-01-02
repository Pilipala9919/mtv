# Marco Movie iOS / iPadOS 0.9.6

**本次升级需要到[官网](https://marcotv.wlj9919.top/movie/)手动下载 IPA。** 所有早于 0.9.6 的版本均需手动覆盖安装一次。iOS 15 及以上请选择 iPhone / iPad 主包，iOS 14 请选择兼容包。请勿卸载旧版，建议先备份，再沿用原签名和安装方式覆盖安装。

## 软件更新

- 从 0.9.6 起，后续版本使用独立更新通道。普通更新直接引导登录夸克网盘，极速通道在赞助者镜像可用时提供直连。应用内不再提供 GitHub 下载选项。
- 更新前先看摘要。下载后会校验安装包大小和 SHA-256，通过后再按当前安装方式操作。

## 播放与下载

- 修复部分环境下 MPV 初始化缺少图形接口的问题。按片源尺寸处理 4K 原画，调整横竖屏切换时的画面比例，增加渲染诊断。
- 优化拖动快进、暂停后从后台返回及恢复播放时的画面刷新。区分内核切换和线路失败，突出详情页播放按钮。
- 从历史记录续播时优先找回原站点和线路，在小窗里显示进度。改进网盘离线下载的地址解析和失败重试。

## 我的与设置

- 重排收藏和历史顶部的返回键、切换栏和操作按钮，改善海报滑过时的文字可读性。调整观影报告、设置二级页的返回操作和浅色模式下的按钮配色。
- MarcoBuddy 小幽灵可互动、转动查看和自由混搭单品。正式版从素身开始，按累计观看 10、50、100、200、300、500 和 888 小时分阶段解锁。试穿和更新测试入口均已关闭。

## 安装包校验

版本 0.9.6，构建号 133。包名沿用 `com.pilipala.marcoMovie`。

| 文件 | 适用系统 | SHA-256 |
| --- | --- | --- |
| `MarcoMovie-0.9.6-ios-iphone-ipad-unsigned.ipa` | iOS 15 及以上，iPhone 和 iPad 推荐 | `f5d88e47d0e20c749b71a4db023c674b9b91dfde7dd68be0d2cc21289ee1a3bd` |
| `MarcoMovie-0.9.6-ios-unsigned.ipa` | 同一主包的兼容文件名 | `f5d88e47d0e20c749b71a4db023c674b9b91dfde7dd68be0d2cc21289ee1a3bd` |
| `MarcoMovie-0.9.6-ios14-unsigned.ipa` | iOS 14 兼容包 | `0da09646207ff7a9bbde0955ef5bb2a29359a0425c6b7f721da48a771a9ec57e` |
| `MarcoMovie-ios-v0.9.6-source.zip` | 89884007 | `e2adf156db8263eed99f809ed430b1211fe6752547b60d20ede68c711d74b4f7` |

## 验证范围

[构建提交 97c2e332](https://github.com/Pilipala9919/MarcoMovie/commit/97c2e33221a72f76be85b26160092425eb17ee8d) 的 [GitHub Actions 检查](https://github.com/Pilipala9919/MarcoMovie/actions/runs/53260768228) 覆盖工程检查、Swift 核心测试、iPhone 与 iPad 模拟器回归和双包验包。LC+SS 下的 4K 播放、长时间切后台恢复和实际网盘传输仍需真机验证。

> 发布目标主线提交：[`25564f40`](https://github.com/Pilipala9919/MarcoMovie/commit/25564f409fe078f65b3389af14dee27b99f554c5)

