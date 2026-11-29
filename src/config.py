import os
from pathlib import Path


PIPELINE_VERSION = "1.0.0"


def resolve_root(root=None):
    if root:
        return Path(root).expanduser().resolve()
    if os.getenv("PIPELINE_ROOT"):
        return Path(os.getenv("PIPELINE_ROOT")).expanduser().resolve()
    if Path("D:\\").exists():
        return Path("D:\\")
    return Path("./test_workspace").resolve()


def configure(root=None):
    root = resolve_root(root)
    dirs = {
        "UNITY_CACHE_DIR": Path(os.getenv(
            "APPDATA", str(Path.home() / "AppData" / "Roaming")
        )) / "Unity" / "Asset Store-5.x",
        "DIR_SOURCES": root / "01_Zrodla",
        "DIR_RAW": root / "02_Wypakowane_Raw",
        "DIR_READY": root / "03_Gotowe_Pod_Godota",
        "BLENDER_EXE": os.getenv("BLENDER_EXE"),
        "FBX2GLTF_EXE": os.getenv("FBX2GLTF_EXE"),
    }
    dirs["DIR_UNITY"] = dirs["DIR_SOURCES"] / "Unity"
    dirs["DIR_UNREAL"] = dirs["DIR_SOURCES"] / "Unreal_Exported"
    return dirs


MODEL_EXTS = {".fbx", ".glb", ".gltf", ".obj"}
TEXTURE_EXTS = {".png", ".tga", ".jpg", ".jpeg", ".tif", ".tiff", ".psd"}
IGNORE_EXTS = {".prefab", ".unity", ".asset", ".cs", ".shader", ".controller", ".anim", ".uasset", ".umap"}
SKIP_FOLDERS = {"demo", "sample", "samples", "example", "examples", "scenes", "documentation", "docs"}

ARCH_TOKENS = {"building", "wall", "roof", "castle", "house", "temple", "floor", "ground", "terrain", "landscape"}
PROP_TOKENS = {"prop", "tree", "grass", "rock", "animal", "creature", "weapon", "barrel", "furniture", "decal"}

