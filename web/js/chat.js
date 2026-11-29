/** 流式对话区、工具调用轨迹、引用溯源与 L1 撤销 / L2 确认交互 */
import { api, esc, openModal, renderMarkdown, streamChatTurn, toast } from './api.js';
import { store } from './state.js';

export function renderChatHTML() {
  const current = store.sessions.find((s) => s.id === store.activeSessionId);
  const title = current ? current.title : '合家 AI 对话';

  const bodyHTML = store.messages.length
    ? store.messages.map(renderMessageHTML).join('')
    : `<div class="empty-hero">
        <h1>你好，${esc(store.user?.name || '')}</h1>
        <p class="sub">${
          store.hasModel
            ? '发链接沉淀资料、提问个人知识库、一句话记睡眠精力，或直接展开深度讨论。'
            : '尚未配置大模型：你可以先发网页链接入库、记睡眠精力，或到右侧「设置」接入模型。'
        }</p>
        <div class="quick-chips">
          <button type="button" class="chip" data-prompt="帮我分析我最近两周的睡眠和精力趋势，给点调整建议">分析近两周状态趋势</button>
          <button type="button" class="chip" data-prompt="昨晚睡了7.5小时，今天精力4分，晚上慢跑30分钟，帮我记下来">一句话记录今日健康</button>
          <button type="button" class="chip" data-prompt="查一下我的知识库里有哪些核心笔记，帮我梳理一下">梳理我的知识库</button>
          <button type="button" class="chip" data-prompt="请记住：我偏好简洁有结构的回答，且正在系统学习 AI Agent 与价值投资">写入我的个人偏好</button>
        </div>
      </div>`;

  return `
    <div class="chat-topbar">
      <div class="row" style="min-width:0">
        <button type="button" class="icon-btn mobile-only" id="toggleSidebar" aria-label="会话列表">☰</button>
        <h2>${esc(title)}</h2>
      </div>
      <div class="tier-switch" title="选择模型能力档位">
        <button type="button" class="${store.tier === 'strong' ? 'on' : ''}" data-tier="strong">深度</button>
        <button type="button" class="${store.tier === 'fast' ? 'on' : ''}" data-tier="fast">快速</button>
      </div>
    </div>
    <div class="messages" id="messagesList">${bodyHTML}</div>
    <div class="composer-wrap">
      <form class="composer" id="chatForm">
        <textarea id="chatInput" rows="1" placeholder="输入问题、粘贴网页链接、记录今天状态…（Enter 发送，Shift+Enter 换行）" ${store.streaming ? 'disabled' : ''}></textarea>
        <button type="submit" class="btn primary" ${store.streaming ? 'disabled' : ''}>${store.streaming ? '思考中…' : '发送'}</button>
      </form>
    </div>
  `;
}

function renderMessageHTML(msg) {
  if (msg.role === 'user') {
    return `<div class="msg user"><div class="bubble">${esc(msg.content)}</div></div>`;
  }
  const traceHTML = msg.tool_trace?.length
    ? `<details class="trace-box">
        <summary>调用了 ${msg.tool_trace.length} 步工具</summary>
        ${msg.tool_trace
          .map(
            (t) => `<div class="trace-item">
              <span class="badge ${t.ok === false ? 'err' : ''}">${esc(t.name)}</span>
              <span>${esc(t.summary || '执行中…')}</span>
            </div>`
          )
          .join('')}
      </details>`
    : '';

  const actionsHTML = msg.actions?.length
    ? `<div class="action-strip">${msg.actions.map(renderActionCardHTML).join('')}</div>`
    : '';

  const citesHTML = msg.citations?.length
    ? `<div class="cite-strip">${msg.citations
        .map(
          (c) =>
            `<button type="button" class="cite-chip" data-open-doc="${c.doc_id}">[${c.ref || '•'}] ${esc(c.title)}</button>`
        )
        .join('')}</div>`
    : '';

  const contentHTML = msg.content ? renderMarkdown(msg.content) : '<span class="sub">正在思考并检索信息…</span>';

  return `
    <div class="msg assistant">
      ${traceHTML}
      <div class="bubble">${contentHTML}</div>
      ${actionsHTML}
      ${citesHTML}
    </div>
  `;
}

function renderActionCardHTML(a) {
  if (a.risk_level === 'L2' && a.status === 'pending') {
    return `<div class="action-card l2">
      <span><strong>需要确认：</strong>${esc(a.summary)}</span>
      <span class="wrap">
        <button type="button" class="btn sm primary" data-confirm-act="${esc(a.id)}">确认执行</button>
        <button type="button" class="btn sm" data-cancel-act="${esc(a.id)}">取消</button>
      </span>
    </div>`;
  }
  if (a.risk_level === 'L1' && a.status === 'applied') {
    return `<div class="action-card">
      <span>${esc(a.summary)}</span>
      <button type="button" class="btn sm" data-undo-act="${esc(a.id)}">撤销</button>
    </div>`;
  }
  const tag = a.status === 'undone' ? '已撤销' : a.status === 'cancelled' ? '已取消' : '已确认';
  return `<div class="action-card"><span class="sub">${esc(a.summary)}</span><span class="badge">${tag}</span></div>`;
}

export async function openDocPreview(docId) {
  try {
    const { doc } = await api(`/knowledge/docs/${docId}`);
    openModal(
      doc.title,
      `<div class="stack">
        <div class="sub">${esc(doc.tags || '无标签')}${doc.source_url ? ` · <a href="${esc(doc.source_url)}" target="_blank" rel="noopener noreferrer">打开来源 ↗</a>` : ''}</div>
        ${doc.summary ? `<div class="insight-pill">${esc(doc.summary)}</div>` : ''}
        <div class="card" style="white-space:pre-wrap;max-height:52vh;overflow:auto">${esc(doc.raw_content)}</div>
      </div>`
    );
  } catch (err) {
    toast(err.message);
  }
}

export async function sendChatMessage(text, hooks) {
  const clean = text.trim();
  if (!clean || store.streaming) return;

  if (!store.activeSessionId) {
    const created = await api('/chat/sessions', { method: 'POST', body: { title: clean.slice(0, 26) } });
    store.sessions.unshift(created.session);
    store.activeSessionId = created.session.id;
  }

  store.streaming = true;
  store.messages.push({ role: 'user', content: clean });
  const assistantMsg = { role: 'assistant', content: '', tool_trace: [], citations: [], actions: [] };
  store.messages.push(assistantMsg);
  hooks.renderAll();
  scrollToBottom();

  try {
    await streamChatTurn(
      store.activeSessionId,
      { content: clean, tier: store.tier },
      (ev) => {
        if (ev.type === 'session') {
          const s = store.sessions.find((x) => x.id === ev.session_id);
          if (s) s.title = ev.title;
        } else if (ev.type === 'tool_start') {
          assistantMsg.tool_trace.push({ call_id: ev.call_id, name: ev.name, ok: true, summary: '执行中…' });
        } else if (ev.type === 'tool_result') {
          const existing = assistantMsg.tool_trace.find((t) => t.call_id && t.call_id === ev.call_id);
          if (existing) {
            existing.ok = ev.ok;
            existing.summary = ev.summary;
          } else {
            assistantMsg.tool_trace.push(ev);
          }
          if (ev.action) assistantMsg.actions.push(ev.action);
        } else if (ev.type === 'citations') {
          assistantMsg.citations = ev.items || [];
        } else if (ev.type === 'delta') {
          assistantMsg.content += ev.text;
        } else if (ev.type === 'error') {
          assistantMsg.content += (assistantMsg.content ? '\n\n' : '') + '⚠️ ' + ev.error;
        } else if (ev.type === 'done') {
          assistantMsg.id = ev.message_id;
          assistantMsg.content = ev.content;
          assistantMsg.tool_trace = ev.tool_trace || [];
          assistantMsg.citations = ev.citations || [];
          assistantMsg.actions = ev.actions || [];
          if (ev.new_memories?.length) {
            toast(`已自动沉淀 ${ev.new_memories.length} 条长期记忆`);
          }
        }
        hooks.renderChatOnly();
        scrollToBottom();
      }
    );
    await hooks.refreshWorkspace();
  } catch (err) {
    assistantMsg.content = '⚠️ ' + err.message;
    toast(err.message);
  } finally {
    store.streaming = false;
    hooks.renderAll();
    scrollToBottom();
  }
}

export function scrollToBottom() {
  const el = document.getElementById('messagesList');
  if (el) el.scrollTop = el.scrollHeight;
}
