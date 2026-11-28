"""每日运势插件（趣味化增强版）

本插件从 astrbot_plugin_personal_toolbox 中剥离而来，剥离时保持原有算法逐字不变。

原有指令与行为完全保留：
- `-luck` / `luck` / `今日运势` / `运势`（指数 / `max` / `detail`）
- `-fuck` / `fuck` / `南梁指数`
- `-duck` / `duck` / `万年历`

趣味化增强（A/B/C/D，全部由同一个 md5 派生，同日同人结果固定）：
- A 指数多维解读：运势雷达 + 分档签语 + 进度条 + 幸运物 + 小宜忌
- B 今日抽卡：`-luck card`（N/R/SR/SSR 卡池 + 保底 + 运势点）
- C 群内榜单：`-luck rank`（当日最欧榜 / 最惨榜 / 个人排名）
- D 成就与周报：`-luck badge`（徽章 + 连击）/ `-luck week`（七日走势）

约定：
- 不新增指令组（会与已注册的 `-luck` 前缀抢占），新玩法统一在 `-luck` 内部分发。
- 不改 `_calculate` 的 md5 输入 / 取模 / 归零逻辑，老用户同一天结果与原版一致。
- 所有随机文案均由同一个 h 派生，同日重复查询结果不漂移。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiohttp

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools

PLUGIN_NAME = "astrbot_plugin_dailyluck"

DUCK_API = "https://cn.apihz.cn/api/time/getzdday.php"

# ---------------------------------------------------------------- 本地词库
# A 模块：运势雷达（维度名, 在 md5 十六进制串中的切片起点）
_AXES = (
    ("桃花运", 8),
    ("财运", 12),
    ("学业运", 16),
    ("健康运", 20),
    ("抽卡运", 24),
)

# A 模块：运势签语分档（按主指数分档，0 / 1-50 / 51-100 / 101-150 / >150）
_TIER_TEXTS = {
    "0": [
        "运势归零，建议原地躺平，连呼吸都算剧烈运动。",
        "今天的运气余额不足，请充值（本站暂不支持充值）。",
        "系统提示：您今日的好运正在重启，请稍候再试。",
        "运势跌破发行价，抄底有风险，躺平需谨慎。",
    ],
    "1": [
        "低开低走，宜摸鱼，忌开会。",
        "有点坎坷，但至少你还没充钱。",
        "运势薄如纸，但纸还能折成飞机。",
        "今天主打一个：活着就好。",
    ],
    "2": [
        "中规中矩的一天，适合当背景板。",
        "运气一般，但表情包储备充足。",
        "今天的你：不好不坏，不上不下，不增不减。",
        "平平无奇，但胜在安全。",
    ],
    "3": [
        "小有起色，宜立 flag，宜抢红包。",
        "运气在线，抽卡记得单抽。",
        "今天运气偏暖，适合主动和人搭话。",
        "有点东西，但不多。",
    ],
    "4": [
        "欧气爆棚，走路都能捡到钱（并不能）。",
        "今天你就是天选之子，可以买彩票但别上头。",
        "好运已到账，请签收。",
        "今日运势 SS 级，群友已经开始羡慕。",
    ],
}

_LUCKY_COLORS = (
    "午夜色",
    "柠檬黄",
    "薄荷绿",
    "樱花粉",
    "落日橘",
    "雾霾蓝",
    "奶白色",
    "车厘子红",
)

_LUCKY_DIRECTIONS = (
    "正东",
    "东南",
    "正南",
    "西南",
    "正西",
    "西北",
    "正北",
    "东北",
)

_KEYWORDS = (
    "躺平",
    "捡漏",
    "嘴硬",
    "手滑",
    "玄学",
    "白嫖",
    "卡点",
    "反向操作",
    "先睡一觉",
    "突然想通",
)

_SMALL_YI = (
    "摸鱼",
    "早睡",
    "炫饭",
    "删相册",
    "换头像",
    "和猫对眼",
    "少说话",
    "多喝水",
)

_SMALL_JI = (
    "开会",
    "深夜下单",
    "立 flag",
    "回看聊天记录",
    "和人辩论",
    "凌晨立志",
    "连抽",
)

# B 模块：抽卡卡池（稀有度权重，千分比）
_CARD_WEIGHTS = (
    ("N", 600),
    ("R", 900),
    ("SR", 990),
    ("SSR", 1000),
)

_CARD_ICON = {"N": "▫", "R": "▪", "SR": "◆", "SSR": "✦"}

_CARD_POOL = {
    "N": [
        "路过的小橘猫",
        "今天的路人甲",
        "半瓶冰红茶",
        "赶不上的公交",
        "忘带的钥匙",
        "凉掉的咖啡",
        "随手关掉的闹钟",
        "周一早晨",
    ],
    "R": [
        "邻座睡着的猫",
        "打折的薯片",
        "避雨的屋檐",
        "刚好亮起的绿灯",
        "顺手拿的那把伞",
        "第二杯半价",
    ],
    "SR": [
        "限定的晚霞",
        "突然放假的通知",
        "抢到的红包",
        "很对胃口的歌单",
        "说走就走的短途",
        "深夜营业的食堂",
    ],
    "SSR": [
        "传说中的锦鲤",
        "命运的私生子",
        "被世界善待的今天",
        "一跃成龙的那个他",
        "海边的落日（幻想）",
    ],
}

_CARD_POINTS = {"N": 1, "R": 3, "SR": 12, "SSR": 50}

_PITY_LIMIT = 15  # 连续 15 次未出 SSR，第 16 次必出

# D 模块：徽章定义（名称, 触发条件 key）
_BADGE_DEFS = (
    ("欧皇附体", "streak_high", 7),
    ("非酋保护协会", "streak_low", 3),
    ("不死之身", "streak_nonzero", 7),
    ("锦鲤本鲤", "streak_high", 30),
    ("黑洞体质", "streak_low", 30),
)


class DailyLuckPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig | None = None) -> None:
        super().__init__(context)
        self.config = config or {}
        self.CST = timezone(timedelta(hours=self._cfg("timezone_offset", 8)))
        # 状态缓存与写锁
        self._state: dict | None = None
        self._lock = asyncio.Lock()
        # 榜单冷却（内存级，uid -> 上次查询时间戳）
        self._rank_cd: dict[str, float] = {}

    # ------------------------------------------------------------ 配置读取
    def _cfg(self, key: str, default=None):
        try:
            v = self.config.get(key, default)
        except Exception:
            return default
        return default if v is None else v

    # ------------------------------------------------------------ 核心算法
    # NOTE: 此方法从原版逐字保留，md5 输入 / 取模 / 归零逻辑不允许修改。
    def _calculate(self, qq: str, date_str: str, keyword: str) -> tuple[int, str]:
        max_val = self._cfg("max_value", 250)
        threshold = self._cfg("reset_threshold", 200)
        raw = f"{qq}-{date_str}-{keyword}"
        h = hashlib.md5(raw.encode()).hexdigest()
        val = int(h[:8], 16) % (max_val + 1)
        if val > threshold:
            val = 0
        return val, h

    def _today(self) -> str:
        return datetime.now(self.CST).strftime("%Y-%m-%d")

    async def _yiji(self, days: int) -> str:
        api_id = self._cfg("api_id", "")
        if not api_id:
            # schema 提示：留空则只报指数，不查宜忌
            return ""
        target = datetime.now(self.CST) + timedelta(days=days)
        params = {
            "id": api_id,
            "key": self._cfg("api_key", ""),
            "nian": target.year,
            "yue": target.month,
            "ri": target.day,
        }
        timeout = aiohttp.ClientTimeout(
            total=float(self._cfg("duck_timeout", 15) or 15)
        )
        try:
            async with aiohttp.ClientSession(timeout=timeout) as sess:
                async with sess.get(DUCK_API, params=params) as resp:
                    data = await resp.json()
        except Exception:
            logger.error("万年历接口请求异常", exc_info=True)
            return self._cfg("duck_error_text", "请求出错,请查看日志")
        if data.get("code") != 200:
            logger.warning(f"万年历接口返回异常: {data}")
            return self._cfg("duck_fail_text", "查询失败，请稍后再试。")
        return f"宜：{data.get('yi', '')}\n忌：{data.get('ji', '')}"

    @staticmethod
    def _split(event: AstrMessageEvent) -> list:
        return event.message_str.strip().split(maxsplit=2)

    # ------------------------------------------------------------ 持久化
    def _state_path(self) -> Path:
        return Path(StarTools.get_data_dir(PLUGIN_NAME)) / "state.json"

    def _read_state_file(self) -> dict:
        path = self._state_path()
        if not path.exists():
            return {"days": {}, "stats": {}}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {"days": {}, "stats": {}}
            data.setdefault("days", {})
            data.setdefault("stats", {})
            return data
        except Exception as e:
            logger.error(f"读取运势状态失败: {e}")
            return {"days": {}, "stats": {}}

    def _write_state_file(self) -> None:
        path = self._state_path()
        tmp = path.with_suffix(".json.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._state, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
        except Exception as e:
            logger.error(f"写入运势状态失败: {e}")

    async def _load_state(self) -> dict:
        async with self._lock:
            if self._state is None:
                self._state = self._read_state_file()
            return self._state

    async def _save_state(self) -> None:
        async with self._lock:
            self._write_state_file()

    def _keep_day(self, day: str) -> bool:
        try:
            cutoff = (
                datetime.strptime(self._today(), "%Y-%m-%d") - timedelta(days=14)
            ).strftime("%Y-%m-%d")
            return day >= cutoff
        except Exception:
            return True

    async def _prune(self, state: dict) -> None:
        """状态瘦身：榜单只留 14 天，个人历史只留 60 天。"""
        keep_from = (
            datetime.strptime(self._today(), "%Y-%m-%d") - timedelta(days=14)
        ).strftime("%Y-%m-%d")
        for day in list(state["days"].keys()):
            if day < keep_from:
                state["days"].pop(day, None)
        for st in state["stats"].values():
            history = st.get("history", {})
            for day in sorted(history)[:-60]:
                history.pop(day, None)

    def _keep_day(self, day: str) -> bool:
        try:
            cutoff = (
                datetime.strptime(self._today(), "%Y-%m-%d") - timedelta(days=14)
            ).strftime("%Y-%m-%d")
            return day >= cutoff
        except Exception:
            return True

    async def _record(self, event: AstrMessageEvent, index: int) -> list:
        """记录当日指数，返回本次新解锁的徽章名列表。"""
        if not (self._cfg("enable_rank", True) or self._cfg("enable_badge", True)):
            return []
        uid = event.get_sender_id() or "unknown"
        name = event.get_sender_name() or uid
        today = self._today()
        state = await self._load_state()
        stats = state["stats"].setdefault(uid, {})
        stats["name"] = name
        history = stats.setdefault("history", {})
        history[today] = index

        yesterday = (
            datetime.now(self.CST) - timedelta(days=1)
        ).strftime("%Y-%m-%d")
        continue_streak = yesterday in history

        if index > 150:
            stats["streak_high"] = (
                stats.get("streak_high", 0) + 1 if continue_streak else 1
            )
            stats["streak_low"] = 0
        elif index == 0:
            stats["streak_low"] = (
                stats.get("streak_low", 0) + 1 if continue_streak else 1
            )
            stats["streak_high"] = 0
        else:
            stats["streak_high"] = 0
            stats["streak_low"] = 0

        if index != 0:
            stats["streak_nonzero"] = (
                stats.get("streak_nonzero", 0) + 1 if continue_streak else 1
            )
        else:
            stats["streak_nonzero"] = 0

        earned = stats.setdefault("badges", [])
        badge_days = stats.setdefault("badge_days", {})
        new_badges = []
        for badge, key, need in _BADGE_DEFS:
            if stats.get(key, 0) >= need and badge not in earned:
                earned.append(badge)
                badge_days[badge] = today
                new_badges.append(badge)

        if event.get_group_id():
            day = state["days"].setdefault(today, {})
            day[uid] = {"name": name, "index": index, "ts": int(time.time())}

        await self._prune(state)
        await self._save_state()
        return new_badges

    # ------------------------------------------------------------ A: 多维解读
    def _pick(self, pool: tuple, seed: int) -> str:
        if not pool:
            return ""
        return pool[seed % len(pool)]

    def _bar(self, value: int, max_val: int, width: int) -> str:
        if max_val <= 0:
            max_val = 1
        filled = int(round(value / max_val * width))
        filled = max(0, min(width, filled))
        return "▰" * filled + "▱" * (width - filled)

    def _grade(self, index: int, max_val: int) -> str:
        if index == 0:
            return "E"
        ratio = index / (max_val if max_val > 0 else 1)
        if ratio >= 0.9:
            return "S"
        if ratio >= 0.7:
            return "A"
        if ratio >= 0.5:
            return "B"
        if ratio >= 0.3:
            return "C"
        return "D"

    def _tier_key(self, index: int) -> str:
        if index == 0:
            return "0"
        if index <= 50:
            return "1"
        if index <= 100:
            return "2"
        if index <= 150:
            return "3"
        return "4"

    def _tier_pool(self, tier: str) -> list:
        """从配置 dim_text（每行 `档位|文案`）解析文案池，否则用内置池。"""
        raw = self._cfg("dim_text", "") or ""
        cfg_pool = []
        for line in str(raw).splitlines():
            line = line.strip()
            if not line or "|" not in line:
                continue
            head, _, text = line.partition("|")
            head = head.strip()
            text = text.strip()
            if not text:
                continue
            key = head if head in _TIER_TEXTS else ""
            if not key:
                alias = {
                    "零": "0",
                    "归零": "0",
                    "低": "1",
                    "中": "2",
                    "高": "3",
                    "顶": "4",
                }
                key = alias.get(head, "")
            if key == tier:
                cfg_pool.append(text)
        return cfg_pool or _TIER_TEXTS.get(tier, [])

    def _dimensions(self, h: str, index: int) -> str:
        max_val = int(self._cfg("max_value", 250) or 250)
        width = int(self._cfg("dim_bar_width", 10) or 10)
        width = max(5, min(20, width))
        tail = int(h[-6:], 16)
        lines = ["📊 运势雷达"]
        for name, off in _AXES:
            # 同一 md5 的不同十六进制切片派生，子维度不做归零，保证五维有区分度
            v = int(h[off : off + 4], 16) % (max_val + 1)
            lines.append(f"{name}: {self._bar(v, max_val, width)} {v}")
        lines.append(f"运势进度: {self._bar(index, max_val, width)} {index}/{max_val}")
        lines.append(f"综合评级: {self._grade(index, max_val)}")
        lines.append(f"幸运数字: {tail % 100 + 1}")
        lines.append(f"幸运颜色: {self._pick(_LUCKY_COLORS, tail >> 8)}")
        lines.append(f"幸运方位: {self._pick(_LUCKY_DIRECTIONS, tail >> 12)}")
        lines.append(f"今日关键词: {self._pick(_KEYWORDS, tail >> 4)}")
        lines.append(
            f"小宜: {self._pick(_SMALL_YI, tail >> 7)}  小忌: {self._pick(_SMALL_JI, tail >> 9)}"
        )
        pool = self._tier_pool(self._tier_key(index))
        lines.append(f"运势签语: {self._pick(tuple(pool), tail)}")
        return "\n".join(lines)

    # ------------------------------------------------------------ B: 抽卡
    async def _cmd_card(self, event: AstrMessageEvent) -> str:
        uid = event.get_sender_id() or "unknown"
        name = event.get_sender_name() or uid
        today = self._today()
        index, h = self._calculate(uid, today, "card")
        await self._record(event, index)
        state = await self._load_state()
        stats = state["stats"].setdefault(uid, {})
        stats["name"] = name
        if stats.get("card_day") == today:
            return "今天已经抽过卡了喵~ 每日一抽，明天再来。"
        pity = int(stats.get("pity", 0))
        roll = int(h[-8:-4], 16) % 1000
        rarity = next(r for r, upper in _CARD_WEIGHTS if roll < upper)
        forced = False
        if pity >= _PITY_LIMIT:
            rarity, forced = "SSR", True
        card = self._pick(tuple(_CARD_POOL[rarity]), int(h[-12:-8], 16))
        stats["card_day"] = today
        if rarity == "SSR":
            stats["pity"] = 0
        else:
            stats["pity"] = pity + 1
        gained = _CARD_POINTS[rarity] + index // 10
        stats["points"] = int(stats.get("points", 0)) + gained
        done = min(int(stats.get("pity", 0)), _PITY_LIMIT)
        width = max(5, min(20, int(self._cfg("dim_bar_width", 10) or 10)))
        bar = self._bar(done, _PITY_LIMIT, width)
        lines = [
            f"{_CARD_ICON[rarity]} 今日抽卡 | {rarity}",
            f"卡面: {card}",
            f"掉落: N 60% / R 30% / SR 9% / SSR 1%",
            f"运势点: +{gained}（累计 {stats['points']}）",
            f"保底进度: {bar} {done}/{_PITY_LIMIT}",
        ]
        if forced:
            lines.append("★ 保底触发：这一张，是命运欠你的。")
        elif rarity == "SSR":
            lines.append("★ 出货了！群友已截图留证。")
        await self._save_state()
        return "\n".join(lines)

    # ------------------------------------------------------------ C: 群榜
    async def _cmd_rank(self, event: AstrMessageEvent) -> str:
        uid = event.get_sender_id() or "unknown"
        gid = event.get_group_id()
        cooldown = int(self._cfg("rank_cooldown_sec", 60) or 0)
        now = time.time()
        if cooldown > 0:
            last = self._rank_cd.get(uid, 0)
            if now - last < cooldown:
                return f"榜单查询冷却中，请 {cooldown - int(now - last)} 秒后再试。"
        self._rank_cd[uid] = now

        today = self._today()
        index, _ = self._calculate(uid, today, "luck")
        await self._record(event, index)
        state = await self._load_state()

        if not gid:
            mine = state["stats"].get(uid, {}).get("history", {}).get(today)
            if mine is None:
                return "私聊看不到群榜喵~ 先去群里发一次 -luck 吧。"
            return f"私聊看不到群榜喵~\n你今天的指数: {mine}"

        entries = state["days"].get(today, {})
        if not entries:
            return "今天群里还没有人测过运势喵~ 快发一次 -luck 抢占榜首。"
        size = max(1, min(20, int(self._cfg("rank_size", 5) or 5)))
        items = sorted(
            entries.items(), key=lambda kv: (kv[1].get("index", 0), kv[0]), reverse=True
        )
        total = len(items)
        lines = [f"📊 今日运势榜（群 {gid}｜已收录 {total} 人）"]
        lines.append("🥇 最欧榜")
        for i, (u, info) in enumerate(items[:size], 1):
            lines.append(f"{i}. {info.get('name') or u}  {info.get('index', 0)}")
        lines.append("💀 最惨榜")
        for i, (u, info) in enumerate(items[::-1][:size], 1):
            lines.append(f"{i}. {info.get('name') or u}  {info.get('index', 0)}")
        rank = 1 + sum(1 for _, info in items if info.get("index", 0) > index)
        mine_line = f"你的位置: {index} → 第 {rank} / {total}"
        lines.append(mine_line)
        if rank == 1:
            lines.append("欧皇竟是你自己？建议把这句话截图当屏保。")
        elif rank == total:
            lines.append("别灰心，垫底也是一种统治力。")
        elif rank <= max(1, total // 3):
            lines.append("排名靠前，今天说话可以大声一点。")
        return "\n".join(lines)

    # ------------------------------------------------------------ D: 徽章 / 周报
    async def _cmd_badge(self, event: AstrMessageEvent) -> str:
        uid = event.get_sender_id() or "unknown"
        state = await self._load_state()
        stats = state["stats"].get(uid, {})
        history = stats.get("history", {})
        lines = ["🏅 成就墙"]
        badges = stats.get("badges", [])
        badge_days = stats.get("badge_days", {})
        if badges:
            for b in badges:
                lines.append(f"🎗 {b}（{badge_days.get(b, '?')} 解锁）")
        else:
            lines.append("（空空如也，连击天数上去自然就有了）")
        lines.append(
            f"连击: 高运 {stats.get('streak_high', 0)} 天 / "
            f"归零 {stats.get('streak_low', 0)} 天 / "
            f"非归零 {stats.get('streak_nonzero', 0)} 天"
        )
        lines.append(
            f"运势点: {stats.get('points', 0)}｜"
            f"保底进度: {min(int(stats.get('pity', 0)), _PITY_LIMIT)}/{_PITY_LIMIT}"
        )
        lines.append(f"历史天数: {len(history)} 天")
        return "\n".join(lines)

    async def _cmd_week(self, event: AstrMessageEvent) -> str:
        uid = event.get_sender_id() or "unknown"
        state = await self._load_state()
        history = state["stats"].get(uid, {}).get("history", {})
        if not history:
            return "还没有历史记录喵~ 先发一次 -luck 吧。"
        days = sorted(history)[-7:]
        max_val = int(self._cfg("max_value", 250) or 250)
        width = max(5, min(20, int(self._cfg("dim_bar_width", 10) or 10)))
        lines = ["📈 近 7 日运势"]
        for d in days:
            v = history[d]
            lines.append(f"{d[5:]} |{self._bar(v, max_val, width)}| {v}")
        values = [history[d] for d in days]
        best_day = days[values.index(max(values))]
        worst_day = days[values.index(min(values))]
        avg = sum(values) / len(values)
        lines.append(
            f"平均 {avg:.1f}｜最高 {max(values)}｜最低 {min(values)}｜样本 {len(values)} 天"
        )
        lines.append(f"本周最佳: {best_day}（{max(values)} 分）")
        lines.append(f"本周最惨: {worst_day}（{min(values)} 分）")
        return "\n".join(lines)

    # ------------------------------------------------------------ 指令
    @filter.command("-luck", alias={"luck", "今日运势", "运势"})
    async def luck(self, event: AstrMessageEvent):
        """今日运势。子命令: card 抽卡 / rank 群榜 / badge 成就 / week 周报 / max 改上限 / detail 明细"""
        parts = self._split(event)
        sub = parts[1].strip().lower() if len(parts) >= 2 else ""

        if sub in ("card", "抽卡"):
            if self._cfg("enable_card", True):
                yield event.plain_result(await self._cmd_card(event))
            else:
                yield event.plain_result("抽卡功能未开启喵~ 可在插件配置里打开 enable_card。")
            return

        if sub in ("rank", "榜", "排行榜"):
            if self._cfg("enable_rank", True):
                yield event.plain_result(await self._cmd_rank(event))
            else:
                yield event.plain_result("群榜功能未开启喵~ 可在插件配置里打开 enable_rank。")
            return

        if sub in ("badge", "成就", "徽章"):
            if self._cfg("enable_badge", True):
                yield event.plain_result(await self._cmd_badge(event))
            else:
                yield event.plain_result("成就功能未开启喵~ 可在插件配置里打开 enable_badge。")
            return

        if sub in ("week", "周报", "周运势"):
            if self._cfg("enable_badge", True):
                yield event.plain_result(await self._cmd_week(event))
            else:
                yield event.plain_result("周报功能未开启喵~ 可在插件配置里打开 enable_badge。")
            return

        if len(parts) >= 2 and parts[1] == "max":
            if len(parts) < 3:
                yield event.plain_result(f"当前指数最大值: {self._cfg('max_value', 250)}")
                return
            try:
                new_max = int(parts[2])
            except ValueError:
                yield event.plain_result("❌ 请输入有效的数字")
                return
            if new_max < 50 or new_max > 10000:
                yield event.plain_result("❌ 取值范围 50 ~ 10000")
                return
            self.config["max_value"] = new_max
            if hasattr(self.config, "save_config"):
                self.config.save_config()
            yield event.plain_result(f"✅ 已设置指数最大值为: {new_max}")
            return

        qq = event.get_sender_id()
        date_str = self._today()

        index, h = self._calculate(qq, date_str, "luck")
        new_badges = await self._record(event, index)

        # detail 分支按原版输出，不追加任何增强内容
        if len(parts) >= 2 and parts[1] == "detail":
            yield event.plain_result(
                f"qq: {qq}\ndate: {date_str}\nkw: luck\nmd5: {h}\n"
                f"你今天的运气是: {index}"
            )
            return

        msg = f"你今天的运气是: {index}"
        if index == 0:
            msg += f"\n{self._cfg('luck_worst_text', '你今天的运气也太差了吧！')}"
        elif index > 100:
            msg += f"\n{self._cfg('luck_best_text', '你今天的运气也太好了吧！')}"

        if self._cfg("enable_dimensions", True):
            msg += "\n\n" + self._dimensions(h, index)

        if new_badges:
            msg += "\n\n🎉 解锁成就：" + "、".join(new_badges)

        yield event.plain_result(msg)

    @filter.command("-fuck", alias={"fuck", "南梁指数"})
    async def fuck(self, event: AstrMessageEvent):
        """南梁指数。支持 detail 查看明细。"""
        parts = self._split(event)
        qq = event.get_sender_id()
        date_str = self._today()
        index, h = self._calculate(qq, date_str, "fuck")

        if len(parts) >= 2 and parts[1] == "detail":
            yield event.plain_result(
                f"qq: {qq}\ndate: {date_str}\nkw: fuck\nmd5: {h}\n"
                f"你今天的南梁指数是: {index}"
            )
            return

        msg = f"你今天的南梁指数是: {index}"
        if index > 100:
            msg += f"\n{self._cfg('fuck_high_text', '杂鱼~ 今天的雌二醇超标了喵~')}"
        yield event.plain_result(msg)

    @filter.command("-duck", alias={"duck", "万年历"})
    async def duck(self, event: AstrMessageEvent):
        """量身定制的万年历。支持 detail 查看明细。"""
        parts = self._split(event)
        qq = event.get_sender_id()
        date_str = self._today()
        index, h = self._calculate(qq, date_str, "duck")
        yiji = await self._yiji(index)

        if len(parts) >= 2 and parts[1] == "detail":
            msg = (
                f"qq: {qq}\ndate: {date_str}\nkw: duck\nmd5: {h}\n"
                f"你今天的数字是: {index}\n"
            )
            if yiji:
                msg += yiji
            else:
                msg += "（未配置万年历 api_id，已跳过宜忌查询）"
            yield event.plain_result(msg)
            return

        if yiji:
            yield event.plain_result(f"针对你量身定制的万年历喵~\n{yiji}")
        else:
            yield event.plain_result(
                f"针对你量身定制的万年历喵~\n你今天的数字是: {index}\n"
                "（未配置万年历 api_id，已跳过宜忌查询）"
            )
