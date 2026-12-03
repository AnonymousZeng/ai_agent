/** 流式对话区、工具调用轨迹、引用溯源与 L1 撤销 / L2 确认交互 */
import { api, esc, openModal, renderMarkdown, streamChatTurn, toast } from './api.js';
import { store } from './state.js';

export function renderChatHTML() {
  const current = store.sessions.find((s) => s.id === store.activeSessionId);
  const title = current ? current.title : '合家 AI · 主动智能体';
  const runningCount = (store.proactive?.tasks || []).filter((t) => t.status === 'running').length;

  const bodyHTML = store.messages.length
    ? store.messages.map(renderMessageHTML).join('')
    : `<div class="empty-hero">
        <h1>你好，${esc(store.user?.name || '')}</h1>
        <p class="sub">${
          store.hasModel
            ? '不仅能聊，更能主动替你干活：直接派发后台深度调研、设定每天自动推飞书的晨报，或管理个人学习、投资与小朋友健康档案。'
            : '请先在右侧「设置」中配置 DeepSeek 或其他模型 API Key，即可解锁自主深度调研与全场景工具调用。'
        }</p>
        <div class="quick-chips">
          <button type="button" class="chip" data-prompt="帮我启动一个后台深度调研任务：调研儿童科学护眼与近视防控最新权威指南，整理成家庭可执行清单并推到飞书">后台深度调研 + 推飞书</button>
          <button type="button" class="chip" data-prompt="帮我创建一个每天早上 7:30 自动运行的每日晨报定时任务，汇总我的信息雷达、到期学习卡、健康与投资提醒并推送到飞书">设每天 7:30 自动晨报</button>
          <button type="button" class="chip" data-prompt="帮我家小朋友建一份健康档案，先问我需要记录哪些基础信息（出生日期、过敏史、常用医院等）">建立小朋友健康档案</button>
          <button type="button" class="chip" data-prompt="查看我今天到期的学习复习卡，直接出一道题考考我">开始今日学习抽考</button>
        </div>
      </div>`;

  return `
    <div class="chat-topbar">
      <div class="row" style="min-width:0">
        <button type="button" class="icon-btn mobile-only" id="toggleSidebar" aria-label="会话列表">☰</button>
        <h2>${esc(title)}</h2>
        ${runningCount ? `<button type="button" class="badge" data-jump-ws="proactive">⚡ ${runningCount} 项后台执行中</button>` : ''}
      </div>
      <div class="tier-switch" title="选择模型能力档位">
        <button type="button" class="${store.tier === 'strong' ? 'on' : ''}" data-tier="strong">深度</button>
        <button type="button" class="${store.tier === 'fast' ? 'on' : ''}" data-tier="fast">快速</button>
      </div>
    </div>
    <div class="messages" id="messagesList">${bodyHTML}</div>
    <div class="composer-wrap">
      ${
        store.pendingAttachment
          ? `<div class="action-card" style="margin-bottom:8px;max-width:860px;margin-left:auto;margin-right:auto">
              <span>📎 <strong>${esc(store.pendingAttachment.filename)}</strong>（已提取 ${store.pendingAttachment.char_count || 0} 字${store.pendingAttachment.doc_id ? ` · 知识库 #${store.pendingAttachment.doc_id}` : ''}）</span>
              <button type="button" class="btn sm" id="clearAttachmentBtn">移除</button>
            </div>`
          : ''
      }
      <form class="composer" id="chatForm">
        <input type="file" id="chatFileInput" accept=".pdf,.docx,.xlsx,.pptx,.txt,.md,.csv,.json,image/*" style="display:none" />
        <button type="button" class="icon-btn" id="chatAttachBtn" title="上传 PDF / Word / Excel / PPT / 图片进行解析" ${store.streaming ? 'disabled' : ''}>📎</button>
        <button type="button" class="icon-btn ${store.voiceListening ? 'voice-on' : ''}" id="chatVoiceBtn" title="${store.voiceListening ? '点击停止语音输入' : '中文语音输入（浏览器原生，免费免配置）'}" ${store.streaming ? 'disabled' : ''}>${store.voiceListening ? '⏹' : '🎤'}</button>
        <textarea id="chatInput" rows="1" placeholder="${
          store.pendingAttachment
            ? '输入你对这份附件的处理要求（留空直接发送则自动提炼核心要点）…'
            : '直接派活：语音说话、设提醒、调研、做 PPT/表格、上传 PDF 或复盘投资…（Enter 发送）'
        }" ${store.streaming ? 'disabled' : ''}></textarea>
        <button type="submit" class="btn primary" ${store.streaming ? 'disabled' : ''}>${store.streaming ? '执行中…' : '发送'}</button>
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
        <summary>自主调用了 ${msg.tool_trace.length} 步工具</summary>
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

  const shownFileIds = new Set((msg.actions || []).filter((a) => a.status === 'applied' && a.file?.id).map((a) => a.file.id));
  const extraFiles = (msg.files || []).filter((f) => f?.download_url && !shownFileIds.has(f.id));
  const filesHTML = extraFiles.length
    ? `<div class="action-strip">${extraFiles
        .map(
          (f) => `<div class="action-card">
            <span>📎 ${esc(f.filename || f.title || '生成文件')}</span>
            <span class="wrap">
              ${f.preview_url ? `<a class="btn sm primary" href="${esc(f.preview_url)}" target="_blank" rel="noopener noreferrer" style="text-decoration:none">👁 在线预览</a>` : ''}
              <a class="btn sm ${f.preview_url ? '' : 'primary'}" href="${esc(f.download_url)}" download="${esc(f.filename || '')}" style="text-decoration:none">⬇ 下载 ${esc((f.file_type || '').toUpperCase())}</a>
            </span>
          </div>`
        )
        .join('')}</div>`
    : '';

  const citesHTML = msg.citations?.length
    ? `<div class="cite-strip">${msg.citations
        .map(
          (c) =>
            `<button type="button" class="cite-chip" data-open-doc="${c.doc_id}">[${c.ref || '•'}] ${esc(c.title)}</button>`
        )
        .join('')}</div>`
    : '';

  const contentHTML = msg.content ? renderMarkdown(msg.content) : '<span class="sub">正在规划并调用工具…</span>';

  return `
    <div class="msg assistant">
      ${traceHTML}
      <div class="bubble">${contentHTML}</div>
      ${actionsHTML}
      ${filesHTML}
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
    const pvBtn = a.file?.preview_url
      ? `<a class="btn sm primary" href="${esc(a.file.preview_url)}" target="_blank" rel="noopener noreferrer" style="text-decoration:none">👁 在线预览</a>`
      : '';
    const dlBtn = a.file?.download_url
      ? `<a class="btn sm ${pvBtn ? '' : 'primary'}" href="${esc(a.file.download_url)}" download="${esc(a.file.filename || '')}" style="text-decoration:none">⬇ 下载 ${esc((a.file.file_type || '').toUpperCase())}</a>`
      : '';
    return `<div class="action-card">
      <span>${esc(a.summary)}</span>
      <span class="wrap">${pvBtn}${dlBtn}<button type="button" class="btn sm" data-undo-act="${esc(a.id)}">撤销</button></span>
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
        <div class="card" style="max-height:56vh;overflow:auto">${renderMarkdown(doc.raw_content)}</div>
      </div>`
    );
  } catch (err) {
    toast(err.message);
  }
}

export async function sendChatMessage(text, hooks) {
  let clean = (text || '').trim();
  const att = store.pendingAttachment;
  if (!clean && !att) return;
  if (store.streaming) return;

  let displayMsg = clean;
  let sendPayload = clean;
  if (att) {
    const req = clean || '请先提炼这份附件最核心的 3~5 条要点（含关键数字、日期、风险或异常项），并给出下一步可执行建议。';
    displayMsg = `📎 ${att.filename}\n${req}`;
    const docTag = att.doc_id ? `（已存入知识库文档 #${att.doc_id}）` : '';
    sendPayload = `我上传了一份附件《${att.filename}》${docTag}。\n要求：${req}\n\n### 附件提取内容\n${(att.extracted_text || '').slice(0, 6500)}`;
    store.pendingAttachment = null;
  }

  if (!store.activeSessionId) {
    const created = await api('/chat/sessions', { method: 'POST', body: { title: (clean || att?.filename || '新对话').slice(0, 26) } });
    store.sessions.unshift(created.session);
    store.activeSessionId = created.session.id;
  }

  store.streaming = true;
  store.messages.push({ role: 'user', content: displayMsg });
  const assistantMsg = { role: 'assistant', content: '', tool_trace: [], citations: [], actions: [], files: [] };
  store.messages.push(assistantMsg);
  hooks.renderAll();
  scrollToBottom();

  try {
    await streamChatTurn(
      store.activeSessionId,
      { content: sendPayload, tier: store.tier },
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
          assistantMsg.files = ev.files || [];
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
