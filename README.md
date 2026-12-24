# pvz-events · 离线游戏事件

从已封存的游戏轨迹提取波次、冷却、种植、控制区间、举锤与阵损，并将事件关联到原始帧。完整实录分析使用 [PvZ API 的公共轨迹接口](https://github.com/pvz-agent-lab/pvz-api/blob/331bf0f8f23a303c2d0f7bef17de7c24832e8f57/trajectory.md)。无需游戏、Daemon、原生会话或阵型代码。战术目标和操作意图由调用方解释。

## 安装

Python 3.10 以上。建议在虚拟环境中操作。以下命令从本仓根目录运行，直接安装已验证的 Reader 版本和当前代码。

```sh
python -m pip install "pvz-control @ git+https://github.com/pvz-agent-lab/pvz-api.git@331bf0f8f23a303c2d0f7bef17de7c24832e8f57" .
```

仓库现名为 `pvz-api`，Python 依赖仍声明为 `pvz-control`，导入名为 `pvz_control`。已有相邻的 `pvz-api` 源码时，可运行 `python -m pip install ../pvz-api .`。包版本 `0.1.2` 的依赖范围见 [pyproject.toml](pyproject.toml)。记录中使用的规则版本 `pvz-events/0.1.2` 独立于安装包版本和轨迹格式版本。

含 `commit.shovel` 的轨迹需要支持该动作的 pvz-api Reader（806fc22 或后续兼容提交）。上面的旧版安装命令只适用于原有动作集。主动移除同时要求动作回执和对应对象消失。单独的 HP 差值不会生成攻击者或击杀归属。

## 观察窗口

`hammering(kind, state)` 和 `dying(state)` 解释当前状态。需要核对特定时间窗口时，调用方可将公开观测交给 `summarize_window(current, changes, target, start_tick)`。该函数不连接在线服务。

- `current` 是父观察。target 为同一僵尸实例 ID，0 表示只看植物。每个变化项为一对值，第一项是已核对的 `record.project` 样本 [tick, 目标或 null, 植物对列表, wave]，第二项为已确认的普通铲除实例 ID、铲壳的 (行,列) 或 None。仅按父窗口内已知实例分类。目标按 [路, 类型, HP, 状态] 排列，植物对为 [实例 ID, HP]。
- 样本须来自同一父局面、同一支路，按真实请求顺序提供。调用方先核对原请求、投影目标、帧数和逐帧摘要。输出分别列出初始植物的最大观测 HP 降幅、首次缺失时间、主动铲壳以及目标状态。植物缺失不计零血，僵尸缺失不能推断死亡。
- 窗口摘要只解释给定样本。需要帧引用、覆盖范围、缺口或变身等证据时使用 `analyze`。本包不定义阵型价值和动作优先级。

## 示例

从[公共实录](https://github.com/pvz-agent-lab/pvz-api/tree/331bf0f8f23a303c2d0f7bef17de7c24832e8f57/tests/fixtures/trajectory)取得 `hammer.pvz`，将文件放在当前目录。

```python
from pvz_control.trajectory import Recording
from pvz_events import analyze

record = Recording.open("hammer.pvz")
route = record.branch("keep")
report = analyze(route, target=3749380103, start=route.parent)
for event in report.events:
    if event.kind in ("hammer_observed", "death_observed"):
        print(event.as_dict())
        print([record.frame(ref).tick for ref in event.evidence])
assert report.status("hammer_hit") == "not_collected"
```

`start` 可指定该支路的任意帧引用。窗口包含起点状态，动作和变化从其后开始。缺省时读取完整共享前缀。`target` 选择一只僵尸的实例 ID，用于举锤、死亡、冻结和减速。直接命中等原生事件在指定目标时按 `data.attacker_id` 或 `data.id` 筛选，缺少主体时标记缺口。

## 怎样核对事件

每个事件有 `kind`、`tick`、`data`、`branch_id`、`rule_version` 和有序的 `evidence` 帧引用。`source` 区分原生通道 `native`、实际操作 `action`、状态观察 `state`、规则推断 `inferred` 和采样缺口 `coverage`。`precision` 区分边界 `boundary`、首次观察 `observed` 和观测区间 `observed_interval`。引用包含段内顺序，时钟相同的两个动作也可以独立复核。

| 事件 | 识别依据 |
| --- | --- |
| `wave_start`、`refresh_jump` | 波次从 n 进入 n+1，或同波相邻更新中倒计时上升或下降超过 1。保留波首倒计时或跳变前后值。 |
| `card_full`、`card_usable`、`plant` | 同槽同卡计数首次达到上限、可用标志从否变是、成功种植。窗口开始时已可用的卡无法确定就绪时刻。 |
| `transform`、`ice_effect` | 模仿者消失且同格唯一新增实例，记录前后 ID。冰消失时同一更新内还有存活僵尸冻结计数上升，才推断生效。两者均保留相邻帧证据。 |
| `hammer_observed`、`death_observed` | 目标巨人进入状态 70，或目标僵尸进入死亡状态 1、2、3。起点已见时标明 `at_start`。这些状态不能证明实际落锤命中。 |
| `freeze_interval`、`slow_interval` | 按同一目标两项倒计时分别为正的连续样本给出闭区间，结束边界作为事件时钟。缺口、对象离场或计数归零时截断。 |
| `hp_change`、`shovel`、`plant_disappeared` | 同一植物的前后 HP，核实普通铲除的实例 ID 或铲壳的格位并观察到对应对象移除，或其他离开可见植物集合的情况。铲前剩余 HP 不计入伤害。 |

`report.status(kind)` 返回 `confirmed`（已观察到该规则定义的事件）、`excluded`（窗口内充分覆盖且未观察到）、`not_collected`（缺少所需证据）或 `gap`（存在采样缺口）。即使已确认发生过一次，其他缺口也会作为 `gap` 事件保留。规则推断的缺失不能排除实际生效。用 `event.as_dict()` 保存含规则版本的结果，不改动原始轨迹。

## 实录核对

[design #9](https://github.com/pvz-agent-lab/design/issues/9) 的两组公开样例由 [实录测试](tests/test_events.py) 读取。

- `hammer.pvz` 在 5306 已见举锤，5331 首见死亡状态。保壳支路的南瓜从 3460 HP 降至 3436 HP，铲壳支路在 5306 主动移除剩余 3460 HP 的南瓜。两支都没有命中和伤害来源通道。
- `recovery.pvz` 的 `b1` 第 1 槽在 6281 计满、6282 可用、6976 种下，从可用到种下相隔 694 cs。测试在读取时隐藏 5200 至 5202 的僵尸字段，冻结和减速区间都截断在 5199，从 5203 重新记录。
- 两份实录均重复提取并比对事件序列。保存结果时一并保留原始轨迹、分支、起点、目标和带版本的 `event.as_dict()` 序列。按规则版本分开存放，旧证据可用 `record.frame(FrameRef(**ref))` 回查，其中 `FrameRef` 来自 `pvz_control.trajectory`。

## 回归测试

安装后在仓库根目录运行 `python -I -m unittest discover -s tests -v`。合成样例直接使用公开 Writer 生成。两组实录只保存在 `pvz-api`，默认从 `../pvz-api/tests/fixtures/trajectory` 读取，也可设置 `PVZ_SAMPLE_DIR` 指向同时含 `recovery.pvz` 和 `hammer.pvz` 的目录。

未指定路径且没有相邻样例目录时，仅跳过三项实录测试。要强制验证全部 11 项，可在设置样例目录后运行同一条命令。显式指定目录后缺文件会报错。

```powershell
$env:PVZ_SAMPLE_DIR = "../pvz-api/tests/fixtures/trajectory"
python -I -m unittest discover -s tests -v
```

Bash 可用 `PVZ_SAMPLE_DIR=../pvz-api/tests/fixtures/trajectory python -I -m unittest discover -s tests -v`。命中与伤害来源需另行采集，普通查询不会触发在线重放。
