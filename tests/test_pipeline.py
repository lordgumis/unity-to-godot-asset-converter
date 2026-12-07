import io
import json
import os
import tarfile
import subprocess
import pytest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import sys
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from config import is_demo_scene_name, package_slug, resolve_root
from optimize_for_godot import (
    classify_texture, detect_map, flip_normal_green, lod_rank,
    normalize_image_mode, parse_unity_mat, select_models, split_tokens,
)
from safe_paths import (
    copy_file, ensure_directory, file_size, move_file, path_exists, read_text,
    remove_tree, safe_relative_path, unique_name, windows_long_path, write_text,
)
from unpack_unity import unpack
from optimize_for_godot import optimize
from process_blender import process_package
from process_blender_high_detail import process_package as process_high_detail_package
from run_pipeline import main as run_pipeline_main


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


def test_windows_long_path_is_prefixed_and_idempotent():
    path = Path(r"D:\assets\deep\model.fbx")
    prefixed = windows_long_path(path)
    assert str(prefixed).startswith("\\\\?\\")
    assert windows_long_path(prefixed) == prefixed


def test_file_operations_survive_paths_beyond_max_path(tmp_path):
    deep = tmp_path
    for index in range(6):
        deep = deep / f"folder_{'x' * 30}_{index}"
    ensure_directory(deep)
    assert len(str(deep)) > 260

    source = tmp_path / "source.png"
    source.write_bytes(b"data")

    copied = deep / "copied.png"
    copy_file(source, copied)
    assert path_exists(copied)
    assert file_size(copied) == 4

    moved = deep / "moved.png"
    move_file(copied, moved)
    assert path_exists(moved)
    assert not path_exists(copied)

    note = deep / "note.json"
    write_text(note, "{}")
    assert read_text(note) == "{}"

    remove_tree(deep)
    assert not path_exists(deep)


def test_parse_unity_material_supports_long_paths(tmp_path):
    deep = tmp_path
    for index in range(6):
        deep = deep / f"folder_{'x' * 30}_{index}"
    ensure_directory(deep)
    material = deep / "Wall.mat"
    windows_long_path(material).write_text(
        "%YAML 1.1\nm_Name: Long Path Wall\n",
        encoding="utf-8",
    )

    assert len(str(material)) > 260
    assert parse_unity_mat(material) == ("Long Path Wall", {})


def test_package_slug_shortens_repeated_words():
    slug = package_slug("Modular Haunted House Modular House Haunted House House Home Modular")
    assert slug == "modular_haunted_house_home"
    assert package_slug("") == "package"
    assert len(package_slug("word " * 40)) <= 40


def test_unique_name_resolves_collisions():
    used = set()
    assert unique_name("Wall.png", used) == "Wall.png"
    assert unique_name("wall.PNG", used) == "wall_2.PNG"
    assert unique_name("Wall.png", used) == "Wall_3.png"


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
    add_asset("ff00", "Models/Environment/Wall.fbx", b"synthetic-fbx")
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
    assert (raw / "Models" / "Environment" / "Wall.fbx").exists()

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
        pot = False
    manifest, output = optimize(raw, config, Args())
    assert (output / "manifest.json").exists()
    assert (output / "preview_sheet.png").exists()
    assert manifest["textures"]
    assert (output / "models" / "Wall.fbx").exists()
    assert (output / "textures" / "Wall_BaseColor.png").exists()
    assert (output / "textures" / "Rock_Normal.png").exists()
    assert not (output / "textures" / "Wall_albedo.png").exists()


def test_blender_stage_preserves_stage3_and_copies_assets(tmp_path):
    source = tmp_path / "03_Gotowe_Pod_Godota" / "sample"
    model = source / "models" / "Props" / "Small"
    model.mkdir(parents=True)
    textures = source / "textures" / "Textures" / "Props"
    textures.mkdir(parents=True)
    model = model / "small.fbx"
    model.write_bytes(b"synthetic-fbx")
    (textures / "small_BaseColor.png").write_bytes(b"png")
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
    assert output == tmp_path / "05_Pliki_Do_Godota_Post_Blender_High_Detail" / "sample"
    assert (output / "models" / "small.glb").exists()
    assert (
        output / "textures" / "small_BaseColor.png"
    ).read_bytes() == b"png"
    assert report["processed_models"][0]["source_file"] == "Props/Small/small.fbx"
    assert report["processed_models"][0]["output_file"] == "small.glb"
    assert (output / "preview_sheet.png").exists()
    assert report["summary"]["processed"] == 1
    assert report["profile"] == "high_detail_3x"
    assert report["limits"]["architecture_triangles"] == 45000
    assert report["limits"]["props_triangles"] == 9000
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


@pytest.mark.parametrize("high_detail_status,unsupported_model,should_cleanup,error", [
    ("processed", False, True, None),
    ("assets_only", False, True, None),
    ("processed", True, False, "only supports FBX models"),
    ("failed", False, False, "Blender failed"),
    ("processed_limit_exceeded", False, False, "exceeded the high-detail triangle limit"),
])
def test_pipeline_keeps_only_verified_high_detail_output(
    tmp_path, capsys, high_detail_status, unsupported_model, should_cleanup, error
):
    root = tmp_path / "assets"
    package = tmp_path / "sample.unitypackage"
    package.write_bytes(b"synthetic package")
    raw = root / "02_Wypakowane_Raw" / "sample"
    stage3 = root / "03_Gotowe_Pod_Godota" / "sample"
    stage5 = root / "05_Pliki_Do_Godota_Post_Blender_High_Detail" / "sample"

    def fake_unpack(_package, raw_root, _force):
        output = Path(raw_root) / "sample"
        output.mkdir(parents=True)
        return output, True

    def fake_optimize(source, config, args):
        assert args.no_glb is True
        output = config["DIR_READY"] / source.name
        models_dir = output / "models" / "Assets" / "Environment"
        models_dir.mkdir(parents=True)
        if high_detail_status != "assets_only":
            (models_dir / "wall.fbx").write_bytes(b"synthetic fbx")
        if unsupported_model:
            (models_dir / "already.glb").write_bytes(b"synthetic glb")
        if high_detail_status == "assets_only":
            texture_path = output / "textures" / "Assets" / "Effects" / "wall_BaseColor.png"
            texture_path.parent.mkdir(parents=True)
            texture_path.write_bytes(b"synthetic png")
        models = [] if high_detail_status == "assets_only" else [
            {"file": "models/Assets/Environment/wall.fbx"}
        ]
        return {"models": models, "textures": [],
                "warnings": []}, output

    def fake_high_detail(source, root, blender_path):
        assert Path(source) == stage3
        assert Path(root) == root_path
        output = root_path / "05_Pliki_Do_Godota_Post_Blender_High_Detail" / "sample"
        (output / "models").mkdir(parents=True)
        if high_detail_status == "assets_only":
            texture_path = output / "textures" / "Assets" / "Effects" / "wall_BaseColor.png"
            texture_path.parent.mkdir(parents=True)
            texture_path.write_bytes(b"synthetic png")
            return {
                "processed_models": [],
                "summary": {"processed": 0, "failed": 0, "triangle_limit_exceeded": 0},
            }, output
        if high_detail_status in {"processed", "processed_limit_exceeded"}:
            model_path = output / "models" / "Assets" / "Environment" / "wall.glb"
            model_path.parent.mkdir(parents=True)
            model_path.write_bytes(b"synthetic glb")
            model_record = {
                "source_file": "Assets/Environment/wall.fbx",
                "status": high_detail_status,
                "output_file": "Assets/Environment/wall.glb",
            }
            summary = {
                "processed": 1,
                "failed": 0,
                "triangle_limit_exceeded": int(high_detail_status == "processed_limit_exceeded"),
            }
        else:
            model_record = {
                "source_file": "Assets/Environment/wall.fbx",
                "status": "failed",
                "output_file": "Assets/Environment/wall.glb",
            }
            summary = {"processed": 0, "failed": 1, "triangle_limit_exceeded": 0}
        return {"processed_models": [model_record], "summary": summary}, output

    root_path = root.resolve()
    with patch("run_pipeline.unpack", side_effect=fake_unpack), \
            patch("run_pipeline.optimize", side_effect=fake_optimize), \
            patch("run_pipeline.process_high_detail_package", side_effect=fake_high_detail), \
            patch("sys.argv", ["run_pipeline.py", "--root", str(root), "--unity-file", str(package)]):
        if should_cleanup:
            run_pipeline_main()
        else:
            with pytest.raises(RuntimeError, match=error):
                run_pipeline_main()

    assert raw.exists() is not should_cleanup
    assert stage3.exists() is not should_cleanup
    assert raw.parent.exists() is not should_cleanup
    assert stage3.parent.exists() is not should_cleanup
    assert stage5.exists()
    assert not (root / "04_Pliki_Do_Godota_Post_Blender").exists()
    output = capsys.readouterr().out
    if should_cleanup:
        if high_detail_status == "assets_only":
            assert "SUCCESS: texture assets verified" in output
            assert (
                stage5 / "textures" / "Assets" / "Effects" / "wall_BaseColor.png"
            ).exists()
        else:
            assert "SUCCESS: high-detail GLBs verified" in output
            assert (
                stage5 / "models" / "Assets" / "Environment" / "wall.glb"
            ).exists()
        assert output.count("CLEANUP: removed") == 4
    else:
        assert "Intermediate folders were retained." in output


def test_texture_only_high_detail_export_does_not_require_blender(tmp_path):
    source = tmp_path / "03_Gotowe_Pod_Godota" / "textures_only"
    (source / "models").mkdir(parents=True)
    textures = source / "textures"
    textures.mkdir()
    (textures / "spark_albedo.png").write_bytes(b"synthetic png")

    report, output = process_high_detail_package(source, root=tmp_path)

    assert report["summary"]["processed"] == 0
    assert report["blender_version"] is None
    assert (output / "textures" / "spark_albedo.png").read_bytes() == b"synthetic png"


def test_material_texture_guid_mapping(tmp_path):
    raw = tmp_path / "raw" / "pkg"
    (raw / "Materials").mkdir(parents=True)
    (raw / "guid_index.json").write_text(
        json.dumps({"aabbccddeeff0011": "Textures/Wall_BaseColor.png"}),
        encoding="utf-8",
    )
    (raw / "Materials" / "Wall.mat").write_text(
        "%YAML 1.1\n"
        "Material:\n"
        "  m_Name: Wall\n"
        "  m_SavedProperties:\n"
        "    m_TexEnvs:\n"
        "    - _MainTex:\n"
        "        m_Texture: {fileID: 2800000, guid: aabbccddeeff0011, type: 3}\n",
        encoding="utf-8",
    )
    config = {"DIR_READY": tmp_path / "ready", "BLENDER_EXE": None, "FBX2GLTF_EXE": None}

    class Args:
        lod = 1
        keep_lod0 = False
        no_glb = True
        no_flip_normal_y = False
        pot = False

    manifest, _ = optimize(raw, config, Args())
    assert manifest["materials"]["Wall"]["_MainTex"] == "Textures/Wall_BaseColor.png"


def test_custom_texture_limits(tmp_path):
    raw = tmp_path / "raw" / "pkg"
    raw.mkdir(parents=True)
    Image.new("RGB", (700, 700), (200, 100, 50)).save(raw / "wall_big.png", "PNG")
    config = {"DIR_READY": tmp_path / "ready", "BLENDER_EXE": None, "FBX2GLTF_EXE": None}

    class Args:
        lod = 1
        keep_lod0 = False
        no_glb = True
        no_flip_normal_y = False
        pot = False
        arch_limit = 256
        prop_limit = 128

    manifest, _ = optimize(raw, config, Args())
    record = manifest["textures"][0]
    assert record["resolution_original"] == [700, 700]
    assert max(record["resolution_target"]) == 256


def test_batch_continues_after_package_failure(tmp_path, capsys):
    root = tmp_path / "assets"
    bad = tmp_path / "bad.unitypackage"
    good = tmp_path / "good.unitypackage"
    bad.write_bytes(b"bad")
    good.write_bytes(b"good")

    def fake_unpack(package, raw_root, force):
        out = Path(raw_root) / Path(package).stem
        out.mkdir(parents=True, exist_ok=True)
        return out, True

    def fake_optimize(source, config, args):
        out = config["DIR_READY"] / source.name
        (out / "models").mkdir(parents=True, exist_ok=True)
        if source.name == "bad":
            raise RuntimeError("simulated stage-3 failure")
        (out / "models" / "m.fbx").write_bytes(b"fbx")
        return {"models": [{"file": "models/m.fbx"}], "textures": [], "warnings": []}, out

    def fake_high_detail(source, root=None, blender_path=None):
        out = Path(root) / "05_Pliki_Do_Godota_Post_Blender_High_Detail" / source.name
        (out / "models").mkdir(parents=True, exist_ok=True)
        (out / "models" / "m.glb").write_bytes(b"glb")
        return {
            "processed_models": [
                {"source_file": "m.fbx", "status": "processed", "output_file": "m.glb"}
            ],
            "summary": {"processed": 1, "failed": 0, "triangle_limit_exceeded": 0},
        }, out

    with patch("run_pipeline.find_packages", return_value=[bad, good]), \
            patch("run_pipeline.unpack", side_effect=fake_unpack), \
            patch("run_pipeline.optimize", side_effect=fake_optimize), \
            patch("run_pipeline.process_high_detail_package", side_effect=fake_high_detail), \
            patch("sys.argv", ["run_pipeline.py", "--root", str(root), "--batch-all"]):
        with pytest.raises(RuntimeError, match="1 package\\(s\\) failed"):
            run_pipeline_main()

    good_output = (
        root / "05_Pliki_Do_Godota_Post_Blender_High_Detail" / "good" / "models" / "m.glb"
    )
    assert good_output.exists()
    assert (root / "02_Wypakowane_Raw" / "bad").exists()
    assert (root / "02_Wypakowane_Raw" / "good").exists()
    assert "1 package(s) failed" in capsys.readouterr().out


def test_detect_map_avoids_single_letter_false_positives():
    assert detect_map(Path("Terrain.png")) == "unknown"
    assert detect_map(Path("Door.png")) == "unknown"
    assert detect_map(Path("Wood.png")) == "unknown"
    assert detect_map(Path("Column.png")) == "unknown"
    assert detect_map(Path("Rock_n.png")) == "normal"
    assert detect_map(Path("Rock_ORM.png")) == "orm"
    assert detect_map(Path("Wood_d.png")) == "albedo"


def test_sixteen_bit_texture_is_scaled_not_clipped():
    image = Image.new("I;16", (2, 2), 40000)
    converted = normalize_image_mode(image)
    assert converted.mode == "RGB"
    assert 150 <= converted.getpixel((0, 0))[0] <= 160


def test_safe_relative_path_rejects_empty_and_unsafe():
    assert safe_relative_path("") is None
    assert safe_relative_path(".") is None
    assert safe_relative_path("/absolute/path.png") is None
    assert safe_relative_path("../escape.png") is None
    assert safe_relative_path("Assets/Textures/Wall.png").as_posix() == "Assets/Textures/Wall.png"
    cleaned = safe_relative_path("Assets/Wall<>:?.png").as_posix()
    assert "<" not in cleaned and ">" not in cleaned and ":" not in cleaned


def test_lod_selection_prefers_requested_rank():
    files = [Path("Rock_LOD0.fbx"), Path("Rock_LOD1.fbx"), Path("Rock_LOD2.fbx")]
    assert lod_rank(Path("Rock_LOD1.fbx")) == 1
    assert lod_rank(Path("Rock.fbx")) is None
    assert select_models(files, 1, False) == [Path("Rock_LOD1.fbx")]
    assert select_models(files, 9, False) == [Path("Rock_LOD0.fbx")]
    assert set(select_models(files, 1, True)) == {Path("Rock_LOD0.fbx"), Path("Rock_LOD1.fbx")}
