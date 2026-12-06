#!/usr/bin/env bash
# One 0.1.x GitHub release per push to main, see README.md "Releases".
set -euo pipefail

head=${AFTER:?}
prefix=0.1.

if [[ -n $(git tag --points-at "$head" -l "$prefix*") ]]; then
    echo "$head is already released"
    exit 0
fi
# -nover or --nover (like --urgent), as its own word
if [[ $(git log -1 --format=%B "$head") =~ (^|[[:space:]])--?nover([[:space:]]|$) ]]; then
    echo "$head has -nover, not released"
    exit 0
fi

last=-1
for tag in $(git tag -l "$prefix*"); do
    n=${tag#"$prefix"}
    if [[ $n =~ ^[0-9]+$ ]] && (( n > last )); then
        last=$n
    fi
done
tag=$prefix$((last + 1))

# The notes list every change since 0.1.0, newest release first, each under its
# version: this release's commits (a push of several, and any skipped with
# -nover), then each earlier 0.1.x release's. The first release, or one after a
# force push dropped the last, lists just the head. -nover and --urgent are
# left out of the subjects.
commits() {
    git log --first-parent --reverse --format='- %s (%h)' "$@" \
        | sed -E 's/( --urgent| --?nover)+ \(([0-9a-f]+)\)$/ (\2)/'
}
{
    echo "### $tag"
    if (( last >= 0 )) && git merge-base --is-ancestor "$prefix$last" "$head"; then
        commits "$prefix$last..$head"
        for (( n = last; n >= 1; n-- )); do
            if git rev-parse -q --verify "refs/tags/$prefix$((n - 1))" >/dev/null; then
                printf '\n### %s\n' "$prefix$n"
                commits "$prefix$((n - 1))..$prefix$n"
            fi
        done
    else
        commits -1 "$head"
    fi
} | gh release create "$tag" --target "$head" --title "$tag" --notes-file -
