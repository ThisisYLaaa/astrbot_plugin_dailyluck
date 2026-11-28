# 每日运势（astrbot_plugin_dailyluck）

一条 `-luck` 看今天的运势：指数由「发送者 ID + 日期 + 关键词」的 MD5 确定性推导，**同一天同一个人算出来永远一样**。指数之外还有运势雷达、每日抽卡、群内榜单、成就周报，以及 `-duck` 的万年历宜忌。

> 版本见 `metadata.yaml`。插件从 `astrbot_plugin_personal_toolbox` 中剥离而来，原指令与算法逐字保留。

## 1. 功能特性

| 模块 | 内容 |
|---|---|
| 主指数 | `-luck`：0 ~ `max_value` 的整数，超过 `reset_threshold` 归零；>100 追加一句好运文案，=0 追加一句惨文案 |
| A 多维解读 | 运势雷达（桃花 / 财 / 学业 / 健康 / 抽卡五维，各自从 MD5 不同片段切片）+ 进度条 + 综合评级 E/D/C/B/A/S + 幸运数字 / 颜色 / 方位 / 关键词 + 小宜小忌 + 分档签语 |
| B 今日抽卡 | `-luck card`：N / R / SR / SSR（60% / 30% / 9% / 1%），每日一抽，连续 15 抽不出 SSR 则第 16 抽保底；出卡累积运势点（N 1 / R 3 / SR 12 / SSR 50，另加当日指数 ÷10） |
| C 群内榜单 | `-luck rank`：当日最欧榜 / 最惨榜（默认各 5 名）+ 自己的名次与点评；私聊只回自己的指数 |
| D 成就周报 | `-luck badge` 徽章墙 + 连击天数；`-luck week` 近 7 日柱状走势、平均 / 最高 / 最低 / 最佳日 / 最惨日 |
| 确定性 | 所有随机文案都从同一个 MD5 十六进制串派生，同日重复查询不漂移 |
| 状态 | `state.json` 原子写入；群榜留 14 天、个人历史留 60 天，自动瘦身 |

零额外依赖（只用 `aiohttp`，AstrBot 环境自带），但**没有 WebUI 面板、也没有 LLM 工具**——只有指令。

## 2. 安装

把整个目录放到 AstrBot 的插件目录：

```
<ASTRBOT 根目录>/data/plugins/astrbot_plugin_dailyluck/
```

1. 重启 AstrBot，或在面板「插件」页对该插件点重载；
2. 不需要任何初始化 —— 首次写状态时自动创建 `data/plugin_data/astrbot_plugin_dailyluck/state.json`；
3. 配置在面板「插件 → 每日运势 → 配置」里改（落盘到 `data/config/astrbot_plugin_dailyluck_config.json`），改完重载插件生效。只有 `-luck max <数值>` 会即时生效并尝试写回配置。

## 3. 配置说明

| 键 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `timezone_offset` | int | `8` | 时区偏移（小时），决定「今天」是哪天；可选 -12 ~ 14，默认 UTC+8 |
| `max_value` | int | `250` | 指数上限，取模基数是 `max_value + 1`；范围 50 ~ 10000 |
| `reset_threshold` | int | `200` | 归零阈值：结果**大于**此值即归零，建议 ≤ `max_value` |
| `luck_best_text` | text | `你今天的运气也太好了吧！` | `-luck` 指数 >100 时的追加语 |
| `luck_worst_text` | text | `你今天的运气也太差了吧！` | `-luck` 归零时的追加语 |
| `fuck_high_text` | text | `杂鱼~ 今天的雌二醇超标了喵~` | `-fuck` 指数 >100 时的追加语 |
| `api_id` | string | 空 | cn.apihz.cn 万年历账号 ID；**留空则 `-duck` 只报指数、不查宜忌** |
| `api_key` | string | 空 | 与 `api_id` 配对的 KEY |
| `duck_timeout` | float | `15.0` | 万年历请求超时（秒），1 ~ 60；超时只降级成一句提示，不卡回复 |
| `duck_fail_text` | text | `查询失败，请稍后再试。` | 接口有返回但不是成功码时用 |
| `duck_error_text` | text | `请求出错,请查看日志` | 网络异常 / 超时时用 |
| `enable_dimensions` | bool | `true` | A 模块开关：雷达、评级、幸运物、签语 |
| `dim_text` | text | 空 | 自定义分档文案池，每行 `档位\|文案`；档位可写 `0/1/2/3/4` 或 `归零/低/中/高/顶`，留空用内置池 |
| `enable_card` | bool | `true` | B 模块开关：`-luck card` |
| `enable_rank` | bool | `true` | C 模块开关：`-luck rank` |
| `enable_badge` | bool | `true` | D 模块开关：`-luck badge` **和** `-luck week` 都归它管 |
| `rank_size` | int | `5` | 榜单展示人数，1 ~ 20（最欧榜、最惨榜各 N 名） |
| `rank_cooldown_sec` | int | `60` | 同一人查询榜单的最小间隔（秒），0 = 不限制 |
| `dim_bar_width` | int | `10` | 进度条格数，5 ~ 20 |

`api_id` / `api_key` 需要自行到 cn.apihz.cn 申请，默认留空。留空时 `-duck` 仍然可用，只是不查宜忌。

## 4. 使用方式

| 指令 | 说明 |
|---|---|
| `-luck` | 今日运势指数 + A 模块解读 |
| `-luck detail` | 明细：uid / 日期 / 关键词 / MD5 / 指数（原版输出，不加任何增强内容） |
| `-luck card` | 今日抽卡（每日一抽，带保底与运势点） |
| `-luck rank` | 群内今日榜；私聊只回自己的指数 |
| `-luck badge` | 成就墙 + 连击 + 运势点 |
| `-luck week` | 近 7 日走势 |
| `-luck max` | 查看当前指数上限 |
| `-luck max <数值>` | 修改上限（50 ~ 10000，立即生效并尝试写回配置） |
| `-fuck` / `-fuck detail` | 南梁指数 / 明细 |
| `-duck` / `-duck detail` | 万年历宜忌 / 明细 |

- 别名：`luck` / `今日运势` / `运势`，`fuck` / `南梁指数`，`duck` / `万年历`。
- 子命令也认中文：`抽卡`，`榜` / `排行榜`，`成就` / `徽章`，`周报` / `周运势`。
- `detail` 是最早那版的明细输出，不带任何增强内容，用来核对算法。

### 指数是怎么算的

```text
h   = md5(f"{uid}-{YYYY-MM-DD}-{keyword}")
val = int(h[:8], 16) % (max_value + 1)
val = 0 if val > reset_threshold
```

`keyword` 有四个取值：`luck`（`-luck` 与 `-luck rank`）、`card`（抽卡）、`fuck`、`duck`——所以同一人同一天在这四条指令上会得到四个互不相干的数。「今天」由 `timezone_offset` 决定。

## 5. 数据

`data/plugin_data/astrbot_plugin_dailyluck/state.json`：

- `days`：`{日期: {uid: {name, index, ts}}}`，**只记群聊**，保留 14 天；
- `stats`：`{uid: {name, history, badges, badge_days, streak_high, streak_low, streak_nonzero, points, pity, card_day}}`，个人历史保留 60 天。

写入走「临时文件 + `os.replace`」，进程被杀不会留下半个 JSON；读失败只记一条 error 日志并回落到空状态，不会阻断指令。

## 6. 常见问题

- **同一个人今天重算结果变了**：只有三种可能——换了一天、改过 `max_value` / `reset_threshold`、或发送者 ID 变了（换号即换数据）。算法本身没有任何随机源。
- **`-duck` 只回「你今天的数字是…」，没有宜忌**：`api_id` 没填。填上之后查的是「今天 + 指数 天」那一天的宜忌，所以每个人看到的日期都不一样。
- **抽卡提示「今天已经抽过卡了喵~」**：每日一抽，按 `timezone_offset` 换日。
- **群榜是空的 / 只有几个人**：只有**在群里**发过指令的人才进榜，私聊不记录，且只留 14 天。
- **提示「榜单查询冷却中」**：`rank_cooldown_sec`（默认 60 秒）。冷却计数只在内存里，重载插件即清零。
- **周报里的数字和当天 `-luck` 对不上**：抽卡、榜单、运势都会写当天的 `history`，同一天多次写入以**最后一次**为准。
- **`-luck week` 也没了**：周报跟着 `enable_badge` 这个开关走，不是独立开关。
- **`-luck max` 改完重启又变回去**：只有 `AstrBotConfig` 提供 `save_config` 时才会写盘；拿不到就只在本次进程内生效，建议直接改配置项 `max_value`。
- **`state.json` 手改坏了**：不会崩，读失败会记 error 并当空状态继续跑（历史会丢）。
- **`_selftest.py` 报编码错（或看着像「跑不起来」）**：不用改任何路径——脚本里的 `PLUGIN` 已经是相对定位（`Path(__file__).resolve().parent / "main.py"`），直接 `python _selftest.py` 即可，31 项检查全绿、末行 `ALL CHECKS PASSED`；只有在控制台编码不对、报 `UnicodeEncodeError` 时，先在 PowerShell 里 `$env:PYTHONIOENCODING='utf-8'` 再跑。

## 7. 自检

把 `astrbot` 依赖打桩后直接加载 `main.py` 跑核心逻辑，不联网、不加载 AstrBot：

```bash
python _selftest.py
```

覆盖算法与原版一致性、分档文案池、进度条与评级、A 模块确定性、抽卡与保底、群榜、徽章、周报、状态瘦身。全部通过时会打印 `ALL CHECKS PASSED`。
