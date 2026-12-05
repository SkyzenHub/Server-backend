import os
import re
from flask import Flask, request, jsonify
from flask_cors import CORS
import yt_dlp

app = Flask(__name__)
# Izinkan akses dari APK (WebView file:// / http://localhost) maupun web hosting mana pun
CORS(app, resources={r"/*": {"origins": "*"}})


def detect_platform(url: str):
    u = url.lower()
    if "tiktok.com" in u:
        return "tiktok"
    if "youtube.com" in u or "youtu.be" in u:
        return "youtube"
    if "instagram.com" in u or "instagr.am" in u:
        return "instagram"
    return None


@app.route("/", methods=["GET"])
def health_check():
    return jsonify({
        "status": "online",
        "service": "SkyZenHub Backend API",
        "supported": ["tiktok", "youtube", "instagram"]
    })


@app.route("/api/extract", methods=["POST", "OPTIONS"])
def extract_media():
    if request.method == "OPTIONS":
        return ("", 204)

    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    platform = (data.get("platform") or detect_platform(url) or "").strip().lower()

    if not url or not platform:
        return jsonify({"error": "Tautan atau platform tidak valid."}), 400

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "geo_bypass": True,
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            )
        }
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info:
                return jsonify({"error": "Gagal membaca informasi video."}), 502

            # Jika berupa playlist/carousel, ambil entri pertama
            if "entries" in info and info["entries"]:
                entries = [e for e in info["entries"] if e]
                if entries:
                    info = entries[0]

            title = info.get("title") or f"Video {platform.upper()}"
            uploader = info.get("uploader") or info.get("channel") or platform.capitalize()
            thumbnail = info.get("thumbnail") or ""
            formats = info.get("formats") or []

            # Kumpulkan format video+audio gabungan (progressive mp4) & audio saja
            prog_videos = []
            audio_only = []

            for f in formats:
                f_url = f.get("url")
                if not f_url:
                    continue
                vcodec = f.get("vcodec") or "none"
                acodec = f.get("acodec") or "none"
                ext = f.get("ext") or ""
                height = f.get("height") or 0

                if vcodec != "none" and acodec != "none":
                    prog_videos.append({
                        "url": f_url,
                        "height": height,
                        "ext": ext,
                        "tbr": f.get("tbr") or 0
                    })
                elif vcodec == "none" and acodec != "none":
                    audio_only.append({
                        "url": f_url,
                        "abr": f.get("abr") or f.get("tbr") or 0,
                        "ext": ext
                    })

            # Fallback jika format progressive kosong (misal video tertentu hanya punya direct url)
            direct_url = info.get("url") or ""
            if not prog_videos and direct_url:
                prog_videos.append({"url": direct_url, "height": 720, "ext": "mp4", "tbr": 0})

            def pick_by_height(target_h: int):
                if not prog_videos:
                    return direct_url
                # Prioritaskan mp4 jika tersedia
                mp4_list = [v for v in prog_videos if v["ext"] == "mp4"] or prog_videos
                best = sorted(
                    mp4_list,
                    key=lambda x: (abs((x["height"] or 720) - target_h), -(x["tbr"] or 0))
                )[0]
                return best["url"]

            url_1080 = pick_by_height(1080)
            url_720 = pick_by_height(720)
            url_360 = pick_by_height(360)

            audio_sorted = sorted(audio_only, key=lambda x: -(x["abr"] or 0))
            url_mp3 = audio_sorted[0]["url"] if audio_sorted else (url_360 or url_720)

            safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(info.get("id") or "media"))[:24]
            base_name = f"SkyZenHub_{platform.upper()}_{safe_id}"

            if platform == "tiktok":
                streams = {
                    "tt-no-wm": {"downloadUrl": url_1080, "previewUrl": url_720, "filename": f"{base_name}_HD.mp4"},
                    "tt-sd": {"downloadUrl": url_720, "previewUrl": url_720, "filename": f"{base_name}_SD.mp4"},
                    "tt-mp3": {"downloadUrl": url_mp3, "previewUrl": "", "filename": f"{base_name}.mp3"}
                }
            elif platform == "youtube":
                streams = {
                    "yt-1080": {"downloadUrl": url_1080, "previewUrl": url_720, "filename": f"{base_name}_1080p.mp4"},
                    "yt-720": {"downloadUrl": url_720, "previewUrl": url_720, "filename": f"{base_name}_720p.mp4"},
                    "yt-360": {"downloadUrl": url_360, "previewUrl": url_360, "filename": f"{base_name}_360p.mp4"},
                    "yt-mp3": {"downloadUrl": url_mp3, "previewUrl": "", "filename": f"{base_name}.mp3"}
                }
            else:
                streams = {
                    "ig-hd": {"downloadUrl": url_1080, "previewUrl": url_720, "filename": f"{base_name}_HD.mp4"},
                    "ig-sd": {"downloadUrl": url_720, "previewUrl": url_720, "filename": f"{base_name}_SD.mp4"},
                    "ig-mp3": {"downloadUrl": url_mp3, "previewUrl": "", "filename": f"{base_name}.mp3"}
                }

            return jsonify({
                "title": title,
                "author": uploader,
                "thumbnail": thumbnail,
                "downloadUrl": url_1080 or url_720,
                "previewUrl": url_720 or url_1080,
                "filename": f"{base_name}.mp4",
                "streams": streams
            })

    except Exception as e:
        return jsonify({
            "error": f"Gagal menarik video {platform.upper()}: {str(e)}"
        }), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
