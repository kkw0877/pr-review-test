#!/bin/bash
# PR Review Guard Hook — PreToolUse[Bash]
# gh pr create 실행 전, code-review를 headless(claude -p)로 동기 실행해 강제한다.
# 에이전트가 지시문을 따르는지 여부와 무관하게, 훅 자체가 리뷰를 돌린다.

INPUT=$(cat)
COMMAND=$(echo "$INPUT" | jq -r '.tool_input.command // empty')

# gh pr create 명령이 아니면 통과
if ! echo "$COMMAND" | grep -qE '\bgh[[:space:]]+pr[[:space:]]+create\b'; then
  exit 0
fi

REVIEW_LOG="$CLAUDE_PROJECT_DIR/.claude/.last-code-review.json"

RAW=$(claude -p "/code-review medium" \
  --permission-mode bypassPermissions \
  --max-budget-usd 1 \
  --output-format json 2>&1)
REVIEW_EXIT=$?

echo "$RAW" > "$REVIEW_LOG"

if [ $REVIEW_EXIT -ne 0 ]; then
  jq -n --arg log "$REVIEW_LOG" --arg code "$REVIEW_EXIT" '
    {
      hookSpecificOutput: {
        hookEventName: "PreToolUse",
        permissionDecision: "allow",
        permissionDecisionReason: ("PR REVIEW GUARD: code-review 자동 실행이 실패했습니다 (exit " + $code + "). 리뷰 없이 PR 생성을 진행합니다. 로그: " + $log)
      }
    }'
  exit 0
fi

RESULT_TEXT=$(echo "$RAW" | jq -r '.result // "결과 파싱 실패 — 로그 파일을 확인하세요."')

jq -n --arg log "$REVIEW_LOG" --arg result "$RESULT_TEXT" '
  {
    hookSpecificOutput: {
      hookEventName: "PreToolUse",
      permissionDecision: "allow",
      permissionDecisionReason: ("PR REVIEW GUARD: PR 생성 전 code-review를 자동 실행했습니다.\n\n" + $result + "\n\n(전체 로그: " + $log + ")")
    }
  }'
exit 0
