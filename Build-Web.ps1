[CmdletBinding()]
param(
    [string]$EngineRoot = (Join-Path (Split-Path $PSScriptRoot) 'UE_5.9'),
    [string]$SdkRoot = (Join-Path (Split-Path $PSScriptRoot) 'emsdk')
)

$ErrorActionPreference = 'Stop'
$engine = Join-Path $EngineRoot 'Engine'
$versionFile = Join-Path $engine 'Build/Build.version'
if (!(Test-Path -LiteralPath $versionFile)) {
    throw "Unreal Engine not found in $EngineRoot. Pass its installation directory with -EngineRoot."
}
$version = Get-Content -LiteralPath $versionFile -Raw | ConvertFrom-Json
if ($version.MajorVersion -ne 5 -or $version.MinorVersion -ne 9) {
    throw "This project requires Unreal Engine 5.9. Selected: $($version.MajorVersion).$($version.MinorVersion)."
}
if (!(Test-Path -LiteralPath (Join-Path $SdkRoot 'upstream/emscripten/emcc.exe'))) {
    throw "Install and activate emsdk 6.0.10 in $SdkRoot, or pass -SdkRoot."
}

$project = Join-Path $PSScriptRoot 'Shebekino.uproject'
$output = Join-Path $PSScriptRoot 'BuildOutput'
$uat = Join-Path $engine 'Build/BatchFiles/RunUAT.bat'
$cache = Join-Path (Split-Path $PSScriptRoot) 'Cache'
$temp = Join-Path $cache 'Temp'
New-Item -ItemType Directory -Force $temp, (Join-Path $cache 'DerivedData') | Out-Null
$env:TEMP = $temp
$env:TMP = $temp
${env:UE-LocalDataCachePath} = Join-Path $cache 'DerivedData'
${env:UE-ZenDataPath} = Join-Path $cache 'Zen'
$env:WASM_EMSDK_ROOT = (Resolve-Path -LiteralPath $SdkRoot).Path
& (Join-Path $SdkRoot 'emsdk_env.ps1')
if ($LASTEXITCODE) { exit $LASTEXITCODE }
$env:EM_CONFIG = Join-Path $SdkRoot '.emscripten'

& $uat Turnkey -command=VerifySdk -platform=Wasm -unattended
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& $uat BuildCookRun "-project=$project" -platform=Wasm -clientconfig=Shipping -build -cook '-ddc=(EnginePak=InstalledEnginePak,Local)' -stage -pak -iostore -package -archive "-archivedirectory=$output" -unattended
if ($LASTEXITCODE) { exit $LASTEXITCODE }

$stage = Join-Path $output 'Wasm'
if (!(Test-Path -LiteralPath (Join-Path $stage 'index.html')) -or
    !(Get-ChildItem -LiteralPath $stage -Filter '*.wasm' -Recurse -File)) {
    throw "The Web archive in $stage is incomplete."
}
& $env:EMSDK_NODE (Join-Path $PSScriptRoot 'Tools/Web/prepare-entry.mjs') $stage
if ($LASTEXITCODE) { exit $LASTEXITCODE }
$checker = Join-Path $engine 'Platforms/Wasm/Build/Tools/deploy/check_stage.py'
if (Test-Path -LiteralPath $checker) {
    & (Join-Path $engine 'Binaries/ThirdParty/Python3/Win64/python.exe') $checker $stage
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
}
Write-Output "Web build: $stage"
