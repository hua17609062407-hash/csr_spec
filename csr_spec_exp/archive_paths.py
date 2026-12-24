"""Resolve the reviewer archive and externally supplied reproduction inputs."""

from os import environ
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
ARCHIVE_NAME = "archived_data"
DATA_DIR = Path(environ.get("CSR_SPEC_DATA_DIR", ROOT / ARCHIVE_NAME)).expanduser().resolve()
SPEC_DIR = DATA_DIR / "specifications"


def recorded_path(name):
    """Resolve repository pins and the archived-data prefix used by older seals."""
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("Expected a relative archived path")
    if path.parts[0] == ARCHIVE_NAME:
        return DATA_DIR.joinpath(*path.parts[1:])
    author_path = ROOT / path
    if author_path.exists() or len(path.parts) < 2:
        return author_path
    archived_path = DATA_DIR.joinpath(*path.parts[1:])
    return archived_path if archived_path.exists() else author_path


def verify_archived_inputs(*paths):
    """Check retained native inputs using the byte-exact v3 evidence seal."""
    from hashlib import file_digest
    import json

    manifest = json.loads((ROOT / "reports/v3_freeze.json").read_bytes())
    pins = manifest["historical_sha256"][ARCHIVE_NAME]
    for path in paths:
        label = path.relative_to(DATA_DIR).as_posix()
        with path.open("rb") as stream:
            actual = file_digest(stream, "sha256").hexdigest()
        if pins.get(label) != actual:
            raise ValueError(f"Archived input does not match the v3 seal: {label}")
