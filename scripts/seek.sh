#!/usr/bin/env bash
# usage: scripts/seek.sh TOOL FILE...   seeks to and around the keyframes of every track.
tool=$1; shift
one() {
    said=$(timeout 60 "$1" seek "$2" 2>&1)
    [ "$said" = done ] || { echo "$2: $said" | head -3; false; }
}
export -f one
printf '%s\0' "$@" | xargs -0 -P 4 -I{} bash -c 'one "$0" "$1"' "$tool" {} || exit 1
echo "seek: $# files good"
