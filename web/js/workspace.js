/** 右侧全场景工作区：主动引擎 / 知识库 / 学习陪练 / 投资复盘 / 多成员健康档案 / 记忆 / 设置（含飞书与搜索） */
import { api, closeModal, esc, openModal, renderMarkdown, toast } from './api.js';
import { store } from './state.js';

const TIER_META = {
  strong: ['深度思考（Strong）', '复杂规划、深度调研、投资与学习陪练（DeepSeek 推荐填 deepseek-chat）'],
  fast: ['快速处理（Fast）', '晨报摘要、记忆提炼、自动出题（留空自动复用 Strong）'],
  vision: ['视觉多模态（Vision）', '可选：接入支持识图的模型（如百炼 qwen-vl-max / Gemini / GPT-4o）'],
  embedding: ['向量检索（Embedding）', '可选：开启 FTS5 + 向量语义混合检索'],
  audio: ['语音转文字（Audio）', '可选：飞书语音转写（如硅基流动免费 SenseVoiceSmall；留空自动尝试飞书原生免费语音识别）'],
};

const STATUS_MAP = { watching: '观察中', holding: '持有跟踪', closed: '已了结' };
const EVENT_LABELS = { checkup: '体检/复查', vaccine: '疫苗接种', illness: '生病/发热', medication: '用药记录', growth: '身高体重' };
const REL_LABELS = { self: '本人', child: '小朋友', partner: '伴侣', parent: '长辈', other: '家人' };

function fmtTime(ts) {
  if (!ts) return '—';
  return new Date(ts * 1000).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export function renderWorkspaceHTML() {
  const unread = store.proactive?.unread_count || 0;
  const pendingRem = (store.proactive?.reminders || []).filter((r) => r.status === 'pending').length;
  const dueStudy = store.study?.due_cards?.length || 0;
  const skillCount = (store.evolution?.skills || []).filter((s) => s.enabled).length;
  const fileCount = (store.files || []).length;
  const todayAlerts = pendingRem + dueStudy + (store.healthUpcoming?.length || 0);

  const secondaryTabs = [
    ['knowledge', '📚 知识'],
    ['study', `🎓 学习${dueStudy ? `(${dueStudy})` : ''}`],
    ['invest', '📈 投资'],
    ['health', '🩺 健康'],
    ['evolution', `🧬 进化${skillCount ? `(${skillCount})` : ''}`],
    ['memory', '🧠 记忆'],
    ['settings', '⚙️ 设置'],
  ];
  const activeSec = secondaryTabs.find(([k]) => k === store.wsTab);
  const moreLabel = activeSec ? `${activeSec[1].replace(/^[^\u4e00-\u9fa5A-Za-z]+/, '')} ▾` : '更多 ▾';

  let content = '';
  if (store.wsTab === 'today') content = renderTodayPane();
  else if (store.wsTab === 'proactive') content = renderProactivePane();
  else if (store.wsTab === 'files') content = renderFilesPane();
  else if (store.wsTab === 'evolution') content = renderEvolutionPane();
  else if (store.wsTab === 'knowledge') content = renderKnowledgePane();
  else if (store.wsTab === 'study') content = renderStudyPane();
  else if (store.wsTab === 'invest') content = renderInvestPane();
  else if (store.wsTab === 'health') content = renderHealthPane();
  else if (store.wsTab === 'memory') content = renderMemoryPane();
  else content = renderSettingsPane();

  return `
    <div class="ws-tabs">
      <button type="button" class="${store.wsTab === 'today' ? 'on' : ''}" data-ws-tab="today">今日${todayAlerts ? `(${todayAlerts})` : ''}</button>
      <button type="button" class="${store.wsTab === 'proactive' ? 'on' : ''}" data-ws-tab="proactive">主动${unread ? `(${unread})` : ''}</button>
      <button type="button" class="${store.wsTab === 'files' ? 'on' : ''}" data-ws-tab="files">文件${fileCount ? `(${fileCount})` : ''}</button>
      <button type="button" class="${activeSec ? 'on' : ''}" id="toggleMoreTabs">${moreLabel}</button>
    </div>
    ${
      store.moreMenuOpen
        ? `<div class="ws-more-drawer">
            ${secondaryTabs
              .map(
                ([k, label]) =>
                  `<button type="button" class="ws-more-pill ${store.wsTab === k ? 'on' : ''}" data-ws-tab="${k}">${label}</button>`
              )
              .join('')}
          </div>`
        : ''
    }
    <div class="ws-body">${content}</div>
  `;
}

/* ==================== 0. 今日一屏总览首页（V8 私人秘书视图） ==================== */
function renderTodayPane() {
  const now = new Date();
  const weekdays = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
  const dateLabel = `${now.getMonth() + 1}月${now.getDate()}日 ${weekdays[now.getDay()]}`;
  const p = store.proactive || { tasks: [], scheduled_jobs: [], reminders: [], notifications: [] };
  const pendingRems = (p.reminders || []).filter((r) => r.status === 'pending');
  const dueCards = store.study?.due_cards || [];
  const theses = store.invest?.theses || [];
  const upcomingHealth = store.healthUpcoming || [];
  const profiles = store.healthProfiles || [];
  const hasBriefingJob = (p.scheduled_jobs || []).some((j) => j.job_type === 'briefing' && j.enabled);
  const feishuOn = store.feishuConfig?.enabled && store.feishuConfig?.webhook_url;
  const recentFiles = (store.files || []).slice(0, 2);

  return `
    <div class="row">
      <h3>今日总览 · ${dateLabel}</h3>
      <span class="badge ${feishuOn ? '' : 'warn'}">${feishuOn ? '飞书在线' : '未配飞书'}</span>
    </div>

    ${
      !hasBriefingJob
        ? `<div class="card stack" style="border-left:4px solid var(--green);background:#f2f6ef">
            <strong>✨ 还没开启每天主动守望？</strong>
            <p class="sub">一点即可开启每日 08:00 飞书晨报（待办+疫苗+持仓+抽考）与每周日深夜自动自我进化，告别手动配置。</p>
            <div class="wrap">
              <button type="button" class="btn sm primary" id="enableAutopilotBtn">一键开启自动守望</button>
              <button type="button" class="btn sm" id="runBriefingNow">先试发一份晨报</button>
            </div>
          </div>`
        : `<div class="wrap">
            <button type="button" class="btn sm primary" id="runBriefingNow">⚡ 立即生成今日晨报</button>
            <button type="button" class="btn sm" id="openNewReminder">＋ 设个提醒</button>
            <button type="button" class="btn sm" data-ws-tab="settings">⚙️ 设置</button>
          </div>`
    }

    <div class="stack">
      <div class="row">
        <strong style="font-size:13px">⏰ 待办与提醒（${pendingRems.length}）</strong>
        <button type="button" class="btn sm" id="openNewReminder">＋ 新建</button>
      </div>
      ${
        pendingRems.length
          ? pendingRems
              .slice(0, 4)
              .map(
                (r) => `<div class="card row">
                  <div style="min-width:0">
                    <div class="card-title">${esc(r.title)}</div>
                    <div class="sub" style="font-size:12px">${r.overdue ? '<span class="badge err">已逾期</span> ' : ''}${esc(r.due_label)}</div>
                  </div>
                  <button type="button" class="btn sm" data-toggle-rem="${r.id}" data-done="1">✓ 完成</button>
                </div>`
              )
              .join('')
          : '<div class="card sub">今天暂无待办提醒。直接发文字或点 🎤 说话：“明天下午 3 点提醒我带果果打疫苗”。</div>'
      }
    </div>

    <div class="grid2">
      <div class="card stack" style="cursor:pointer" data-ws-tab="study">
        <div class="sub">🎓 到期学习抽考</div>
        <div class="stat-val">${dueCards.length} <span style="font-size:13px;font-weight:500">张</span></div>
        <div class="sub" style="font-size:12px">${dueCards.length ? '点此开始 1 分钟抽考 →' : '今日已全部复习完'}</div>
      </div>
      <div class="card stack" style="cursor:pointer" data-ws-tab="invest">
        <div class="sub">📈 持仓研究档案</div>
        <div class="stat-val">${theses.length} <span style="font-size:13px;font-weight:500">只</span></div>
        <div class="sub" style="font-size:12px">${theses.length ? '点此查看逻辑与复盘 →' : '对话一句即可自动建档'}</div>
      </div>
    </div>

    ${
      theses.length === 0
        ? `<div class="card row">
            <span class="sub">聊过的持仓还没建结构化档案</span>
            <button type="button" class="btn sm" data-prompt="帮我把我长期记忆里提到的持仓股票自动建立投资研究档案（写入结构化投资档案并查一下当前实时行情），建好后告诉我">💬 一键对话建档</button>
          </div>`
        : ''
    }

    <div class="stack">
      <div class="row">
        <strong style="font-size:13px">🩺 家人健康守望（${profiles.length} 人）</strong>
        <button type="button" class="btn sm" data-ws-tab="health">查看档案</button>
      </div>
      ${
        upcomingHealth.length
          ? upcomingHealth
              .slice(0, 3)
              .map(
                (e) => `<div class="card">
                  <div class="row">
                    <span class="card-title">${esc(e.profile_name)} · ${esc(e.title)}</span>
                    <span class="badge warn">${esc(e.next_due_date)}</span>
                  </div>
                </div>`
              )
              .join('')
          : `<div class="card row">
              <span class="sub">近 14 天暂无已登记的临期复查/疫苗提醒</span>
              <button type="button" class="btn sm" data-prompt="检查一下我家小朋友档案，告诉我接下来 1~2 个月需要关注哪些疫苗或儿保节点，并帮我设好提醒">查疫苗节点</button>
            </div>`
      }
    </div>

    ${
      recentFiles.length
        ? `<div class="stack">
            <div class="row">
              <strong style="font-size:13px">📎 最近交付文件</strong>
              <button type="button" class="btn sm" data-ws-tab="files">全部文件</button>
            </div>
            ${recentFiles
              .map(
                (f) => `<div class="card row">
                  <span class="card-title" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(f.title)}</span>
                  <span class="wrap" style="flex:none">
                    ${f.preview_url ? `<a class="btn sm primary" href="${esc(f.preview_url)}" target="_blank" rel="noopener noreferrer" style="text-decoration:none">👁 预览</a>` : ''}
                    <a class="btn sm ${f.preview_url ? '' : 'primary'}" href="${esc(f.download_url)}" download="${esc(f.filename)}" style="text-decoration:none">⬇ 下载</a>
                  </span>
                </div>`
              )
              .join('')}
          </div>`
        : ''
    }
  `;
}

/* ==================== 1.2 线上办公文件交付面板（PPT / Word / Excel） ==================== */
function fmtBytes(n) {
  if (!n) return '0 B';
  if (n < 1024) return n + ' B';
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
  return (n / (1024 * 1024)).toFixed(1) + ' MB';
}

function renderFilesPane() {
  const list = store.files || [];
  const typeLabel = { pptx: 'PPT 演示', docx: 'Word 文档', xlsx: 'Excel 表格', html: '交互看板' };
  return `
    <div class="row">
      <h3>办公文件与可视化交付</h3>
      <span class="badge">${list.length} 份</span>
    </div>
    <p class="sub">支持生成带高清中文图表的 PPT / Word / Excel，以及可在线筛选排序的交互式 HTML 看板。</p>
    <div class="wrap">
      <button type="button" class="btn sm primary" data-prompt="帮我结合我的投资持仓与最新实时行情，制作一份带高清中文数据图表的 6 页商务 PPT（.pptx）">＋ 做带图 PPT</button>
      <button type="button" class="btn sm" data-prompt="查一下我持仓股票的实时行情和估值，生成一份可在线预览、带图表和可排序表格的交互式 HTML 看板（.html）">＋ 做交互看板</button>
      <button type="button" class="btn sm" data-prompt="帮我写一份结构化的工作周报/复盘汇报 Word 文档（.docx），需要含关键指标图表或表格">＋ 写 Word 汇报</button>
      <button type="button" class="btn sm" data-prompt="查一下我持仓股票的实时行情，帮我制作一份带汇总公式的 Excel 跟踪表格（.xlsx）">＋ 做 Excel 表格</button>
    </div>
    <div class="stack">
      ${
        list.length
          ? list
              .map(
                (f) => `<div class="card">
                  <div class="row">
                    <span class="card-title">${esc(f.title)}</span>
                    <span class="badge">${esc(typeLabel[f.file_type] || f.file_type.toUpperCase())}</span>
                  </div>
                  <div class="sub" style="font-size:12px;margin-top:4px">${esc(f.filename)} · ${fmtBytes(f.size_bytes)} · ${fmtTime(f.created_at)}</div>
                  ${f.summary ? `<p class="sub" style="margin-top:4px">${esc(f.summary)}</p>` : ''}
                  <div class="wrap" style="margin-top:8px">
                    ${f.preview_url ? `<a class="btn sm primary" href="${esc(f.preview_url)}" target="_blank" rel="noopener noreferrer" style="text-decoration:none">👁 在线预览</a>` : ''}
                    <a class="btn sm ${f.preview_url ? '' : 'primary'}" href="${esc(f.download_url)}" download="${esc(f.filename)}" style="text-decoration:none">⬇ 下载文件</a>
                    <button type="button" class="btn sm danger" data-del-file="${esc(f.id)}">删除</button>
                  </div>
                </div>`
              )
              .join('')
          : '<div class="card sub">还没有生成的办公文件。点上方快捷按钮或在飞书直接让助理生成带图 PPT / 交互看板 / Word / Excel！</div>'
      }
    </div>
  `;
}

/* ==================== 1.5 自我进化面板（V3） ==================== */
function renderEvolutionPane() {
  const ev = store.evolution || { skills: [], reflections: [], runs: [] };
  const activeRefs = (ev.reflections || []).filter((r) => r.status === 'active');
  const hasAutoEvoJob = (store.proactive?.scheduled_jobs || []).some((j) => j.job_type === 'self_evolution' && j.enabled);
  return `
    <div class="row">
      <h3>自我进化引擎</h3>
      <button type="button" class="btn sm primary" id="runEvolutionNow">🧬 立即自我整理</button>
    </div>
    <p class="sub">智能体从你的纠正、撤销和工具异常中自动沉淀 SOP 技能与错题教训，也可定期自动自我整理并审计能力缺口。</p>
    ${
      hasAutoEvoJob
        ? '<div class="insight-pill">✅ 已开启定期自动自我进化整理（每周日深夜后台静默巩固记忆与技能）。</div>'
        : '<div class="card row"><span class="sub">尚未开启定期自动进化整理</span><button type="button" class="btn sm" id="enableWeeklyEvolution">⏰ 开启每周自动进化</button></div>'
    }

    <div class="grid2">
      <div class="stat-box"><div class="sub">已掌握技能 SOP</div><div class="stat-val">${ev.skills.length}</div></div>
      <div class="stat-box"><div class="sub">待吸收反思教训</div><div class="stat-val">${activeRefs.length}</div></div>
    </div>

    <div class="stack">
      <div class="row">
        <strong style="font-size:13px">动态技能库（Playbooks）</strong>
        <button type="button" class="btn sm" id="openNewSkill">＋ 自定义技能</button>
      </div>
      ${
        ev.skills.length
          ? ev.skills
              .map(
                (s) => `<div class="card">
                  <div class="row">
                    <span class="card-title">${esc(s.name)} <span class="badge">v${s.version}</span></span>
                    <span class="badge ${s.enabled ? '' : 'warn'}">${s.auto_evolved ? '自动进化' : '手动'} · ${s.enabled ? '启用' : '停用'}</span>
                  </div>
                  <div class="sub" style="font-size:12px;margin-top:3px">触发：${esc(s.trigger_hint || '全局')} · 已复用 ${s.use_count} 次</div>
                  <p class="sub" style="margin-top:6px;white-space:pre-wrap">${esc(s.instructions.slice(0, 220))}${s.instructions.length > 220 ? '…' : ''}</p>
                  <div class="wrap" style="margin-top:8px">
                    <button type="button" class="btn sm" data-edit-skill="${s.id}">编辑</button>
                    <button type="button" class="btn sm" data-toggle-skill="${s.id}" data-enabled="${s.enabled ? 1 : 0}">${s.enabled ? '停用' : '启用'}</button>
                    ${s.version > 1 ? `<button type="button" class="btn sm" data-rollback-skill="${s.id}">回滚上版</button>` : ''}
                    <button type="button" class="btn sm danger" data-del-skill="${s.id}">删</button>
                  </div>
                </div>`
              )
              .join('')
          : '<div class="card sub">尚无技能 SOP。在飞书或网页里教它一次你的做事标准（例如“以后查持仓先按涨跌幅排序，只展开异动超 3% 的”），它就会自动沉淀成专属技能！</div>'
      }
    </div>

    <div class="stack">
      <strong style="font-size:13px">反思错题本 & 能力缺口（${ev.reflections.length}）</strong>
      ${
        ev.reflections.length
          ? ev.reflections
              .slice(0, 10)
              .map(
                (r) => `<div class="card" style="${r.status === 'active' ? 'border-left:3px solid #c98c2b' : 'opacity:0.7'}">
                  <div class="row">
                    <span class="badge ${r.status === 'active' ? 'warn' : ''}">${esc(r.source_type)} · ${r.status === 'active' ? '生效中' : r.status === 'applied' ? '已吸收' : '已忽略'}</span>
                    <span class="sub" style="font-size:11px">${fmtTime(r.created_at)}</span>
                  </div>
                  <p style="margin-top:6px;font-size:13px"><strong>教训：</strong>${esc(r.lesson)}</p>
                  ${r.capability_gap ? `<div class="sub" style="font-size:12px;color:var(--danger);margin-top:4px">能力缺口：${esc(r.capability_gap)}</div>` : ''}
                  ${r.status === 'active' ? `<div class="wrap" style="margin-top:6px"><button type="button" class="btn sm" data-dismiss-ref="${r.id}">忽略此条</button></div>` : ''}
                </div>`
              )
              .join('')
          : '<div class="card sub">暂无反思记录。当出现工具异常、用户撤销或纠正时会自动记录。</div>'
      }
    </div>

    ${
      ev.runs.length
        ? `<div class="stack">
            <strong style="font-size:13px">自我进化日志</strong>
            ${ev.runs
              .slice(0, 5)
              .map(
                (run) => `<div class="card">
                  <div class="row"><span class="badge">${run.run_type === 'scheduled' ? '夜间自动' : '手动触发'}</span><span class="sub" style="font-size:11px">${fmtTime(run.created_at)}</span></div>
                  <p class="sub" style="margin-top:4px">${esc(run.summary)}</p>
                  <div class="sub" style="font-size:12px;margin-top:4px">记忆提纯 ${run.memories_merged} · 技能升级 ${run.skills_updated} · 缺口 ${run.gaps_found}</div>
                </div>`
              )
              .join('')}
          </div>`
        : ''
    }
  `;
}

/* ==================== 1. 主动智能引擎面板 ==================== */
function renderProactivePane() {
  const p = store.proactive || { tasks: [], watch_sources: [], watch_rules: [], scheduled_jobs: [], reminders: [], notifications: [], unread_count: 0 };
  const feishuOn = store.feishuConfig?.enabled && store.feishuConfig?.webhook_url;
  const rems = p.reminders || [];
  const pendingRems = rems.filter((r) => r.status === 'pending');
  const rules = p.watch_rules || [];
  const ruleLabel = { stock_move: '股价异动', stock_announcement: '新公告预警', rss_keyword: 'RSS关键词' };

  return `
    <div class="row">
      <h3>主动智能引擎</h3>
      <span class="badge ${feishuOn ? '' : 'warn'}">${feishuOn ? '飞书已连通' : '未配飞书'}</span>
    </div>
    <div class="grid2">
      <button type="button" class="btn primary" id="runBriefingNow">⚡ 立即生成晨报</button>
      <button type="button" class="btn" id="openMultiAgent">🤖 多Agent协同</button>
    </div>
    <div class="wrap">
      <button type="button" class="btn sm" id="openDeepResearch">🔬 派发深度调研</button>
      <button type="button" class="btn sm" id="openNewWatchRule">🚨 设异动预警</button>
      <button type="button" class="btn sm" id="checkWatchRulesNow">巡检预警规则</button>
    </div>

    <div class="stack">
      <div class="row">
        <strong style="font-size:13px">🚨 事件与异动守望规则（${rules.length}）</strong>
        <button type="button" class="btn sm" id="openNewWatchRule">＋ 新建规则</button>
      </div>
      ${
        rules.length
          ? rules
              .map(
                (r) => `<div class="card">
                  <div class="row">
                    <span class="card-title">${esc(r.name)} <span class="badge">${esc(ruleLabel[r.rule_type] || r.rule_type)}</span></span>
                    <span class="badge ${r.enabled ? '' : 'warn'}">${r.enabled ? '守望中' : '已暂停'}</span>
                  </div>
                  <div class="sub" style="font-size:12px;margin-top:4px">目标：${esc(r.target)} · 冷却 ${r.cooldown_minutes} 分钟${r.last_triggered_at ? ` · 上次预警 ${fmtTime(r.last_triggered_at)}` : ''}</div>
                  <div class="wrap" style="margin-top:8px">
                    <button type="button" class="btn sm" data-toggle-rule="${r.id}" data-enabled="${r.enabled ? 1 : 0}">${r.enabled ? '暂停' : '启用'}</button>
                    <button type="button" class="btn sm danger" data-del-rule="${r.id}">删除</button>
                  </div>
                </div>`
              )
              .join('')
          : '<div class="card sub">暂无事件预警。设一条“持仓涨跌超 ±5% 或发新公告立即推飞书”，盘中异动第一时间通知你。</div>'
      }
    </div>

    <div class="stack">
      <div class="row">
        <strong style="font-size:13px">待办与一次性提醒（待办 ${pendingRems.length}）</strong>
        <button type="button" class="btn sm" id="openNewReminder">＋ 设提醒</button>
      </div>
      ${
        rems.length
          ? rems
              .slice(0, 8)
              .map((r) => {
                const isDone = r.status === 'done';
                const badgeCls = r.overdue ? 'err' : r.priority === 'high' ? 'warn' : '';
                return `<div class="card" style="${isDone ? 'opacity:0.6' : ''}">
                  <div class="row">
                    <span class="card-title" style="${isDone ? 'text-decoration:line-through' : ''}">${esc(r.title)}</span>
                    <span class="badge ${badgeCls}">${isDone ? '已完成' : r.overdue ? '已逾期' : esc(r.due_label)}</span>
                  </div>
                  ${r.note ? `<div class="sub" style="font-size:12px;margin-top:4px">${esc(r.note)}</div>` : ''}
                  <div class="wrap" style="margin-top:8px">
                    <button type="button" class="btn sm" data-toggle-rem="${r.id}" data-done="${isDone ? 0 : 1}">${isDone ? '重新打开' : '✓ 完成'}</button>
                    <button type="button" class="btn sm danger" data-del-rem="${r.id}">删</button>
                  </div>
                </div>`;
              })
              .join('')
          : '<div class="card sub">暂无待办提醒。直接对助手说“明天下午 3 点提醒我带果果复查”，到期自动推飞书。</div>'
      }
    </div>

    <div class="stack">
      <div class="row">
        <strong style="font-size:13px">后台自主任务（${p.tasks.length}）</strong>
      </div>
      ${
        p.tasks.length
          ? p.tasks
              .slice(0, 6)
              .map((t) => {
                const badgeCls = t.status === 'failed' ? 'err' : t.status === 'running' ? 'warn' : '';
                const statusTxt = t.status === 'running' ? `执行中 ${t.progress_pct}%` : t.status === 'completed' ? '已完成' : '失败';
                return `<div class="card">
                  <div class="row">
                    <span class="card-title">${esc(t.title)}</span>
                    <span class="badge ${badgeCls}">${statusTxt}</span>
                  </div>
                  ${t.status === 'running' ? `<div class="progress-bar"><div style="width:${t.progress_pct}%"></div></div>` : ''}
                  ${t.steps?.length ? `<div class="sub" style="font-size:12px;margin-top:4px">${esc(t.steps[t.steps.length - 1].label)}：${esc(t.steps[t.steps.length - 1].detail)}</div>` : ''}
                  ${t.error ? `<div class="error-text">${esc(t.error)}</div>` : ''}
                  <div class="wrap" style="margin-top:8px">
                    ${t.result_markdown ? `<button type="button" class="btn sm primary" data-view-task="${esc(t.id)}">阅读成品报告</button>` : ''}
                    ${t.result_doc_id ? `<button type="button" class="btn sm" data-open-doc="${t.result_doc_id}">打开知识库文档</button>` : ''}
                  </div>
                </div>`;
              })
              .join('')
          : '<div class="card sub">还没有后台任务。点「🔬 派发深度调研」或在聊天中让它去全网调研，它会在后台自主搜集、写报告并推飞书。</div>'
      }
    </div>

    <div class="stack">
      <div class="row">
        <strong style="font-size:13px">定时自动化（${p.scheduled_jobs.length}）</strong>
        <button type="button" class="btn sm" id="openNewJob">＋ 定时任务</button>
      </div>
      ${
        p.scheduled_jobs.length
          ? p.scheduled_jobs
              .map(
                (j) => `<div class="card">
                  <div class="row">
                    <span class="card-title">${esc(j.name)}</span>
                    <span class="badge ${j.enabled ? '' : 'warn'}">${j.enabled ? '运行中' : '已暂停'}</span>
                  </div>
                  <div class="sub" style="font-size:12px">Cron: <code>${esc(j.cron_expr)}</code> · 下次运行：${fmtTime(j.next_run_at)}</div>
                  <div class="wrap" style="margin-top:8px">
                    <button type="button" class="btn sm" data-toggle-job="${j.id}" data-enabled="${j.enabled ? 1 : 0}">${j.enabled ? '暂停' : '启用'}</button>
                    <button type="button" class="btn sm danger" data-del-job="${j.id}">删除</button>
                  </div>
                </div>`
              )
              .join('')
          : '<div class="card sub">暂无定时任务。点「＋ 定时任务」设定每天 07:30 自动晨报推飞书。</div>'
      }
    </div>

    <div class="stack">
      <div class="row">
        <strong style="font-size:13px">信息雷达订阅（${p.watch_sources.length}）</strong>
        <button type="button" class="btn sm" id="openNewWatch">＋ 添加雷达</button>
      </div>
      ${
        p.watch_sources.length
          ? p.watch_sources
              .map(
                (s) => `<div class="card row">
                  <div style="min-width:0">
                    <div class="card-title">${esc(s.name)} <span class="badge">${s.kind === 'rss' ? 'RSS' : '关键词'}</span></div>
                    <div class="sub" style="font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(s.target)}</div>
                  </div>
                  <button type="button" class="btn sm danger" data-del-watch="${s.id}">删</button>
                </div>`
              )
              .join('')
          : '<div class="card sub">添加你关心的行业关键词、股票标的或 RSS 源，晨报会自动帮你巡检精选。</div>'
      }
    </div>

    <div class="stack">
      <div class="row">
        <strong style="font-size:13px">主动消息记录（未读 ${p.unread_count}）</strong>
        ${p.unread_count ? '<button type="button" class="btn sm" id="markAllRead">全部已读</button>' : ''}
      </div>
      ${
        p.notifications.length
          ? p.notifications
              .slice(0, 8)
              .map(
                (n) => `<div class="card" style="${n.read ? '' : 'border-left:3px solid var(--green)'}">
                  <div class="row">
                    <span class="card-title">${esc(n.title)}</span>
                    <span class="sub" style="font-size:11px">${fmtTime(n.created_at)}${n.pushed_feishu ? ' · 已推飞书' : ''}</span>
                  </div>
                  <p class="sub" style="margin-top:4px">${esc(n.body.slice(0, 120))}…</p>
                  <div class="wrap" style="margin-top:6px">
                    <button type="button" class="btn sm" data-view-notif="${n.id}">查看全文</button>
                  </div>
                </div>`
              )
              .join('')
          : '<div class="card sub">主动生成的晨报、预警和调研成果会汇集在这里。</div>'
      }
    </div>
  `;
}

/* ==================== 2. 知识库面板 ==================== */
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
                      <button type="button" class="btn sm" data-open-doc="${h.doc_id}">查看</button>
                      <button type="button" class="btn sm" data-ask-doc="${esc(h.title)}">追问</button>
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
      <input id="kbSearchInput" type="search" placeholder="关键词或语义检索…" />
      <button type="submit" class="btn sm primary" style="white-space:nowrap">检索</button>
    </form>
    ${hitsHTML}
    <div class="stack">
      <div class="sub">已沉淀（${docs.length} 篇）</div>
      ${
        docs.length
          ? docs
              .map(
                (d) => `<div class="card">
                  <div class="row">
                    <div class="card-title">${esc(d.title)}</div>
                    <span class="badge">${d.source_type === 'url' ? '网页' : d.source_type === 'digest' ? '主动产出' : '笔记'}</span>
                  </div>
                  <p class="sub">${esc(d.summary || '')}</p>
                  <div class="wrap" style="margin-top:8px">
                    <button type="button" class="btn sm" data-open-doc="${d.id}">查看</button>
                    <button type="button" class="btn sm" data-gen-cards="${d.id}" data-doc-title="${esc(d.title)}">生成学习卡</button>
                    <button type="button" class="btn sm" data-edit-doc="${d.id}">编辑</button>
                    <button type="button" class="btn sm danger" data-del-doc="${d.id}">删</button>
                  </div>
                </div>`
              )
              .join('')
          : '<div class="card sub">还没有保存资料。</div>'
      }
    </div>
  `;
}

/* ==================== 3. 学习陪练面板 ==================== */
function renderStudyPane() {
  const { goals = [], due_cards = [], cards = [] } = store.study || {};
  return `
    <div class="row">
      <h3>学习陪练（间隔重复）</h3>
      <div class="wrap">
        <button type="button" class="btn sm primary" id="openNewGoal">＋ 目标</button>
        ${goals.length ? '<button type="button" class="btn sm" id="openNewCard">＋ 卡片</button>' : ''}
      </div>
    </div>

    ${
      due_cards.length
        ? `<div class="card" style="border-left:3px solid var(--green)">
            <div class="row">
              <strong>今日待复习：${due_cards.length} 张卡片</strong>
              <button type="button" class="btn sm primary" data-quiz-card="${due_cards[0].id}">开始抽考 →</button>
            </div>
            <p class="sub" style="margin-top:4px">${esc(due_cards[0].goal_title)} · ${esc(due_cards[0].prompt.slice(0, 60))}</p>
          </div>`
        : '<div class="insight-pill">今日暂无到期学习卡。可从「知识」中选一篇资料点「生成学习卡」，或在对话里让 AI 出题。</div>'
    }

    <div class="stack">
      <strong style="font-size:13px">学习目标（${goals.length}）</strong>
      ${
        goals.length
          ? goals
              .map(
                (g) => `<div class="card">
                  <div class="row">
                    <span class="card-title">${esc(g.title)}</span>
                    <span class="badge">${g.due_count} 待复习 / 共 ${g.card_count} 卡</span>
                  </div>
                  ${g.description ? `<p class="sub">${esc(g.description)}</p>` : ''}
                  <div class="wrap" style="margin-top:8px">
                    <button type="button" class="btn sm" data-archive-goal="${g.id}">结束目标</button>
                  </div>
                </div>`
              )
              .join('')
          : '<div class="card sub">建立一个学习目标后，就能把知识库笔记一键转为 AI 陪练卡，并自动按遗忘曲线提醒复习。</div>'
      }
    </div>

    ${
      cards.length
        ? `<div class="stack">
            <strong style="font-size:13px">全部学习卡（${cards.length}）</strong>
            ${cards
              .slice(0, 12)
              .map(
                (c) => `<div class="card">
                  <div class="sub" style="font-size:12px">${esc(c.goal_title)} · 下次复习：${fmtTime(c.due_at)}${c.last_score != null ? ` · 上次 ${c.last_score}分` : ''}</div>
                  <div class="card-title" style="margin-top:4px">${esc(c.prompt)}</div>
                  <div class="wrap" style="margin-top:8px">
                    <button type="button" class="btn sm primary" data-quiz-card="${c.id}">练习作答</button>
                    <button type="button" class="btn sm danger" data-del-card="${c.id}">删除</button>
                  </div>
                </div>`
              )
              .join('')}
          </div>`
        : ''
    }
  `;
}

/* ==================== 4. 投资研究与复盘面板 ==================== */
function renderInvestPane() {
  const { theses = [], upcoming = [] } = store.invest || {};
  return `
    <div class="row">
      <h3>投资研究与复盘</h3>
      <button type="button" class="btn sm primary" id="openNewThesis">＋ 建标的档案</button>
    </div>
    ${
      upcoming.length
        ? `<div class="insight-pill">临期复盘：${upcoming.map((u) => `${esc(u.name)}(${esc(u.target_review_date)})`).join('、')}</div>`
        : ''
    }
    <div class="stack">
      ${
        theses.length
          ? theses
              .map(
                (t) => `<div class="card">
                  <div class="row">
                    <span class="card-title">${esc(t.name)} ${t.symbol ? `<span class="sub">(${esc(t.symbol)})</span>` : ''}</span>
                    <span class="badge">${STATUS_MAP[t.status] || t.status}</span>
                  </div>
                  <p class="sub" style="margin-top:4px">${esc(t.thesis.slice(0, 120))}</p>
                  ${t.invalidation_conditions ? `<div class="sub" style="font-size:12px;margin-top:4px;color:var(--amber-ink)">失效条件：${esc(t.invalidation_conditions.slice(0, 90))}</div>` : ''}
                  <div class="sub" style="font-size:12px;margin-top:4px">预定复盘：${esc(t.target_review_date || '未设')} · 已复盘 ${t.review_count || 0} 次</div>
                  <div class="wrap" style="margin-top:8px">
                    <button type="button" class="btn sm" data-view-thesis="${t.id}">详情与魔鬼质询</button>
                    <button type="button" class="btn sm primary" data-review-thesis="${t.id}">写复盘</button>
                    <button type="button" class="btn sm danger" data-del-thesis="${t.id}">删</button>
                  </div>
                </div>`
              )
              .join('')
          : '<div class="card sub">记录投资标的核心逻辑、失效条件和复盘日期；系统会自动做“魔鬼代言人”反方质询，到期提醒复盘，并将教训沉淀进个人原则库。</div>'
      }
    </div>
  `;
}

/* ==================== 5. 多成员健康档案（含小朋友）面板 ==================== */
function renderHealthPane() {
  const profs = store.healthProfiles || [];
  const activeProf = profs.find((p) => p.id === store.activeProfileId) || profs[0];
  const isSelf = !activeProf || activeProf.relation === 'self';
  const a = store.healthAnalytics;
  const logs = store.healthLogs || [];
  const events = (store.healthEvents || []).filter((e) => !activeProf || e.profile_id === activeProf.id);
  const upcoming = store.healthUpcoming || [];

  return `
    <div class="row">
      <h3>健康与家人档案</h3>
      <button type="button" class="btn sm" id="openNewProfile">＋ 添成员/娃</button>
    </div>
    <div class="wrap">
      ${profs
        .map(
          (p) =>
            `<button type="button" class="btn sm ${activeProf && p.id === activeProf.id ? 'primary' : ''}" data-sel-profile="${p.id}">${esc(p.name)}·${REL_LABELS[p.relation] || p.relation}</button>`
        )
        .join('')}
    </div>

    ${
      activeProf
        ? `<div class="card">
            <div class="row">
              <strong>${esc(activeProf.name)}（${REL_LABELS[activeProf.relation] || activeProf.relation}）</strong>
              <button type="button" class="btn sm primary" data-new-event="${activeProf.id}">＋ 记体检/疫苗/用药</button>
            </div>
            <div class="sub" style="font-size:12px;margin-top:4px">
              出生日期：${esc(activeProf.birth_date || '未填')} · 血型：${esc(activeProf.blood_type || '未填')} · 过敏史：${esc(activeProf.allergies || '无记录')}
            </div>
            ${activeProf.notes ? `<p class="sub" style="margin-top:4px">${esc(activeProf.notes)}</p>` : ''}
          </div>`
        : ''
    }

    ${
      upcoming.length
        ? `<div class="insight-pill">临期健康提醒：${upcoming.map((u) => `${esc(u.profile_name)}·${esc(u.title)}(${esc(u.next_due_date)})`).join('；')}</div>`
        : ''
    }

    ${
      isSelf
        ? `<div class="row">
            <strong style="font-size:13px">每日睡眠与精力</strong>
            <div class="wrap">
              <button type="button" class="btn sm ${store.healthDays === 14 ? 'primary' : ''}" data-hdays="14">14天</button>
              <button type="button" class="btn sm ${store.healthDays === 30 ? 'primary' : ''}" data-hdays="30">30天</button>
              <button type="button" class="btn sm primary" id="openHealthForm">＋ 记状态</button>
            </div>
          </div>
          <div class="grid2">
            <div class="stat-box"><div class="sub">近7天平均睡眠</div><div class="stat-val">${a?.avg_sleep_7d != null ? a.avg_sleep_7d + ' h' : '—'}</div></div>
            <div class="stat-box"><div class="sub">近7天平均精力</div><div class="stat-val">${a?.avg_energy_7d != null ? a.avg_energy_7d + ' / 5' : '—'}</div></div>
          </div>
          ${(a?.insights || []).map((t) => `<div class="insight-pill">${esc(t)}</div>`).join('')}
          ${a ? renderHealthSVG(a.series || []) : ''}`
        : ''
    }

    <div class="stack">
      <strong style="font-size:13px">${activeProf ? esc(activeProf.name) : ''}健康事件时间线（${events.length}）</strong>
      ${
        events.length
          ? events
              .map(
                (e) => `<div class="card">
                  <div class="row">
                    <span class="card-title">${esc(e.title)}</span>
                    <span class="badge">${EVENT_LABELS[e.kind] || e.kind}</span>
                  </div>
                  <div class="sub" style="font-size:12px">日期：${esc(e.event_date)}${e.next_due_date ? ` · 下次复查/接种：${esc(e.next_due_date)}` : ''}</div>
                  ${e.details ? `<p class="sub" style="margin-top:4px">${esc(e.details)}</p>` : ''}
                  <div class="row" style="justify-content:flex-end;margin-top:6px">
                    <button type="button" class="btn sm danger" data-del-event="${e.id}">删除</button>
                  </div>
                </div>`
              )
              .join('')
          : '<div class="card sub">暂无体检、疫苗、身高体重或生病用药记录。也可以直接在对话框说“记录小朋友今天发烧38.5℃，吃了布洛芬，3天后复查”。</div>'
      }
    </div>

    ${
      isSelf && logs.length
        ? `<div class="stack">
            <strong style="font-size:13px">近期日常状态</strong>
            ${logs
              .slice(0, 8)
              .map(
                (l) => `<div class="card">
                  <div class="row">
                    <strong>${esc(l.day)}</strong>
                    <span class="sub">${[l.sleep_hours != null ? `睡眠 ${l.sleep_hours}h` : '', l.energy != null ? `精力 ${l.energy}/5` : ''].filter(Boolean).join(' · ')}</span>
                  </div>
                  ${l.habits?.length ? `<div class="wrap" style="margin-top:4px">${l.habits.map((h) => `<span class="badge">${esc(h)}</span>`).join('')}</div>` : ''}
                  ${l.note ? `<p class="sub" style="margin-top:4px">${esc(l.note)}</p>` : ''}
                  <div class="row" style="justify-content:flex-end;margin-top:6px"><button type="button" class="btn sm danger" data-del-health="${l.id}">删除</button></div>
                </div>`
              )
              .join('')}
          </div>`
        : ''
    }
  `;
}

function renderHealthSVG(series) {
  if (!series.length) return '';
  const w = 340, h = 110, padX = 14, padY = 14;
  const step = (w - padX * 2) / Math.max(1, series.length);
  const bars = series
    .map((d, i) => {
      if (d.sleep_hours == null) return '';
      const barH = Math.min(1, d.sleep_hours / 10) * (h - padY * 2);
      const x = padX + i * step + 2;
      const y = h - padY - barH;
      return `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(4, step - 4).toFixed(1)}" height="${barH.toFixed(1)}" rx="3" fill="#cfe0c6"><title>${d.day}: ${d.sleep_hours}h</title></rect>`;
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
  const dots = pts.map((p) => { const [x, y] = p.split(','); return `<circle cx="${x}" cy="${y}" r="3" fill="#235745"/>`; }).join('');
  return `<div class="card"><div class="sub" style="font-size:12px;margin-bottom:4px">浅绿柱：睡眠 · 深绿线：精力</div><svg viewBox="0 0 ${w} ${h}" style="width:100%;height:auto;display:block">${bars}${polyline}${dots}</svg></div>`;
}

/* ==================== 6. 记忆面板 ==================== */
function renderMemoryPane() {
  const items = store.memories || [];
  const kinds = store.memoryKinds || {};
  return `
    <div class="row">
      <h3>长期个人记忆</h3>
      <button type="button" class="btn sm primary" id="openNewMemory">＋ 添加</button>
    </div>
    <p class="sub">透明可控的长期记忆，会在每次对话、深度调研和每日晨报中自动注入。</p>
    <div class="stack">
      ${
        items.length
          ? items
              .map(
                (m) => `<div class="card">
                  <div class="row">
                    <span class="badge">${m.pinned ? '★ ' : ''}${esc(kinds[m.kind] || m.kind)}</span>
                    <div class="wrap">
                      <button type="button" class="btn sm" data-pin-mem="${m.id}" data-pinned="${m.pinned ? 1 : 0}">${m.pinned ? '取消置顶' : '置顶'}</button>
                      <button type="button" class="btn sm danger" data-del-mem="${m.id}">删</button>
                    </div>
                  </div>
                  <p style="margin-top:6px;font-size:14px">${esc(m.content)}</p>
                </div>`
              )
              .join('')
          : '<div class="card sub">尚无长期记忆。</div>'
      }
    </div>
  `;
}

/* ==================== 7. 设置面板（飞书 + 搜索 + 模型 + 安全） ==================== */
function renderSettingsPane() {
  const ms = store.modelSettings;
  const profiles = ms?.profiles || [];
  const presets = ms?.presets || {};
  const presetNames = Object.keys(presets);
  const f = store.feishuConfig || {};
  const s = store.searchSettings?.search || { provider: 'free', enabled: true };
  const sProviders = store.searchSettings?.providers || {};
  const uToday = store.usageStats?.today || { calls: 0, prompt_tokens: 0, completion_tokens: 0, cache_hit_rate: 0, avg_tools: 0 };
  const uWeek = store.usageStats?.last_7d || { calls: 0, prompt_tokens: 0, completion_tokens: 0, cache_hit_rate: 0, avg_tools: 0 };
  const fam = store.familyAdmin || { members: [], invites: [] };
  const fmtK = (n) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : `${n}`);

  return `
    <h3>👨‍👩‍👧 家庭成员与 Android App 邀请码</h3>
    <div class="card stack">
      <div class="row">
        <strong>合家 · 家庭版（严格隐私隔离）</strong>
        <button type="button" class="btn sm primary" id="createFamilyInviteBtn">＋ 生成邀请码</button>
      </div>
      <p class="sub">家人安装「合家」Android App 后，直接输入 24 小时邀请码注册英文账号与密码即可加入，无需填写服务器地址；仅可见宝宝健康、家庭待办、菜篮子与家庭 AI，完全隔离你的投资与工作数据。</p>
      ${
        fam.invites?.length
          ? `<div class="wrap">${fam.invites.map((iv) => `<span class="badge">有效邀请码：${esc(iv.code)}</span>`).join('')}</div>`
          : ''
      }
      <div class="stack">
        ${(fam.members || [])
          .map(
            (m) => `<div class="row" style="font-size:13px">
              <span>${esc(m.name)}${m.username ? ` <span class="sub">(@${esc(m.username)})</span>` : ''} <span class="badge ${m.role === 'owner' ? '' : 'warn'}">${m.role === 'owner' ? '管理员' : '家庭成员'}</span></span>
              ${m.role !== 'owner' ? `<button type="button" class="btn sm danger" data-del-member="${m.id}">移除</button>` : '<span class="sub">本人</span>'}
            </div>`
          )
          .join('')}
      </div>
    </div>

    <h3>Token 消耗与动态路由效能</h3>
    <div class="card stack">
      <div class="grid2">
        <div>
          <div class="sub">今日调用 / 总 Token</div>
          <strong>${uToday.calls} 次 · ${fmtK(uToday.prompt_tokens + uToday.completion_tokens)}</strong>
        </div>
        <div>
          <div class="sub">前缀缓存命中率（今日 / 7日）</div>
          <strong>${uToday.cache_hit_rate}% / ${uWeek.cache_hit_rate}%</strong>
        </div>
      </div>
      <div class="sub">近 7 天共 ${uWeek.calls} 次模型请求（输入 ${fmtK(uWeek.prompt_tokens)} · 输出 ${fmtK(uWeek.completion_tokens)}），动态工具路由平均仅挂载 <strong>${uWeek.avg_tools || 0}</strong> 个工具（原全量 37 个）。</div>
    </div>

    <h3>飞书主动推送与机器人</h3>
    <form class="card stack" id="feishuForm">
      <div class="row">
        <strong>飞书自定义机器人（30秒接入）</strong>
        <span class="badge ${f.enabled && f.webhook_url ? '' : 'warn'}">${f.enabled && f.webhook_url ? '已启用' : '未配置'}</span>
      </div>
      <p class="sub">在飞书群 → 设置 → 群机器人 → 添加自定义机器人，复制 Webhook 地址贴到下方即可接收每日晨报、深度调研报告和提醒。</p>
      <label>Webhook 地址</label>
      <input name="webhook_url" value="${esc(f.webhook_url || '')}" placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..." />
      <label>签名校验 Secret（可选${f.has_webhook_secret ? ' · 已保存' : ''}）</label>
      <input name="webhook_secret" type="password" placeholder="${f.has_webhook_secret ? '留空保留原密钥' : '如果群机器人开启了签名校验则填写'}" />
      <details>
        <summary class="sub">进阶：飞书自建应用双向对话与卡片按钮配置（可选）</summary>
        <p class="sub" style="margin-top:6px">事件与卡片回传共用地址：<code>${esc(location.origin)}/api/channels/feishu/webhook</code>（订阅 <code>im.message.receive_v1</code> 及回调 <code>card.action.trigger</code> 即可在飞书直接点 L2 确认 / L1 撤销）</p>
        <label>App ID</label>
        <input name="app_id" value="${esc(f.app_id || '')}" placeholder="cli_..." />
        <label>App Secret${f.has_app_secret ? '（已保存）' : ''}</label>
        <input name="app_secret" type="password" placeholder="留空保留原密钥" />
        <label>Verification Token${f.has_verification_token ? '（已保存）' : ''}</label>
        <input name="verification_token" type="password" placeholder="留空保留原密钥" />
      </details>
      <label style="display:flex;align-items:center;gap:8px;font-weight:500">
        <input name="enabled" type="checkbox" style="width:16px;height:16px" ${f.enabled ? 'checked' : ''} /> 启用飞书主动推送
      </label>
      <div class="wrap">
        <button type="submit" class="btn sm primary">保存飞书配置</button>
        ${f.webhook_url ? '<button type="button" class="btn sm" id="testFeishuBtn">发送测试卡片</button>' : ''}
      </div>
    </form>

    <h3>联网搜索引擎（供深度调研与雷达使用）</h3>
    <form class="card stack" id="searchForm">
      <label>搜索引擎</label>
      <select name="provider">
        ${Object.entries(sProviders).map(([k, v]) => `<option value="${esc(k)}" ${s.provider === k ? 'selected' : ''}>${esc(v.name)}</option>`).join('')}
      </select>
      <label>搜索 API Key（选免 Key 兜底可留空${s.has_key ? ' · 已保存' : ''}）</label>
      <input name="api_key" type="password" placeholder="${s.has_key ? '留空保留原密钥' : '博查或 Tavily Key'}" />
      <div class="wrap">
        <button type="submit" class="btn sm primary">保存搜索配置</button>
      </div>
    </form>

    <h3>多模型分层配置</h3>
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
            <input name="base_url" value="${esc(p.base_url)}" required />
            <label>模型 ID</label>
            <input name="model" value="${esc(p.model)}" placeholder="DeepSeek 填 deepseek-chat" required />
            <label>API Key${p.has_key ? '（已保存，留空保留）' : ''}</label>
            <input name="api_key" type="password" autocomplete="new-password" placeholder="${p.has_key ? '留空保留原密钥' : '输入 API Key'}" />
            <div class="wrap" style="margin-top:10px">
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

/* ==================== 弹窗表单集合 ==================== */
export function openDeepResearchModal(onDone) {
  openModal(
    '派发后台深度调研任务',
    `<form id="drForm" class="stack">
      <label>任务标题</label>
      <input id="drTitle" required maxlength="100" placeholder="例如：5岁儿童护眼权威指南调研" />
      <label>具体调研目标与要求</label>
      <textarea id="drGoal" required placeholder="例如：全网检索权威眼科与儿科指南，结合我家小朋友的档案，整理每日可执行护眼清单并对比常见误区。"></textarea>
      <label style="display:flex;align-items:center;gap:8px;font-weight:500">
        <input id="drNotify" type="checkbox" style="width:16px;height:16px" checked /> 完成后自动推送报告到飞书并存入知识库
      </label>
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">启动后台执行</button></div>
    </form>`
  );
  document.getElementById('drForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api('/proactive/tasks', {
        method: 'POST',
        body: {
          task_type: 'deep_research',
          title: document.getElementById('drTitle').value,
          goal: document.getElementById('drGoal').value,
          notify_feishu: document.getElementById('drNotify').checked,
        },
      });
      closeModal();
      toast('深度调研已在后台启动，可继续做其他事');
      await onDone();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openNewJobModal(onDone) {
  openModal(
    '新建定时主动任务',
    `<form id="jobForm" class="stack">
      <label>任务名称</label>
      <input id="jobName" required maxlength="80" value="每日个人晨报" />
      <label>任务类型</label>
      <select id="jobType">
        <option value="briefing">每日晨报与个人守望巡检</option>
        <option value="self_evolution">夜间睡眠期自我进化整理</option>
        <option value="deep_research">定时专题深度调研</option>
      </select>
      <label>执行周期（标准 5 段 Cron：分 时 日 月 周）</label>
      <input id="jobCron" required value="30 7 * * *" />
      <div class="wrap">
        <button type="button" class="btn sm" data-set-cron="30 7 * * *">每天 07:30</button>
        <button type="button" class="btn sm" data-set-cron="10 15 * * 1-5">交易日 15:10</button>
        <button type="button" class="btn sm" data-set-cron="30 23 * * *">每晚 23:30</button>
        <button type="button" class="btn sm" data-set-cron="0 20 * * 0">每周日 20:00</button>
      </div>
      <label>附加关注说明（选填）</label>
      <textarea id="jobPrompt" placeholder="例如：重点关注 AI Agent 新进展与孩子健康复查提醒"></textarea>
      <label style="display:flex;align-items:center;gap:8px;font-weight:500">
        <input id="jobFeishu" type="checkbox" style="width:16px;height:16px" checked /> 完成后推送到飞书
      </label>
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">保存并启用</button></div>
    </form>`
  );
  document.querySelectorAll('[data-set-cron]').forEach((b) => {
    b.onclick = () => { document.getElementById('jobCron').value = b.dataset.setCron; };
  });
  document.getElementById('jobForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api('/proactive/jobs', {
        method: 'POST',
        body: {
          name: document.getElementById('jobName').value,
          job_type: document.getElementById('jobType').value,
          cron_expr: document.getElementById('jobCron').value,
          prompt: document.getElementById('jobPrompt').value,
          notify_feishu: document.getElementById('jobFeishu').checked,
        },
      });
      closeModal();
      toast('定时主动任务已生效');
      await onDone();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openNewWatchModal(onDone) {
  openModal(
    '添加信息雷达订阅',
    `<form id="watchForm" class="stack">
      <label>订阅类型</label>
      <select id="watchKind">
        <option value="keyword">全网关键词雷达</option>
        <option value="rss">RSS / Atom 订阅源</option>
      </select>
      <label>显示名称</label>
      <input id="watchName" required placeholder="例如：AI Agent 前沿 / 腾讯财报" />
      <label>关键词或 RSS 地址</label>
      <input id="watchTarget" required placeholder="输入搜索关键词，或 https://.../feed.xml" />
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">加入雷达</button></div>
    </form>`
  );
  document.getElementById('watchForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api('/proactive/watch', {
        method: 'POST',
        body: {
          kind: document.getElementById('watchKind').value,
          name: document.getElementById('watchName').value,
          target: document.getElementById('watchTarget').value,
        },
      });
      closeModal();
      toast('已加入信息雷达');
      await onDone();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openNewProfileModal(onDone) {
  openModal(
    '添加家庭成员 / 小朋友健康档案',
    `<form id="profForm" class="stack">
      <label>称呼 / 小名</label>
      <input id="pName" required placeholder="例如：乐乐 / 小朋友" />
      <div class="grid2">
        <div>
          <label>关系</label>
          <select id="pRel"><option value="child">小朋友</option><option value="partner">伴侣</option><option value="parent">长辈</option><option value="other">家人</option></select>
        </div>
        <div>
          <label>出生日期</label>
          <input id="pBirth" type="date" />
        </div>
      </div>
      <div class="grid2">
        <div><label>血型</label><input id="pBlood" placeholder="如 O型" /></div>
        <div><label>过敏史</label><input id="pAllergy" placeholder="如 无 / 青霉素" /></div>
      </div>
      <label>基础备注（常用医院、病史等）</label>
      <textarea id="pNotes"></textarea>
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">保存档案</button></div>
    </form>`
  );
  document.getElementById('profForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      const res = await api('/health/profiles', {
        method: 'POST',
        body: {
          name: document.getElementById('pName').value,
          relation: document.getElementById('pRel').value,
          birth_date: document.getElementById('pBirth').value,
          blood_type: document.getElementById('pBlood').value,
          allergies: document.getElementById('pAllergy').value,
          notes: document.getElementById('pNotes').value,
        },
      });
      store.activeProfileId = res.profile.id;
      closeModal();
      toast('健康档案已建立');
      await onDone();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openNewEventModal(profileId, onDone) {
  const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  openModal(
    '记录体检 / 疫苗 / 发烧用药 / 生长发育',
    `<form id="evForm" class="stack">
      <label>事件类型</label>
      <select id="evKind">
        <option value="checkup">体检 / 复查</option>
        <option value="vaccine">疫苗接种</option>
        <option value="illness">生病 / 发热</option>
        <option value="medication">用药记录</option>
        <option value="growth">身高体重记录</option>
      </select>
      <label>标题</label>
      <input id="evTitle" required placeholder="例如：5岁儿保视力体检 / 发热服布洛芬" />
      <div class="grid2">
        <div><label>发生日期</label><input id="evDate" type="date" value="${today}" required /></div>
        <div><label>下次复查/接种日期（自动提醒）</label><input id="evDue" type="date" /></div>
      </div>
      <label>详细记录（指标数值、剂量、医嘱）</label>
      <textarea id="evDetails" placeholder="例如：身高 110cm，体重 18.5kg，医生建议 3 个月后复查远视储备。"></textarea>
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">保存记录</button></div>
    </form>`
  );
  document.getElementById('evForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api('/health/events', {
        method: 'POST',
        body: {
          profile_id: profileId,
          kind: document.getElementById('evKind').value,
          title: document.getElementById('evTitle').value,
          event_date: document.getElementById('evDate').value,
          next_due_date: document.getElementById('evDue').value,
          details: document.getElementById('evDetails').value,
        },
      });
      closeModal();
      toast('健康事件已记录');
      await onDone();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openNewGoalModal(onDone) {
  openModal(
    '新建学习目标',
    `<form id="goalForm" class="stack">
      <label>目标名称</label>
      <input id="gTitle" required placeholder="例如：吃透 AI Agent 架构与工程实践" />
      <label>说明（选填）</label>
      <textarea id="gDesc" placeholder="希望达到的掌握程度、每天可投入时间…"></textarea>
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">创建目标</button></div>
    </form>`
  );
  document.getElementById('goalForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api('/study/goals', { method: 'POST', body: { title: document.getElementById('gTitle').value, description: document.getElementById('gDesc').value } });
      closeModal();
      toast('学习目标已创建');
      await onDone();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openNewCardModal(onDone) {
  const goals = store.study?.goals || [];
  openModal(
    '手动添加学习卡',
    `<form id="cardForm" class="stack">
      <label>所属目标</label>
      <select id="cGoal">${goals.map((g) => `<option value="${g.id}">${esc(g.title)}</option>`).join('')}</select>
      <label>问题（主动回忆题面）</label>
      <textarea id="cPrompt" required></textarea>
      <label>参考要点</label>
      <textarea id="cRef" required></textarea>
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">保存卡片</button></div>
    </form>`
  );
  document.getElementById('cardForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api('/study/cards', {
        method: 'POST',
        body: {
          goal_id: Number(document.getElementById('cGoal').value),
          prompt: document.getElementById('cPrompt').value,
          reference_answer: document.getElementById('cRef').value,
        },
      });
      closeModal();
      toast('学习卡已添加');
      await onDone();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openQuizCardModal(card, onDone) {
  openModal(
    `学习陪练 · ${card.goal_title || ''}`,
    `<form id="quizForm" class="stack">
      <div class="card"><strong>${esc(card.prompt)}</strong></div>
      <label>用自己的话写下回答（AI 将按语义理解判分并给出盲区提示）</label>
      <textarea id="quizAns" required style="min-height:110px" placeholder="写下你的理解和核心要点…"></textarea>
      <div id="quizResult"></div>
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">提交判分</button></div>
    </form>`
  );
  document.getElementById('quizForm').onsubmit = async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector('button[type=submit]');
    btn.disabled = true;
    btn.textContent = 'AI 判分中…';
    try {
      const res = await api(`/study/cards/${card.id}/answer`, {
        method: 'POST',
        body: { user_answer: document.getElementById('quizAns').value },
      });
      document.getElementById('quizResult').innerHTML = `
        <div class="insight-pill"><strong>得分：${res.score} 分</strong> · 下次复习：${res.next_interval_days} 天后</div>
        <div class="card" style="margin-top:8px">
          <div><strong>点评：</strong>${esc(res.feedback)}</div>
          ${res.follow_up ? `<div style="margin-top:6px;color:var(--green)"><strong>思考追问：</strong>${esc(res.follow_up)}</div>` : ''}
          <div class="sub" style="margin-top:8px"><strong>参考要点：</strong>${esc(res.reference_answer)}</div>
        </div>`;
      btn.textContent = '已完成';
      await onDone();
    } catch (err) {
      toast(err.message);
      btn.disabled = false;
      btn.textContent = '提交判分';
    }
  };
}

export function openNewThesisModal(onDone) {
  openModal(
    '建立投资标的档案',
    `<form id="thesisForm" class="stack">
      <div class="grid2">
        <div><label>标的名称</label><input id="tName" required placeholder="例如：腾讯控股 / 沪深300" /></div>
        <div><label>代码（选填）</label><input id="tSym" placeholder="例如：00700.HK" /></div>
      </div>
      <div class="grid2">
        <div><label>当前状态</label><select id="tStatus"><option value="watching">观察中</option><option value="holding">持有跟踪</option><option value="closed">已了结</option></select></div>
        <div><label>预定复盘日期</label><input id="tDue" type="date" /></div>
      </div>
      <label>核心投资逻辑</label>
      <textarea id="tThesis" required placeholder="为什么看好或关注？核心护城河与估值逻辑是什么？"></textarea>
      <label>关键假设</label>
      <textarea id="tAssump" placeholder="例如：未来两年自由现金流保持双位数增长…"></textarea>
      <label>失效条件（证伪信号）</label>
      <textarea id="tInv" placeholder="什么情况发生说明当初判断错了，必须重新评估或退出？"></textarea>
      <p class="sub">保存后 AI 将自动从“魔鬼代言人”反方视角提出风险质询。</p>
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">保存并生成质询</button></div>
    </form>`
  );
  document.getElementById('thesisForm').onsubmit = async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector('button[type=submit]');
    btn.disabled = true;
    btn.textContent = '分析中…';
    try {
      await api('/invest/theses', {
        method: 'POST',
        body: {
          name: document.getElementById('tName').value,
          symbol: document.getElementById('tSym').value,
          status: document.getElementById('tStatus').value,
          target_review_date: document.getElementById('tDue').value,
          thesis: document.getElementById('tThesis').value,
          key_assumptions: document.getElementById('tAssump').value,
          invalidation_conditions: document.getElementById('tInv').value,
        },
      });
      closeModal();
      toast('投资档案已建立');
      await onDone();
    } catch (err) {
      toast(err.message);
      btn.disabled = false;
      btn.textContent = '保存并生成质询';
    }
  };
}

export function openInvestReviewModal(thesisId, onDone) {
  openModal(
    '追加投资复盘',
    `<form id="revForm" class="stack">
      <label>事实对照（最新财报、基本面变化与当初预期对比）</label>
      <textarea id="rReality" required></textarea>
      <label style="display:flex;align-items:center;gap:8px;font-weight:500">
        <input id="rTrig" type="checkbox" style="width:16px;height:16px" /> 是否已触发当初设定的失效条件？
      </label>
      <label>复盘结论</label>
      <input id="rConcl" placeholder="例如：继续持有观察 / 降低仓位预期" />
      <label>沉淀为个人投资原则（填写后自动存入长期记忆）</label>
      <input id="rLesson" placeholder="例如：不要在缺乏安全边际时为成长故事支付过高溢价" />
      <label>下次复盘日期（选填）</label>
      <input id="rNext" type="date" />
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">保存复盘</button></div>
    </form>`
  );
  document.getElementById('revForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api(`/invest/theses/${thesisId}/reviews`, {
        method: 'POST',
        body: {
          reality_check: document.getElementById('rReality').value,
          triggered_invalidation: document.getElementById('rTrig').checked,
          conclusion: document.getElementById('rConcl').value,
          lesson_learned: document.getElementById('rLesson').value,
          next_review_date: document.getElementById('rNext').value,
        },
      });
      closeModal();
      toast('复盘已保存');
      await onDone();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openNewNoteModal(doc = null, onSaved) {
  openModal(
    doc ? '编辑知识资料' : '保存知识笔记',
    `<form id="noteForm" class="stack">
      <label>标题</label><input id="noteTitle" required maxlength="120" value="${esc(doc?.title || '')}" />
      <label>标签（空格分隔）</label><input id="noteTags" maxlength="160" value="${esc(doc?.tags || '')}" />
      <label>正文</label><textarea id="noteContent" required style="min-height:170px">${esc(doc?.raw_content || '')}</textarea>
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">保存并建立索引</button></div>
    </form>`
  );
  document.getElementById('noteForm').onsubmit = async (e) => {
    e.preventDefault();
    const body = { title: document.getElementById('noteTitle').value, tags: document.getElementById('noteTags').value, content: document.getElementById('noteContent').value };
    try {
      if (doc) await api(`/knowledge/docs/${doc.id}`, { method: 'PUT', body });
      else await api('/knowledge/docs', { method: 'POST', body });
      closeModal();
      toast('资料已保存');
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
      <label>公开网页地址</label><input id="ingestUrl" type="url" required placeholder="https://..." />
      <label>可选标签</label><input id="ingestTags" maxlength="160" />
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">抓取并入库</button></div>
    </form>`
  );
  document.getElementById('urlForm').onsubmit = async (e) => {
    e.preventDefault();
    const btn = e.target.querySelector('button[type=submit]');
    btn.disabled = true;
    btn.textContent = '抓取中…';
    try {
      await api('/knowledge/ingest-url', { method: 'POST', body: { url: document.getElementById('ingestUrl').value, tags: document.getElementById('ingestTags').value } });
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
    '记录成人每日状态',
    `<form id="healthForm" class="stack">
      <label>日期</label><input id="hDay" type="date" value="${today}" max="${today}" required />
      <div class="grid2">
        <div><label>睡眠（小时）</label><input id="hSleep" type="number" min="0" max="24" step="0.1" placeholder="如 7.5" /></div>
        <div><label>精力评分</label><select id="hEnergy"><option value="">暂不填</option><option value="1">1·疲惫</option><option value="2">2·偏低</option><option value="3">3·一般</option><option value="4">4·充沛</option><option value="5">5·极佳</option></select></div>
      </div>
      <label>习惯打卡（空格分隔）</label><input id="hHabits" placeholder="跑步 冥想 阅读" />
      <label>日常感受</label><textarea id="hNote"></textarea>
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">保存记录</button></div>
    </form>`
  );
  document.getElementById('healthForm').onsubmit = async (e) => {
    e.preventDefault();
    const s = document.getElementById('hSleep').value, en = document.getElementById('hEnergy').value, hr = document.getElementById('hHabits').value.trim();
    try {
      await api('/health/logs', {
        method: 'POST',
        body: { day: document.getElementById('hDay').value, sleep_hours: s === '' ? null : Number(s), energy: en === '' ? null : Number(en), habits: hr ? hr.split(/[\s,，、]+/).filter(Boolean) : [], note: document.getElementById('hNote').value },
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
      <label>类型</label><select id="memKind"><option value="preference">偏好习惯</option><option value="fact">背景事实</option><option value="goal">阶段目标</option><option value="principle">个人原则</option></select>
      <label>内容</label><textarea id="memContent" required maxlength="500"></textarea>
      <label style="display:flex;align-items:center;gap:8px;font-weight:500"><input id="memPinned" type="checkbox" style="width:16px;height:16px" /> 置顶</label>
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">保存记忆</button></div>
    </form>`
  );
  document.getElementById('memForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api('/memory', { method: 'POST', body: { kind: document.getElementById('memKind').value, content: document.getElementById('memContent').value, pinned: document.getElementById('memPinned').checked } });
      closeModal();
      toast('长期记忆已添加');
      await onSaved();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openNewSkillModal(skill = null, onDone) {
  openModal(
    skill ? `编辑技能《${skill.name}》` : '新建个人专属技能 SOP',
    `<form id="skillForm" class="stack">
      <label>技能名称</label>
      <input id="skName" required maxlength="80" value="${esc(skill?.name || '')}" ${skill ? 'readonly' : ''} placeholder="例如：A股持仓复盘SOP / 飞书简洁排版规范" />
      <label>触发关键词（填“全局”则每轮自动生效）</label>
      <input id="skHint" maxlength="200" value="${esc(skill?.trigger_hint || '全局')}" placeholder="例如：股票 持仓 复盘，或 全局" />
      <label>执行步骤与输出规范</label>
      <textarea id="skInst" required style="min-height:150px" placeholder="写清楚希望助理遇到此类任务时的标准动作、工具调用顺序和回答格式…">${esc(skill?.instructions || '')}</textarea>
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">保存技能</button></div>
    </form>`
  );
  document.getElementById('skillForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api('/evolution/skills', {
        method: 'POST',
        body: {
          name: document.getElementById('skName').value,
          trigger_hint: document.getElementById('skHint').value,
          instructions: document.getElementById('skInst').value,
          change_note: skill ? '手动修订' : '手动新建',
        },
      });
      closeModal();
      toast('个人技能 SOP 已保存');
      await onDone();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openNewReminderModal(onDone) {
  const d = new Date(Date.now() + 3600 * 1000);
  const pad = (n) => String(n).padStart(2, '0');
  const defVal = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  openModal(
    '新建一次性提醒 / 待办',
    `<form id="remForm" class="stack">
      <label>提醒内容</label>
      <input id="remTitle" required maxlength="140" placeholder="例如：带果果打 8 月龄麻腮风疫苗 / 给客户发方案" />
      <div class="grid2">
        <div>
          <label>到期时间（留空则存为待办）</label>
          <input id="remDue" value="${defVal}" placeholder="YYYY-MM-DD HH:MM" />
        </div>
        <div>
          <label>优先级</label>
          <select id="remPrio">
            <option value="normal">普通</option>
            <option value="high">高优先</option>
            <option value="low">低优先</option>
          </select>
        </div>
      </div>
      <label>备注（可选）</label>
      <textarea id="remNote" placeholder="例如：带上接种本与医保卡"></textarea>
      <label style="display:flex;align-items:center;gap:8px;font-weight:500">
        <input id="remFeishu" type="checkbox" checked style="width:16px;height:16px" /> 到期自动推送飞书提醒
      </label>
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">保存提醒</button></div>
    </form>`
  );
  document.getElementById('remForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api('/proactive/reminders', {
        method: 'POST',
        body: {
          title: document.getElementById('remTitle').value,
          due_at: document.getElementById('remDue').value.trim(),
          priority: document.getElementById('remPrio').value,
          note: document.getElementById('remNote').value,
          notify_feishu: document.getElementById('remFeishu').checked,
        },
      });
      closeModal();
      toast('提醒已创建');
      await onDone();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openMultiAgentModal(onDone) {
  openModal(
    '启动多 Agent 专家协同项目',
    `<form id="maForm" class="stack">
      <label>项目标题</label>
      <input id="maTitle" required maxlength="100" placeholder="例如：5只持仓股深度对比与可视化看板" />
      <label>详细目标（可指定产出带图 PPT / 交互 HTML 看板 / Word）</label>
      <textarea id="maGoal" required style="min-height:110px" placeholder="系统将自动拆解给规划师 → 多专家并行调研与定量测算 → 独立质检员打分补漏 → 自动交付报告与图表文件并推送飞书…"></textarea>
      <label style="display:flex;align-items:center;gap:8px;font-weight:500">
        <input id="maFeishu" type="checkbox" checked style="width:16px;height:16px" /> 完成后自动推送飞书
      </label>
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">🤖 启动专家团队</button></div>
    </form>`
  );
  document.getElementById('maForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api('/proactive/tasks', {
        method: 'POST',
        body: {
          task_type: 'multi_agent',
          title: document.getElementById('maTitle').value,
          goal: document.getElementById('maGoal').value,
          notify_feishu: document.getElementById('maFeishu').checked,
        },
      });
      closeModal();
      toast('多 Agent 专家协同已启动，可在「主动」面板查看实时阶段进度');
      await onDone();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openNewWatchRuleModal(onDone) {
  openModal(
    '新建事件与异动守望规则',
    `<form id="wrForm" class="stack">
      <label>规则名称</label>
      <input id="wrName" required maxlength="80" placeholder="例如：持仓盘中异动 ±5% 预警 / 三花新公告监控" />
      <label>监控类型</label>
      <select id="wrType">
        <option value="stock_move">股价异动 / 到价预警（盘中每3分钟）</option>
        <option value="stock_announcement">上市公司新官方公告实时监控（每15分钟）</option>
        <option value="rss_keyword">RSS 源关键词实时捕捉（每15分钟）</option>
      </select>
      <label>监控目标（股票代码/名称用逗号分隔，填 PORTFOLIO 监控全部持仓；RSS 填 URL）</label>
      <input id="wrTarget" required maxlength="400" value="PORTFOLIO" placeholder="PORTFOLIO 或 002050,601216 或 https://..." />
      <div class="grid2">
        <div><label>涨跌幅阈值（%，如 5）</label><input id="wrPct" type="number" step="0.1" value="5" placeholder="5" /></div>
        <div><label>冷却防刷屏（分钟）</label><input id="wrCd" type="number" min="5" max="1440" value="180" /></div>
      </div>
      <div class="grid2">
        <div><label>突破上限价（可选）</label><input id="wrAbove" type="number" step="0.01" placeholder="留空不限" /></div>
        <div><label>跌破下限价（可选）</label><input id="wrBelow" type="number" step="0.01" placeholder="留空不限" /></div>
      </div>
      <label>公告 / RSS 关键词过滤（空格分隔，留空则监控全部新条目）</label>
      <input id="wrKeywords" placeholder="例如：业绩 预告 减持 回购 分红" />
      <label style="display:flex;align-items:center;gap:8px;font-weight:500">
        <input id="wrFeishu" type="checkbox" checked style="width:16px;height:16px" /> 命中条件时秒推飞书预警
      </label>
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">保存预警规则</button></div>
    </form>`
  );
  document.getElementById('wrForm').onsubmit = async (e) => {
    e.preventDefault();
    const cond = {};
    const pct = document.getElementById('wrPct').value.trim();
    const above = document.getElementById('wrAbove').value.trim();
    const below = document.getElementById('wrBelow').value.trim();
    const kws = document.getElementById('wrKeywords').value.trim();
    if (pct !== '') cond.pct_threshold = Number(pct);
    if (above !== '') cond.price_above = Number(above);
    if (below !== '') cond.price_below = Number(below);
    if (kws) cond.keywords = kws.split(/[\s,，、]+/).filter(Boolean);
    try {
      await api('/proactive/watch-rules', {
        method: 'POST',
        body: {
          name: document.getElementById('wrName').value,
          rule_type: document.getElementById('wrType').value,
          target: document.getElementById('wrTarget').value,
          condition: cond,
          cooldown_minutes: Number(document.getElementById('wrCd').value || 180),
          notify_feishu: document.getElementById('wrFeishu').checked,
        },
      });
      closeModal();
      toast('事件异动守望规则已启用');
      await onDone();
    } catch (err) {
      toast(err.message);
    }
  };
}

export function openChangePasswordModal() {
  openModal(
    '修改密码',
    `<form id="pwForm" class="stack">
      <label>原密码</label><input id="oldPw" type="password" required minlength="8" />
      <label>新密码（至少 8 位）</label><input id="newPw" type="password" required minlength="8" />
      <div class="row" style="justify-content:flex-end"><button type="submit" class="btn primary">确认修改</button></div>
    </form>`
  );
  document.getElementById('pwForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api('/auth/password', { method: 'POST', body: { old_password: document.getElementById('oldPw').value, new_password: document.getElementById('newPw').value } });
      closeModal();
      toast('密码已更新');
    } catch (err) {
      toast(err.message);
    }
  };
}
