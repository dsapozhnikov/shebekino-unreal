using UnrealBuildTool;

public class Shebekino : ModuleRules
{
    public Shebekino(ReadOnlyTargetRules target) : base(target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PublicDependencyModuleNames.AddRange(new[] { "Core", "CoreUObject", "Engine", "InputCore", "Json" });
        PrivateDependencyModuleNames.AddRange(new[] { "ProceduralMeshComponent", "MeshDescription", "StaticMeshDescription", "MeshConversion" });
    }
}
