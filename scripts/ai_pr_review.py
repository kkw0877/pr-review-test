"""Posts an AI-generated review + risk score comment on a GitHub PR using OpenAI."""

import json
import os
import re

import requests
from openai import OpenAI

GITHUB_API = "https://api.github.com"
MAX_DIFF_CHARS = 30000
COMMENT_MARKER = "<!-- ai-pr-review-bot -->"

SECURITY_PATTERN = re.compile(
    r"(auth|permission|secret|credential|password|\.env|security|crypto|jwt|oauth|token)", re.I
)
MIGRATION_PATTERN = re.compile(
    r"(migrations?/|migrate|schema\.sql|alembic|liquibase|db/migrate)", re.I
)
TEST_PATTERN = re.compile(r"(test|spec)", re.I)

RISK_LEVELS = [(30, "🟢 Low"), (60, "🟡 Medium"), (101, "🔴 High")]


def github_headers(token):
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def fetch_pr_files(repo, pr_number, headers):
    files = []
    page = 1
    while True:
        resp = requests.get(
            f"{GITHUB_API}/repos/{repo}/pulls/{pr_number}/files",
            headers=headers,
            params={"per_page": 100, "page": page},
        )
        resp.raise_for_status()
        batch = resp.json()
        if not batch:
            break
        files.extend(batch)
        page += 1
    return files


def fetch_pr_meta(repo, pr_number, headers):
    resp = requests.get(f"{GITHUB_API}/repos/{repo}/pulls/{pr_number}", headers=headers)
    resp.raise_for_status()
    return resp.json()


def compute_scope_score(files):
    total_lines = sum(f.get("additions", 0) + f.get("deletions", 0) for f in files)
    ratio = max(len(files) / 50, total_lines / 2000)
    return round(min(20, 20 * ratio)), total_lines


def build_diff_text(files):
    parts = []
    for f in files:
        patch = f.get("patch")
        if not patch:
            continue
        parts.append(f"--- {f['filename']} ({f['status']}, +{f['additions']}/-{f['deletions']}) ---\n{patch}")
    text = "\n\n".join(parts)
    truncated = len(text) > MAX_DIFF_CHARS
    return (text[:MAX_DIFF_CHARS] + "\n... (truncated)") if truncated else text, truncated


def build_hints(files):
    filenames = [f["filename"] for f in files]
    security_hits = [n for n in filenames if SECURITY_PATTERN.search(n)]
    migration_hits = [n for n in filenames if MIGRATION_PATTERN.search(n)]
    test_files = [n for n in filenames if TEST_PATTERN.search(n)]
    source_files = [n for n in filenames if n not in test_files]
    return {
        "security_sensitive_files": security_hits,
        "migration_related_files": migration_hits,
        "changed_test_files": test_files,
        "changed_source_files": source_files,
    }


def call_openai(client, model, pr_title, pr_body, diff_text, truncated, hints):
    system_prompt = """You are a senior code reviewer assessing GitHub pull requests.
Score the PR on four risk axes and write a concise review. Respond ONLY with a JSON object
matching this exact schema:

{
  "security_score": <0-30 int>,
  "security_reasoning": "<1-2 sentences>",
  "breaking_score": <0-20 int>,
  "breaking_reasoning": "<1-2 sentences>",
  "test_score": <0-15 int>,
  "test_reasoning": "<1-2 sentences>",
  "migration_score": <0-15 int>,
  "migration_reasoning": "<1-2 sentences>",
  "summary": "<2-4 sentence overall review>",
  "key_findings": ["<finding 1>", "<finding 2>", ...]
}

Scoring guide:
- security_score (0-30): auth/permissions/secrets/encryption changes, new external input paths,
  known-vulnerable dependency bumps. Higher = riskier. A single leaked-once security hole justifies
  the highest weight of all axes.
- breaking_score (0-20): public API signature changes, DB schema changes, added/removed env vars,
  missing deprecation markers. Higher = more likely to break existing consumers.
- test_score (0-15): higher score means WORSE test coverage (new code lacking tests, existing tests
  removed, apparent coverage drop). 0 means well-tested.
- migration_score (0-15): DB migrations, data backfills, environment/config changes bundled in the
  PR (hard to roll back). Higher = riskier migration.

Use the provided filename hints to ground your judgment, but read the actual diff for nuance."""

    user_prompt = f"""PR title: {pr_title}
PR description: {pr_body or "(none)"}

Filename hints (regex-matched, not exhaustive):
{json.dumps(hints, indent=2)}

Diff{" (truncated)" if truncated else ""}:
{diff_text or "(no textual diff available)"}"""

    resp = client.chat.completions.create(
        model=model,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    )
    return json.loads(resp.choices[0].message.content)


def risk_level_label(total_score):
    for threshold, label in RISK_LEVELS:
        if total_score < threshold:
            return label
    return RISK_LEVELS[-1][1]


def format_comment(scope_score, total_lines, review, total_score, truncated):
    level = risk_level_label(total_score)
    findings = "\n".join(f"- {item}" for item in review.get("key_findings", [])) or "- (none)"
    return f"""{COMMENT_MARKER}
## 🤖 AI PR Review — Risk Score: {total_score}/100 ({level})

| Axis | Score | Notes |
|---|---|---|
| Security | {review['security_score']}/30 | {review['security_reasoning']} |
| Scope | {scope_score}/20 | changed lines: {total_lines} |
| Breaking change | {review['breaking_score']}/20 | {review['breaking_reasoning']} |
| Test coverage | {review['test_score']}/15 | {review['test_reasoning']} |
| Migration | {review['migration_score']}/15 | {review['migration_reasoning']} |

### Summary
{review['summary']}

### Key findings
{findings}

{"> Note: diff was truncated for length; review may be incomplete." if truncated else ""}
*Automated review — please verify before relying on it.*"""


def post_or_update_comment(repo, pr_number, headers, body):
    resp = requests.get(f"{GITHUB_API}/repos/{repo}/issues/{pr_number}/comments", headers=headers)
    resp.raise_for_status()
    existing = next((c for c in resp.json() if COMMENT_MARKER in c.get("body", "")), None)

    if existing:
        resp = requests.patch(
            f"{GITHUB_API}/repos/{repo}/issues/comments/{existing['id']}",
            headers=headers,
            json={"body": body},
        )
    else:
        resp = requests.post(
            f"{GITHUB_API}/repos/{repo}/issues/{pr_number}/comments",
            headers=headers,
            json={"body": body},
        )
    resp.raise_for_status()


def main():
    repo = os.environ["REPO"]
    pr_number = os.environ["PR_NUMBER"]
    github_token = os.environ["GITHUB_TOKEN"]
    openai_model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")

    headers = github_headers(github_token)
    files = fetch_pr_files(repo, pr_number, headers)
    pr_meta = fetch_pr_meta(repo, pr_number, headers)

    scope_score, total_lines = compute_scope_score(files)
    diff_text, truncated = build_diff_text(files)
    hints = build_hints(files)

    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    review = call_openai(client, openai_model, pr_meta["title"], pr_meta.get("body"), diff_text, truncated, hints)

    total_score = min(
        100,
        scope_score
        + review["security_score"]
        + review["breaking_score"]
        + review["test_score"]
        + review["migration_score"],
    )

    comment = format_comment(scope_score, total_lines, review, total_score, truncated)
    post_or_update_comment(repo, pr_number, headers, comment)


if __name__ == "__main__":
    main()
