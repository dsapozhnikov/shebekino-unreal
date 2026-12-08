// Run after the UE compatibility probe is available, before the loader reads
// ue-args. The loader reuses this probe (and the same native adapter).
(() => {
    const compat = window.ueCompat;
    const browser = compat.browser();
    if (browser.os !== "Windows" || browser.name !== "Chrome") return;

    window.ueStartGate = Promise.resolve(window.ueStartGate).then(async () => {
        const {adapter} = await compat.probe();
        if (adapter?.vendor !== "intel" || adapter.architecture !== "gen-12lp" || adapter.fallback) return;

        const meta = document.querySelector('meta[name="ue-args"]');
        const cvars = "r.CullInstances=0,r.Mobile.AntiAliasing=1,r.AntiAliasingMethod=1,r.EyeAdaptationQuality=0";
        const args = meta.content;
        // UE reads the first -dpcvars value. Keep the project's existing caps
        // and any -CityStop supplied by the hosting Worker.
        meta.content = (args.includes("-dpcvars=")
            ? args.replace("-dpcvars=", "-dpcvars=" + cvars + ",")
            : args + " -dpcvars=" + cvars) + " -WebGPUSubmit=none";
        console.log("SHEBEKINO_GPU_PROFILE intel-gen12lp-chrome");
    }).catch(error => console.warn("Shebekino GPU profile probe:", error));
})();
