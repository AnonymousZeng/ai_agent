/** 应用引导、鉴权、全局事件协调与后台任务轮询（V2 主动智能体） */
import { api, closeModal, esc, openModal, renderMarkdown, toast } from './api.js';
import { openDocPreview, renderChatHTML, scrollToBottom, sendChatMessage } from './chat.js';
import { store } from './state.js';
import {
  openChangePasswordModal,
  openDeepResearchModal,
  openHealthModal,
  openIngestUrlModal,
  openInvestReviewModal,
  openMultiAgentModal,
  openNewCardModal,
  openNewEventModal,
  openNewGoalModal,
  openNewJobModal,
  openNewMemoryModal,
  openNewNoteModal,
  openNewProfileModal,
  openNewReminderModal,
  openNewSkillModal,
  openNewThesisModal,
  openNewWatchModal,
  openNewWatchRuleModal,
  openQuizCardModal,
  renderWorkspaceHTML,
} from './workspace.js';

document.getElementById('modalClose').onclick = closeModal;
let pollTimer = null;
let speechRec = null;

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
    ensureTaskPoller();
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
        <h1>${isSetup ? '创建你的个人智能体' : '欢迎回来'}</h1>
        <p class="sub">${isSetup ? '设置本地账号，数据、长期记忆与主动任务完全归你掌控。' : '登录后查看主动晨报、后台调研、学习陪练与家人健康档案。'}</p>
        <form id="authForm" class="stack">
          <div><label for="authName">你的称呼</label><input id="authName" required maxlength="32" autocomplete="username" placeholder="例如：阿明" /></div>
          <div><label for="authPw">密码（至少 8 位）</label><input id="authPw" type="password" required minlength="8" maxlength="150" autocomplete="${isSetup ? 'new-password' : 'current-password'}" /></div>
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
        body: { name: document.getElementById('authName').value, password: document.getElementById('authPw').value },
      });
      store.user = res.user;
      store.initialized = true;
      await loadAllData();
      renderAll();
      ensureTaskPoller();
    } catch (err) {
      errEl.textContent = err.message;
    }
  };
}

async function loadAllData() {
  const [sessRes] = await Promise.all([api('/chat/sessions'), refreshWorkspace()]);
  store.sessions = sessRes.sessions || [];
  if (store.sessions.length && !store.activeSessionId) {
    store.activeSessionId = store.sessions[0].id;
    await loadSessionMessages(store.activeSessionId);
  }
}

async function refreshWorkspace() {
  const [proactive, evolution, filesRes, docsRes, studyRes, investRes, healthAnalytics, healthLogs, profRes, evRes, memRes, modelRes, searchRes, feishuRes, usageRes, familyRes] =
    await Promise.all([
      api('/proactive/overview'),
      api('/evolution/overview'),
      api('/files'),
      api('/knowledge/docs'),
      api('/study/overview'),
      api('/invest/theses'),
      api(`/health/analytics?days=${store.healthDays}`),
      api('/health/logs'),
      api('/health/profiles'),
      api('/health/events'),
      api('/memory'),
      api('/settings/models'),
      api('/settings/search'),
      api('/channels/feishu'),
      api('/settings/usage'),
      api('/family/members'),
    ]);
  store.proactive = proactive;
  store.evolution = evolution;
  store.files = filesRes.files || [];
  store.docs = docsRes.docs || [];
  store.study = studyRes;
  store.invest = investRes;
  store.healthAnalytics = healthAnalytics;
  store.healthLogs = healthLogs.logs || [];
  store.healthProfiles = profRes.profiles || [];
  if (!store.activeProfileId && store.healthProfiles.length) store.activeProfileId = store.healthProfiles[0].id;
  store.healthEvents = evRes.events || [];
  store.healthUpcoming = evRes.upcoming || [];
  store.memories = memRes.memories || [];
  store.memoryKinds = memRes.kinds || {};
  store.modelSettings = modelRes;
  store.searchSettings = searchRes;
  store.feishuConfig = feishuRes.feishu || {};
  store.usageStats = usageRes || null;
  store.familyAdmin = familyRes || { members: [], invites: [] };
  store.hasModel = (modelRes.profiles || []).some((p) => (p.tier === 'strong' || p.tier === 'fast') && p.enabled && p.model);
  ensureTaskPoller();
}

function ensureTaskPoller() {
  const hasRunning = (store.proactive?.tasks || []).some((t) => t.status === 'running');
  if (hasRunning && !pollTimer) {
    pollTimer = setInterval(async () => {
      if (!store.user || store.streaming) return;
      try {
        const prevRunning = (store.proactive?.tasks || []).some((t) => t.status === 'running');
        store.proactive = await api('/proactive/overview');
        const stillRunning = (store.proactive?.tasks || []).some((t) => t.status === 'running');
        if (prevRunning && !stillRunning) {
          await refreshWorkspace();
          toast('后台自主任务已完成');
        }
        renderWorkspaceOnly();
      } catch {}
    }, 4000);
  } else if (!hasRunning && pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

async function loadSessionMessages(sessionId) {
  const res = await api(`/chat/sessions/${sessionId}/messages`);
  store.messages = res.messages || [];
}

function renderSidebarHTML() {
  const unread = store.proactive?.unread_count || 0;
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
          : '<div class="sub" style="padding:12px">点击「＋ 新对话」开始派活</div>'
      }
    </div>
    <div class="sidebar-foot">
      <span>${esc(store.user?.name || '')}${unread ? ` · ${unread}未读` : ''}</span>
      <span class="badge ${store.hasModel ? '' : 'warn'}">${store.hasModel ? 'AI 就绪' : '待配模型'}</span>
    </div>
  `;
}

function renderAll() {
  const unread = store.proactive?.unread_count || 0;
  document.getElementById('app').innerHTML = `
    <div class="shell">
      <aside class="sidebar ${store.sidebarOpen ? 'open' : ''}" id="sidebar">${renderSidebarHTML()}</aside>
      <main class="chat-stage ${store.mobilePane !== 'chat' ? 'mobile-hidden' : ''}" id="chatStage">${renderChatHTML()}</main>
      <section class="workspace ${store.mobilePane !== 'workspace' ? 'mobile-hidden' : ''}" id="workspace">${renderWorkspaceHTML()}</section>
      <nav class="mobile-nav">
        <button type="button" class="${store.mobilePane === 'chat' ? 'on' : ''}" data-mob="chat">对话</button>
        <button type="button" class="${store.mobilePane === 'workspace' && store.wsTab === 'today' ? 'on' : ''}" data-mob="today">今日${unread ? `(${unread})` : ''}</button>
        <button type="button" class="${store.mobilePane === 'workspace' && store.wsTab === 'files' ? 'on' : ''}" data-mob="files">文件</button>
        <button type="button" class="${store.mobilePane === 'workspace' && store.wsTab === 'health' ? 'on' : ''}" data-mob="health">健康</button>
        <button type="button" class="${store.mobilePane === 'workspace' && !['today', 'files', 'health'].includes(store.wsTab) ? 'on' : ''}" data-mob="proactive">工作台</button>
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

function renderWorkspaceOnly() {
  const el = document.getElementById('workspace');
  if (!el) return;
  el.innerHTML = renderWorkspaceHTML();
  bindWorkspaceForms();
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
  const attachBtn = document.getElementById('chatAttachBtn');
  const fileInput = document.getElementById('chatFileInput');
  if (attachBtn && fileInput) {
    attachBtn.onclick = () => fileInput.click();
    fileInput.onchange = async () => {
      const f = fileInput.files?.[0];
      fileInput.value = '';
      if (!f) return;
      attachBtn.disabled = true;
      toast(`正在解析《${f.name}》…`);
      try {
        const fd = new FormData();
        fd.append('file', f);
        const resp = await fetch('/api/chat/upload', { method: 'POST', body: fd, credentials: 'same-origin' });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(data.detail || `上传失败 (${resp.status})`);
        const att = data.attachment;
        if (!att?.ok) {
          toast(att?.message || '暂无法解析该附件');
          if (att?.needs_vision_setup) {
            openModal('需要配置视觉多模态模型', `<div class="card"><p>${esc(att.message)}</p></div>`);
          }
          return;
        }
        store.pendingAttachment = att;
        await refreshWorkspace();
        toast(`已解析《${att.filename}》（${att.char_count} 字），可直接发送给助手处理`);
        renderAll();
      } catch (err) {
        toast(err.message);
      } finally {
        attachBtn.disabled = false;
      }
    };
  }
  const clearAttBtn = document.getElementById('clearAttachmentBtn');
  if (clearAttBtn) {
    clearAttBtn.onclick = () => {
      store.pendingAttachment = null;
      renderChatOnly();
    };
  }
  const voiceBtn = document.getElementById('chatVoiceBtn');
  if (voiceBtn) {
    voiceBtn.onclick = () => {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) {
        toast('当前浏览器不支持原生语音识别（推荐使用 Chrome / Edge / Safari，或直接在飞书发语音）');
        return;
      }
      if (store.voiceListening && speechRec) {
        try { speechRec.stop(); } catch {}
        store.voiceListening = false;
        renderChatOnly();
        return;
      }
      const rec = new SR();
      rec.lang = 'zh-CN';
      rec.interimResults = true;
      rec.continuous = false;
      speechRec = rec;
      const inp = document.getElementById('chatInput');
      const baseText = inp ? inp.value : '';
      store.voiceListening = true;
      renderChatOnly();
      toast('正在聆听中文语音，说完停顿或再点 ⏹ 即可…');

      rec.onresult = (ev) => {
        let spoken = '';
        for (let i = 0; i < ev.results.length; i += 1) {
          spoken += ev.results[i][0]?.transcript || '';
        }
        const curInp = document.getElementById('chatInput');
        if (curInp) {
          curInp.value = (baseText ? baseText + ' ' : '') + spoken;
        }
      };
      rec.onerror = (ev) => {
        store.voiceListening = false;
        speechRec = null;
        renderChatOnly();
        if (ev.error !== 'aborted') toast(`语音输入异常：${ev.error}`);
      };
      rec.onend = () => {
        store.voiceListening = false;
        speechRec = null;
        const curInp = document.getElementById('chatInput');
        const val = curInp ? curInp.value : '';
        renderChatOnly();
        const nextInp = document.getElementById('chatInput');
        if (nextInp && val) {
          nextInp.value = val;
          nextInp.focus();
        }
      };
      try {
        rec.start();
      } catch (err) {
        store.voiceListening = false;
        toast(err.message || '无法启动麦克风');
        renderChatOnly();
      }
    };
  }
}

function bindWorkspaceForms() {
  const kbSearchForm = document.getElementById('kbSearchForm');
  if (kbSearchForm) {
    kbSearchForm.onsubmit = async (e) => {
      e.preventDefault();
      const q = document.getElementById('kbSearchInput').value.trim();
      if (!q) return;
      try {
        const res = await api('/knowledge/search', { method: 'POST', body: { query: q, limit: 6 } });
        store.searchHits = res.hits || [];
        renderWorkspaceOnly();
      } catch (err) {
        toast(err.message);
      }
    };
  }

  const feishuForm = document.getElementById('feishuForm');
  if (feishuForm) {
    feishuForm.onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(feishuForm);
      try {
        await api('/channels/feishu', {
          method: 'PUT',
          body: {
            enabled: feishuForm.querySelector('input[name="enabled"]').checked,
            webhook_url: fd.get('webhook_url') || '',
            webhook_secret: fd.get('webhook_secret') || '',
            app_id: fd.get('app_id') || '',
            app_secret: fd.get('app_secret') || '',
            verification_token: fd.get('verification_token') || '',
          },
        });
        await refreshWorkspace();
        toast('飞书配置已保存');
        renderAll();
      } catch (err) {
        toast(err.message);
      }
    };
  }

  const searchForm = document.getElementById('searchForm');
  if (searchForm) {
    searchForm.onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(searchForm);
      try {
        await api('/settings/search', {
          method: 'PUT',
          body: { provider: fd.get('provider'), api_key: fd.get('api_key') || '', enabled: true },
        });
        await refreshWorkspace();
        toast('联网搜索引擎已更新');
        renderWorkspaceOnly();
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

function bindEvents() {
  bindChatEvents();
  bindWorkspaceForms();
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
}

document.addEventListener('click', async (e) => {
  const target = e.target.closest('button, [data-select-sess], [data-ws-tab]');
  if (!target) return;

  // 会话管理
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
  if (target.dataset.tier) { store.tier = target.dataset.tier; renderChatOnly(); return; }
  if (target.dataset.prompt) { sendChatMessage(target.dataset.prompt, hooks); return; }
  if (target.id === 'toggleMoreTabs') { store.moreMenuOpen = !store.moreMenuOpen; renderWorkspaceOnly(); return; }
  if (target.dataset.jumpWs) { store.wsTab = target.dataset.jumpWs; store.moreMenuOpen = false; store.mobilePane = 'workspace'; renderAll(); return; }
  if (target.dataset.wsTab) { store.wsTab = target.dataset.wsTab; store.moreMenuOpen = false; renderAll(); return; }
  if (target.dataset.mob) {
    const m = target.dataset.mob;
    if (m === 'chat') store.mobilePane = 'chat';
    else { store.mobilePane = 'workspace'; store.wsTab = m; }
    store.sidebarOpen = false;
    renderAll();
    return;
  }

  // 主动引擎事件
  if (target.id === 'runBriefingNow') {
    target.disabled = true;
    try {
      await api('/proactive/tasks', { method: 'POST', body: { task_type: 'briefing', title: '今日主动晨报', goal: '生成今日晨报与守望巡检', notify_feishu: true } });
      toast('已启动晨报巡检，完成后自动推送飞书');
      await refreshWorkspace();
      renderAll();
    } catch (err) { toast(err.message); target.disabled = false; }
    return;
  }
  if (target.id === 'openDeepResearch') { openDeepResearchModal(async () => { await refreshWorkspace(); renderAll(); }); return; }
  if (target.id === 'openMultiAgent') { openMultiAgentModal(async () => { await refreshWorkspace(); renderAll(); }); return; }
  if (target.id === 'openNewWatchRule') { openNewWatchRuleModal(async () => { await refreshWorkspace(); renderAll(); }); return; }
  if (target.id === 'checkWatchRulesNow') {
    target.disabled = true;
    try {
      const res = await api('/proactive/watch-rules/check-now', { method: 'POST' });
      toast(`即时巡检完成，触发 ${res.alerts?.length || 0} 条预警`);
      await refreshWorkspace();
      renderAll();
    } catch (err) { toast(err.message); target.disabled = false; }
    return;
  }
  if (target.dataset.toggleRule) {
    await api(`/proactive/watch-rules/${target.dataset.toggleRule}/toggle`, { method: 'PUT', body: { enabled: target.dataset.enabled !== '1' } });
    await refreshWorkspace(); renderWorkspaceOnly(); return;
  }
  if (target.dataset.delRule) { await api(`/proactive/watch-rules/${target.dataset.delRule}`, { method: 'DELETE' }); await refreshWorkspace(); renderWorkspaceOnly(); return; }
  if (target.id === 'createFamilyInviteBtn') {
    const res = await api('/family/invites', { method: 'POST', body: { label: '家人', ttl_hours: 24 } });
    toast(`已生成家庭邀请码：${res.invite?.code}`);
    await refreshWorkspace(); renderWorkspaceOnly(); return;
  }
  if (target.dataset.delMember) {
    if (!confirm('确认移除该家庭成员？移除后其 Android App 将立即下线。')) return;
    await api(`/family/members/${target.dataset.delMember}`, { method: 'DELETE' });
    toast('已移除成员');
    await refreshWorkspace(); renderWorkspaceOnly(); return;
  }
  if (target.id === 'openNewReminder') { openNewReminderModal(async () => { await refreshWorkspace(); renderAll(); }); return; }
  if (target.dataset.toggleRem) {
    await api(`/proactive/reminders/${target.dataset.toggleRem}/toggle`, { method: 'PUT', body: { done: target.dataset.done === '1' } });
    await refreshWorkspace(); renderWorkspaceOnly(); return;
  }
  if (target.dataset.delRem) { await api(`/proactive/reminders/${target.dataset.delRem}`, { method: 'DELETE' }); await refreshWorkspace(); renderWorkspaceOnly(); return; }
  if (target.id === 'enableAutopilotBtn') {
    target.disabled = true;
    try {
      const res = await api('/proactive/autopilot', { method: 'POST', body: { briefing_time: '08:00' } });
      toast(res.autopilot?.summary || '已开启自动守望');
      await refreshWorkspace();
      renderAll();
    } catch (err) { toast(err.message); target.disabled = false; }
    return;
  }
  if (target.id === 'enableWeeklyEvolution') {
    await api('/proactive/jobs', {
      method: 'POST',
      body: { name: '每周日深夜自动自我进化', job_type: 'self_evolution', cron_expr: '0 23 * * 0', prompt: '每周定期巩固记忆、提炼技能与审计能力缺口', notify_feishu: false },
    });
    toast('已开启每周日 23:00 自动自我进化整理');
    await refreshWorkspace(); renderAll(); return;
  }
  if (target.id === 'openNewJob') { openNewJobModal(async () => { await refreshWorkspace(); renderAll(); }); return; }
  if (target.id === 'openNewWatch') { openNewWatchModal(async () => { await refreshWorkspace(); renderAll(); }); return; }
  if (target.dataset.viewTask) {
    const t = (store.proactive?.tasks || []).find((x) => x.id === target.dataset.viewTask);
    if (t) openModal(t.title, `<div class="card" style="max-height:66vh;overflow:auto">${renderMarkdown(t.result_markdown)}</div>`);
    return;
  }
  if (target.dataset.viewNotif) {
    const nid = Number(target.dataset.viewNotif);
    const n = (store.proactive?.notifications || []).find((x) => x.id === nid);
    if (n) {
      openModal(n.title, `<div class="card" style="max-height:66vh;overflow:auto">${renderMarkdown(n.body)}</div>`);
      if (!n.read) { await api(`/proactive/notifications/read?notification_id=${nid}`, { method: 'POST' }); await refreshWorkspace(); renderAll(); }
    }
    return;
  }
  if (target.id === 'markAllRead') { await api('/proactive/notifications/read', { method: 'POST' }); await refreshWorkspace(); renderAll(); return; }
  if (target.dataset.toggleJob) {
    await api(`/proactive/jobs/${target.dataset.toggleJob}/toggle`, { method: 'PUT', body: { enabled: target.dataset.enabled !== '1' } });
    await refreshWorkspace(); renderWorkspaceOnly(); return;
  }
  if (target.dataset.delJob) { await api(`/proactive/jobs/${target.dataset.delJob}`, { method: 'DELETE' }); await refreshWorkspace(); renderWorkspaceOnly(); return; }
  if (target.dataset.delWatch) { await api(`/proactive/watch/${target.dataset.delWatch}`, { method: 'DELETE' }); await refreshWorkspace(); renderWorkspaceOnly(); return; }

  // 办公文件删除
  if (target.dataset.delFile) {
    if (!confirm('确认删除这份生成的办公文件？')) return;
    await api(`/files/${target.dataset.delFile}`, { method: 'DELETE' });
    await refreshWorkspace();
    toast('文件已删除');
    renderAll();
    return;
  }

  // 自我进化面板事件
  if (target.id === 'runEvolutionNow') {
    target.disabled = true;
    target.textContent = '整理中…';
    try {
      const { run } = await api('/evolution/run', { method: 'POST' });
      toast(run.summary || '自我进化整理完成');
      await refreshWorkspace();
      renderAll();
    } catch (err) { toast(err.message); target.disabled = false; target.textContent = '🧬 立即自我整理'; }
    return;
  }
  if (target.id === 'openNewSkill') { openNewSkillModal(null, async () => { await refreshWorkspace(); renderAll(); }); return; }
  if (target.dataset.editSkill) {
    const sk = (store.evolution?.skills || []).find((s) => s.id === Number(target.dataset.editSkill));
    if (sk) openNewSkillModal(sk, async () => { await refreshWorkspace(); renderWorkspaceOnly(); });
    return;
  }
  if (target.dataset.toggleSkill) {
    await api(`/evolution/skills/${target.dataset.toggleSkill}/toggle`, { method: 'PUT', body: { enabled: target.dataset.enabled !== '1' } });
    await refreshWorkspace(); renderAll(); return;
  }
  if (target.dataset.rollbackSkill) {
    try {
      await api(`/evolution/skills/${target.dataset.rollbackSkill}/rollback`, { method: 'POST', body: {} });
      toast('已回滚到上一版本');
      await refreshWorkspace(); renderWorkspaceOnly();
    } catch (err) { toast(err.message); }
    return;
  }
  if (target.dataset.delSkill) {
    if (!confirm('确认删除这项技能 SOP？')) return;
    await api(`/evolution/skills/${target.dataset.delSkill}`, { method: 'DELETE' });
    await refreshWorkspace(); renderAll(); return;
  }
  if (target.dataset.dismissRef) {
    await api(`/evolution/reflections/${target.dataset.dismissRef}`, { method: 'PUT', body: { status: 'dismissed' } });
    await refreshWorkspace(); renderWorkspaceOnly(); return;
  }

  // 知识库事件
  if (target.dataset.openDoc) { await openDocPreview(Number(target.dataset.openDoc)); return; }
  if (target.dataset.askDoc) { store.mobilePane = 'chat'; renderAll(); sendChatMessage(`请结合我的知识库《${target.dataset.askDoc}》，提炼关键要点和可执行建议。`, hooks); return; }
  if (target.dataset.genCards) {
    const goals = store.study?.goals || [];
    if (!goals.length) { toast('请先在「学习」面板建一个学习目标'); return; }
    target.disabled = true;
    try {
      const res = await api('/study/cards/generate', { method: 'POST', body: { goal_id: goals[0].id, doc_id: Number(target.dataset.genCards), count: 3 } });
      toast(`已生成 ${res.cards.length} 张学习陪练卡`);
      await refreshWorkspace(); renderAll();
    } catch (err) { toast(err.message); target.disabled = false; }
    return;
  }
  if (target.dataset.editDoc) { const { doc } = await api(`/knowledge/docs/${target.dataset.editDoc}`); openNewNoteModal(doc, async () => { await refreshWorkspace(); renderWorkspaceOnly(); }); return; }
  if (target.dataset.delDoc) { if (!confirm('确认删除这篇知识资料？')) return; await api(`/knowledge/docs/${target.dataset.delDoc}`, { method: 'DELETE' }); await refreshWorkspace(); toast('资料已删除'); renderWorkspaceOnly(); return; }
  if (target.id === 'clearKbSearch') { store.searchHits = null; renderWorkspaceOnly(); return; }
  if (target.id === 'openNewNote') { openNewNoteModal(null, async () => { await refreshWorkspace(); renderWorkspaceOnly(); }); return; }
  if (target.id === 'openIngestUrl') { openIngestUrlModal(async () => { await refreshWorkspace(); renderWorkspaceOnly(); }); return; }

  // 学习陪练事件
  if (target.id === 'openNewGoal') { openNewGoalModal(async () => { await refreshWorkspace(); renderAll(); }); return; }
  if (target.id === 'openNewCard') { openNewCardModal(async () => { await refreshWorkspace(); renderAll(); }); return; }
  if (target.dataset.quizCard) {
    const cid = Number(target.dataset.quizCard);
    const card = (store.study?.cards || []).find((c) => c.id === cid) || (store.study?.due_cards || []).find((c) => c.id === cid);
    if (card) openQuizCardModal(card, async () => { await refreshWorkspace(); renderAll(); });
    return;
  }
  if (target.dataset.archiveGoal) { if (!confirm('确认结束此学习目标？')) return; await api(`/study/goals/${target.dataset.archiveGoal}/archive`, { method: 'POST' }); await refreshWorkspace(); renderAll(); return; }
  if (target.dataset.delCard) { await api(`/study/cards/${target.dataset.delCard}`, { method: 'DELETE' }); await refreshWorkspace(); renderAll(); return; }

  // 投资复盘事件
  if (target.id === 'openNewThesis') { openNewThesisModal(async () => { await refreshWorkspace(); renderWorkspaceOnly(); }); return; }
  if (target.dataset.reviewThesis) { openInvestReviewModal(Number(target.dataset.reviewThesis), async () => { await refreshWorkspace(); renderWorkspaceOnly(); }); return; }
  if (target.dataset.viewThesis) {
    const { thesis: t } = await api(`/invest/theses/${target.dataset.viewThesis}`);
    openModal(
      `${t.name} ${t.symbol ? `(${t.symbol})` : ''}`,
      `<div class="stack">
        <div class="card"><strong>核心逻辑</strong><p class="sub" style="margin-top:4px;white-space:pre-wrap">${esc(t.thesis)}</p></div>
        ${t.key_assumptions ? `<div class="card"><strong>关键假设</strong><p class="sub" style="margin-top:4px">${esc(t.key_assumptions)}</p></div>` : ''}
        ${t.invalidation_conditions ? `<div class="card"><strong>失效条件</strong><p class="sub" style="margin-top:4px">${esc(t.invalidation_conditions)}</p></div>` : ''}
        ${t.devil_advocate ? `<div class="insight-pill"><strong>AI 魔鬼代言人质询：</strong><div style="margin-top:4px">${renderMarkdown(t.devil_advocate)}</div></div>` : ''}
        ${t.reviews?.length ? `<strong style="font-size:13px">历史复盘（${t.reviews.length}）</strong>` + t.reviews.map((r) => `<div class="card"><div class="sub">${esc(r.review_date)}${r.triggered_invalidation ? ' · ⚠️ 触发失效条件' : ''}</div><p style="margin-top:4px">${esc(r.reality_check)}</p>${r.lesson_learned ? `<div class="sub" style="margin-top:4px">原则沉淀：${esc(r.lesson_learned)}</div>` : ''}</div>`).join('') : ''}
      </div>`
    );
    return;
  }
  if (target.dataset.delThesis) { if (!confirm('确认删除该投资标的档案？')) return; await api(`/invest/theses/${target.dataset.delThesis}`, { method: 'DELETE' }); await refreshWorkspace(); renderWorkspaceOnly(); return; }

  // 健康与儿童档案事件
  if (target.id === 'openNewProfile') { openNewProfileModal(async () => { await refreshWorkspace(); renderWorkspaceOnly(); }); return; }
  if (target.dataset.selProfile) { store.activeProfileId = Number(target.dataset.selProfile); renderWorkspaceOnly(); return; }
  if (target.dataset.newEvent) { openNewEventModal(Number(target.dataset.newEvent), async () => { await refreshWorkspace(); renderWorkspaceOnly(); }); return; }
  if (target.dataset.delEvent) { await api(`/health/events/${target.dataset.delEvent}`, { method: 'DELETE' }); await refreshWorkspace(); renderWorkspaceOnly(); return; }
  if (target.id === 'openHealthForm') { openHealthModal(async () => { await refreshWorkspace(); renderWorkspaceOnly(); }); return; }
  if (target.dataset.hdays) { store.healthDays = Number(target.dataset.hdays); await refreshWorkspace(); renderWorkspaceOnly(); return; }
  if (target.dataset.delHealth) { await api(`/health/logs/${target.dataset.delHealth}`, { method: 'DELETE' }); await refreshWorkspace(); toast('记录已删除'); renderWorkspaceOnly(); return; }

  // 记忆事件
  if (target.id === 'openNewMemory') { openNewMemoryModal(async () => { await refreshWorkspace(); renderWorkspaceOnly(); }); return; }
  if (target.dataset.pinMem) { await api(`/memory/${target.dataset.pinMem}`, { method: 'PUT', body: { pinned: target.dataset.pinned !== '1' } }); await refreshWorkspace(); renderWorkspaceOnly(); return; }
  if (target.dataset.delMem) { await api(`/memory/${target.dataset.delMem}`, { method: 'DELETE' }); await refreshWorkspace(); toast('记忆已删除'); renderWorkspaceOnly(); return; }

  // 对话动作卡
  if (target.dataset.undoAct) { try { const r = await api(`/chat/actions/${target.dataset.undoAct}/undo`, { method: 'POST' }); toast(r.summary || '已撤销'); await loadSessionMessages(store.activeSessionId); await refreshWorkspace(); renderAll(); } catch (err) { toast(err.message); } return; }
  if (target.dataset.confirmAct) { try { const r = await api(`/chat/actions/${target.dataset.confirmAct}/confirm`, { method: 'POST' }); toast(r.summary || '已确认执行'); await loadSessionMessages(store.activeSessionId); await refreshWorkspace(); renderAll(); } catch (err) { toast(err.message); } return; }
  if (target.dataset.cancelAct) { await api(`/chat/actions/${target.dataset.cancelAct}/cancel`, { method: 'POST' }); toast('已取消'); await loadSessionMessages(store.activeSessionId); renderAll(); return; }

  // 设置与飞书测试
  if (target.id === 'testFeishuBtn') {
    target.disabled = true;
    try { await api('/channels/feishu/test', { method: 'POST' }); toast('测试卡片已发送，请查看飞书！'); } catch (err) { toast(err.message); } finally { target.disabled = false; }
    return;
  }
  if (target.dataset.testTier) {
    target.disabled = true;
    try { const res = await api(`/settings/models/${target.dataset.testTier}/test`, { method: 'POST' }); toast(`连接成功：${res.model}`); } catch (err) { toast(err.message); } finally { target.disabled = false; }
    return;
  }
  if (target.dataset.clearTier) { if (!confirm(`确认清除 ${target.dataset.clearTier} 模型配置？`)) return; await api(`/settings/models/${target.dataset.clearTier}`, { method: 'DELETE' }); await refreshWorkspace(); toast('已清除'); renderAll(); return; }
  if (target.id === 'openChangePw') { openChangePasswordModal(); return; }
  if (target.id === 'logoutOthers') { await api('/auth/logout-all', { method: 'POST' }); toast('已退出其他所有设备'); return; }
  if (target.id === 'logoutBtn') { await api('/auth/logout', { method: 'POST' }); store.user = null; store.sessions = []; store.messages = []; store.activeSessionId = null; if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } renderAuth(); }
});

boot();
