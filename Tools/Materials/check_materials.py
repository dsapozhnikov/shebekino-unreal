"""Use a rendering-enabled editor commandlet to compile and verify saved materials."""
import unreal as ue


for name in ("CitySurface", "CityCutout", "CityTranslucent", "CityInstancedSurface", "CityInstancedCutout",
             "CityInstancedTranslucent", "QuarterSky", "CityWater"):
    mat = ue.EditorAssetLibrary.load_asset("/Game/Materials/" + name)
    if mat is None:
        raise RuntimeError(f"Missing material {name}")
    errors = ue.MaterialEditingLibrary.recompile_material(mat)
    if errors:
        raise RuntimeError(f"{name}: {' / '.join(str(error) for error in errors)}")
    ue.log("CITY_SHADER_COMPILED " + name)
