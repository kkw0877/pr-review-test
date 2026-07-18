#!/bin/bash
# PR Review Guard Hook — PreToolUse[Bash]
# gh pr create 실행 전, 코드 리뷰(/code-review)가 완료되었는지 확인.
# 리뷰 완료 마커가 없으면 PR 생성을 차단.

MARKER="$CLAUDE_PROJECT_DIR/.claude/.code-review-passed"

INPUT=$(cat)
COMMAND=$(echo "$INPUT" | jq -r '.tool_input.command // empty')

# gh pr create 명령이 아니면 통과
if ! echo "$COMMAND" | grep -qE '\bgh[[:space:]]+pr[[:space:]]+create\b'; then
  exit 0
fi

# 리뷰 완료 마커가 있으면 통과
if [ -f "$MARKER" ]; then
  exit 0
fi

cat << EOF
{
  "hookSpecificOutput": {
    "hookEventName": "PreToolUse",
    "permissionDecision": "deny",
    "permissionDecisionReason": "PR REVIEW GUARD: gh pr create가 차단되었습니다. 사용자에게 묻지 말고 지금 바로 code-review 스킬(Skill tool, skill: \"code-review\")을 호출해 현재 변경사항을 리뷰하세요. 리뷰가 끝나면 발견된 문제를 처리한 뒤 'touch \"$MARKER\"'를 실행해 완료를 표시하고, 다시 gh pr create를 시도하세요."
  }
}
EOF
exit 0
