"""Emit dual-registry release intent from the exact before and source Git manifests."""

import json
import os
import re
import subprocess

MANIFEST = "agent-plugin.yaml"
VERSION_FIELD = re.compile(r"""^(?:version|'version'|"version")[ \t]*:[ \t]*(.*)$""", re.MULTILINE)
COMPONENT = r"(?:0|[1-9][0-9]*)"
VERSION_SCALAR = re.compile(
    rf"""(['"]?)({COMPONENT})\.({COMPONENT})\.({COMPONENT})\1(?:[ \t]+#.*)?[ \t]*"""
)


def manifest_version(commit: str) -> tuple[int, int, int]:
    ref = f"{commit}:{MANIFEST}"
    manifest = subprocess.check_output(["git", "show", ref], text=True)
    fields = VERSION_FIELD.findall(manifest)
    match = VERSION_SCALAR.fullmatch(fields[0]) if len(fields) == 1 else None
    if match is None:
        raise SystemExit(f"{ref} must declare one top-level numeric version")
    return int(match[2]), int(match[3]), int(match[4])


def main() -> None:
    previous_commit = os.environ["BEFORE"]
    # A missing path establishes a baseline. A missing commit is an error.
    previous_entry = subprocess.check_output(
        ["git", "ls-tree", previous_commit, "--", MANIFEST], text=True
    )
    before = manifest_version(previous_commit) if previous_entry else None
    source = os.environ["SOURCE_COMMIT"]
    current = manifest_version(source)
    tessl = subprocess.check_output(
        ["git", "show", f"{source}:.tessl-plugin/plugin.json"], text=True
    )
    if json.loads(tessl)["version"] != ".".join(map(str, current)):
        raise SystemExit("Tessl and ACR manifest versions must match")
    if before is not None and current < before:
        raise SystemExit("ACR release version must increase, not decrease")
    # Adding the manifest establishes the baseline but is not a reviewed bump.
    requested = before is not None and current > before
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"requested={str(requested).lower()}", file=output)


if __name__ == "__main__":
    main()
