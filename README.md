# Unity to Godot Asset Converter

A Windows-first Python pipeline that converts and catalogs Unity Asset Store and Unreal Engine/Fab 3D packages for Godot 4.7.2, Android, and the Compatibility renderer.

The converter extracts Unity `.unitypackage` archives without a Unity Editor installation, filters unnecessary source files, converts textures to PNG, processes 3D models, generates previews, and writes a detailed `manifest.json`.

## What it does

- Extracts `.unitypackage` archives through a two-pass safe tar reader
- Keeps `.mat` material files and builds a GUID-to-path index
- Maps Unity material texture properties to exported texture files
- Converts PNG, TGA, JPEG, TIFF, PSD and 16-bit textures to PNG
- Resizes textures for architecture or prop categories
- Renames common albedo, normal, ORM, metallic, roughness, AO and emission maps
- Optionally flips the normal map green channel for Unreal Engine exports
- Keeps or converts supported models: FBX, GLB, GLTF and OBJ
- Converts FBX/GLTF/OBJ to GLB with Blender or FBX2glTF when available
- Runs a separate Blender 5.3 geometry-optimization stage for mobile-ready GLB files
- Filters collision meshes and Unity/Unreal demo, scene and documentation files
- Creates paginated 256-pixel preview sheets
- Writes model, texture, material and disk-saving information to `manifest.json`

## Output format

Textures are always written to PNG by default. PNG is also the format required by the pipeline's output contract, even if the source was TGA, JPEG, TIFF or PSD.

Godot converts PNG textures again during import for ETC2/ASTC. This pipeline's PNG disk optimization reduces source storage and import data, but the final VRAM footprint depends on Godot-imported resolution and texture compression settings.

Example output:

```text
D:\GAME_DEVELOPMENT\ASSETS_3D\03_Gotowe_Pod_Godota\<package>\
├── models\
├── textures\
│   └── *.png
├── materials\
├── preview_sheet.png
├── preview_sheet_02.png
└── manifest.json
```

## Requirements

- Python 3.11 or newer
- Windows 10/11 is recommended
- 64-bit Pillow and NumPy support
- Optional Blender for FBX, OBJ or GLTF conversion to GLB
- Optional FBX2glTF executable
- Sufficient disk space for extracted and optimized assets

Python packages:

| Package | Purpose |
|---|---|
| Pillow | PNG/TGA/JPEG/TIFF/PSD image loading and resizing |
| NumPy | Image and numeric processing |
| trimesh | Reading GLB geometry and reporting triangle/bounding-box data |
| pytest | Unit tests |
| PyYAML | YAML parsing support |

## Installation

```powershell
git clone https://github.com/<owner>/unity-to-godot-asset-converter.git
cd unity-to-godot-asset-converter
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
```

If `python` is not available from PATH, install Python 3.12 from the Microsoft Store or use `py -3.12`.

## Blender setup

Blender 5.3 is required for stage 4, which exports optimized GLB models. It is optional only for the earlier stage-3 conversion path; without it, that stage keeps supported original models such as FBX and prints a warning.

The converter looks for Blender in `C:\Program Files\Blender Foundation\Blender 5.3\blender.exe`, other `C:\Program Files\Blender Foundation\` version folders, and `PATH`. Override detection using `--blender-path` or `BLENDER_EXE`.

Install Blender 5.3 from the [official Blender downloads page](https://www.blender.org/download/). No add-ons or Blender Python packages need to be installed; Blender's bundled Python runs the worker script.

```powershell
$env:BLENDER_EXE = "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"
```

Or set the persistent environment variable:

```powershell
[Environment]::SetEnvironmentVariable(
    "BLENDER_EXE",
    "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe",
    "User"
)
```

Alternative converter:

```powershell
$env:FBX2GLTF_EXE = "C:\Tools\FBX2glTF.exe"
```

## Directory layout

The default pipeline root is `D:\GAME_DEVELOPMENT\ASSETS_3D`. The numbered folders are created under it:

```text
D:\GAME_DEVELOPMENT\ASSETS_3D\01_Zrodla\
  Unity\
  Unreal_Exported\<package>\
D:\GAME_DEVELOPMENT\ASSETS_3D\02_Wypakowane_Raw\<package>\
D:\GAME_DEVELOPMENT\ASSETS_3D\03_Gotowe_Pod_Godota\<package>\
D:\GAME_DEVELOPMENT\ASSETS_3D\04_Pliki_Do_Godota_Post_Blender\<package>\
D:\GAME_DEVELOPMENT\ASSETS_3D\05_Pliki_Do_Godota_Post_Blender_High_Detail\<package>\
%APPDATA%\Unity\Asset Store-5.x\
```

Stage 3 is the preserved pre-geometry-optimization backup. Stage 4 reads stage 3 only and writes separate `.glb` models, copied PNG textures and preview sheets, plus `blender_optimization_report.json`.

Stage 4 geometry targets are 15,000 triangles for architecture and 3,000 for props. Files are skipped as demo scenes only when their names contain explicit `demo`, `example`, `showcase`, `overview`, `scene`, `map` or `collection` tokens. The 400,000-triangle threshold is reported as a large-mesh warning; it does not prevent Decimate from reducing a usable named asset. Blender's collapse modifier may be unable to reach the exact target on highly disconnected/non-manifold geometry; such GLBs are retained but explicitly marked `processed_limit_exceeded` in the report. Skinned/armature models are exported without Decimate to protect their deformation.

Stage 5 is an independent high-detail alternative generated from the original stage-3 FBX files, not from already-decimated stage 4 models. It uses three-times-higher geometry targets (45,000 architecture / 9,000 props) and writes to `05_Pliki_Do_Godota_Post_Blender_High_Detail`. Models already below their selected target are exported without Decimate, so simple low-poly assets such as barrels retain their original mesh detail.

Existing pipeline folders are not moved automatically. To keep using the previous layout directly under `D:\`, pass `--root "D:\"`. Override the root for testing or another location:

```powershell
python src/run_pipeline.py --root "C:\AssetPipeline" --batch-all
```

The environment variable `PIPELINE_ROOT` and the `--root` command-line argument are also supported.

## Usage

Process one Unity package:

```powershell
python src/run_pipeline.py `
  --unity-file "D:\GAME_DEVELOPMENT\ASSETS_3D\01_Zrodla\Unity\DarkHalls.unitypackage" `
  --force
```

Process one Unreal Engine bulk export:

```powershell
python src/run_pipeline.py `
  --ue-dir "D:\GAME_DEVELOPMENT\ASSETS_3D\01_Zrodla\Unreal_Exported\UltimateAnimalBundle"
```

Process Unity cache and manually copied Unity sources:

```powershell
python src/run_pipeline.py --batch-all
```

Run stage 4 on an already-generated stage-3 package:

```powershell
python src/run_pipeline.py --step-blender --package medival
```

Or point the standalone orchestrator directly to the stage-3 directory:

```powershell
python src/process_blender.py `
  --source "D:\GAME_DEVELOPMENT\ASSETS_3D\03_Gotowe_Pod_Godota\medival" `
  --skip-existing `
  --blender-path "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"
```

For a quick check, process only the five largest FBX files:

```powershell
python src/process_blender.py `
  --source "D:\GAME_DEVELOPMENT\ASSETS_3D\03_Gotowe_Pod_Godota\medival" `
  --limit 5
```

Create the high-detail alternative:

```powershell
python src/process_blender_high_detail.py `
  --source "D:\GAME_DEVELOPMENT\ASSETS_3D\03_Gotowe_Pod_Godota\medival" `
  --skip-existing
```

Use `--skip-existing` to resume from the aggregate report. It reuses a prior result only when the stage-3 path, Blender version, source-file size, and output GLB (for successful models) still match.

Preview without processing:

```powershell
python src/run_pipeline.py --batch-all --dry-run
```

## Command-line options

| Option | Purpose |
|---|---|
| `--root PATH` | Override the pipeline root directory |
| `--unity-file PATH` | Process one `.unitypackage` |
| `--ue-dir PATH` | Process one Unreal bulk-export directory |
| `--batch-all` | Process Unity cache, Unity source folder and Unreal source folders |
| `--dry-run` | Print planned work without changing output |
| `--force` | Ignore idempotency `.done` markers |
| `--lod N` | Prefer LOD number `N`; default is `1` |
| `--keep-lod0` | Keep LOD0 in addition to the selected LOD |
| `--no-glb` | Keep original model formats |
| `--emit-tres` | Emit `StandardMaterial3D` `.tres` material files |
| `--no-flip-normal-y` | Disable Unreal-style green-channel inversion |
| `--repack-orm` | Enable Unity ORM channel repacking |
| `--no-repack-orm` | Disable ORM repacking |
| `--pot` | Round texture dimensions to powers of two |
| `--step-blender` | Run stage 4 after a package run, or by itself with `--package` |
| `--package NAME` | Select an existing stage-3 package for `--step-blender` |
| `--blender-path PATH` | Override the detected Blender executable |

`--batch-all` now performs stage 3 followed by stage 4 for each discovered package. Stage 4 can also be run on its own without re-extracting or re-optimizing the original source.

## Texture rules

- Architecture/castle/wall/building-like textures are limited to 1024 px.
- Props, characters, weapons, rocks, grass and unknown textures are limited to 512 px.
- Resolution is never increased.
- Unrecognized names are preserved with a warning-friendly preview entry.
- 16-bit TIFF/PNG data is normalized through Pillow.
- Alpha is preserved when the source image actually contains usable alpha.
- Normal maps are detected by filename and may be flipped for Unreal Engine Y convention.

## Windows long paths

The pipeline uses a `\\?\` prefix for absolute Windows paths where appropriate. For other Windows tools, enable long paths in an elevated terminal:

```powershell
New-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" `
  -Name "LongPathsEnabled" -Value 1 -PropertyType DWORD -Force
```

Restart Windows after changing this setting.

## Testing

Run the synthetic Unity-package tests:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Tests cover token classification, PBR map detection, normal-map color inversion, safe unpacking, filtering, PNG conversion and manifest/preview generation.

## Security and source isolation

The pipeline does not modify or delete source cache/package/export files. Extraction and optimization only write to the raw and ready directories. Archive paths are normalized and rejected if absolute or if they contain `..`; Windows-invalid characters and case conflicts are handled safely.

## License and asset rights

The project source code is MIT licensed. Downloaded asset packages remain subject to their own licenses.

Before using a package, verify its license. Unity packages and Unreal Marketplace/Fab assets may prohibit redistribution or use outside the intended engine or platform. Downloaded assets should not be committed to this converter repository.
