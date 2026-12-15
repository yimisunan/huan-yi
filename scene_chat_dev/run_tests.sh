#!/usr/bin/env bash
# 维护测试入口：默认运行全部活跃 Schema v3 Python 单元测试；
#   bash scene_chat_dev/run_tests.sh                  # 默认：全部活跃 Python 单测
#   bash scene_chat_dev/run_tests.sh --fast           # 先 rsync 到 /tmp（tmpfs）再跑（极速模式）
#   bash scene_chat_dev/run_tests.sh --legacy-operit  # 追加运行已冻结 Operit 2 插件的 10 组 Node 历史测试
#   bash scene_chat_dev/run_tests.sh --all            # 等价于包含 --legacy-operit
# 退出码 = 失败项数量（0 表示全绿）。
set -u

cd "$(dirname "$0")/.." || exit 1

FAST_MODE=0
RUN_LEGACY_OPERIT=0
for arg in "$@"; do
  case "$arg" in
    --fast)          FAST_MODE=1 ;;
    --legacy-operit) RUN_LEGACY_OPERIT=1 ;;
    --all)           RUN_LEGACY_OPERIT=1 ;;
  esac
done

if [ "$FAST_MODE" -eq 1 ]; then
  SHADOW=/tmp/proj-shadow
  if command -v rsync >/dev/null 2>&1; then
    rsync -a --delete \
      --exclude .git --exclude .into-backup --exclude .operit \
      --exclude 'scene_chat_dev/artifacts' \
      ./ "$SHADOW"/ || exit 1
    cd "$SHADOW" || exit 1
  else
    echo "WARN: rsync not found, running in-place without --fast shadow copy"
  fi
fi

export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"

py_ok=0; py_fail=0; js_ok=0; js_fail=0; js_skip=0; failed=""

for f in scene_chat_dev/tests/test_*.py; do
  name=$(basename "$f")
  out=$(python3 -B "$f" 2>&1); rc=$?
  if [ $rc -eq 0 ]; then
    py_ok=$((py_ok + 1)); echo "OK   $name"
  else
    py_fail=$((py_fail + 1)); failed="$failed $name"; echo "FAIL $name"
    echo "$out" | grep -E '^(FAIL|ERROR):' | sed 's/^/       /' | head -8
  fi
done

if [ "$RUN_LEGACY_OPERIT" -eq 1 ]; then
  for f in scene_chat_dev/tests/bridge_*.js; do
    name=$(basename "$f")
    if node "$f" >/dev/null 2>&1; then
      js_ok=$((js_ok + 1)); echo "OK   $name"
    else
      js_fail=$((js_fail + 1)); failed="$failed $name"; echo "FAIL $name"
      node "$f" 2>&1 | tail -4 | sed 's/^/       /'
    fi
  done
else
  js_skip=$(ls -1 scene_chat_dev/tests/bridge_*.js 2>/dev/null | wc -l | tr -d ' ')
fi

echo "----"
echo "python: ok=$py_ok fail=$py_fail | legacy-operit node: ok=$js_ok fail=$js_fail skip=$js_skip"
if [ -n "${failed# }" ]; then
  echo "failed:${failed}"
fi
exit $((py_fail + js_fail))
