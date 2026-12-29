"""Core extraction, download, muxing, and GIF conversion logic for X/Twitter and Instagram."""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import requests

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

ALLOWED_HOSTS = {
    "twitter.com",
    "www.twitter.com",
    "mobile.twitter.com",
    "m.twitter.com",
    "x.com",
    "www.x.com",
    "mobile.x.com",
    "fxtwitter.com",
    "www.fxtwitter.com",
    "fixupx.com",
    "vxtwitter.com",
    "www.vxtwitter.com",
    "fixvx.com",
    "nitter.net",
}

DIRECT_VIDEO_HOSTS = {
    "video.twimg.com",
}

INSTAGRAM_HOSTS = {
    "instagram.com",
    "www.instagram.com",
    "m.instagram.com",
    "instagr.am",
    "www.instagr.am",
    "ddinstagram.com",
    "www.ddinstagram.com",
    "vxinstagram.com",
    "www.vxinstagram.com",
    "kkinstagram.com",
    "www.kkinstagram.com",
}

INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class TwitterDownloaderError(Exception):
    """User-facing error during tweet lookup, download, or conversion."""


class DownloadCancelledError(TwitterDownloaderError):
    """Raised when the user cancels an active download or conversion."""


@dataclass
class VideoVariant:
    url: str
    bitrate: int = 0
    width: int | None = None
    height: int | None = None
    is_hls: bool = False
    audio_url: str | None = None


@dataclass
class MediaItem:
    url: str
    media_type: str  # "gif" or "video"
    tweet_id: str
    author: str = "twitter"
    tweet_text: str = ""
    thumbnail_url: str | None = None
    width: int | None = None
    height: int | None = None
    duration_sec: float | None = None
    index: int = 1
    total: int = 1
    variants: list[VideoVariant] | None = None
    platform: str = "twitter"  # "twitter" or "instagram"

    def select_variant(self, max_height: int | None = None) -> VideoVariant:
        """Choose the best matching variant for a requested max video height."""
        pool = list(self.variants or [])
        if not pool:
            return VideoVariant(
                url=self.url,
                width=self.width,
                height=self.height,
                is_hls=".m3u8" in self.url.lower(),
            )

        # Prefer direct MP4 variants over HLS playlists
        mp4s = [v for v in pool if not v.is_hls]
        candidates = mp4s if mp4s else pool

        def _score(v: VideoVariant) -> tuple[int, int, int]:
            # Tie-break in favor of progressive MP4 (already has audio, no mux step needed)
            has_muxed_audio = 1 if v.audio_url is None else 0
            return (v.height or 0, v.bitrate or 0, has_muxed_audio)

        if max_height is None:
            return max(candidates, key=_score)

        # Match variants whose short/height dimension fits max_height
        fitting = [v for v in candidates if v.height and v.height <= max_height]
        if fitting:
            return max(fitting, key=_score)

        # If all known variants are taller than max_height, pick the smallest known one
        with_h = [v for v in candidates if v.height]
        if with_h:
            return min(with_h, key=lambda v: (v.height or 0, v.bitrate or 0))

        return max(candidates, key=_score)


ProgressCallback = Callable[[str, float | None], None]


def _normalize_url(raw_url: str) -> str:
    url = raw_url.strip()
    if not url:
        raise TwitterDownloaderError("Please paste an X / Twitter or Instagram link.")
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = "https://" + url
    return url


def detect_platform(raw_url: str) -> str:
    """Return 'twitter', 'instagram', or raise TwitterDownloaderError if unsupported."""
    normalized = _normalize_url(raw_url)
    parsed = urlparse(normalized)
    host = (parsed.hostname or "").lower()
    if host in ALLOWED_HOSTS or host in DIRECT_VIDEO_HOSTS:
        return "twitter"
    if host in INSTAGRAM_HOSTS:
        return "instagram"
    raise TwitterDownloaderError(
        "Please paste a valid X / Twitter or Instagram link "
        "(e.g. https://x.com/user/status/... or https://instagram.com/reel/...)."
    )


def parse_instagram_url(raw_url: str) -> tuple[str | None, str, str]:
    """Parse an Instagram post/reel/tv URL.

    Returns (username_or_none, shortcode, canonical_url).
    """
    normalized = _normalize_url(raw_url)
    parsed = urlparse(normalized)
    host = (parsed.hostname or "").lower()
    if host not in INSTAGRAM_HOSTS:
        raise TwitterDownloaderError(
            "Please paste a valid Instagram link (e.g. https://www.instagram.com/reel/ABC123/)."
        )

    parts = [p for p in parsed.path.split("/") if p]
    if not parts:
        raise TwitterDownloaderError(
            "Could not find a post or reel ID in that Instagram link."
        )

    if parts[0].lower() == "stories":
        raise TwitterDownloaderError(
            "Instagram Stories require login and aren't supported. Try a public Reel or Post link."
        )

    username: str | None = None
    kind: str | None = None
    shortcode: str | None = None

    for i, part in enumerate(parts):
        pl = part.lower()
        if pl in ("reel", "reels", "p", "tv") and i + 1 < len(parts):
            candidate = parts[i + 1]
            if re.match(r"^[A-Za-z0-9_-]+$", candidate):
                kind = "reel" if pl in ("reel", "reels") else ("tv" if pl == "tv" else "p")
                shortcode = candidate
                if i >= 1 and parts[i - 1].lower() not in ("share", "reel", "reels", "p", "tv"):
                    username = parts[i - 1].lstrip("@")
                break

    if not shortcode or not kind:
        raise TwitterDownloaderError(
            "Could not find a Reel or Post ID in that Instagram link. "
            "Make sure it looks like instagram.com/reel/<code>/ or instagram.com/p/<code>/."
        )

    canonical = f"https://www.instagram.com/{kind}/{shortcode}/"
    return username, shortcode, canonical


def parse_tweet_url(raw_url: str) -> tuple[str | None, str | None, str | None]:
    """Parse a Twitter/X URL.

    Returns (username, tweet_id, direct_media_url).
    If direct_media_url is set, the URL points directly to a video.twimg.com MP4.
    """
    normalized = _normalize_url(raw_url)
    parsed = urlparse(normalized)
    host = (parsed.hostname or "").lower()

    if host in DIRECT_VIDEO_HOSTS:
        if parsed.path.lower().endswith(".mp4"):
            stem = Path(parsed.path).stem or "tweet_video"
            return "twitter", stem, normalized
        raise TwitterDownloaderError("That direct media link does not point to an MP4 file.")

    if host not in ALLOWED_HOSTS:
        raise TwitterDownloaderError(
            "Please paste a valid Twitter / X link (for example: https://x.com/user/status/1234567890)."
        )

    parts = [p for p in parsed.path.split("/") if p]
    tweet_id: str | None = None
    username: str | None = None

    for i, part in enumerate(parts):
        if part.lower() in ("status", "statuses") and i + 1 < len(parts):
            candidate = parts[i + 1]
            if candidate.isdigit():
                tweet_id = candidate
                if i >= 1 and parts[i - 1].lower() not in ("i", "web"):
                    username = parts[i - 1].lstrip("@")
                break

    if not tweet_id:
        raise TwitterDownloaderError(
            "Could not find a tweet ID in that link. Make sure it contains /status/<id>."
        )

    return username, tweet_id, None


def _syndication_token(tweet_id: str) -> str:
    """Compute the public embed token expected by cdn.syndication.twimg.com."""
    val = (float(tweet_id) / 1e15) * math.pi
    # Base36 conversion matching Twitter's JS implementation: (val).toString(36)
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    int_part = int(val)
    frac_part = val - int_part
    out = ""
    if int_part == 0:
        out = "0"
    else:
        n = int_part
        while n > 0:
            n, r = divmod(n, 36)
            out = chars[r] + out
    frac_digits = []
    for _ in range(12):
        frac_part *= 36
        d = int(frac_part)
        frac_digits.append(chars[d])
        frac_part -= d
    token = (out + "".join(frac_digits)).replace("0", "").replace(".", "")
    return token or "x"


_URL_DIMS_RE = re.compile(r"/vid/(?:[^/]+/)?(\d{2,5})x(\d{2,5})/")


def _dims_from_url(url: str) -> tuple[int | None, int | None]:
    m = _URL_DIMS_RE.search(url)
    if not m:
        return None, None
    return int(m.group(1)), int(m.group(2))


def _dedupe_variants(variants: list[VideoVariant]) -> list[VideoVariant]:
    seen: set[str] = set()
    out: list[VideoVariant] = []
    for v in variants:
        if not v.url or v.url in seen:
            continue
        seen.add(v.url)
        if not (v.width and v.height):
            uw, uh = _dims_from_url(v.url)
            if uw and uh:
                v.width = v.width or uw
                v.height = v.height or uh
        out.append(v)
    return out


def _variants_from_list(raw_variants: list[dict]) -> list[VideoVariant]:
    variants: list[VideoVariant] = []
    for v in raw_variants:
        if not isinstance(v, dict):
            continue
        vurl = v.get("url")
        if not vurl:
            continue
        ctype = (v.get("content_type") or v.get("container") or "").lower()
        is_hls = "mpegurl" in ctype or ".m3u8" in vurl.lower()
        is_mp4 = "mp4" in ctype or ".mp4" in vurl.lower()
        if not is_mp4 and not is_hls:
            continue
        uw, uh = _dims_from_url(vurl)
        variants.append(
            VideoVariant(
                url=vurl,
                bitrate=int(v.get("bitrate") or 0),
                width=v.get("width") or uw,
                height=v.get("height") or uh,
                is_hls=is_hls,
            )
        )
    return _dedupe_variants(variants)


def _pick_best_mp4_variant(variants: list[dict]) -> str | None:
    parsed = _variants_from_list(variants)
    mp4s = [v for v in parsed if not v.is_hls]
    if not mp4s:
        return parsed[0].url if parsed else None
    mp4s.sort(key=lambda v: (v.height or 0, v.bitrate or 0), reverse=True)
    return mp4s[0].url


def _finalize_items(items: list[MediaItem]) -> list[MediaItem]:
    total = len(items)
    for idx, item in enumerate(items, start=1):
        item.index = idx
        item.total = total
    return items


def _fetch_from_fxtwitter(username: str | None, tweet_id: str, timeout: int) -> list[MediaItem]:
    user_seg = username or "i"
    url = f"https://api.fxtwitter.com/{user_seg}/status/{tweet_id}"
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    if resp.status_code == 404:
        raise TwitterDownloaderError("Tweet not found, deleted, or from a private account.")
    resp.raise_for_status()
    payload = resp.json()
    tweet = payload.get("tweet")
    if not isinstance(tweet, dict):
        raise RuntimeError("Unexpected fxtwitter response format")
    author = (tweet.get("author") or {}).get("screen_name") or username or "twitter"
    text = (tweet.get("text") or "").strip()
    media = tweet.get("media") or {}
    entries = media.get("all") or media.get("videos") or []

    items: list[MediaItem] = []
    for entry in entries:
        mtype = (entry.get("type") or "").lower()
        if mtype not in ("gif", "video"):
            continue
        video_url = entry.get("url")
        variants = _variants_from_list(
            list(entry.get("formats") or []) + list(entry.get("variants") or [])
        )
        if video_url:
            uw, uh = _dims_from_url(video_url)
            variants = _dedupe_variants(
                variants
                + [
                    VideoVariant(
                        url=video_url,
                        width=entry.get("width") or uw,
                        height=entry.get("height") or uh,
                        is_hls=".m3u8" in video_url.lower(),
                    )
                ]
            )
        if not video_url and variants:
            video_url = variants[0].url
        if not video_url:
            continue
        items.append(
            MediaItem(
                url=video_url,
                media_type="gif" if mtype == "gif" else "video",
                tweet_id=tweet_id,
                author=author,
                tweet_text=text,
                thumbnail_url=entry.get("thumbnail_url"),
                width=entry.get("width"),
                height=entry.get("height"),
                duration_sec=entry.get("duration"),
                variants=variants,
            )
        )
    return _finalize_items(items)


def _fetch_from_vxtwitter(username: str | None, tweet_id: str, timeout: int) -> list[MediaItem]:
    user_seg = username or "i"
    url = f"https://api.vxtwitter.com/{user_seg}/status/{tweet_id}"
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    if resp.status_code == 404:
        raise TwitterDownloaderError("Tweet not found, deleted, or from a private account.")
    resp.raise_for_status()
    payload = resp.json()
    author = payload.get("user_screen_name") or username or "twitter"
    text = (payload.get("text") or "").strip()
    entries = payload.get("media_extended") or []

    items: list[MediaItem] = []
    for entry in entries:
        mtype = (entry.get("type") or "").lower()
        if mtype not in ("gif", "video"):
            continue
        video_url = entry.get("url")
        if not video_url:
            continue
        size = entry.get("size") or {}
        dur_ms = entry.get("duration_millis")
        items.append(
            MediaItem(
                url=video_url,
                media_type="gif" if mtype == "gif" else "video",
                tweet_id=tweet_id,
                author=author,
                tweet_text=text,
                thumbnail_url=entry.get("thumbnail_url"),
                width=size.get("width"),
                height=size.get("height"),
                duration_sec=(dur_ms / 1000.0) if isinstance(dur_ms, (int, float)) else None,
            )
        )
    return _finalize_items(items)


def _fetch_from_syndication(tweet_id: str, timeout: int) -> list[MediaItem]:
    token = _syndication_token(tweet_id)
    url = f"https://cdn.syndication.twimg.com/tweet-result?id={tweet_id}&token={token}"
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    if resp.status_code == 404:
        raise TwitterDownloaderError("Tweet not found, deleted, or from a private account.")
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("__typename") == "TweetTombstone":
        raise TwitterDownloaderError("This tweet is unavailable, deleted, or private.")

    author = (payload.get("user") or {}).get("screen_name") or "twitter"
    text = (payload.get("text") or "").strip()
    media_details = payload.get("mediaDetails") or []
    items: list[MediaItem] = []
    for entry in media_details:
        mtype = (entry.get("type") or "").lower()
        if mtype not in ("animated_gif", "video"):
            continue
        video_info = entry.get("video_info") or {}
        raw_variants = video_info.get("variants") or []
        variants = _variants_from_list(raw_variants)
        video_url = _pick_best_mp4_variant(raw_variants)
        if not video_url:
            continue
        orig = entry.get("original_info") or {}
        dur_ms = video_info.get("duration_millis")
        items.append(
            MediaItem(
                url=video_url,
                media_type="gif" if mtype == "animated_gif" else "video",
                tweet_id=tweet_id,
                author=author,
                tweet_text=text,
                thumbnail_url=entry.get("media_url_https"),
                width=orig.get("width"),
                height=orig.get("height"),
                duration_sec=(dur_ms / 1000.0) if isinstance(dur_ms, (int, float)) else None,
                variants=variants,
            )
        )
    return _finalize_items(items)


class _SilentYtdlpLogger:
    def debug(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        pass

    def error(self, msg: str) -> None:
        pass


def _fetch_from_ytdlp(raw_url: str, username: str | None, tweet_id: str) -> list[MediaItem]:
    import yt_dlp  # imported lazily for fast startup

    canonical = f"https://x.com/{username or 'i'}/status/{tweet_id}"
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": False,
        "noplaylist": False,
        "logger": _SilentYtdlpLogger(),
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(canonical, download=False)
    except Exception as exc:
        if "no video could be found" in str(exc).lower():
            return []
        raise

    if not info:
        return []

    raw_entries = info.get("entries") if "entries" in info else [info]
    items: list[MediaItem] = []
    for entry in raw_entries:
        if not entry:
            continue
        variants: list[VideoVariant] = []
        for f in (entry.get("formats") or []):
            furl = f.get("url")
            if not furl:
                continue
            proto = (f.get("protocol") or "").lower()
            is_hls = "m3u8" in proto or ".m3u8" in furl.lower()
            is_mp4 = f.get("ext") == "mp4" or ".mp4" in furl.lower()
            if not is_mp4 and not is_hls:
                continue
            variants.append(
                VideoVariant(
                    url=furl,
                    bitrate=int((f.get("tbr") or 0) * 1000),
                    width=f.get("width"),
                    height=f.get("height"),
                    is_hls=is_hls,
                )
            )
        variants = _dedupe_variants(variants)

        video_url = entry.get("url")
        if video_url:
            uw, uh = _dims_from_url(video_url)
            variants = _dedupe_variants(
                variants
                + [
                    VideoVariant(
                        url=video_url,
                        width=entry.get("width") or uw,
                        height=entry.get("height") or uh,
                        is_hls=".m3u8" in video_url.lower(),
                    )
                ]
            )
        mp4s = [v for v in variants if not v.is_hls]
        if mp4s:
            mp4s.sort(key=lambda v: (v.height or 0, v.bitrate or 0), reverse=True)
            video_url = mp4s[0].url
        elif variants:
            video_url = variants[0].url
        if not video_url:
            continue
        is_gif = "/tweet_video/" in video_url
        items.append(
            MediaItem(
                url=video_url,
                media_type="gif" if is_gif else "video",
                tweet_id=tweet_id,
                author=(entry.get("uploader_id") or info.get("uploader_id") or username or "twitter").lstrip("@"),
                tweet_text=(entry.get("description") or info.get("description") or "").strip(),
                thumbnail_url=entry.get("thumbnail"),
                width=entry.get("width"),
                height=entry.get("height"),
                duration_sec=entry.get("duration"),
                variants=variants,
            )
        )
    return _finalize_items(items)


def fetch_tweet_media(raw_url: str, timeout: int = 15) -> list[MediaItem]:
    """Extract downloadable GIF/video media items from a Twitter/X URL."""
    username, tweet_id, direct_url = parse_tweet_url(raw_url)
    assert tweet_id is not None

    if direct_url:
        return [
            MediaItem(
                url=direct_url,
                media_type="gif" if "/tweet_video/" in direct_url else "video",
                tweet_id=tweet_id,
                author="twitter",
                tweet_text="Direct Twitter media link",
            )
        ]

    errors: list[str] = []
    not_found_count = 0
    tweet_exists_without_media = False

    for label, fetcher in (
        ("fxtwitter", lambda: _fetch_from_fxtwitter(username, tweet_id, timeout)),
        ("vxtwitter", lambda: _fetch_from_vxtwitter(username, tweet_id, timeout)),
        ("syndication", lambda: _fetch_from_syndication(tweet_id, timeout)),
        ("yt-dlp", lambda: _fetch_from_ytdlp(raw_url, username, tweet_id)),
    ):
        try:
            items = fetcher()
            if items:
                return items
            # Fetcher succeeded and returned valid empty result -> tweet exists, no GIF/video
            tweet_exists_without_media = True
            if label == "fxtwitter":
                break
        except TwitterDownloaderError as exc:
            msg = str(exc)
            errors.append(f"{label}: {msg}")
            if "not found" in msg.lower() or "private" in msg.lower() or "deleted" in msg.lower():
                not_found_count += 1
                if not_found_count >= 2:
                    raise
        except Exception as exc:
            errors.append(f"{label}: {exc}")

    if tweet_exists_without_media:
        raise TwitterDownloaderError(
            "No GIF or video was found in this tweet. It may only contain text or static images."
        )

    if not_found_count >= 1 and len(errors) >= 3:
        raise TwitterDownloaderError("Tweet not found, deleted, or from a private account.")

    if not errors:
        raise TwitterDownloaderError("No GIF or video was found in this tweet.")

    # If all fetchers ran cleanly without returning media, tell the user clearly.
    if all(
        "timeout" not in e.lower() and "connection" not in e.lower() and "403" not in e.lower()
        for e in errors
    ):
        raise TwitterDownloaderError(
            "No GIF or video was found in this tweet. It may only contain text or static images."
        )

    raise TwitterDownloaderError(
        "Could not reach Twitter/X right now. Check your internet connection and try again."
    )


def _fetch_instagram_from_ytdlp(
    canonical_url: str,
    username: str | None,
    shortcode: str,
) -> list[MediaItem]:
    import yt_dlp  # imported lazily for fast startup

    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": False,
        "noplaylist": False,
        "logger": _SilentYtdlpLogger(),
        "http_headers": {
            "User-Agent": USER_AGENT,
            "Referer": "https://www.instagram.com/",
        },
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(canonical_url, download=False)
    except Exception as exc:
        msg = str(exc).lower()
        if "there is no video in this post" in msg or "no video formats" in msg:
            return []
        raise

    if not info:
        return []

    raw_entries = info.get("entries") if "entries" in info else [info]
    items: list[MediaItem] = []
    default_author = (
        info.get("uploader_id")
        or info.get("channel")
        or info.get("uploader")
        or username
        or "instagram"
    )
    default_text = (info.get("description") or info.get("title") or "").strip()

    for entry in raw_entries:
        if not entry:
            continue
        formats = entry.get("formats") or []
        best_audio_url: str | None = None
        best_audio_br = -1.0
        for f in formats:
            furl = f.get("url")
            if not furl:
                continue
            vcodec = (f.get("vcodec") or "").lower()
            acodec = (f.get("acodec") or "").lower()
            if vcodec == "none" and acodec != "none":
                ext = (f.get("ext") or "").lower()
                br = float(f.get("abr") or f.get("tbr") or 0)
                score = br + (10000.0 if ext in ("m4a", "mp4") else 0.0)
                if score > best_audio_br:
                    best_audio_br = score
                    best_audio_url = furl

        variants: list[VideoVariant] = []
        for f in formats:
            furl = f.get("url")
            if not furl:
                continue
            vcodec = (f.get("vcodec") or "").lower()
            acodec = (f.get("acodec") or "").lower()
            if vcodec == "none":
                continue
            proto = (f.get("protocol") or "").lower()
            is_hls = "m3u8" in proto or ".m3u8" in furl.lower()
            ext = (f.get("ext") or "").lower()
            is_mp4 = ext == "mp4" or ".mp4" in furl.lower()
            if not is_mp4 and not is_hls:
                continue
            needs_audio = (acodec == "none") and not is_hls
            variants.append(
                VideoVariant(
                    url=furl,
                    bitrate=int((f.get("tbr") or 0) * 1000),
                    width=f.get("width"),
                    height=f.get("height"),
                    is_hls=is_hls,
                    audio_url=best_audio_url if needs_audio else None,
                )
            )

        if not variants:
            fallback_url = entry.get("url")
            if fallback_url and (".mp4" in fallback_url.lower() or ".m3u8" in fallback_url.lower()):
                variants.append(
                    VideoVariant(
                        url=fallback_url,
                        width=entry.get("width"),
                        height=entry.get("height"),
                        is_hls=".m3u8" in fallback_url.lower(),
                    )
                )

        if not variants:
            continue

        # Dedupe keeping audio_url intact if present
        seen: set[tuple[str, str | None]] = set()
        deduped: list[VideoVariant] = []
        for v in variants:
            key = (v.url, v.audio_url)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(v)

        author = (
            entry.get("uploader_id")
            or entry.get("channel")
            or entry.get("uploader")
            or default_author
        )
        author = str(author).lstrip("@") or "instagram"
        text = (entry.get("description") or entry.get("title") or default_text).strip()
        if text.startswith("Video by "):
            text = ""

        item = MediaItem(
            url=deduped[0].url,
            media_type="video",
            tweet_id=shortcode,
            author=author,
            tweet_text=text,
            thumbnail_url=entry.get("thumbnail"),
            width=entry.get("width"),
            height=entry.get("height"),
            duration_sec=entry.get("duration"),
            variants=deduped,
            platform="instagram",
        )
        best = item.select_variant(None)
        item.url = best.url
        item.width = item.width or best.width
        item.height = item.height or best.height
        items.append(item)

    return _finalize_items(items)


def _fetch_instagram_from_embed(shortcode: str, timeout: int = 15) -> list[MediaItem]:
    """Fallback extractor using Instagram's public embed page."""
    embed_url = f"https://www.instagram.com/p/{shortcode}/embed/captioned/"
    resp = requests.get(
        embed_url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
        },
        timeout=timeout,
    )
    if resp.status_code == 404:
        raise TwitterDownloaderError("Instagram post not found, deleted, or private.")
    resp.raise_for_status()
    html = resp.text

    def _unescape_json_str(val: str) -> str:
        return (
            val.replace("\\/", "/")
            .replace("\\u0026", "&")
            .replace("\\u0025", "%")
            .replace("\\u003d", "=")
            .replace("\\u003D", "=")
        )

    matches = re.findall(r'"video_url"\s*:\s*"([^"]+)"', html)
    if not matches:
        # Also look for direct escaped scontent MP4 URLs inside embed JSON
        matches = re.findall(r'https?:\\?/\\?/[^"\'\\s]+?\.mp4[^"\'\\s]*', html)

    urls: list[str] = []
    for raw in matches:
        cleaned = _unescape_json_str(raw)
        if cleaned.startswith("http") and cleaned not in urls:
            urls.append(cleaned)

    if not urls:
        return []

    user_match = re.search(r'"username"\s*:\s*"([A-Za-z0-9._]+)"', html)
    author = user_match.group(1) if user_match else "instagram"

    items = [
        MediaItem(
            url=u,
            media_type="video",
            tweet_id=shortcode,
            author=author,
            tweet_text="",
            variants=[VideoVariant(url=u, is_hls=".m3u8" in u.lower())],
            platform="instagram",
        )
        for u in urls
    ]
    return _finalize_items(items)


def fetch_instagram_media(raw_url: str, timeout: int = 15) -> list[MediaItem]:
    """Extract downloadable video items from an Instagram Reel/Post/TV URL."""
    username, shortcode, canonical = parse_instagram_url(raw_url)
    errors: list[str] = []
    no_video_confirmed = False

    try:
        items = _fetch_instagram_from_ytdlp(canonical, username, shortcode)
        if items:
            return items
        no_video_confirmed = True
    except Exception as exc:
        errors.append(f"yt-dlp: {exc}")

    try:
        items = _fetch_instagram_from_embed(shortcode, timeout=timeout)
        if items:
            return items
        if not errors:
            no_video_confirmed = True
    except TwitterDownloaderError:
        raise
    except Exception as exc:
        errors.append(f"embed: {exc}")

    if no_video_confirmed and not errors:
        raise TwitterDownloaderError(
            "No video was found in this Instagram post. It may only contain photos."
        )

    joined = " | ".join(errors).lower()
    if "login" in joined or "cookies" in joined or "empty media response" in joined or "private" in joined:
        raise TwitterDownloaderError(
            "Instagram requires login for this post (it may be private, age-restricted, or rate-limited)."
        )
    if "not found" in joined or "404" in joined or "deleted" in joined:
        raise TwitterDownloaderError("Instagram post not found, deleted, or private.")
    if "timeout" in joined or "connection" in joined:
        raise TwitterDownloaderError(
            "Could not reach Instagram right now. Check your internet connection and try again."
        )

    raise TwitterDownloaderError(
        "Could not extract video from this Instagram link. "
        "It may be private, photo-only, or temporarily blocked by Instagram."
    )


def fetch_media(raw_url: str, timeout: int = 15) -> list[MediaItem]:
    """Unified extractor supporting both X / Twitter and Instagram links."""
    platform = detect_platform(raw_url)
    if platform == "instagram":
        return fetch_instagram_media(raw_url, timeout=timeout)
    return fetch_tweet_media(raw_url, timeout=timeout)


def sanitize_filename(name: str) -> str:
    cleaned = INVALID_FILENAME_CHARS.sub("_", name).strip(" .")
    return cleaned or "twitter_gif"


def build_filename_stem(item: MediaItem) -> str:
    author = sanitize_filename(item.author)
    tid = sanitize_filename(item.tweet_id)
    stem = f"ig_{author}_{tid}" if item.platform == "instagram" else f"{author}_{tid}"
    if item.total > 1:
        stem = f"{stem}_{item.index}"
    return stem


def make_unique_path(folder: Path, stem: str, ext: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    ext = ext if ext.startswith(".") else f".{ext}"
    candidate = folder / f"{stem}{ext}"
    counter = 2
    while candidate.exists():
        candidate = folder / f"{stem}_{counter}{ext}"
        counter += 1
    return candidate


def download_mp4(
    media_url: str,
    dest_path: Path,
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
    timeout: int = 30,
    extra_headers: dict[str, str] | None = None,
) -> Path:
    """Stream-download an MP4 file to dest_path with progress reporting and cancellation."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": USER_AGENT}
    if extra_headers:
        headers.update(extra_headers)
    try:
        with requests.get(
            media_url,
            headers=headers,
            stream=True,
            timeout=timeout,
        ) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("Content-Length") or 0)
            downloaded = 0
            with open(dest_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=65536):
                    if cancel_event and cancel_event.is_set():
                        raise DownloadCancelledError("Download cancelled.")
                    if not chunk:
                        continue
                    f.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb:
                        if total > 0:
                            pct = min(1.0, downloaded / total)
                            progress_cb(
                                f"Downloading... {int(pct * 100)}% ({downloaded / (1024 * 1024):.1f} / {total / (1024 * 1024):.1f} MB)",
                                pct,
                            )
                        else:
                            progress_cb(
                                f"Downloading... {downloaded / (1024 * 1024):.1f} MB",
                                None,
                            )
    except DownloadCancelledError:
        dest_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        dest_path.unlink(missing_ok=True)
        raise TwitterDownloaderError(f"Failed to download media: {exc}") from exc

    if not dest_path.exists() or dest_path.stat().st_size == 0:
        dest_path.unlink(missing_ok=True)
        raise TwitterDownloaderError("Downloaded file was empty.")
    return dest_path


def download_hls_to_mp4(
    m3u8_url: str,
    dest_path: Path,
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Download an HLS (.m3u8) stream and remux to MP4 via bundled FFmpeg."""
    ffmpeg = get_ffmpeg_exe()
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if progress_cb:
        progress_cb("Downloading video stream...", None)

    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        m3u8_url,
        "-c",
        "copy",
        "-bsf:a",
        "aac_adtstoasc",
        str(dest_path),
    ]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=creationflags,
    )
    try:
        while proc.poll() is None:
            if cancel_event and cancel_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                dest_path.unlink(missing_ok=True)
                raise DownloadCancelledError("Download cancelled.")
            threading.Event().wait(0.1)
        _, stderr_bytes = proc.communicate()
        if proc.returncode != 0:
            err_msg = (stderr_bytes or b"").decode("utf-8", errors="replace").strip()
            dest_path.unlink(missing_ok=True)
            raise TwitterDownloaderError(f"Video stream download failed: {err_msg or 'unknown FFmpeg error'}")
    except (DownloadCancelledError, TwitterDownloaderError):
        raise
    except Exception as exc:
        if proc.poll() is None:
            proc.kill()
        dest_path.unlink(missing_ok=True)
        raise TwitterDownloaderError(f"Video stream download failed: {exc}") from exc

    if not dest_path.exists() or dest_path.stat().st_size == 0:
        dest_path.unlink(missing_ok=True)
        raise TwitterDownloaderError("Downloaded video file was empty.")
    return dest_path


def mux_video_and_audio_mp4(
    video_path: Path,
    audio_path: Path,
    dest_path: Path,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Losslessly mux separate video and audio files into a single MP4 with FFmpeg."""
    ffmpeg = get_ffmpeg_exe()
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        "-i",
        str(audio_path),
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        str(dest_path),
    ]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=creationflags,
    )
    try:
        while proc.poll() is None:
            if cancel_event and cancel_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                dest_path.unlink(missing_ok=True)
                raise DownloadCancelledError("Download cancelled.")
            threading.Event().wait(0.1)
        _, stderr_bytes = proc.communicate()
        if proc.returncode != 0:
            err_msg = (stderr_bytes or b"").decode("utf-8", errors="replace").strip()
            dest_path.unlink(missing_ok=True)
            raise TwitterDownloaderError(f"Audio/video merge failed: {err_msg or 'unknown FFmpeg error'}")
    except (DownloadCancelledError, TwitterDownloaderError):
        raise
    except Exception as exc:
        if proc.poll() is None:
            proc.kill()
        dest_path.unlink(missing_ok=True)
        raise TwitterDownloaderError(f"Audio/video merge failed: {exc}") from exc

    if not dest_path.exists() or dest_path.stat().st_size == 0:
        dest_path.unlink(missing_ok=True)
        raise TwitterDownloaderError("Merged video file was empty.")
    return dest_path


def download_media_mp4(
    media_url: str,
    dest_path: Path,
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
    timeout: int = 30,
    extra_headers: dict[str, str] | None = None,
) -> Path:
    """Download either a direct MP4 URL or an HLS (.m3u8) stream into dest_path."""
    if ".m3u8" in media_url.lower():
        return download_hls_to_mp4(media_url, dest_path, progress_cb=progress_cb, cancel_event=cancel_event)
    return download_mp4(
        media_url,
        dest_path,
        progress_cb=progress_cb,
        cancel_event=cancel_event,
        timeout=timeout,
        extra_headers=extra_headers,
    )


def download_variant_mp4(
    variant: VideoVariant,
    dest_path: Path,
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
    timeout: int = 30,
    extra_headers: dict[str, str] | None = None,
) -> Path:
    """Download a VideoVariant, automatically merging separate video+audio streams if needed."""
    if not variant.audio_url or variant.is_hls:
        return download_media_mp4(
            variant.url,
            dest_path,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
            timeout=timeout,
            extra_headers=extra_headers,
        )

    tmp_video = dest_path.with_suffix(".vid.tmp.mp4")
    tmp_audio = dest_path.with_suffix(".aud.tmp.m4a")
    try:
        def _vid_prog(msg: str, frac: float | None) -> None:
            if progress_cb:
                scaled = (frac * 0.78) if frac is not None else None
                progress_cb(msg.replace("Downloading...", "Downloading video..."), scaled)

        def _aud_prog(msg: str, frac: float | None) -> None:
            if progress_cb:
                scaled = (0.78 + frac * 0.17) if frac is not None else None
                progress_cb(msg.replace("Downloading...", "Downloading audio..."), scaled)

        download_mp4(
            variant.url, tmp_video, progress_cb=_vid_prog, cancel_event=cancel_event,
            timeout=timeout, extra_headers=extra_headers,
        )
        download_mp4(
            variant.audio_url, tmp_audio, progress_cb=_aud_prog, cancel_event=cancel_event,
            timeout=timeout, extra_headers=extra_headers,
        )
        if progress_cb:
            progress_cb("Merging video and audio...", None)
        return mux_video_and_audio_mp4(tmp_video, tmp_audio, dest_path, cancel_event=cancel_event)
    finally:
        tmp_video.unlink(missing_ok=True)
        tmp_audio.unlink(missing_ok=True)


def get_ffmpeg_exe() -> str:
    """Locate ffmpeg executable (system PATH first, then bundled imageio-ffmpeg)."""
    sys_ffmpeg = shutil.which("ffmpeg")
    if sys_ffmpeg:
        return sys_ffmpeg
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise TwitterDownloaderError(
            "FFmpeg is required for GIF conversion, but was not found. "
            "Switch format to MP4 or reinstall imageio-ffmpeg."
        ) from exc


def convert_mp4_to_gif(
    mp4_path: Path,
    gif_path: Path,
    max_width: int | None = None,
    fps: int = 15,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Convert an MP4 video to a crisp, looping animated GIF using FFmpeg palettegen/paletteuse."""
    ffmpeg = get_ffmpeg_exe()
    gif_path.parent.mkdir(parents=True, exist_ok=True)

    filters = [f"fps={fps}"]
    if max_width and max_width > 0:
        filters.append(f"scale='min(iw,{max_width})':-2:flags=lanczos")
    else:
        filters.append("scale=trunc(iw/2)*2:trunc(ih/2)*2:flags=lanczos")

    base_chain = ",".join(filters)
    filter_complex = (
        f"[0:v]{base_chain},split[s0][s1];"
        f"[s0]palettegen=stats_mode=diff[p];"
        f"[s1][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle"
    )

    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(mp4_path),
        "-lavfi",
        filter_complex,
        "-loop",
        "0",
        str(gif_path),
    ]

    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.CREATE_NO_WINDOW

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=creationflags,
    )

    try:
        while proc.poll() is None:
            if cancel_event and cancel_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                gif_path.unlink(missing_ok=True)
                raise DownloadCancelledError("Conversion cancelled.")
            threading.Event().wait(0.1)

        _, stderr_bytes = proc.communicate()
        if proc.returncode != 0:
            err_msg = (stderr_bytes or b"").decode("utf-8", errors="replace").strip()
            gif_path.unlink(missing_ok=True)
            raise TwitterDownloaderError(f"GIF conversion failed: {err_msg or 'unknown FFmpeg error'}")
    except DownloadCancelledError:
        raise
    except TwitterDownloaderError:
        raise
    except Exception as exc:
        if proc.poll() is None:
            proc.kill()
        gif_path.unlink(missing_ok=True)
        raise TwitterDownloaderError(f"GIF conversion failed: {exc}") from exc

    if not gif_path.exists() or gif_path.stat().st_size == 0:
        gif_path.unlink(missing_ok=True)
        raise TwitterDownloaderError("Converted GIF file was empty.")
    return gif_path


def extract_mp4_frame_png(mp4_path: Path, png_path: Path) -> bool:
    """Extract the first frame of an MP4 for GUI preview."""
    try:
        ffmpeg = get_ffmpeg_exe()
        cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(mp4_path),
            "-frames:v",
            "1",
            str(png_path),
        ]
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        res = subprocess.run(cmd, capture_output=True, creationflags=creationflags, timeout=15)
        return res.returncode == 0 and png_path.exists() and png_path.stat().st_size > 0
    except Exception:
        return False


QUALITY_PRESETS: dict[str, tuple[int | None, int]] = {
    "Original (15 fps)": (None, 15),
    "High (24 fps)": (None, 24),
    "Medium (480px)": (480, 15),
    "Compact (320px)": (320, 12),
}

VIDEO_QUALITY_PRESETS: dict[str, int | None] = {
    "Best": None,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
    "360p": 360,
}
