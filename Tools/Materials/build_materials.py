"""Build the city's three atlas materials and the panoramic sky in Unreal Editor."""
import os
from pathlib import Path

import unreal as ue


ROOT = Path(ue.Paths.convert_relative_path_to_full(ue.Paths.project_dir()))
ASSETS = ue.EditorAssetLibrary
EDIT = ue.MaterialEditingLibrary
MAT = "/Game/Materials"


def new_material(name):
    path = MAT + "/" + name
    result = ASSETS.load_asset(path) if ASSETS.does_asset_exist(path) else (
        ue.AssetToolsHelpers.get_asset_tools().create_asset(name, MAT, ue.Material, ue.MaterialFactoryNew()))
    if not result:
        raise RuntimeError("Cannot create " + path)
    EDIT.delete_all_material_expressions(result)
    return result


def node(mat, kind, x, y, **properties):
    result = EDIT.create_material_expression(mat, kind, x, y)
    if not result:
        raise RuntimeError(f"Cannot create {kind} in {mat.get_path_name()}")
    for key, value in properties.items():
        result.set_editor_property(key, value)
    return result


def wire(src, dest, slot="", channel=""):
    if not EDIT.connect_material_expressions(src, channel, dest, slot):
        raise RuntimeError(f"{src.get_name()}.{channel} -> {dest.get_name()}.{slot}")


def output(src, slot, channel=""):
    if not EDIT.connect_material_property(src, channel, slot):
        raise RuntimeError(f"Cannot connect {src.get_name()} to {slot}")


def save(obj):
    if not ASSETS.save_loaded_asset(obj, only_if_is_dirty=False):
        raise RuntimeError(f"Cannot save {obj.get_path_name()}")


def import_sky(path):
    if not path.is_file():
        raise RuntimeError(f"Generate the sky image first: {path}")
    task = ue.AssetImportTask()
    for key, value in dict(filename=str(path), destination_path=MAT, destination_name="CitySkyDay",
                           automated=True, save=True, replace_existing=True).items():
        task.set_editor_property(key, value)
    ue.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    texture = ASSETS.load_asset(MAT + "/CitySkyDay")
    if not texture or not isinstance(texture, ue.Texture2D):
        raise RuntimeError("The panoramic sky import failed")
    texture.set_editor_property("srgb", True)
    texture.set_editor_property("compression_settings", ue.TextureCompressionSettings.TC_DEFAULT)
    texture.set_editor_property("address_x", ue.TextureAddress.TA_WRAP)
    texture.set_editor_property("address_y", ue.TextureAddress.TA_CLAMP)
    texture.set_editor_property("lod_group", ue.TextureGroup.TEXTUREGROUP_SKYBOX)
    save(texture)
    return texture


def instance_scalar(mat, slot, default, x, y):
    return node(mat, ue.MaterialExpressionPerInstanceCustomData, x, y,
                data_index=slot, const_default_value=default)


def instance_pair(mat, slot, default, y):
    pair = node(mat, ue.MaterialExpressionAppendVector, -1750, y)
    wire(instance_scalar(mat, slot, default, -1960, y), pair, "A")
    wire(instance_scalar(mat, slot + 1, default, -1960, y + 100), pair, "B")
    return pair


def varying(mat, value, x, y):
    output_value = node(mat, ue.MaterialExpressionVertexInterpolator, x, y)
    wire(value, output_value)
    return output_value


def build_surface(name, blend, white, instanced=False):
    mat = new_material(name)
    masked = blend == ue.BlendMode.BLEND_MASKED
    translucent = blend == ue.BlendMode.BLEND_TRANSLUCENT
    mat.set_editor_property("blend_mode", blend)
    mat.set_editor_property("two_sided", masked or translucent)
    mat.set_editor_property("shading_model", ue.MaterialShadingModel.MSM_UNLIT if translucent
                            else ue.MaterialShadingModel.MSM_DEFAULT_LIT)
    mat.set_editor_property("float_precision_mode", ue.MaterialFloatPrecisionMode.MFPM_FULL)
    mat.set_editor_property("used_with_instanced_static_meshes", instanced)
    if masked:
        mat.set_editor_property("opacity_mask_clip_value", .38)
    uv = node(mat, ue.MaterialExpressionTextureCoordinate, -1400, 0, coordinate_index=0)
    if instanced:
        scaled_uv = node(mat, ue.MaterialExpressionMultiply, -1490, -960)
        wire(uv, scaled_uv, "A")
        wire(instance_pair(mat, 4, 1, -1150), scaled_uv, "B")
        moved = node(mat, ue.MaterialExpressionAdd, -1290, -860)
        wire(scaled_uv, moved, "A")
        wire(instance_pair(mat, 6, 0, -880), moved, "B")
        uv = varying(mat, moved, -1140, -740)
        base = varying(mat, instance_pair(mat, 8, 0, -600), -1320, -560)
        size = varying(mat, instance_pair(mat, 10, 1, -330), -1320, -330)
    else:
        base = node(mat, ue.MaterialExpressionTextureCoordinate, -1150, -180, coordinate_index=1)
        size = node(mat, ue.MaterialExpressionTextureCoordinate, -1400, 240, coordinate_index=2)
    fraction = node(mat, ue.MaterialExpressionFrac, -1180, 0)
    wire(uv, fraction)
    if instanced:
        clamped = node(mat, ue.MaterialExpressionClamp, -1150, -470, min_default=0., max_default=.99999)
        wire(uv, clamped)
        wrap = varying(mat, instance_pair(mat, 12, 1, 0), -1550, -100)
        address = node(mat, ue.MaterialExpressionLinearInterpolate, -980, -200)
        wire(clamped, address, "A")
        wire(fraction, address, "B")
        wire(wrap, address, "Alpha")
        fraction = address
    scaled = node(mat, ue.MaterialExpressionMultiply, -960, 0)
    wire(fraction, scaled, "A")
    wire(size, scaled, "B")
    coords = node(mat, ue.MaterialExpressionAdd, -720, -140)
    wire(scaled, coords, "A")
    wire(base, coords, "B")
    tex = node(mat, ue.MaterialExpressionTextureSampleParameter2D, -440, 0, parameter_name="CityAtlas",
               texture=white, sampler_type=ue.MaterialSamplerType.SAMPLERTYPE_COLOR,
               mip_value_mode=ue.TextureMipValueMode.TMVM_DERIVATIVE)
    wire(coords, tex, "Coordinates")
    # Sampling the derivative of frac(uv) creates a dark or blurry seam in
    # oblique road and roof surfaces. Derive the mip level from tiled UVs.
    for index, (expression, pin) in enumerate(((ue.MaterialExpressionDDX, "DDX(UVs)"),
                                              (ue.MaterialExpressionDDY, "DDY(UVs)"))):
        derivative = node(mat, expression, -1160, 430 + index * 190)
        wire(uv, derivative)
        scaled_derivative = node(mat, ue.MaterialExpressionMultiply, -830, 390 + index * 200)
        wire(derivative, scaled_derivative, "A")
        wire(size, scaled_derivative, "B")
        wire(scaled_derivative, tex, pin)
    tint = node(mat, ue.MaterialExpressionVertexColor, -440, 370)
    vertex_rgb = tint
    if instanced:
        # Fetch instance payloads in the vertex shader once per vertex. This
        # works with ES3.1 mobile vertex factories as well as native SM5.
        instance_rgb = node(mat, ue.MaterialExpressionPerInstanceCustomData3Vector, -1750, 860,
                            data_index=0, const_default_value=ue.LinearColor(1, 1, 1, 1))
        combined_rgb = node(mat, ue.MaterialExpressionMultiply, -1510, 860)
        wire(instance_rgb, combined_rgb, "A")
        wire(tint, combined_rgb, "B")
        vertex_rgb = varying(mat, combined_rgb, -1100, 860)
    albedo = node(mat, ue.MaterialExpressionMultiply, -170, 0)
    wire(tex, albedo, "A", "RGB")
    wire(vertex_rgb, albedo, "B")
    if translucent:
        output(albedo, ue.MaterialProperty.MP_EMISSIVE_COLOR)
    else:
        output(albedo, ue.MaterialProperty.MP_BASE_COLOR)
        # A fixed diffuse sky contribution keeps painted facades legible when
        # the WebGPU mobile path cannot sample a captured sky irradiance map.
        sky_fill = node(mat, ue.MaterialExpressionMultiply, 25, -160, const_b=.18)
        wire(albedo, sky_fill, "A")
        output(sky_fill, ue.MaterialProperty.MP_EMISSIVE_COLOR)
        roughness = node(mat, ue.MaterialExpressionScalarParameter, -140, 280,
                         parameter_name="Roughness", default_value=.84)
        specular = node(mat, ue.MaterialExpressionConstant, -140, 410, r=.23)
        output(roughness, ue.MaterialProperty.MP_ROUGHNESS)
        output(specular, ue.MaterialProperty.MP_SPECULAR)
    if masked or translucent:
        alpha = node(mat, ue.MaterialExpressionMultiply, -150, 560)
        wire(tex, alpha, "A", "A")
        if instanced:
            combined_alpha = node(mat, ue.MaterialExpressionMultiply, -1500, 1060)
            wire(instance_scalar(mat, 3, 1, -1750, 1060), combined_alpha, "A")
            wire(tint, combined_alpha, "B", "A")
            wire(varying(mat, combined_alpha, -1100, 1060), alpha, "B")
        else:
            wire(tint, alpha, "B", "A")
        output(alpha, ue.MaterialProperty.MP_OPACITY_MASK if masked else ue.MaterialProperty.MP_OPACITY)
    save(mat)
    ue.log(f"CITY_MATERIAL {name}: {EDIT.get_num_material_expressions(mat)} expressions, blend={blend}")
    return mat


def build_sky(texture):
    sky = new_material("QuarterSky")
    sky.set_editor_property("shading_model", ue.MaterialShadingModel.MSM_UNLIT)
    sky.set_editor_property("two_sided", True)
    sky.set_editor_property("is_sky", True)
    eye = node(sky, ue.MaterialExpressionCameraVectorWS, -800, 0)
    direction = ue.CustomInput()
    direction.set_editor_property("input_name", "RayToEye")
    latlong = node(sky, ue.MaterialExpressionCustom, -550, 0, description="View-ray spherical UV",
                   inputs=[direction], output_type=ue.CustomMaterialOutputType.CMOT_FLOAT2,
                   code="float3 d = -normalize(RayToEye);\n"
                        "return float2(atan2(d.y,d.x)*0.159154943+0.5, 0.5-asin(clamp(d.z,-1.0,1.0))*0.318309886);")
    wire(eye, latlong, "RayToEye")
    tex = node(sky, ue.MaterialExpressionTextureSample, -280, 0, texture=texture,
               sampler_type=ue.MaterialSamplerType.SAMPLERTYPE_COLOR)
    wire(latlong, tex, "Coordinates")
    output(tex, ue.MaterialProperty.MP_EMISSIVE_COLOR, "RGB")
    save(sky)
    return sky


def build_water():
    water = new_material("CityWater")
    water.set_editor_property("shading_model", ue.MaterialShadingModel.MSM_DEFAULT_LIT)
    water.set_editor_property("tangent_space_normal", False)
    water.set_editor_property("two_sided", True)
    water.set_editor_property("float_precision_mode", ue.MaterialFloatPrecisionMode.MFPM_FULL)
    water.set_editor_property("used_with_instanced_static_meshes", True)
    world = node(water, ue.MaterialExpressionWorldPosition, -1050, 100)
    position = node(water, ue.MaterialExpressionComponentMask, -830, 70, r=True, g=True, b=False, a=False)
    wire(world, position)
    time = node(water, ue.MaterialExpressionTime, -830, 260)
    point = ue.CustomInput()
    point.set_editor_property("input_name", "PositionXY")
    seconds = ue.CustomInput()
    seconds.set_editor_property("input_name", "Seconds")
    waves = node(water, ue.MaterialExpressionCustom, -580, 40, description="Wind ripples in world centimetres",
                 inputs=[point, seconds], output_type=ue.CustomMaterialOutputType.CMOT_FLOAT3,
                 code="float a=sin(dot(PositionXY,float2(0.022,0.011))+Seconds*1.35);\n"
                      "float b=sin(dot(PositionXY,float2(-0.027,0.042))-Seconds*1.78);\n"
                      "float c=sin(dot(PositionXY,float2(0.007,-0.009))+Seconds*.63);\n"
                      "return normalize(float3(.060*a-.033*b+.030*c,.025*a+.043*b-.028*c,1));")
    wire(position, waves, "PositionXY")
    wire(time, waves, "Seconds")
    output(waves, ue.MaterialProperty.MP_NORMAL)
    facing = node(water, ue.MaterialExpressionFresnel, -620, -280, exponent=3.0, base_reflect_fraction=.045)
    deep = node(water, ue.MaterialExpressionConstant3Vector, -620, -620, constant=ue.LinearColor(.060, .155, .150, 1))
    shore = node(water, ue.MaterialExpressionConstant3Vector, -620, -465, constant=ue.LinearColor(.235, .375, .405, 1))
    reflected = node(water, ue.MaterialExpressionLinearInterpolate, -320, -420)
    wire(deep, reflected, "A")
    wire(shore, reflected, "B")
    wire(facing, reflected, "Alpha")
    output(reflected, ue.MaterialProperty.MP_BASE_COLOR)
    rough = node(water, ue.MaterialExpressionConstant, -280, 220, r=.25)
    spec = node(water, ue.MaterialExpressionConstant, -280, 360, r=.48)
    output(rough, ue.MaterialProperty.MP_ROUGHNESS)
    output(spec, ue.MaterialProperty.MP_SPECULAR)
    save(water)
    return water


def place_sky(sky):
    levels = ue.get_editor_subsystem(ue.LevelEditorSubsystem)
    actors = ue.get_editor_subsystem(ue.EditorActorSubsystem)
    if not levels.load_level("/Game/Maps/Quarter"):
        raise RuntimeError("Cannot load /Game/Maps/Quarter")
    existing = actors.get_all_level_actors()
    for actor in existing:
        ue.log(f"CITY_LEVEL_ACTOR {actor.get_actor_label()} ({actor.get_class().get_name()})")
    domes = [actor for actor in existing if actor.get_actor_label() == "Quarter daylight sky"]
    if len(domes) != 1:
        raise RuntimeError("Expected the existing sky dome")
    dome = domes[0]
    dome.set_actor_location(ue.Vector(0, 0, 0), False, False)
    # UE BasicShapes/Sphere has a 50 cm radius. A 50 km dome encloses every
    # v34 town and country zone. View-ray UVs keep distant relief parallax-free.
    dome.set_actor_scale3d(ue.Vector(100000, 100000, 100000))
    mesh = dome.get_component_by_class(ue.StaticMeshComponent)
    mesh.set_material(0, sky)
    mesh.set_cast_shadow(False)
    mesh.set_collision_profile_name("NoCollision")
    place_haze(actors)
    if not levels.save_current_level():
        raise RuntimeError("Cannot save the sky in the map")


def place_haze(actors):
    label = "City distance haze"
    fog = next((a for a in actors.get_all_level_actors() if a.get_actor_label() == label), None)
    if fog is None:
        fog = actors.spawn_actor_from_class(ue.ExponentialHeightFog, ue.Vector(0, 0, 0))
        fog.set_actor_label(label)
    component = fog.get_component_by_class(ue.ExponentialHeightFogComponent)
    # One analytic mobile fog pass, with no volumes or additional textures.
    # Nearby streets retain their colours. Exclude the painted sky at 50 km.
    component.set_volumetric_fog(False)
    component.set_start_distance(6700)
    component.set_fog_density(.17)
    component.set_fog_height_falloff(.001)
    component.set_fog_max_opacity(.87)
    component.set_fog_cutoff_distance(120000)
    component.set_fog_inscattering_color(ue.LinearColor(.488, .610, .663, 1))
    component.set_directional_inscattering_color(ue.LinearColor(0, 0, 0, 1))
    ue.log(f"CITY_HAZE {fog.get_actor_label()}: start 67 m, no volumetric fog")


def main():
    if os.environ.get("SHEBEKINO_HAZE_ONLY") == "1":
        levels = ue.get_editor_subsystem(ue.LevelEditorSubsystem)
        if not levels.load_level("/Game/Maps/Quarter"):
            raise RuntimeError("Cannot load /Game/Maps/Quarter")
        place_haze(ue.get_editor_subsystem(ue.EditorActorSubsystem))
        if not levels.save_current_level():
            raise RuntimeError("Could not save city haze")
        return
    if os.environ.get("SHEBEKINO_WATER_ONLY") == "1":
        build_water()
        ue.log("CITY_WATER_SAVED")
        return
    white = ASSETS.load_asset("/Engine/EngineResources/WhiteSquareTexture")
    if not white:
        raise RuntimeError("Missing default white texture")
    lit_only = os.environ.get("SHEBEKINO_LIT_SURFACES_ONLY") == "1"
    for name, mode in (("CitySurface", ue.BlendMode.BLEND_OPAQUE),
                       ("CityCutout", ue.BlendMode.BLEND_MASKED),
                       ("CityTranslucent", ue.BlendMode.BLEND_TRANSLUCENT)):
        if lit_only and mode == ue.BlendMode.BLEND_TRANSLUCENT:
            continue
        build_surface(name, mode, white)
        build_surface(name.replace("City", "CityInstanced"), mode, white, instanced=True)
    if lit_only:
        ue.log("CITY_LIT_SURFACES_SAVED")
        return
    build_water()
    image = Path(os.environ.get("SHEBEKINO_SKY_PNG", ROOT / "Saved/GeneratedMaterialSources/CitySkyDay.png"))
    sky = build_sky(import_sky(image))
    place_sky(sky)
    ue.log("CITY_MATERIALS_SAVED")


if __name__ == "__main__":
    main()
