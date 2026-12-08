#!/usr/bin/env bash
# Wait for an artifact of this workflow run and unpack it, so a job can do its slow set-up
# (download and boot an emulator) while the job that makes the artifact is still building.
# Used by build.yml; needs GH_TOKEN with actions: read.
#   wait_for_artifact.sh <artifact> <out-dir> <job that uploads it> [timeout in seconds]
set -euo pipefail
name="$1"; out="$2"; job="$3"; limit="${4:-2400}"
run="repos/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID"
start=$SECONDS
late=0
while :; do
  id=$(gh api "$run/artifacts?name=$name" --jq '.artifacts[0].id // empty' 2>/dev/null || true)
  [ -n "$id" ] && break
  state=$(gh api "$run/jobs?per_page=100" \
            --jq ".jobs[] | select(.name == \"$job\") | \"\(.status) \(.conclusion)\"" 2>/dev/null || true)
  case "$state" in
    "completed success")
      # Uploaded just now: the artifact list catches up within a few polls.
      late=$((late + 1))
      if [ "$late" -gt 8 ]; then echo "::error::$job succeeded but $name never appeared"; exit 1; fi ;;
    completed*)
      echo "::error::$job finished without $name ($state)"; exit 1 ;;
  esac
  if [ $((SECONDS - start)) -ge "$limit" ]; then
    echo "::error::no $name after $limit s"; exit 1
  fi
  sleep 10
done
echo "$name is ready after $((SECONDS - start)) s"
mkdir -p "$out"
for attempt in 1 2 3; do
  if gh api "repos/$GITHUB_REPOSITORY/actions/artifacts/$id/zip" > "$RUNNER_TEMP/$name.zip" \
       && unzip -o -q "$RUNNER_TEMP/$name.zip" -d "$out"; then
    rm -f "$RUNNER_TEMP/$name.zip"
    exit 0
  fi
  echo "::warning::downloading $name failed (attempt $attempt)"
  sleep $((attempt * 10))
done
exit 1
