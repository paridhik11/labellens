"""Verify direct demo pins, Python support, optional environment isolation and native tool availability."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import site
import sys
from importlib import metadata
from pathlib import Path
from typing import Any


def pinned_requirements(path: Path) -> dict[str, str]:
    """Read exact direct pins, rejecting ambiguous requirements rather than claiming they match."""
    pins = {}
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+!-]+)", line)
        if match is None:
            raise ValueError(f"Expected an exact dependency pin: {line}")
        name, version = match.groups()
        if name in pins:
            raise ValueError(f"Duplicate dependency pin: {name}")
        pins[name] = version
    return pins


def inspect_environment(requirements: Path) -> dict[str, Any]:
    """Report actual package versions and inherited paths without reading environment secrets."""
    packages = {}
    errors = []
    if sys.version_info[:2] != (3, 12):
        errors.append("The supported demo runtime is Python 3.12")
    for name, expected in pinned_requirements(requirements).items():
        try:
            actual = metadata.version(name)
        except metadata.PackageNotFoundError:
            actual = None
        packages[name] = {"expected": expected, "installed": actual}
        if actual != expected:
            errors.append(f"{name}: expected {expected}, found {actual}")
    prefix = Path(sys.prefix).resolve()
    inherited = [p for p in sys.path if ("site-packages" in Path(p).parts or "dist-packages" in Path(p).parts)
                 and not Path(p).resolve().is_relative_to(prefix)]
    isolated = sys.prefix != sys.base_prefix and not site.ENABLE_USER_SITE and not inherited
    tools = {name: shutil.which(name) for name in ("tesseract", "pdftoppm")}
    return {"python": sys.version.split()[0], "isolated": isolated, "inherited_site_paths": inherited,
            "packages": packages, "native_tools": tools, "errors": errors}


def main(argv: list[str] | None = None) -> int:
    """Print an auditable JSON report and fail when a requested verification does not hold."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requirements", type=Path, default=Path("requirements-demo.txt"))
    parser.add_argument("--require-isolation", action="store_true")
    parser.add_argument("--require-tools", action="store_true")
    args = parser.parse_args(argv)
    report = inspect_environment(args.requirements)
    if args.require_isolation and not report["isolated"]:
        report["errors"].append("An isolated virtual environment is required")
    if args.require_tools:
        report["errors"].extend(
            f"Native tool missing: {name}" for name, path in report["native_tools"].items() if not path
        )
    print(json.dumps(report, indent=2))
    return int(bool(report["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
