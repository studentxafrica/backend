#!/usr/bin/env bash
# Prints the version to release a commit as: vMAJOR.MINOR.PATCH.
#
#   .github/scripts/next-version.sh [commit]
#
# - A commit that already has a version keeps it, so re-running a deploy
#   doesn't make a new release.
# - The first release is v1.0.0.
# - After that, the last release goes up one patch (v1.4.2 -> v1.4.3), unless a
#   pull request merged since then is labelled "feature" (v1.5.0) or
#   "breaking" (v2.0.0).
#
# Needs the full history with tags, and gh able to read pull requests
# (GH_TOKEN in GitHub Actions).
set -euo pipefail

commit="${1:-HEAD}"

releases() { grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sort -V || true; }

existing=$(git tag --points-at "$commit" | releases | tail -1)
if [ -n "$existing" ]; then
  echo "$existing"
  exit 0
fi

last=$(git tag --merged "$commit" | releases | tail -1)
if [ -z "$last" ]; then
  echo "v1.0.0"
  exit 0
fi

# Pull requests merged since the last release, from their merge commits
# ("Merge pull request #12 ...") or squashed commits ("... (#12)").
prs=$(git log --format=%s "$last..$commit" \
  | sed -nE 's/^Merge pull request #([0-9]+) .*/\1/p; s/.* \(#([0-9]+)\)$/\1/p' | sort -un)

bump=patch
for pr in $prs; do
  labels=$(gh pr view "$pr" ${GITHUB_REPOSITORY:+--repo "$GITHUB_REPOSITORY"} --json labels --jq '.labels[].name')
  if grep -qx breaking <<< "$labels"; then
    bump=major
    break
  fi
  if grep -qx feature <<< "$labels"; then
    bump=minor
  fi
done

IFS=. read -r major minor patch <<< "${last#v}"
case "$bump" in
  major) echo "v$((major + 1)).0.0" ;;
  minor) echo "v$major.$((minor + 1)).0" ;;
  *) echo "v$major.$minor.$((patch + 1))" ;;
esac
