"""V9 事件与异动驱动的主动守望引擎：盘中股价涨跌/到价预警、上市公司新公告实时监控、RSS 关键词即时捕捉。"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from typing import Any

from app import market, rag, search
from app.db import get_db
from app.domains import invest
from app.llm import ModelRouter

VALID_RULE_TYPES = ("stock_move", "stock_announcement", "rss_keyword")


def _split_targets(target: str) -> list[str]:
    return [s.strip() for s in re.split(r"[,，、;\s]+", target or "") if s.strip()]


def _is_a_share_trading_window(now_dt: dt.datetime) -> bool:
    if now_dt.weekday() >= 5:
        return False
    hm = now_dt.hour * 60 + now_dt.minute
    return (9 * 60 + 15 <= hm <= 11 * 60 + 35) or (12 * 60 + 55 <= hm <= 15 * 60 + 10)


async def create_watch_rule(
    uid: int,
    name: str,
    rule_type: str,
    target: str,
    condition: dict[str, Any] | None = None,
    cooldown_minutes: int = 180,
    notify_feishu: bool = True,
) -> dict[str, Any]:
    clean_name = (name or "").strip()[:80]
    rtype = rule_type if rule_type in VALID_RULE_TYPES else "stock_move"
    clean_target = (target or "").strip()[:400]
    if not clean_name or not clean_target:
        raise ValueError("监控规则名称与监控目标均不能为空")
    if rtype == "rss_keyword":
        rag._is_safe_public_url(clean_target)

    cond = dict(condition or {})
    if rtype == "stock_move" and not any(k in cond and cond[k] not in (None, "") for k in ("pct_threshold", "price_above", "price_below")):
        cond["pct_threshold"] = 5.0
    cd = max(5, min(1440, int(cooldown_minutes or 180)))
    now = int(time.time())

    async with get_db() as db:
        cur = await db.execute(
            """
            INSERT INTO watch_rules(uid, name, rule_type, target, condition_json, cooldown_minutes, enabled, notify_feishu, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (uid, clean_name, rtype, clean_target, json.dumps(cond, ensure_ascii=False), cd, int(notify_feishu), now, now),
        )
        rid = cur.lastrowid
        await db.commit()
        cur2 = await db.execute("SELECT * FROM watch_rules WHERE id = ?", (rid,))
        row = dict(await cur2.fetchone())
    return _hydrate_rule(row)


def _hydrate_rule(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    try:
        out["condition"] = json.loads(out.get("condition_json") or "{}")
    except ValueError:
        out["condition"] = {}
    out["enabled"] = bool(out.get("enabled", 1))
    out["notify_feishu"] = bool(out.get("notify_feishu", 1))
    return out


async def list_watch_rules(uid: int, only_enabled: bool = False) -> list[dict[str, Any]]:
    async with get_db() as db:
        sql = "SELECT * FROM watch_rules WHERE uid = ?"
        if only_enabled:
            sql += " AND enabled = 1"
        sql += " ORDER BY id DESC"
        cur = await db.execute(sql, (uid,))
        return [_hydrate_rule(dict(r)) for r in await cur.fetchall()]


async def toggle_watch_rule(uid: int, rule_id: int, enabled: bool) -> dict[str, Any] | None:
    async with get_db() as db:
        cur = await db.execute(
            "UPDATE watch_rules SET enabled = ?, updated_at = ? WHERE id = ? AND uid = ?",
            (int(enabled), int(time.time()), rule_id, uid),
        )
        await db.commit()
        if cur.rowcount == 0:
            return None
        cur2 = await db.execute("SELECT * FROM watch_rules WHERE id = ?", (rule_id,))
        return _hydrate_rule(dict(await cur2.fetchone()))


async def delete_watch_rule(uid: int, rule_id: int) -> bool:
    async with get_db() as db:
        cur = await db.execute("DELETE FROM watch_rules WHERE id = ? AND uid = ?", (rule_id, uid))
        await db.commit()
        return cur.rowcount > 0


async def _resolve_stock_targets(uid: int, target: str) -> list[str]:
    if target.strip().upper() in ("PORTFOLIO", "持仓", "全部持仓", "我的持仓"):
        theses = await invest.list_theses(uid)
        syms = [t["symbol"] or t["name"] for t in theses if t.get("status") != "closed"]
        return syms[:10]
    return _split_targets(target)[:10]


async def evaluate_watch_rules(
    llm_router: ModelRouter | None = None,
    uid: int | None = None,
    force: bool = False,
) -> list[dict[str, Any]]:
    """巡检到期的事件/异动守望规则，命中条件时立即写入站内通知并秒推飞书。"""
    from app.autonomous import create_notification

    now = int(time.time())
    now_dt = dt.datetime.fromtimestamp(now)
    async with get_db() as db:
        if uid is not None:
            cur = await db.execute("SELECT * FROM watch_rules WHERE uid = ? AND enabled = 1 ORDER BY id ASC", (uid,))
        else:
            cur = await db.execute("SELECT * FROM watch_rules WHERE enabled = 1 ORDER BY id ASC")
        rules = [dict(r) for r in await cur.fetchall()]

    alerts: list[dict[str, Any]] = []
    for raw_rule in rules:
        rule = _hydrate_rule(raw_rule)
        rtype = rule["rule_type"]
        last_chk = int(rule.get("last_checked_at") or 0)
        last_trig = int(rule.get("last_triggered_at") or 0)
        cooldown_sec = int(rule.get("cooldown_minutes") or 180) * 60

        if not force:
            if rtype == "stock_move":
                if not _is_a_share_trading_window(now_dt):
                    continue
                if now - last_chk < 180:  # 交易时段每 3 分钟巡检一次
                    continue
            else:
                if now - last_chk < 900:  # 公告与 RSS 每 15 分钟巡检一次
                    continue

        try:
            state = json.loads(raw_rule.get("last_state_json") or "{}")
            if not isinstance(state, dict):
                state = {}
        except ValueError:
            state = {}

        cond = rule["condition"]
        in_cooldown = (not force) and last_trig > 0 and (now - last_trig < cooldown_sec)
        hit_title = ""
        hit_body = ""
        hit_color = "red"

        try:
            if rtype == "stock_move":
                symbols = await _resolve_stock_targets(rule["uid"], rule["target"])
                if symbols:
                    q_res = await market.get_stock_quotes(symbols)
                    pct_th = float(cond["pct_threshold"]) if cond.get("pct_threshold") not in (None, "") else None
                    p_above = float(cond["price_above"]) if cond.get("price_above") not in (None, "") else None
                    p_below = float(cond["price_below"]) if cond.get("price_below") not in (None, "") else None

                    triggered_lines: list[str] = []
                    for q in q_res.get("quotes") or []:
                        price = float(q.get("price") or 0)
                        pct = float(q.get("change_pct") or 0)
                        reasons: list[str] = []
                        if pct_th is not None and abs(pct) >= pct_th:
                            reasons.append(f"涨跌幅 {'+' if pct > 0 else ''}{pct:.2f}%（阈值 ±{pct_th:g}%）")
                        if p_above is not None and price >= p_above:
                            reasons.append(f"现价 {price} 突破目标上限 {p_above}")
                        if p_below is not None and price > 0 and price <= p_below:
                            reasons.append(f"现价 {price} 跌破下限预警 {p_below}")
                        if reasons:
                            triggered_lines.append(
                                f"- **{q['name']}({q['code']})**：现价 **{price}**（{'+' if pct > 0 else ''}{pct:.2f}%），触发：{'；'.join(reasons)}"
                            )
                    if triggered_lines and not in_cooldown:
                        hit_title = f"🚨 行情异动预警：{rule['name'][:40]}"
                        hit_body = "\n".join(triggered_lines)
                        hit_color = "red"

            elif rtype == "stock_announcement":
                symbols = await _resolve_stock_targets(rule["uid"], rule["target"])
                seen: set[str] = set(state.get("seen_titles") or [])
                is_seed = not bool(seen) and not force
                keywords = [str(k).strip().lower() for k in (cond.get("keywords") or []) if str(k).strip()]
                new_hits: list[str] = []
                all_seen_now: list[str] = list(seen)

                for sym in symbols[:6]:
                    info = await market.get_stock_news_and_announcements(sym, news_limit=0, ann_limit=5)
                    sname = (info.get("quote") or {}).get("name") or sym
                    for ann in info.get("announcements") or []:
                        atitle = str(ann.get("title") or "").strip()
                        if not atitle:
                            continue
                        key = f"{sname}:{atitle}"
                        if key not in seen:
                            all_seen_now.append(key)
                            seen.add(key)
                            if not is_seed:
                                if not keywords or any(kw in atitle.lower() for kw in keywords):
                                    date_s = ann.get("date") or ""
                                    url_s = ann.get("url") or ""
                                    link_part = f"（[查看原文]({url_s})）" if url_s else ""
                                    new_hits.append(f"- **{sname}** [{date_s}] {atitle}{link_part}")
                state["seen_titles"] = all_seen_now[-120:]
                if new_hits and not in_cooldown:
                    hit_title = f"📢 新公告预警：{rule['name'][:40]}"
                    hit_body = "\n".join(new_hits[:6])
                    hit_color = "orange"

            elif rtype == "rss_keyword":
                items = await search.fetch_rss_feed(rule["target"], limit=10)
                seen_links: set[str] = set(state.get("seen_links") or [])
                is_seed = not bool(seen_links) and not force
                keywords = [str(k).strip().lower() for k in (cond.get("keywords") or []) if str(k).strip()]
                new_hits = []
                all_links = list(seen_links)
                for it in items:
                    link = str(it.get("url") or it.get("title") or "").strip()
                    it_title = str(it.get("title") or "").strip()
                    snip = str(it.get("snippet") or "")
                    if not link or link in seen_links:
                        continue
                    seen_links.add(link)
                    all_links.append(link)
                    if not is_seed:
                        hay = f"{it_title} {snip}".lower()
                        if not keywords or any(kw in hay for kw in keywords):
                            new_hits.append(f"- [{it_title}]({link})：{snip[:100]}")
                state["seen_links"] = all_links[-120:]
                if new_hits and not in_cooldown:
                    hit_title = f"📡 关键词情报捕捉：{rule['name'][:40]}"
                    hit_body = "\n".join(new_hits[:5])
                    hit_color = "blue"
        except Exception:
            pass

        triggered_ts = now if hit_title else last_trig
        async with get_db() as db:
            await db.execute(
                """
                UPDATE watch_rules
                SET last_checked_at = ?, last_triggered_at = ?, last_state_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (now, triggered_ts, json.dumps(state, ensure_ascii=False), now, rule["id"]),
            )
            await db.commit()

        if hit_title:
            await create_notification(
                uid=rule["uid"],
                title=hit_title,
                body=hit_body,
                kind="alert",
                link_tab="proactive",
                push_feishu=rule["notify_feishu"],
                feishu_color=hit_color,
            )
            alerts.append({"rule_id": rule["id"], "name": rule["name"], "title": hit_title, "body": hit_body})
    return alerts
