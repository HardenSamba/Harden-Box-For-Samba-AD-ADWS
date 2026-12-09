# Releases and the APT archive

A release is cut by hand and tested on a controller before it is published.
Publishing it puts the very package it carries into a signed APT archive, from
which controllers install and upgrade with `apt` (installation:
[02-installation.md § 3](02-installation.md#3-the-debian-package-recommended)).

## 1. Cutting a release

1. **The version**, in four files: `version:` in `MODULE.yaml`, `__version__`
   in `samba_adws/__init__.py`, the `.TH` line of `debian/samba-adws.1`, and a
   new `debian/changelog` entry. [`tests/test_packaging.py`](../tests/test_packaging.py) checks that the
   changelog and the manifest agree.
2. **The release commit**, `Release X.Y.Z`, and an annotated tag `vX.Y.Z` on it,
   both pushed. The tag is the form the archive accepts: three numbers, no
   Debian revision. The commit must contain `.github/workflows/release.yml`: on
   a branch forked from `main` before the workflow was merged, merge `main` into
   the branch first, or the release will start nothing (§ 2). The commit
   reaches `main` through a pull request merged as a merge commit, not a
   squash, so that the tag stays in `main`'s history.

   ```bash
   git push origin <branch> v<version>
   ```
3. **The package**, built from that commit and checked:

   ```bash
   dpkg-buildpackage -us -uc -b
   lintian --fail-on error,warning ../samba-adws_<version>_all.deb
   ```

4. **A draft release** with that package attached, and notes that end with a
   `Checksum` section giving the line `sha256sum` prints for it, the file name
   without a directory:

   ```bash
   (cd .. && sha256sum samba-adws_<version>_all.deb)     # goes into the notes, as printed
   gh release create v<version> --draft --verify-tag --notes-file notes.md ../samba-adws_<version>_all.deb
   ```

5. **The owner** installs the draft's package on a controller, publishes the
   release, and approves the `release` run that appears in the Actions tab. If
   no run appears, the tagged commit lacks the workflow: run it by hand (§ 2).

## 2. Publishing into the archive

A release that becomes final, published or turned from a prerelease into a
release, starts [`.github/workflows/release.yml`](../.github/workflows/release.yml),
from the workflow at the release's tag. Its one job runs in the `release`
environment, so it waits for the owner's approval. Then it:

1. downloads the release's package with [`tools/release/fetch_release_deb.sh`](../tools/release/fetch_release_deb.sh),
   which refuses it unless the release is published and final (not a draft,
   not a prerelease), carries exactly one `.deb`, named
   `samba-adws_X.Y.Z_all.deb` after the tag, whose control file says
   `samba-adws`, `X.Y.Z` and `all`, and whose sha256 the notes give on a line
   of their own;
2. runs `lintian --fail-on error` on it;
3. adds it to `pool/main/s/samba-adws/` on the `gh-pages` branch. A version
   already published keeps its bytes: the same file again changes nothing, and
   another file under the same version stops the run, since a second binary
   under one version is a Hash Sum mismatch on every client that cached the
   first;
4. regenerates and signs the indexes of the `bookworm` and `trixie` suites
   with [`tools/release/apt_publish.sh`](../tools/release/apt_publish.sh), publishes the public key beside them
   as `hardensamba-samba-adws.gpg`, and verifies every `InRelease` with that
   public key alone;
5. pushes the branch, and asks GitHub Pages to serve it.

The archive therefore serves the bytes the owner tested, never a second build of
the same version, and the checksum in the release notes holds for what `apt`
downloads. Pages caps a site at 1 GB and caches for ten minutes, so a new
version can take that long to appear.

A release whose tagged commit does not contain `.github/workflows/release.yml`
starts nothing, and no run or error shows it: a release made before the
workflow existed, or one tagged on a branch forked before it reached `main`.
Publish it by hand, from `main`:

```bash
gh workflow run release.yml --repo HardenSamba/Harden-Box-For-Samba-AD-ADWS --ref main -f tag=v<version>
```

The same command publishes an older release next to the current one. `apt`
installs the highest version it finds, so that changes nothing for a controller
that upgrades. Runs wait for approval one after the other, in the order they
were started, and none is dropped while it waits; a run rejected or cancelled
published nothing, and running it again is enough, since the indexes are rebuilt
from the pool.

## 3. Setting the archive up

Once, after the workflow reached `main`, the owner runs on a machine where `gh`
is logged in with the repository's admin rights:

```bash
sh tools/release/make_apt_signing_key.sh [v<version>]
```

It skips each step already done:

1. **The `release` environment.** Every job waits for the approval of whoever
   runs the script, and only version tags (a published release) and `main` (a
   run by hand) may deploy to it. GitHub lets repository administrators bypass
   that approval unless *Allow administrators to bypass configured protection
   rules* is unticked in the environment's settings; untick it once, by hand,
   since the REST API documents no field for it.
2. **The `gh-pages` branch**, started with the archive's index page.
3. **GitHub Pages**, serving that branch.
4. **The signing key.** It is made in a temporary directory and stored only as
   the environment's secret `APT_SIGNING_KEY`, unless one is stored already:
   the script never makes a second key. It prints the fingerprint, which then
   goes into [02-installation.md § 3](02-installation.md#3-the-debian-package-recommended)
   so that a controller can check the key it fetched. The key is valid for five
   years, and its private half exists only in the secret, which GitHub never
   returns: it can be neither backed up nor extended. Before it expires, delete
   the secret, run the script again, put the new fingerprint into
   02-installation.md, and every controller fetches the new public key.
5. **A run of the workflow** for the tag given, by default the latest release.
   Its deployment waits for approval on the run's page.

| Secret | What | How |
|---|---|---|
| `APT_SIGNING_KEY` | the private key that signs the archive, in the `release` environment; required | `tools/release/make_apt_signing_key.sh` |

The script refuses to run while a repository-level `APT_SIGNING_KEY` exists,
which every writer could read, and stops when it cannot tell whether a secret
exists. It keeps the environment's key when there is one: clients trust the
public half, so replacing the key means every controller fetches it again, and
doing that is a deliberate `gh secret delete` first.

This archive uses the layout of samba-powershell's,
`pool/main/<initial>/<source>/`, with its own key and its own address. Moving
both to the ecosystem's own archive later changes the client's source line and
nothing else.

## 4. What CI checks

The `archive` job of `.github/workflows/ci.yml` builds the package on every
change, in a `debian:stable` container. [`tests/package/test_apt_archive.sh`](../tests/package/test_apt_archive.sh) then publishes it with
`tools/release/apt_publish.sh` into an archive signed by a throwaway key, and
checks three things in that same container, where the build left python3
but none of the package's other dependencies:

- `apt` refuses a tampered `InRelease`;
- `apt` installs the package from the archive, and resolves its dependencies;
- `samba-adws --version` is the version the manifest declares.

CI never runs the release workflow: it runs when a release becomes final, or
by hand from `main` (§ 2 and § 3, step 5), and either way waits for the
owner's approval in the `release` environment.
