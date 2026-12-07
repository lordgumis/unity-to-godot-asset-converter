import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

from config import (
    ARCH_TEXTURE_LIMIT, ARCH_TOKENS, PIPELINE_VERSION, PROP_TEXTURE_LIMIT,
    MODEL_EXTS, TEXTURE_EXTS, configure, package_slug, tokenize_name,
)
from safe_paths import (
    ensure_directory, file_size, move_file, path_exists, remove_tree, unique_name,
    windows_long_path,
)


def split_tokens(text):
    return tokenize_name(text)


def classify_texture(path):
    tokens = split_tokens(str(path))
    if tokens & ARCH_TOKENS:
        return "architecture", ARCH_TEXTURE_LIMIT
    return "props", PROP_TEXTURE_LIMIT


def detect_map(path):
    stem = path.stem.lower()
    variants = [
        ("albedo", ("bc", "basecolor", "albedo", "diffuse", "maintex", "d")),
        ("normal", ("normal", "normalmap", "bump", "n")),
        ("orm", ("orm", "aorm", "channelmap")),
        ("metallic", ("metallic", "metallicsmoothness", "m")),
        ("roughness", ("roughness", "r")),
        ("ao", ("ao", "occlusion")),
        ("emission", ("emission",)),
    ]
    for kind, needles in variants:
        for needle in needles:
            # Short suffixes are ambiguous (e.g. "Terrain" ends with "n"), so
            # require an explicit separator; longer names may match bare.
            if len(needle) <= 2:
                if stem.endswith("_" + needle) or stem.endswith("-" + needle):
                    return kind
            elif (stem.endswith(needle) or stem.endswith("_" + needle)
                  or stem.endswith("-" + needle)):
                return kind
    return "unknown"


def lod_rank(path):
    m = re.search(r"(?:^|[^a-z0-9])lod[_-]?([0-9]+)", path.stem, re.I)
    return int(m.group(1)) if m else None


def select_models(files, lod, keep_lod0):
    ranked = []
    unranked = []
    for p in files:
        rank = lod_rank(p)
        if rank is not None:
            ranked.append((rank, p))
        else:
            unranked.append(p)
    selected = list(unranked)
    ranks = sorted(set(r for r, _ in ranked))
    if ranks:
        wanted = lod if lod in ranks else min(ranks)
        selected.extend(p for r, p in ranked if r == wanted)
        if keep_lod0 and 0 in ranks:
            selected.extend(p for r, p in ranked if r == 0)
    return list(dict.fromkeys(selected))


def _run_converter(src, dst, config):
    """Convert one model with Blender or FBX2glTF; return True on success."""
    converter = config["BLENDER_EXE"]
    if converter and Path(converter).exists():
        result = subprocess.run([
            str(converter), "-b", "-P", str(Path(__file__).with_name("convert_to_glb.py")),
            "--", str(src), str(dst)
        ], capture_output=True, text=True)
        return result.returncode == 0 and dst.exists()
    if config["FBX2GLTF_EXE"]:
        result = subprocess.run([config["FBX2GLTF_EXE"], "-i", str(src), "-o", str(dst)],
                                capture_output=True, text=True)
        return result.returncode == 0 and dst.exists()
    return False


def convert_model(src, dst, config, no_glb):
    if no_glb or src.suffix.lower() == ".glb":
        return src
    if len(str(dst)) < 250:
        return dst if _run_converter(src, dst, config) else src
    # Blender cannot write past MAX_PATH, so convert into a short temp folder
    # inside the stage-3 root and move the GLB to its deep destination.
    ensure_directory(dst.parent)
    with tempfile.TemporaryDirectory(
        prefix="unity_to_godot_glb_", dir=str(config["DIR_READY"])
    ) as temp_dir:
        temp_dst = Path(temp_dir) / dst.name
        if _run_converter(src, temp_dst, config):
            move_file(temp_dst, dst)
            return dst
    return src


def model_stats(path):
    result = {"file": str(path), "triangles": None, "bounding_box": None, "materials": []}
    try:
        import trimesh
        scene = trimesh.load(str(path), force="scene")
        result["triangles"] = int(sum(len(g.faces) for g in scene.geometry.values()))
        result["bounding_box"] = [list(scene.bounds[0]), list(scene.bounds[1])]
        result["materials"] = sorted({m for g in scene.geometry.values()
                                      for m in ([g.material.name] if getattr(g, "material", None) else [])})
    except Exception:
        pass
    return result


def flip_normal_green(image):
    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGB")
    red = image.getchannel("R")
    green = image.getchannel("G").point(lambda v: 255 - v)
    blue = image.getchannel("B")
    if "A" in image.getbands():
        return Image.merge("RGBA", (red, green, blue, image.getchannel("A")))
    return Image.merge("RGB", (red, green, blue))


def to_8bit(image):
    """Scale 16/32-bit integer modes down to the 0..255 range before conversion."""
    if image.mode in ("I", "I;16", "I;16L", "I;16B", "I;16N"):
        source = image if image.mode == "I" else image.convert("I")
        return source.point(lambda value: value * (255 / 65535)).convert("L")
    return image


def normalize_image_mode(image):
    """Convert to 8-bit RGB/RGBA, preserving alpha only when it is usable."""
    image = to_8bit(image)
    has_alpha = "A" in image.getbands() or image.mode in ("LA", "La")
    if not has_alpha and image.mode == "P" and "transparency" in image.info:
        has_alpha = True
    return image.convert("RGBA") if has_alpha else image.convert("RGB")


def texture_pixel_limit(path, args):
    category = classify_texture(path)[0]
    if category == "architecture":
        return getattr(args, "arch_limit", ARCH_TEXTURE_LIMIT)
    return getattr(args, "prop_limit", PROP_TEXTURE_LIMIT)


def resolve_texture_reference(value, guid_index):
    """Map a Unity texture reference (``guid: <id>``) to its asset path."""
    if "guid:" not in value:
        return value
    match = re.search(r"guid:\s*([0-9a-fA-F]+)", value)
    if not match:
        return value
    guid = match.group(1)
    return guid_index.get(guid, guid)


def parse_unity_mat(path):
    text = windows_long_path(path).read_text(encoding="utf-8", errors="replace")
    name_match = re.search(r"m_Name:\s*(.+)", text)
    name = name_match.group(1).strip() if name_match else path.stem
    properties = {}
    for key in ("_MainTex", "_BaseMap", "_BaseColorMap", "_BumpMap", "_NormalMap",
                "_MetallicGlossMap", "_MaskMap", "_OcclusionMap", "_EmissionMap"):
        m = re.search(rf"[-]?\s*{re.escape(key)}:\n\s*([^\n]+)", text)
        if m:
            properties[key] = m.group(1).strip()
    return name, properties


def preview_sheet(textures, output_dir):
    sheets = []
    selected = [p for p in textures if detect_map(p) in ("albedo", "unknown")]
    if not selected:
        selected = textures
    for page in range(0, len(selected), 48):
        page_items = selected[page:page + 48]
        cols = min(8, max(1, len(page_items)))
        rows = (len(page_items) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * 256, rows * 256), (40, 40, 40))
        for i, path in enumerate(page_items):
            with Image.open(windows_long_path(path)) as im:
                im = to_8bit(im).convert("RGB")
                im.thumbnail((256, 256), Image.Resampling.LANCZOS)
                x = (i % cols) * 256 + (256 - im.width) // 2
                y = (i // cols) * 256
                sheet.paste(im, (x, y))
        name = "preview_sheet.png" if page == 0 else f"preview_sheet_{page // 48 + 1:02d}.png"
        with open(windows_long_path(output_dir / name), "wb") as handle:
            sheet.save(handle, "PNG")
        sheets.append(output_dir / name)
    return sheets


def optimize(source, config, args):
    original_name = source.name
    folder_name = package_slug(original_name)
    output = config["DIR_READY"] / folder_name
    if path_exists(output):
        remove_tree(output)
    models_dir = output / "models"
    textures_dir = output / "textures"
    for d in (models_dir, textures_dir):
        ensure_directory(d)

    warnings = []
    source_files = [p for p in source.rglob("*") if p.is_file()]
    model_files = [p for p in source_files if p.suffix.lower() in MODEL_EXTS
                   and not re.match(r"(?i)^ucx_", p.name)]
    selected = select_models(model_files, args.lod, args.keep_lod0)
    model_records = []
    used_model_names = set()
    for src in selected:
        if args.no_glb or src.suffix.lower() == ".glb":
            target_name = unique_name(src.name, used_model_names)
            dst = models_dir / target_name
            windows_long_path(dst).write_bytes(windows_long_path(src).read_bytes())
            final = dst
        else:
            glb_name = unique_name(f"{src.stem}.glb", used_model_names)
            glb_dst = models_dir / glb_name
            converted = convert_model(src, glb_dst, config, False)
            if converted == src:
                target_name = unique_name(src.name, used_model_names)
                dst = models_dir / target_name
                windows_long_path(dst).write_bytes(windows_long_path(src).read_bytes())
                final = dst
                warnings.append(
                    f"No Blender/FBX2glTF conversion available; kept original model: {src.name}"
                )
            else:
                final = converted
        record = model_stats(final)
        record["lod"] = lod_rank(src)
        record["source_file"] = str(src.relative_to(source)).replace("\\", "/")
        record["file"] = f"models/{final.name}"
        model_records.append(record)

    texture_records = []
    total_saved = 0
    texture_outputs = []
    used_texture_names = set()
    texture_sources = sorted(
        (p for p in source_files if p.suffix.lower() in TEXTURE_EXTS),
        key=lambda p: p.relative_to(source).as_posix().lower(),
    )

    for src in texture_sources:
        try:
            before = file_size(src)
            with Image.open(windows_long_path(src)) as im:
                im = normalize_image_mode(im)
                limit = texture_pixel_limit(src, args)
                original = im.size
                if max(im.size) > limit:
                    ratio = limit / max(im.size)
                    target = (max(1, int(im.width * ratio)), max(1, int(im.height * ratio)))
                else:
                    target = im.size
                if args.pot:
                    target = tuple(max(1, 1 << (int(v).bit_length() - 1)) for v in target)
                if target != im.size:
                    im = im.resize(target, Image.Resampling.LANCZOS)
                kind = detect_map(src)
                flipped = False
                if kind == "normal" and not args.no_flip_normal_y:
                    im = flip_normal_green(im)
                    flipped = True
                dest = textures_dir / unique_name(f"{src.stem}.png", used_texture_names)
                with open(windows_long_path(dest), "wb") as handle:
                    im.save(handle, "PNG")
            after = file_size(dest)
            total_saved += max(0, before - after)
            texture_outputs.append(dest)
            texture_records.append({
                "old_name": str(src.relative_to(source)).replace("\\", "/"),
                "new_name": f"textures/{dest.name}",
                "resolution_original": list(original),
                "resolution_target": list(target),
                "disk_size_before": before,
                "disk_size_after": after,
                "map": kind,
                "normal_green_flipped": flipped,
            })
        except Exception as exc:
            warnings.append(f"Texture failed: {src.name}: {exc}")

    preview = preview_sheet(texture_outputs, output)

    materials = {}
    guid_index = {}
    guid_file = source / "guid_index.json"
    if guid_file.exists():
        guid_index = json.loads(guid_file.read_text(encoding="utf-8"))
    for mat_file in source.rglob("*.mat"):
        name, props = parse_unity_mat(mat_file)
        materials[name] = {
            key: resolve_texture_reference(value, guid_index)
            for key, value in props.items()
        }

    manifest = {
        "pipeline_version": PIPELINE_VERSION,
        "source_name": original_name,
        "folder_name": folder_name,
        "models": model_records,
        "textures": texture_records,
        "materials": materials,
        "preview_sheets": [str(p.relative_to(output)).replace("\\", "/") for p in preview],
        "disk_bytes_saved": total_saved,
        "warnings": warnings,
    }
    windows_long_path(output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    windows_long_path(output / ".done").write_text(
        json.dumps({"version": PIPELINE_VERSION}), encoding="utf-8"
    )
    return manifest, output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source")
    parser.add_argument("--root")
    parser.add_argument("--lod", type=int, default=1)
    parser.add_argument("--keep-lod0", action="store_true")
    parser.add_argument("--no-glb", action="store_true")
    parser.add_argument("--no-flip-normal-y", action="store_true")
    parser.add_argument("--pot", action="store_true")
    parser.add_argument("--arch-limit", type=int, default=ARCH_TEXTURE_LIMIT,
                        help="Max texture edge for architecture textures.")
    parser.add_argument("--prop-limit", type=int, default=PROP_TEXTURE_LIMIT,
                        help="Max texture edge for prop textures.")
    args = parser.parse_args()
    config = configure(args.root)
    manifest, output = optimize(Path(args.source), config, args)
    models = len(manifest["models"])
    triangles = sum(r["triangles"] or 0 for r in manifest["models"])
    print(json.dumps({
        "models": models,
        "triangles": triangles,
        "disk_bytes_saved": manifest["disk_bytes_saved"],
        "preview_sheets": manifest["preview_sheets"],
        "warnings": manifest["warnings"],
        "output": str(output),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
