// 前端共用判斷（static/src/js/wl_overview_logic.js）對共用案例表的檢查。
// Python 那一半在 tests/test_overview.py（Odoo 測試會跑）；這一半要手動跑：
//     node water_level_core/tests/js/check_overview_logic.mjs
// 退出碼：0＝全過；1＝有案例不一致；2＝案例表是空的或讀不到（視同失敗，不可靜默通過）。
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const moduleRoot = join(here, "..", "..");
const TOLERANCE = 1e-6;

// 這支檔案是 Odoo 的 ES module（開頭有 @odoo-module 註解，沒有 import），node 可以直接當 ESM 載入
const src = readFileSync(join(moduleRoot, "static/src/js/wl_overview_logic.js"), "utf8");
const logic = await import("data:text/javascript;charset=utf-8," + encodeURIComponent(src));

let table;
try {
    table = JSON.parse(readFileSync(join(here, "..", "data", "level_state_cases.json"), "utf8"));
} catch (err) {
    console.error("讀不到案例表：", err.message);
    process.exit(2);
}
const cases = table.cases || [];
if (!cases.length) {
    console.error("案例表是空的");
    process.exit(2);
}

let failed = 0;
for (const c of cases) {
    const state = logic.levelStateFor(c.value, c.levels, c.direction);
    const margin = logic.alertMarginFor(c.value, c.levels, c.direction);
    const gotLine = margin ? margin.line : null;
    const gotMargin = margin ? margin.value : 0;
    const ok = state === c.state && gotLine === c.margin_line && Math.abs(gotMargin - c.margin) < TOLERANCE;
    if (!ok) {
        failed += 1;
        console.error(`✗ ${c.name}：等級 ${state}（應為 ${c.state}）、下一級 ${gotLine}（應為 ${c.margin_line}）、距離 ${gotMargin}（應為 ${c.margin}）`);
    }
}
console.log(`[check_overview_logic] ${cases.length} 個案例，失敗 ${failed} 個`);
process.exit(failed ? 1 : 0);
