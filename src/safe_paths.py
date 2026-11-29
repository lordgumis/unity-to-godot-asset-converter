import hashlib
import re
from pathlib import Path, PurePosixPath
from pathlib import PureWindowsPath


def safe_relative_path(pathname):
    normalized = str(pathname).replace("\\", "/")
    p = PurePosixPath(normalized)
    if p.is_absolute() or ".." in p.parts:
        return None
    parts = []
    for part in p.parts:
        if part in ("", ".", "/"):
            continue
        clean = re.sub(r'[<>:"|?*]', "_", part).rstrip(". ")
        if not clean:
            clean = "_"
        parts.append(clean)
    return PurePosixPath(*parts)


def windows_long_path(path):
    path = Path(path).absolute()
    text = str(path)
    if re.match(r"^[A-Za-z]:[\\/]", text) and not text.startswith("\\\\?\\"):
        return Path("\\\\?\\" + text)
    return path


def unique_name(directory, source_path):
    name = source_path.name
    candidate = directory / name
    if not candidate.exists():
        return candidate
    digest = hashlib.sha1(str(source_path).encode("utf-8", "replace")).hexdigest()[:8]
    return directory / f"{source_path.stem}_{digest}{source_path.suffix}"

