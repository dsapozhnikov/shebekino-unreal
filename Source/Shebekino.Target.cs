using UnrealBuildTool;

public class ShebekinoTarget : TargetRules
{
    public ShebekinoTarget(TargetInfo target) : base(target)
    {
        Type = TargetType.Game;
        DefaultBuildSettings = BuildSettingsVersion.Latest;
        IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
        ExtraModuleNames.Add("Shebekino");
    }
}
