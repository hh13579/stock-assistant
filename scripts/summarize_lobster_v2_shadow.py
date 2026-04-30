#!/usr/bin/env python3
"""
灰度 shadow 日志总结脚本
读取 logs/lobster_v2_shadow.log，输出统计摘要。
"""

import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

LOG_PATH = Path(__file__).parent.parent / "logs" / "lobster_v2_shadow.log"


def summarize():
    if not LOG_PATH.exists():
        print("日志文件不存在:", LOG_PATH)
        return 1

    counts = defaultdict(int)
    repeat_detected = False
    last_pushed = {}  # symbol+v2_type -> _logged_at

    with open(LOG_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue

            source = d.get("source", "")
            actually_pushed = d.get("actually_pushed", False)
            old_logic = d.get("old_logic_would_trigger", False)
            symbol = d.get("symbol", "")
            v2_type = d.get("v2_type", "")
            tier = d.get("v2_tier", "")
            cooldown = d.get("cooldown_triggered", False)
            bench_missing = d.get("benchmark_missing", False)
            bench_stale = d.get("benchmark_stale", False)
            logged_at = d.get("_logged_at", "")

            # 分类统计
            if source == "monitor_v2":
                counts["v2_triggered"] += 1
                if actually_pushed:
                    counts["v2_pushed"] += 1
                if cooldown:
                    counts["v2_cooldowned"] += 1
                if bench_missing:
                    counts["bench_missing"] += 1
                if bench_stale:
                    counts["bench_stale"] += 1
                # v2推送但旧逻辑不会触发
                if actually_pushed and old_logic is False:
                    counts["v2_only"] += 1
                # 旧逻辑会触发但 v2 没推送
                if not actually_pushed and old_logic is True:
                    counts["old_only"] += 1

                # 重复推送检测：同一 symbol+v2_type 30 分钟内重复 actually_pushed=True
                if actually_pushed:
                    key = (symbol, v2_type)
                    if key in last_pushed:
                        last_dt = datetime.fromisoformat(last_pushed[key])
                        this_dt = datetime.fromisoformat(logged_at)
                        elapsed = (this_dt - last_dt).total_seconds() / 60
                        if elapsed < 30:
                            repeat_detected = True
                    last_pushed[key] = logged_at

            elif source == "monitor_v2_combo":
                counts["combo_triggered"] += 1
                if actually_pushed:
                    counts["combo_pushed"] += 1
                if cooldown:
                    counts["combo_cooldowned"] += 1

            elif source == "monitor_old":
                counts["old_triggered"] += 1
                if actually_pushed:
                    counts["old_pushed"] += 1

            elif source == "shadow_compare":
                counts["shadow_compare"] += 1
                not_reason = d.get("not_pushed_reason", "unknown")
                counts[f"shadow_compare_{not_reason}"] += 1

    print("=" * 50)
    print("【龙虾 v2 灰度总结】")
    print("=" * 50)
    print(f"v2 触发次数:          {counts['v2_triggered']}")
    print(f"  └─ 实际推送:        {counts['v2_pushed']}")
    print(f"  └─ 被频控拦截:      {counts['v2_cooldowned']}")
    print(f"  └─ benchmark缺失:   {counts['bench_missing']}")
    print(f"  └─ benchmark过旧:   {counts['bench_stale']}")
    print(f"  └─ v2推送但旧不触发: {counts['v2_only']}")
    print(f"  └─ 旧触发但v2未推:   {counts['old_only']}")
    print(f"旧逻辑触发次数:       {counts['old_triggered']}")
    print(f"  └─ 实际推送:        {counts['old_pushed']}")
    print(f"组合风险触发次数:     {counts['combo_triggered']}")
    print(f"  └─ 实际推送:        {counts['combo_pushed']}")
    print(f"  └─ 被频控拦截:      {counts['combo_cooldowned']}")
    print(f"shadow_compare记录:   {counts['shadow_compare']}")
    for k in sorted(counts):
        if k.startswith("shadow_compare_"):
            reason = k.replace("shadow_compare_", "")
            print(f"  └─ 原因={reason}:      {counts[k]}")
    print(f"30分钟内重复推送:     {'是（需排查）' if repeat_detected else '未发现'}")
    print("=" * 50)

    if repeat_detected:
        print("⚠️ 发现重复推送，需检查频控逻辑。")
    if counts["old_only"] > 0:
        print("⚠️ 旧逻辑触发但 v2 未推送，可能原因：频控拦截 / benchmark 问题 / 阈值差异。")
    if counts["bench_missing"] > 0:
        print("⚠️ benchmark 行情缺失较频繁，建议检查指数数据源。")
    if counts["v2_triggered"] == 0 and counts["old_triggered"] == 0:
        print("ℹ️ 当前日志中无触发记录，可能交易时段尚未产生异动。")
    return 0


if __name__ == "__main__":
    sys.exit(summarize())
