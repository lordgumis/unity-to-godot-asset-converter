import io
import json
import os
import tarfile
import subprocess
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import sys
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from config import is_demo_scene_name, resolve_root
from optimize_for_godot import (
    classify_texture, detect_map, flip_normal_green, split_tokens,
)
from unpack_unity import unpack
from optimize_for_godot import optimize
from process_blender import process_package
from process_blender_high_detail import process_package as process_high_detail_package


def test_token_classification():
    assert split_tokens("StreetTree") & {"tree"}
    assert classify_texture(Path("Buildings/wall_low.png"))[0] == "architecture"
    assert classify_texture(Path("Props/StreetTree.png"))[0] == "props"
    assert classify_texture(Path("wallpaper.png"))[0] == "props"


def test_demo_scene_detection_uses_explicit_name_tokens():
    assert is_demo_scene_name("SM_DemoMap_Overview.fbx")
    assert is_demo_scene_name("CastleCollection.fbx")
    assert not is_demo_scene_name("SM_MERGED_CurtainWall_11.FBX")
    assert not is_demo_scene_name("SM_DockWall_4x8_01_Splines_21.fbx")


def test_default_pipeline_root_and_overrides(tmp_path):
    with patch.dict(os.environ, {"PIPELINE_ROOT": ""}):
        assert resolve_root() == Path(r"D:\GAME_DEVELOPMENT\ASSETS_3D")
        assert resolve_root(str(tmp_path)) == tmp_path.resolve()

    with patch.dict(os.environ, {"PIPELINE_ROOT": str(tmp_path)}):
        assert resolve_root() == tmp_path.resolve()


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


def test_blender_stage_preserves_stage3_and_copies_assets(tmp_path):
    source = tmp_path / "03_Gotowe_Pod_Godota" / "sample"
    (source / "models").mkdir(parents=True)
    (source / "textures").mkdir()
    model = source / "models" / "small.fbx"
    model.write_bytes(b"synthetic-fbx")
    (source / "textures" / "small_albedo.png").write_bytes(b"png")
    (source / "preview_sheet.png").write_bytes(b"preview")
    original_model = model.read_bytes()
    blender = tmp_path / "blender.exe"
    blender.write_bytes(b"stub")

    def fake_run(command, **kwargs):
        if "--python-expr" in command:
            return subprocess.CompletedProcess(command, 0, "BLENDER_VERSION=5.3.0\n", "")
        args = command[command.index("--") + 1:]
        report_path = Path(args[2])
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps({
            "source_file": "small.fbx",
            "output_file": "small.glb",
            "original_triangles": 100,
            "target_triangles": 100,
            "original_size_bytes": len(original_model),
            "target_size_bytes": 64,
            "skipped_demo_scene": False,
            "status": "processed",
        }), encoding="utf-8")
        Path(args[1]).write_bytes(b"glb")
        return subprocess.CompletedProcess(command, 0, "", "")

    with patch("process_blender.subprocess.run", side_effect=fake_run):
        report, output = process_package(
            source, root=tmp_path, blender_path=str(blender)
        )

    with patch("process_blender.subprocess.run", side_effect=fake_run) as run:
        resumed, resumed_output = process_package(
            source, root=tmp_path, blender_path=str(blender), skip_existing=True
        )

    assert model.read_bytes() == original_model
    assert (output / "models" / "small.glb").exists()
    assert (output / "textures" / "small_albedo.png").read_bytes() == b"png"
    assert (output / "preview_sheet.png").exists()
    assert report["summary"]["processed"] == 1
    assert (output / "blender_optimization_report.json").exists()
    assert resumed_output == output
    assert resumed["summary"]["processed"] == 1
    assert run.call_count == 1


def test_high_detail_stage_uses_three_times_limits_and_separate_folder(tmp_path):
    source = tmp_path / "03_Gotowe_Pod_Godota" / "sample"
    (source / "models").mkdir(parents=True)
    model = source / "models" / "wall.fbx"
    model.write_bytes(b"synthetic-fbx")
    blender = tmp_path / "blender.exe"
    blender.write_bytes(b"stub")

    def fake_run(command, **kwargs):
        if "--python-expr" in command:
            return subprocess.CompletedProcess(command, 0, "BLENDER_VERSION=5.3.0\n", "")
        args = command[command.index("--") + 1:]
        assert args[3:5] == ["45000", "9000"]
        report_path = Path(args[2])
        report_path.write_text(json.dumps({
            "source_file": model.name,
            "original_size_bytes": model.stat().st_size,
            "target_size_bytes": 64,
            "status": "processed",
            "skipped_demo_scene": False,
        }), encoding="utf-8")
        Path(args[1]).write_bytes(b"glb")
        return subprocess.CompletedProcess(command, 0, "", "")

    with patch("process_blender.subprocess.run", side_effect=fake_run):
        report, output = process_high_detail_package(
            source, root=tmp_path, blender_path=str(blender)
        )

    assert output == tmp_path / "05_Pliki_Do_Godota_Post_Blender_High_Detail" / "sample"
    assert report["profile"] == "high_detail_3x"
    assert report["limits"]["architecture_triangles"] == 45000
    assert report["limits"]["props_triangles"] == 9000
    assert (output / "models" / "wall.glb").exists()
