"""Publish the validated forward IPO snapshot without partial writes."""

import argparse
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from export_ipo_forward_records import DOCS, artifact_paths, encode, export

DEFAULT_OUTPUT = DOCS / "ipo-forward-records.json"
REFRESH_LOCK = Lock()


def source_state(directory):
    state = []
    for path in artifact_paths(directory):
        info = path.stat()
        state.append((path.name, info.st_size, info.st_mtime_ns))
    return state


def refresh(directory, output):
    destination = output.resolve()
    if destination == DEFAULT_OUTPUT.resolve() and directory.resolve() != DOCS.resolve():
        raise ValueError("An alternate source directory requires a separate output")
    if destination in {path.resolve() for path in artifact_paths(directory)}:
        raise ValueError("The output must differ from the source artifacts")
    with REFRESH_LOCK:
        before = source_state(directory)
        payload = encode(export(directory))
        if source_state(directory) != before:
            raise ValueError("Source files changed during refresh")
        if output.exists() and output.read_bytes() == payload:
            return False
        temporary = None
        try:
            with NamedTemporaryFile(dir=output.parent, prefix=f".{output.name}.", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            if source_state(directory) != before:
                raise ValueError("Source files changed before publication")
            temporary.replace(output)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=DOCS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    try:
        changed = refresh(args.directory, args.output)
    except (AttributeError, OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(1, f"Snapshot not refreshed: {error}\n")
    print("Snapshot refreshed" if changed else "Snapshot unchanged")


if __name__ == "__main__":
    main()
