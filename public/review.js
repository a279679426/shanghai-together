(() => {
  const state = { board: null, decisions: {} };
  const $ = (id) => document.getElementById(id);
  const status = (msg) => { $('status').textContent = msg || ''; };

  function keyOf(row) {
    if (row.type === 'merge') return 'merge:' + (row.ids || []).slice().sort().join('|');
    return row.id;
  }

  function decisionMap(list) {
    const out = {};
    for (const row of list || []) out[keyOf(row)] = row;
    return out;
  }

  async function loadJson(url) {
    const res = await fetch(url, { cache: 'no-store' });
    if (!res.ok) throw new Error(url + ' HTTP ' + res.status);
    return res.json();
  }

  async function reload() {
    status('加载中…');
    try {
      let board;
      try {
        board = await loadJson('review-board.json');
      } catch {
        const report = await loadJson('collection-report.json');
        let decisions = [];
        try {
          const raw = await loadJson('review-decisions.json');
          decisions = raw.decisions || [];
        } catch { /* first run */ }
        board = {
          exportedAt: report.at,
          stats: report.stats || {},
          reviewQueue: report.reviewQueue || [],
          duplicateCandidates: report.duplicateCandidates || [],
          decisions,
        };
      }
      state.board = board;
      state.decisions = decisionMap(board.decisions);
      render();
      status('已加载 ' + (board.exportedAt || '当前报告'));
    } catch (err) {
      status('加载失败：' + err.message);
    }
  }

  function setDecision(row) {
    state.decisions[keyOf(row)] = { ...row, at: new Date().toISOString(), by: 'review-ui' };
    render();
  }

  function currentAction(id) {
    return state.decisions[id]?.action || '';
  }

  function renderStats() {
    const s = state.board?.stats || {};
    const decided = Object.keys(state.decisions).length;
    $('stats').innerHTML = [
      ['公开', s.published],
      ['待核验', (state.board?.reviewQueue || []).length],
      ['重复候选', (state.board?.duplicateCandidates || []).length],
      ['本机决策', decided],
      ['规范活动', s.canonicalEvents],
      ['场次', s.occurrences],
    ].map(([k, v]) => `<span>${k}：${v ?? '—'}</span>`).join('');
  }

  function renderQueue() {
    const box = $('queue');
    const rows = state.board?.reviewQueue || [];
    if (!rows.length) {
      box.innerHTML = '<div class="empty">当前没有待核验条目。</div>';
      return;
    }
    box.innerHTML = rows.map((e) => {
      const action = currentAction(e.id);
      return `<article class="item" data-id="${e.id}">
        <h3>${escapeHtml(e.name || e.id)}</h3>
        <div class="meta">
          <span>${escapeHtml(e.source || '')}</span>
          <span>${escapeHtml(e.start || '时间待核')}</span>
          <span>${escapeHtml(e.location || '')}</span>
          ${action ? `<span>本机：${escapeHtml(action)}</span>` : ''}
        </div>
        <div class="issues">${(e.issues || []).map((x) => `<code>${escapeHtml(x)}</code>`).join('')}</div>
        <p class="note"><a href="${escapeAttr(e.url || '#')}" target="_blank" rel="noopener">查看原文</a> · ${escapeHtml(e.id)}</p>
        <div class="card-actions">
          <button class="approve" data-act="approve">通过</button>
          <button class="hold" data-act="hold">暂挂</button>
          <button class="reject" data-act="reject">拒绝</button>
        </div>
      </article>`;
    }).join('');
    box.querySelectorAll('button[data-act]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const id = btn.closest('[data-id]').dataset.id;
        setDecision({ id, action: btn.dataset.act });
      });
    });
  }

  function renderDups() {
    const box = $('dups');
    const rows = state.board?.duplicateCandidates || [];
    if (!rows.length) {
      box.innerHTML = '<div class="empty">暂无跨源重复候选。</div>';
      return;
    }
    box.innerHTML = rows.map((d) => {
      const ids = [d.a, d.b];
      const key = 'merge:' + ids.slice().sort().join('|');
      const action = state.decisions[key]?.action || d.decision || 'manual_review';
      return `<article class="item dup">
        <h3>${escapeHtml((d.names || []).join('  ↔  '))}</h3>
        <div class="meta">
          <span>相似度 ${d.title_similarity}</span>
          <span>${escapeHtml((d.sources || []).join(' / '))}</span>
          <span>${escapeHtml(d.start || '')}</span>
          <span>状态：${escapeHtml(action)}</span>
        </div>
        <p class="note">${escapeHtml(d.location || '')}</p>
        <div class="card-actions">
          <button class="approve" data-merge="${ids.join(',')}" data-keep="${d.a}">合并保留左侧</button>
          <button class="approve" data-merge="${ids.join(',')}" data-keep="${d.b}">合并保留右侧</button>
          <button class="hold" data-unmerge="${ids.join(',')}">取消合并</button>
        </div>
      </article>`;
    }).join('');
    box.querySelectorAll('[data-merge]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const ids = btn.dataset.merge.split(',');
        setDecision({ type: 'merge', ids, canonicalId: btn.dataset.keep, action: 'merge' });
      });
    });
    box.querySelectorAll('[data-unmerge]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const ids = btn.dataset.unmerge.split(',');
        setDecision({ type: 'merge', ids, action: 'unmerge' });
      });
    });
  }

  function render() {
    renderStats();
    renderQueue();
    renderDups();
  }

  function download() {
    const payload = {
      updatedAt: new Date().toISOString(),
      decisions: Object.values(state.decisions),
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'review-decisions.json';
    a.click();
    URL.revokeObjectURL(a.href);
    status('已下载 review-decisions.json，请放到 public/ 后执行 collect.py run 重发布。');
  }

  async function syncApi() {
    const api = (new URLSearchParams(location.search).get('api')) || 'http://127.0.0.1:8787';
    status('正在同步到 ' + api + ' …');
    try {
      const health = await fetch(api + '/health');
      if (!health.ok) throw new Error('API 不可用');
      const res = await fetch(api + '/decisions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ decisions: Object.values(state.decisions) }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || '同步失败');
      status('已写入 decisions 并触发重发布（' + (data.saved || 0) + ' 条）');
      await reload();
    } catch (err) {
      status('本机 API 同步失败：' + err.message + '。可先运行 collect.py serve-review，或改用下载覆盖文件。');
    }
  }

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function escapeAttr(value) {
    return escapeHtml(value).replace(/`/g, '');
  }

  $('reload').addEventListener('click', reload);
  $('download').addEventListener('click', download);
  $('sync-api').addEventListener('click', syncApi);
  $('clear').addEventListener('click', () => { state.decisions = {}; render(); status('已清空本机会话决策（未改磁盘文件）'); });
  $('import').addEventListener('change', async (ev) => {
    const file = ev.target.files?.[0];
    if (!file) return;
    try {
      const data = JSON.parse(await file.text());
      state.decisions = decisionMap(data.decisions || data);
      render();
      status('已导入 ' + Object.keys(state.decisions).length + ' 条决策');
    } catch (err) {
      status('导入失败：' + err.message);
    }
  });

  reload();
})();
