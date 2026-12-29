---
trigger: model_decision
description: 当用户明确要求提交、合并或推送 Git 变更时生效，规范最终合入并推送到 main 分支的流程。
---

# 分支规则：获授权推送时必须落到 main 分支

- 完成本地修改不自动发布；获得用户提交/推送授权并通过对应验证后，变更最终必须合并并推送到 `origin/main`，不得仅停留在功能分支。
- 流程：功能分支提交 → 切换 `main` → `git pull --ff-only` → 合并功能分支 → `git push origin main`。
- 仅显式暂存本次任务涉及的文件；`data.json`、`存档/*`、`voice_config.json` 等运行时数据不得顺带提交。
- 推送前先完成该任务对应的语法/契约检查；推送后核对远端提交号，失败时如实说明，禁止强推（`--force`）。
