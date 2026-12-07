---
trigger: always_on
---

# 分支规则：修改完成必须落到 main 分支

- 每次修改完成并通过验证后，必须将变更合并并推送到 `main` 分支（`origin/main`），不得仅停留在功能分支。
- 流程：功能分支提交 → 切换 `main` → `git pull --ff-only` → 合并功能分支 → `git push origin main`。
- 仅提交本次任务涉及的文件；`data.json`、`存档/*`、`voice_config.json` 等运行时数据不得顺带提交。
- 推送前先完成该任务对应的语法/契约检查；推送失败时如实说明，不得强推（禁止 `--force`）。
- **扩展 `.toolpkg` 打包与版本号递增规则**：凡涉及 Operit 桥接扩展源码（`scene_chat_dev/local.story.operit_bridge/`）任何改动，完成后**必须严格递增版本号**（例如 `2.3.4 → 2.3.5`，同步更新 `manifest.json` 的 `version`、`main.js` 的 `PLUGIN_VERSION`、`ui/settings.ui.js` 回退版本、`README.md` 及根目录 `.gitignore` 末尾的白名单行 `!/scene_chat_dev/artifacts/故事桥接-continuous-<新版本>.toolpkg`，**严禁保持同版本号或降级版本号**），随后运行 `python3 scene_chat_dev/build.py` 重新打包生成新版 `.toolpkg`（脚本会自动清理旧版 `.toolpkg`），并将新 `.toolpkg` 与旧包删除一并提交推送到 `main`。
