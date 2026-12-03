/** 前端集中状态（V2 主动智能体 + 全场景） */

export const store = {
  initialized: false,
  user: null,
  hasModel: false,
  sessions: [],
  activeSessionId: null,
  messages: [],
  streaming: false,
  tier: 'strong',
  wsTab: 'today', // today | proactive | files | knowledge | study | invest | health | evolution | memory | settings
  moreMenuOpen: false,
  voiceListening: false,
  mobilePane: 'chat', // chat | workspace
  sidebarOpen: false,
  // V2/V3/V4 数据
  proactive: { tasks: [], watch_sources: [], watch_rules: [], scheduled_jobs: [], reminders: [], notifications: [], unread_count: 0 },
  pendingAttachment: null,
  evolution: { skills: [], reflections: [], runs: [] },
  files: [],
  docs: [],
  searchHits: null,
  study: { goals: [], due_cards: [], cards: [] },
  invest: { theses: [], upcoming: [] },
  healthAnalytics: null,
  healthLogs: [],
  healthDays: 14,
  healthProfiles: [],
  healthEvents: [],
  healthUpcoming: [],
  activeProfileId: null,
  memories: [],
  memoryKinds: {},
  modelSettings: null,
  searchSettings: null,
  feishuConfig: null,
  usageStats: null,
};
