import {readFileSync, writeFileSync, existsSync} from "node:fs";
import {join} from "node:path";
import {brotliCompressSync, constants} from "node:zlib";

const page = join(process.argv[2], "index.html");
const source = readFileSync(new URL("./intel-chrome.js", import.meta.url), "utf8").trim();
const anchor = '<script src="wasm-compat.js"></script>';
const marker = '<script id="shebekino-gpu-profile">';
const original = readFileSync(page, "utf8");
if (original.split(anchor).length !== 2) throw new Error("Cannot locate the UE compatibility script");
const clean = original.replace(/\n<script id="shebekino-gpu-profile">[\s\S]*?<\/script>/, "");
const result = clean.replace(anchor, () => anchor + "\n" + marker + "\n" + source + "\n</script>");
writeFileSync(page, result);
if (existsSync(page + ".br")) {
    writeFileSync(page + ".br", brotliCompressSync(Buffer.from(result), {
        params: {[constants.BROTLI_PARAM_QUALITY]: 6}
    }));
}
