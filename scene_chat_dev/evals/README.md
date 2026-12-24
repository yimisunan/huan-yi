# 结算评估（P2 · evals）

> 对应 `各属性增加／减少调研报告与计划实施.md` §6.3：P2-1 黄金集、P2-2 回放器、P2-6 指标看板。
> 这里的所有脚本**不调用任何模型**，只用已落盘数据重跑确定性结算链。

## 文件

| 文件 | 作用 |
|---|---|
| `settlement_golden.jsonl` | P2-1 黄金集。第 1 行 `kind=meta`，其后每行一张 `(seq, target)` 卡。**脱敏拷贝**，不引用 `.round-runtime/` 或 `存档/`。 |
| `build_golden_from_interactions.py` | 从 `.round-runtime/interaction/*.json` 抽卡 → 喂 `replay_case('v2')` → 写黄金集。**构建期**才读现用目录。 |
| `replay_settlement.py` | P2-2 回放器 + P2-6 指标。读黄金集，重跑 `_tag_budget_trim → _admit_tags → _weaken_b_grade_c → _gate_relations → _cap_turn_tags / _derive_boundary_events / _derive_positive_events → _derive_consent_states → process_affection_system`。 |
| `settlement_shadow.py` | P2-3 影子模式（离线侧车）。每个已落盘回合并行跑 v1 / v2：`shadow_old`=v1、`shadow_new`=v2，写 `.round-runtime/settlement_shadow.json`（只留最近 20 条）；**不写存档**，满窗口出对比报告。 |
| `../tests/test_settlement_eval_golden.py` | 回归：黄金集结构 / 脱敏自包含 / v2 回放一致 / 指标字段。 |
| `../tests/test_settlement_shadow.py` | 回归：影子双侧结果 / 入账幂等 / 窗口截断 / 报告字段。 |

## 用法

```bash
# 回放 v2（默认）
python3 scene_chat_dev/evals/replay_settlement.py

# 回放 v1（对比旧策略；与 v2 黄金期望对不上是预期行为）
python3 scene_chat_dev/evals/replay_settlement.py --policy v1

# 输出 JSON（summary + mismatches）
python3 scene_chat_dev/evals/replay_settlement.py --json

# 重建黄金集（会现场跑一遍 replay 取 expect 快照）
python3 scene_chat_dev/evals/build_golden_from_interactions.py
```

退出码：0 全部匹配；1 有 delta 不一致（`--json` 时输出 `mismatches`）。

## 黄金集卡字段

```
id            seq003-苏婉青
seq           回合序号
target        女主（苏婉青 / 徐念薇 / 沈知韫）
category      A / B / C
privacy       before_world.intimate.privacy
intimate_active  before_world.intimate.scene_active
panel         {好感, 堕落, 欲望, 羞耻, 体力, 高潮, 内射, 被动, 怀孕}
resentment    before_world.npc_mind[target].resentment
messages      她本人这一拍的 dialogue 行（同意态判定只读这个）
facts         该女主的 action_evidence.facts
raw_events    该女主的 resolution.events（四组）
recorded_delta 当轮结算 changes 里的好感 delta（参考，不参与判定）
expect        {intensity, consent, blocked_rank, tags, delta, delta_range}
```

- `expect` 是 build 时 `replay_case(policy='v2')` 跑出的**快照基线**，不是人手写的期望。
- `delta_range = [delta-1, delta+1]` 是给后续人工修订留的容差区间；当前回放器直接比对 `delta`。
- `intensity` = 该拍采纳的 `C烈度_*` 档，无则空串。
- 当前 39 张卡 = 已落盘回合里含女主事件的 `(seq, target)` 全量（苏婉青 23 / 徐念薇 11 / 沈知韫 5）。报告建议 60–100 条，现有落盘量不足，**未人工增补**；新回合落盘后重跑构建器即可扩容。

## 指标（P2-6）

| 指标 | 定义 |
|---|---|
| `tag_agreement_rate` | 回放标签与黄金 `expect.tags` 完全一致（四组排序后比）的卡数占比 |
| `delta_mean_abs_dev` / `delta_max_abs_dev` | 回放 delta 与 `expect.delta` 的绝对偏差（均值 / 最大） |
| `max_single_turn_loss` | 所有卡里最小的 delta（单轮最大损失，v2 上限 8） |
| `consecutive_decline_windows` | 同女主按 seq 排序的三回合滑窗数 |
| `three_round_death_spiral_rate` | 上述滑窗里三连跌（delta 全 <0）的占比 |
| `tag_keep_rate` | 采纳标签数 / 副模型原始提名数（仅监测） |
| `stop_false_positive` | 有「她明确叫停」事实的卡里，仍采纳 `C烈度_*` 的比例（目标 0） |
| `c_mid_false_positive` | 副模型提名的 `C烈度_*` 未被原档采纳（降档/剔除）的比例 |
| `aff_loss_per_round` | 所有卡 delta<0 部分取绝对值后的均值 |
| `recovery_chances` / `recovery_success_rate` | 掉分（≤−4）后的下一回合里，`AFFECTION_07` 被派生的次数 / 机会数 |

## 影子模式（P2-3）

```bash
python3 scene_chat_dev/evals/settlement_shadow.py            # 补齐未入账回合 + 出报告
python3 scene_chat_dev/evals/settlement_shadow.py --no-ingest
python3 scene_chat_dev/evals/settlement_shadow.py --seq 59
```

- 账本：`.round-runtime/settlement_shadow.json`（gitignored），每条 = `{id, seq, target, shadow_old, shadow_new, recorded_delta?}`。
- `shadow_old` 固定是 `v1`、`shadow_new` 固定是 `v2`（不论存档当前挂在哪个 policy）；每条带 `delta / consent / tags`。
- 只留最近 `window`（默认 20）条；`ingested` 列表记已入账 id → 重跑幂等（不会回填旧的）。
- `ready=True`（≥20 条）时报告给出 `changed / old_total_delta / new_total_delta / old_total_loss / new_total_loss / worst_old / worst_new / new_gentler / new_stricter / delta_gap_mean`。
- **不采用**：脚本不写 `save_state.json` / `data.json` / `存档/`；切换 policy 仍由用户手动改 `mechanics.settlement_policy`。

## P2-4 / P2-5（在 story_progression / story_compiler，不在 evals）

- **P2-4 争议再判定**：`story_progression._settlement_disputes()` 做确定性对账（只查 `阻止侵犯_成功` 缺她本人叫停事实、`强逼胁迫` 与 permissive 同意态冲突）；`_resolve_settlement_disputes()` 在 `SETTLEMENT_DISPUTE_ADJUDICATOR` hook 缺失/拒绝/异常时**取轻**（摘掉该标签）并写 `ambiguous` 的 warn note。结果进 `resolution()['disputes']` 与回执 `disputes`；hook 返回 `support` 才保留（两次一致）。回放器同步走这条链。
- **P2-5 gate_hint**：`story_compiler.build_gate_hint()` + 偏好 `settlement_gate_hint`（`off` 默认 / `ab` 按回合奇偶交替 / `on`）；开启时 `user_context.gate_hint` 只给分段（`好感段` `欲拒还迎` `合意沉沦`），不给精确数值。

## 已知边界

- 回放是**简化重放**：只喂 `privacy / resentment / facts / raw_events / 她的台词`，不喂 `host_charm / buffs / tipsy_turns / adrenaline / control_map` 等状态，所以 `delta` 与当轮真实 `changes` 可能不同；`recorded_delta` 只作参考。
- 回放器每次在 tempdir 里 `save_store.save_bundle` 一份默认存档再绑定 `injection_core` 路径，不改真实存档与 `data.json`。
- v1 回放不做 P1 的派生/预算步骤（`consent` 恒为空）；`--policy v1` 用来确认黄金集能区分两套策略。
