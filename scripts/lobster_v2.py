#!/usr/bin/env python3
"""
龙虾 v2 持仓监控核心模块
- 等级判断（S/A/B/C）
- 相对强弱分析
- 组合级风险提醒
- 结构化输出格式化
- 盘后日报生成
- 主分析入口 analyze_market
- 灰度 shadow 日志
"""

import json
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

try:
    from zoneinfo import ZoneInfo
except ImportError:
    try:
        from backports.zoneinfo import ZoneInfo
    except ImportError:
        ZoneInfo = None

_SCRIPT_DIR = Path(__file__).parent
_SHADOW_LOG = _SCRIPT_DIR.parent / "logs" / "lobster_v2_shadow.log"

# ═════════════════════════════════════════════════════════════
# 0. 工具函数
# ═════════════════════════════════════════════════════════════

def _normalize_timestamp(ts) -> Optional[float]:
    """兼容秒级/毫秒级 timestamp，返回秒级浮点数。"""
    if ts is None:
        return None
    try:
        ts = float(ts)
    except (TypeError, ValueError):
        return None
    if ts > 1e12:
        ts = ts / 1000.0
    return ts


def shadow_log(entry: dict) -> None:
    """
    灰度 shadow 日志：写入 logs/lobster_v2_shadow.log
    失败静默，不影响主流程。
    """
    try:
        entry["_logged_at"] = datetime.now(timezone.utc).isoformat()
        entry["display_timezone"] = "Asia/Shanghai"
        with open(_SHADOW_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
            f.flush()
    except Exception:
        pass


# ═════════════════════════════════════════════════════════════
# 1. 等级判断
# ═════════════════════════════════════════════════════════════

def get_tier(change_pct: float, tier_map: dict) -> str:
    """
    根据涨跌幅和 tier_map 返回提醒等级。
    tier_map 格式: {"A": 3.0, "S": 5.0}
    正阈值用于涨，负阈值用于跌（取绝对值比较）。
    """
    abs_chg = abs(change_pct)
    s_thresh = tier_map.get("S", 999)
    a_thresh = tier_map.get("A", 999)
    if abs_chg >= s_thresh:
        return "S"
    if abs_chg >= a_thresh:
        return "A"
    return "B"


# ═════════════════════════════════════════════════════════════
# 2. 相对强弱判断
# ═════════════════════════════════════════════════════════════

def relative_strength(stock_chg: float, index_chg: float) -> str:
    """
    个股 vs 指数涨跌幅，返回强弱类型。
    """
    diff = stock_chg - index_chg
    if abs(diff) < 2.0:
        return "市场跟随型"
    if diff >= 2.0:
        return "个股独立走强"
    if diff <= -2.0:
        return "个股独立走弱"
    if index_chg < -1.0 and stock_chg > -0.5:
        return "逆势强势"
    return "暂无法判断"


# ═════════════════════════════════════════════════════════════
# 3. 组合级提醒检查
# ═════════════════════════════════════════════════════════════

COMBO_RULES = [
    {
        "name": "中概/港股科技组合风险",
        "codes": ["3690.HK", "1810.HK", "PDD.US"],
        "min_count": 2,
        "min_abs_change": 3.0,
        "tier": "S",
        "desc": "美团、小米、PDD中有两只以上同时跌超3%"
    },
    {
        "name": "港股科技指数风险",
        "codes": ["3067.HK", "3690.HK", "1810.HK"],
        "conditions": [
            {"code": "3067.HK", "min_abs": 3.0},
        ],
        "extra_check": {
            "codes": ["3690.HK", "1810.HK"],
            "any_min_abs": 2.0
        },
        "tier": "A",
        "desc": "恒生科技ETF跌超3%，且美团或小米跌超2%"
    },
    {
        "name": "美股科技风险传导",
        "codes": ["QQQ.US", "PDD.US"],
        "conditions": [
            {"code": "QQQ.US", "min_abs": 3.0},
            {"code": "PDD.US", "min_abs": 5.0}
        ],
        "tier": "S",
        "desc": "QQQ跌超3%，同时PDD跌超5%"
    },
    {
        "name": "A股持仓风险",
        "codes": ["510300.SH", "600941.SH"],
        "conditions": [
            {"code": "510300.SH", "min_abs": 3.0},
            {"code": "600941.SH", "min_abs": 2.5}
        ],
        "tier": "S",
        "desc": "510300跌超3%，同时中国移动跌超2.5%"
    }
]


def check_combo_alerts(ticks: dict, today_str: str) -> list:
    """
    检查组合级提醒。返回 [(name, tier, desc, details), ...]
    ticks: {code: tick_dict}，tick 中需包含 change_ratio_acc
    """
    triggered = []
    for rule in COMBO_RULES:
        if "conditions" in rule:
            all_met = True
            details = []
            for cond in rule["conditions"]:
                code = cond["code"]
                tick = ticks.get(code)
                if not tick:
                    all_met = False
                    break
                chg = tick.get("change_ratio_acc", 0)
                if chg > -cond["min_abs"]:
                    all_met = False
                    break
                details.append(f"{code} {chg:+.2f}%")
            extra = rule.get("extra_check")
            if all_met and extra:
                any_met = False
                for code in extra["codes"]:
                    tick = ticks.get(code)
                    if not tick:
                        continue
                    chg = tick.get("change_ratio_acc", 0)
                    if chg <= -extra["any_min_abs"]:
                        any_met = True
                        details.append(f"{code} {chg:+.2f}%")
                        break
                if not any_met:
                    all_met = False
            if all_met:
                triggered.append((
                    rule["name"], rule["tier"], rule["desc"], " | ".join(details)
                ))
        else:
            count = 0
            details = []
            for code in rule["codes"]:
                tick = ticks.get(code)
                if not tick:
                    continue
                chg = tick.get("change_ratio_acc", 0)
                if chg <= -rule["min_abs_change"]:
                    count += 1
                    details.append(f"{code} {chg:+.2f}%")
            if count >= rule["min_count"]:
                triggered.append((
                    rule["name"], rule["tier"], rule["desc"], " | ".join(details)
                ))
    return triggered


# ═════════════════════════════════════════════════════════════
# 4. 格式化输出
# ═════════════════════════════════════════════════════════════

TIER_EMOJI = {"S": "🔴", "A": "🟠", "B": "🟡", "C": "⚪"}


def format_v2_alert(
    tier: str,
    stock_name: str,
    code: str,
    change_pct: float,
    price: float,
    index_name: str,
    index_chg: float,
    strength_type: str,
    position_logic: str,
    is_env_etf: bool = False,
    related_holdings: list = None,
    data_time: str = "",
    env_stale: bool = False,
) -> str:
    """生成龙虾 v2 结构化提醒文本。"""
    emoji = TIER_EMOJI.get(tier, "⚪")
    direction = "涨" if change_pct > 0 else "跌"
    abs_chg = abs(change_pct)

    lines = []
    lines.append(f"{emoji}【{tier}级｜{direction}幅提醒】{stock_name} {code}")
    lines.append("")
    lines.append("1. 发生了什么")
    lines.append(f"   当前 {price:.2f}，{direction}{abs_chg:.2f}%")
    if data_time:
        display_dt = data_time.replace("Asia/Shanghai", "北京时间")
        lines.append(f"   数据时间：{display_dt}")
    if is_env_etf:
        lines.append(f"   市场环境指数 {index_name} {index_chg:+.2f}%")
        if related_holdings:
            lines.append(f"   关联持仓：{', '.join(related_holdings)}")
    else:
        if env_stale:
            lines.append(f"   关联市场环境 {index_name}：基准行情过旧，暂不做相对强弱判断")
        else:
            lines.append(f"   关联市场环境 {index_name} {index_chg:+.2f}%")
    lines.append("")
    lines.append("2. 这属于什么类型")
    lines.append(f"   {strength_type}")
    lines.append("")
    lines.append("3. 为什么值得看")
    lines.append(f"   {position_logic}")
    if not is_env_etf:
        if env_stale:
            lines.append("   基准行情过旧，无法判断相对强弱，建议确认行情源。")
        elif strength_type == "个股独立走弱":
            lines.append("   个股弱于市场，需排查是否存在独立风险因素。")
        elif strength_type == "个股独立走强":
            lines.append("   个股强于市场，逻辑可能被强化。")
        elif strength_type == "逆势强势":
            lines.append("   市场下跌时个股抗跌，防御属性或结构性优势显现。")
        elif strength_type == "市场跟随型":
            lines.append("   与大盘同向波动，主要是市场情绪驱动，个股无独立异动。")
    lines.append("")
    lines.append("4. 当前判断")
    if tier == "S":
        if change_pct < 0:
            lines.append("   风险升高。需确认是市场情绪还是个股独立问题。")
        else:
            lines.append("   异动显著。需判断是情绪驱动还是基本面催化。")
    elif tier == "A":
        lines.append("   明显波动，建议当天查看，关注是否持续。")
    else:
        lines.append("   普通波动，纳入观察。")
    lines.append("")
    lines.append("5. 后续观察")
    if is_env_etf:
        lines.append(f"   - {related_holdings[0] if related_holdings else '关联持仓'}是否受影响")
    else:
        if strength_type == "个股独立走弱":
            lines.append("   - 是否有行业/公司特定利空消息")
            lines.append("   - 同板块其他个股是否同步走弱")
        elif strength_type == "市场跟随型":
            lines.append("   - 大盘趋势是否持续")
            lines.append("   - 板块内是否有分化")
        else:
            lines.append("   - 是否有消息/公告催化")
            lines.append("   - 成交量是否配合")
    lines.append("   - 收盘前是否回到正常区间")

    return "\n".join(lines)


def format_combo_alert(name: str, tier: str, desc: str, details: str) -> str:
    """格式化组合级提醒"""
    emoji = TIER_EMOJI.get(tier, "🔴")
    lines = []
    lines.append(f"{emoji}【{tier}级｜组合风险】{name}")
    lines.append("")
    lines.append(f"触发条件：{desc}")
    lines.append(f"当前状态：{details}")
    lines.append("")
    lines.append("建议：")
    lines.append("   - 检查组合整体风险敞口")
    lines.append("   - 确认是系统性风险还是个股独立问题")
    lines.append("   - 评估是否需要调整仓位或对冲")
    return "\n".join(lines)


# ═════════════════════════════════════════════════════════════
# 5. 盘后日报
# ═════════════════════════════════════════════════════════════

def _is_us_market_closed() -> bool:
    """简单判断美股是否已收盘（美东时间 16:00 后）。"""
    et_now = datetime.now(timezone(timedelta(hours=-4 if _is_dst() else -5)))
    return et_now.hour >= 16


def _is_dst() -> bool:
    """判断当前日期是否处于美国夏令时（3月第二个周日 ~ 11月第一个周日）。"""
    now = datetime.now()
    year = now.year
    # 3月第二个周日
    mar_start = datetime(year, 3, 8 + (6 - datetime(year, 3, 1).weekday()) % 7)
    # 11月第一个周日
    nov_end = datetime(year, 11, 1 + (6 - datetime(year, 11, 1).weekday()) % 7)
    return mar_start <= now < nov_end


def _summarize_v2_operations(date_str: str) -> dict:
    """从 shadow log 读取当日 v2 监控运行结果。"""
    result = {
        "triggered": 0,
        "weixin_pushed": 0,
        "kimiclaw_pushed": 0,
        "cooldown_blocked": 0,
        "same_quote_replay": 0,
        "benchmark_missing": 0,
        "benchmark_stale": 0,
        "old_logic_shadow_compare": 0,
        "symbols": set(),
    }
    if not _SHADOW_LOG.exists():
        return result

    date_prefix = date_str.replace("-", "")
    with open(_SHADOW_LOG, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            logged_at = d.get("_logged_at", "")
            # 简单过滤：日志时间包含当日日期
            if date_prefix not in logged_at.replace("-", ""):
                continue

            source = d.get("source", "")
            actually_pushed = d.get("actually_pushed", False)
            symbol = d.get("symbol", "")
            reason = d.get("cooldown_reason", "")
            not_reason = d.get("not_pushed_reason", "")

            if source == "monitor_v2":
                result["triggered"] += 1
                result["symbols"].add(symbol)
                if actually_pushed:
                    result["kimiclaw_pushed"] += 1
                if "冷却" in reason:
                    result["cooldown_blocked"] += 1
                if "同一行情" in reason:
                    result["same_quote_replay"] += 1
                if d.get("benchmark_missing"):
                    result["benchmark_missing"] += 1
                if d.get("benchmark_stale"):
                    result["benchmark_stale"] += 1
            elif source == "shadow_compare":
                result["old_logic_shadow_compare"] += 1
                if not_reason == "cooldown":
                    result["cooldown_blocked"] += 1
                elif not_reason == "same_quote_replay":
                    result["same_quote_replay"] += 1
                elif not_reason == "benchmark_missing":
                    result["benchmark_missing"] += 1
                elif not_reason == "benchmark_stale":
                    result["benchmark_stale"] += 1

    result["symbols"] = sorted(result["symbols"])
    return result


def build_daily_report(
    date_str: str,
    env_ticks: dict,
    holding_ticks: dict,
    state: dict = None,
    cfg: dict = None,
) -> str:
    """
    生成龙虾持仓风险日报（用户指定格式）。

    原则：
    1. 不写买入/卖出/加仓/减仓/止损/目标价/隐含空间等交易建议词
    2. 相对强弱量化：个股涨跌幅 - benchmark 涨跌幅，标明 |差值| 是否 ≥ 2%
    3. 新闻/资金/研报类判断带来源、时间戳、可信等级；无法确认的写"待确认"
    4. 美股未收盘时，PDD 标记"上一完整交易日/盘中观察"
    5. 删除情绪化表达，中性风险描述
    6. "明日重点看"只写风险观察条件
    """
    lines = []
    lines.append(f"【龙虾持仓风险日报】{date_str}")
    lines.append("")

    # ── 0. 系统运行状态 ─────────────────────────────────────
    lines.append("0. 系统运行状态")
    v2_ops = _summarize_v2_operations(date_str)
    lines.append(f"- 微信通道：{'正常' if v2_ops['weixin_pushed'] > 0 or v2_ops['triggered'] == 0 else '待确认'}")
    lines.append(f"- Kimi Claw 通道：{'正常' if v2_ops['kimiclaw_pushed'] > 0 or v2_ops['triggered'] == 0 else '待确认'}")
    lines.append(f"- v2 实际触发：{v2_ops['triggered']} 次")
    lines.append(f"- cooldown 拦截：{v2_ops['cooldown_blocked']} 次")
    lines.append(f"- benchmark_missing：{v2_ops['benchmark_missing']} 次")
    lines.append(f"- benchmark_stale：{v2_ops['benchmark_stale']} 次")
    lines.append(f"- 是否有重复推送：{'是' if v2_ops['same_quote_replay'] > 0 else '否'}")
    lines.append("")

    # ── 1. 市场环境 ────────────────────────────────────────
    lines.append("1. 市场环境")
    env_map = {
        "510300.SH": "A股",
        "3067.HK": "港股科技",
        "QQQ.US": "美股科技/中概",
    }
    data_times = []
    for code, tick in env_ticks.items():
        chg = tick.get("change_ratio_acc", 0)
        price = tick.get("price", 0)
        name = tick.get("_name", code)
        market_label = env_map.get(code, code)
        time_str = tick.get("time", "")
        if time_str:
            data_times.append(f"{name} {time_str}")
        lines.append(f"- {market_label}：{name} {code} {price:.2f}（{chg:+.2f}%）")
    if data_times:
        lines.append(f"- 数据时间：{'; '.join(data_times)}")
    else:
        lines.append("- 数据时间：待确认")
    lines.append("")

    # ── 2. 持仓表现表格 ────────────────────────────────────
    lines.append("2. 持仓表现表格")
    lines.append("")
    lines.append(f"{'股票':<16} {'涨跌幅':<10} {'benchmark':<12} {'benchmark涨跌':<10} {'相对差值':<10} {'v2类型':<12} {'风险等级':<6}")
    lines.append("-" * 82)

    table_rows = []
    for code, tick in holding_ticks.items():
        chg = tick.get("change_ratio_acc", 0)
        name = tick.get("_name", code)
        env_code = get_env_code(code)
        env_tick = env_ticks.get(env_code, {})
        env_chg = env_tick.get("change_ratio_acc", 0)
        env_name = env_tick.get("_name", env_code)
        diff = chg - env_chg

        if abs(diff) >= 2.0:
            rs_type = "个股独立异动" if diff > 0 else "个股独立走弱"
        else:
            rs_type = "市场跟随"

        # PDD 特殊处理
        us_closed = _is_us_market_closed()
        if code == "PDD.US" and not us_closed:
            status_note = "（上一完整交易日/盘中观察）"
            tier = "待确认"
        else:
            status_note = ""
            tier = get_tier(chg, tick.get("_tier_map", {"A": 3.0, "S": 5.0}))

        sign = "+" if chg >= 0 else ""
        diff_sign = "+" if diff >= 0 else ""
        tier_str = tier if tier != "C" else "-"

        row_text = (
            f"{name + status_note:<16} "
            f"{sign}{chg:.2f}%{'':<4} "
            f"{env_name:<12} "
            f"{env_chg:+.2f}%{'':<3} "
            f"{diff_sign}{diff:.2f}%{'':<3} "
            f"{rs_type:<12} "
            f"{tier_str:<6}"
        )
        table_rows.append({
            "text": row_text,
            "risk_score": abs(chg) + (abs(diff) if abs(diff) >= 2 else 0),
            "name": name,
            "code": code,
            "chg": chg,
            "diff": diff,
            "rs_type": rs_type,
            "tier": tier_str,
        })

    # 按风险得分排序后输出
    table_rows.sort(key=lambda x: x["risk_score"], reverse=True)
    for r in table_rows:
        lines.append(r["text"])
    lines.append("")

    # ── 3. 今日风险排序 ────────────────────────────────────
    lines.append("3. 今日风险排序")
    high_risk = [r for r in table_rows if abs(r["chg"]) >= 3.0 or abs(r["diff"]) >= 2.0]
    mid_risk = [r for r in table_rows if r not in high_risk and (1.5 <= abs(r["chg"]) < 3.0 or 1.0 <= abs(r["diff"]) < 2.0)]
    normal = [r for r in table_rows if r not in high_risk and r not in mid_risk]

    if high_risk:
        lines.append("- 最高风险：")
        for r in high_risk:
            sign = "+" if r["chg"] >= 0 else ""
            diff_sign = "+" if r["diff"] >= 0 else ""
            lines.append(
                f"  {r['name']} {r['code']}：{sign}{r['chg']:.2f}%，"
                f"相对差值 {diff_sign}{r['diff']:.2f}%，{r['rs_type']}，等级 {r['tier']}"
            )
    else:
        lines.append("- 最高风险：无")

    if mid_risk:
        lines.append("- 次高风险：")
        for r in mid_risk:
            sign = "+" if r["chg"] >= 0 else ""
            lines.append(f"  {r['name']} {r['code']}：{sign}{r['chg']:.2f}%，需持续观察")
    else:
        lines.append("- 次高风险：无")

    if normal:
        lines.append("- 正常观察：")
        for r in normal:
            sign = "+" if r["chg"] >= 0 else ""
            lines.append(f"  {r['name']} {r['code']}：{sign}{r['chg']:.2f}%，波动正常")
    else:
        lines.append("- 正常观察：无")
    lines.append("")

    # ── 4. 组合风险 ────────────────────────────────────────
    lines.append("4. 组合风险")
    combo_results = []
    for rule in COMBO_RULES:
        codes = rule.get("codes", [])
        min_count = rule.get("min_count", 2)
        min_abs = rule.get("min_abs_change", 3.0)
        matched = []
        for c in codes:
            t = holding_ticks.get(c, {})
            chg = t.get("change_ratio_acc", 0)
            if abs(chg) >= min_abs:
                matched.append((c, chg))
        status = f"触发（{len(matched)}/{len(codes)}只）" if len(matched) >= min_count else f"未触发（{len(matched)}/{len(codes)}只）"
        combo_results.append({
            "name": rule["name"],
            "status": status,
            "matched": matched,
            "desc": rule.get("desc", ""),
        })

    for cr in combo_results:
        lines.append(f"- {cr['name']}：{cr['status']}")
        if cr["matched"]:
            for c, chg in cr["matched"]:
                name = holding_ticks.get(c, {}).get("_name", c)
                lines.append(f"  - {name} {c}：{chg:+.2f}%")
        lines.append(f"  描述：{cr['desc']}")
    lines.append("")

    # ── 5. 个股观察点 ──────────────────────────────────────
    lines.append("5. 个股观察点")
    lines.append("（以下为风险观察条件，不构成任何交易建议）")
    lines.append("")

    for r in table_rows:
        if abs(r["chg"]) >= 2.0 or abs(r["diff"]) >= 2.0:
            lines.append(f"- {r['name']} {r['code']}：")
            if abs(r["diff"]) >= 2.0:
                direction = "走强" if r["diff"] > 0 else "走弱"
                lines.append(f"  当前为个股独立{direction}，观察是否回归市场同步")
            if abs(r["chg"]) >= 3.0:
                lines.append(f"  绝对波动超过 3%，观察明日是否延续")
            lines.append(f"  数据质量：{'待确认' if r['tier'] == '待确认' else '正常'}")
            lines.append("")

    # ── 6. 数据质量 ────────────────────────────────────────
    lines.append("6. 数据质量")
    missing = []
    stale = []
    inconsistent = []
    manual_confirm = []

    for code, tick in holding_ticks.items():
        if tick.get("_missing"):
            missing.append(f"{tick.get('_name', code)} {code}")
        if tick.get("_stale"):
            stale.append(f"{tick.get('_name', code)} {code}")
        if tick.get("_inconsistent"):
            inconsistent.append(f"{tick.get('_name', code)} {code}")
        if code == "PDD.US" and not _is_us_market_closed():
            manual_confirm.append(f"PDD.US 美股未收盘，数据为上一完整交易日/盘中观察")

    # benchmark 缺失/过旧
    for code, tick in holding_ticks.items():
        env_code = get_env_code(code)
        env_tick = env_ticks.get(env_code)
        if env_tick is None:
            missing.append(f"{tick.get('_name', code)} {code} 的 benchmark {env_code}")
        elif env_tick.get("_stale"):
            stale.append(f"{tick.get('_name', code)} {code} 的 benchmark {env_code}")

    lines.append(f"- 缺失：{', '.join(missing) if missing else '无'}")
    lines.append(f"- 过旧：{', '.join(stale) if stale else '无'}")
    lines.append(f"- 来源不一致：{', '.join(inconsistent) if inconsistent else '无'}")
    lines.append(f"- 需要人工确认的信息：{', '.join(manual_confirm) if manual_confirm else '无'}")
    lines.append("")

    lines.append("---")
    lines.append("免责声明：本日报仅为持仓风险监控记录，不构成任何投资建议。")

    return "\n".join(lines)



# ═════════════════════════════════════════════════════════════
# 6. 频控辅助
# ═════════════════════════════════════════════════════════════

def should_push_v2(
    tier: str,
    code: str,
    state: dict,
    cooldown_min: int = 30,
    is_us_night: bool = False,
    quote_ts: float = None,
    change_pct: float = None,
) -> tuple[bool, str]:
    """
    判断是否应该推送提醒。
    频控 key: single:{symbol}:{direction}
    event_fingerprint: {cooldown_key, quote_ts, tier, direction, change_pct}
    同一 fingerprint 不重复推送。
    返回 (should_push, reason)
    """
    now_ts = datetime.now().timestamp()
    direction = "up" if (change_pct is not None and change_pct > 0) else "down"
    key = f"single:{code}:{direction}"
    last = state.get("v2_cooldown", {}).get(key, {})

    # 构建当前 fingerprint
    fingerprint = {
        "cooldown_key": key,
        "quote_ts": quote_ts,
        "tier": tier,
        "direction": direction,
        "change_pct": round(change_pct, 4) if change_pct is not None else None,
    }

    if is_us_night and tier == "A":
        return False, "美股夜间A级进入早间摘要"

    if not last:
        return True, "首次触发"

    # 同一 event_fingerprint 不重复推送
    last_fp = last.get("fingerprint", {})
    if last_fp == fingerprint:
        return False, "同一行情已推送过"

    # 同一 quote_ts 不重复推送（兜底）
    if quote_ts is not None and last.get("quote_ts") == quote_ts:
        return False, "同一行情数据已推送过"

    last_time = last.get("time", 0)
    last_tier = last.get("tier", "C")
    elapsed = (now_ts - last_time) / 60

    if tier == "S" and last_tier == "A":
        return True, "A级升级为S级"

    if elapsed < cooldown_min:
        return False, f"冷却中（{elapsed:.0f}/{cooldown_min}分钟）"

    return True, "冷却已过"


def record_push_v2(code: str, tier: str, state: dict, quote_ts: float = None, change_pct: float = None):
    """记录推送时间与 event_fingerprint"""
    direction = "up" if (change_pct is not None and change_pct > 0) else "down"
    key = f"single:{code}:{direction}"
    if "v2_cooldown" not in state:
        state["v2_cooldown"] = {}
    state["v2_cooldown"][key] = {
        "time": datetime.now().timestamp(),
        "tier": tier,
        "quote_ts": quote_ts,
        "fingerprint": {
            "cooldown_key": key,
            "quote_ts": quote_ts,
            "tier": tier,
            "direction": direction,
            "change_pct": round(change_pct, 4) if change_pct is not None else None,
        },
    }


def should_push_combo(
    combo_name: str,
    state: dict,
    cooldown_min: int = 30,
) -> tuple[bool, str]:
    """组合风险独立频控。key: combo:{combo_name}"""
    now_ts = datetime.now().timestamp()
    key = f"combo:{combo_name}"
    last = state.get("combo_cooldown", {}).get(key, {})

    if not last:
        return True, "首次触发"

    last_time = last.get("time", 0)
    elapsed = (now_ts - last_time) / 60
    if elapsed < cooldown_min:
        return False, f"冷却中（{elapsed:.0f}/{cooldown_min}分钟）"

    return True, "冷却已过"


def record_push_combo(combo_name: str, state: dict):
    """记录组合风险推送时间。key: combo:{combo_name}"""
    key = f"combo:{combo_name}"
    if "combo_cooldown" not in state:
        state["combo_cooldown"] = {}
    state["combo_cooldown"][key] = {
        "time": datetime.now().timestamp(),
    }


# ═════════════════════════════════════════════════════════════
# 7. 辅助：市场关联映射
# ═════════════════════════════════════════════════════════════

MARKET_ENV_MAP = {
    "3690.HK": "HSTECH",
    "1810.HK": "HSTECH",
    "PDD.US":  "QQQ.US",
    "600941.SH": "510300.SH",
}

ENV_CODE_MAP = {
    "HSTECH": "3067.HK",
    "QQQ":    "QQQ.US",
    "510300": "510300.SH",
}


def get_env_code(stock_code: str) -> Optional[str]:
    """获取个股对应的市场环境指数代码。"""
    if stock_code in ENV_CODE_MAP:
        return ENV_CODE_MAP.get(stock_code, stock_code)
    env = MARKET_ENV_MAP.get(stock_code)
    if env:
        return ENV_CODE_MAP.get(env, env)
    return None


# ═════════════════════════════════════════════════════════════
# 8. 主分析入口 analyze_market
# ═════════════════════════════════════════════════════════════

def analyze_market(
    quotes: dict,
    stocks: list,
    state: dict = None,
    cooldown_min: int = 30,
    is_us_night: bool = False,
) -> dict:
    """
    龙虾 v2 市场分析主入口。
    纯分析，不推送、不发微信、不读新闻。

    返回
    ----
    {
        "individual_alerts": [...],
        "combo_alerts": [...],
        "env_summary": [...],
        "risk_ranking": [...],
    }
    """
    if state is None:
        state = {}

    individual_alerts = []
    env_summary = []
    env_codes = {s["code"] for s in stocks if s.get("is_env_etf")}

    now_ts = datetime.now().timestamp()
    STALE_SECONDS = 900  # 15 分钟视为过旧

    for stock in stocks:
        code = stock["code"]
        tick = quotes.get(code)
        if not tick:
            # 个股行情缺失：静默跳过，不影响其他标的
            continue

        chg = tick.get("change_ratio_acc", 0)
        price = tick.get("price", 0)
        tier_map = stock.get("alerts", {}).get("tier_map", {})
        if not tier_map:
            continue

        tier = get_tier(chg, tier_map)
        is_env = stock.get("is_env_etf", False)

        # 数据时间（兼容毫秒/秒级 timestamp）
        ts = _normalize_timestamp(tick.get("timestamp"))
        if ts:
            if ZoneInfo:
                dt = datetime.fromtimestamp(ts, tz=ZoneInfo("Asia/Shanghai"))
                data_time = dt.strftime("%Y-%m-%d %H:%M:%S Asia/Shanghai")
            else:
                dt = datetime.fromtimestamp(ts, tz=timezone(timedelta(hours=8)))
                data_time = dt.strftime("%Y-%m-%d %H:%M:%S Asia/Shanghai")
        else:
            data_time = ""

        # benchmark 行情获取与新鲜度判断
        env_raw = stock.get("market_env") or get_env_code(code)
        env_code = get_env_code(env_raw) if env_raw else None
        env_chg = 0
        env_name = ""
        env_stale = False
        env_tick = None
        if env_code:
            env_tick = quotes.get(env_code)
            if env_tick:
                env_chg = env_tick.get("change_ratio_acc", 0)
                env_name = env_tick.get("_name", env_code)
                env_ts = env_tick.get("timestamp")
                if env_ts and (now_ts - env_ts) > STALE_SECONDS:
                    env_stale = True
            else:
                # benchmark 行情缺失
                env_stale = True

        # 相对强弱判断
        strength = ""
        if not is_env:
            if env_stale or env_tick is None:
                strength = "暂无法判断"
            else:
                strength = relative_strength(chg, env_chg)

        should_push = True
        reason = ""
        if tier in ("S", "A"):
            should_push, reason = should_push_v2(tier, code, state, cooldown_min, is_us_night, ts, chg)

        alert = {
            "code": code,
            "name": stock.get("name", code),
            "tier": tier,
            "is_env_etf": is_env,
            "change_pct": chg,
            "price": price,
            "env_code": env_code,
            "env_name": env_name,
            "env_chg": env_chg,
            "env_stale": env_stale,
            "strength": strength,
            "position_logic": stock.get("position_logic", ""),
            "should_push": should_push,
            "push_reason": reason,
            "data_time": data_time,
        }
        individual_alerts.append(alert)
        if is_env and code in env_codes:
            env_summary.append(alert)

    combo_alerts = []
    today_str = datetime.now().strftime("%Y-%m-%d")
    combos = check_combo_alerts(quotes, today_str)
    for name, tier, desc, details in combos:
        combo_alerts.append({
            "name": name,
            "tier": tier,
            "desc": desc,
            "details": details,
        })

    holdings = [a for a in individual_alerts if not a["is_env_etf"]]
    tier_priority = {"S": 0, "A": 1, "B": 2, "C": 3}
    holdings.sort(key=lambda x: (
        tier_priority.get(x["tier"], 4),
        -abs(x["change_pct"]),
    ))
    risk_ranking = [
        {
            "code": h["code"],
            "name": h["name"],
            "tier": h["tier"],
            "change_pct": h["change_pct"],
            "strength": h["strength"],
            "env_chg": h["env_chg"],
        }
        for h in holdings
    ]

    return {
        "individual_alerts": individual_alerts,
        "combo_alerts": combo_alerts,
        "env_summary": env_summary,
        "risk_ranking": risk_ranking,
    }


# ═════════════════════════════════════════════════════════════
# 9. 本地测试样例
# ═════════════════════════════════════════════════════════════

if __name__ == "__main__":
    quotes = {
        "510300.SH": {"price": 4.80, "change_ratio_acc": -0.50, "_name": "沪深300ETF"},
        "QQQ.US":    {"price": 520.0, "change_ratio_acc": -0.80, "_name": "纳指100ETF"},
        "3067.HK":   {"price": 10.30, "change_ratio_acc": -1.50, "_name": "恒生科技ETF"},
        "3690.HK":   {"price": 78.50, "change_ratio_acc": -3.50, "_name": "美团"},
        "1810.HK":   {"price": 30.50, "change_ratio_acc": -2.80, "_name": "小米"},
        "600941.SH": {"price": 95.00, "change_ratio_acc": +0.60, "_name": "中国移动"},
        "PDD.US":    {"price": 155.0, "change_ratio_acc": -5.20, "_name": "拼多多"},
    }

    stocks = [
        {"code": "510300.SH", "name": "沪深300ETF",  "is_env_etf": True,  "market_env": None,
         "alerts": {"tier_map": {"A": 2.0, "S": 3.0}}, "position_logic": "", "related_holdings": ["600941.SH"]},
        {"code": "QQQ.US",    "name": "纳斯达克100ETF", "is_env_etf": True,  "market_env": None,
         "alerts": {"tier_map": {"A": 2.0, "S": 3.0}}, "position_logic": "", "related_holdings": ["PDD.US"]},
        {"code": "3067.HK",   "name": "恒生科技ETF",  "is_env_etf": True,  "market_env": None,
         "alerts": {"tier_map": {"A": 2.0, "S": 3.0}}, "position_logic": "", "related_holdings": ["3690.HK", "1810.HK"]},
        {"code": "3690.HK",   "name": "美团",         "is_env_etf": False, "market_env": "HSTECH",
         "alerts": {"tier_map": {"A": 3.0, "S": 5.0}}, "position_logic": "港股互联网消费、外卖、到店酒旅"},
        {"code": "1810.HK",   "name": "小米集团",     "is_env_etf": False, "market_env": "HSTECH",
         "alerts": {"tier_map": {"A": 3.0, "S": 5.0}}, "position_logic": "手机、IoT、汽车交付"},
        {"code": "600941.SH", "name": "中国移动",     "is_env_etf": False, "market_env": "510300",
         "alerts": {"tier_map": {"A": 2.5, "S": 4.0}}, "position_logic": "高股息、防御风格"},
        {"code": "PDD.US",    "name": "拼多多",       "is_env_etf": False, "market_env": "QQQ",
         "alerts": {"tier_map": {"A": 3.0, "S": 5.0}}, "position_logic": "中概电商、Temu"},
    ]

    result = analyze_market(quotes, stocks, state={}, cooldown_min=30, is_us_night=False)

    print("=" * 50)
    print("【持仓风险排序】")
    for i, r in enumerate(result["risk_ranking"], 1):
        print(f"{i}. {r['name']} {r['code']}: {r['change_pct']:+.2f}% "
              f"({r['tier']}级 | {r['strength']} | 环境{r['env_chg']:+.2f}%)")

    print()
    print("【组合风险】")
    if result["combo_alerts"]:
        for c in result["combo_alerts"]:
            print(f"  🔴 [{c['tier']}级] {c['name']}: {c['details']}")
    else:
        print("  无")

    print()
    print("【市场环境摘要】")
    for e in result["env_summary"]:
        print(f"  {e['name']} {e['code']}: {e['change_pct']:+.2f}%")

    print()
    print("【应推送的 S/A 级提醒】")
    for a in result["individual_alerts"]:
        if a["tier"] in ("S", "A") and a["should_push"]:
            print(f"  {a['tier']}级 | {a['name']} {a['code']}: {a['change_pct']:+.2f}% "
                  f"({a['strength']})")
        elif a["tier"] in ("S", "A") and not a["should_push"]:
            print(f"  {a['tier']}级 | {a['name']} {a['code']}: {a['change_pct']:+.2f}% "
                  f"[被频控过滤: {a['push_reason']}]")
