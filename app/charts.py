"""高清中文数据图表渲染引擎（matplotlib Agg 无头后端，自动适配中文字体并支持嵌入 PPT / Word / HTML 报告）。"""
from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path
import secrets
import tempfile
from typing import Any

import matplotlib
matplotlib.use("Agg")
from matplotlib import font_manager
import matplotlib.pyplot as plt

_PALETTE = ["#235745", "#C98C2B", "#3A6EA5", "#A33B30", "#6B8E78", "#7E5A9B", "#D97742"]
_CJK_FONT_CANDIDATES = (
    "WenQuanYi Zen Hei",
    "PingFang SC",
    "Hiragino Sans GB",
    "STHeiti",
    "Noto Sans CJK SC",
    "Source Han Sans SC",
    "Microsoft YaHei",
    "SimHei",
    "Arial Unicode MS",
    "DejaVu Sans",
)
_FONT_CONFIGURED = False


def _ensure_cjk_font() -> str:
    global _FONT_CONFIGURED
    available = {f.name for f in font_manager.fontManager.ttflist}
    chosen = "DejaVu Sans"
    for name in _CJK_FONT_CANDIDATES:
        if name in available:
            chosen = name
            break
    if not _FONT_CONFIGURED:
        plt.rcParams["font.sans-serif"] = [chosen, "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False
        _FONT_CONFIGURED = True
    return chosen


def _to_floats(vals: Any) -> list[float]:
    out: list[float] = []
    if not isinstance(vals, list):
        return out
    for v in vals:
        try:
            if isinstance(v, str):
                cleaned = v.replace("%", "").replace(",", "").replace("¥", "").replace("$", "").strip()
                out.append(float(cleaned))
            else:
                out.append(float(v))
        except (ValueError, TypeError):
            out.append(0.0)
    return out


def _normalize_chart_spec(spec: dict[str, Any]) -> tuple[str, str, str, list[str], list[dict[str, Any]]]:
    ctype = str(spec.get("type") or "bar").strip().lower()
    if ctype not in ("bar", "horizontal_bar", "line", "pie"):
        ctype = "bar"
    title = str(spec.get("title") or "").strip()[:80]
    unit = str(spec.get("unit") or spec.get("y_label") or "").strip()[:24]
    labels = [str(x)[:20] for x in (spec.get("labels") or [])[:16]]

    raw_series = spec.get("series")
    series: list[dict[str, Any]] = []
    if isinstance(raw_series, list) and raw_series:
        for idx, s in enumerate(raw_series[:5]):
            if isinstance(s, dict):
                vals = _to_floats(s.get("values"))
                if vals:
                    series.append({"name": str(s.get("name") or f"系列{idx + 1}")[:24], "values": vals})
    elif spec.get("values"):
        vals = _to_floats(spec.get("values"))
        if vals:
            series.append({"name": str(spec.get("series_name") or "数值")[:24], "values": vals})

    if not labels and series:
        labels = [f"项{i + 1}" for i in range(len(series[0]["values"]))]
    if not labels or not series:
        raise ValueError("图表数据不完整：需要 labels 与 values/series")

    # 对齐每个系列的长度
    n = len(labels)
    for s in series:
        vals = s["values"]
        if len(vals) < n:
            vals = vals + [0.0] * (n - len(vals))
        s["values"] = vals[:n]
    return ctype, title, unit, labels, series


def render_chart_bytes(spec: dict[str, Any], width: float = 7.4, height: float = 4.3, dpi: int = 180) -> bytes:
    """将结构化图表规范渲染为高清中文 PNG 字节流。"""
    _ensure_cjk_font()
    ctype, title, unit, labels, series = _normalize_chart_spec(spec)

    fig, ax = plt.subplots(figsize=(width, height), dpi=dpi)
    fig.patch.set_facecolor("#FFFDF8")
    ax.set_facecolor("#FFFDF8")

    if ctype == "pie":
        vals = [max(0.0, v) for v in series[0]["values"]]
        if sum(vals) <= 0:
            vals = [1.0] * len(labels)
        colors = [_PALETTE[i % len(_PALETTE)] for i in range(len(labels))]
        wedges, texts, autotexts = ax.pie(
            vals,
            labels=labels,
            colors=colors,
            autopct="%1.1f%%",
            startangle=135,
            pctdistance=0.72,
            wedgeprops={"edgecolor": "#FFFDF8", "linewidth": 1.6},
        )
        for t in texts:
            t.set_fontsize(10)
            t.set_color("#1F3A32")
        for at in autotexts:
            at.set_fontsize(9)
            at.set_color("#FFFFFF")
            at.set_fontweight("bold")
        ax.axis("equal")
    elif ctype == "horizontal_bar":
        y_pos = list(range(len(labels)))
        vals = series[0]["values"]
        colors = [_PALETTE[i % len(_PALETTE)] for i in range(len(labels))]
        bars = ax.barh(y_pos, vals, color=colors, height=0.58, edgecolor="none")
        ax.set_yticks(y_pos)
        ax.set_yticklabels(labels, fontsize=10, color="#1F3A32")
        ax.invert_yaxis()
        ax.grid(axis="x", linestyle="--", alpha=0.32, color="#B8C2B8")
        ax.set_axisbelow(True)
        for bar, v in zip(bars, vals):
            offset = (max(abs(x) for x in vals) or 1.0) * 0.02
            xpos = v + offset if v >= 0 else v - offset
            ha = "left" if v >= 0 else "right"
            ax.text(xpos, bar.get_y() + bar.get_height() / 2, f"{v:g}{unit}", va="center", ha=ha, fontsize=9, color="#1F3A32")
        if unit:
            ax.set_xlabel(unit, fontsize=10, color="#5F6F67")
    elif ctype == "line":
        x_pos = list(range(len(labels)))
        for si, s in enumerate(series):
            color = _PALETTE[si % len(_PALETTE)]
            ax.plot(x_pos, s["values"], marker="o", linewidth=2.3, markersize=6, color=color, label=s["name"])
            if len(series) <= 2:
                for x, v in zip(x_pos, s["values"]):
                    ax.annotate(f"{v:g}", (x, v), textcoords="offset points", xytext=(0, 7), ha="center", fontsize=8.5, color=color)
        ax.set_xticks(x_pos)
        ax.set_xticklabels(labels, fontsize=9.5, color="#1F3A32", rotation=15 if len(labels) > 6 else 0)
        ax.grid(axis="y", linestyle="--", alpha=0.35, color="#B8C2B8")
        ax.set_axisbelow(True)
        if unit:
            ax.set_ylabel(unit, fontsize=10, color="#5F6F67")
        if len(series) > 1:
            ax.legend(frameon=False, fontsize=9)
    else:  # bar
        x_pos = list(range(len(labels)))
        n_s = len(series)
        bar_w = min(0.62, 0.78 / max(1, n_s))
        for si, s in enumerate(series):
            offsets = [x + (si - (n_s - 1) / 2) * bar_w for x in x_pos]
            color = _PALETTE[si % len(_PALETTE)]
            bars = ax.bar(offsets, s["values"], width=bar_w * 0.92, color=color, label=s["name"])
            if n_s <= 2:
                for bar, v in zip(bars, s["values"]):
                    va = "bottom" if v >= 0 else "top"
                    ax.text(
                        bar.get_x() + bar.get_width() / 2,
                        v,
                        f"{v:g}",
                        ha="center",
                        va=va,
                        fontsize=8.5,
                        color="#1F3A32",
                    )
        ax.set_xticks(x_pos)
        ax.set_xticklabels(labels, fontsize=9.5, color="#1F3A32", rotation=15 if len(labels) > 6 else 0)
        ax.axhline(0, color="#9AA59D", linewidth=0.8)
        ax.grid(axis="y", linestyle="--", alpha=0.35, color="#B8C2B8")
        ax.set_axisbelow(True)
        if unit:
            ax.set_ylabel(unit, fontsize=10, color="#5F6F67")
        if n_s > 1:
            ax.legend(frameon=False, fontsize=9)

    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for spine in ("left", "bottom"):
        if ctype != "pie":
            ax.spines[spine].set_color("#C5CEC5")

    if title:
        ax.set_title(title, fontsize=13, fontweight="bold", color="#1F3A32", pad=12)

    fig.tight_layout()
    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, facecolor=fig.get_facecolor())
    plt.close(fig)
    return buf.getvalue()


def render_chart_file(spec: dict[str, Any], width: float = 7.4, height: float = 4.3, dpi: int = 180) -> Path:
    """将图表渲染为临时 PNG 文件（供 python-pptx / python-docx 嵌入）。"""
    png_bytes = render_chart_bytes(spec, width=width, height=height, dpi=dpi)
    tmp_dir = Path(tempfile.gettempdir()) / "hejia_charts"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    path = tmp_dir / f"chart_{secrets.token_urlsafe(8)}.png"
    path.write_bytes(png_bytes)
    return path


def chart_to_data_uri(spec: dict[str, Any], width: float = 7.6, height: float = 4.2, dpi: int = 160) -> str:
    """渲染为 Base64 data URI（供交互式 HTML 报告离线内嵌）。"""
    png_bytes = render_chart_bytes(spec, width=width, height=height, dpi=dpi)
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")
