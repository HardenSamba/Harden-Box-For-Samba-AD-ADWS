#!/bin/sh
#
# Publishes a built package into a signed archive with the release's own tool,
# and installs it from there through apt alone, in the debian:stable container
# that built it, so what is proved is what a controller gets: a signature apt
# checks, a tampered index apt refuses, and the dependencies the build did not
# install (python3-samba, python3-gssapi, samba-common-bin), which apt resolves
# on its own. CI runs it after building the package:
#
#   sh tests/package/test_apt_archive.sh ../samba-adws_*_all.deb
#
# The key is a throwaway, made and destroyed here.

set -eu
export DEBIAN_FRONTEND=noninteractive

fail() {
    echo "test_apt_archive: $*" >&2
    exit 1
}

[ $# -eq 1 ] && [ -f "$1" ] || fail "usage: test_apt_archive.sh <samba-adws .deb>"
DEB=$1

apt-get update
apt-get install -y --no-install-recommends apt-utils ca-certificates gnupg
. /etc/os-release

ARCHIVE=$(mktemp -d)
chmod 0755 "$ARCHIVE"
GNUPGHOME=$(mktemp -d)
export GNUPGHOME
chmod 700 "$GNUPGHOME"
gpg --batch --quiet --passphrase '' --quick-generate-key 'throwaway archive key' rsa3072 sign 1d
KEY=$(gpg --list-secret-keys --with-colons | awk -F: '/^fpr:/ { print $10; exit }')
# The key is written the documented way, under the strictest umask a hardened
# system uses, because apt reads it as the unprivileged user _apt.
(umask 077; gpg --export "$KEY" | install -m 0644 /dev/stdin "$ARCHIVE/key.gpg")

mkdir -p "$ARCHIVE/pool/main/s/samba-adws"
cp "$DEB" "$ARCHIVE/pool/main/s/samba-adws/"
sh tools/release/apt_publish.sh "$ARCHIVE" "$KEY"
chmod -R a+rX "$ARCHIVE"
[ -f "$ARCHIVE/dists/$VERSION_CODENAME/InRelease" ] \
    || fail "the archive serves no $VERSION_CODENAME suite; add it to tools/release/apt_publish.sh"

SOURCE=/etc/apt/sources.list.d/samba-adws.list
echo "deb [signed-by=$ARCHIVE/key.gpg] file:$ARCHIVE $VERSION_CODENAME main" > "$SOURCE"

# A signature that does not verify must stop apt from reading the archive.
cp "$ARCHIVE/dists/$VERSION_CODENAME/InRelease" /tmp/InRelease.good
sed -i 's/^Origin: HardenSamba/Origin: Tampered/' "$ARCHIVE/dists/$VERSION_CODENAME/InRelease"
if apt-get update 2>&1 | tee /tmp/tampered.log | grep -q 'NO_PUBKEY\|BADSIG\|not signed\|is not valid'; then
    echo "tampered archive refused"
else
    cat /tmp/tampered.log
    fail "apt accepted a tampered InRelease"
fi
cp /tmp/InRelease.good "$ARCHIVE/dists/$VERSION_CODENAME/InRelease"

apt-get update
apt-get install -y --no-install-recommends samba-adws

for package in samba-adws python3-samba python3-gssapi samba-common-bin; do
    dpkg -s "$package" >/dev/null 2>&1 || fail "$package is not installed"
done
declared=$(sed -n 's/^version: *//p' MODULE.yaml)
[ "$(samba-adws --version)" = "samba-adws $declared" ] || fail "samba-adws --version is not $declared"

apt-get purge -y samba-adws
rm -rf "$ARCHIVE" "$GNUPGHOME" "$SOURCE"
echo "Installation from the signed archive passed."
