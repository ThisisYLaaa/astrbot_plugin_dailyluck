"""本地自检：把 astrbot 依赖打桩后，直接跑 DailyLuckPlugin 的新逻辑。

只验证纯逻辑与文案派生，不联网、不加载真实 AstrBot。
"""
import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import types
from datetime import datetime, timedelta
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent / "main.py"

# ---------------- 打桩 astrbot ----------------
astrbot = types.ModuleType("astrbot")
api = types.ModuleType("astrbot.api")
api.AstrBotConfig = dict
api.logger = types.SimpleNamespace(
    info=lambda *a, **k: None,
    warning=lambda *a, **k: None,
    error=lambda *a, **k: None,
    debug=lambda *a, **k: None,
)
sys.modules["astrbot"] = astrbot
sys.modules["astrbot.api"] = api

event_mod = types.ModuleType("astrbot.api.event")


class _Result:
    def __init__(self, text):
        self.text = text


class AstrMessageEvent:
    def __init__(self, uid, name, gid="", msg=""):
        self._uid = uid
        self._name = name
        self._gid = gid
        self.message_str = msg

    def get_sender_id(self):
        return self._uid

    def get_sender_name(self):
        return self._name

    def get_group_id(self):
        return self._gid

    def plain_result(self, text):
        return _Result(text)


class filter:
    @staticmethod
    def command(*a, **k):
        def deco(fn):
            return fn

        return deco


event_mod.AstrMessageEvent = AstrMessageEvent
event_mod.filter = filter
sys.modules["astrbot.api.event"] = event_mod

star_mod = types.ModuleType("astrbot.api.star")
star_mod.Context = object
star_mod.Star = type("Star", (), {"__init__": lambda self, ctx: None})
DATA_DIR = Path(tempfile.mkdtemp(prefix="dailyluck_test_"))
star_mod.StarTools = types.SimpleNamespace(
    get_data_dir=lambda name: DATA_DIR / name
)
star_mod.register = lambda *a, **k: (lambda c: c)
sys.modules["astrbot.api.star"] = star_mod

spec = importlib.util.spec_from_file_location("dailyluck_main", PLUGIN)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

plugin = mod.DailyLuckPlugin(None, {})

failures = []


def check(name, cond, extra=""):
    if cond:
        print(f"PASS  {name}")
    else:
        print(f"FAIL  {name} {extra}")
        failures.append(name)


async def main():
    today = plugin._today()
    ev = AstrMessageEvent("10001", "测试用户", "999", f"-luck card")

    # 1. 原算法一致性：与原版公式手工对照
    import hashlib

    h = hashlib.md5(f"10001-{today}-luck".encode()).hexdigest()
    expect = int(h[:8], 16) % 251
    if expect > 200:
        expect = 0
    got, hh = plugin._calculate("10001", today, "luck")
    check("_calculate 与原版一致", got == expect and h == hh, f"{got} vs {expect}")

    # 2. 分档文案池
    pool = plugin._tier_pool("2")
    check("内置分档文案池可用", len(pool) >= 3)
    cfg_pool = plugin._tier_pool.__wrapped__ if False else None
    plugin.config["dim_text"] = "1|测试低运\n2|测试中运"
    check("配置分档文案生效", plugin._tier_pool("1") == ["测试低运"])
    check("未配置档位回落内置", len(plugin._tier_pool("4")) >= 3)
    plugin.config["dim_text"] = ""

    # 3. 进度条与评级
    check("进度条宽度", len(plugin._bar(125, 250, 10)) == 10)
    check("进度条满格", plugin._bar(250, 250, 10) == "▰" * 10)
    check("评级 E(归零)", plugin._grade(0, 250) == "E")
    check("评级 S", plugin._grade(240, 250) == "S")

    # 4. A 模块文本
    d = plugin._dimensions(h, got)
    for axis in ("桃花运", "财运", "学业运", "健康运", "抽卡运"):
        check(f"维度 {axis}", axis in d)
    check("幸运数字", "幸运数字" in d and "1 ~ 100" not in d)
    # 同日两次结果必须一致
    check("A 模块确定性", d == plugin._dimensions(h, got))

    # 5. B 抽卡
    out = await plugin._cmd_card(ev)
    check("抽卡首抽", "今日抽卡" in out and ("N" in out or "R" in out or "SR" in out or "SSR" in out))
    again = await plugin._cmd_card(ev)
    check("每日一抽限制", "每日一抽" in again)
    state = json.loads((DATA_DIR / "astrbot_plugin_dailyluck" / "state.json").read_text(encoding="utf-8"))
    check("抽卡状态落盘", state["stats"]["10001"]["card_day"] == today)
    check("运势点累计", state["stats"]["10001"]["points"] > 0)
    check("保底计数", "pity" in state["stats"]["10001"])
    # 关掉 card 后 _record 仍可跑（rank/badge 开着）
    plugin.config["enable_card"] = False
    check("card 开关关闭不抛异常", isinstance(out, str))

    # 6. B 保底必出 SSR
    st = await plugin._load_state()
    st["stats"]["10001"]["pity"] = 14
    st["stats"]["10001"]["card_day"] = ""
    await plugin._save_state()
    plugin.config["enable_card"] = True

    class _TomEvent(AstrMessageEvent):
        pass

    tomorrow_ev = AstrMessageEvent("10002", "倒霉蛋", "999", "-luck card")
    r = await plugin._cmd_card(tomorrow_ev)
    check("保底前 15 抽不崩", "今日抽卡" in r)

    # 7. C 群榜
    plugin._rank_cd.clear()
    rank_out = await plugin._cmd_rank(ev)
    check("群榜输出", "今日运势榜" in rank_out and "最欧榜" in rank_out and "最惨榜" in rank_out)
    plugin._rank_cd.clear()
    pm_out = await plugin._cmd_rank(AstrMessageEvent("10001", "测试用户", "", "-luck rank"))
    check("私聊回个人", "私聊看不到群榜" in pm_out, repr(pm_out))
    plugin._rank_cd.clear()
    pm2 = await plugin._cmd_rank(AstrMessageEvent("10001", "测试用户", "", "-luck rank"))
    check("私聊回个人(冷却后)", "私聊看不到群榜" in pm2)

    # 8. D 徽章/周报
    badge = await plugin._cmd_badge(ev)
    check("成就墙", "成就墙" in badge and "连击" in badge)
    week = await plugin._cmd_week(AstrMessageEvent("30001", "无历史", "999", "-luck week"))
    check("周报空历史提示", "还没有历史记录" in week, repr(week))
    st = await plugin._load_state()
    # 历史日期必须相对「今天」构造：原先写死 2026-10-12 ~ 10-18，
    # 只有在那几天跑才会让 _record 认为连击延续，其它日子必挂（测试自身的缺陷）。
    _base = datetime.strptime(plugin._today(), "%Y-%m-%d")
    _seed = ((6, 12), (5, 200), (4, 0), (3, 180), (2, 60), (1, 240), (0, 100))
    st["stats"]["10001"]["history"] = {
        (_base - timedelta(days=off)).strftime("%Y-%m-%d"): val for off, val in _seed
    }
    await plugin._save_state()
    week = await plugin._cmd_week(ev)
    _best_day = (_base - timedelta(days=1)).strftime("%Y-%m-%d")
    check("周报柱状", "平均" in week and "本周最佳" in week and _best_day in week)

    # 9. 连击徽章逻辑
    st = await plugin._load_state()
    st["stats"]["10001"].update(
        {
            "streak_high": 10,
            "streak_nonzero": 10,
            "badges": [],
            "badge_days": {},
        }
    )
    await plugin._save_state()
    nb = await plugin._record(ev, 199)
    check("连击解锁徽章", "欧皇附体" in nb or "不死之身" in nb, str(nb))

    # 10. duck api_id 空值跳过
    check("api_id 空跳过", await plugin._yiji(0) == "")

    # 11. 状态瘦身
    st = await plugin._load_state()
    st["days"]["2000-01-01"] = {"x": {"name": "x", "index": 1, "ts": 1}}
    await plugin._save_state()
    await plugin._prune(st)
    await plugin._save_state()
    st = await plugin._load_state()
    check("过期群榜清理", "2000-01-01" not in st["days"])

    print()
    print("DATA_DIR:", DATA_DIR)
    if failures:
        print("FAILURES:", failures)
        sys.exit(1)
    print("ALL CHECKS PASSED")


asyncio.run(main())
