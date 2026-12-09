"""The release's shell tools parse, and agree on the archive they build and document."""

import subprocess
from pathlib import Path
from typing import List

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS: List[str] = [
    "tools/release/apt_publish.sh",
    "tools/release/fetch_release_deb.sh",
    "tools/release/make_apt_signing_key.sh",
    "tests/package/test_apt_archive.sh",
]
POOL = "pool/main/s/samba-adws"
PUBLIC_KEY = "hardensamba-samba-adws.gpg"
ADDRESS = "https://hardensamba.github.io/Harden-Box-For-Samba-AD-ADWS"


# The text of one file of the repository.
def text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


# Every release script is valid POSIX sh: only CI or the owner runs most of them.
@pytest.mark.parametrize("script", SCRIPTS)
def test_the_release_scripts_parse(script: str) -> None:
    result = subprocess.run(["sh", "-n", str(ROOT / script)],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


# The workflow, the publisher and the CI test put the package in the same pool.
@pytest.mark.parametrize("path", [".github/workflows/release.yml",
                                  "tools/release/apt_publish.sh",
                                  "tests/package/test_apt_archive.sh"])
def test_the_pool_is_the_same_everywhere(path: str) -> None:
    assert POOL in text(path)


# The key the workflow publishes is the one the installation steps fetch, from that address.
@pytest.mark.parametrize("path", ["README.md", "documentation/02-installation.md"])
def test_the_documented_source_is_the_published_one(path: str) -> None:
    assert PUBLIC_KEY in text(".github/workflows/release.yml")
    assert f"{ADDRESS}/{PUBLIC_KEY}" in text(path)
    assert f"signed-by=/usr/share/keyrings/{PUBLIC_KEY}] {ADDRESS} " in text(path)
