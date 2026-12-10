# mmusic

> 一个跑在本地的音乐播放器：多平台搜索、在线播放、批量下载、推荐歌单。
> 界面是深色单页 Web，内核用 [musicdl](https://github.com/CharlesPikachu/musicdl) 对接各音乐平台。

![播放器界面](docs/images/player-preview.png)

---

## 特性

- **多平台搜索**：并发查询多个音源，结果**按平台分批流式返回**——快的先出，慢的补在后面，不用等最慢的那个
- **在线播放**：服务端代理音频流（支持 HTTP Range），可拖动进度；自动把上游错标的 MIME 纠正为正确类型
- **批量下载**：后台任务 + 进度回执，可自定义保存目录，落盘路径实时回传
- **推荐歌单**：内置发现页（网易云 / QQ / Audius / bilibili），部分平台支持「载入播放器」
- **专辑封面**：按平台补 Referer 代理封面；播放时用当前封面做全屏氛围背景
- **可配置**：音源组合、每源结果数、单源超时、下载目录，配置持久化
- **两种备用界面**：命令行（`musicdl.cmd`）与终端增强界面（`musicdl_tui.py`）

<table>
<tr>
<td width="50%"><img src="docs/images/player-discover.png" alt="推荐歌单" /></td>
<td width="50%"><img src="docs/images/player-playlist.png" alt="载入歌单" /></td>
</tr>
</table>

---

## 快速开始

**环境要求**：Windows + Python 3.10 以上（用到了 `str.removesuffix`、`X | Y` 类型标注）。

双击 **`start-player.cmd`** 即可。首次运行会自动：

1. 创建虚拟环境 `.venv`
2. 安装 `musicdl==2.14.2` 及其依赖（约 300 MB，几分钟）
3. 启动本地服务并打开浏览器

也可以手动来：

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe musicdl_web.py
```

服务默认监听 `http://127.0.0.1:8765/`，端口被占用会自动往后找 8766、8767……

---

## 使用

### 搜索与播放

顶栏输入歌名回车。结果列表每行：封面、歌名、歌手、专辑、大小、时长、来源。点击任意一行开始播放，底部播放条支持暂停/上一首/下一首/进度拖动/音量。

快捷键：`空格` 播放暂停，`Shift + ←/→` 上一首/下一首。

### 下载

- 行内下载按钮（悬停出现）
- 勾选多行 → 「下载选中」
- 正在播放的曲目 → 「下载本曲」

下载在后台线程执行，完成后右下角提示并给出实际落盘路径。

### 推荐歌单

默认打开就是「推荐歌单」页。卡片上的按钮：

| 按钮 | 说明 |
| --- | --- |
| 载入播放器 | 把整张歌单/榜单的曲目拉进列表，点哪首播哪首（网易云、Audius、bilibili） |
| 平台打开 | 新标签页打开该平台页面（QQ） |
| 复制命令 | 复制 `musicdl.cmd -p "<链接>" -m <平台>`，粘到终端批量下载 |

### 设置

右上角齿轮：下载目录（保存前会做写入测试）、每平台结果数、单个音源最长等待、音源勾选（内置 57 个客户端）。

### 深链

| 参数 | 作用 |
| --- | --- |
| `?q=晴天` | 自动搜索 |
| `?q=晴天&play=1` | 搜完自动播第一条 |
| `?view=discover` | 直接进推荐页 |
| `?settings=1` | 直接打开设置 |
| `?playlist=NeteaseMusicClient:<歌单id>` | 直接载入某张网易云歌单 |

---

## 音源支持

搜索侧支持 musicdl 内置的全部 **57 个客户端**（网易云、QQ、酷我、酷狗、咪咕、千千、汽水、B 站、Apple Music、Spotify、TIDAL、YouTube、SoundCloud、Audius、Deezer、Jamendo、FMA……），在设置里勾选即可。

推荐位（发现页）的实测情况：

| 平台 | 推荐列表 | 载入播放器 | 说明 |
| --- | --- | --- | --- |
| 网易云 | ✅ | ✅ 懒解析 | 曲目元数据 80 首 0.9 秒；直链优先官方接口，会员曲目退化搜索 |
| QQ 音乐 | ✅ | ❌ | 曲目接口要签名，只能跳转或复制命令 |
| Audius | ✅ | ✅ 直链现成 | 免登录公开 API，62 首 3.6 秒 |
| bilibili | ✅ | ✅ 懒解析 | 音乐区榜单（非歌单），取 DASH 音频流 |
| 酷狗 / 咪咕 | ❌ | — | 接口拒绝或返回网页 |
| Spotify / TIDAL | ❌ | — | 需要 OAuth token |
| Apple Music | ⚠️ | — | 榜单 RSS 域名超时，播放需 wrapper |

**各平台搜索耗时**（同一网络实测，差异来自 musicdl 的解析链重试）：

| 平台 | 单曲搜索 |
| --- | --- |
| 千千 / bilibili | 2.5 ~ 5 秒 |
| 酷我 | 8 秒 |
| 酷狗 | 46 秒 |
| QQ | 65 秒 |
| 网易云 | 77 秒 |

因此默认只启用「酷我 + 千千」，慢平台按需勾选，并把「单源最长等待」调大。

---

## 架构

```
浏览器 ──HTTP──> musicdl_web.py (标准库 http.server + 线程)
                     │
                     ├── musicdl.MusicClient ──> 各音乐平台
                     └── 直连各平台公开 API（推荐位 / 曲目元数据）
```

几个关键设计：

**1. 搜索流式返回（NDJSON）**
`/api/search` 不是等所有平台跑完再返回，而是每个平台一返回就写一行 JSON 并 flush。前端用 `ReadableStream` 逐行解析，边收边渲染。

**2. 懒加载曲目**
musicdl 的 `parseplaylist` 是逐首解析直链的（酷我一张 95 首的歌单 75 秒都跑不完），所以推荐歌单走另一条路：先只拉曲目元数据（网易云 80 首 0.9 秒），点击播放时才解析那一首。解析成功的直链会回写，二次点击不再解析。

**3. 单源超时**
每个音源独立限时（默认 25 秒），到点直接标记「已跳过」并发 `done`，保证一次搜索一定会结束。之前是整次搜索等 90 秒，会被慢平台拖死。

**4. 音频代理**
`/api/stream` 转发 Range 请求，并把 MIME 按扩展名纠正（上游常把 flac 标成 `audio/mpeg`，浏览器会解不出来）。

---

## 已知限制

- **只测了 Windows**，启动脚本是 `.cmd`；Python 部分跨平台，macOS/Linux 需要自己写 shell 启动脚本
- **漫游平台的解析链很慢**（网易云 77 秒/次），这是 musicdl 逐首试第三方接口导致的，不是本项目的逻辑问题
- **会员曲目**：免费接口拿不到直链，会退化为搜索匹配，最多等 40 秒后给失败提示
- **bilibili 的内容是视频**（MV、翻唱、演奏），取的是视频里的音轨，时长含口播，不是无损
- **封面/直链有时效性**，搜索结果放久了再点播可能失败，重新搜一次即可
- **首次安装要下 300 MB 依赖**

---

## 目录结构

```
mmusic/
├── start-player.cmd          # 一键启动（首次自动建 .venv）
├── musicdl.cmd               # 命令行入口（带参数）
├── start-musicdl.cmd         # 命令行入口（双击用）
├── musicdl_web.py            # 本地服务：API + 音频代理 + 推荐
├── musicdl_cli.py            # 官方 CLI 的包装（重定向日志目录）
├── musicdl_tui.py            # 终端增强界面
├── web/                      # 前端单页
│   ├── index.html
│   ├── style.css
│   └── app.js
├── examples/                 # Python 调用示例
│   ├── search.py
│   └── download.py
├── docs/
│   ├── USAGE.md              # 详细说明（含踩坑记录）
│   └── images/
├── requirements.txt
├── musicdl_web.json.example  # 配置样例
├── LICENSE                   # MIT（本仓库代码）
└── NOTICE                    # 第三方许可与免责声明
```

运行时会在根目录生成（已 gitignore）：`.venv/`、`musicdl_web.json`、`musicdl_outputs/`、`musicdl_logs/`。

---

## HTTP API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 前端页面 |
| GET | `/api/sources` | 全部音源、预设组合、当前配置 |
| GET | `/api/search?q=&sources=&size=` | **NDJSON 流式**搜索 |
| GET | `/api/playlist?source=&id=` | 载入歌单/榜单曲目 |
| GET | `/api/resolve?id=` | 解析某首曲目的直链（懒加载） |
| GET | `/api/stream?id=` | 音频代理（支持 Range） |
| GET | `/api/cover?u=` | 封面代理（按域名补 Referer） |
| GET | `/api/recommend?sources=&limit=` | 推荐歌单 |
| GET | `/api/config` · POST `/api/config` | 读写配置 |
| GET | `/api/job?id=` | 下载任务进度 |
| POST | `/api/download` | 创建下载任务 `{ids:[...]}` |

`/api/search` 的返回是逐行的 JSON：`{"type":"start"}` → 每个平台一条 `{"type":"batch","source":...,"results":[...]}` → `{"type":"done"}`。

---

## 开发

```bat
:: 单独跑服务（不开浏览器）
.venv\Scripts\python.exe musicdl_web.py --no-browser

:: 换端口
.venv\Scripts\python.exe musicdl_web.py --port 9000
```

示例脚本见 `examples/`，演示直接用 `musicdl.MusicClient` 搜索与下载。

调试提示：musicdl 默认把日志写到 `%LOCALAPPDATA%\zcjin\musicdl\Logs`，在受限环境（没有写权限）会直接启动失败。本项目所有入口都在导入 musicdl 之前把该路径重定向到 `./musicdl_logs`。

---

## 许可与致谢

- 本仓库代码：MIT（见 `LICENSE`）
- 核心依赖 [musicdl](https://github.com/CharlesPikachu/musicdl)：**PolyForm Noncommercial License 1.0.0**，作者 Zhenchao Jin（Charles的皮卡丘），非商用（见 `NOTICE`）

仅用于学习与个人研究，不存储、不分发任何版权内容；请遵守各音乐平台的用户协议，不要用于绕过付费墙或 DRM。
