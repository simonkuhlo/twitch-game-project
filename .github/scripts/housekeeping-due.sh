#!/usr/bin/env bash
# Opens, updates or closes the "Housekeeping due" issue.
# Explained in docs/housekeeping/README.md#when-it-is-due.
#
# Counts the issues closed as completed since the commit of the newest housekeeping/* tag,
# leaving out goals, ideas and housekeeping issues: tasks and instructions are the work done.
# At THRESHOLD or more, a "Housekeeping due" issue is opened (or its list updated); below it
# (after a new tag), an open one is closed.
#
# Env: REPO (owner/name), THRESHOLD (number), DRY_RUN=1 to only print.
# Needs: git with tags fetched, gh authenticated (GH_TOKEN in Actions).
set -euo pipefail

: "${REPO:?}" "${THRESHOLD:?}"
TITLE="Housekeeping due"

tag=$(git for-each-ref 'refs/tags/housekeeping/*' --sort=-creatordate --count=1 --format='%(refname:short)')
if [[ -z "$tag" ]]; then
  echo "No housekeeping/* tag: nothing to count from." >&2
  exit 0
fi
# GitHub closes the issues of a pull request a few seconds after its merge commit. If that is the
# tagged commit, they belong to the checked work, so counting starts a little later.
GRACE_SECONDS=120
since=$(date -u -d "@$(($(git log -1 --format=%ct "$tag^{commit}") + GRACE_SECONDS))" +%Y-%m-%dT%H:%M:%SZ)

closed=$(gh issue list --repo "$REPO" --state closed --limit 500 \
  --search "closed:>$since reason:completed -label:goal -label:idea -label:housekeeping" \
  --json number,title --jq '.[] | "- #\(.number) \(.title)"')
count=$(grep -c . <<<"$closed" || true)

existing=$(gh issue list --repo "$REPO" --state open --label housekeeping \
  --search "in:title \"$TITLE\"" --json number,title \
  --jq "map(select(.title == \"$TITLE\")) | .[0].number // empty")

echo "Since $tag ($since): $count closed, threshold $THRESHOLD, open due issue: ${existing:-none}"

body="$count issues were closed as completed since the last housekeeping session (\`$tag\`, $since); the threshold is $THRESHOLD.

Run the \`housekeeping\` skill ([process](https://github.com/$REPO/blob/main/docs/housekeeping/README.md)). This issue closes by itself when the session pushes its \`housekeeping/YYYY-MM-DD\` tag.

$closed"

run() { if [[ "${DRY_RUN:-}" == 1 ]]; then echo "DRY_RUN: $*"; else "$@"; fi; }

if (( count >= THRESHOLD )); then
  if [[ -n "$existing" ]]; then
    run gh issue edit "$existing" --repo "$REPO" --body "$body"
  else
    run gh issue create --repo "$REPO" --title "$TITLE" --label housekeeping --body "$body"
  fi
elif [[ -n "$existing" ]]; then
  run gh issue close "$existing" --repo "$REPO" --reason completed \
    --comment "Housekeeping ran (\`$tag\`); $count issues closed since, below the threshold of $THRESHOLD."
fi
