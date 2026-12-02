using UnrealBuildTool;

public class ShebekinoEditorTarget : TargetRules
{
    public ShebekinoEditorTarget(TargetInfo target) : base(target)
    {
        Type = TargetType.Editor;
        DefaultBuildSettings = BuildSettingsVersion.Latest;
        IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
        ExtraModuleNames.Add("Shebekino");
    }
}
