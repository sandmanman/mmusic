#!/usr/bin/env python
"""musicdl 本地网页播放器。

一个零额外依赖的本地服务（Python 标准库 http.server + musicdl），提供：
  - 多平台搜索（并发）
  - 在线播放（服务端代理音频流，支持 Range 拖动进度）
  - 下载（后台任务，可指定保存目录）
  - 配置持久化（音源 / 每源结果数 / 下载目录）

启动：python musicdl_web.py [--port 8765] [--no-browser]
"""
from __future__ import annotations

import json
import mimetypes
import os
import re
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / 'musicdl_logs'
LOG_DIR.mkdir(exist_ok=True)
WEB_DIR = BASE_DIR / 'web'
CONFIG_PATH = BASE_DIR / 'musicdl_web.json'

# musicdl 默认写日志到 %LOCALAPPDATA%\zcjin\musicdl\Logs，受限环境不可写，重定向到本地
import platformdirs  # noqa: E402

platformdirs.user_log_dir = lambda *a, **k: str(LOG_DIR)

import requests  # noqa: E402

from musicdl import musicdl  # noqa: E402
from musicdl.modules import MusicClientBuilder, SongInfo  # noqa: E402

DEFAULT_CONFIG = {
    'sources': ['KuwoMusicClient', 'QianqianMusicClient'],
    'size_per_source': 6,
    'source_timeout': 25,
    'download_dir': str(BASE_DIR / 'musicdl_outputs'),
}

LOSSLESS = {'flac', 'wav', 'alac', 'ape', 'wv', 'tta', 'dsf', 'dff'}
AUDIO_TYPES = {
    'mp3': 'audio/mpeg', 'flac': 'audio/flac', 'm4a': 'audio/mp4', 'aac': 'audio/aac',
    'ogg': 'audio/ogg', 'opus': 'audio/ogg', 'wav': 'audio/wav', 'ape': 'audio/x-ape',
}

_lock = threading.Lock()
_songs: dict[str, object] = {}      # id -> SongInfo
_clients: dict[str, object] = {}    # 音源名 -> client 实例（复用会话）
_jobs: dict[str, dict] = {}         # 下载任务
_cache: dict[str, dict] = {}        # 搜索结果缓存：key -> {ts, batches: {source: [summary]}}
CACHE_TTL = 900                     # 15 分钟内同一关键词直接复用结果
SEARCH_DEADLINE = 90                # 单源等待时间的上限（配置项 source_timeout 不得超过它）


# ---------------------------------------------------------------- 配置

def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding='utf-8')))
        except Exception:
            pass
    if not cfg.get('sources'):
        cfg['sources'] = list(DEFAULT_CONFIG['sources'])
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')


def get_client(source: str, size: int, work_dir: str):
    """按 (音源, 结果数, 目录) 缓存客户端，避免每次搜索重建。"""
    key = f'{source}|{size}|{work_dir}'
    with _lock:
        client = _clients.get(key)
    if client is None:
        client = musicdl.MusicClient(
            music_sources=[source],
            init_music_clients_cfg={
                source: {
                    'search_size_per_source': size,
                    'work_dir': work_dir,
                    'disable_print': True,
                }
            },
        )
        with _lock:
            _clients[key] = client
    return client


def short(source: str) -> str:
    return str(source).removesuffix('MusicClient')


# ---------------------------------------------------------------- 推荐歌单

RECOMMEND_TTL = 600
_recommend_cache: dict[str, tuple[float, list]] = {}
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36')


def _recommend_netease(limit: int) -> list[dict]:
    resp = requests.get(
        'https://music.163.com/api/personalized/playlist',
        params={'limit': limit, 'total': 'true', 'n': 1000, 'offset': 0},
        headers={'User-Agent': UA, 'Referer': 'https://music.163.com/'}, timeout=12,
    )
    out = []
    for it in (resp.json().get('result') or []):
        out.append({
            'id': str(it.get('id')), 'name': it.get('name'), 'cover': it.get('picUrl'),
            'creator': '', 'tracks': it.get('trackCount'),
            'plays': int(it.get('playCount') or 0),
            'url': f"https://music.163.com/#/playlist?id={it.get('id')}",
        })
    return out


def _recommend_qq(limit: int) -> list[dict]:
    resp = requests.get(
        'https://c.y.qq.com/splcloud/fcgi-bin/fcg_get_diss_by_tag.fcg',
        params={'categoryId': 10000000, 'sortId': 5, 'sin': 0, 'ein': limit - 1, 'format': 'json'},
        headers={'User-Agent': UA, 'Referer': 'https://y.qq.com/'}, timeout=12,
    )
    items = ((resp.json().get('data') or {}).get('list') or [])
    out = []
    for it in items:
        img = it.get('imgurl') or ''
        if img.startswith('//'):
            img = 'https:' + img
        out.append({
            'id': str(it.get('dissid')), 'name': it.get('dissname'), 'cover': img,
            'creator': (it.get('creator') or {}).get('name', ''), 'tracks': it.get('song_count'),
            'plays': int(it.get('listennum') or 0),
            'url': f"https://y.qq.com/n/ryqq/playlist/{it.get('dissid')}",
        })
    return out


AUDIUS_BASE = 'https://discoveryprovider.audius.co/v1'
AUDIUS_PARAMS = {'app_name': 'musicdl'}


def _recommend_audius(limit: int) -> list[dict]:
    resp = requests.get(f'{AUDIUS_BASE}/playlists/trending',
                        params={**AUDIUS_PARAMS, 'limit': limit}, timeout=15)
    out = []
    for it in (resp.json().get('data') or []):
        art = it.get('artwork') or {}
        out.append({
            'id': str(it.get('id')),
            'name': it.get('playlist_name'),
            'cover': art.get('480x480') or art.get('150x150'),
            'creator': (it.get('user') or {}).get('name', ''),
            'tracks': it.get('track_count'),
            'plays': int(it.get('total_play_count') or 0),
            'url': 'https://audius.co' + (it.get('permalink') or ''),
        })
    return out


def fetch_audius_tracks(pid: str, limit: int = 60) -> tuple[str, list[dict]]:
    """Audius 曲目元数据，且直链是通用的（无需逐首解析）。"""
    detail = requests.get(f'{AUDIUS_BASE}/playlists/{pid}',
                          params=AUDIUS_PARAMS, timeout=15).json()
    detail = detail.get('data') if isinstance(detail, dict) else detail
    if isinstance(detail, list):
        detail = detail[0] if detail else {}
    title = (detail or {}).get('playlist_name') or ''
    resp = requests.get(f'{AUDIUS_BASE}/playlists/{pid}/tracks',
                        params={**AUDIUS_PARAMS, 'limit': limit}, timeout=20)
    tracks = []
    for t in (resp.json().get('data') or []):
        tracks.append({
            'id': t.get('id'),
            'name': t.get('title'),
            'singers': (t.get('user') or {}).get('name', ''),
            'album': None,
            'ms': int((t.get('duration') or 0) * 1000),
            'stream': f"{AUDIUS_BASE}/tracks/{t.get('id')}/stream",
        })
    return title, tracks


BILI_HEADERS = {'User-Agent': UA, 'Referer': 'https://www.bilibili.com/'}
BILI_LISTS = {'rank': '音乐总榜 · 排行榜', 'new': '音乐区最新投稿'}


def _bili_rank_list() -> list[dict]:
    resp = requests.get('https://api.bilibili.com/x/web-interface/ranking/v2',
                        params={'rid': 3, 'type': 'all'}, headers=BILI_HEADERS, timeout=12)
    return ((resp.json().get('data') or {}).get('list') or [])


def _bili_new_list(size: int = 50) -> list[dict]:
    resp = requests.get('https://api.bilibili.com/x/web-interface/newlist',
                        params={'rid': 3, 'ps': size, 'pn': 1}, headers=BILI_HEADERS, timeout=12)
    return ((resp.json().get('data') or {}).get('archives') or [])


def _recommend_bilibili(limit: int) -> list[dict]:
    out = []
    for pid, label in BILI_LISTS.items():
        try:
            items = _bili_rank_list() if pid == 'rank' else _bili_new_list()
        except Exception:
            continue
        if not items:
            continue
        cover = (items[0].get('pic') or '').replace('http://', 'https://', 1)
        views = sum(int((it.get('stat') or {}).get('view') or 0) for it in items)
        out.append({
            'id': pid,
            'name': label,
            'cover': cover,
            'creator': 'bilibili 音乐区',
            'tracks': len(items),
            'plays': views if pid == 'rank' else 0,   # 最新投稿的播放量太小，不展示
            'url': 'https://www.bilibili.com/v/popular/rank/all?rid=3',
        })
        if len(out) >= limit:
            break
    return out


def fetch_bilibili_tracks(pid: str, limit: int = 80) -> tuple[str, list[dict]]:
    items = _bili_rank_list() if pid == 'rank' else _bili_new_list(min(limit, 50))
    label = BILI_LISTS.get(pid, '音乐区')
    tracks = []
    for it in items[:limit]:
        tracks.append({
            'id': f"{it.get('bvid')}|{it.get('cid')}",   # resolve 时要用 cid
            'name': it.get('title'),
            'singers': (it.get('owner') or {}).get('name', ''),
            'album': it.get('tname') or 'bilibili',
            'ms': int(it.get('duration') or 0) * 1000,
        })
    return f'bilibili {label}', tracks


RECOMMENDERS = {
    'NeteaseMusicClient': _recommend_netease,
    'QQMusicClient': _recommend_qq,
    'AudiusMusicClient': _recommend_audius,
    'BilibiliMusicClient': _recommend_bilibili,
}

# 支持「载入播放器」的平台：网易云/B站要懒解析，Audius 直链现成
PLAYLIST_TRACK_SOURCES = {'NeteaseMusicClient', 'AudiusMusicClient', 'BilibiliMusicClient'}


def fetch_recommend(source: str, limit: int = 12) -> list[dict]:
    func = RECOMMENDERS.get(source)
    if func is None:
        raise ValueError(f'{source} 暂不支持推荐歌单')
    key = f'{source}:{limit}'
    cached = _recommend_cache.get(key)
    if cached and time.time() - cached[0] < RECOMMEND_TTL:
        return cached[1]
    items = func(limit)
    for it in items:
        it['client'] = source           # CLI 用的完整客户端名
        it['provider'] = short(source)  # 界面展示用的短名
    _recommend_cache[key] = (time.time(), items)
    return items


# ---------------------------------------------------------------- 歌单曲目（懒加载）

_lazy_ids: set[str] = set()          # 只有元数据、还没解析直链的歌曲 id
_lazy_resolving: dict[str, bool] = {}  # 解析中的标记，避免重复解析


def _fmt_duration(seconds: int) -> str:
    seconds = int(seconds or 0)
    return f'{seconds // 60:02d}:{seconds % 60:02d}'


def fetch_netease_tracks(pid: str, limit: int = 80) -> tuple[str, list[dict]]:
    """一次拿全曲目元数据（0.5s 左右），不解析任何直链。"""
    headers = {'User-Agent': UA, 'Referer': 'https://music.163.com/'}
    resp = requests.post('https://music.163.com/api/v6/playlist/detail',
                         data={'id': pid}, headers=headers, timeout=12)
    playlist = resp.json().get('playlist') or {}
    title = playlist.get('name') or ''
    ids = [t['id'] for t in (playlist.get('trackIds') or [])][:limit]
    songs: dict[int, dict] = {}
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        rr = requests.post('https://music.163.com/api/song/detail',
                           data={'ids': json.dumps(chunk),
                                 'c': json.dumps([{'id': c} for c in chunk])},
                           headers=headers, timeout=12)
        for s in rr.json().get('songs') or []:
            songs[s.get('id')] = s
    tracks = []
    for sid in ids:
        s = songs.get(sid)
        if not s:
            continue
        tracks.append({
            'id': sid,
            'name': s.get('name'),
            'singers': '/'.join(a.get('name', '') for a in (s.get('artists') or [])),
            'album': (s.get('album') or {}).get('name'),
            'ms': s.get('duration') or 0,
        })
    return title, tracks


def resolve_song(sid: str) -> bool:
    """把一首懒加载歌曲的直链补齐；成功返回 True。"""
    info = _songs.get(sid)
    if info is None:
        return False
    if isinstance(info.download_url, str) and info.download_url.startswith('http'):
        return True
    if _lazy_resolving.get(sid):
        return False
    _lazy_resolving[sid] = True
    try:
        # 1) 平台官方取链（免费曲目可直接拿到）
        if info.source == 'BilibiliMusicClient':
            try:
                bvid, cid = str(info.identifier).split('|', 1)
                resp = requests.get('https://api.bilibili.com/x/player/playurl',
                                    params={'fnval': 16, 'bvid': bvid, 'cid': cid},
                                    headers=BILI_HEADERS, timeout=10)
                audio = (((resp.json().get('data') or {}).get('dash')) or {}).get('audio') or []
                url = (audio[0].get('baseUrl') or audio[0].get('base_url')) if audio else None
                if url:
                    info.download_url = url
                    info.ext = 'm4a'
                    info.default_download_headers = dict(BILI_HEADERS)
                    _lazy_ids.discard(sid)
                    return True
            except Exception:
                pass
        if info.source == 'NeteaseMusicClient':
            try:
                from musicdl.modules.sources.netease import DEFAULT_COOKIES
                resp = requests.post(
                    'https://music.163.com/api/song/enhance/player/url',
                    params={'ids': json.dumps([int(info.identifier)]), 'br': 320000},
                    headers={'User-Agent': UA, 'Referer': 'https://music.163.com/'},
                    cookies=DEFAULT_COOKIES, timeout=10,
                )
                item = (resp.json().get('data') or [{}])[0]
                url = item.get('url')
                if url:
                    info.download_url = url
                    info.ext = (item.get('type') or 'mp3').lower()
                    size = item.get('size') or 0
                    info.file_size_bytes = size
                    info.file_size = f'{round(size / 1024 / 1024, 2)} MB' if size else '?'
                    _lazy_ids.discard(sid)
                    return True
            except Exception:
                pass
        # 2) 兜底：按「歌名 + 歌手」搜一次，取同名结果（限时 40 秒，避免长时间空等）
        cfg = load_config()
        client = get_client(info.source, 3, str(cfg['download_dir']))
        keyword = f'{info.song_name} {info.singers}'.strip()
        box: dict = {}

        def search_fallback() -> None:
            try:
                box['result'] = client.search(keyword=keyword)
            except Exception:
                pass

        worker = threading.Thread(target=search_fallback, daemon=True)
        worker.start()
        worker.join(timeout=40)
        found = (box.get('result') or {}).get(info.source, []) or []
        target = next((s for s in found if str(s.song_name) == str(info.song_name)), None)
        if target is None:
            target = next((s for s in found if getattr(s, 'download_url', None)), None)
        if target is None:
            return False
        info.download_url = target.download_url
        info.ext = target.ext
        info.file_size = target.file_size
        info.file_size_bytes = target.file_size_bytes
        info.default_download_headers = dict(target.default_download_headers or {})
        info.default_download_cookies = dict(target.default_download_cookies or {})
        _lazy_ids.discard(sid)
        return True
    except Exception:
        return False
    finally:
        _lazy_resolving.pop(sid, None)


# ---------------------------------------------------------------- 业务

def song_summary(info) -> dict:
    sid = uuid.uuid4().hex[:12]
    _songs[sid] = info
    ext = str(info.ext or '').lower()
    return {
        'id': sid,
        'name': info.song_name,
        'singers': info.singers,
        'album': info.album,
        'ext': ext,
        'size': info.file_size,
        'duration': info.duration,
        'source': short(info.source),
        'root': info.root_source,
        'identifier': info.identifier,
        'cover': info.cover_url,
        'lossless': ext in LOSSLESS,
        'playable': info.protocol == 'HTTP' and (isinstance(info.download_url, str) or sid in _lazy_ids),
        'lazy': sid in _lazy_ids,
        'lyric': bool(info.lyric),
    }


def stream_search(handler, keyword: str, sources: list[str], size: int, work_dir: str,
                  source_timeout: int = 25) -> None:
    """按音源分批流式返回（NDJSON），快的平台先出结果，不必等最慢的。"""
    handler.send_response(200)
    handler.send_header('Content-Type', 'application/x-ndjson; charset=utf-8')
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('Connection', 'close')
    handler.end_headers()
    handler.close_connection = True
    write_lock = threading.Lock()

    def emit(payload: dict) -> None:
        line = json.dumps(payload, ensure_ascii=False) + '\n'
        with write_lock:
            try:
                handler.wfile.write(line.encode('utf-8'))
                handler.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass

    emit({'type': 'start', 'keyword': keyword, 'sources': [short(s) for s in sources]})

    cache_key = f'{keyword}|{",".join(sorted(sources))}|{size}'
    cached = _cache.get(cache_key)
    if cached and time.time() - cached['ts'] < CACHE_TTL:
        for src in sources:
            entry = cached['batches'].get(short(src))
            if entry is None:
                continue
            emit({
                'type': 'batch',
                'source': entry['source'],
                'count': len(entry['results']),
                'results': entry['results'],
                'cache': True,
            })
        emit({'type': 'done'})
        return

    cached = {'ts': time.time(), 'batches': {}}
    done_sources: set[str] = set()

    def worker(src: str) -> None:
        try:
            client = get_client(src, size, work_dir)
            infos = client.search(keyword=keyword).get(src, []) or []
        except Exception as err:
            with write_lock:
                done_sources.add(short(src))
            emit({'type': 'batch', 'source': short(src), 'count': 0, 'results': [], 'error': str(err)[:200]})
            return
        payload = {
            'type': 'batch',
            'source': short(src),
            'count': len(infos),
            'results': [song_summary(i) for i in infos],
        }
        with write_lock:
            cached['batches'][short(src)] = payload
            done_sources.add(short(src))
        emit(payload)

    threads = [threading.Thread(target=worker, args=(s,), daemon=True) for s in sources]
    for t in threads:
        t.start()
    # 每个音源最多等 source_timeout 秒，到点直接跳过，不再拖住整次搜索
    deadline = time.time() + max(3, min(SEARCH_DEADLINE, int(source_timeout)))
    for t in threads:
        t.join(timeout=max(0.0, deadline - time.time()))
    # 卡住的音源不再无限等待：兜底发一条超时批次，保证前端一定能收到 done
    for src in sources:
        if short(src) not in done_sources:
            with write_lock:
                done_sources.add(short(src))
            emit({'type': 'batch', 'source': short(src), 'count': 0, 'results': [],
                  'error': f'超过 {int(source_timeout)}s 未返回，已跳过'})
    if cached['batches']:
        snapshot_entry = {'ts': cached['ts'], 'batches': dict(cached['batches'])}
        with _lock:
            _cache[cache_key] = snapshot_entry
            if len(_cache) > 60:  # 简单清理，避免无限增长
                for old in sorted(_cache, key=lambda k: _cache[k]['ts'])[:20]:
                    _cache.pop(old, None)
    emit({'type': 'done'})


def proxy_stream(handler, song, head_only: bool = False) -> None:
    url = song.download_url
    headers = dict(song.default_download_headers or {})
    if not headers.get('User-Agent'):
        headers['User-Agent'] = 'Mozilla/5.0'
    range_header = handler.headers.get('Range')
    if range_header:
        headers['Range'] = range_header
    try:
        up = requests.get(url, headers=headers, stream=True, timeout=30, allow_redirects=True)
    except Exception as err:
        handler.send_json({'error': f'无法连接音频源：{err}'}, status=502)
        return
    if up.status_code >= 400:
        handler.send_json({'error': f'音频源返回 {up.status_code}'}, status=502)
        return
    ext = str(song.ext or '').lower()
    # 上游常把 flac 标成 audio/mpeg，浏览器会按 MIME 解码失败，所以优先按扩展名给类型
    ctype = AUDIO_TYPES.get(ext) or up.headers.get('Content-Type') or 'application/octet-stream'
    handler.send_response(up.status_code if up.status_code in (200, 206) else 200)
    handler.send_header('Content-Type', ctype)
    handler.send_header('Accept-Ranges', 'bytes')
    for name in ('Content-Length', 'Content-Range'):
        if name in up.headers:
            handler.send_header(name, up.headers[name])
    handler.send_header('Cache-Control', 'no-store')
    handler.end_headers()
    if head_only:
        up.close()
        return
    try:
        for chunk in up.iter_content(chunk_size=64 * 1024):
            if chunk:
                handler.wfile.write(chunk)
    except (BrokenPipeError, ConnectionResetError):
        pass
    finally:
        up.close()


def start_download(ids: list[str], cfg: dict) -> str:
    job_id = uuid.uuid4().hex[:10]
    target_dir = Path(cfg['download_dir']).expanduser()
    target_dir.mkdir(parents=True, exist_ok=True)
    songs = [(_songs[i], i) for i in ids if i in _songs]
    job = {
        'id': job_id, 'state': 'running', 'total': len(songs), 'completed': 0,
        'files': [], 'errors': [], 'dir': str(target_dir), 'title': songs[0][0].song_name if songs else '',
    }
    _jobs[job_id] = job

    def run() -> None:
        clients: dict[str, object] = {}
        for song, song_id in songs:
            try:
                if song_id in _lazy_ids and not resolve_song(song_id):
                    job['errors'].append(f'{song.song_name}：解析失败')
                    continue
                # 搜索结果里的 work_dir 指向搜索缓存目录，下载前改到用户设定的目录
                out_dir = target_dir / short(song.source)
                out_dir.mkdir(parents=True, exist_ok=True)
                song.work_dir = str(out_dir)
                song._save_path = None
                client = clients.get(song.source)
                if client is None:
                    client = clients[song.source] = get_client(song.source, cfg['size_per_source'], str(target_dir))
                downloaded = client.download(song_infos=[song]) or []
                saved = [Path(s.save_path) for s in downloaded if Path(s.save_path).is_file()]
                if not saved and Path(song.save_path).is_file():
                    saved = [Path(song.save_path)]
                if saved:
                    job['files'].extend(str(p) for p in saved)
                else:
                    job['errors'].append(f'{song.song_name}：未生成文件')
            except Exception as err:
                job['errors'].append(f'{getattr(song, "song_name", "?")}：{str(err)[:160]}')
            finally:
                job['completed'] += 1
        job['state'] = 'done'

    threading.Thread(target=run, daemon=True).start()
    return job_id


# ---------------------------------------------------------------- HTTP

def proxy_cover(handler, url: str) -> None:
    """封面图有防盗链，按域名补 Referer 后代理回来（同源便于前端取色）。"""
    if not url.startswith(('http://', 'https://')):
        handler.send_json({'error': 'bad url'}, 400)
        return
    host = urlparse(url).hostname or ''
    if 'hdslb.com' in host or 'bilibili' in host:
        referer = 'https://www.bilibili.com/'
    elif 'kuwo' in host:
        referer = 'https://www.kuwo.cn/'
    elif 'audius' in host:
        referer = 'https://audius.co/'
    elif '126.net' in host or '163.com' in host:
        referer = 'https://music.163.com/'
    elif 'qq.com' in host:
        referer = 'https://y.qq.com/'
    else:
        referer = 'https://www.dmhmusic.com/'
    try:
        up = requests.get(url, headers={'Referer': referer, 'User-Agent': 'Mozilla/5.0'}, timeout=15)
    except Exception as err:
        handler.send_json({'error': f'封面获取失败：{err}'}, 502)
        return
    if up.status_code >= 400 or not up.content:
        handler.send_json({'error': f'封面返回 {up.status_code}'}, 404)
        return
    ctype = up.headers.get('Content-Type') or 'image/jpeg'
    if not ctype.startswith('image/'):
        handler.send_json({'error': 'not an image'}, 404)
        return
    handler.send_response(200)
    handler.send_header('Content-Type', ctype)
    handler.send_header('Content-Length', str(len(up.content)))
    handler.send_header('Cache-Control', 'public, max-age=86400')
    handler.end_headers()
    handler.wfile.write(up.content)


class Handler(BaseHTTPRequestHandler):
    server_version = 'musicdl-web/1.0'

    def log_message(self, fmt, *args):  # 静音访问日志
        pass

    # -- helpers
    def send_json(self, payload, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path: Path, ctype: str = None) -> None:
        if not path.is_file():
            self.send_error(404, 'not found')
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', ctype or mimetypes.guess_type(str(path))[0] or 'application/octet-stream')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        self.wfile.write(body)

    # -- routes
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path, query = parsed.path, parse_qs(parsed.query)

        if path in ('/', '/index.html'):
            return self.send_file(WEB_DIR / 'index.html', 'text/html; charset=utf-8')
        if path.startswith('/static/'):
            rel = unquote(path[len('/static/'):])
            target = (WEB_DIR / rel).resolve()
            if not str(target).startswith(str(WEB_DIR.resolve())):
                return self.send_error(403)
            return self.send_file(target)
        if path == '/api/sources':
            names = sorted(MusicClientBuilder.REGISTERED_MODULES)
            return self.send_json({
                'sources': [{'id': n, 'label': short(n)} for n in names],
                'presets': {
                    '快速': ['KuwoMusicClient', 'QianqianMusicClient'],
                    '国内主流': ['NeteaseMusicClient', 'QQMusicClient', 'KuwoMusicClient', 'KugouMusicClient', 'MiguMusicClient'],
                    '海外': ['AppleMusicClient', 'SpotifyMusicClient', 'TIDALMusicClient', 'SoundCloudMusicClient', 'YouTubeMusicClient'],
                },
                'config': load_config(),
            })
        if path == '/api/search':
            keyword = (query.get('q') or [''])[0].strip()
            if not keyword:
                return self.send_json({'error': '请输入关键词'}, 400)
            cfg = load_config()
            if query.get('sources'):
                cfg['sources'] = [s for s in query['sources'][0].split(',') if s]
            if query.get('size'):
                try:
                    cfg['size_per_source'] = max(1, min(50, int(query['size'][0])))
                except ValueError:
                    pass
            return stream_search(self, keyword, cfg['sources'], cfg['size_per_source'],
                                 str(cfg['download_dir']), cfg.get('source_timeout', 25))
        if path == '/api/recommend':
            limit = 12
            if query.get('limit'):
                try:
                    limit = max(3, min(30, int(query['limit'][0])))
                except ValueError:
                    pass
            sources = [s for s in (query.get('sources') or [''])[0].split(',') if s]
            if sources:
                sources = [s for s in sources if s in RECOMMENDERS]
            # 推荐是浏览功能，与「已启用音源」无关，默认给全部支持的平台
            if not sources:
                sources = list(RECOMMENDERS)
            errors, groups = {}, []
            for src in sources:
                try:
                    items = fetch_recommend(src, limit)
                except Exception as err:
                    errors[short(src)] = str(err)[:160]
                    continue
                groups.append({
                    'source': short(src), 'client': src,
                    'canLoad': src in PLAYLIST_TRACK_SOURCES,
                    'items': items,
                })
            return self.send_json({'groups': groups, 'errors': errors})
        if path == '/api/playlist':
            source = (query.get('source') or [''])[0]
            pid = (query.get('id') or [''])[0]
            if source not in PLAYLIST_TRACK_SOURCES:
                return self.send_json({'error': '该平台暂不支持在播放器内载入歌单，请点「平台打开」'}, 400)
            if not pid:
                return self.send_json({'error': '缺少歌单 id'}, 400)
            try:
                if source == 'AudiusMusicClient':
                    title, tracks = fetch_audius_tracks(pid)
                elif source == 'BilibiliMusicClient':
                    title, tracks = fetch_bilibili_tracks(pid)
                else:
                    title, tracks = fetch_netease_tracks(pid)
            except Exception as err:
                return self.send_json({'error': f'取歌单失败：{str(err)[:160]}'}, 502)
            summaries = []
            for track in tracks:
                secs = int((track.get('ms') or 0) / 1000)
                lazy = source != 'AudiusMusicClient'   # Audius 元数据里直接带通用直链
                info = SongInfo(
                    source=source, song_name=track.get('name'), singers=track.get('singers'),
                    album=track.get('album'), identifier=str(track.get('id')),
                    ext='' if lazy else 'mp3',
                    download_url=None if lazy else track.get('stream'),
                    duration=_fmt_duration(secs), duration_s=secs, protocol='HTTP',
                )
                sid = uuid.uuid4().hex[:12]
                _songs[sid] = info
                if lazy:
                    _lazy_ids.add(sid)
                summary = song_summary(info)
                summary['lazy'] = lazy
                summary['playable'] = True
                summaries.append(summary)
            return self.send_json({'title': title, 'total': len(summaries), 'tracks': summaries})
        if path == '/api/resolve':
            sid = (query.get('id') or [''])[0]
            song = _songs.get(sid)
            if song is None:
                return self.send_json({'error': '结果已过期，请重新载入'}, 404)
            ok = resolve_song(sid)
            return self.send_json({'ok': ok, 'name': song.song_name})
        if path == '/api/cover':
            return proxy_cover(self, (query.get('u') or [''])[0])
        if path == '/api/stream':
            sid = (query.get('id') or [''])[0]
            song = _songs.get(sid)
            if song is None:
                return self.send_json({'error': '结果已过期，请重新搜索'}, 404)
            if not isinstance(song.download_url, str) and sid not in _lazy_ids:
                return self.send_json({'error': '该结果没有可用直链'}, 400)
            if sid in _lazy_ids:
                if not resolve_song(sid):
                    return self.send_json({'error': '解析音频失败，换一首或直接下载试试'}, 502)
            if song.protocol != 'HTTP' or not isinstance(song.download_url, str):
                return self.send_json({'error': '该音源为分片流，暂不支持在线播放，请直接下载'}, 400)
            return proxy_stream(self, song)
        if path == '/api/job':
            job = _jobs.get((query.get('id') or [''])[0])
            return self.send_json(job or {'error': '任务不存在'}, 200 if job else 404)
        if path == '/api/config':
            return self.send_json(load_config())
        return self.send_error(404, 'not found')

    def do_HEAD(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == '/api/stream':
            song = _songs.get((parse_qs(parsed.query).get('id') or [''])[0])
            if song is not None and song.protocol == 'HTTP':
                return proxy_stream(self, song, head_only=True)
        return self.send_error(404, 'not found')

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        length = int(self.headers.get('Content-Length') or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b'{}')
        except Exception:
            return self.send_json({'error': '请求体不是合法 JSON'}, 400)

        if parsed.path == '/api/download':
            ids = [i for i in payload.get('ids') or [] if isinstance(i, str)]
            if not ids:
                return self.send_json({'error': '没有选中歌曲'}, 400)
            try:
                job_id = start_download(ids, load_config())
            except Exception as err:
                return self.send_json({'error': f'创建下载任务失败：{err}'}, 500)
            return self.send_json({'job': job_id})

        if parsed.path == '/api/config':
            cfg = load_config()
            if isinstance(payload.get('sources'), list) and payload['sources']:
                cfg['sources'] = [s for s in payload['sources'] if s in MusicClientBuilder.REGISTERED_MODULES]
            if isinstance(payload.get('size_per_source'), (int, str)):
                try:
                    cfg['size_per_source'] = max(1, min(50, int(payload['size_per_source'])))
                except (TypeError, ValueError):
                    pass
            if isinstance(payload.get('source_timeout'), (int, str)):
                try:
                    cfg['source_timeout'] = max(3, min(SEARCH_DEADLINE, int(payload['source_timeout'])))
                except (TypeError, ValueError):
                    pass
            if isinstance(payload.get('download_dir'), str) and payload['download_dir'].strip():
                target = Path(payload['download_dir'].strip()).expanduser()
                try:
                    target.mkdir(parents=True, exist_ok=True)
                    probe = target / '.musicdl-write-test'
                    probe.write_text('ok', encoding='utf-8')
                    probe.unlink()
                    cfg['download_dir'] = str(target)
                except Exception as err:
                    return self.send_json({'error': f'目录不可写：{err}'}, 400)
            save_config(cfg)
            return self.send_json(cfg)

        return self.send_error(404, 'not found')


def main() -> int:
    port = 8765
    open_browser = '--no-browser' not in sys.argv
    if '--port' in sys.argv:
        port = int(sys.argv[sys.argv.index('--port') + 1])
    server = None
    for candidate in range(port, port + 20):
        try:
            server = ThreadingHTTPServer(('127.0.0.1', candidate), Handler)
            port = candidate
            break
        except OSError:
            continue
    if server is None:
        print('端口都被占用了，换一个 --port 试试')
        return 1
    url = f'http://127.0.0.1:{port}/'
    print(f'musicdl 播放器已启动：{url}')
    print(f'下载目录：{load_config()["download_dir"]}')
    print('关闭此窗口即停止服务')
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n已停止')
    finally:
        server.server_close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
