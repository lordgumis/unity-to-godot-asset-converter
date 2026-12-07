import os
import re
import shutil
from pathlib import Path


PIPELINE_VERSION = "1.1.0"


def resolve_root(root=None):
    if root:
        return Path(root).expanduser().resolve()
    if os.getenv("PIPELINE_ROOT"):
        return Path(os.getenv("PIPELINE_ROOT")).expanduser().resolve()
    return Path(r"D:\GAME_DEVELOPMENT\ASSETS_3D")


def configure(root=None):
    root = resolve_root(root)
    blender = find_blender()
    dirs = {
        "UNITY_CACHE_DIR": Path(os.getenv(
            "APPDATA", str(Path.home() / "AppData" / "Roaming")
        )) / "Unity" / "Asset Store-5.x",
        "DIR_SOURCES": root / "01_Zrodla",
        "DIR_RAW": root / "02_Wypakowane_Raw",
        "DIR_READY": root / "03_Gotowe_Pod_Godota",
        "DIR_POST_BLENDER": root / "04_Pliki_Do_Godota_Post_Blender",
        "DIR_HIGH_DETAIL": root / "05_Pliki_Do_Godota_Post_Blender_High_Detail",
        "BLENDER_EXE": blender,
        "FBX2GLTF_EXE": os.getenv("FBX2GLTF_EXE"),
    }
    dirs["DIR_UNITY"] = dirs["DIR_SOURCES"] / "Unity"
    dirs["DIR_UNREAL"] = dirs["DIR_SOURCES"] / "Unreal_Exported"
    return dirs


def find_blender(override=None):
    candidates = []
    if override:
        candidates.append(Path(override))
    if os.getenv("BLENDER_EXE"):
        candidates.append(Path(os.getenv("BLENDER_EXE")))
    candidates.extend([
        Path(r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"),
        Path(r"C:\Program Files\Blender Foundation\Blender\blender.exe"),
    ])
    blender_root = Path(r"C:\Program Files\Blender Foundation")
    if blender_root.exists():
        candidates.extend(sorted(
            blender_root.glob("*/blender.exe"),
            key=lambda p: p.parent.name,
            reverse=True,
        ))
    on_path = shutil.which("blender.exe") or shutil.which("blender")
    if on_path:
        candidates.append(Path(on_path))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate.resolve())
    return None


MODEL_EXTS = {".fbx", ".glb", ".gltf", ".obj"}
TEXTURE_EXTS = {".png", ".tga", ".jpg", ".jpeg", ".tif", ".tiff", ".psd"}
IGNORE_EXTS = {".prefab", ".unity", ".asset", ".cs", ".shader", ".controller", ".anim", ".uasset", ".umap"}
SKIP_FOLDERS = {"demo", "sample", "samples", "example", "examples", "scenes", "documentation", "docs"}

ARCH_TOKENS = {
    "building", "buildings", "wall", "walls", "roof", "roofs", "castle", "castles",
    "house", "houses", "temple", "temples", "floor", "floors", "ground", "terrain",
    "landscape", "architecture",
}
PROP_TOKENS = {"prop", "tree", "grass", "rock", "animal", "creature", "weapon", "barrel", "furniture", "decal"}
ARCH_TEXTURE_LIMIT = 1024
PROP_TEXTURE_LIMIT = 512
MAX_TRIS_ARCHITECTURE = 15000
MAX_TRIS_PROPS = 3000
DEMO_SCENE_TRIS_THRESHOLD = 400000
DEMO_SCENE_NAME_TOKENS = {
    "demo", "example", "examples", "showcase", "overview", "scene", "scenes",
    "map", "maps", "collection",
}


def tokenize_name(text):
    normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(text))
    return set(re.findall(r"[a-z]+|[0-9]+", normalized.lower()))


def is_demo_scene_name(path):
    return bool(tokenize_name(Path(path).stem) & DEMO_SCENE_NAME_TOKENS)


def package_slug(name, max_length=40):
    """Build a short, readable, filesystem-friendly package folder name.

    Repeated words are dropped (``Modular Haunted House Modular House ...``
    becomes ``modular_haunted_house_home``) so stage paths stay short.
    """
    tokens = re.findall(r"[a-z0-9]+", str(name).lower())
    seen = set()
    ordered = []
    for token in tokens:
        if token not in seen:
            seen.add(token)
            ordered.append(token)
    slug = "_".join(ordered) or "package"
    if len(slug) > max_length:
        slug = slug[:max_length].rstrip("_")
    return slug or "package"

