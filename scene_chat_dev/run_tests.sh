#!/usr/bin/env bash
# 维护测试入口：默认全量运行全部现行 Schema v3 Python 单元测试（0 跳过）与全部 Node 桥接测试。
#   bash scene_chat_dev/run_tests.sh          # 默认：全量活跃安全网（skip=0）
#   bash scene_chat_dev/run_tests.sh --fast   # 先 rsync 到 /tmp（tmpfs）再跑（极速模式）
#   bash scene_chat_dev/run_tests.sh --all    # 与默认等价，全量运行
# 退出码 = 失败项数量（0 表示全绿）。
set -u

cd "$(dirname "$0")/.." || exit 1

FAST_MODE=0
RUN_ALL=0
for arg in "$@"; do
  case "$arg" in
    --fast) FAST_MODE=1 ;;
    --all)  RUN_ALL=1 ;;
  esac
done

if [ "$FAST_MODE" -eq 1 ]; then
  SHADOW=/tmp/proj-shadow
  rsync -a --delete \
    --exclude .git --exclude .into-backup --exclude .operit \
    --exclude 'scene_chat_dev/artifacts' \
    ./ "$SHADOW"/ || exit 1
  cd "$SHADOW" || exit 1
fi

# 多个测试用 scene_chat_dev/tmp 做临时目录，被 gitignore，需要保证存在。
mkdir -p scene_chat_dev/tmp
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"

# 所有已退役 v1/v2 化石测试已清理，且全部高频写盘套件已改用系统临时目录（tmpfs）提速；默认 0 跳过。
LEGACY_V2_SKIP=""
SLOW_FUSE_SKIP=""

is_skipped() {
  local name="$1"
  if [ "$RUN_ALL" -eq 1 ]; then
    return 1
  fi
  echo "$LEGACY_V2_SKIP" | grep -qx "$name" && return 0
  if [ "$FAST_MODE" -eq 0 ]; then
    echo "$SLOW_FUSE_SKIP" | grep -qx "$name" && return 0
  fi
  return 1
}

py_ok=0; py_fail=0; py_skip=0; js_ok=0; js_fail=0; failed=""

for f in scene_chat_dev/tests/test_*.py; do
  name=$(basename "$f")
  if is_skipped "$name"; then
    py_skip=$((py_skip + 1))
    echo "SKIP $name"
    continue
  fi
  out=$(python3 -B "$f" 2>&1); rc=$?
  if [ $rc -eq 0 ]; then
    py_ok=$((py_ok + 1)); echo "OK   $name"
  else
    py_fail=$((py_fail + 1)); failed="$failed $name"; echo "FAIL $name"
    echo "$out" | grep -E '^(FAIL|ERROR):' | sed 's/^/       /' | head -8
  fi
done

for f in scene_chat_dev/tests/bridge_*.js; do
  name=$(basename "$f")
  if node "$f" >/dev/null 2>&1; then
    js_ok=$((js_ok + 1)); echo "OK   $name"
  else
    js_fail=$((js_fail + 1)); failed="$failed $name"; echo "FAIL $name"
    node "$f" 2>&1 | tail -4 | sed 's/^/       /'
  fi
done

echo "----"
echo "python: ok=$py_ok fail=$py_fail skip=$py_skip | node: ok=$js_ok fail=$js_fail"
if [ -n "${failed# }" ]; then
  echo "failed:${failed}"
fi
exit $((py_fail + js_fail))
