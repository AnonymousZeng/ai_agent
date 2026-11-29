/** 前端集中状态 */

export const store = {
  initialized: false,
  user: null,
  hasModel: false,
  sessions: [],
  activeSessionId: null,
  messages: [],
  streaming: false,
  tier: 'strong',
  wsTab: 'knowledge', // knowledge | health | memory | settings
  mobilePane: 'chat', // chat | workspace
  sidebarOpen: false,
  docs: [],
  searchHits: null,
  healthAnalytics: null,
  healthLogs: [],
  healthDays: 14,
  memories: [],
  memoryKinds: {},
  modelSettings: null,
};
