"""Update the client version in a release PR checkout."""

import argparse
import re
from pathlib import Path

VERSION_FILE = Path(__file__).resolve().parents[1] / "chaos_voting" / "__init__.py"
PARTS = ("major", "minor", "patch")


def bump_version(path: Path, part: str) -> str:
    source = path.read_text(encoding="utf-8")
    match = re.search(r'^__version__ = "(\d+\.\d+\.\d+)"$', source, re.MULTILINE)
    if not match:
        raise ValueError(f"Expected a three-part __version__ in {path}")
    numbers = list(map(int, match[1].split(".")))
    index = PARTS.index(part)
    numbers[index] += 1
    for lower in range(index + 1, len(numbers)):
        numbers[lower] = 0
    if max(numbers) > 65535:
        raise ValueError("Windows version components must fit in 16 bits")
    version = ".".join(map(str, numbers))
    path.write_text(source[:match.start(1)] + version + source[match.end(1):], encoding="utf-8")
    return version


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("part", choices=PARTS)
    print(bump_version(VERSION_FILE, parser.parse_args().part))
