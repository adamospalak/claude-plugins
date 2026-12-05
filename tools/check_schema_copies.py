#!/usr/bin/env python3
"""Fail if any */schemas/record-header.v1.json differs from the canonical copy."""
import glob
import os
import sys


def main(root: str) -> int:
    canonical = os.path.join(root, "schemas", "record-header.v1.json")
    with open(canonical, "rb") as f:
        want = f.read()
    bad = 0
    pattern = os.path.join(root, "*", "schemas", "record-header.v1.json")
    for path in sorted(glob.glob(pattern)):
        with open(path, "rb") as f:
            if f.read() != want:
                print("differs from canonical: " + os.path.relpath(path, root))
                bad = 1
    return bad


if __name__ == "__main__":
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.exit(main(here))
