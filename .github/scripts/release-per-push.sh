#!/usr/bin/env bash
# A 0.3.x GitHub release for a push to main that asks for one, see README.md "Releases".
set -euo pipefail

head=${AFTER:?}
prefix=0.3.
before=0.2.          # the numbers 0.3.0 follows

if [[ -n $(git tag --points-at "$head" -l "$prefix*") ]]; then
    echo "$head is already released"
    exit 0
fi
# -newver or --newver, as its own word
if ! [[ $(git log -1 --format=%B "$head") =~ (^|[[:space:]])--?newver([[:space:]]|$) ]]; then
    echo "$head has no -newver, not released"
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
# the newest release of the numbers before, for the changes in 0.2.0
base=$(git tag -l "$before*" | grep -E "^${before//./\\.}[0-9]+$" | sort -t. -k3 -n | tail -n 1)

# The notes list every change since 0.2.x, newest release first, each under its
# version: every commit since the last release, then each earlier 0.3.x
# release's. One after a force push dropped the last lists just the head.
# -newver and --urgent are left out of the subjects, and so is the -nover of
# commits up to January 2027, when a push made a release unless it had that.
commits() {
    git log --first-parent --reverse --format='- %s (%h)' "$@" \
        | sed -E 's/( --urgent| --?newver| --?nover)+ \(([0-9a-f]+)\)$/ (\2)/'
}
{
    if (( last < 0 )); then
        echo "OpenCreator Public Beta 3. What it brings, and what to do after updating:"
        echo "https://opencreatorcfw.github.io/beta-3/"
        echo
    fi
    echo "### $tag"
    if (( last < 0 )) && [[ -n $base ]]; then
        commits "$base..$head"
    elif (( last >= 0 )) && git merge-base --is-ancestor "$prefix$last" "$head"; then
        commits "$prefix$last..$head"
        for (( n = last; n >= 1; n-- )); do
            if git rev-parse -q --verify "refs/tags/$prefix$((n - 1))" >/dev/null; then
                printf '\n### %s\n' "$prefix$n"
                commits "$prefix$((n - 1))..$prefix$n"
            fi
        done
        if [[ -n $base ]] && git rev-parse -q --verify "refs/tags/${prefix}0" >/dev/null; then
            printf '\n### %s\n' "${prefix}0"
            commits "$base..${prefix}0"
        fi
    else
        commits -1 "$head"
    fi
} | gh release create "$tag" --target "$head" --title "$tag" --notes-file -
