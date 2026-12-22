"""Publish the Northstar Momentum entry's binding file for sandbox evaluation.

Validate PREDICTED.json from MAKEFUN_BOT_DIR (default /bot), copy it into
MAKEFUN_OUTPUT_DIR (default /output), and print the destination. This entrypoint
uses only the standard library and works offline; live trading runs separately.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys


def main() -> int:
    # Locate the entry and output directories using the sandbox's overrides.
    entry_directory = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    output_directory = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))

    # Use the expected binding filename at both ends of the copy.
    binding_source = entry_directory / "PREDICTED.json"
    binding_destination = output_directory / "PREDICTED.json"

    # Reject unreadable or malformed JSON before publishing the binding file.
    try:
        with binding_source.open(encoding="utf-8") as binding_file:
            json.load(binding_file)
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"PREDICTED.json validation failed: {exc}", file=sys.stderr)
        return 1

    # Create the output directory and preserve the original file contents.
    try:
        output_directory.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(binding_source, binding_destination)
    except OSError as exc:
        print(
            f"PREDICTED.json could not be copied from {entry_directory}: {exc}",
            file=sys.stderr,
        )
        return 1

    # A zero exit status tells the evaluator that the copy succeeded.
    print(f"Validated and copied PREDICTED.json to {binding_destination}")
    return 0


if __name__ == "__main__":
    # Pass the entrypoint's result to the shell as the process exit status.
    raise SystemExit(main())
