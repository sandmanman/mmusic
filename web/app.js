'use strict';

const $ = (id) => document.getElementById(id);

const state = {
  cfg: { sources: [], size_per_source: 6, download_dir: '' },
  allSources: [],
  presets: {},
  results: [],
  selected: new Set(),
  current: -1,
  busy: false,
};

const audio = $('audio');

/* ---------------------------------------------------------------- 工具 */

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

function clean(value) {
  if (value == null) return '';
  const text = String(value);
  return /^(null|none|nan|undefined)$/i.test(text.trim()) ? '' : text;
}

function shortName(source) {
  return String(source || '').replace(/MusicClient$/, '');
}

function fmtTime(sec) {
  if (!isFinite(sec) || sec < 0) return '0:00';
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${String(s).padStart(2, '0')}`;
}

function coverUrl(cover) {
  const c = clean(cover);
  if (!c || !/^https?:/i.test(c)) return '';
  return `/api/cover?u=${encodeURIComponent(c)}`;
}

function toast(title, body = '', kind = '', ms = 4200) {
  const el = document.createElement('div');
  el.className = `toast ${kind}`;
  el.innerHTML = `<div class="t-title">${esc(title)}</div>${body ? `<div class="t-body">${esc(body)}</div>` : ''}`;
  $('toasts').appendChild(el);
  setTimeout(() => {
    el.style.transition = 'opacity .25s, transform .25s';
    el.style.opacity = '0';
    el.style.transform = 'translateY(6px)';
    setTimeout(() => el.remove(), 260);
  }, ms);
}

function setStatus(text, kind = '') {
  const el = $('status');
  el.textContent = text;
  el.className = `status ${kind}`;
}

async function api(path, opts) {
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch (_) { /* ignore */ }
  if (!res.ok) throw new Error((data && data.error) || `请求失败 (${res.status})`);
  return data;
}

/* ---------------------------------------------------------------- 初始化 */

async function init() {
  try {
    const data = await api('/api/sources');
    state.allSources = data.sources;
    state.presets = data.presets || {};
    state.cfg = data.config;
    renderNav();
    renderTags();
    renderSettings();
    setStatus(`已启用 ${state.cfg.sources.length} 个音源，输入关键词开始搜索`);

    const params = new URLSearchParams(location.search);
    if (params.get('settings') === '1') openSettings();
    if (params.get('view') === 'discover') showView('discover');
    const initialQ = params.get('q');
    if (initialQ) {
      $('q').value = initialQ;
      state.autoplay = params.get('play') === '1';
      doSearch();
    }

    const pl = params.get('playlist');
    if (pl && pl.includes(':')) {
      const [plSource, plId] = pl.split(':');
      loadPlaylist({ client: plSource, id: plId, name: '' });
    } else if (params.get('settings') !== '1' && params.get('view') !== 'discover') {
      // 默认打开「推荐歌单」
      showView('discover');
    }
  } catch (err) {
    setStatus(err.message, 'error');
  }
}

function renderNav() {
  const bar = $('presetBar');
  bar.innerHTML = '';
  Object.entries(state.presets).forEach(([name, list]) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'nav-item';
    btn.dataset.sources = list.join(',');
    btn.innerHTML = `<span class="nav-dot"></span>${esc(name)}`;
    btn.onclick = () => applySources(list, true);
    bar.appendChild(btn);
  });
  highlightNav();
}

function highlightNav() {
  document.querySelectorAll('.nav-item').forEach((btn) => {
    const list = (btn.dataset.sources || '').split(',').filter(Boolean);
    const same = list.length === state.cfg.sources.length
      && list.every((s) => state.cfg.sources.includes(s));
    btn.classList.toggle('active', same);
  });
}

function renderTags() {
  const wrap = $('sourceTags');
  wrap.innerHTML = '';
  state.cfg.sources.forEach((src) => {
    const tag = document.createElement('span');
    tag.className = 'tag';
    tag.textContent = shortName(src);
    wrap.appendChild(tag);
  });
  $('srcCount').textContent = String(state.cfg.sources.length);
  $('dirValue').textContent = state.cfg.download_dir || '—';
  $('dirValue').title = state.cfg.download_dir || '';
}

function updatePickedCount() {
  const n = document.querySelectorAll('#sourcesGrid input:checked').length;
  const el = $('pickedCount');
  if (el) el.textContent = String(n);
}

function renderSettings() {
  const grid = $('sourcesGrid');
  grid.innerHTML = '';
  state.allSources.forEach(({ id, label }) => {
    const on = state.cfg.sources.includes(id);
    const wrap = document.createElement('label');
    wrap.className = on ? 'on' : '';
    wrap.innerHTML = `<input type="checkbox" value="${esc(id)}" ${on ? 'checked' : ''}> ${esc(label)}`;
    wrap.querySelector('input').onchange = (e) => {
      wrap.classList.toggle('on', e.target.checked);
      updatePickedCount();
    };
    grid.appendChild(wrap);
  });
  updatePickedCount();

  const presets = $('presetButtons');
  presets.innerHTML = '';
  Object.entries(state.presets).forEach(([name, list]) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'preset';
    btn.textContent = name;
    btn.onclick = () => {
      [...grid.querySelectorAll('input')].forEach((cb) => {
        cb.checked = list.includes(cb.value);
        cb.closest('label').classList.toggle('on', cb.checked);
      });
    };
    presets.appendChild(btn);
  });

  $('sizeInput').value = state.cfg.size_per_source;
  $('timeoutInput').value = state.cfg.source_timeout || 25;
  $('dirInput').value = state.cfg.download_dir;
  $('dirHint').textContent = `当前保存到：${state.cfg.download_dir}`;
}

async function applySources(list, persist = false) {
  state.cfg.sources = list.slice();
  renderTags();
  highlightNav();
  renderSettings();
  setStatus(`已启用 ${list.length} 个音源`);
  if (persist) await saveConfig({ sources: list });
}

/* ---------------------------------------------------------------- 搜索 */

$('searchForm').addEventListener('submit', (e) => {
  e.preventDefault();
  doSearch();
});

function showSkeleton(count = 6) {
  const list = $('list');
  list.innerHTML = '';
  for (let i = 0; i < count; i += 1) {
    const li = document.createElement('li');
    li.className = 'sk';
    li.innerHTML = '<div class="b art"></div><div class="b"></div><div class="b"></div><div class="b"></div>';
    list.appendChild(li);
  }
  $('emptyState').hidden = true;
  syncScrollbar();
}

function updateEmpty(text, sub) {
  const box = $('emptyState');
  if (state.results.length || state.busy) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  box.querySelector('p').textContent = text || '搜索你想听的第一首歌';
  box.querySelector('span').textContent = sub || '支持酷我、千千、网易云、QQ、酷狗等 57 个音源';
}

/* ---------------------------------------------------------------- 滚动条 */

const listWrap = $('listwrap');
const scrollBar = $('scrollbar');
const scrollThumb = $('scrollThumb');
let dragging = false;

function syncScrollbar() {
  const overflow = listWrap.scrollHeight - listWrap.clientHeight;
  if (overflow <= 1) {
    scrollBar.classList.remove('visible');
    scrollThumb.style.height = '0px';
    return;
  }
  const track = Math.max(1, scrollBar.clientHeight);
  const thumbH = Math.max(36, Math.round((track * listWrap.clientHeight) / listWrap.scrollHeight));
  const offset = (listWrap.scrollTop / overflow) * (track - thumbH);
  scrollThumb.style.height = `${thumbH}px`;
  scrollThumb.style.transform = `translateY(${offset}px)`;
  scrollThumb.dataset.top = String(offset);
  scrollBar.classList.add('visible');
}

function showScrollbar() {
  syncScrollbar();
}

listWrap.addEventListener('scroll', syncScrollbar, { passive: true });
window.addEventListener('resize', syncScrollbar);

scrollThumb.addEventListener('pointerdown', (e) => {
  e.preventDefault();
  e.stopPropagation();
  dragging = true;
  scrollBar.classList.add('dragging', 'visible');
  scrollThumb.setPointerCapture(e.pointerId);
  const startY = e.clientY;
  const startTop = listWrap.scrollTop;
  const track = scrollBar.clientHeight;
  const thumbH = scrollThumb.offsetHeight;
  const ratio = (listWrap.scrollHeight - listWrap.clientHeight) / Math.max(1, track - thumbH);

  const onMove = (ev) => { listWrap.scrollTop = startTop + (ev.clientY - startY) * ratio; };
  const onUp = (ev) => {
    dragging = false;
    scrollBar.classList.remove('dragging');
    scrollThumb.releasePointerCapture(ev.pointerId);
    scrollThumb.removeEventListener('pointermove', onMove);
    scrollThumb.removeEventListener('pointerup', onUp);
    showScrollbar();
  };
  scrollThumb.addEventListener('pointermove', onMove);
  scrollThumb.addEventListener('pointerup', onUp);
});

/* 点击轨道空白处翻页 */
scrollBar.addEventListener('pointerdown', (e) => {
  if (e.target === scrollThumb) return;
  const thumbTop = Number(scrollThumb.dataset.top || 0);
  const clickTop = e.clientY - scrollBar.getBoundingClientRect().top;
  listWrap.scrollTop += (clickTop < thumbTop ? -1 : 1) * listWrap.clientHeight * 0.9;
  showScrollbar();
});

let searchAbort = null;
let searchGen = 0;

async function doSearch() {
  const keyword = $('q').value.trim();
  if (!keyword) { $('q').focus(); return; }

  // 允许随时重新搜索：先中断上一次还在跑的请求
  if (searchAbort) {
    try { searchAbort.abort(); } catch (_) { /* ignore */ }
  }
  const gen = ++searchGen;
  const controller = new AbortController();
  searchAbort = controller;

  state.busy = true;
  showView('search');
  setStatus(`正在搜索「${keyword}」…`, 'busy');
  state.results = [];
  state.selected.clear();
  state.current = -1;
  $('selectAll').checked = false;
  updateDownloadSelected();
  showSkeleton();

  const pending = new Set(state.cfg.sources.map(shortName));
  const counts = {};
  let failed = 0;
  let firstBatch = true;

  const refreshStatus = () => {
    let text = `已收到 ${state.results.length} 条结果`;
    const waiting = [...pending];
    if (waiting.length) text += ` · 等待 ${waiting.join('、')}`;
    if (failed) text += ` · ${failed} 个失败`;
    setStatus(text, 'busy');
  };

  try {
    const params = new URLSearchParams({
      q: keyword,
      sources: state.cfg.sources.join(','),
      size: String(state.cfg.size_per_source),
    });
    const res = await fetch(`/api/search?${params}`, { signal: controller.signal });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.error || `搜索失败 (${res.status})`);
    }
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    let gotDone = false;
    while (!gotDone) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let nl;
      while ((nl = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, nl).trim();
        buf = buf.slice(nl + 1);
        if (!line) continue;
        let msg;
        try { msg = JSON.parse(line); } catch (_) { continue; }
        if (msg.type === 'batch') {
          if (gen !== searchGen) continue;  // 旧请求的回包直接丢掉
          pending.delete(msg.source);
          counts[msg.source] = msg.count || 0;
          if (msg.error) failed += 1;
          if (msg.results && msg.results.length) {
            if (firstBatch) { $('list').innerHTML = ''; firstBatch = false; }
            appendRows(msg.results);
          }
          refreshStatus();
        } else if (msg.type === 'done') {
          pending.clear();
          gotDone = true;
        }
      }
    }
    try { await reader.cancel(); } catch (_) { /* ignore */ }
    if (gen !== searchGen) return;  // 已被新的搜索接管，别再改界面

    if (!state.results.length) {
      $('list').innerHTML = '';
      setStatus('没有搜到结果，换个关键词或勾选更多音源试试', 'error');
      updateEmpty('没有找到结果', '换个关键词，或在设置里勾选更多音源');
    } else {
      const used = Object.keys(counts).filter((k) => counts[k] > 0).length;
      setStatus(`「${keyword}」共 ${state.results.length} 条结果 · 来自 ${used} 个音源${failed ? ` · ${failed} 个失败` : ''}`);
      updateEmpty();
      if (state.autoplay) {
        state.autoplay = false;
        playIndex(0);
      }
    }
  } catch (err) {
    if (err && err.name === 'AbortError') return;  // 被新的搜索取代，静默退出
    if (gen !== searchGen) return;
    setStatus(err.message, 'error');
    $('list').innerHTML = '';
    updateEmpty('搜索失败', err.message);
  } finally {
    if (gen === searchGen) {
      state.busy = false;
      $('searchBtn').disabled = false;
      searchAbort = null;
    }
  }
}

/* ---------------------------------------------------------------- 列表 */

function rowEl(song, index) {
  const li = document.createElement('li');
  li.className = 'row';
  li.dataset.id = song.id;
  li.dataset.index = String(index);

  const cover = coverUrl(song.cover);
  const lossless = song.lossless
    ? '<span class="badge">无损</span>'
    : (song.lazy ? '<span class="badge lazy">待解析</span>' : '');

  li.innerHTML = `
    <div class="pick"><input type="checkbox" ${state.selected.has(song.id) ? 'checked' : ''}></div>
    <div class="idx">${index + 1}</div>
    <div class="art">${cover ? `<img src="${cover}" alt="" loading="lazy">` : ''}</div>
    <div class="meta-main">
      <div class="title"><span class="t-name">${esc(clean(song.name))}</span>${lossless}</div>
      <div class="singers">${esc(clean(song.singers) || '未知歌手')}</div>
    </div>
    <div class="album">${esc(clean(song.album))}</div>
    <div class="meta">${esc(clean(song.size))}</div>
    <div class="meta">${esc(clean(song.duration))}</div>
    <div class="source">${esc(song.source)}</div>
    <button class="dl" type="button" title="下载">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
        <path d="M12 4v10m0 0l-3.5-3.5M12 14l3.5-3.5M5 19h14" />
      </svg>
    </button>`;

  li.querySelector('.pick input').addEventListener('click', (e) => {
    e.stopPropagation();
    toggleSelect(song.id, e.target.checked);
  });
  li.querySelector('.dl').addEventListener('click', (e) => {
    e.stopPropagation();
    download([song.id]);
  });
  li.addEventListener('click', () => playIndex(index));
  return li;
}

function appendRows(songs) {
  const list = $('list');
  const frag = document.createDocumentFragment();
  songs.forEach((song) => {
    const index = state.results.length;
    state.results.push(song);
    frag.appendChild(rowEl(song, index));
  });
  list.appendChild(frag);
  $('emptyState').hidden = true;
  markPlaying();
  syncScrollbar();
}

function toggleSelect(id, on) {
  if (on) state.selected.add(id); else state.selected.delete(id);
  updateDownloadSelected();
}

function updateDownloadSelected() {
  const btn = $('downloadSelected');
  btn.disabled = state.selected.size === 0;
  btn.textContent = state.selected.size ? `下载选中 (${state.selected.size})` : '下载选中';
}

$('selectAll').addEventListener('change', (e) => {
  state.selected.clear();
  if (e.target.checked) state.results.forEach((s) => state.selected.add(s.id));
  document.querySelectorAll('#list .pick input').forEach((cb) => { cb.checked = e.target.checked; });
  updateDownloadSelected();
});

/* ---------------------------------------------------------------- 播放 */

function setAmbient(cover) {
  const ambient = $('ambient');
  const url = coverUrl(cover);
  if (url) {
    ambient.style.backgroundImage = `url("${url}")`;
    ambient.classList.add('on');
  } else {
    ambient.classList.remove('on');
  }
}

function playIndex(i) {
  const song = state.results[i];
  if (!song) return;
  if (!song.playable) {
    toast('无法在线播放', '该音源是分片流或没取到直链，可以直接点下载', 'err');
    return;
  }
  if (song.lazy) {
    resolveThenPlay(i, song);
    return;
  }
  startPlayback(i, song);
}

async function resolveThenPlay(i, song) {
  setStatus(`正在解析「${clean(song.name)}」的音频…`, 'busy');
  try {
    const data = await api(`/api/resolve?id=${encodeURIComponent(song.id)}`);
    if (!data.ok) throw new Error('取不到音频直链');
    song.lazy = false;
    const badge = document.querySelector(`#list .row[data-id="${song.id}"] .badge.lazy`);
    if (badge) badge.remove();
    setStatus(`已就绪：${clean(song.name)}`);
    startPlayback(i, song);
  } catch (err) {
    setStatus('解析失败，换一首或直接下载试试', 'error');
    toast('解析失败', err.message, 'err', 6000);
  }
}

function startPlayback(i, song) {
  state.current = i;
  markPlaying();
  $('npTitle').textContent = clean(song.name) || '未知歌曲';
  $('npSub').textContent = `${clean(song.singers) || '未知歌手'} · ${song.source}`;

  const art = $('npArt');
  const cover = coverUrl(song.cover);
  if (cover) {
    art.style.backgroundImage = `url("${cover}")`;
    art.classList.remove('no-cover');
  } else {
    art.style.backgroundImage = '';
    art.classList.add('no-cover');
  }
  setAmbient(song.cover);

  $('downloadCurrent').disabled = false;
  audio.src = `/api/stream?id=${encodeURIComponent(song.id)}`;
  audio.play().catch((err) => {
    toast('播放失败', err.message || '音源可能拒绝访问，试试直接下载', 'err');
  });
}

function markPlaying() {
  document.querySelectorAll('#list .row').forEach((row) => {
    const on = Number(row.dataset.index) === state.current;
    row.classList.toggle('playing', on);
    const idx = row.querySelector('.idx');
    if (!idx) return;
    if (on) {
      idx.innerHTML = '<div class="eq"><i></i><i></i><i></i></div>';
    } else if (idx.querySelector('.eq')) {
      idx.textContent = String(Number(row.dataset.index) + 1);
    }
  });
}

function setPlayIcon(playing) {
  const btn = $('playBtn');
  btn.querySelector('.i-play').style.display = playing ? 'none' : 'block';
  btn.querySelector('.i-pause').style.display = playing ? 'block' : 'none';
}

$('playBtn').addEventListener('click', () => {
  if (!audio.src) {
    if (state.results.length) playIndex(0);
    return;
  }
  if (audio.paused) audio.play(); else audio.pause();
});

audio.addEventListener('play', () => setPlayIcon(true));
audio.addEventListener('pause', () => setPlayIcon(false));
audio.addEventListener('loadedmetadata', () => {
  $('durTime').textContent = fmtTime(audio.duration);
});
audio.addEventListener('timeupdate', () => {
  $('curTime').textContent = fmtTime(audio.currentTime);
  if (audio.duration) {
    $('seek').value = String(Math.round((audio.currentTime / audio.duration) * 1000));
  }
});
audio.addEventListener('ended', () => next());
audio.addEventListener('error', () => {
  if (!audio.src) return;
  setPlayIcon(false);
  setStatus('播放出错：音源可能失效，重新搜索或直接下载试试', 'error');
});

$('seek').addEventListener('input', (e) => {
  if (!audio.duration) return;
  audio.currentTime = (Number(e.target.value) / 1000) * audio.duration;
});

$('vol').addEventListener('input', (e) => {
  audio.volume = Number(e.target.value) / 100;
  audio.muted = false;
  $('muteBtn').style.opacity = audio.volume === 0 ? '0.4' : '1';
});

$('muteBtn').addEventListener('click', () => {
  audio.muted = !audio.muted;
  $('muteBtn').style.opacity = audio.muted ? '0.4' : '1';
});

function next() {
  if (!state.results.length) return;
  playIndex(state.current < 0 ? 0 : (state.current + 1) % state.results.length);
}

function prev() {
  if (!state.results.length) return;
  playIndex(state.current <= 0 ? state.results.length - 1 : state.current - 1);
}

$('nextBtn').addEventListener('click', next);
$('prevBtn').addEventListener('click', prev);

$('downloadCurrent').addEventListener('click', () => {
  const song = state.results[state.current];
  if (song) download([song.id]);
});

/* ---------------------------------------------------------------- 下载 */

async function download(ids) {
  if (!ids.length) return;
  try {
    const { job } = await api('/api/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ids }),
    });
    toast('已开始下载', `${ids.length} 首 → ${state.cfg.download_dir}`, 'ok');
    pollJob(job);
  } catch (err) {
    toast('下载失败', err.message, 'err');
  }
}

async function pollJob(jobId) {
  const tick = async () => {
    let job;
    try {
      job = await api(`/api/job?id=${encodeURIComponent(jobId)}`);
    } catch (_) {
      return;
    }
    if (job.state !== 'done') {
      setTimeout(tick, 900);
      return;
    }
    if (job.files.length) {
      toast('下载完成', `${job.files.length} 个文件已保存到 ${job.dir}`, 'ok', 6000);
    }
    if (job.errors.length) {
      toast(`有 ${job.errors.length} 首失败`, job.errors[0], 'err', 7000);
    }
    if (!job.files.length && !job.errors.length) {
      toast('下载结束', '没有文件生成', 'err');
    }
  };
  tick();
}

$('downloadSelected').addEventListener('click', () => download([...state.selected]));

/* ---------------------------------------------------------------- 设置 */

function openSettings() {
  renderSettings();
  $('settingsModal').hidden = false;
}

$('settingsBtn').addEventListener('click', openSettings);
$('manageBtn').addEventListener('click', openSettings);
$('closeModal').addEventListener('click', () => { $('settingsModal').hidden = true; });
$('cancelBtn').addEventListener('click', () => { $('settingsModal').hidden = true; });
$('settingsModal').addEventListener('click', (e) => {
  if (e.target === $('settingsModal')) $('settingsModal').hidden = true;
});

async function saveConfig(patch) {
  try {
    state.cfg = await api('/api/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    });
    $('dirHint').textContent = `当前保存到：${state.cfg.download_dir}`;
    renderTags();
    return true;
  } catch (err) {
    toast('保存失败', err.message, 'err');
    return false;
  }
}

$('saveDir').addEventListener('click', async () => {
  const dir = $('dirInput').value.trim();
  if (!dir) return;
  if (await saveConfig({ download_dir: dir })) {
    toast('下载目录已更新', state.cfg.download_dir, 'ok');
  }
});

$('saveSources').addEventListener('click', async () => {
  const picked = [...document.querySelectorAll('#sourcesGrid input:checked')].map((c) => c.value);
  if (!picked.length) { toast('至少选一个音源', '', 'err'); return; }
  const size = Math.max(1, Math.min(50, Number($('sizeInput').value) || 6));
  const timeout = Math.max(3, Math.min(90, Number($('timeoutInput').value) || 25));
  if (await saveConfig({ sources: picked, size_per_source: size, source_timeout: timeout })) {
    highlightNav();
    setStatus(`已启用 ${picked.length} 个音源 · 每源 ${size} 条 · 单源限时 ${timeout}s`);
    $('settingsModal').hidden = true;
    toast('设置已保存', `${picked.length} 个音源 · 每源 ${size} 条 · 单源限时 ${timeout}s`, 'ok');
  }
});

/* 快捷键：空格播放/暂停，左右箭头切歌 */
document.addEventListener('keydown', (e) => {
  const tag = (e.target.tagName || '').toLowerCase();
  if (tag === 'input' || tag === 'textarea') return;
  if (e.code === 'Space') { e.preventDefault(); $('playBtn').click(); }
  else if (e.code === 'ArrowRight' && e.shiftKey) { e.preventDefault(); next(); }
  else if (e.code === 'ArrowLeft' && e.shiftKey) { e.preventDefault(); prev(); }
});

/* ---------------------------------------------------------------- 发现（推荐歌单） */

let recommendLoaded = false;

function fmtPlays(n) {
  if (!n) return '';
  if (n >= 100000000) return `${(n / 100000000).toFixed(1)} 亿`;
  if (n >= 10000) return `${(n / 10000).toFixed(1)} 万`;
  return String(n);
}

function showView(name) {
  const discover = name === 'discover';
  $('searchView').hidden = discover;
  $('listbar').hidden = discover;
  $('discoverView').hidden = !discover;
  $('discoverBtn').classList.toggle('active', discover);
  if (discover) { loadRecommend(); syncScrollbar(); }
}

function cardEl(item, canLoad) {
  const cover = coverUrl(item.cover);
  const bits = [];
  if (item.creator) bits.push(`<span>${esc(item.creator)}</span>`);
  if (item.tracks) bits.push('<span class="dot">·</span>', `<span>${esc(String(item.tracks))} 首</span>`);
  const plays = fmtPlays(item.plays);
  if (plays) bits.push('<span class="dot">·</span>', `<span>${plays}播放</span>`);

  const el = document.createElement('article');
  el.className = 'card';
  el.innerHTML = `
    <div class="card-cover">${cover ? `<img src="${cover}" alt="" loading="lazy">` : ''}</div>
    <div class="card-actions">
      <button type="button" data-act="load">${canLoad ? '载入播放器' : '平台打开'}</button>
      <button type="button" data-act="copy">复制命令</button>
    </div>
    <div class="card-body">
      <div class="card-name">${esc(clean(item.name))}</div>
      <div class="card-meta">${bits.join(' ')}</div>
    </div>`;

  const open = () => window.open(item.url, '_blank', 'noopener');
  el.addEventListener('click', () => (canLoad ? loadPlaylist(item) : open()));
  el.querySelector('[data-act="load"]').addEventListener('click', (e) => {
    e.stopPropagation();
    if (canLoad) loadPlaylist(item); else open();
  });
  el.querySelector('[data-act="copy"]').addEventListener('click', async (e) => {
    e.stopPropagation();
    const cmd = `musicdl.cmd -p "${item.url}" -m ${item.client}`;
    try {
      await navigator.clipboard.writeText(cmd);
      toast('命令已复制到剪贴板', cmd, 'ok', 6500);
    } catch (_) {
      toast('复制失败，手动复制', cmd, 'err', 9000);
    }
  });
  return el;
}

async function loadPlaylist(item) {
  showView('search');
  setStatus(`正在载入「${clean(item.name)}」的曲目…`, 'busy');
  state.results = [];
  state.selected.clear();
  state.current = -1;
  $('selectAll').checked = false;
  updateDownloadSelected();
  $('list').innerHTML = '';
  showSkeleton(5);
  try {
    const data = await api(`/api/playlist?source=${encodeURIComponent(item.client)}&id=${encodeURIComponent(item.id)}`);
    $('list').innerHTML = '';
    state.results = [];
    appendRows(data.tracks || []);
    setStatus(`「${clean(data.title) || clean(item.name)}」共 ${data.total} 首 · 点任意一首播放（首次需解析几秒）`);
    $('emptyState').hidden = true;
  } catch (err) {
    $('list').innerHTML = '';
    state.results = [];
    setStatus(err.message, 'error');
    updateEmpty('载入失败', err.message);
  }
}

async function loadRecommend(force = false) {
  if (recommendLoaded && !force) return;
  recommendLoaded = true;
  const body = $('discoverBody');
  body.innerHTML = '<div class="cards">'
    + Array.from({ length: 6 }, () => (
      '<div class="card"><div class="card-cover" style="background:linear-gradient(100deg,#15181f,#1e222c,#15181f)"></div>'
      + '<div class="card-body"><div class="card-name"></div></div></div>')).join('')
    + '</div>';
  try {
    const data = await api('/api/recommend?limit=9');
    body.innerHTML = '';
    const errs = Object.entries(data.errors || {});
    if (errs.length) {
      const p = document.createElement('p');
      p.className = 'rec-error';
      p.textContent = `部分平台取不到：${errs.map(([k, v]) => `${k}（${v}）`).join('；')}`;
      body.appendChild(p);
    }
    (data.groups || []).forEach((group) => {
      const sec = document.createElement('section');
      sec.className = 'rec-group';
      const title = document.createElement('h3');
      title.className = 'rec-group-title';
      title.textContent = group.source;
      const grid = document.createElement('div');
      grid.className = 'cards';
      group.items.forEach((it) => grid.appendChild(cardEl(it, group.canLoad)));
      sec.appendChild(title);
      sec.appendChild(grid);
      body.appendChild(sec);
    });
    if (!body.children.length) body.innerHTML = '<p class="rec-error">没有取到推荐歌单</p>';
  } catch (err) {
    body.innerHTML = `<p class="rec-error">加载失败：${esc(err.message)}</p>`;
    recommendLoaded = false;
  }
}

$('discoverBtn').addEventListener('click', () => showView('discover'));
$('refreshDiscover').addEventListener('click', () => {
  recommendLoaded = false;
  $('discoverBody').innerHTML = '';
  loadRecommend(true);
});

audio.volume = 0.85;
init();
