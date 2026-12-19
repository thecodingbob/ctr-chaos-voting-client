"""Select the Windows product version from stable Git tags."""

import argparse
import re
import subprocess

PARTS = ("major", "minor", "patch")
TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
WINDOWS_MAX = 65535


def version_from_tags(tags: list[str], bump: str | None = None) -> str:
    versions = (tuple(map(int, match.groups())) for tag in tags if (match := TAG.fullmatch(tag)))
    numbers = list(max(versions, default=(0, 0, 0)))
    if bump:
        index = PARTS.index(bump)
        numbers[index] += 1
        for lower in range(index + 1, len(numbers)):
            numbers[lower] = 0
    if max(numbers) > WINDOWS_MAX:
        raise ValueError("Windows version components must fit in 16 bits")
    return ".".join(map(str, numbers))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--bump", choices=PARTS)
    source.add_argument("--tag")
    args = parser.parse_args()
    if args.tag is not None:
        if not TAG.fullmatch(args.tag):
            parser.error("Expected a tag like v1.2.3")
        tags = [args.tag]
    else:
        ref = "refs/remotes/origin/main" if args.bump else "HEAD"
        tags = subprocess.check_output(
            ["git", "tag", "--merged", ref, "--list", "v*"], encoding="utf-8"
        ).splitlines()
    print(version_from_tags(tags, args.bump))


if __name__ == "__main__":
    main()
