# 远程弹窗与强制升级控制说明（MarcoMovie & MarcoTV）

两个独立控制文件（不会被任何发版同步脚本覆盖，推送后约 60 秒内生效）：

- **MarcoMovie 全端**：`movie/updates/notice.json`
  - 线上地址：`https://marcotv.wlj9919.top/movie/updates/notice.json`
  - 备用地址：`https://raw.githubusercontent.com/Pilipala9919/mtv/main/movie/updates/notice.json`
- **MarcoTV 全端（标准版 & 受限版）**：`updates/notice.json`
  - 线上地址：`https://marcotv.wlj9919.top/updates/notice.json`
  - 备用地址：`https://raw.githubusercontent.com/Pilipala9919/mtv/main/updates/notice.json`

> 提示：远程弹窗仅对集成了该能力的客户端版本生效；旧版本需先升级后才具备后续远程控制能力。

---

## 字段说明（`schema: 1`）

顶层字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `schema` | `number` | 固定为 `1` |
| `enabled` | `boolean` | 总开关。设为 `false` 可一键撤销全部弹窗（客户端联网后自动解除本地缓存强锁） |
| `notices` | `array` | 弹窗规则列表。命中多条时优先展示 `blocking: true` 的规则，同级按顺序取第一条 |

单条规则字段：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | `string` | 是 | 唯一标识（普通公告关闭后按 `id` 记住不再重复弹出；换新 `id` 才会再弹） |
| `enabled` | `boolean` | 否 | 默认 `true`，设为 `false` 临时关闭该条 |
| `blocking` | `boolean` | 否 | `true` = **不可关闭的强弹窗**（拦截返回键/手势/点击空白，完全阻断使用）；`false` = 普通可关闭公告 |
| `kind` | `string` | 否 | 语义标签：`force_upgrade`（强制升级）/ `announcement`（公告）/ `maintenance`（维护） |
| `platforms` | `string[]` | 否 | 留空或包含 `"all"` 表示该应用全端。可选值见下方对照表 |
| `minSupportedVersion` | `string` | 否 | 最低允许版本号（兼容别名 `minVersion`）：**低于**该版本即命中（如 `"0.8.20"` 会锁住 `0.8.19` 及更老版本） |
| `minSupportedBuild` | `number` | 否 | 最低允许构建号/versionCode（兼容别名 `minBuild`），默认 `0` 不限 |
| `maxAffectedVersion` | `string` | 否 | 最高受影响版本号（兼容别名 `maxVersion`）：**小于等于**该版本即命中 |
| `maxAffectedBuild` | `number` | 否 | 最高受影响构建号（兼容别名 `maxBuild`），默认 `0` 不限 |
| `affectedVersions` | `string[]` | 否 | 精确命中某些版本号（如 `["0.8.19", "0.8.18"]`） |
| `excludeVersions` | `string[]` | 否 | 排除某些版本号（安全阀，命中排除列表时绝不弹窗） |
| `expiresAt` | `string` | 否 | 可选 UTC 过期时间（ISO-8601，如 `"2027-01-01T00:00:00Z"`），过期后不再触发 |
| `title` | `string` | 是 | 弹窗标题 |
| `message` | `string` | 是 | 弹窗正文（支持 `\n` 换行） |
| `primaryActionLabel` | `string` | 否 | 主按钮文案（如 `"立即更新"` / `"前往官网下载"`） |
| `primaryActionType` | `string` | 否 | `"update"`（调起内置更新页，无内置更新器的端自动回退打开链接/展示二维码）/ `"url"`（打开外部链接或展示二维码）/ `"none"` |
| `primaryActionUrl` | `string` | 否 | 主按钮 HTTPS 链接（仅允许公开 `https://` 地址） |
| `secondaryActionLabel` | `string` | 否 | 次按钮文案（可选） |
| `secondaryActionUrl` | `string` | 否 | 次按钮 HTTPS 链接（仅允许公开 `https://` 地址） |
| `dismissLabel` | `string` | 否 | 仅 `blocking: false` 时生效，关闭按钮文案，默认 `"我知道了"` |
| `allowRetryCheck` | `boolean` | 否 | 仅 `blocking: true` 时生效，默认 `true`，提供「重新检查」按钮方便用户联网解除已撤销的弹窗 |
| `cacheOffline` | `boolean` | 否 | 仅 `blocking: true` 时生效，默认 `true`。联网收到强锁后本地缓存记住，防止断网重开绕过；升级到新版或服务端撤销并联网后自动解锁 |

---

## 平台名称对照表

- **MarcoMovie (`movie/updates/notice.json`)**：
  - `"all"` — 全部端
  - `"ios"` — iOS / iPadOS
  - `"appletv"`（别名 `"tvos"`）— Apple TV
  - `"android-tv"` — Android 电视/盒子端
  - `"android-mobile"` — Android 手机/平板端
  - `"android-lite"`（别名 `"lite"`）— Android Lite
  - `"macos"` — macOS 桌面端
  - `"windows"` — Windows 桌面端
  - `"harmonyos"`（别名 `"ohos"`）— 鸿蒙（手机/平板/2合1/智慧屏）
- **MarcoTV (`updates/notice.json`)**：
  - `"all"` — 标准版 + 受限版
  - `"android-tv"`（别名 `"standard"`）— 标准版
  - `"android-tv-restricted"`（别名 `"restricted"`）— 受限版

---

## 常用模板（直接复制修改即可）

### 1. 强制升级（老版本彻底不可使用）

```json
{
  "schema": 1,
  "enabled": true,
  "notices": [
    {
      "id": "ios-force-upgrade-0.8.20",
      "enabled": true,
      "blocking": true,
      "kind": "force_upgrade",
      "platforms": ["ios"],
      "minSupportedVersion": "0.8.20",
      "title": "请升级到最新版本",
      "message": "当前版本已停止使用，请更新至 v0.8.20 或更高版本后继续体验。\n\n覆盖安装不会丢失本地配置与收藏。",
      "primaryActionLabel": "立即更新",
      "primaryActionType": "update",
      "primaryActionUrl": "https://marcotv.wlj9919.top/movie/",
      "secondaryActionLabel": "前往官网/网盘下载",
      "secondaryActionUrl": "https://marcotv.wlj9919.top/movie/",
      "allowRetryCheck": true,
      "cacheOffline": true
    }
  ]
}
```

### 2. 全版本不可关闭通知（停服 / 域名迁移 / 紧急公告）

```json
{
  "schema": 1,
  "enabled": true,
  "notices": [
    {
      "id": "global-migration-202612",
      "enabled": true,
      "blocking": true,
      "kind": "maintenance",
      "platforms": ["all"],
      "title": "重要通知",
      "message": "服务正在迁移中，请前往新官网获取最新安装包。",
      "primaryActionLabel": "前往官网查看",
      "primaryActionType": "url",
      "primaryActionUrl": "https://marcotv.wlj9919.top/movie/",
      "allowRetryCheck": true,
      "cacheOffline": true
    }
  ]
}
```

### 3. 普通可关闭公告（每台设备只弹一次）

```json
{
  "schema": 1,
  "enabled": true,
  "notices": [
    {
      "id": "holiday-notice-202612",
      "enabled": true,
      "blocking": false,
      "kind": "announcement",
      "platforms": ["all"],
      "title": "版本更新提醒",
      "message": "官网已同步最新版本，欢迎前往体验新功能。",
      "primaryActionLabel": "前往查看",
      "primaryActionType": "url",
      "primaryActionUrl": "https://marcotv.wlj9919.top/movie/",
      "dismissLabel": "我知道了"
    }
  ]
}
```

### 4. 一键撤销全部弹窗并解锁已缓存用户

```json
{
  "schema": 1,
  "enabled": false,
  "notices": []
}
```

推送前可运行 `python3 scripts/test_remote_notice.py` 校验 JSON 格式是否合法。
