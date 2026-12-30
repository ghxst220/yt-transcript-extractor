import os
import re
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


def build_youtube_api() -> YouTubeTranscriptApi:
    webshare_user = os.getenv("WEBSHARE_USERNAME")
    webshare_pass = os.getenv("WEBSHARE_PASSWORD")
    if webshare_user and webshare_pass:
        return YouTubeTranscriptApi(
            proxy_config=WebshareProxyConfig(
                proxy_username=webshare_user,
                proxy_password=webshare_pass,
            )
        )

    proxy_url = os.getenv("PROXY_URL")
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
