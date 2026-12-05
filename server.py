import os
import re
import json
import time
import urllib.request
import urllib.parse
from flask import Flask, request, jsonify
from flask_cors import CORS
import yt_dlp

app = Flask(__name__)
CORS(app, resources={r"/*": {"origins": "*"}})


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/*?:"<>|]+', '', name or '')
    cleaned = re.sub(r'\s+', '_', cleaned).strip('_')
    return (cleaned[:60] or 'SkyZenHub_Video')


def detect_platform(url: str) -> str:
    lower = (url or '').lower()
    if 'tiktok.com' in lower:
        return 'tiktok'
    if 'youtube.com' in lower or 'youtu.be' in lower:
        return 'youtube'
    if 'instagram.com' in lower or 'instagr.am' in lower:
        return 'instagram'
    if 'capcut.com' in lower:
        return 'capcut'
    return 'unknown'


def pick_best_mp4(formats, max_height=None):
    candidates = []
    for f in formats or []:
        url = f.get('url')
        if not url:
            continue
        ext = f.get('ext')
        vcodec = f.get('vcodec')
        acodec = f.get('acodec')
        height = f.get('height') or 0
        if ext == 'mp4' and vcodec and vcodec != 'none' and acodec and acodec != 'none':
            if max_height is None or height <= max_height:
                candidates.append((height, f.get('tbr') or 0, url))
    if candidates:
        candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return candidates[0][2]

    for f in reversed(formats or []):
        url = f.get('url')
        if url and f.get('ext') == 'mp4' and f.get('vcodec') not in (None, 'none'):
            height = f.get('height') or 0
            if max_height is None or height <= max_height:
                return url
    return None


def pick_best_audio(formats):
    audio_candidates = []
    for f in formats or []:
        url = f.get('url')
        if not url:
            continue
        vcodec = f.get('vcodec')
        acodec = f.get('acodec')
        if (not vcodec or vcodec == 'none') and acodec and acodec != 'none':
            audio_candidates.append((f.get('abr') or f.get('tbr') or 0, url))
    if audio_candidates:
        audio_candidates.sort(key=lambda x: x[0], reverse=True)
        return audio_candidates[0][1]
    return None


def extract_tiktok_tikwm(url: str):
    api_url = f"https://www.tikwm.com/api/?url={urllib.parse.quote(url, safe='')}&hd=1"
    req = urllib.request.Request(
        api_url,
        headers={'User-Agent': 'Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/124.0 Mobile Safari/537.36'}
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read().decode('utf-8', errors='ignore')
        data = json.loads(raw)
        if data.get('code') == 0 and data.get('data'):
            d = data['data']
            hd = d.get('hdplay') or d.get('play') or ''
            sd = d.get('play') or d.get('hdplay') or ''
            mp3 = d.get('music') or sd
            title = d.get('title') or 'Video TikTok'
            author_obj = d.get('author') or {}
            author = f"@{author_obj['unique_id']}" if author_obj.get('unique_id') else '@tiktok_creator'
            thumb = d.get('cover') or d.get('origin_cover') or ''
            safe = sanitize_filename(title)
            if hd or sd:
                return {
                    'title': title,
                    'author': author,
                    'thumbnail': thumb,
                    'downloadUrl': hd,
                    'previewUrl': sd,
                    'filename': f'{safe}_HD.mp4',
                    'streams': {
                        'tt-no-wm': {'downloadUrl': hd, 'previewUrl': sd, 'filename': f'{safe}_HD.mp4'},
                        'tt-sd': {'downloadUrl': sd, 'previewUrl': sd, 'filename': f'{safe}_SD.mp4'},
                        'tt-mp3': {'downloadUrl': mp3, 'previewUrl': '', 'filename': f'{safe}.mp3'},
                    }
                }
    return None


@app.route('/', methods=['GET', 'HEAD'])
def index():
    return jsonify({
        'status': 'online',
        'service': 'SkyZenHub Backend API',
        'version': '11.0-STABLE',
        'port': os.environ.get('PORT', '8080'),
        'endpoints': ['/health', '/api/extract']
    }), 200


@app.route('/health', methods=['GET', 'HEAD'])
def health():
    return jsonify({'status': 'ok', 'timestamp': int(time.time())}), 200


@app.route('/api/extract', methods=['POST', 'OPTIONS'])
def extract_video():
    if request.method == 'OPTIONS':
        return ('', 204)

    payload = request.get_json(silent=True) or {}
    url = (payload.get('url') or '').strip()
    if not url:
        return jsonify({'error': 'URL video tidak boleh kosong.'}), 400

    platform = payload.get('platform') or detect_platform(url)

    # Jalur cepat khusus TikTok agar super stabil tanpa terblokir IP datacenter
    if platform == 'tiktok':
        try:
            tikwm_result = extract_tiktok_tikwm(url)
            if tikwm_result:
                return jsonify(tikwm_result), 200
        except Exception:
            pass

    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'noplaylist': True,
        'skip_download': True,
        'extract_flat': False,
        'socket_timeout': 20,
        'retries': 2,
        'extractor_args': {
            'youtube': {
                'player_client': ['android', 'ios', 'web']
            }
        },
        'http_headers': {
            'User-Agent': (
                'Mozilla/5.0 (Linux; Android 13; Pixel 7) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/124.0.0.0 Mobile Safari/537.36'
            )
        }
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if 'entries' in info and info['entries']:
                info = info['entries'][0]

        title = info.get('title') or f'Video {platform.upper()}'
        uploader = info.get('uploader') or info.get('channel') or platform.upper()
        thumbnail = info.get('thumbnail') or ''
        formats = info.get('formats') or []
        direct_url = info.get('url')

        url_1080 = pick_best_mp4(formats, 1080) or direct_url
        url_720 = pick_best_mp4(formats, 720) or url_1080
        url_360 = pick_best_mp4(formats, 360) or url_720
        url_audio = pick_best_audio(formats) or url_720

        if not url_1080:
            return jsonify({'error': 'Stream video tidak ditemukan untuk tautan ini.'}), 422

        safe_title = sanitize_filename(title)

        if platform == 'tiktok':
            streams = {
                'tt-no-wm': {'downloadUrl': url_1080, 'previewUrl': url_720, 'filename': f'{safe_title}_HD.mp4'},
                'tt-sd': {'downloadUrl': url_720, 'previewUrl': url_720, 'filename': f'{safe_title}_SD.mp4'},
                'tt-mp3': {'downloadUrl': url_audio, 'previewUrl': '', 'filename': f'{safe_title}.mp3'},
            }
        elif platform == 'youtube':
            streams = {
                'yt-1080': {'downloadUrl': url_1080, 'previewUrl': url_720, 'filename': f'{safe_title}_1080p.mp4'},
                'yt-720': {'downloadUrl': url_720, 'previewUrl': url_720, 'filename': f'{safe_title}_720p.mp4'},
                'yt-360': {'downloadUrl': url_360, 'previewUrl': url_360, 'filename': f'{safe_title}_360p.mp4'},
                'yt-mp3': {'downloadUrl': url_audio, 'previewUrl': '', 'filename': f'{safe_title}.mp3'},
            }
        else:
            streams = {
                'ig-hd': {'downloadUrl': url_1080, 'previewUrl': url_720, 'filename': f'{safe_title}_IG_HD.mp4'},
                'ig-sd': {'downloadUrl': url_720, 'previewUrl': url_720, 'filename': f'{safe_title}_IG_SD.mp4'},
                'ig-mp3': {'downloadUrl': url_audio, 'previewUrl': '', 'filename': f'{safe_title}_IG.mp3'},
            }

        return jsonify({
            'title': title,
            'author': uploader,
            'thumbnail': thumbnail,
            'downloadUrl': url_1080,
            'previewUrl': url_720,
            'filename': f'{safe_title}.mp4',
            'streams': streams
        }), 200

    except Exception as exc:
        return jsonify({'error': f'Gagal mengekstrak video: {str(exc)}'}), 500


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 8080))
    app.run(host='0.0.0.0', port=port, threaded=True, debug=False)
