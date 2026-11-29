/** 应用引导、鉴权、全局事件协调与响应式布局 */
import { api, closeModal, esc, toast } from './api.js';
import { openDocPreview, renderChatHTML, scrollToBottom, sendChatMessage } from './chat.js';
import { store } from './state.js';
import {
  openChangePasswordModal,
  openHealthModal,
  openIngestUrlModal,
  openNewMemoryModal,
  openNewNoteModal,
  renderWorkspaceHTML,
} from './workspace.js';

document.getElementById('modalClose').onclick = closeModal;

async function boot() {
  try {
    const status = await api('/auth/status');
    store.initialized = status.initialized;
    store.user = status.user;
    store.hasModel = status.has_model;
    if (!store.user) {
      renderAuth();
      return;
    }
    await loadAllData();
    renderAll();
  } catch (err) {
    document.getElementById('app').innerHTML = `<div class="boot">连接服务失败：${esc(err.message)}</div>`;
  }
}

function renderAuth() {
  const isSetup = !store.initialized;
  document.getElementById('app').innerHTML = `
    <div class="auth-wrap">
      <div class="auth-card">
        <div class="brand-row"><span class="brand-mark">合</span><span>合家 AI</span></div>
        <h1>${isSetup ? '创建你的个人助手' : '欢迎回来'}</h1>
        <p class="sub">${
          isSetup
            ? '设置一个本地账号，数据与长期记忆完全保存在你自己的数据库中。'
            : '登录后继续你的对话、知识库与个人记忆。'
        }</p>
        <form id="authForm" class="stack">
          <div>
            <label for="authName">你的称呼</label>
            <input id="authName" required maxlength="32" autocomplete="username" placeholder="例如：阿明" />
          </div>
          <div>
            <label for="authPw">密码（至少 8 位）</label>
            <input id="authPw" type="password" required minlength="8" maxlength="150" autocomplete="${isSetup ? 'new-password' : 'current-password'}" />
          </div>
          <div class="error-text" id="authError"></div>
          <button type="submit" class="btn primary" style="width:100%;padding:11px">${isSetup ? '初始化并进入' : '登录'}</button>
        </form>
      </div>
    </div>
  `;
  document.getElementById('authForm').onsubmit = async (e) => {
    e.preventDefault();
    const errEl = document.getElementById('authError');
    errEl.textContent = '';
    try {
      const res = await api(isSetup ? '/auth/setup' : '/auth/login', {
        method: 'POST',
        body: {
          name: document.getElementById('authName').value,
          password: document.getElementById('authPw').value,
        },
      });
      store.user = res.user;
      store.initialized = true;
      await loadAllData();
      renderAll();
    } catch (err) {
      errEl.textContent = err.message;
    }
  };
}

async function loadAllData() {
  const [sessRes, docsRes, healthAnalytics, healthLogs, memRes, modelRes] = await Promise.all([
    api('/chat/sessions'),
    api('/knowledge/docs'),
    api(`/health/analytics?days=${store.healthDays}`),
    api('/health/logs'),
    api('/memory'),
    api('/settings/models'),
  ]);
  store.sessions = sessRes.sessions || [];
  store.docs = docsRes.docs || [];
  store.healthAnalytics = healthAnalytics;
  store.healthLogs = healthLogs.logs || [];
  store.memories = memRes.memories || [];
  store.memoryKinds = memRes.kinds || {};
  store.modelSettings = modelRes;
  store.hasModel = (modelRes.profiles || []).some((p) => (p.tier === 'strong' || p.tier === 'fast') && p.enabled && p.model);

  if (store.sessions.length && !store.activeSessionId) {
    store.activeSessionId = store.sessions[0].id;
    await loadSessionMessages(store.activeSessionId);
  }
}

async function refreshWorkspace() {
  const [docsRes, healthAnalytics, healthLogs, memRes, modelRes] = await Promise.all([
    api('/knowledge/docs'),
    api(`/health/analytics?days=${store.healthDays}`),
    api('/health/logs'),
    api('/memory'),
    api('/settings/models'),
  ]);
  store.docs = docsRes.docs || [];
  store.healthAnalytics = healthAnalytics;
  store.healthLogs = healthLogs.logs || [];
  store.memories = memRes.memories || [];
  store.memoryKinds = memRes.kinds || {};
  store.modelSettings = modelRes;
  store.hasModel = (modelRes.profiles || []).some((p) => (p.tier === 'strong' || p.tier === 'fast') && p.enabled && p.model);
}

async function loadSessionMessages(sessionId) {
  const res = await api(`/chat/sessions/${sessionId}/messages`);
  store.messages = res.messages || [];
}

function renderSidebarHTML() {
  return `
    <div class="sidebar-head">
      <div class="brand-row"><span class="brand-mark">合</span><span>合家 AI</span></div>
      <button type="button" class="btn sm primary" id="newChatBtn">＋ 新对话</button>
    </div>
    <div class="session-list">
      ${
        store.sessions.length
          ? store.sessions
              .map(
                (s) => `<div class="session-item ${s.id === store.activeSessionId ? 'active' : ''}" data-select-sess="${s.id}">
                  <span class="session-title">${esc(s.title)}</span>
                  <button type="button" class="icon-btn" data-del-sess="${s.id}" aria-label="删除会话" style="font-size:14px">×</button>
                </div>`
              )
              .join('')
          : '<div class="sub" style="padding:12px">点击「＋ 新对话」开始交流</div>'
      }
    </div>
    <div class="sidebar-foot">
      <span>${esc(store.user?.name || '')}</span>
      <span class="badge ${store.hasModel ? '' : 'warn'}">${store.hasModel ? 'AI 就绪' : '待配模型'}</span>
    </div>
  `;
}

function renderAll() {
  document.getElementById('app').innerHTML = `
    <div class="shell">
      <aside class="sidebar ${store.sidebarOpen ? 'open' : ''}" id="sidebar">${renderSidebarHTML()}</aside>
      <main class="chat-stage ${store.mobilePane !== 'chat' ? 'mobile-hidden' : ''}" id="chatStage">${renderChatHTML()}</main>
      <section class="workspace ${store.mobilePane !== 'workspace' ? 'mobile-hidden' : ''}" id="workspace">${renderWorkspaceHTML()}</section>
      <nav class="mobile-nav">
        <button type="button" class="${store.mobilePane === 'chat' ? 'on' : ''}" data-mob="chat">对话</button>
        <button type="button" class="${store.mobilePane === 'workspace' && store.wsTab === 'knowledge' ? 'on' : ''}" data-mob="knowledge">知识</button>
        <button type="button" class="${store.mobilePane === 'workspace' && store.wsTab === 'health' ? 'on' : ''}" data-mob="health">健康</button>
        <button type="button" class="${store.mobilePane === 'workspace' && store.wsTab === 'memory' ? 'on' : ''}" data-mob="memory">记忆</button>
        <button type="button" class="${store.mobilePane === 'workspace' && store.wsTab === 'settings' ? 'on' : ''}" data-mob="settings">设置</button>
      </nav>
    </div>
  `;
  bindEvents();
}

function renderChatOnly() {
  const el = document.getElementById('chatStage');
  if (!el) return;
  const inputVal = document.getElementById('chatInput')?.value || '';
  el.innerHTML = renderChatHTML();
  const nextInput = document.getElementById('chatInput');
  if (nextInput && inputVal) nextInput.value = inputVal;
  bindChatEvents();
}

const hooks = { renderAll, renderChatOnly, refreshWorkspace };

function bindChatEvents() {
  const form = document.getElementById('chatForm');
  const input = document.getElementById('chatInput');
  if (form && input) {
    form.onsubmit = (e) => {
      e.preventDefault();
      const val = input.value;
      input.value = '';
      sendChatMessage(val, hooks);
    };
    input.onkeydown = (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        form.requestSubmit();
      }
    };
  }
  const toggleBtn = document.getElementById('toggleSidebar');
  if (toggleBtn) {
    toggleBtn.onclick = () => {
      store.sidebarOpen = !store.sidebarOpen;
      document.getElementById('sidebar')?.classList.toggle('open', store.sidebarOpen);
    };
  }
}

function bindEvents() {
  bindChatEvents();

  const newChatBtn = document.getElementById('newChatBtn');
  if (newChatBtn) {
    newChatBtn.onclick = async () => {
      const res = await api('/chat/sessions', { method: 'POST', body: { title: '新对话' } });
      store.sessions.unshift(res.session);
      store.activeSessionId = res.session.id;
      store.messages = [];
      store.sidebarOpen = false;
      store.mobilePane = 'chat';
      renderAll();
    };
  }

  const kbSearchForm = document.getElementById('kbSearchForm');
  if (kbSearchForm) {
    kbSearchForm.onsubmit = async (e) => {
      e.preventDefault();
      const q = document.getElementById('kbSearchInput').value.trim();
      if (!q) return;
      try {
        const res = await api('/knowledge/search', { method: 'POST', body: { query: q, limit: 6 } });
        store.searchHits = res.hits || [];
        renderAll();
      } catch (err) {
        toast(err.message);
      }
    };
  }

  document.querySelectorAll('.model-form').forEach((form) => {
    const tier = form.dataset.tier;
    const presetSel = form.querySelector('select[name="provider"]');
    presetSel.onchange = () => {
      const preset = store.modelSettings?.presets?.[presetSel.value];
      if (!preset) return;
      form.querySelector('input[name="base_url"]').value = preset.base_url || '';
      const defModel = preset['default_' + tier] || preset.default_strong || '';
      if (defModel) form.querySelector('input[name="model"]').value = defModel;
    };
    form.onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(form);
      try {
        store.modelSettings = await api(`/settings/models/${tier}`, {
          method: 'PUT',
          body: {
            provider: fd.get('provider'),
            base_url: fd.get('base_url'),
            model: fd.get('model'),
            api_key: fd.get('api_key'),
            enabled: true,
          },
        });
        await refreshWorkspace();
        toast(`${tier} 模型配置已保存`);
        renderAll();
      } catch (err) {
        toast(err.message);
      }
    };
  });
}

document.addEventListener('click', async (e) => {
  const target = e.target.closest('button, [data-select-sess]');
  if (!target) return;

  if (target.dataset.delSess) {
    e.stopPropagation();
    const sid = Number(target.dataset.delSess);
    await api(`/chat/sessions/${sid}`, { method: 'DELETE' });
    store.sessions = store.sessions.filter((s) => s.id !== sid);
    if (store.activeSessionId === sid) {
      store.activeSessionId = store.sessions[0]?.id || null;
      store.messages = store.activeSessionId ? (await api(`/chat/sessions/${store.activeSessionId}/messages`)).messages : [];
    }
    renderAll();
    return;
  }

  if (target.dataset.selectSess) {
    const sid = Number(target.dataset.selectSess);
    store.activeSessionId = sid;
    store.sidebarOpen = false;
    store.mobilePane = 'chat';
    await loadSessionMessages(sid);
    renderAll();
    scrollToBottom();
    return;
  }

  if (target.dataset.tier) {
    store.tier = target.dataset.tier;
    renderChatOnly();
    return;
  }

  if (target.dataset.prompt) {
    sendChatMessage(target.dataset.prompt, hooks);
    return;
  }

  if (target.dataset.wsTab) {
    store.wsTab = target.dataset.wsTab;
    renderAll();
    return;
  }

  if (target.dataset.mob) {
    const m = target.dataset.mob;
    if (m === 'chat') store.mobilePane = 'chat';
    else {
      store.mobilePane = 'workspace';
      store.wsTab = m;
    }
    store.sidebarOpen = false;
    renderAll();
    return;
  }

  if (target.dataset.openDoc) {
    await openDocPreview(Number(target.dataset.openDoc));
    return;
  }

  if (target.dataset.askDoc) {
    store.mobilePane = 'chat';
    renderAll();
    sendChatMessage(`请结合我的知识库资料《${target.dataset.askDoc}》，提炼最关键的 3 个要点和可执行建议。`, hooks);
    return;
  }

  if (target.dataset.editDoc) {
    const { doc } = await api(`/knowledge/docs/${target.dataset.editDoc}`);
    openNewNoteModal(doc, async () => {
      await refreshWorkspace();
      renderAll();
    });
    return;
  }

  if (target.dataset.delDoc) {
    if (!confirm('确认删除这篇知识资料？')) return;
    await api(`/knowledge/docs/${target.dataset.delDoc}`, { method: 'DELETE' });
    await refreshWorkspace();
    toast('资料已删除');
    renderAll();
    return;
  }

  if (target.id === 'clearKbSearch') {
    store.searchHits = null;
    renderAll();
    return;
  }

  if (target.id === 'openNewNote') {
    openNewNoteModal(null, async () => {
      await refreshWorkspace();
      renderAll();
    });
    return;
  }

  if (target.id === 'openIngestUrl') {
    openIngestUrlModal(async () => {
      await refreshWorkspace();
      renderAll();
    });
    return;
  }

  if (target.id === 'openHealthForm') {
    openHealthModal(async () => {
      await refreshWorkspace();
      renderAll();
    });
    return;
  }

  if (target.dataset.hdays) {
    store.healthDays = Number(target.dataset.hdays);
    await refreshWorkspace();
    renderAll();
    return;
  }

  if (target.dataset.delHealth) {
    await api(`/health/logs/${target.dataset.delHealth}`, { method: 'DELETE' });
    await refreshWorkspace();
    toast('记录已删除');
    renderAll();
    return;
  }

  if (target.id === 'openNewMemory') {
    openNewMemoryModal(async () => {
      await refreshWorkspace();
      renderAll();
    });
    return;
  }

  if (target.dataset.pinMem) {
    const mid = Number(target.dataset.pinMem);
    const pinned = target.dataset.pinned !== '1';
    await api(`/memory/${mid}`, { method: 'PUT', body: { pinned } });
    await refreshWorkspace();
    renderAll();
    return;
  }

  if (target.dataset.delMem) {
    await api(`/memory/${target.dataset.delMem}`, { method: 'DELETE' });
    await refreshWorkspace();
    toast('记忆已删除');
    renderAll();
    return;
  }

  if (target.dataset.undoAct) {
    try {
      const res = await api(`/chat/actions/${target.dataset.undoAct}/undo`, { method: 'POST' });
      toast(res.summary || '已撤销');
      await loadSessionMessages(store.activeSessionId);
      await refreshWorkspace();
      renderAll();
    } catch (err) {
      toast(err.message);
    }
    return;
  }

  if (target.dataset.confirmAct) {
    try {
      const res = await api(`/chat/actions/${target.dataset.confirmAct}/confirm`, { method: 'POST' });
      toast(res.summary || '已确认执行');
      await loadSessionMessages(store.activeSessionId);
      await refreshWorkspace();
      renderAll();
    } catch (err) {
      toast(err.message);
    }
    return;
  }

  if (target.dataset.cancelAct) {
    await api(`/chat/actions/${target.dataset.cancelAct}/cancel`, { method: 'POST' });
    toast('已取消该操作');
    await loadSessionMessages(store.activeSessionId);
    renderAll();
    return;
  }

  if (target.dataset.testTier) {
    target.disabled = true;
    try {
      const res = await api(`/settings/models/${target.dataset.testTier}/test`, { method: 'POST' });
      toast(`连接成功：${res.model}${res.dims ? `（${res.dims} 维向量）` : ''}`);
    } catch (err) {
      toast(err.message);
    } finally {
      target.disabled = false;
    }
    return;
  }

  if (target.dataset.clearTier) {
    if (!confirm(`确认清除 ${target.dataset.clearTier} 模型配置？`)) return;
    await api(`/settings/models/${target.dataset.clearTier}`, { method: 'DELETE' });
    await refreshWorkspace();
    toast('已清除模型配置');
    renderAll();
    return;
  }

  if (target.id === 'openChangePw') {
    openChangePasswordModal();
    return;
  }

  if (target.id === 'logoutOthers') {
    await api('/auth/logout-all', { method: 'POST' });
    toast('已退出其他所有设备');
    return;
  }

  if (target.id === 'logoutBtn') {
    await api('/auth/logout', { method: 'POST' });
    store.user = null;
    store.sessions = [];
    store.messages = [];
    store.activeSessionId = null;
    renderAuth();
  }
});

boot();
