"""家庭共享空间领域模块（供「合家 · 家庭版」Android App 使用）：
严格数据隔离：仅开放家庭成员健康档案/疫苗/用药、共享待办、共享菜篮子与家庭版 AI「小家」，
完全隔离管理员的股票持仓、办公文件、学习卡片、私密知识库与个人记忆。
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import re
import secrets
import time
from typing import Any

_USERNAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]{2,23}$")

from app import auth
from app.db import get_db
from app.domains import profiles, reminders
from app.llm import LLMError, ModelRouter

FAMILY_SESSION_TTL = 90 * 86400  # 家庭 App 长期会话 90 天免重复登录


async def get_owner_id() -> int:
    async with get_db() as db:
        cur = await db.execute("SELECT id FROM users WHERE role = 'owner' ORDER BY id ASC LIMIT 1")
        row = await cur.fetchone()
    if not row:
        raise ValueError("尚未初始化家庭管理员账号")
    return int(row["id"])


def compute_age_label(birth_date: str) -> str:
    raw = (birth_date or "").strip()
    if not raw:
        return ""
    try:
        dob = dt.date.fromisoformat(raw[:10])
    except ValueError:
        return ""
    today = dt.date.today()
    if dob > today:
        return ""
    days = (today - dob).days
    if days < 30:
        return f"{days}天"
    months = (today.year - dob.year) * 12 + (today.month - dob.month)
    rem_days = today.day - dob.day
    if rem_days < 0:
        months -= 1
        prev_month_end = today.replace(day=1) - dt.timedelta(days=1)
        rem_days = prev_month_end.day + rem_days
    if months < 24:
        return f"{months}个月{rem_days}天" if rem_days > 0 else f"{months}个月"
    years = months // 12
    rem_m = months % 12
    return f"{years}岁{rem_m}个月" if rem_m > 0 else f"{years}岁"


# ---------------------------------------------------------------------------
# 1. 家庭邀请码 & 成员账号管理
# ---------------------------------------------------------------------------
async def create_invite_code(owner_id: int, label: str = "家人", ttl_hours: int = 24) -> dict[str, Any]:
    now = int(time.time())
    expires = now + max(1, min(168, int(ttl_hours or 24))) * 3600
    digits = "".join(secrets.choice("23456789ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(4))
    code = f"HJ-{digits}"
    clean_label = (label or "家人").strip()[:24] or "家人"
    async with get_db() as db:
        await db.execute("DELETE FROM family_invites WHERE expires_at <= ? AND used_by IS NULL", (now,))
        await db.execute(
            "INSERT INTO family_invites(code, created_by, label, expires_at, created_at) VALUES (?, ?, ?, ?, ?)",
            (code, owner_id, clean_label, expires, now),
        )
        await db.commit()
    return {"code": code, "label": clean_label, "expires_at": expires, "created_at": now}


async def list_members_and_invites(owner_id: int) -> dict[str, Any]:
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute("SELECT id, name, username, role, created_at FROM users ORDER BY CASE WHEN role='owner' THEN 0 ELSE 1 END, id ASC")
        members = [dict(r) for r in await cur.fetchall()]
        cur2 = await db.execute(
            "SELECT code, label, expires_at, used_by, created_at FROM family_invites WHERE created_by = ? AND used_by IS NULL AND expires_at > ? ORDER BY created_at DESC LIMIT 10",
            (owner_id, now),
        )
        invites = [dict(r) for r in await cur2.fetchall()]
    return {"members": members, "invites": invites}


async def revoke_member(owner_id: int, member_id: int) -> bool:
    if member_id == owner_id:
        raise ValueError("不能删除管理员本人")
    async with get_db() as db:
        cur = await db.execute("DELETE FROM users WHERE id = ? AND role = 'member'", (member_id,))
        await db.commit()
        return cur.rowcount > 0


async def join_by_invite(
    code: str,
    username: str = "",
    password: str = "",
    name: str = "",
    user_agent: str = "",
) -> dict[str, Any]:
    clean_code = (code or "").strip().upper()
    clean_username = (username or "").strip().lower()
    clean_display = (name or "").strip()[:32]
    if not clean_code:
        raise ValueError("请输入家庭邀请码")
    if not clean_username:
        raise ValueError("请设置英文登录账号（字母开头，3-24 位英文/数字/下划线）")
    if not _USERNAME_RE.match(clean_username):
        raise ValueError("登录账号须以英文字母开头，3-24 位，仅限字母、数字、下划线或连字符（如 mama）")
    if len(password or "") < 6:
        raise ValueError("登录密码至少需要 6 位")

    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM family_invites WHERE code = ? AND used_by IS NULL AND expires_at > ?",
            (clean_code, now),
        )
        inv = await cur.fetchone()
        if not inv:
            raise ValueError("邀请码无效、已被使用或已过期，请让管理员重新生成")

        cur_u = await db.execute("SELECT id FROM users WHERE LOWER(username) = ?", (clean_username,))
        if await cur_u.fetchone():
            raise ValueError(f"英文账号「{clean_username}」已被注册，请直接登录或换一个账号")

        display_name = clean_display or clean_username
        cur_n = await db.execute("SELECT id FROM users WHERE name = ?", (display_name,))
        if await cur_n.fetchone():
            display_name = f"{display_name}({clean_username})"[:32]

        salt = secrets.token_hex(16)
        pw_hash = auth.hash_password(password, salt)
        cur_ins = await db.execute(
            "INSERT INTO users(name, username, salt, passwd, role, created_at) VALUES (?, ?, ?, ?, 'member', ?)",
            (display_name, clean_username, salt, pw_hash, now),
        )
        uid = cur_ins.lastrowid
        await db.execute("UPDATE family_invites SET used_by = ? WHERE code = ?", (uid, clean_code))
        await db.commit()

    token = await auth.create_session(uid, user_agent=user_agent or "HejiaFamilyAndroid", ttl=FAMILY_SESSION_TTL)
    return {
        "token": token,
        "user": {"id": uid, "name": display_name, "username": clean_username, "role": "member"},
    }


async def family_login(username: str = "", password: str = "", name: str = "", user_agent: str = "") -> dict[str, Any]:
    ident = (username or name or "").strip()
    if not ident:
        raise ValueError("请输入登录账号")
    ident_lower = ident.lower()
    async with get_db() as db:
        cur = await db.execute(
            "SELECT id, name, username, role, salt, passwd FROM users WHERE LOWER(username) = ? OR name = ? LIMIT 1",
            (ident_lower, ident),
        )
        row = await cur.fetchone()
    if not row or not auth.verify_password(password or "", row["salt"], row["passwd"]):
        raise ValueError("账号或密码不正确")
    token = await auth.create_session(row["id"], user_agent=user_agent or "HejiaFamilyAndroid", ttl=FAMILY_SESSION_TTL)
    return {
        "token": token,
        "user": {"id": row["id"], "name": row["name"], "username": row["username"] or "", "role": row["role"]},
    }


# ---------------------------------------------------------------------------
# 2. 家庭共享待办（scope = 'family'）& 菜篮子
# ---------------------------------------------------------------------------
async def list_family_todos(owner_id: int, limit: int = 40) -> list[dict[str, Any]]:
    async with get_db() as db:
        cur = await db.execute(
            """
            SELECT * FROM reminders
            WHERE uid = ? AND scope = 'family' AND status != 'cancelled'
            ORDER BY CASE WHEN status = 'pending' THEN 0 ELSE 1 END ASC,
                     CASE WHEN due_at = 0 THEN 1 ELSE 0 END ASC,
                     due_at ASC, id DESC
            LIMIT ?
            """,
            (owner_id, limit),
        )
        rows = [dict(r) for r in await cur.fetchall()]
    now = int(time.time())
    for r in rows:
        r["due_label"] = reminders.format_due_label(r["due_at"])
        r["overdue"] = bool(r["status"] == "pending" and r["due_at"] and r["due_at"] < now)
    return rows


async def create_family_todo(
    owner_id: int,
    title: str,
    due_at: str | int | None = "",
    note: str = "",
    priority: str = "normal",
    added_by: str = "",
) -> dict[str, Any]:
    full_note = (note or "").strip()
    if added_by and f"由{added_by}" not in full_note:
        full_note = f"{full_note}（由{added_by}添加）" if full_note else f"由{added_by}添加"
    item = await reminders.create_reminder(
        uid=owner_id,
        title=title,
        due_at=due_at,
        note=full_note,
        priority=priority,
        notify_feishu=True,
    )
    async with get_db() as db:
        await db.execute("UPDATE reminders SET scope = 'family' WHERE id = ?", (item["id"],))
        await db.commit()
    item["scope"] = "family"
    return item


async def toggle_family_todo(owner_id: int, todo_id: int, done: bool) -> dict[str, Any] | None:
    async with get_db() as db:
        cur = await db.execute("SELECT id FROM reminders WHERE id = ? AND uid = ? AND scope = 'family'", (todo_id, owner_id))
        if not await cur.fetchone():
            return None
    return await reminders.toggle_reminder_status(owner_id, todo_id, done=done)


async def delete_family_todo(owner_id: int, todo_id: int) -> bool:
    async with get_db() as db:
        cur = await db.execute("DELETE FROM reminders WHERE id = ? AND uid = ? AND scope = 'family'", (todo_id, owner_id))
        await db.commit()
        return cur.rowcount > 0


async def list_groceries(owner_id: int, limit: int = 60) -> list[dict[str, Any]]:
    async with get_db() as db:
        cur = await db.execute(
            "SELECT * FROM family_groceries WHERE owner_id = ? ORDER BY bought ASC, id DESC LIMIT ?",
            (owner_id, limit),
        )
        rows = []
        for r in await cur.fetchall():
            d = dict(r)
            d["bought"] = bool(d["bought"])
            rows.append(d)
    return rows


async def add_grocery(owner_id: int, name: str, added_by: str = "", category: str = "日用") -> dict[str, Any]:
    clean_name = (name or "").strip()[:60]
    if not clean_name:
        raise ValueError("商品名称不能为空")
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            """
            INSERT INTO family_groceries(owner_id, name, category, bought, added_by, created_at, updated_at)
            VALUES (?, ?, ?, 0, ?, ?, ?)
            """,
            (owner_id, clean_name, (category or "日用").strip()[:20], (added_by or "").strip()[:24], now, now),
        )
        gid = cur.lastrowid
        await db.commit()
        cur2 = await db.execute("SELECT * FROM family_groceries WHERE id = ?", (gid,))
        d = dict(await cur2.fetchone())
    d["bought"] = bool(d["bought"])
    return d


async def toggle_grocery(owner_id: int, grocery_id: int, bought: bool) -> dict[str, Any] | None:
    now = int(time.time())
    async with get_db() as db:
        cur = await db.execute(
            "UPDATE family_groceries SET bought = ?, updated_at = ? WHERE id = ? AND owner_id = ?",
            (int(bought), now, grocery_id, owner_id),
        )
        await db.commit()
        if cur.rowcount == 0:
            return None
        cur2 = await db.execute("SELECT * FROM family_groceries WHERE id = ?", (grocery_id,))
        d = dict(await cur2.fetchone())
    d["bought"] = bool(d["bought"])
    return d


async def delete_grocery(owner_id: int, grocery_id: int) -> bool:
    async with get_db() as db:
        cur = await db.execute("DELETE FROM family_groceries WHERE id = ? AND owner_id = ?", (grocery_id, owner_id))
        await db.commit()
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# 3. 家庭一屏聚合数据（供 Android App 首屏与多页刷新）
# ---------------------------------------------------------------------------
async def get_family_home(user: dict[str, Any]) -> dict[str, Any]:
    owner_id = await get_owner_id()
    prof_list = await profiles.list_profiles(owner_id)
    for p in prof_list:
        p["age_label"] = compute_age_label(p.get("birth_date", ""))
    events = await profiles.list_health_events(owner_id, limit=50)
    upcoming = await profiles.upcoming_health_events(owner_id, within_days=30)
    todos = await list_family_todos(owner_id, limit=40)
    groceries = await list_groceries(owner_id, limit=60)
    async with get_db() as db:
        cur = await db.execute("SELECT id, name, username, role FROM users ORDER BY CASE WHEN role='owner' THEN 0 ELSE 1 END, id ASC")
        members = [dict(r) for r in await cur.fetchall()]
        cur2 = await db.execute(
            "SELECT id, sender_name, role, content, created_at FROM family_chat_messages WHERE owner_id = ? ORDER BY id DESC LIMIT 30",
            (owner_id,),
        )
        chat_hist = [dict(r) for r in reversed(await cur2.fetchall())]

    return {
        "user": user,
        "members": members,
        "profiles": prof_list,
        "health_events": events,
        "upcoming_health": upcoming,
        "todos": todos,
        "groceries": groceries,
        "chat_history": chat_hist,
    }


# ---------------------------------------------------------------------------
# 4. 严格隔离的家庭版 AI「小家」（绝不暴露管理员股票/工作/私密记忆）
# ---------------------------------------------------------------------------
_FAMILY_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "add_family_todo",
            "description": "添加一条全家人共享的待办提醒（如“4小时后给果果量体温”、“明天下午3点去打疫苗”）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "提醒事项内容"},
                    "due_at": {"type": "string", "description": "可选到期时间，格式 YYYY-MM-DD HH:MM"},
                    "note": {"type": "string"},
                    "priority": {"type": "string", "enum": ["low", "normal", "high"]},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_family_grocery",
            "description": "向家庭共享菜篮子/缺货清单添加物品（如鲜牛奶、纸尿裤、胡萝卜）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "items": {"type": "array", "items": {"type": "string"}, "description": "要加入菜篮子的一个或多个物品名称"},
                },
                "required": ["items"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "log_family_health_event",
            "description": "为宝宝或家庭成员记录体温、发烧生病、用药、体检、疫苗接种或身高体重。",
            "parameters": {
                "type": "object",
                "properties": {
                    "profile_name": {"type": "string", "description": "成员姓名，如 果果"},
                    "kind": {"type": "string", "enum": ["checkup", "vaccine", "illness", "medication", "growth"]},
                    "title": {"type": "string", "description": "简明记录标题，如 腋温37.8°C 或 美林布洛芬2.5ml"},
                    "details": {"type": "string"},
                    "next_due_date": {"type": "string", "description": "可选下次复查/接种日期 YYYY-MM-DD"},
                },
                "required": ["profile_name", "kind", "title"],
            },
        },
    },
]


async def run_family_chat_turn(
    user: dict[str, Any],
    message: str,
    llm_router: ModelRouter,
    image_base64: str = "",
    image_mime: str = "image/jpeg",
) -> dict[str, Any]:
    """家庭版 AI 对话：仅读取家庭健康/待办/菜篮子上下文，严禁接触管理员个人隐私数据。"""
    owner_id = await get_owner_id()
    clean_msg = (message or "").strip()[:3000]
    if not clean_msg and not image_base64:
        raise ValueError("请输入内容或上传照片")

    vision_text = ""
    if image_base64:
        if await llm_router.has_vision_model():
            try:
                raw_img = base64.b64decode(image_base64)
                vision_text = await llm_router.analyze_image(
                    raw_img,
                    mime_type=image_mime or "image/jpeg",
                    prompt="请精准识别这张家庭照片中的文字、药品用法用量、化验单数值与异常指标，结构化输出清晰中文。",
                    uid=user["id"],
                )
            except Exception as exc:
                vision_text = f"（图片识别暂不可用：{exc}）"
        else:
            vision_text = "（提示：管理员尚未在设置中配置视觉模型，暂无法直接看图，请用文字描述照片上的药名或数值。）"

    user_display = clean_msg or "📷 发送了一张照片"
    now = int(time.time())
    async with get_db() as db:
        await db.execute(
            "INSERT INTO family_chat_messages(owner_id, sender_uid, sender_name, role, content, created_at) VALUES (?, ?, ?, 'user', ?, ?)",
            (owner_id, user["id"], user["name"], user_display, now),
        )
        await db.commit()

    if not await llm_router.has_chat_model():
        reply = "管理员尚未配置大模型接口，配置后即可在家庭 App 里随时向「小家」提问。"
        async with get_db() as db:
            await db.execute(
                "INSERT INTO family_chat_messages(owner_id, sender_uid, sender_name, role, content, created_at) VALUES (?, ?, '小家', 'assistant', ?, ?)",
                (owner_id, user["id"], reply, int(time.time())),
            )
            await db.commit()
        return {"reply": reply, "actions_taken": []}

    # 仅组装家庭共享上下文（绝不读取 memories / invest / knowledge / files）
    prof_list = await profiles.list_profiles(owner_id)
    prof_lines = [
        f"- {p['name']}（{profiles.RELATION_LABELS.get(p['relation'], '家人')}，出生 {p.get('birth_date') or '未填'}，月龄/年龄 {compute_age_label(p.get('birth_date', '')) or '未知'}，过敏史：{p.get('allergies') or '无'}）"
        for p in prof_list
    ]
    recent_ev = await profiles.list_health_events(owner_id, limit=8)
    ev_lines = [f"- [{e['event_date']}] {e['profile_name']} · {e['title']}（{e.get('details', '')[:60]}）" for e in recent_ev]
    todos = await list_family_todos(owner_id, limit=10)
    todo_lines = [f"- {t['title']}（{t['due_label']}）" for t in todos if t["status"] == "pending"]
    groceries = await list_groceries(owner_id, limit=20)
    groc_names = [g["name"] for g in groceries if not g["bought"]]

    async with get_db() as db:
        cur = await db.execute(
            "SELECT role, sender_name, content FROM family_chat_messages WHERE owner_id = ? ORDER BY id DESC LIMIT 10",
            (owner_id,),
        )
        hist_rows = list(reversed([dict(r) for r in await cur.fetchall()]))

    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    sys_prompt = (
        f"你是家庭专属温暖助手「小家」，正在为家庭成员「{user['name']}」服务。当前时间：{now_str}。\n"
        "职责：耐心、温暖、口语化地解答育儿辅食、宝宝体温用药参考、日常做饭食谱、家庭生活常识，并帮全家人记健康记录、家庭待办和买菜清单。\n"
        "安全与医疗边界：涉及发烧用药或医疗判断时，务必给出循证温和建议并提醒以儿科医生/药品说明书为准。\n"
        "严格隐私：你只服务家庭日常共享场景，不讨论股票投资或工作机密。\n\n"
        f"### 家庭成员健康档案\n{chr(10).join(prof_lines) or '暂无'}\n\n"
        f"### 近期健康记录\n{chr(10).join(ev_lines) or '暂无'}\n\n"
        f"### 当前家庭待办\n{chr(10).join(todo_lines) or '暂无'}\n\n"
        f"### 菜篮子待买\n{('、'.join(groc_names)) if groc_names else '暂无'}"
    )

    llm_msgs: list[dict[str, Any]] = [{"role": "system", "content": sys_prompt}]
    for h in hist_rows[:-1]:
        llm_msgs.append({"role": h["role"], "content": h["content"][:800]})
    last_prompt = clean_msg or "请结合我上传的照片帮我解读并给出家庭实用建议。"
    if vision_text:
        last_prompt += f"\n\n[照片识别内容]\n{vision_text[:4000]}"
    llm_msgs.append({"role": "user", "content": last_prompt})

    actions_taken: list[str] = []
    final_reply = ""
    try:
        for _ in range(3):
            turn_text = ""
            turn_calls: list[dict[str, Any]] = []
            async for ev in llm_router.stream_chat(llm_msgs, tools=_FAMILY_TOOLS, tier="strong", timeout=60.0, temperature=0.5):
                if ev["type"] == "assistant_turn":
                    turn_text = ev["content"]
                    turn_calls = ev["tool_calls"]
            if not turn_calls:
                final_reply = turn_text.strip()
                break
            llm_msgs.append({"role": "assistant", "content": turn_text or "", "tool_calls": turn_calls})
            for tc in turn_calls:
                fn = tc.get("function") or {}
                tname = fn.get("name", "")
                try:
                    targs = json.loads(fn.get("arguments") or "{}")
                    if not isinstance(targs, dict):
                        targs = {}
                except ValueError:
                    targs = {}
                tool_res: dict[str, Any]
                try:
                    if tname == "add_family_todo":
                        item = await create_family_todo(
                            owner_id=owner_id,
                            title=str(targs.get("title") or ""),
                            due_at=str(targs.get("due_at") or ""),
                            note=str(targs.get("note") or ""),
                            priority=str(targs.get("priority") or "normal"),
                            added_by=user["name"],
                        )
                        msg_s = f"已添家庭待办「{item['title']}」"
                        actions_taken.append(msg_s)
                        tool_res = {"ok": True, "summary": msg_s}
                    elif tname == "add_family_grocery":
                        added = []
                        for nm in targs.get("items") or []:
                            if str(nm).strip():
                                await add_grocery(owner_id, str(nm).strip(), added_by=user["name"])
                                added.append(str(nm).strip())
                        msg_s = f"已加入菜篮子：{'、'.join(added)}"
                        if added:
                            actions_taken.append(msg_s)
                        tool_res = {"ok": True, "summary": msg_s}
                    elif tname == "log_family_health_event":
                        p_name = str(targs.get("profile_name") or "").strip()
                        matched = next((p for p in prof_list if p_name and p_name in p["name"]), prof_list[0] if prof_list else None)
                        if not matched:
                            matched = await profiles.upsert_profile(owner_id, name=p_name or "宝宝", relation="child")
                        ev_rec = await profiles.log_health_event(
                            uid=owner_id,
                            profile_id=matched["id"],
                            kind=str(targs.get("kind") or "checkup"),
                            title=str(targs.get("title") or ""),
                            details=str(targs.get("details") or ""),
                            next_due_date=str(targs.get("next_due_date") or ""),
                        )
                        msg_s = f"已为{matched['name']}记入健康记录「{ev_rec['title']}」"
                        actions_taken.append(msg_s)
                        tool_res = {"ok": True, "summary": msg_s}
                    else:
                        tool_res = {"error": "不支持的工具"}
                except Exception as exc:
                    tool_res = {"error": str(exc)}
                llm_msgs.append(
                    {"role": "tool", "tool_call_id": tc.get("id", ""), "content": json.dumps(tool_res, ensure_ascii=False)}
                )
    except LLMError as exc:
        final_reply = f"抱歉，小家刚刚开小差了（{exc}），请稍后再试一下。"

    if not final_reply:
        final_reply = "已为你办妥啦！" + (" " + "；".join(actions_taken) if actions_taken else "")

    async with get_db() as db:
        await db.execute(
            "INSERT INTO family_chat_messages(owner_id, sender_uid, sender_name, role, content, created_at) VALUES (?, ?, '小家', 'assistant', ?, ?)",
            (owner_id, user["id"], final_reply, int(time.time())),
        )
        await db.commit()

    return {"reply": final_reply, "actions_taken": actions_taken}
