# 业务模块与运行边界

## 功能模块

| 模块 | 业务模块 | 功能 | 核心代码 | 单元测试 |
|---|---|---|---|---|
| M1 | arrival_identity | 解析请求、约束与可检索词 | `src/beltpilot/arrival_identity/interpretation.py` | `tests/test_arrival_identity.py` |
| M2 | terminal_campaigns | 按发布时钟选择当前版本 | `src/beltpilot/terminal_campaigns/selection.py` | `tests/test_terminal_campaigns.py` |
| M3 | belt_signage | 编制候选与来源证据 | `src/beltpilot/belt_signage/ranking_signals.py` | `tests/test_belt_signage.py` |
| M4 | opening_checks | 过滤不符合执行约束的记录 | `src/beltpilot/opening_checks/restrictions.py` | `tests/test_opening_checks.py` |
| M5 | traffic_breaker | 择优与明确降级 | `src/beltpilot/traffic_breaker/ordering.py` | `tests/test_traffic_breaker.py` |
| M6 | sign_assignment | 产出操作回执并汇总 | `src/beltpilot/sign_assignment/outcome.py` | `tests/test_sign_assignment.py` |
| M7 | wayfinding | 连续追问接续、已走路程裁决与换牌回执 | `src/beltpilot/wayfinding/service.py` | `tests/test_wayfinding.py`、`tests/test_continuation_flow.py` |

## 连续追问与换牌裁决（M7）

进港分流入口的每次追问都必须给出一张推荐引导牌或一个 `manual-review` 转人工结果。

- **接续只认上一问**：`session` 与正整数 `turn` 一起出现；服务只取回同一凭证（actor key + 角色 + operator 标记的指纹）、同一会话中 `step = turn-1` 已出牌的锚点。跳问（如从 turn 1 直接到 turn 3）取不到上一问锚点，从本问重新判断，回执 `continuation.decision = fresh`、`reason_code = no-prior-turn`。
- **锚点随回执落库**：上一张牌的 `sign_id`、全程 `walk_minutes` 与签发时刻编码进 `open_turns.last_hint`。该锚点跨发布游标保留，使规则更新后仍能认出旅客正在跟随的牌。
- **排序考虑已走的路**：`context.walked_minutes`（0–120）显式给出已走分钟；缺省时按 `query.at - issued_at` 估算并以该牌全程时长封顶。裁决比较的是「当前牌剩余路程」与「备选牌全程路程」：
  - 备选全程严格小于当前剩余 → `switch` / `switch-saves-walk`，换牌；
  - 两者相等 → `continue` / `tie-keep-current`，不换，避免折返；
  - 否则 → `continue` / `remaining-route-shorter` 或 `no-alternative-route`，保留原牌。
  - 新路线按全程算更近、但旅客已沿旧路走了一段时，通常落在「不换」一侧；回执 `continuation.explanation` 写明已走、剩余与节省分钟数。
- **规则更新立即生效**：新发布/回滚后，被撤下（withdraw 或 holds 命中）的旧牌不再进入候选；下一追问发现上一张牌不在合格集合中时，立即按 `prior-sign-withdrawn` 改派最短可用替代；无替代则 `manual-review`。
- **转人工不接续**：某一问产出 `manual-review`（如语言不支持、无合格候选）时写入空锚点，下一问不会跨过硬的人工交接去接续更早的牌。
- **重试不重复派牌**：回执身份由完整请求与发布游标哈希决定，`displayed` 以 `(owner, call, sequence)` 幂等保存；重复提交已答过的同一 `turn` 直接取回原回执（对象逐字段相等），不重算、不重复派牌，`open_turns` 保留当前接续位置。
- 回执新增 `continuation` 块：`decision`（`fresh|continue|switch|manual`）、`previous_sign`、`reason_code`、`walked_minutes`、`remaining_minutes`、`switched`、`explanation`；`/assign/inspect` 的诊断同样返回该块。

## 退化边界

| 边界 | 输入 | 风险 | 处理 | 代码位置 | 测试 |
|---|---|---|---|---|---|
| TRAP-45 | 组合字符、全角符号与 Emoji 混排 | 重写前后无法定位原文 | 保留原文 Unicode 区间 | `src/beltpilot/arrival_identity/service.py` | `tests/test_arrival_identity.py::TestRequest::test_unicode_offsets` |
| TRAP-42 | 未来记录已到达但还未生效 | 提前参与结果 | 在读视图和候选来源按事件时间裁剪 | `src/beltpilot/terminal_campaigns/selection.py` | `tests/test_terminal_campaigns.py::TestEdition::test_future_record_is_absent_at_query_time` |
| TRAP-26 | 旧游标与新游标竞争发布 | 覆盖当班变更 | 事务内对比游标并拒绝旧写入 | `src/beltpilot/terminal_campaigns/service.py` | `tests/test_terminal_campaigns.py::TestEdition::test_stale_publication_is_rejected` |
| TRAP-54 | 规则或档案切换后复用旧检索结果 | 用旧来源生成新回执 | 当前来源摘要与可见列表共同标识，发布和回滚重算 | `src/beltpilot/terminal_campaigns/selection.py` | `tests/test_terminal_campaigns.py::TestEdition::test_version_replay_restores_old_index` |
| TRAP-43 | 召回源空集 | 除零或误发一个兜底条目 | 明确零覆盖与空召回 | `src/beltpilot/belt_signage/service.py` | `tests/test_belt_signage.py::TestCandidate::test_empty_corpus_remains_defined` |
| TRAP-23 | 临时限制结束时刻 | 相邻窗口被重复禁用 | 使用半开窗口 | `src/beltpilot/opening_checks/contracts.py` | `tests/test_opening_checks.py::TestGate::test_half_open_control_window` |
| TRAP-19 | 全局和单记录限制同时命中 | 规则顺序改变处理结果 | 统一按阶段过滤并对结果归因 | `src/beltpilot/opening_checks/service.py` | `tests/test_opening_checks.py::TestGate::test_overlapping_rules_are_order_independent` |
| TRAP-53 | 长短和空查询混合批请求 | 候选统计相互影响 | 独立计算候选和排序证据 | `src/beltpilot/sign_assignment/service.py` | `tests/test_sign_assignment.py::TestWorkflow::test_online_and_separate_batch_agree` |

运营员可使用 inspect 查看切换前后的诊断。人工处理、禁售和权限缺失由服务使用同一套查询链路产生。
