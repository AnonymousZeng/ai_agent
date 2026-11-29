/** 右侧工作区：知识库（混合检索+URL入库）、健康趋势（SVG图表）、记忆中心、多模型设置 */
import { api, closeModal, esc, openModal, toast } from './api.js';
import { store } from './state.js';

const TIER_META = {
  strong: ['深度思考（Strong）', '复杂规划、深度问答、投资与学习陪练'],
  fast: ['快速处理（Fast）', '日常摘要、记忆提炼、轻量整理（留空自动回退 Strong）'],
  vision: ['视觉多模态（Vision）', '后续用于截图、书摘与报告解析（可选）'],
  embedding: ['向量语义检索（Embedding）', '开启后与 FTS5 组成混合语义检索（可选）'],
};

export function renderWorkspaceHTML() {
  const tabs = [
    ['knowledge', '知识库'],
    ['health', '健康'],
    ['memory', '记忆'],
    ['settings', '设置'],
  ];
  let content = '';
  if (store.wsTab === 'knowledge') content = renderKnowledgePane();
  else if (store.wsTab === 'health') content = renderHealthPane();
  else if (store.wsTab === 'memory') content = renderMemoryPane();
  else content = renderSettingsPane();

  return `
    <div class="ws-tabs">
      ${tabs.map(([k, label]) => `<button type="button" class="${store.wsTab === k ? 'on' : ''}" data-ws-tab="${k}">${label}</button>`).join('')}
    </div>
    <div class="ws-body">${content}</div>
  `;
}

function renderKnowledgePane() {
  const docs = store.docs || [];
  const hitsHTML = store.searchHits
    ? `<div class="stack">
        <div class="row">
          <strong style="font-size:13px">混合检索结果（${store.searchHits.length}）</strong>
          <button type="button" class="btn sm" id="clearKbSearch">清除</button>
        </div>
        ${
          store.searchHits.length
            ? store.searchHits
                .map(
                  (h) => `<div class="card">
                    <div class="row">
                      <span class="card-title">${esc(h.title)}</span>
                      <span class="badge">${esc((h.match_modes || []).join('+'))}</span>
                    </div>
                    <p class="sub">${esc(h.content.slice(0, 140))}…</p>
                    <div class="wrap" style="margin-top:8px">
                      <button type="button" class="btn sm" data-open-doc="${h.doc_id}">查看全文</button>
                      <button type="button" class="btn sm" data-ask-doc="${esc(h.title)}">围绕它提问</button>
                    </div>
                  </div>`
                )
                .join('')
            : '<div class="sub">没有匹配的资料片段。</div>'
        }
      </div>`
    : '';

  return `
    <div class="row">
      <h3>个人知识库</h3>
      <div class="wrap">
        <button type="button" class="btn sm primary" id="openNewNote">＋ 笔记</button>
        <button type="button" class="btn sm" id="openIngestUrl">＋ 抓网页</button>
      </div>
    </div>
    <form id="kbSearchForm" class="row">
      <input id="kbSearchInput" type="search" placeholder="关键词或自然语言语义检索…" />
      <button type="submit" class="btn sm primary" style="white-space:nowrap">检索</button>
    </form>
    ${hitsHTML}
    <div class="stack">
      <div class="sub">最近沉淀（${docs.length} 篇）</div>
      ${
        docs.length
          ? docs
              .map(
                (d) => `<div class="card">
                  <div class="row">
                    <div class="card-title">${esc(d.title)}</div>
                    <span class="badge">${d.source_type === 'url' ? '网页' : '笔记'}</span>
                  </div>
                  <p class="sub">${esc(d.summary || '')}</p>
                  <div class="row" style="margin-top:8px">
                    <span class="sub" style="font-size:12px">${esc(d.tags || '')}</span>
                    <div class="wrap">
                      <button type="button" class="btn sm" data-open-doc="${d.id}">查看</button>
                      <button type="button" class="btn sm" data-edit-doc="${d.id}">编辑</button>
                      <button type="button" class="btn sm danger" data-del-doc="${d.id}">删除</button>
                    </div>
                  </div>
                </div>`
              )
              .join('')
          : '<div class="card sub">还没有保存资料。点击右上角「＋ 笔记」或「＋ 抓网页」，或在聊天里直接丢链接给我。</div>'
      }
    </div>
  `;
}

function renderHealthPane() {
  const a = store.healthAnalytics;
  const logs = store.healthLogs || [];
  const chartHTML = a ? renderHealthSVG(a.series || []) : '';

  return `
    <div class="row">
      <h3>健康与习惯</h3>
      <div class="wrap">
        <button type="button" class="btn sm ${store.healthDays === 14 ? 'primary' : ''}" data-hdays="14">14天</button>
        <button type="button" class="btn sm ${store.healthDays === 30 ? 'primary' : ''}" data-hdays="30">30天</button>
        <button type="button" class="btn sm primary" id="openHealthForm">＋ 记录</button>
      </div>
    </div>
    <div class="grid2">
      <div class="stat-box">
        <div class="sub">近 7 天平均睡眠</div>
        <div class="stat-val">${a?.avg_sleep_7d != null ? a.avg_sleep_7d + ' h' : '—'}</div>
      </div>
      <div class="stat-box">
        <div class="sub">近 7 天平均精力</div>
        <div class="stat-val">${a?.avg_energy_7d != null ? a.avg_energy_7d + ' / 5' : '—'}</div>
      </div>
    </div>
    ${(a?.insights || []).map((t) => `<div class="insight-pill">${esc(t)}</div>`).join('')}
    ${chartHTML}
    <div class="stack">
      <div class="sub">最近记录（也可直接在聊天里说“睡了7.5h，精力4分”）</div>
      ${
        logs.length
          ? logs
              .slice(0, 15)
              .map(
                (l) => `<div class="card">
                  <div class="row">
                    <strong>${esc(l.day)}</strong>
                    <span class="sub">${[
                      l.sleep_hours != null ? `睡眠 ${l.sleep_hours}h` : '',
                      l.energy != null ? `精力 ${l.energy}/5` : '',
                      l.mood || '',
                    ]
                      .filter(Boolean)
                      .join(' · ')}</span>
                  </div>
                  ${l.habits?.length ? `<div class="wrap" style="margin-top:6px">${l.habits.map((h) => `<span class="badge">${esc(h)}</span>`).join('')}</div>` : ''}
                  ${l.note ? `<p class="sub" style="margin-top:6px">${esc(l.note)}</p>` : ''}
                  <div class="row" style="margin-top:8px;justify-content:flex-end">
                    <button type="button" class="btn sm danger" data-del-health="${l.id}">删除</button>
                  </div>
                </div>`
              )
              .join('')
          : '<div class="card sub">还没有健康记录。</div>'
      }
    </div>
  `;
}

function renderHealthSVG(series) {
  if (!series.length) return '';
  const w = 340, h = 115, padX = 14, padY = 14;
  const step = (w - padX * 2) / Math.max(1, series.length);
  const bars = series
    .map((d, i) => {
      if (d.sleep_hours == null) return '';
      const barH = Math.min(1, d.sleep_hours / 10) * (h - padY * 2);
      const x = padX + i * step + 2;
      const y = h - padY - barH;
      return `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(4, step - 4).toFixed(1)}" height="${barH.toFixed(1)}" rx="3" fill="#cfe0c6"><title>${d.day}: 睡眠 ${d.sleep_hours}h</title></rect>`;
    })
    .join('');

  const pts = series
    .map((d, i) => {
      if (d.energy == null) return null;
      const x = padX + i * step + step / 2;
      const y = h - padY - ((d.energy - 1) / 4) * (h - padY * 2 - 6) - 3;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .filter(Boolean);
  const polyline = pts.length > 1 ? `<polyline fill="none" stroke="#235745" stroke-width="2" points="${pts.join(' ')}"/>` : '';
  const dots = pts
    .map((p) => {
      const [x, y] = p.split(',');
      return `<circle cx="${x}" cy="${y}" r="3" fill="#235745"/>`;
    })
    .join('');

  return `<div class="card">
    <div class="row" style="margin-bottom:6px">
      <span class="sub" style="font-size:12px">浅绿柱：睡眠时长 · 深绿线：精力(1-5)</span>
    </div>
    <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;display:block">${bars}${polyline}${dots}</svg>
  </div>`;
}

function renderMemoryPane() {
  const items = store.memories || [];
  const kinds = store.memoryKinds || {};
  return `
    <div class="row">
      <h3>长期个人记忆</h3>
      <button type="button" class="btn sm primary" id="openNewMemory">＋ 添加</button>
    </div>
    <p class="sub">所有记忆完全透明可控，会在对话中自动注入，让助手越来越懂你的习惯、目标与原则。</p>
    <div class="stack">
      ${
        items.length
          ? items
              .map(
                (m) => `<div class="card">
                  <div class="row">
                    <span class="badge ${m.pinned ? '' : ''}">${m.pinned ? '★ ' : ''}${esc(kinds[m.kind] || m.kind)}</span>
                    <div class="wrap">
                      <button type="button" class="btn sm" data-pin-mem="${m.id}" data-pinned="${m.pinned ? 1 : 0}">${m.pinned ? '取消置顶' : '置顶'}</button>
                      <button type="button" class="btn sm danger" data-del-mem="${m.id}">删除</button>
                    </div>
                  </div>
                  <p style="margin-top:8px;font-size:14px">${esc(m.content)}</p>
                </div>`
              )
              .join('')
          : '<div class="card sub">尚无长期记忆。对话中表达偏好或目标后会自动提炼，也可点击右上角手动添加。</div>'
      }
    </div>
  `;
}

function renderSettingsPane() {
  const ms = store.modelSettings;
  const profiles = ms?.profiles || [];
  const presets = ms?.presets || {};
  const presetNames = Object.keys(presets);

  return `
    <h3>多模型分层配置</h3>
    <p class="sub">兼容 OpenAI 接口格式（DeepSeek / 百炼 / OpenAI / Gemini / 本地 Ollama）。密钥仅保存在服务端数据库。</p>
    <div class="stack">
      ${profiles
        .map((p) => {
          const [title, desc] = TIER_META[p.tier] || [p.tier, ''];
          return `<form class="card model-form" data-tier="${esc(p.tier)}">
            <div class="row">
              <strong>${esc(title)}</strong>
              <span class="badge ${p.enabled && p.model ? '' : 'warn'}">${p.enabled && p.model ? '已启用' : '未配置'}</span>
            </div>
            <p class="sub" style="margin-top:4px">${esc(desc)}</p>
            <label>供应商预设</label>
            <select name="provider" data-preset-tier="${esc(p.tier)}">
              ${presetNames.map((n) => `<option value="${esc(n)}" ${p.provider === n ? 'selected' : ''}>${esc(n)}</option>`).join('')}
            </select>
            <label>接口 Base URL</label>
            <input name="base_url" value="${esc(p.base_url)}" placeholder="https://.../v1" required />
            <label>模型 ID</label>
            <input name="model" value="${esc(p.model)}" placeholder="例如 deepseek-chat / qwen-max" required />
            <label>API Key${p.has_key ? '（已保存，留空保留原密钥）' : ''}</label>
            <input name="api_key" type="password" autocomplete="new-password" placeholder="${p.has_key ? '留空保留原密钥' : '本机 Ollama 可留空'}" />
            <div class="wrap" style="margin-top:12px">
              <button type="submit" class="btn sm primary">保存</button>
              ${p.model ? `<button type="button" class="btn sm" data-test-tier="${esc(p.tier)}">测试连接</button><button type="button" class="btn sm danger" data-clear-tier="${esc(p.tier)}">清除</button>` : ''}
            </div>
          </form>`;
        })
        .join('')}
    </div>
    <div class="card stack">
      <strong>账号安全</strong>
      <div class="wrap">
        <button type="button" class="btn sm" id="openChangePw">修改密码</button>
        <button type="button" class="btn sm" id="logoutOthers">退出其他设备</button>
        <button type="button" class="btn sm danger" id="logoutBtn">退出登录</button>
      </div>
    </div>
  `;
}

export function openNewNoteModal(doc = null, onSaved) {
  openModal(
    doc ? '编辑知识资料' : '保存知识笔记',
    `<form id="noteForm" class="stack">
      <label>标题</label>
      <input id="noteTitle" required maxlength="120" value="${esc(doc?.title || '')}" />
      <label>关键词标签（空格分隔，留空可由 AI 自动提炼）</label>
      <input id="noteTags" maxlength="160" value="${esc(doc?.tags || '')}" placeholder="例如：价值投资 安全边际 读书笔记" />
      <label>正文（支持 Markdown / 长文）</label>
      <textarea id="noteContent" required style="min-height:180px">${esc(doc?.raw_content || '')}</textarea>
      <div class="row" style="justify-content:flex-end">
        <button type="submit" class="btn primary">保存并建立索引</button>
      </div>
    </form>`
  );
  document.getElementById('noteForm').onsubmit = async (e) => {
    e.preventDefault();
    const body = {
      title: document.getElementById('noteTitle').value,
      tags: document.getElementById('noteTags').value,
      content: document.getElementById('noteContent').value,
    };
    try {
      if (doc) await api(`/knowledge/docs/${doc.id}`, { method: 'PUT', body });
      else await api('/knowledge/docs', { method: 'POST', body });
      closeModal();
      toast('资料已保存并更新索引');
      await onSaved();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openIngestUrlModal(onSaved) {
  openModal(
    '抓取网页沉淀到知识库',
    `<form id="urlForm" class="stack">
      <label>公开网页地址</label>
      <input id="ingestUrl" type="url" required placeholder="https://..." />
      <label>可选标签</label>
      <input id="ingestTags" maxlength="160" placeholder="例如：AI 研报 架构" />
      <p class="sub">自动抽取正文、分段建索引，并生成摘要与语义向量（若已配置 Embedding 模型）。</p>
      <div class="row" style="justify-content:flex-end">
        <button type="submit" class="btn primary">抓取并入库</button>
      </div>
    </form>`
  );
  document.getElementById('urlForm').onsubmit = async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector('button[type=submit]');
    btn.disabled = true;
    btn.textContent = '抓取中…';
    try {
      await api('/knowledge/ingest-url', {
        method: 'POST',
        body: { url: document.getElementById('ingestUrl').value, tags: document.getElementById('ingestTags').value },
      });
      closeModal();
      toast('网页已沉淀至知识库');
      await onSaved();
    } catch (err) {
      toast(err.message);
      btn.disabled = false;
      btn.textContent = '抓取并入库';
    }
  };
}

export function openHealthModal(onSaved) {
  const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  openModal(
    '记录健康与习惯',
    `<form id="healthForm" class="stack">
      <label>日期</label>
      <input id="hDay" type="date" value="${today}" max="${today}" required />
      <div class="grid2">
        <div>
          <label>睡眠（小时）</label>
          <input id="hSleep" type="number" min="0" max="24" step="0.1" placeholder="如 7.5" />
        </div>
        <div>
          <label>精力评分（1-5）</label>
          <select id="hEnergy">
            <option value="">暂不填</option>
            <option value="1">1 · 很疲惫</option>
            <option value="2">2 · 偏低</option>
            <option value="3">3 · 一般</option>
            <option value="4">4 · 充沛</option>
            <option value="5">5 · 极佳</option>
          </select>
        </div>
      </div>
      <label>今日完成习惯（空格或逗号分隔）</label>
      <input id="hHabits" placeholder="例如：跑步 冥想 阅读" />
      <label>日常感受</label>
      <textarea id="hNote" placeholder="记录今天的状态、饮食或运动感受…"></textarea>
      <div class="row" style="justify-content:flex-end">
        <button type="submit" class="btn primary">保存记录</button>
      </div>
    </form>`
  );
  document.getElementById('healthForm').onsubmit = async (e) => {
    e.preventDefault();
    const sleepVal = document.getElementById('hSleep').value;
    const energyVal = document.getElementById('hEnergy').value;
    const habitsRaw = document.getElementById('hHabits').value.trim();
    const habits = habitsRaw ? habitsRaw.split(/[\s,，、]+/).filter(Boolean) : [];
    try {
      await api('/health/logs', {
        method: 'POST',
        body: {
          day: document.getElementById('hDay').value,
          sleep_hours: sleepVal === '' ? null : Number(sleepVal),
          energy: energyVal === '' ? null : Number(energyVal),
          habits,
          note: document.getElementById('hNote').value,
        },
      });
      closeModal();
      toast('健康状态已记录');
      await onSaved();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openNewMemoryModal(onSaved) {
  openModal(
    '添加长期个人记忆',
    `<form id="memForm" class="stack">
      <label>记忆类型</label>
      <select id="memKind">
        <option value="preference">偏好习惯</option>
        <option value="fact">背景事实</option>
        <option value="goal">阶段目标</option>
        <option value="principle">个人原则</option>
      </select>
      <label>内容</label>
      <textarea id="memContent" required maxlength="500" placeholder="例如：回答问题优先给结论再展开；投资决策必须写明证伪条件。"></textarea>
      <label style="display:flex;align-items:center;gap:8px;font-weight:500">
        <input id="memPinned" type="checkbox" style="width:16px;height:16px" /> 置顶（始终优先注入对话）
      </label>
      <div class="row" style="justify-content:flex-end">
        <button type="submit" class="btn primary">保存记忆</button>
      </div>
    </form>`
  );
  document.getElementById('memForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api('/memory', {
        method: 'POST',
        body: {
          kind: document.getElementById('memKind').value,
          content: document.getElementById('memContent').value,
          pinned: document.getElementById('memPinned').checked,
        },
      });
      closeModal();
      toast('长期记忆已添加');
      await onSaved();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openChangePasswordModal() {
  openModal(
    '修改密码',
    `<form id="pwForm" class="stack">
      <label>原密码</label>
      <input id="oldPw" type="password" required minlength="8" />
      <label>新密码（至少 8 位）</label>
      <input id="newPw" type="password" required minlength="8" />
      <p class="sub">修改密码后将自动退出其他所有已登录设备。</p>
      <div class="row" style="justify-content:flex-end">
        <button type="submit" class="btn primary">确认修改</button>
      </div>
    </form>`
  );
  document.getElementById('pwForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api('/auth/password', {
        method: 'POST',
        body: { old_password: document.getElementById('oldPw').value, new_password: document.getElementById('newPw').value },
      });
      closeModal();
      toast('密码已更新');
    } catch (err) {
      toast(err.message);
    }
  };
}
