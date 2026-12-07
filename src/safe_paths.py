import os
import re
import shutil
from pathlib import Path, PurePosixPath

LONG_PATH_PREFIX = "\\\\?\\"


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
    if not parts:
        return None
    return PurePosixPath(*parts)


def windows_long_path(path):
    r"""Return ``path`` in a form that survives Windows ``MAX_PATH`` limits.

    ``\\?\`` prefixed paths bypass the 260 character limit for files and the
    ~248 character limit for directories.  The prefix must be applied before
    the path is handed to the OS, because ``pathlib`` helpers such as
    ``Image.save``/``shutil.copy2`` rebuild paths internally and drop it.
    """
    text = str(path)
    if text.startswith(LONG_PATH_PREFIX):
        return Path(text)
    resolved = Path(path).absolute()
    text = str(resolved)
    if re.match(r"^[A-Za-z]:[\\/]", text):
        return Path(LONG_PATH_PREFIX + text)
    if text.startswith("\\\\"):
        return Path(LONG_PATH_PREFIX + "UNC" + text[1:])
    return resolved


def ensure_directory(path):
    os.makedirs(str(windows_long_path(path)), exist_ok=True)
    return path


def path_exists(path):
    return os.path.exists(str(windows_long_path(path)))


def file_size(path):
    return os.stat(str(windows_long_path(path))).st_size


def copy_file(source, destination):
    ensure_directory(Path(destination).parent)
    source_path = str(windows_long_path(source))
    destination_path = str(windows_long_path(destination))
    with open(source_path, "rb") as source_handle, open(destination_path, "wb") as destination_handle:
        shutil.copyfileobj(source_handle, destination_handle, 1024 * 1024)
    try:
        shutil.copystat(source_path, destination_path)
    except OSError:
        pass
    return destination


def move_file(source, destination):
    ensure_directory(Path(destination).parent)
    source_path = str(windows_long_path(source))
    destination_path = str(windows_long_path(destination))
    try:
        os.replace(source_path, destination_path)
    except OSError:
        # ``os.replace`` refuses to cross volumes, so fall back to a copy.
        with open(source_path, "rb") as source_handle, open(destination_path, "wb") as destination_handle:
            shutil.copyfileobj(source_handle, destination_handle, 1024 * 1024)
        os.remove(source_path)
    return destination


def remove_file(path):
    os.remove(str(windows_long_path(path)))


def remove_tree(path):
    target = str(windows_long_path(path))
    if not os.path.exists(target):
        return False
    shutil.rmtree(target)
    return True


def read_text(path, encoding="utf-8"):
    with open(str(windows_long_path(path)), "r", encoding=encoding) as handle:
        return handle.read()


def unique_name(name, used):
    """Return a case-insensitively unique file name, recording it in ``used``."""
    candidate = name
    path = Path(name)
    stem = path.stem
    suffix = path.suffix
    counter = 2
    while candidate.casefold() in used:
        candidate = f"{stem}_{counter}{suffix}"
        counter += 1
    used.add(candidate.casefold())
    return candidate


def write_text(path, text, encoding="utf-8"):
    ensure_directory(Path(path).parent)
    with open(str(windows_long_path(path)), "w", encoding=encoding) as handle:
        handle.write(text)
    return path

