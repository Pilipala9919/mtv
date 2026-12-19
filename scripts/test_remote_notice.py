#!/usr/bin/env python3
"""Validate MarcoMovie and MarcoTV remote notice control manifests and headers."""

from __future__ import annotations

import datetime
import ipaddress
import json
import pathlib
import unittest
from urllib.parse import urlparse


ROOT = pathlib.Path(__file__).resolve().parent.parent

VALID_MOVIE_PLATFORMS = {
    "all",
    "*",
    "ios",
    "appletv",
    "tvos",
    "android-tv",
    "android-mobile",
    "android-lite",
    "lite",
    "macos",
    "windows",
    "harmonyos",
    "ohos",
}

VALID_TV_PLATFORMS = {
    "all",
    "*",
    "marcotv",
    "android-tv",
    "standard",
    "android-tv-restricted",
    "restricted",
}

VALID_ACTION_TYPES = {"", "update", "url", "none"}


def _parse_numeric_ipv4(host: str) -> int | None:
    parts = host.split(".")
    if not parts or len(parts) > 4:
        return None
    vals: list[int] = []
    for p in parts:
        if not p:
            return None
        try:
            if p.startswith(("0x", "0X")):
                if len(p) <= 2:
                    return None
                v = int(p, 16)
            elif len(p) > 1 and p[0] == "0":
                v = int(p, 8)
            else:
                v = int(p, 10)
        except ValueError:
            return None
        if v < 0:
            return None
        vals.append(v)
    if len(vals) == 1:
        return vals[0] if vals[0] <= 0xFFFFFFFF else None
    if len(vals) == 2:
        return ((vals[0] << 24) | vals[1]) if (vals[0] <= 0xFF and vals[1] <= 0xFFFFFF) else None
    if len(vals) == 3:
        return (
            ((vals[0] << 24) | (vals[1] << 16) | vals[2])
            if (vals[0] <= 0xFF and vals[1] <= 0xFF and vals[2] <= 0xFFFF)
            else None
        )
    if all(v <= 0xFF for v in vals):
        return (vals[0] << 24) | (vals[1] << 16) | (vals[2] << 8) | vals[3]
    return None


def is_private_or_unsafe_host(host: str) -> bool:
    h = host.strip().lower().rstrip(".")
    if not h:
        return True
    if h == "localhost" or h.endswith((".localhost", ".local", ".internal")):
        return True
    if ":" in h:
        return True
    num_v4 = _parse_numeric_ipv4(h)
    if num_v4 is not None:
        return not ipaddress.IPv4Address(num_v4).is_global
    try:
        ip = ipaddress.ip_address(h)
        return not ip.is_global
    except ValueError:
        pass
    # Reject single-integer or non-dotted hostnames
    if "." not in h:
        return True
    return False


def validate_iso_timestamp(raw: str, ctx: str) -> None:
    s = raw.strip()
    if not s:
        return
    try:
        if len(s) == 10 and s[4] == "-" and s[7] == "-":
            datetime.date.fromisoformat(s)
            return
        norm = s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s
        dt = datetime.datetime.fromisoformat(norm)
        if dt.tzinfo is None:
            raise AssertionError(
                f"{ctx}.expiresAt: full timestamp must include timezone (Z or +/-HH:MM): {raw!r}"
            )
    except ValueError as exc:
        raise AssertionError(f"{ctx}.expiresAt: invalid ISO-8601 timestamp {raw!r}") from exc


def validate_manifest(data: object, valid_platforms: set[str], label: str) -> None:
    if not isinstance(data, dict):
        raise AssertionError(f"{label}: root must be a JSON object")
    if data.get("schema") != 1:
        raise AssertionError(f"{label}: schema must be 1")
    if "enabled" in data and not isinstance(data["enabled"], bool):
        raise AssertionError(f"{label}: enabled must be boolean")
    notices = data.get("notices")
    if not isinstance(notices, list):
        raise AssertionError(f"{label}: notices must be a list")

    seen_ids: set[str] = set()
    for idx, item in enumerate(notices):
        ctx = f"{label}.notices[{idx}]"
        if not isinstance(item, dict):
            raise AssertionError(f"{ctx}: must be an object")
        nid = str(item.get("id", "")).strip()
        if not nid:
            raise AssertionError(f"{ctx}: id must be non-empty")
        if nid in seen_ids:
            raise AssertionError(f"{ctx}: duplicate id {nid!r}")
        seen_ids.add(nid)

        title = str(item.get("title", "")).strip()
        message = str(item.get("message", "")).strip()
        if not title and not message:
            raise AssertionError(f"{ctx}: title or message must be non-empty")

        for bool_key in ("enabled", "blocking", "allowRetryCheck", "cacheOffline"):
            if bool_key in item and not isinstance(item[bool_key], bool):
                raise AssertionError(f"{ctx}.{bool_key}: must be boolean")

        for int_key in ("minSupportedBuild", "minBuild", "maxAffectedBuild", "maxBuild"):
            if int_key in item and (
                isinstance(item[int_key], bool)
                or not isinstance(item[int_key], int)
                or item[int_key] < 0
            ):
                raise AssertionError(f"{ctx}.{int_key}: must be non-negative int")

        if "expiresAt" in item and item["expiresAt"] is not None:
            if not isinstance(item["expiresAt"], str):
                raise AssertionError(f"{ctx}.expiresAt: must be string")
            validate_iso_timestamp(item["expiresAt"], ctx)

        platforms = item.get("platforms", [])
        if isinstance(platforms, str):
            platforms = [platforms]
        if not isinstance(platforms, list):
            raise AssertionError(f"{ctx}.platforms: must be list of strings")
        for p in platforms:
            norm = str(p).strip().lower()
            if norm and norm not in valid_platforms:
                raise AssertionError(f"{ctx}.platforms: unknown platform {p!r}")

        action_type = str(item.get("primaryActionType", "")).strip().lower()
        if action_type not in VALID_ACTION_TYPES:
            raise AssertionError(f"{ctx}.primaryActionType: invalid {action_type!r}")

        for url_key in ("primaryActionUrl", "secondaryActionUrl"):
            raw_url = str(item.get(url_key, "")).strip()
            if not raw_url:
                continue
            if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in raw_url):
                raise AssertionError(f"{ctx}.{url_key}: contains whitespace/control chars")
            parsed = urlparse(raw_url)
            try:
                port = parsed.port
            except ValueError as exc:
                raise AssertionError(f"{ctx}.{url_key}: malformed port") from exc
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or (port is not None and port != 443)
                or is_private_or_unsafe_host(parsed.hostname)
            ):
                raise AssertionError(
                    f"{ctx}.{url_key}: must be a clean public https:// (port 443) URL without userinfo"
                )


class RemoteNoticeControlTest(unittest.TestCase):
    def test_manifests_are_valid(self) -> None:
        movie_path = ROOT / "movie" / "updates" / "notice.json"
        tv_path = ROOT / "updates" / "notice.json"
        self.assertTrue(movie_path.is_file(), "missing movie/updates/notice.json")
        self.assertTrue(tv_path.is_file(), "missing updates/notice.json")

        movie_data = json.loads(movie_path.read_text(encoding="utf-8"))
        tv_data = json.loads(tv_path.read_text(encoding="utf-8"))
        validate_manifest(movie_data, VALID_MOVIE_PLATFORMS, "movie/updates/notice.json")
        validate_manifest(tv_data, VALID_TV_PLATFORMS, "updates/notice.json")

    def test_headers_have_detached_short_cache_for_notice_json(self) -> None:
        headers = (ROOT / "_headers").read_text(encoding="utf-8")
        self.assertIn("/updates/notice.json\n  ! Content-Type\n  ! Cache-Control", headers)
        self.assertIn(
            "/movie/updates/notice.json\n  ! Content-Type\n  ! Cache-Control\n  ! X-Content-Type-Options",
            headers,
        )
        self.assertIn("Cache-Control: public, max-age=60", headers)

    def test_sync_scripts_do_not_overwrite_notice_json(self) -> None:
        for script_name in (
            "sync_release.py",
            "sync_platform_packages.py",
            "android_update_packages.py",
            "sync_movie_mirror.py",
        ):
            src = (ROOT / "scripts" / script_name).read_text(encoding="utf-8")
            self.assertNotIn("notice.json", src, f"{script_name} must not overwrite notice.json")

    def test_validator_rejects_bad_samples(self) -> None:
        with self.assertRaises(AssertionError):
            validate_manifest({"schema": 2, "notices": []}, VALID_MOVIE_PLATFORMS, "bad")
        for bad_url in (
            "javascript:alert(1)",
            "https://marcotv.wlj9919.top:8443/movie/",
            "https://marcotv.wlj9919.top:badport/movie/",
            "https://localhost/admin",
            "https://" + "127.0.0.1/x",
            "https://" + "0177.0.0.1/x",
            "https://" + "0x7f.0.0.1/x",
            "https://[::1]/x",
        ):
            with self.assertRaises(AssertionError):
                validate_manifest(
                    {
                        "schema": 1,
                        "enabled": True,
                        "notices": [
                            {"id": "x", "title": "t", "primaryActionUrl": bad_url}
                        ],
                    },
                    VALID_MOVIE_PLATFORMS,
                    "bad-url",
                )
        for bad_expiry in ("not-a-date", "2026-01-01T12:00:00", "2026-02-31"):
            with self.assertRaises(AssertionError):
                validate_manifest(
                    {
                        "schema": 1,
                        "enabled": True,
                        "notices": [{"id": "x", "title": "t", "expiresAt": bad_expiry}],
                    },
                    VALID_MOVIE_PLATFORMS,
                    "bad-expiry",
                )


if __name__ == "__main__":
    unittest.main()
