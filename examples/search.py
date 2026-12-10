"""功能验证：搜索 + 下载一条。日志目录重定向到工作区（DSH 沙箱下 %LOCALAPPDATA% 不可写）。"""
import os
import platformdirs

LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'musicdl_logs')
os.makedirs(LOG_DIR, exist_ok=True)
platformdirs.user_log_dir = lambda *a, **k: LOG_DIR

from musicdl import musicdl  # noqa: E402

client = musicdl.MusicClient(
    music_sources=['NeteaseMusicClient', 'QQMusicClient'],
    init_music_clients_cfg={
        'NeteaseMusicClient': {'search_size_per_source': 3, 'disable_print': True},
        'QQMusicClient': {'search_size_per_source': 3, 'disable_print': True},
    },
)

results = client.search(keyword='晴天')
for source, infos in results.items():
    print(f'=== {source}: {len(infos)} hits')
    for info in infos[:3]:
        print('   ', getattr(info, 'song_name', '?'), '-', getattr(info, 'singers', '?'),
              '|', getattr(info, 'filesize', '?'), '|', getattr(info, 'ext', '?'))
