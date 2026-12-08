#!/bin/sh
#
# Downloads the package attached to a published release, and refuses it unless
# it is the one the release names:
#
#   sh tools/release/fetch_release_deb.sh <tag> <directory>
#
# The archive serves the bytes the owner tested and published, not a second
# build of the same version: a version with two binaries is a Hash Sum mismatch
# on every client that cached the other. So the package must be the release's
# only .deb, named samba-adws_<version>_all.deb after the tag, say that version
# in its control file, and have its sha256 in the release notes on a line of
# its own, as sha256sum prints it. Drafts and prereleases are refused.
#
# It needs gh, logged in or given GH_TOKEN; the repository is $GITHUB_REPOSITORY
# when set, as in the release workflow.

set -eu

REPOSITORY=${GITHUB_REPOSITORY:-HardenSamba/Harden-Box-For-Samba-AD-ADWS}
TAG=${1:?usage: fetch_release_deb.sh <tag> <directory>}
DEST=${2:?usage: fetch_release_deb.sh <tag> <directory>}

fail() {
    echo "fetch_release_deb: $*" >&2
    exit 1
}

VERSION=${TAG#v}
printf '%s\n' "$VERSION" | grep -Eqx '[0-9]+\.[0-9]+\.[0-9]+' \
    || fail "$TAG is not a release tag of the form vX.Y.Z."
NAME="samba-adws_${VERSION}_all.deb"

STATE=$(gh release view "$TAG" --repo "$REPOSITORY" --json isDraft,isPrerelease \
    --jq '"draft=\(.isDraft) prerelease=\(.isPrerelease)"') \
    || fail "no release $TAG in $REPOSITORY."
[ "$STATE" = 'draft=false prerelease=false' ] \
    || fail "release $TAG is not a published final release ($STATE)."

DEBS=$(gh release view "$TAG" --repo "$REPOSITORY" --json assets \
    --jq '[.assets[].name | select(endswith(".deb"))] | join(" ")')
[ "$DEBS" = "$NAME" ] || fail "release $TAG must carry exactly $NAME; it carries: ${DEBS:-no .deb}."

mkdir -p "$DEST"
rm -f "$DEST/$NAME"
gh release download "$TAG" --repo "$REPOSITORY" --pattern "$NAME" --dir "$DEST"
DEB="$DEST/$NAME"

for field in Package=samba-adws Version="$VERSION" Architecture=all; do
    found=$(dpkg-deb --field "$DEB" "${field%%=*}")
    [ "$found" = "${field#*=}" ] || fail "$NAME says ${field%%=*}: $found, not ${field#*=}."
done

SUM=$(sha256sum "$DEB" | cut -d' ' -f1)
gh release view "$TAG" --repo "$REPOSITORY" --json body --jq .body | tr -d '\r' \
    | grep -qxF "$SUM  $NAME" \
    || fail "the notes of $TAG do not give '$SUM  $NAME'; the attached file is not the one they describe."

echo "$DEB $SUM"
