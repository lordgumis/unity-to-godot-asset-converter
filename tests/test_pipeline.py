import io
import json
import tarfile
from pathlib import Path

from PIL import Image

import sys
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from optimize_for_godot import (
    classify_texture, detect_map, flip_normal_green, split_tokens,
)
from unpack_unity import unpack
from optimize_for_godot import optimize


def test_token_classification():
    assert split_tokens("StreetTree") & {"tree"}
    assert classify_texture(Path("Buildings/wall_low.png"))[0] == "architecture"
    assert classify_texture(Path("Props/StreetTree.png"))[0] == "props"
    assert classify_texture(Path("wallpaper.png"))[0] == "props"


def test_map_names():
    assert detect_map(Path("Rock_BaseColor.png")) == "albedo"
    assert detect_map(Path("Rock_Normal.png")) == "normal"
    assert detect_map(Path("Rock_ORM.png")) == "orm"


def test_normal_flip():
    im = Image.new("RGB", (2, 2), (100, 200, 50))
    flipped = flip_normal_green(im)
    assert flipped.getpixel((0, 0)) == (100, 55, 50)


def test_unity_unpack_and_optimize(tmp_path):
    package = tmp_path / "medieval_test.unitypackage"
    entries = {}

    def add_asset(guid, pathname, data):
        entries[f"{guid}/pathname"] = pathname.encode("utf-8")
        entries[f"{guid}/asset"] = data

    add_asset("aabb", "Textures/Wall_BaseColor.png", io.BytesIO())
    wall = io.BytesIO()
    Image.new("RGB", (700, 350), (220, 100, 50)).save(wall, "PNG")
    entries["aabb/asset"] = wall.getvalue()
    normal = io.BytesIO()
    Image.new("RGB", (400, 400), (128, 200, 128)).save(normal, "PNG")
    add_asset("ccdd", "Textures/Rock_Normal.png", normal.getvalue())
    add_asset("eeff", "Materials/Wall.mat", b"%YAML 1.1\nm_Name: Wall\n")
    add_asset("ignored", "Scenes/Example.prefab", b"ignored")

    with tarfile.open(package, "w:gz") as tar:
        for name, data in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))

    raw, changed = unpack(package, tmp_path / "raw", force=True)
    assert changed
    assert (raw / "guid_index.json").exists()
    assert (raw / "Textures" / "Wall_BaseColor.png").exists()
    assert not (raw / "Scenes").exists()

    config = {
        "DIR_READY": tmp_path / "ready",
        "BLENDER_EXE": None,
        "FBX2GLTF_EXE": None,
    }
    class Args:
        lod = 1
        keep_lod0 = False
        no_glb = True
        no_flip_normal_y = False
        repack_orm = True
        pot = False
    manifest, output = optimize(raw, config, Args())
    assert (output / "manifest.json").exists()
    assert (output / "preview_sheet.png").exists()
    assert manifest["textures"]
