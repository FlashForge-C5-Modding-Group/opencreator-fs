#!/usr/bin/env bash
# One 0.1.x GitHub release per push to main, see README.md "Releases".
set -euo pipefail

head=${AFTER:?}
prefix=0.1.

if [[ -n $(git tag --points-at "$head" -l "$prefix*") ]]; then
    echo "$head is already released"
    exit 0
fi
if [[ $(git log -1 --format=%B "$head") =~ (^|[[:space:]])-nover([[:space:]]|$) ]]; then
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

# The notes list every commit since the previous release, oldest first, so a
# push of several commits (and any skipped with -nover) shows up in one. The
# first release, or one after a force push dropped the last, lists just the head.
if (( last >= 0 )) && git merge-base --is-ancestor "$prefix$last" "$head"; then
    range=("$prefix$last..$head")
else
    range=(-1 "$head")
fi
git log --first-parent --reverse --format='- %s (%h)' "${range[@]}" \
    | gh release create "$tag" --target "$head" --title "$tag" --notes-file -
