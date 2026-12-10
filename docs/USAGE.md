# musicdl 本地使用说明

## 一、播放器（推荐）

**双击桌面「musicdl 播放器」图标**，会自动起本地服务并打开浏览器：`http://127.0.0.1:8765/`

也可以双击工作区里的 `start-player.cmd`。窗口不要关，关掉即停止服务。

![播放器界面](images/player-preview.png)

界面参考 Dribbble 上音乐播放器的常见范式重做过：深色底 + 左侧音源栏 + 常驻播放条；
专辑封面从平台取回（服务端代理，绕开防盗链），播放时用当前封面做全屏模糊氛围底，
正在播放的行有跳动音柱和左侧高亮条。

### 搜索

顶栏输入歌名 / 歌手，回车。结果**按平台分批返回**——快的平台先出，慢的随后补上，不用干等。

顶部三个胶囊按钮是音源预设：`快速`（酷我 + 千千）、`国内主流`（网易云 + QQ + 酷我 + 酷狗 + 咪咕）、`海外`。

> ⚠️ 各平台速度差异很大，实测单曲搜索耗时：酷我 7.8 秒、千千 5 秒、酷狗 46 秒、QQ 65 秒、网易云 77 秒。
> 慢的原因是项目对这些平台会顺序尝试几十个第三方解析接口，失效的要等超时。所以默认只用快的两个音源，需要更多来源时再在设置里勾。

### 播放

点任意一行即开始播放，底部条有播放/暂停、上一首/下一首、进度拖动、音量。

音频走本地服务代理（`/api/stream`），支持 Range 请求所以能随意拖进度；服务端会把 FLAC 的 MIME 纠正成 `audio/flac`，浏览器才能正常解码。

### 下载

- 单首：行右侧「下载」按钮
- 批量：勾选多行 → 「下载选中」
- 正在播放的：「下载本曲」
- 下载完右下角弹提示，并显示实际落盘路径

### 设置（右上角 ⚙）

| 项目 | 说明 |
| --- | --- |
| 下载目录 | 任意路径，例如 `D:\Music`；保存时会先做写入测试，不可写会报错 |
| 每平台结果数 | 1–50，默认 6 |
| 单源最长等待 | 3–90 秒，默认 25；到点未返回的音源直接跳过 |
| 音源 | 57 个平台全列出来了，勾选参与搜索的 |

设置存于 `musicdl_web.json`。下载文件结构：`<下载目录>\<平台>\<歌名> - <ID>.<格式>`，同时保存 `.lrc` 歌词。

### 发现（推荐歌单）

程序打开默认就是这个页面（也可以直接开 `http://127.0.0.1:8765/?view=discover`）。

![推荐歌单](images/player-discover.png)

接了三家的公开推荐位，各取 9 张：

| 平台 | 接口 | 状态 |
| --- | --- | --- |
| 网易云 | `/api/personalized/playlist` | ✅ 可载入播放器（曲目懒解析） |
| QQ 音乐 | `fcg_get_diss_by_tag.fcg` | ✅ 平台打开 / 复制命令 |
| **Audius（海外）** | `discoveryprovider.audius.co/v1/playlists/trending` | ✅ 可载入播放器（直链现成） |
| **bilibili** | `ranking/v2` + `newlist` | ✅ 可载入播放器（榜单，非歌单） |
| 酷狗 | `mobilecdn.kugou.com/special_recommend` | ❌ 返回 `Access Deny` |
| 咪咕 | 推荐接口 | ❌ 返回网页 |

bilibili 没有「推荐歌单」这种概念，给的是**音乐区榜单**，所以做成两张卡：

- **音乐总榜 · 排行榜** —— `rid=3` 排行榜 97 条
- **音乐区最新投稿** —— 最新 50 条

每张卡点开即载入，曲目带 `bvid|cid`，播放时调 `x/player/playurl` 取 DASH 音频流（实测 0.25~0.5 秒），不需要登录。

> 注：bilibili 的分区子榜（`rid=28/31/30/59/193` 等）现在都返回 `-400`，只有总榜 `rid=3` 还有效，所以只做了两张卡。

> 酷我的推荐位已按要求移除（它虽然能拿到推荐列表，但曲目接口已废弃，载不进播放器，留着只剩一个跳转按钮）。

**海外音源实测**（当前网络）：

| 平台 | 结果 |
| --- | --- |
| Audius | ✅ 免登录公开 API，趋势歌单 + 曲目 + 直链全通 |
| Apple Music | ⚠️ 站点可达，但榜单 RSS 域名 `rss.marketingtools.apple.com` 超时；播放还要 wrapper/解密工具 |
| Spotify | ❌ 需要 OAuth token（`401 Missing access token`） |
| TIDAL | ❌ 需要 auth（`401 Missing auth parameter`），API 域名还会超时 |
| YouTube Music | ❌ ytmusicapi 连接被重置 |
| Deezer | ❌ 连接被重置 |

卡片上的按钮：

- **载入播放器**（网易云、Audius、bilibili）：直接把整张歌单/榜单的曲目拉进播放器，点哪首播哪首
- **平台打开**（QQ）：新标签页打开该歌单的平台页面
- **复制命令**：把 `musicdl.cmd -p "<歌单链接>" -m <平台>` 复制到剪贴板，粘到终端即可批量下载

#### 懒加载是怎么做的

直接调 `parseplaylist` 是逐首解析直链，酷我 95 首的歌单 75 秒都跑不完。所以走的是另一条路（网易云为例）：

1. `playlist/detail` 拿 `trackIds` → `song/detail` 分批取元数据，**80 首 0.9 秒**返回
2. 曲目先以「待解析」状态列出来，点哪首才解析哪首
3. 解析优先调 `song/enhance/player/url`（免费曲目 **0.2~0.3 秒**）；会员曲目取不到时退化成按歌名搜索，最多等 **40 秒**，失败会给提示

Audius 更简单：曲目接口里就带通用直链（`/tracks/{id}/stream`），**62 首 3.6 秒**载入、点开即播，不需要「待解析」这一步。

酷我、QQ 的曲目元数据接口都要额外签名或 cookie（QQ 返回 `check privacy error`，酷我老接口已废弃），所以这两家暂不支持载入。

载入后的样子（每首标「待解析」，点哪首解析哪首）：

![载入歌单](images/player-playlist.png)

### 常用快捷操作

- 空格：播放 / 暂停；Shift + ←/→：上/下一首
- `?q=关键词` 直接拼在地址后自动搜索，例如 `http://127.0.0.1:8765/?q=晴天`
- `&play=1` 搜索完自动播放第一条，例如 `http://127.0.0.1:8765/?q=晴天&play=1`
- `?settings=1` 直接打开设置面板
- `?view=discover` 直接进入推荐歌单（默认打开就是它）
- `?playlist=NeteaseMusicClient:<歌单id>` 直接载入某张网易云歌单

---

## 二、命令行（脚本 / 批量）

```bat
cd /d "C:\Users\Administrator\Documents\deepseek-harness\default-workspace"

:: 交互式终端界面
start-musicdl.cmd

:: 搜关键词
musicdl.cmd -k "晴天" -m KuwoMusicClient

:: 下载整张歌单
musicdl.cmd -p "https://music.163.com/#/playlist?id=7583298906" -m NeteaseMusicClient

:: 自定义目录 + 每源结果数
musicdl.cmd -k "晴天" -m KuwoMusicClient -i "{\"KuwoMusicClient\": {\"work_dir\": \"D:\\\\Music\", \"search_size_per_source\": 10}}"
```

Python 里调用见 `examples/search.py`、`examples/download.py`。

## 三、终端增强界面（备选）

```bat
.venv\Scripts\python.exe musicdl_tui.py
```

对话框式界面：多选歌曲、试听、详情、设置持久化，全部键盘操作。适合不想开浏览器时用。

---

## 四、音源速度参考

| 平台 | 单曲搜索耗时 | 备注 |
| --- | --- | --- |
| 千千音乐 | ~5 秒 | 快，默认启用 |
| 酷我音乐 | ~8 秒 | 快，默认启用 |
| 酷狗音乐 | ~46 秒 | 慢 |
| QQ 音乐 | ~65 秒 | 慢 |
| 网易云音乐 | ~77 秒 | 慢 |

同一关键词 15 分钟内重复搜索会直接命中缓存（服务端内存缓存，秒出）。

每个音源**单独限时，默认 25 秒**：到点还没返回的直接跳过并标注「已跳过」，不会拖住整次搜索。
设置里可调 3~90 秒；想要网易云、QQ、酷狗的结果得调到 60 以上（它们单个就要 45~80 秒）。

## 五、可选外部工具

`ffmpeg`、`N_m3u8DL-RE`、`Bento4`、`amdecrypt` 只有这些平台需要，中文平台用不到：

| 工具 | 需要的客户端 |
| --- | --- |
| ffmpeg | Apple Music、MOOV、SoundCloud、StreetVoice、TIDAL |
| N_m3u8DL-RE + Bento4 | Apple Music、MOOV、SoundCloud、TIDAL |
| amdecrypt | Apple Music |
| Node.js | YouTube（本机已有 `node`） |

本机目前缺 ffmpeg / mp4decrypt / N_m3u8DL-RE。

## 六、国内加速

**装包**：

```bat
.venv\Scripts\python.exe -m pip install <包名>
```

> pip 解析慢的话可以装 `uv` 替代：`.venv\Scripts\python.exe -m pip install uv`，之后用
> `.venv\Scripts\uv.exe pip install <包名>`（本机实测这个项目 pip 会卡在依赖回溯，uv 22 秒解决）。

**GitHub**（本机实测）：

| 方式 | 地址 | 实测 |
| --- | --- | --- |
| 代理前缀 | `https://ghfast.top/<原始 URL>` | ✅ 1.6 秒 |
| 代理前缀 | `https://gh-proxy.com/<原始 URL>` | ✅ 1.6 秒 |
| jsDelivr | `https://cdn.jsdelivr.net/gh/用户/仓库@分支/路径` | ⚠️ 可用但慢 |
| ~~raw.gitmirror.com~~ | — | ❌ DNS 失败 |
| ~~kkgithub.com~~ | — | ❌ 超时 |

```bat
pip install git+https://ghfast.top/https://github.com/CharlesPikachu/musicdl.git@master
git clone https://ghfast.top/https://github.com/CharlesPikachu/musicdl.git
```

> 这个项目本身不用碰 GitHub——PyPI 有同名正式包。

## 七、已知环境限制

1. **日志目录**：musicdl 把日志写死在 `%LOCALAPPDATA%\zcjin\musicdl\Logs`。受限沙箱（如 DSH 的 shell）里不可写会直接启动失败，所以 `musicdl_web.py` / `musicdl_tui.py` / `musicdl_cli.py` 都在启动时把日志重定向到 `.\musicdl_logs`。你自己的终端里用原生 `musicdl.exe` 不会有这问题。
2. **Python 3.12 + 受限令牌**：`os.makedirs()` 在沙箱里往用户目录建文件夹会 `WinError 5`，与 musicdl 无关。
3. **端口占用**：8765 被占会自动往后找 8766、8767…，启动窗口里会打印实际地址。

## 八、文件清单

| 文件 | 作用 |
| --- | --- |
| `start-player.cmd` | 启动播放器（桌面快捷方式指向它） |
| `musicdl_web.py` | 播放器服务端（标准库 http.server + musicdl） |
| `web/` | 前端：`index.html` / `style.css` / `app.js` |
| `musicdl_web.json` | 播放器配置（音源、结果数、下载目录） |
| `start-musicdl.cmd` / `musicdl.cmd` | 官方命令行入口 |
| `musicdl_tui.py` | 终端增强界面 |
| `.venv\` | 虚拟环境（musicdl 2.14.2 + 52 个依赖，首次启动自动创建） |

## 九、版权

该项目仅供学习研究、禁止商用；请遵守各音乐平台的用户协议，不要用于绕过付费或 DRM。
