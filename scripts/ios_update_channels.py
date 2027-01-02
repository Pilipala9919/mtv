"""iOS 0.9.6 migrates both legacy feeds to the website. Only v2 carries channels."""
import hashlib
import json
import re
import shutil
import zipfile

CUTOVER = (0, 9, 6)
V2 = "ios-ota-v2.json"
NOTICE = ("请到官网下载适合本机系统的 IPA，使用原安装方式覆盖安装。"
          "iOS 14 请选兼容包，iOS 15 及以上请选择主包。请勿卸载原应用。")


def uses_channels(version):
    return (isinstance(version, str) and re.fullmatch(r"\d+\.\d+\.\d+", version)
            and tuple(map(int, version.split("."))) >= CUTOVER)


def entry_name(key, version):
    return f"MarcoMovie-{version}-{key}-unsigned.ipa"


def publish_channels(feed, quark, sponsors):
    """Never advertise an unverified ZIP, stale provider record or bare IPA URL."""
    version = feed["versionName"]
    migration = version == "0.9.6"
    feed["manualDownloadOnly"] = migration
    for name, package in feed["packages"].items():
        package.pop("url", None)
        key = "ios14" if name.endswith("-ios14-unsigned.ipa") else "ios"
        entry = entry_name(key, version)
        archive = entry[:-4] + "-ota.zip"
        if migration:
            continue
        record = quark.get(key) or {}
        share = record.get("share_url", "")
        if (record.get("file") == name and record.get("version") == version
                and record.get("sha256") == package["sha256"]
                and record.get("ota_zip") == archive
                and record.get("ota_sha256") == package["sha256"]
                and re.fullmatch(r"https://pan\.quark\.cn/s/[a-zA-Z0-9_-]+", share)):
            package["panShares"] = [dict(provider="quark", archive="zip",
                                         entry=entry, shareUrl=share)]
        # Only a gateway operator's confirmed file digest may enable the private origin.
        if sponsors.get(entry) == package["sha256"]:
            package["sponsorUrl"] = ("https://marcotv.wlj9919.top/movie/api/ota-download"
                                     f"?platform=ios&version={version}&file={entry}")


def upload_source(feed_path, feed):
    """Resolve a CI-only upload source without handing an installer link to old clients."""
    if (feed_path.name != "ios-ota.json" or feed.get("platform") != "ios"
            or feed.get("manualDownloadOnly") is not True
            or not uses_channels(feed.get("versionName"))):
        return feed
    version = feed["versionName"]
    data = json.loads(feed_path.with_name(V2).read_text(encoding="utf-8"))
    if data.get("versionName") != version or data.get("platform") != "ios":
        raise ValueError("Mismatched iOS delivery manifest")
    allowed = {entry_name("ios", version), entry_name("ios14", version),
               f"MarcoMovie-{version}-ios-iphone-ipad-unsigned.ipa"}
    for name, package in data["packages"].items():
        if name not in allowed:
            raise ValueError("Unrecognized iOS asset")
        base = "https://github.com/Pilipala9919/MarcoMovie/releases/download"
        package["url"] = f"{base}/ios-v{version}/{name}"
        if data.get("staged"):
            asset = package["github_asset_id"]
            if type(asset) is not int or asset <= 0:
                raise ValueError("Invalid iOS staging asset")
            package["url"] = f"https://api.github.com/repos/Pilipala9919/MarcoMovie/releases/assets/{asset}"
    return data


def prepare_archive(local, key, version, digest):
    """The app reads one flat ZIP_STORED entry, including on iOS 14."""
    if key not in ("ios", "ios14") or not uses_channels(version):
        raise ValueError("Invalid iOS OTA package")
    entry = entry_name(key, version)
    archive = local.with_name(entry[:-4] + "-ota.zip")
    info = zipfile.ZipInfo(entry, (2026, 1, 1, 0, 0, 0))
    info.external_attr = 0o644 << 16
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as z:
        with local.open("rb") as src, z.open(info, "w") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
    with zipfile.ZipFile(archive) as z, z.open(entry) as src:
        if (z.getinfo(entry).file_size != local.stat().st_size
                or hashlib.file_digest(src, "sha256").hexdigest() != digest):
            raise ValueError("iOS OTA payload differs from published IPA")
    return archive
