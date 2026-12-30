import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api.proxies import GenericProxyConfig, WebshareProxyConfig
from youtube_transcript_api._errors import (
    CouldNotRetrieveTranscript,
    NoTranscriptFound,
    TranscriptsDisabled,
    VideoUnavailable,
)

app = FastAPI(title="YouTube Transcript Extractor")

STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

VIDEO_ID_PATTERNS = [
    re.compile(r"(?:v=|\/v\/|\/embed\/|\/shorts\/|youtu\.be\/)([A-Za-z0-9_-]{11})"),
    re.compile(r"^([A-Za-z0-9_-]{11})$"),
]


def extract_video_id(url_or_id: str) -> Optional[str]:
    text = url_or_id.strip()
    for pattern in VIDEO_ID_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1)
    return None


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/status")
def status():
    supadata_key = (os.getenv("SUPADATA_API_KEY") or "").strip()
    webshare_user = (os.getenv("WEBSHARE_USERNAME") or "").strip()
    webshare_pass = (os.getenv("WEBSHARE_PASSWORD") or "").strip()
    proxy_url = (os.getenv("PROXY_URL") or "").strip()

    if supadata_key:
        mode = "supadata"
    elif webshare_user and webshare_pass:
        mode = "webshare"
    elif proxy_url:
        mode = "proxy"
    else:
        mode = "direct"

    return {
        "mode": mode,
        "supadata_configured": bool(supadata_key),
        "webshare_configured": bool(webshare_user and webshare_pass),
        "proxy_configured": bool(proxy_url),
    }


def fetch_via_supadata(video_id: str, api_key: str, lang: Optional[str] = None) -> dict:
    yt_url = f"https://www.youtube.com/watch?v={video_id}"
    params = {"url": yt_url, "mode": "native"}
    if lang:
        params["lang"] = lang

    endpoint = f"https://api.supadata.ai/v1/transcript?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(
        endpoint,
        headers={
            "x-api-key": api_key,
            "Accept": "application/json",
            "User-Agent": "yt-transcript-extractor/1.0",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(body)
            err_msg = err_json.get("message") or err_json.get("error") or body
        except Exception:
            err_msg = body or exc.reason
        if exc.code == 401 or exc.code == 403:
            raise HTTPException(
                status_code=500,
                detail=f"SUPADATA_API_KEY tidak valid atau ditolak ({exc.code}): {err_msg}",
            )
        if exc.code == 404:
            raise HTTPException(
                status_code=404,
                detail="Transcript tidak ditemukan untuk video ini (subtitle mungkin dinonaktifkan).",
            )
        if exc.code == 429:
            raise HTTPException(
                status_code=429,
                detail="Batas kuota Supadata tercapai atau terlalu banyak permintaan. Coba lagi nanti.",
            )
        raise HTTPException(
            status_code=502,
            detail=f"Gagal mengambil transcript dari Supadata ({exc.code}): {err_msg}",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Gagal terhubung ke Supadata API: {exc}",
        )

    raw_content = data.get("content")
    segments = []
    if isinstance(raw_content, list):
        for item in raw_content:
            text = str(item.get("text", "")).replace("\n", " ").strip()
            if not text:
                continue
            offset_ms = item.get("offset", 0) or 0
            duration_ms = item.get("duration", 0) or 0
            segments.append(
                {
                    "text": text,
                    "start": round(float(offset_ms) / 1000.0, 2),
                    "duration": round(float(duration_ms) / 1000.0, 2),
                }
            )
        full_text = " ".join(s["text"] for s in segments)
    elif isinstance(raw_content, str):
        full_text = " ".join(raw_content.split())
        if full_text:
            segments.append({"text": full_text, "start": 0.0, "duration": 0.0})
    else:
        raise HTTPException(
            status_code=404,
            detail="Transcript kosong atau tidak tersedia untuk video ini.",
        )

    lang_code = data.get("lang") or lang or "auto"
    avail_codes = data.get("availableLangs") or [lang_code]
    available_languages = [
        {"code": code, "name": code.upper(), "is_generated": False}
        for code in avail_codes
    ]

    return {
        "video_id": video_id,
        "language_code": lang_code,
        "language_name": lang_code.upper(),
        "is_generated": False,
        "available_languages": available_languages,
        "segments": segments,
        "full_text": full_text,
        "word_count": len(full_text.split()),
        "char_count": len(full_text),
    }


def build_youtube_api() -> YouTubeTranscriptApi:
    webshare_user = (os.getenv("WEBSHARE_USERNAME") or "").strip()
    webshare_pass = (os.getenv("WEBSHARE_PASSWORD") or "").strip()
    if webshare_user and webshare_pass:
        return YouTubeTranscriptApi(
            proxy_config=WebshareProxyConfig(
                proxy_username=webshare_user,
                proxy_password=webshare_pass,
            )
        )

    proxy_url = (os.getenv("PROXY_URL") or "").strip()
    if proxy_url:
        return YouTubeTranscriptApi(
            proxy_config=GenericProxyConfig(
                http_url=proxy_url,
                https_url=proxy_url,
            )
        )

    return YouTubeTranscriptApi()


@app.get("/api/transcript")
def get_transcript(
    url: str = Query(..., description="Link YouTube atau Video ID"),
    lang: Optional[str] = Query(None, description="Kode bahasa (opsional, misal: id, en)"),
):
    video_id = extract_video_id(url)
    if not video_id:
        raise HTTPException(
            status_code=400,
            detail="Link YouTube tidak valid. Masukkan URL seperti https://www.youtube.com/watch?v=... atau https://youtu.be/...",
        )

    supadata_key = (os.getenv("SUPADATA_API_KEY") or "").strip()
    if supadata_key:
        return fetch_via_supadata(video_id, supadata_key, lang)

    api = build_youtube_api()
    try:
        transcript_list = api.list(video_id)
    except TranscriptsDisabled:
        raise HTTPException(
            status_code=404,
            detail="Transcript/subtitle dinonaktifkan untuk video ini.",
        )
    except VideoUnavailable:
        raise HTTPException(
            status_code=404,
            detail="Video tidak tersedia atau bersifat privat.",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Gagal mengambil daftar transcript: {exc}",
        )

    available_languages = []
    seen = set()
    for t in transcript_list:
        if t.language_code not in seen:
            seen.add(t.language_code)
            available_languages.append(
                {
                    "code": t.language_code,
                    "name": t.language,
                    "is_generated": t.is_generated,
                }
            )

    selected = None
    if lang:
        try:
            selected = transcript_list.find_transcript([lang])
        except NoTranscriptFound:
            pass

    if selected is None:
        # Prioritaskan Bahasa Indonesia, lalu Inggris, lalu apa saja yang tersedia
        for candidate in (["id"], ["en"], None):
            try:
                if candidate is None:
                    selected = next(iter(transcript_list))
                else:
                    selected = transcript_list.find_transcript(candidate)
                break
            except (NoTranscriptFound, StopIteration):
                continue

    if selected is None:
        raise HTTPException(
            status_code=404,
            detail="Tidak ada transcript yang ditemukan untuk video ini.",
        )

    try:
        fetched = selected.fetch()
    except CouldNotRetrieveTranscript as exc:
        raise HTTPException(
            status_code=404,
            detail=f"Transcript tidak dapat diambil: {exc}",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Terjadi kesalahan saat mengekstrak transcript: {exc}",
        )

    segments = []
    for item in fetched:
        text = item.text.replace("\n", " ").strip()
        if text:
            segments.append(
                {
                    "text": text,
                    "start": round(item.start, 2),
                    "duration": round(item.duration, 2),
                }
            )

    full_text = " ".join(s["text"] for s in segments)

    return {
        "video_id": video_id,
        "language_code": selected.language_code,
        "language_name": selected.language,
        "is_generated": selected.is_generated,
        "available_languages": available_languages,
        "segments": segments,
        "full_text": full_text,
        "word_count": len(full_text.split()),
        "char_count": len(full_text),
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
