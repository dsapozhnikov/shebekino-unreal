"""Import the city's PNG atlas pages as GPU-compressed, mipped texture assets."""
import json
import os
import struct
from pathlib import Path

import unreal as ue


ROOT = Path(ue.Paths.convert_relative_path_to_full(ue.Paths.project_dir()))
SOURCE = ROOT / "Content/Route/City"
DEST = "/Game/CityTextures"


def main():
    names = json.loads((SOURCE / "city.json").read_bytes())["atlases"]
    requested = set(os.environ.get("SHEBEKINO_ATLAS_PAGES", "").split())
    if requested.difference(names):
        raise ValueError(f"Unknown atlas page(s): {sorted(requested.difference(names))}")
    pages = [SOURCE / n for n in names if not requested or n in requested]
    if not pages or not all(p.is_file() for p in pages):
        raise RuntimeError("The city manifest lists missing atlas images")
    ue.EditorAssetLibrary.make_directory(DEST)
    tasks = []
    for page in pages:
        task = ue.AssetImportTask()
        for key, value in dict(filename=str(page), destination_path=DEST, destination_name=page.stem,
                               automated=True, save=True, replace_existing=True).items():
            task.set_editor_property(key, value)
        tasks.append(task)
    ue.AssetToolsHelpers.get_asset_tools().import_asset_tasks(tasks)
    for page, task in zip(pages, tasks):
        path = DEST + "/" + page.stem
        texture = ue.EditorAssetLibrary.load_asset(path)
        if not isinstance(texture, ue.Texture2D) or not task.get_editor_property("imported_object_paths"):
            raise RuntimeError(f"Unable to import {page} as {path}")
        for key, value in dict(srgb=True, compression_settings=ue.TextureCompressionSettings.TC_DEFAULT,
                               address_x=ue.TextureAddress.TA_CLAMP, address_y=ue.TextureAddress.TA_CLAMP,
                               mip_gen_settings=ue.TextureMipGenSettings.TMGS_SIMPLE_AVERAGE,
                               lod_group=ue.TextureGroup.TEXTUREGROUP_WORLD,
                               filter=ue.TextureFilter.TF_DEFAULT).items():
            texture.set_editor_property(key, value)
        if not ue.EditorAssetLibrary.save_loaded_asset(texture, only_if_is_dirty=False):
            raise RuntimeError(f"Failed to save {path}")
        with page.open("rb") as png:
            png.seek(16)
            width, height, depth, colour = struct.unpack(">IIBB", png.read(10))
        if ((width, height) != (texture.blueprint_get_size_x(), texture.blueprint_get_size_y())
                or depth != 8 or colour != 6):
            raise RuntimeError(f"Atlas dimensions or PNG colour type changed for {path}")
        ue.log(f"CITY_ATLAS {path} {width}x{height} RGBA8 "
               f"sRGB={texture.get_editor_property('srgb')} mip={texture.get_editor_property('mip_gen_settings')} "
               f"compression={texture.get_editor_property('compression_settings')}")
    ue.log(f"CITY_ATLASES_SAVED {len(pages)}")


if __name__ == "__main__":
    main()
