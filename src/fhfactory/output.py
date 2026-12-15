"""Publish the project into /output, where the executor collects it and the judge reads it."""

import os
import shutil
import uuid
from pathlib import Path

from fhfactory.verify import MAX_BYTES, MAX_FILES, project_files


def publish(project: Path, output: Path) -> list[str]:
    """Make /output hold exactly the project's regular files. Returns their relative paths.

    Files are written under a temporary name and renamed, so a stop at any moment leaves whole files.
    Symlinks, caches and anything past the judge's size limits are left out.
    """
    published: list[str] = []
    total = 0
    wanted: set[Path] = set()
    for source in project_files(project):
        if source.is_symlink():
            continue
        size = source.stat().st_size
        if len(published) >= MAX_FILES or total + size > MAX_BYTES:
            continue
        relative = source.relative_to(project)
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        shutil.copyfile(source, temporary)
        # A script with a shebang is meant to be run directly.
        with source.open("rb") as file:
            executable = file.read(2) == b"#!"
        os.chmod(temporary, 0o755 if executable else 0o644)
        os.replace(temporary, target)
        wanted.add(target)
        published.append(relative.as_posix())
        total += size
    # Remove what an earlier checkpoint published and the project no longer contains.
    for path in sorted(output.rglob("*"), reverse=True):
        if path.is_dir() and not path.is_symlink():
            if not any(path.iterdir()):
                path.rmdir()
        elif path not in wanted:
            path.unlink()
    return published
