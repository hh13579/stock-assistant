#!/usr/bin/env python3
"""
配置校验脚本：验证 watchlist.json 的完整性和一致性。
"""
import json
import sys
from pathlib import Path

WATCHLIST_PATH = Path(__file__).parent.parent / "watchlist.json"


def validate() -> list[str]:
    errors = []
    if not WATCHLIST_PATH.exists():
        return [f"文件不存在: {WATCHLIST_PATH}"]

    try:
        with open(WATCHLIST_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        return [f"JSON 解析失败: {e}"]

    # 1. 顶层必须是列表
    if not isinstance(data, list):
        errors.append("根节点必须是列表（持仓数组）")
        return errors

    # 2. 每个条目必须有 code 和 name
    all_codes = set()
    holdings = []
    env_codes = set()
    for i, stock in enumerate(data):
        code = stock.get("code")
        name = stock.get("name")
        if not code:
            errors.append(f"[{i}] 缺少 code")
            continue
        if not name:
            errors.append(f"[{i}] {code} 缺少 name")
        all_codes.add(code)
        if stock.get("is_holding") or (not stock.get("is_env_etf") and not stock.get("_example")):
            holdings.append(stock)
        if stock.get("is_env_etf"):
            env_codes.add(code)

    # 3. 每只持仓必须有 tier_map
    for stock in holdings:
        code = stock["code"]
        tier_map = stock.get("alerts", {}).get("tier_map", {})
        if not tier_map:
            errors.append(f"{code} 缺少 alerts.tier_map")
            continue
        a = tier_map.get("A")
        s = tier_map.get("S")
        if a is None:
            errors.append(f"{code} tier_map 缺少 A 阈值")
        if s is None:
            errors.append(f"{code} tier_map 缺少 S 阈值")
        if a is not None and s is not None and s <= a:
            errors.append(f"{code} S 阈值({s}) 必须大于 A 阈值({a})")

    # 4. 每只持仓必须有 market_env
    for stock in holdings:
        code = stock["code"]
        env = stock.get("market_env")
        if not env:
            errors.append(f"{code} 缺少 market_env")

    # 5. benchmark（market_env 映射后的代码）必须存在于监控清单
    from lobster_v2 import get_env_code
    for stock in holdings:
        code = stock["code"]
        env = stock.get("market_env")
        if env:
            env_code = get_env_code(env)
            if env_code and env_code not in all_codes:
                errors.append(f"{code} 的 benchmark {env_code} 不在 watchlist 中")

    # 6. combo_rules 引用的代码必须存在于监控清单
    from lobster_v2 import COMBO_RULES
    for rule in COMBO_RULES:
        for c in rule.get("codes", []):
            if c not in all_codes:
                errors.append(f"组合规则 '{rule['name']}' 引用未监控代码: {c}")
        for cond in rule.get("conditions", []):
            c = cond.get("code")
            if c and c not in all_codes:
                errors.append(f"组合规则 '{rule['name']}' 引用未监控代码: {c}")
        extra = rule.get("extra_check", {})
        for c in extra.get("codes", []):
            if c not in all_codes:
                errors.append(f"组合规则 '{rule['name']}' 引用未监控代码: {c}")

    # 7. 环境 ETF 必须存在于清单
    for ec in env_codes:
        if ec not in all_codes:
            errors.append(f"环境 ETF {ec} 不存在于 watchlist")

    return errors


if __name__ == "__main__":
    errs = validate()
    if errs:
        print("FAIL")
        for e in errs:
            print(f"  - {e}")
        sys.exit(1)
    else:
        print("PASS")
        sys.exit(0)
