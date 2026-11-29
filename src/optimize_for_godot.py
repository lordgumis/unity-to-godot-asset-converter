import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from PIL import Image

from config import (
    ARCH_TOKENS, PROP_TOKENS, PIPELINE_VERSION, MODEL_EXTS, TEXTURE_EXTS,
    SKIP_FOLDERS, configure,
)
from safe_paths import unique_name, windows_long_path


def split_tokens(text):
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text)
    tokens = re.findall(r"[A-Za-z]+|[0-9]+", text.lower())
    return set(tokens)


def classify_texture(path):
    tokens = split_tokens(str(path))
    if tokens & ARCH_TOKENS:
        return "architecture", 1024
    return "props", 512


def detect_map(path):
    lower = path.stem.lower()
    suffixes = [
        ("basecolor", "_basecolor"), ("albedo", "_albedo"),
        ("normal", "_normal"), ("normal", "_normalmap"), ("normal", "_n"),
        ("orm", "_aorm"), ("orm", "_orm"), ("orm", "_channelmap"),
        ("metallic", "_metallicsmoothness"), ("metallic", "_metallic"), ("metallic", "_m"),
        ("roughness", "_roughness"), ("roughness", "_r"),
        ("ao", "_occlusion"), ("ao", "_ao"),
        ("emission", "_emission"),
    ]
    variants = [
        ("albedo", ("_bc", "_basecolor", "_albedo", "_diffuse", "_maintex", "_d")),
        ("normal", ("_n", "_normal", "_normalmap", "_bump")),
        ("orm", ("_orm", "_aorm", "_channelmap")),
        ("metallic", ("_m", "_metallic", "_metallicsmoothness")),
        ("roughness", ("_r", "_roughness")),
        ("ao", ("_ao", "_occlusion")),
        ("emission", ("_emission",)),
    ]
    for kind, needles in variants:
        if any(lower.endswith(n) or lower.endswith(n.replace("_", "")) for n in needles):
            return kind
    return "unknown"


def canonical_texture_name(path, kind):
    base = re.sub(
        r"(?i)(?:_?(?:BC|BaseColor|Albedo|Diffuse|MainTex|D|N|Normal|NormalMap|Bump|ORM|AORM|ChannelMap|M|Metallic|MetallicSmoothness|R|Roughness|AO|Occlusion|Emission))+$",
        "",
        path.stem,
    ).strip(" _-")
    if not base:
        base = path.stem
    mapping = {
        "albedo": "albedo", "normal": "normal", "orm": "orm",
        "metallic": "metallic", "roughness": "roughness",
        "ao": "ao", "emission": "emission", "unknown": None,
    }
    return f"{base}_{mapping[kind]}.png" if mapping[kind] else f"{base}.png"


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


def convert_model(src, dst, config, no_glb):
    if no_glb or src.suffix.lower() == ".glb":
        return src
    converter = config["BLENDER_EXE"]
    if converter and Path(converter).exists():
        result = subprocess.run([
            str(converter), "-b", "-P", str(Path(__file__).with_name("convert_to_glb.py")),
            "--", str(src), str(dst)
        ], capture_output=True, text=True)
        if result.returncode == 0 and dst.exists():
            return dst
    elif config["FBX2GLTF_EXE"]:
        dst2 = dst
        result = subprocess.run([config["FBX2GLTF_EXE"], "-i", str(src), "-o", str(dst2)],
                                capture_output=True, text=True)
        if result.returncode == 0 and dst2.exists():
            return dst2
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


def repack_orm(maps):
    # maps: metallic (RGBA or RGB), roughness, ao
    return None


def parse_unity_mat(path):
    text = path.read_text(encoding="utf-8", errors="replace")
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
                im = im.convert("RGB")
                im.thumbnail((256, 256), Image.Resampling.LANCZOS)
                x = (i % cols) * 256 + (256 - im.width) // 2
                y = (i // cols) * 256
                sheet.paste(im, (x, y))
        name = "preview_sheet.png" if page == 0 else f"preview_sheet_{page // 48 + 1:02d}.png"
        sheet.save(output_dir / name)
        sheets.append(output_dir / name)
    return sheets


def optimize(source, config, args):
    package_name = source.name
    output = config["DIR_READY"] / package_name
    models_dir = output / "models"
    textures_dir = output / "textures"
    materials_dir = output / "materials"
    for d in (models_dir, textures_dir):
        d.mkdir(parents=True, exist_ok=True)

    warnings = []
    source_files = [p for p in source.rglob("*") if p.is_file()]
    model_files = [p for p in source_files if p.suffix.lower() in MODEL_EXTS
                   and not re.match(r"(?i)^ucx_", p.name)]
    selected = select_models(model_files, args.lod, args.keep_lod0)
    model_records = []
    for src in selected:
        dst = unique_name(models_dir, src)
        converted = convert_model(src, models_dir / f"{src.stem}.glb", config, args.no_glb)
        if converted == src:
            if src.suffix.lower() != ".glb":
                dst = unique_name(models_dir, src)
                dst.write_bytes(src.read_bytes())
                final = dst
                warnings.append(f"No Blender/FBX2glTF conversion available; kept FBX: {src.name}")
            else:
                final = unique_name(models_dir, src)
                final.write_bytes(src.read_bytes())
        else:
            final = converted
            dst = final
        record = model_stats(final)
        record["lod"] = lod_rank(src)
        record["file"] = str(final.relative_to(output)).replace("\\", "/")
        model_records.append(record)

    texture_records = []
    total_saved = 0
    texture_outputs = []
    for src in source_files:
        if src.suffix.lower() not in TEXTURE_EXTS:
            continue
        try:
            before = src.stat().st_size
            with Image.open(windows_long_path(src)) as im:
                im = im.convert("RGBA") if "A" in im.getbands() or im.mode in ("LA", "P") else im.convert("RGB")
                category, limit = classify_texture(src)
                if classify_texture(src)[0] == "architecture":
                    limit = args.arch_limit if hasattr(args, "arch_limit") else 1024
                else:
                    limit = args.prop_limit if hasattr(args, "prop_limit") else 512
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
                dest_name = canonical_texture_name(src, kind)
                dest = textures_dir / dest_name
                if dest.exists():
                    digest = hashlib.sha1(str(src).encode("utf-8", "replace")).hexdigest()[:8]
                    dest = textures_dir / f"{dest.stem}_{digest}.png"
                im.save(dest, "PNG")
            after = dest.stat().st_size
            total_saved += max(0, before - after)
            texture_outputs.append(dest)
            texture_records.append({
                "old_name": str(src.relative_to(source)).replace("\\", "/"),
                "new_name": str(dest.relative_to(output)).replace("\\", "/"),
                "resolution_original": list(original),
                "resolution_target": list(target),
                "disk_size_before": before,
                "disk_size_after": after,
                "map": kind,
                "normal_green_flipped": flipped,
                "orm_repacked": False,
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
        materials[name] = {k: guid_index.get(v.split("guid:")[-1].strip()) if "guid:" in v else v
                           for k, v in props.items()}

    manifest = {
        "pipeline_version": PIPELINE_VERSION,
        "source_name": package_name,
        "models": model_records,
        "textures": texture_records,
        "materials": materials,
        "preview_sheets": [str(p.relative_to(output)).replace("\\", "/") for p in preview],
        "disk_bytes_saved": total_saved,
        "warnings": warnings,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    done = output / ".done"
    done.write_text(json.dumps({"version": PIPELINE_VERSION}), encoding="utf-8")
    return manifest, output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source")
    parser.add_argument("--root")
    parser.add_argument("--lod", type=int, default=1)
    parser.add_argument("--keep-lod0", action="store_true")
    parser.add_argument("--no-glb", action="store_true")
    parser.add_argument("--emit-tres", action="store_true")
    parser.add_argument("--no-flip-normal-y", action="store_true")
    parser.add_argument("--repack-orm", dest="repack_orm", action="store_true", default=True)
    parser.add_argument("--no-repack-orm", dest="repack_orm", action="store_false")
    parser.add_argument("--pot", action="store_true")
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
