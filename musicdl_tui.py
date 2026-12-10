"""musicdl 终端增强界面。

相比自带的 startcmdui 增加了：音源/结果数/保存目录的持久化设置、结果表格、
多选下载、直链试听、详情查看、歌单解析。

依赖全部来自 musicdl 自身（prompt_toolkit + rich），无需额外安装。

注意：本版 prompt_toolkit 的对话框 values 是 (值, 显示文本) 元组，顺序不能反。
"""
from __future__ import annotations

import json
import sys
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / 'musicdl_logs'
LOG_DIR.mkdir(exist_ok=True)

# musicdl 默认把日志写进 %LOCALAPPDATA%\zcjin\musicdl\Logs，受限环境不可写，这里重定向
import platformdirs  # noqa: E402

platformdirs.user_log_dir = lambda *a, **k: str(LOG_DIR)

from prompt_toolkit.shortcuts import (  # noqa: E402
    checkboxlist_dialog,
    input_dialog,
    message_dialog,
    radiolist_dialog,
)
from rich.console import Console  # noqa: E402
from rich.panel import Panel  # noqa: E402
from rich.table import Table  # noqa: E402

from musicdl import musicdl  # noqa: E402
from musicdl.modules import MusicClientBuilder  # noqa: E402

CONFIG_PATH = BASE_DIR / 'musicdl_tui.json'
DEFAULT_CONFIG = {
    'sources': ['NeteaseMusicClient', 'QQMusicClient', 'KuwoMusicClient'],
    'size_per_source': 5,
    'work_dir': 'musicdl_outputs',
    'last_keyword': '',
}
LOSSLESS = {'flac', 'wav', 'alac', 'ape', 'wv', 'tta', 'dsf', 'dff'}
console = Console()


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


def short(source: str) -> str:
    return str(source).removesuffix('MusicClient')


# ---------------------------------------------------------------- 核心能力

def build_client(cfg: dict) -> musicdl.MusicClient:
    per_source = {
        s: {
            'search_size_per_source': int(cfg['size_per_source']),
            'work_dir': str(cfg['work_dir']),
            'disable_print': True,
        }
        for s in cfg['sources']
    }
    return musicdl.MusicClient(music_sources=list(cfg['sources']), init_music_clients_cfg=per_source)


def flatten(results: dict) -> list:
    songs = []
    for _source, infos in results.items():
        songs.extend(infos or [])
    return songs


def do_search(cfg: dict, keyword: str):
    client = build_client(cfg)
    console.print(Panel(f'正在搜索 [bold yellow]{keyword}[/bold yellow]', border_style='cyan'))
    results = client.search(keyword=keyword)
    return client, flatten(results)


def render_results(songs: list) -> None:
    table = Table(show_lines=False, header_style='bold magenta', expand=True)
    table.add_column('#', justify='right', width=3)
    table.add_column('歌手', style='green', max_width=18)
    table.add_column('歌名', style='bold', max_width=32)
    table.add_column('大小', justify='right', width=9)
    table.add_column('时长', justify='right', width=7)
    table.add_column('格式', width=5)
    table.add_column('来源', style='cyan', width=14)
    for idx, song in enumerate(songs, 1):
        ext = str(song.ext or '').lower()
        size = song.file_size or '?'
        table.add_row(
            str(idx),
            str(song.singers or '')[:18],
            str(song.song_name or '')[:32],
            f'[magenta]{size}[/magenta]' if ext in LOSSLESS else str(size),
            str(song.duration or ''),
            ext,
            short(song.source or ''),
        )
    console.print(table)


def song_label(idx: int, song) -> str:
    ext = str(song.ext or '').lower()
    return f'{idx:>2}. {song.singers} - {song.song_name} [{ext}, {song.file_size}] ({short(song.source or "")})'


def do_download(client, songs: list) -> None:
    console.print(Panel(f'开始下载 {len(songs)} 首', border_style='green'))
    try:
        client.download(song_infos=songs)
    except Exception as err:
        console.print(f'[red]下载出错：{err}[/red]')
        return
    table = Table(header_style='bold green', expand=True)
    table.add_column('结果', width=6)
    table.add_column('文件')
    for song in songs:
        try:
            path = Path(song.save_path)
            ok = path.exists()
        except Exception:
            path, ok = Path('?'), False
        table.add_row(
            '[green]成功[/green]' if ok else '[red]失败[/red]',
            str(path) if ok else f'{song.song_name} (未落盘)',
        )
    console.print(table)


def pick_one(songs: list, title: str, text: str):
    if len(songs) == 1:
        return songs[0]
    choice = radiolist_dialog(
        title=title,
        text=text,
        values=[(i, song_label(i, s)) for i, s in enumerate(songs, 1)],
    ).run()
    if choice is None:
        return None
    return songs[choice - 1]


def do_preview(songs: list) -> None:
    target = pick_one(songs, '试听', '用默认浏览器打开哪一首的音频直链？')
    if target is None:
        return
    url = target.download_url
    if not isinstance(url, str) or not url.startswith('http'):
        console.print('[yellow]该结果没有可直接播放的直链，试试直接下载。[/yellow]')
        return
    webbrowser.open(url)
    console.print(f'[cyan]已在浏览器打开：[/cyan]{target.singers} - {target.song_name}')


def do_detail(songs: list) -> None:
    target = pick_one(songs, '详情', '查看哪一首？')
    if target is None:
        return
    rows = [
        ('歌名', target.song_name), ('歌手', target.singers), ('专辑', target.album),
        ('来源', f'{target.source} / {target.root_source}'), ('格式', target.ext),
        ('大小', target.file_size), ('时长', target.duration), ('码率', target.bitrate),
        ('编码', target.codec), ('采样率', target.samplerate), ('声道', target.channels),
        ('协议', target.protocol), ('封面', target.cover_url), ('直链', target.download_url),
        ('ID', target.identifier),
    ]
    table = Table(show_header=False, expand=True)
    table.add_column('字段', style='cyan', width=8)
    table.add_column('值', overflow='fold')
    for key, value in rows:
        if value not in (None, ''):
            table.add_row(key, str(value))
    console.print(table)


def results_flow(client, songs: list) -> None:
    """结果页：表格 -> 多选 -> 操作。"""
    if not songs:
        message_dialog(title='没有结果', text='这次搜索没有返回任何歌曲，换个关键词或音源再试。').run()
        return
    while True:
        render_results(songs)
        picked = checkboxlist_dialog(
            title='选择歌曲',
            text='↑/↓ 移动 · 空格 勾选 · a 全选 · 回车 确认 · Ctrl-C 返回',
            values=[(i, song_label(i, s)) for i, s in enumerate(songs, 1)],
        ).run()
        if not picked:
            return
        chosen = [songs[i - 1] for i in sorted(picked)]
        action = radiolist_dialog(
            title=f'已选 {len(chosen)} 首',
            text='要做什么？',
            values=[
                ('download', f'下载这 {len(chosen)} 首'),
                ('preview', '试听（浏览器打开直链）'),
                ('detail', '查看详情'),
                ('back', '返回重新选择'),
            ],
        ).run()
        if action == 'download':
            do_download(client, chosen)
            return
        if action == 'preview':
            do_preview(chosen)
        elif action == 'detail':
            do_detail(chosen)


# ---------------------------------------------------------------- 交互流程

def flow_search(cfg: dict) -> None:
    keyword = input_dialog(
        title='搜索歌曲',
        text='输入歌名 / 歌手：',
        default=cfg.get('last_keyword', ''),
    ).run()
    if not keyword or not keyword.strip():
        return
    keyword = keyword.strip()
    cfg['last_keyword'] = keyword
    save_config(cfg)
    try:
        client, songs = do_search(cfg, keyword)
    except Exception as err:
        message_dialog(title='搜索失败', text=str(err)).run()
        return
    results_flow(client, songs)


def flow_playlist(cfg: dict) -> None:
    url = input_dialog(title='解析歌单', text='粘贴歌单链接：').run()
    if not url or not url.strip():
        return
    client = build_client(cfg)
    console.print(Panel(f'正在解析 [bold]{url.strip()}[/bold]', border_style='cyan'))
    try:
        songs = client.parseplaylist(url.strip())
    except Exception as err:
        message_dialog(title='解析失败', text=str(err)).run()
        return
    songs = [s for s in songs if s]
    if not songs:
        message_dialog(title='没有解析到歌曲', text='这个链接没取到曲目，确认是受支持的歌单页。').run()
        return
    console.print(Panel(f'解析到 {len(songs)} 首', border_style='green'))
    results_flow(client, songs)


def flow_settings(cfg: dict) -> None:
    all_sources = sorted(MusicClientBuilder.REGISTERED_MODULES)
    picked = checkboxlist_dialog(
        title='音源设置',
        text='勾选要启用的平台（建议 3~6 个，太多会变慢）',
        values=[(s, short(s)) for s in all_sources],
        default_values=[s for s in cfg['sources'] if s in all_sources],
    ).run()
    if picked:
        cfg['sources'] = list(picked)
    size = input_dialog(
        title='每源结果数', text='每个平台取多少条结果？', default=str(cfg['size_per_source'])
    ).run()
    if size and size.strip().isdigit():
        cfg['size_per_source'] = max(1, min(50, int(size.strip())))
    work_dir = input_dialog(
        title='保存目录', text='下载保存到哪个目录？', default=str(cfg['work_dir'])
    ).run()
    if work_dir and work_dir.strip():
        cfg['work_dir'] = work_dir.strip()
    save_config(cfg)
    message_dialog(
        title='已保存',
        text=f'音源 {len(cfg["sources"])} 个 · 每源 {cfg["size_per_source"]} 条 · {cfg["work_dir"]}',
    ).run()


def main_menu(cfg: dict) -> None:
    while True:
        text = (
            f'音源：{", ".join(short(s) for s in cfg["sources"])}\n'
            f'每源 {cfg["size_per_source"]} 条    保存到：{cfg["work_dir"]}'
        )
        choice = radiolist_dialog(
            title='musicdl 2.14.2',
            text=text,
            values=[
                ('search', '搜索歌曲'),
                ('playlist', '解析歌单并下载'),
                ('settings', '设置'),
                ('quit', '退出'),
            ],
            default='search',
        ).run()
        if choice in (None, 'quit'):
            console.print('[cyan]再见。[/cyan]')
            return
        try:
            if choice == 'search':
                flow_search(cfg)
            elif choice == 'playlist':
                flow_playlist(cfg)
            elif choice == 'settings':
                flow_settings(cfg)
        except KeyboardInterrupt:
            continue


# ---------------------------------------------------------------- 自检

def selftest() -> int:
    cfg = load_config()
    cfg['sources'] = ['NeteaseMusicClient']
    cfg['size_per_source'] = 2
    console.print(f'python {sys.version.split()[0]} · musicdl {musicdl.__version__}')
    client, songs = do_search(cfg, '晴天')
    render_results(songs)
    console.print(f'结果数：{len(songs)}')
    assert songs, '搜索没有返回结果'
    song = songs[0]
    assert song.download_url and str(song.download_url).startswith('http'), '缺少直链'
    do_detail([song])
    console.print('[green]selftest 通过[/green]')
    return 0


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(selftest())
    try:
        main_menu(load_config())
    except KeyboardInterrupt:
        console.print('\n[cyan]已中断[/cyan]')
