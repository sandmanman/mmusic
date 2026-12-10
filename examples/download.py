"""下载验证：取网易云搜索结果第一条，下载到工作区。"""
import os
import platformdirs

BASE = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE, 'musicdl_logs')
os.makedirs(LOG_DIR, exist_ok=True)
platformdirs.user_log_dir = lambda *a, **k: LOG_DIR

from musicdl import musicdl  # noqa: E402

client = musicdl.MusicClient(
    music_sources=['NeteaseMusicClient'],
    init_music_clients_cfg={
        'NeteaseMusicClient': {
            'search_size_per_source': 1,
            'disable_print': True,
            'work_dir': os.path.join(BASE, 'musicdl_outputs'),
        },
    },
)

results = client.search(keyword='晴天')
infos = [i for v in results.values() for i in v]
print('got', len(infos), 'result(s)')
if not infos:
    raise SystemExit('no results')

client.download(song_infos=infos)
for root, _dirs, files in os.walk(os.path.join(BASE, 'musicdl_outputs')):
    for f in files:
        p = os.path.join(root, f)
        print('FILE:', os.path.relpath(p, BASE), round(os.path.getsize(p) / 1024 / 1024, 2), 'MB')
