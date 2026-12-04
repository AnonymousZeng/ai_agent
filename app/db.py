"""异步 SQLite 数据库层（WAL + FTS5 + 向量混合检索 + V2 主动智能与全场景表）。"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import aiosqlite

from app.config import get_data_dir

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 8000;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    username TEXT NOT NULL DEFAULT '',
    salt TEXT NOT NULL,
    passwd TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'owner',
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    hash TEXT PRIMARY KEY,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires REAL NOT NULL,
    user_agent TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_uid ON sessions(uid);

CREATE TABLE IF NOT EXISTS model_profiles (
    tier TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    base_url TEXT NOT NULL,
    model TEXT NOT NULL,
    secret TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS search_settings (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    provider TEXT NOT NULL DEFAULT 'free',
    base_url TEXT NOT NULL DEFAULT '',
    secret TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    updated_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS chat_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '新对话',
    summary TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_sessions_uid_updated ON chat_sessions(uid, updated_at DESC);

CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    tool_trace TEXT NOT NULL DEFAULT '[]',
    citations TEXT NOT NULL DEFAULT '[]',
    actions TEXT NOT NULL DEFAULT '[]',
    files TEXT NOT NULL DEFAULT '[]',
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON chat_messages(session_id, id ASC);

CREATE TABLE IF NOT EXISTS pending_actions (
    id TEXT PRIMARY KEY,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    session_id INTEGER REFERENCES chat_sessions(id) ON DELETE SET NULL,
    tool_name TEXT NOT NULL,
    arguments TEXT NOT NULL DEFAULT '{}',
    summary TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    status TEXT NOT NULL,
    undo_payload TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pending_actions_uid ON pending_actions(uid, created_at DESC);

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'note',
    source_url TEXT NOT NULL DEFAULT '',
    raw_content TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_documents_uid_updated ON documents(uid, updated_at DESC);

CREATE TABLE IF NOT EXISTS doc_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    tokenized TEXT NOT NULL,
    embedding BLOB,
    embedding_model TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_doc_chunks_doc ON doc_chunks(doc_id, chunk_index);
CREATE INDEX IF NOT EXISTS idx_doc_chunks_uid ON doc_chunks(uid);

CREATE VIRTUAL TABLE IF NOT EXISTS doc_chunks_fts USING fts5(
    tokenized,
    content,
    content='doc_chunks',
    content_rowid='id',
    tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS doc_chunks_ai AFTER INSERT ON doc_chunks BEGIN
    INSERT INTO doc_chunks_fts(rowid, tokenized, content) VALUES (new.id, new.tokenized, new.content);
END;

CREATE TRIGGER IF NOT EXISTS doc_chunks_ad AFTER DELETE ON doc_chunks BEGIN
    INSERT INTO doc_chunks_fts(doc_chunks_fts, rowid, tokenized, content) VALUES ('delete', old.id, old.tokenized, old.content);
END;

CREATE TRIGGER IF NOT EXISTS doc_chunks_au AFTER UPDATE ON doc_chunks BEGIN
    INSERT INTO doc_chunks_fts(doc_chunks_fts, rowid, tokenized, content) VALUES ('delete', old.id, old.tokenized, old.content);
    INSERT INTO doc_chunks_fts(rowid, tokenized, content) VALUES (new.id, new.tokenized, new.content);
END;

CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'fact',
    content TEXT NOT NULL,
    source_session_id INTEGER REFERENCES chat_sessions(id) ON DELETE SET NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    confidence REAL NOT NULL DEFAULT 0.8,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_memories_uid_pinned ON memories(uid, pinned DESC, updated_at DESC);

CREATE TABLE IF NOT EXISTS health_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    relation TEXT NOT NULL DEFAULT 'self',
    birth_date TEXT NOT NULL DEFAULT '',
    blood_type TEXT NOT NULL DEFAULT '',
    allergies TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_health_profiles_uid ON health_profiles(uid, is_default DESC, id ASC);

CREATE TABLE IF NOT EXISTS health_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    profile_id INTEGER REFERENCES health_profiles(id) ON DELETE SET NULL,
    day TEXT NOT NULL,
    sleep_hours REAL,
    energy INTEGER,
    mood TEXT NOT NULL DEFAULT '',
    habits_json TEXT NOT NULL DEFAULT '[]',
    metrics_json TEXT NOT NULL DEFAULT '{}',
    note TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_health_logs_uid_day ON health_logs(uid, day DESC, id DESC);

CREATE TABLE IF NOT EXISTS health_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    profile_id INTEGER NOT NULL REFERENCES health_profiles(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'checkup',
    title TEXT NOT NULL,
    event_date TEXT NOT NULL,
    next_due_date TEXT NOT NULL DEFAULT '',
    metrics_json TEXT NOT NULL DEFAULT '{}',
    details TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'recorded',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_health_events_profile ON health_events(uid, profile_id, event_date DESC);
CREATE INDEX IF NOT EXISTS idx_health_events_due ON health_events(uid, next_due_date);

CREATE TABLE IF NOT EXISTS habit_definitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT '次',
    target REAL NOT NULL DEFAULT 1,
    active INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL,
    UNIQUE(uid, name)
);

CREATE TABLE IF NOT EXISTS study_goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_study_goals_uid ON study_goals(uid, status, updated_at DESC);

CREATE TABLE IF NOT EXISTS study_cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    goal_id INTEGER NOT NULL REFERENCES study_goals(id) ON DELETE CASCADE,
    doc_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
    prompt TEXT NOT NULL,
    reference_answer TEXT NOT NULL,
    explanation TEXT NOT NULL DEFAULT '',
    ease_factor REAL NOT NULL DEFAULT 2.5,
    interval_days REAL NOT NULL DEFAULT 0,
    repetitions INTEGER NOT NULL DEFAULT 0,
    due_at INTEGER NOT NULL,
    last_score INTEGER,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_study_cards_due ON study_cards(uid, due_at ASC);
CREATE INDEX IF NOT EXISTS idx_study_cards_goal ON study_cards(goal_id, due_at ASC);

CREATE TABLE IF NOT EXISTS study_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    card_id INTEGER NOT NULL REFERENCES study_cards(id) ON DELETE CASCADE,
    user_answer TEXT NOT NULL,
    score INTEGER NOT NULL,
    feedback TEXT NOT NULL DEFAULT '',
    rating INTEGER NOT NULL,
    reviewed_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS invest_theses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    symbol TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'watching',
    thesis TEXT NOT NULL,
    key_assumptions TEXT NOT NULL DEFAULT '',
    invalidation_conditions TEXT NOT NULL DEFAULT '',
    devil_advocate TEXT NOT NULL DEFAULT '',
    target_review_date TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_invest_theses_uid ON invest_theses(uid, status, updated_at DESC);

CREATE TABLE IF NOT EXISTS invest_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    thesis_id INTEGER NOT NULL REFERENCES invest_theses(id) ON DELETE CASCADE,
    review_date TEXT NOT NULL,
    reality_check TEXT NOT NULL,
    triggered_invalidation INTEGER NOT NULL DEFAULT 0,
    conclusion TEXT NOT NULL DEFAULT '',
    lesson_learned TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_invest_reviews_thesis ON invest_reviews(thesis_id, review_date DESC);

CREATE TABLE IF NOT EXISTS agent_tasks (
    id TEXT PRIMARY KEY,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    task_type TEXT NOT NULL DEFAULT 'deep_research',
    title TEXT NOT NULL,
    goal TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    progress_pct INTEGER NOT NULL DEFAULT 0,
    steps_json TEXT NOT NULL DEFAULT '[]',
    result_markdown TEXT NOT NULL DEFAULT '',
    result_doc_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
    error TEXT NOT NULL DEFAULT '',
    notify_feishu INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL,
    started_at INTEGER,
    finished_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_agent_tasks_uid ON agent_tasks(uid, created_at DESC);

CREATE TABLE IF NOT EXISTS watch_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'keyword',
    name TEXT NOT NULL,
    target TEXT NOT NULL,
    topic TEXT NOT NULL DEFAULT 'general',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_fetched_at INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_watch_sources_uid ON watch_sources(uid, enabled);

CREATE TABLE IF NOT EXISTS scheduled_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    job_type TEXT NOT NULL DEFAULT 'briefing',
    cron_expr TEXT NOT NULL,
    prompt TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    notify_feishu INTEGER NOT NULL DEFAULT 1,
    last_run_at INTEGER NOT NULL DEFAULT 0,
    next_run_at INTEGER NOT NULL DEFAULT 0,
    last_status TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_scheduled_jobs_due ON scheduled_jobs(enabled, next_run_at);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'info',
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    link_tab TEXT NOT NULL DEFAULT 'proactive',
    read INTEGER NOT NULL DEFAULT 0,
    pushed_feishu INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notifications_uid ON notifications(uid, read, created_at DESC);

CREATE TABLE IF NOT EXISTS channel_configs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    channel_type TEXT NOT NULL,
    name TEXT NOT NULL,
    config_json TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_channel_uid_type ON channel_configs(uid, channel_type);

CREATE TABLE IF NOT EXISTS agent_skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    trigger_hint TEXT NOT NULL DEFAULT '',
    instructions TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    enabled INTEGER NOT NULL DEFAULT 1,
    auto_evolved INTEGER NOT NULL DEFAULT 0,
    use_count INTEGER NOT NULL DEFAULT 0,
    last_used_at INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE(uid, name)
);
CREATE INDEX IF NOT EXISTS idx_agent_skills_uid ON agent_skills(uid, enabled, updated_at DESC);

CREATE TABLE IF NOT EXISTS skill_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    skill_id INTEGER NOT NULL REFERENCES agent_skills(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    instructions TEXT NOT NULL,
    change_note TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_skill_revisions_skill ON skill_revisions(skill_id, version DESC);

CREATE TABLE IF NOT EXISTS agent_reflections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    source_type TEXT NOT NULL DEFAULT 'tool_error',
    trigger_summary TEXT NOT NULL,
    root_cause TEXT NOT NULL DEFAULT '',
    lesson TEXT NOT NULL,
    capability_gap TEXT NOT NULL DEFAULT '',
    applied_skill_id INTEGER REFERENCES agent_skills(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_reflections_uid ON agent_reflections(uid, status, created_at DESC);

CREATE TABLE IF NOT EXISTS evolution_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    run_type TEXT NOT NULL DEFAULT 'manual',
    summary TEXT NOT NULL,
    memories_merged INTEGER NOT NULL DEFAULT 0,
    skills_updated INTEGER NOT NULL DEFAULT 0,
    gaps_found INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evolution_runs_uid ON evolution_runs(uid, created_at DESC);

CREATE TABLE IF NOT EXISTS generated_files (
    id TEXT PRIMARY KEY,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    file_type TEXT NOT NULL,
    title TEXT NOT NULL,
    filename TEXT NOT NULL,
    file_path TEXT NOT NULL,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '',
    session_id INTEGER REFERENCES chat_sessions(id) ON DELETE SET NULL,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_generated_files_uid ON generated_files(uid, created_at DESC);

CREATE TABLE IF NOT EXISTS token_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER REFERENCES users(id) ON DELETE CASCADE,
    tier TEXT NOT NULL DEFAULT 'strong',
    model TEXT NOT NULL DEFAULT '',
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    cache_hit_tokens INTEGER NOT NULL DEFAULT 0,
    tool_count INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_token_usage_uid_created ON token_usage(uid, created_at DESC);

CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    due_at INTEGER NOT NULL DEFAULT 0,
    priority TEXT NOT NULL DEFAULT 'normal',
    status TEXT NOT NULL DEFAULT 'pending',
    scope TEXT NOT NULL DEFAULT 'personal',
    notify_feishu INTEGER NOT NULL DEFAULT 1,
    notified_at INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reminders_uid_due ON reminders(uid, status, due_at ASC);

CREATE TABLE IF NOT EXISTS family_invites (
    code TEXT PRIMARY KEY,
    created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    label TEXT NOT NULL DEFAULT '家人',
    expires_at INTEGER NOT NULL,
    used_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS family_groceries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '日用',
    bought INTEGER NOT NULL DEFAULT 0,
    added_by TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_family_groceries_owner ON family_groceries(owner_id, bought ASC, id DESC);

CREATE TABLE IF NOT EXISTS family_chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    sender_uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    sender_name TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_family_chat_owner ON family_chat_messages(owner_id, id DESC);

CREATE TABLE IF NOT EXISTS watch_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    rule_type TEXT NOT NULL,
    target TEXT NOT NULL,
    condition_json TEXT NOT NULL DEFAULT '{}',
    cooldown_minutes INTEGER NOT NULL DEFAULT 180,
    enabled INTEGER NOT NULL DEFAULT 1,
    notify_feishu INTEGER NOT NULL DEFAULT 1,
    last_checked_at INTEGER NOT NULL DEFAULT 0,
    last_triggered_at INTEGER NOT NULL DEFAULT 0,
    last_state_json TEXT NOT NULL DEFAULT '{}',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_watch_rules_uid ON watch_rules(uid, enabled, last_checked_at ASC);
"""


def db_path() -> Path:
    data_dir = get_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    return data_dir / "assistant.sqlite"


async def init_db() -> None:
    path = db_path()
    async with aiosqlite.connect(path) as db:
        await db.executescript(SCHEMA)
        # 兼容 Phase 1 旧库：若 health_logs 缺少 profile_id 列则安全补充
        cur = await db.execute("PRAGMA table_info(health_logs)")
        cols = {row[1] for row in await cur.fetchall()}
        if "profile_id" not in cols:
            await db.execute("ALTER TABLE health_logs ADD COLUMN profile_id INTEGER")
        # 兼容旧库：若 chat_messages 缺少 files 列则安全补充
        cur2 = await db.execute("PRAGMA table_info(chat_messages)")
        msg_cols = {row[1] for row in await cur2.fetchall()}
        if "files" not in msg_cols:
            await db.execute("ALTER TABLE chat_messages ADD COLUMN files TEXT NOT NULL DEFAULT '[]'")
        # 兼容旧库：若 reminders 缺少 scope 列则安全补充
        cur3 = await db.execute("PRAGMA table_info(reminders)")
        rem_cols = {row[1] for row in await cur3.fetchall()}
        if "scope" not in rem_cols:
            await db.execute("ALTER TABLE reminders ADD COLUMN scope TEXT NOT NULL DEFAULT 'personal'")
        # 兼容旧库：若 users 缺少 username 列（家庭英文登录账号）则安全补充
        cur4 = await db.execute("PRAGMA table_info(users)")
        user_cols = {row[1] for row in await cur4.fetchall()}
        if "username" not in user_cols:
            await db.execute("ALTER TABLE users ADD COLUMN username TEXT NOT NULL DEFAULT ''")
        await db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username ON users(username) WHERE username != ''"
        )
        await db.commit()


@asynccontextmanager
async def get_db() -> AsyncIterator[aiosqlite.Connection]:
    path = db_path()
    db = await aiosqlite.connect(path, timeout=8.0)
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA foreign_keys = ON")
    await db.execute("PRAGMA busy_timeout = 8000")
    try:
        yield db
    finally:
        await db.close()
