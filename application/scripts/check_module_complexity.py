"""Enforce zero W0 complexity metrics in non-test server modules."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
MODULES = Path("apps/server/app/modules")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def metrics(root):
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--isolated",
            "--no-cache",
            "--target-version=py314",
            "--select=C901,PLR0912,PLR0913,PLR0915",
            "--exclude=tests",
            "--output-format=json",
            str(root / MODULES),
        ],
        check=False,
        stdout=subprocess.PIPE,
    )
    if result.returncode not in (0, 1):
        result.check_returncode()
    excess = Counter()
    counts = Counter()
    for item in json.loads(result.stdout):
        match = re.search(r"\((\d+) > (\d+)\)", item["message"])
        if not match:
            raise ValueError(item["message"])
        path = Path(item["filename"]).relative_to(root)
        rule = item["code"]
        counts[rule] += 1
        excess[path, rule] += int(match[1]) - int(match[2])
    return counts, excess


def compare(base):
    revision = git("rev-parse", "--verify", "--end-of-options", base + "^{commit}").strip().decode()
    counts, current = metrics(ROOT)
    print("Module findings", dict(sorted(counts.items())))
    # Only files with current violations can regress. Untracked files have a zero baseline.
    with TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        (root / MODULES).mkdir(parents=True)
        tracked = set(
            git("ls-tree", "-r", "-z", "--name-only", revision, str(MODULES)).decode().split("\0")
        )
        for path in {path for path, _ in current}:
            if str(path) in tracked:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_bytes(git("show", f"{revision}:./{path}"))
        _, previous = metrics(root)
    return current - previous


def check_zero():
    counts, current = metrics(ROOT)
    print("Module findings", dict(sorted(counts.items())))
    return current


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base",
        default=None,
        help=(
            "Optional Git revision to compare per-file rule excess against "
            "instead of requiring zero."
        ),
    )
    args = parser.parse_args()
    if args.base is None:
        violations = check_zero()
        for (path, rule), excess in sorted(violations.items()):
            print(f"{path} {rule} exceeds the rule limit by {excess}")
        return bool(violations)
    increases = compare(args.base)
    for (path, rule), delta in sorted(increases.items()):
        print(f"{path} {rule} increased by {delta} above the rule limit")
    return bool(increases)


if __name__ == "__main__":
    sys.exit(main())
