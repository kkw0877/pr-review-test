#!/bin/bash
# PR Review Guard Reset — PostToolUse[Bash]
# gh pr create 실행 후 리뷰 완료 마커를 제거해, 다음 PR 생성에도 리뷰를 다시 요구한다.

MARKER="$CLAUDE_PROJECT_DIR/.claude/.code-review-passed"

INPUT=$(cat)
COMMAND=$(echo "$INPUT" | jq -r '.tool_input.command // empty')

if echo "$COMMAND" | grep -qE '\bgh[[:space:]]+pr[[:space:]]+create\b'; then
  rm -f "$MARKER"
fi

exit 0
