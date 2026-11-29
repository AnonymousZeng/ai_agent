# 合家 AI · 个人智能助手（Phase 1）

以**个人深度使用**为核心的下一代个人智能助手：原生 Tool Calling 多步推理、SSE 流式对话、三层透明记忆、FTS5 + 向量混合检索、零摩擦健康追踪，以及「对话流 + 右侧工作区」PWA 界面。

## 快速启动（本地）

```bash
cd /Users/a10012704/.gemini/antigravity/scratch/hejia-ai
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8769 --reload
```

浏览器打开 `http://127.0.0.1:8769`，首次进入直接设置个人称呼与密码即可使用。在右侧「设置」中配置任意 OpenAI 兼容模型（DeepSeek / 阿里云百炼 / OpenAI / Gemini / OpenRouter / 本地 Ollama）。

## Docker 部署

```bash
cp .env.example .env
docker compose up --build -d
```

## Phase 1 已交付能力

- **异步底座与安全**：FastAPI + aiosqlite（WAL + FTS5 + 向量 BLOB），PBKDF2 密码哈希、会话管理（改密/退出其他设备）、畸形 Cookie 防护、SSRF 网页抓取防护、可选 `HEJIA_MASTER_KEY` 静态加密 API Key。
- **多模型分层路由**：支持 `strong` / `fast` / `vision` / `embedding` 独立配置与自动回退，容错解析 Markdown JSON 围栏。
- **原生 Tool Calling 流式 Agent**：自主多步调用工具、SSE 实时输出、L0 只读自动执行 / L1 轻写自动落地+一键撤销 / L2 高风险显式确认。
- **三层记忆系统**：短期对话上下文与滚动摘要、FTS5+向量 RRF 混合知识检索、对话后自动提炼且透明可控的长期个人记忆。
- **阅读与健康工作台**：网页 URL 抓取与笔记沉淀、混合检索与引用溯源、零摩擦健康与习惯记录、14/30 天 SVG 趋势图与自动规律洞察。

## 运行测试

```bash
.venv/bin/pytest -v
```
