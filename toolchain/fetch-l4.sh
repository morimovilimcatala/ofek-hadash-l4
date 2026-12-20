#!/usr/bin/env bash
# Install the `l4` CLI at toolchain/L4_COMMIT from Legalese's shelf of
# standalone builds from l4-ide `unstable` (MMS-558). The release is the one
# toolchain/L4_SHELF names; the archive is checked against the sha256 pinned
# there and its BUILD-INFO.txt against the pin. Any mismatch stops the
# install: there is no fallback to another build.
# Native on linux-x64 and darwin-arm64, in seconds.
#
# Where the archive comes from, first that answers (MMS-918: the shelf was
# renamed on 19.12.2026 and every CI run 404'd until GitHub's redirect took):
#   1. the cache (~/.cache/l4-shelf, which CI restores by L4_SHELF's hash);
#   2. this repository's own release l4-<tag>, which
#      .github/workflows/l4-mirror.yml copies from the shelf at each pin;
#   3. the shelf, legalese/l4-ide-unstable-releases (formerly
#      legalese/prereleases, the name its redirect still answers to).
# Every source is held to the same sha256, so where it came from changes
# nothing about what is installed.
#
#   toolchain/fetch-l4.sh [DEST]     # installs to DEST (default ~/.local/bin/l4)
#
# toolchain/build-l4.sh builds the same commit from source (30-60 min cold);
# it stays for a commit the shelf has no release for (measure-compiler.yml).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
commit="$(cat "$here/L4_COMMIT")"
dest="${1:-$HOME/.local/bin/l4}"
shelf="$here/L4_SHELF"

field() { awk -v k="$1" '$1 == k { print $2 }' "$shelf"; }
die() { echo "fetch-l4: $*" >&2; exit 1; }

tag="$(field tag)"
[ -n "$tag" ] || die "no tag in $shelf"
case "$tag" in
  unstable-????????-"${commit:0:7}"|unstable-????????-"${commit:0:7}"-*) ;;
  *) die "$shelf names $tag, which is not a build of L4_COMMIT ${commit:0:7}" ;;
esac

case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) platform=linux-x64 ;;
  Darwin-arm64) platform=darwin-arm64 ;;
  *) die "no shelf build for $(uname -s)-$(uname -m); use toolchain/build-l4.sh" ;;
esac
want="$(field "$platform")"
[ -n "$want" ] || die "$shelf pins no sha256 for $platform"

name="l4-$tag-$platform"
cache="${XDG_CACHE_HOME:-$HOME/.cache}/l4-shelf"
archive="$cache/$name.tar.gz"
mkdir -p "$cache"
sha() { if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }
sources=(
  "https://github.com/morimovilimcatala/ofek-hadash-l4/releases/download/l4-$tag/$name.tar.gz"
  "https://github.com/legalese/l4-ide-unstable-releases/releases/download/$tag/$name.tar.gz"
  "https://github.com/legalese/prereleases/releases/download/$tag/$name.tar.gz"
)
if [ ! -f "$archive" ] || [ "$(sha "$archive")" != "$want" ]; then
  rm -f "$archive"
  for url in "${sources[@]}"; do
    if curl -fsSL --retry 4 -o "$archive.part" "$url" 2>/dev/null \
       && [ "$(sha "$archive.part")" = "$want" ]; then
      mv "$archive.part" "$archive"
      echo "fetch-l4: $name.tar.gz from $url"
      break
    fi
    echo "fetch-l4: no $name.tar.gz with the pinned sha256 at $url" >&2
    rm -f "$archive.part"
  done
  [ -f "$archive" ] || die "no source has $name.tar.gz with sha256 $want"
fi
got="$(sha "$archive")"
[ "$got" = "$want" ] || die "$name.tar.gz has sha256 $got, $shelf pins $want"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
tar -xzf "$archive" -C "$work"
built="$(awk '$1 == "commit" { print $2 }' "$work/$name/BUILD-INFO.txt")"
[ "$built" = "$commit" ] || die "$name was built from $built, not L4_COMMIT $commit"

mkdir -p "$(dirname "$dest")"
cp "$work/$name/l4" "$dest"
chmod +x "$dest"
# l4 resolves IMPORT prelude from disk, not from the binary: install the
# libraries the archive carries, built at the same commit, where l4 looks
libs="${XDG_DATA_HOME:-$HOME/.local/share}/jl4/libraries"
mkdir -p "$libs"
cp "$work/$name/libraries/"*.l4 "$libs/"
"$dest" --help | head -1
echo "installed $dest from the shelf release $tag ($platform)"
