#!/usr/bin/env python3
"""
龙虾 v2 验收测试脚本
覆盖 8 个场景，验证 lobster_v2.py 的正确性。
不修改 monitor.py，只测试 lobster_v2.py + watchlist.json 配置。
"""

import sys
from datetime import datetime
sys.path.insert(0, "/root/.openclaw/skills/stock-assistant/scripts")

from lobster_v2 import (
    analyze_market,
    get_tier,
    relative_strength,
    check_combo_alerts,
    format_v2_alert,
    format_combo_alert,
    should_push_v2,
    record_push_v2,
)

# 测试用 stocks 配置（从 watchlist.json 提取核心字段）
STOCKS = [
    {"code": "510300.SH", "name": "沪深300ETF",      "is_env_etf": True,  "market_env": None,
     "alerts": {"tier_map": {"A": 2.0, "S": 3.0}}, "position_logic": "", "related_holdings": ["600941.SH"]},
    {"code": "QQQ.US",    "name": "纳斯达克100ETF", "is_env_etf": True,  "market_env": None,
     "alerts": {"tier_map": {"A": 2.0, "S": 3.0}}, "position_logic": "", "related_holdings": ["PDD.US"]},
    {"code": "3067.HK",   "name": "恒生科技ETF",    "is_env_etf": True,  "market_env": None,
     "alerts": {"tier_map": {"A": 2.0, "S": 3.0}}, "position_logic": "", "related_holdings": ["3690.HK", "1810.HK"]},
    {"code": "3690.HK",   "name": "美团",            "is_env_etf": False, "market_env": "HSTECH",
     "alerts": {"tier_map": {"A": 3.0, "S": 5.0}}, "position_logic": "港股互联网消费、外卖、到店酒旅"},
    {"code": "1810.HK",   "name": "小米集团",        "is_env_etf": False, "market_env": "HSTECH",
     "alerts": {"tier_map": {"A": 3.0, "S": 5.0}}, "position_logic": "手机、IoT、汽车交付"},
    {"code": "600941.SH", "name": "中国移动",        "is_env_etf": False, "market_env": "510300",
     "alerts": {"tier_map": {"A": 2.5, "S": 4.0}}, "position_logic": "高股息、防御风格"},
    {"code": "PDD.US",    "name": "拼多多",          "is_env_etf": False, "market_env": "QQQ",
     "alerts": {"tier_map": {"A": 3.0, "S": 5.0}}, "position_logic": "中概电商、Temu"},
]


def find_alert(result, code):
    """从 individual_alerts 中查找指定 code 的 alert"""
    for a in result["individual_alerts"]:
        if a["code"] == code:
            return a
    return None


def run_tests():
    passed = 0
    failed = 0

    def check(name, cond, detail=""):
        nonlocal passed, failed
        if cond:
            print(f"  [PASS] {name}")
            passed += 1
        else:
            print(f"  [FAIL] {name}  {detail}")
            failed += 1

    # ========================
    print("\n=== 场景1：QQQ.US 跌 -3.2% ===")
    quotes = {
        "QQQ.US": {"price": 510.0, "change_ratio_acc": -3.2, "_name": "纳斯达克100ETF"},
    }
    result = analyze_market(quotes, STOCKS, state={})
    qqq = find_alert(result, "QQQ.US")
    check("QQQ 存在", qqq is not None)
    if qqq:
        check("QQQ tier=S", qqq["tier"] == "S", f"实际={qqq['tier']}")
        check("QQQ is_env_etf", qqq["is_env_etf"] is True)
        txt1 = format_v2_alert(
            tier=qqq["tier"], stock_name=qqq["name"], code=qqq["code"],
            change_pct=qqq["change_pct"], price=qqq["price"],
            index_name=qqq["env_name"] or "", index_chg=qqq["env_chg"],
            strength_type=qqq["strength"], position_logic=qqq["position_logic"],
            is_env_etf=qqq["is_env_etf"], related_holdings=qqq.get("related_holdings"),
        )
        check("QQQ 文案含市场环境", "市场环境" in txt1, f"文案={txt1[:80]}")
    
    # ========================
    print("\n=== 场景2：PDD.US 跌 -5.2%，QQQ.US 跌 -1.0% ===")
    quotes = {
        "QQQ.US": {"price": 510.0, "change_ratio_acc": -1.0, "_name": "纳斯达克100ETF"},
        "PDD.US": {"price": 150.0, "change_ratio_acc": -5.2, "_name": "拼多多"},
    }
    result = analyze_market(quotes, STOCKS, state={})
    pdd = find_alert(result, "PDD.US")
    check("PDD 存在", pdd is not None)
    if pdd:
        check("PDD tier=S", pdd["tier"] == "S", f"实际={pdd['tier']}")
        check("PDD 类型=个股独立走弱", pdd["strength"] == "个股独立走弱", f"实际={pdd['strength']}")
        # 文案中必须说明 PDD 明显弱于 QQQ
        txt = format_v2_alert(
            tier=pdd["tier"], stock_name=pdd["name"], code=pdd["code"],
            change_pct=pdd["change_pct"], price=pdd["price"],
            index_name="纳斯达克100ETF", index_chg=-1.0,
            strength_type=pdd["strength"], position_logic=pdd["position_logic"],
        )
        check("文案含弱于", "弱于" in txt or "独立走弱" in txt, f"文案未找到弱于/独立走弱")

    # ========================
    print("\n=== 场景3：PDD.US 跌 -3.5%，QQQ.US 跌 -3.1% ===")
    quotes = {
        "QQQ.US": {"price": 510.0, "change_ratio_acc": -3.1, "_name": "纳斯达克100ETF"},
        "PDD.US": {"price": 150.0, "change_ratio_acc": -3.5, "_name": "拼多多"},
    }
    result = analyze_market(quotes, STOCKS, state={})
    pdd = find_alert(result, "PDD.US")
    check("PDD 存在", pdd is not None)
    if pdd:
        check("PDD 类型=市场跟随型", pdd["strength"] == "市场跟随型", f"实际={pdd['strength']}")
        check("PDD 不是个股独立走弱", pdd["strength"] != "个股独立走弱")

    # ========================
    print("\n=== 场景4：中国移动 -4.1%，510300 -0.5% ===")
    quotes = {
        "510300.SH": {"price": 4.80, "change_ratio_acc": -0.5, "_name": "沪深300ETF"},
        "600941.SH": {"price": 95.0,  "change_ratio_acc": -4.1, "_name": "中国移动"},
    }
    result = analyze_market(quotes, STOCKS, state={})
    cm = find_alert(result, "600941.SH")
    check("中国移动 存在", cm is not None)
    if cm:
        check("中国移动 tier=S", cm["tier"] == "S", f"实际={cm['tier']}")
        check("中国移动 类型=个股独立走弱", cm["strength"] == "个股独立走弱", f"实际={cm['strength']}")

    # ========================
    print("\n=== 场景5：510300.SH 跌 -3.2% ===")
    quotes = {
        "510300.SH": {"price": 4.80, "change_ratio_acc": -3.2, "_name": "沪深300ETF"},
    }
    result = analyze_market(quotes, STOCKS, state={})
    etf = find_alert(result, "510300.SH")
    check("510300 存在", etf is not None)
    if etf:
        check("510300 tier=S", etf["tier"] == "S", f"实际={etf['tier']}")
        check("510300 is_env_etf", etf["is_env_etf"] is True)

    # ========================
    print("\n=== 场景6：美团、PDD、小米至少两只跌超 -3% ===")
    quotes = {
        "3690.HK": {"price": 78.0, "change_ratio_acc": -3.5, "_name": "美团"},
        "1810.HK": {"price": 30.0, "change_ratio_acc": -3.2, "_name": "小米"},
        "PDD.US":  {"price": 150.0, "change_ratio_acc": +0.5, "_name": "拼多多"},
    }
    result = analyze_market(quotes, STOCKS, state={})
    combo_names = [c["name"] for c in result["combo_alerts"]]
    check("触发组合风险", "中概/港股科技组合风险" in combo_names, f"实际={combo_names}")

    # ========================
    print("\n=== 场景7：QQQ.US -3.2%，PDD.US -5.1% ===")
    quotes = {
        "QQQ.US": {"price": 510.0, "change_ratio_acc": -3.2, "_name": "纳斯达克100ETF"},
        "PDD.US": {"price": 150.0, "change_ratio_acc": -5.1, "_name": "拼多多"},
    }
    result = analyze_market(quotes, STOCKS, state={})
    combo_names = [c["name"] for c in result["combo_alerts"]]
    check("触发美股科技风险传导", "美股科技风险传导" in combo_names, f"实际={combo_names}")

    # ========================
    print("\n=== 场景8：频控测试 ===")
    quotes = {
        "3690.HK": {"price": 78.0, "change_ratio_acc": -3.5, "_name": "美团"},
        "3067.HK": {"price": 10.3, "change_ratio_acc": -1.5, "_name": "恒生科技ETF"},
    }
    state = {}
    result1 = analyze_market(quotes, STOCKS, state=state, cooldown_min=30)
    mt1 = find_alert(result1, "3690.HK")
    check("首次触发 should_push=True", mt1 is not None and mt1["should_push"] is True,
          f"实际 should_push={mt1['should_push'] if mt1 else 'N/A'}")
    if mt1 and mt1["should_push"]:
        record_push_v2("3690.HK", mt1["tier"], state)

    # 同一行情再次调用（模拟30分钟内重复）
    result2 = analyze_market(quotes, STOCKS, state=state, cooldown_min=30)
    mt2 = find_alert(result2, "3690.HK")
    check("30分钟内重复 should_push=False", mt2 is not None and mt2["should_push"] is False,
          f"实际 should_push={mt2['should_push'] if mt2 else 'N/A'}, reason={mt2['push_reason'] if mt2 else ''}")

    # A级升级为S级，允许重复
    quotes_s = {
        "3690.HK": {"price": 75.0, "change_ratio_acc": -5.5, "_name": "美团"},
        "3067.HK": {"price": 10.3, "change_ratio_acc": -1.5, "_name": "恒生科技ETF"},
    }
    result3 = analyze_market(quotes_s, STOCKS, state=state, cooldown_min=30)
    mt3 = find_alert(result3, "3690.HK")
    check("A升级S should_push=True", mt3 is not None and mt3["should_push"] is True,
          f"实际 should_push={mt3['should_push'] if mt3 else 'N/A'}, reason={mt3['push_reason'] if mt3 else ''}")

    # ========================
    print("\n=== 场景9：benchmark 缺失 ===")
    quotes = {
        "3690.HK": {"price": 78.0, "change_ratio_acc": -3.5, "_name": "美团"},
        # 3067.HK 缺失
    }
    result = analyze_market(quotes, STOCKS, state={})
    mt = find_alert(result, "3690.HK")
    check("美团存在", mt is not None)
    if mt:
        check("strength=暂无法判断", mt["strength"] == "暂无法判断", f"实际={mt['strength']}")
        check("env_stale=True", mt["env_stale"] is True, f"实际={mt['env_stale']}")

    # ========================
    print("\n=== 场景10：benchmark timestamp 过旧 ===")
    old_ts = datetime.now().timestamp() - 1200  # 20 分钟前
    quotes = {
        "3690.HK": {"price": 78.0, "change_ratio_acc": -3.5, "_name": "美团", "timestamp": datetime.now().timestamp()},
        "3067.HK": {"price": 10.3, "change_ratio_acc": -1.5, "_name": "恒生科技ETF", "timestamp": old_ts},
    }
    result = analyze_market(quotes, STOCKS, state={})
    mt = find_alert(result, "3690.HK")
    check("美团存在", mt is not None)
    if mt:
        check("strength=暂无法判断", mt["strength"] == "暂无法判断", f"实际={mt['strength']}")
        check("env_stale=True", mt["env_stale"] is True, f"实际={mt['env_stale']}")
        txt = format_v2_alert(
            tier=mt["tier"], stock_name=mt["name"], code=mt["code"],
            change_pct=mt["change_pct"], price=mt["price"],
            index_name=mt["env_name"], index_chg=mt["env_chg"],
            strength_type=mt["strength"], position_logic=mt["position_logic"],
            env_stale=mt["env_stale"],
        )
        check("文案含基准行情过旧", "基准行情过旧" in txt, "文案未找到基准行情过旧")

    # ========================
    print("\n=== 场景11：个股 quote 缺失 ===")
    quotes = {
        "3067.HK": {"price": 10.3, "change_ratio_acc": -1.5, "_name": "恒生科技ETF"},
        # 3690.HK 缺失
    }
    result = analyze_market(quotes, STOCKS, state={})
    mt = find_alert(result, "3690.HK")
    check("美团不存在（被跳过）", mt is None, f"实际={mt}")
    # 其他标的正常
    hk = find_alert(result, "3067.HK")
    check("恒科ETF正常存在", hk is not None)

    # ========================
    print("\n=== 场景12：重启后频控仍生效 ===")
    quotes = {
        "3690.HK": {"price": 78.0, "change_ratio_acc": -3.5, "_name": "美团"},
        "3067.HK": {"price": 10.3, "change_ratio_acc": -1.5, "_name": "恒生科技ETF"},
    }
    # 模拟一个 10 分钟前的已持久化频控状态
    now_ts = datetime.now().timestamp()
    state_persisted = {
        "v2_cooldown": {
            "single:3690.HK:down": {
                "time": now_ts - 600,  # 10 分钟前
                "tier": "A",
            }
        }
    }
    result = analyze_market(quotes, STOCKS, state=state_persisted, cooldown_min=30)
    mt = find_alert(result, "3690.HK")
    check("重启后10分钟 should_push=False", mt is not None and mt["should_push"] is False,
          f"实际 should_push={mt['should_push'] if mt else 'N/A'}, reason={mt['push_reason'] if mt else ''}")

    # ========================
    print("\n=== 场景13：A升级S 重启后仍允许 ===")
    quotes_s = {
        "3690.HK": {"price": 75.0, "change_ratio_acc": -5.5, "_name": "美团"},
        "3067.HK": {"price": 10.3, "change_ratio_acc": -1.5, "_name": "恒生科技ETF"},
    }
    result = analyze_market(quotes_s, STOCKS, state=state_persisted, cooldown_min=30)
    mt = find_alert(result, "3690.HK")
    check("A升级S 重启后 should_push=True", mt is not None and mt["should_push"] is True,
          f"实际 should_push={mt['should_push'] if mt else 'N/A'}, reason={mt['push_reason'] if mt else ''}")

    # ========================
    print("\n=== 场景14：同一 quote_ts 不重复推送 ===")
    state_qts = {
        "v2_cooldown": {
            "single:3690.HK:down": {
                "time": now_ts - 600,
                "tier": "A",
                "quote_ts": 1777281000.0,
                "fingerprint": {
                    "cooldown_key": "single:3690.HK:down",
                    "quote_ts": 1777281000.0,
                    "tier": "A",
                    "direction": "down",
                    "change_pct": -3.5,
                },
            }
        }
    }
    quotes_qts = {
        "3690.HK": {"price": 78.0, "change_ratio_acc": -3.5, "_name": "美团", "timestamp": 1777281000.0},
        "3067.HK": {"price": 10.3, "change_ratio_acc": -1.5, "_name": "恒生科技ETF"},
    }
    result = analyze_market(quotes_qts, STOCKS, state=state_qts, cooldown_min=30)
    mt = find_alert(result, "3690.HK")
    check("同一quote_ts应被拦截", mt is not None and mt["should_push"] is False,
          f"实际 should_push={mt['should_push'] if mt else 'N/A'}, reason={mt['push_reason'] if mt else ''}")

    # ========================
    print("\n=== 场景15：组合风险独立频控key ===")
    from lobster_v2 import should_push_combo, record_push_combo
    combo_state = {}
    c1, r1 = should_push_combo("china_tech_risk", combo_state, 30)
    check("组合首次触发", c1 is True, f"实际={c1}, reason={r1}")
    if c1:
        record_push_combo("china_tech_risk", combo_state)
    c2, r2 = should_push_combo("china_tech_risk", combo_state, 30)
    check("组合重复被拦截", c2 is False, f"实际={c2}, reason={r2}")

    # ========================
    print("\n=== 场景16：单股和组合风险互不影响频控 ===")
    mixed_state = {
        "v2_cooldown": {
            "single:3690.HK:down": {
                "time": now_ts - 600,
                "tier": "A",
            }
        },
        "combo_cooldown": {
            "combo:china_tech_risk": {
                "time": now_ts - 600,
            }
        }
    }
    # 单股被拦截
    s_push, s_reason = should_push_v2("A", "3690.HK", mixed_state, 30, False, None, -3.5)
    check("单股被拦截", s_push is False, f"实际={s_push}, reason={s_reason}")
    # 组合也被拦截
    c_push, c_reason = should_push_combo("china_tech_risk", mixed_state, 30)
    check("组合被拦截", c_push is False, f"实际={c_push}, reason={c_reason}")
    # 另一个组合不受单股影响，首次触发
    c3, r3 = should_push_combo("us_tech_contagion", mixed_state, 30)
    check("另一组合首次触发", c3 is True, f"实际={c3}, reason={r3}")

    # ========================
    print("\n=== 场景17：文案不含CST，含北京时间 ===")
    quotes_cn = {
        "600941.SH": {"price": 95.0, "change_ratio_acc": -4.1, "_name": "中国移动", "timestamp": datetime.now().timestamp()},
        "510300.SH": {"price": 4.80, "change_ratio_acc": -0.5, "_name": "沪深300ETF"},
    }
    result = analyze_market(quotes_cn, STOCKS, state={})
    cm = find_alert(result, "600941.SH")
    if cm:
        txt = format_v2_alert(
            tier=cm["tier"], stock_name=cm["name"], code=cm["code"],
            change_pct=cm["change_pct"], price=cm["price"],
            index_name=cm["env_name"], index_chg=cm["env_chg"],
            strength_type=cm["strength"], position_logic=cm["position_logic"],
            data_time=cm.get("data_time", ""),
        )
        check("文案不含CST", "CST" not in txt, f"文案含CST: {txt[:200]}")
        check("文案含北京时间或Asia/Shanghai", "北京时间" in txt or "Asia/Shanghai" in txt,
              f"文案未找到北京时间: {txt[:200]}")

    # ========================
    print("\n=== 场景18：benchmark缺失时绝对提醒不被阻断 ===")
    quotes_miss = {
        "3690.HK": {"price": 78.0, "change_ratio_acc": -5.5, "_name": "美团"},
        # 3067.HK 缺失
    }
    result = analyze_market(quotes_miss, STOCKS, state={})
    mt = find_alert(result, "3690.HK")
    check("benchmark缺失时tier仍为S", mt is not None and mt["tier"] == "S",
          f"实际={mt['tier'] if mt else 'N/A'}")
    if mt:
        check("strength降级为暂无法判断", mt["strength"] == "暂无法判断", f"实际={mt['strength']}")
        check("should_push=True", mt["should_push"] is True, f"实际={mt['should_push']}")

    # ========================
    print("\n=== 场景19：benchmark过旧时绝对提醒不被阻断 ===")
    old_ts2 = datetime.now().timestamp() - 1200
    quotes_stale = {
        "3690.HK": {"price": 78.0, "change_ratio_acc": -5.5, "_name": "美团", "timestamp": datetime.now().timestamp()},
        "3067.HK": {"price": 10.3, "change_ratio_acc": -1.5, "_name": "恒生科技ETF", "timestamp": old_ts2},
    }
    result = analyze_market(quotes_stale, STOCKS, state={})
    mt = find_alert(result, "3690.HK")
    check("benchmark过旧时tier仍为S", mt is not None and mt["tier"] == "S",
          f"实际={mt['tier'] if mt else 'N/A'}")
    if mt:
        check("strength降级为暂无法判断", mt["strength"] == "暂无法判断", f"实际={mt['strength']}")
        check("should_push=True", mt["should_push"] is True, f"实际={mt['should_push']}")

    # ========================
    print("\n=== 场景20：v2 独立于旧逻辑触发（1810.HK -3.22%，change_abs=[3,5]单向）===")
    # 模拟旧逻辑 change_abs=[3,5] 单向，下跌时 triggered 为空
    # 但 v2 的 tier_map 是双向的，应独立触发 A 级
    quotes_mi = {
        "1810.HK": {"price": 30.12, "change_ratio_acc": -3.22, "_name": "小米集团"},
        "3067.HK": {"price": 10.3, "change_ratio_acc": -1.0, "_name": "恒生科技ETF"},
    }
    result = analyze_market(quotes_mi, STOCKS, state={})
    mi = find_alert(result, "1810.HK")
    check("小米存在", mi is not None)
    if mi:
        check("小米 tier=A", mi["tier"] == "A", f"实际={mi['tier']}")
        check("小米 should_push=True", mi["should_push"] is True, f"实际={mi['should_push']}")
        check("小米 strength=个股独立走弱", mi["strength"] == "个股独立走弱", f"实际={mi['strength']}")
    # shadow_log 验证：old_logic_would_trigger 应为 False（因为 change_abs 单向，旧逻辑不会触发）
    # 注：此测试在纯 lobster_v2 层面验证，monitor.py 层面的 shadow_log 需在集成测试中验证

    # ========================
    print("\n=== 场景21：PDD.US -5.2%，QQQ.US -1.0%，S级个股独立走弱 ===")
    quotes_pdd = {
        "QQQ.US": {"price": 510.0, "change_ratio_acc": -1.0, "_name": "纳斯达克100ETF"},
        "PDD.US": {"price": 150.0, "change_ratio_acc": -5.2, "_name": "拼多多"},
    }
    result = analyze_market(quotes_pdd, STOCKS, state={})
    pdd = find_alert(result, "PDD.US")
    check("PDD 存在", pdd is not None)
    if pdd:
        check("PDD tier=S", pdd["tier"] == "S", f"实际={pdd['tier']}")
        check("PDD should_push=True", pdd["should_push"] is True, f"实际={pdd['should_push']}")
        check("PDD strength=个股独立走弱", pdd["strength"] == "个股独立走弱", f"实际={pdd['strength']}")

    # ========================
    print("\n" + "=" * 50)
    print(f"总计: {passed} PASS, {failed} FAIL")
    if failed == 0:
        print("全部通过。lobster_v2.py 可以接入 monitor.py 生产环境。")
        return 0
    else:
        print("有失败项，需修复 lobster_v2.py。")
        return 1


if __name__ == "__main__":
    sys.exit(run_tests())
