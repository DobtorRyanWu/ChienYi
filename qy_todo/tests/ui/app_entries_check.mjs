#!/usr/bin/env node
/**
 * 主選單入口的畫面檢查（Playwright）。
 * 1.9.0：一個入口「待辦與行事曆」拆成兩個——「行事曆」「待辦事項」（使用者 12-04：把行事曆跟待辦拆開）。
 *
 * 檢查的是使用者看得到的結果：打開應用程式選單，看有哪些入口、排在哪、圖示有沒有出來；
 * 再各點一次，看開的是哪一頁、上方選單有哪幾項。入口數、上方選單的項目都跟伺服器給這個帳號的那一份逐一比對。
 * 任何一項不過或沒跑到都回非 0。只讀，不建也不改資料。
 *
 * 用法（在 odoo18-docker 目錄下；Playwright 用 tests/playwright 裝好的那一份）：
 *   node 3rd-party/qy_todo/tests/ui/app_entries_check.mjs \
 *       --base http://127.0.0.1:8072 --db qy_dev --login admin --password admin
 *
 *   --expect two | none   預設 two＝這個帳號要看得到兩個入口。
 *            none＝這個帳號本來就看不到（公司儀表板的選單白名單沒有列）：確認拆入口之後沒有多出來
 *   --start /odoo/discuss   登入後先開哪一頁再打開應用程式選單（預設 /odoo＝這個帳號的首頁）。
 *            首頁本身開不起來的站用（例：沒帶附件檔的資料庫複本，試算表儀表板讀不到檔會跳錯誤視窗擋住畫面）
 *   --font 20     一開始就把後台字級設成 20px（8072 是 16px，8069 與正式站本來就是 20px）
 *   --mobile      用手機大小（390×844）；手機的上方選單收在別處，只驗入口與各自開的頁面
 *   --shot <檔>   打開應用程式選單時存一張截圖
 */
import { createRequire } from "node:module";
import process from "node:process";

const require = createRequire(new URL("../../../../tests/playwright/package.json", import.meta.url));
const { chromium } = require("playwright");

// ── 參數 ────────────────────────────────────────────────────────────────
const EXPECTATIONS = ["two", "none"];
const DESKTOP_VIEWPORT = { width: 1280, height: 720 };
const MOBILE_VIEWPORT = { width: 390, height: 844 };
const EXIT_FAILED = 1; // 有斷言不過
const EXIT_BROKEN = 2; // 沒跑完（登入不了、畫面沒出來、參數錯）
const WAIT_MS = 30000;
const LOGIN_WAIT_MS = 120000; // 剛重啟的站第一次開登入頁要編資源包
const SHOT_TIMEOUT_MS = 10000;
const SETTLE_MS = 500;
const DEFAULT_START = "/odoo"; // 這個帳號的首頁

// 兩個入口與它們底下該有、不該有的選單
const CALENDAR_APP = "行事曆";
const TODO_APP = "待辦事項";
const OLD_SINGLE_APP = "待辦與行事曆"; // 1.2.0～1.8.0 的一個入口
const NATIVE_CALENDAR_APP = "日曆"; // 原生日曆的圖示（要維持收起來）
const CALENDAR_MENUS = ["行事曆"];
const TODO_MENUS = ["待辦事項", "我的週報", "完成紀錄"];
// 只有管理者看得到的：有出現的話要在對的那一邊
const CALENDAR_ONLY_MENUS = ["設定"];
const TODO_ONLY_MENUS = ["管理"];
const TODO_ACTION_XMLID = "qy_todo.action_qy_todo_mine";
const CALENDAR_ACTION_XMLID = "calendar.action_calendar_event";

// 應用程式選單的按鈕（社群版的下拉、dobtor_web_responsive 的圖示牆、qy_web_shell 的模組總覽都掛在這個外框上）
const APPS_BUTTON = ".o_main_navbar .o_navbar_apps_menu button";
// 手機：導覽列左邊的按鈕先開側欄，側欄最上面的「所有應用程式」才列出入口
const MOBILE_MENU_BUTTON = ".o_main_navbar .o_menu_toggle";
const MOBILE_ALL_APPS = ".o_sidebar_topbar a.btn-primary";
const SECTIONS = ".o_main_navbar .o_menu_sections";
// 入口的元素：圖示牆（dobtor_web_responsive）一格一個連結；社群版是下拉選單裡的一列
const WALL = ".dw_apps_drawer .dw_drawer_body .dw_app_grid";
const WALL_ENTRY = `${WALL} a.dw_app_tile_link`;
const DROPDOWN_ENTRY = ".o_app[data-menu-xmlid]"; // 電腦是下拉選單裡的一列，手機是側欄裡的一列
// 模組總覽（qy_web_shell，2026-12-11 起開發站用這個）：整頁蓋在畫面上，一個模組一格連結。
// 最上面的「釘選」會把釘住的模組重複列一次，所以只讀下面列全部模組的那一區（依類別分區，或自訂排列的那一片）。
const HOME = ".o_qy_home.o_qy_home_visible";
const HOME_ALL = `${HOME} .o_qy_groups, ${HOME} .o_qy_grid[data-list="order"]`;
const HOME_TILE = "a.o_qy_tile_link[data-menu-xmlid]";
const HOME_ENTRY = `${HOME} ${HOME_TILE}`;
const ANY_ENTRY = `${HOME_ENTRY}, ${WALL_ENTRY}, ${DROPDOWN_ENTRY}`;

function parseArgs(argv) {
    const args = { font: null, mobile: false, shot: null, expect: "two", start: DEFAULT_START };
    for (let i = 0; i < argv.length; i++) {
        const key = argv[i];
        if (key === "--mobile") {
            args.mobile = true;
        } else if (key.startsWith("--")) {
            args[key.slice(2)] = argv[++i];
        } else {
            throw new Error(`看不懂的參數：${key}`);
        }
    }
    for (const name of ["base", "db", "login", "password"]) {
        if (!args[name]) {
            throw new Error(`少了 --${name}`);
        }
    }
    if (!EXPECTATIONS.includes(args.expect)) {
        throw new Error(`--expect 只能是 ${EXPECTATIONS.join("／")}`);
    }
    if (args.font !== null && !(Number.parseInt(args.font, 10) > 0)) {
        throw new Error("--font 要給正整數（px）");
    }
    if (!args.start.startsWith("/")) {
        throw new Error("--start 要給站內路徑（/ 開頭）");
    }
    return args;
}

// ── 結果紀錄 ────────────────────────────────────────────────────────────
const results = [];
function check(name, ok, detail = "") {
    results.push({ name, ok: Boolean(ok) });
    console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? `  ｜ ${detail}` : ""}`);
}
function checkEqual(name, actual, expected) {
    check(name, actual === expected, `畫面 ${actual}／應為 ${expected}`);
}
function checkSameList(name, actual, expected) {
    check(name, JSON.stringify(actual) === JSON.stringify(expected), `畫面 ${actual.join("、") || "（空）"}／應為 ${expected.join("、") || "（空）"}`);
}

// ── 畫面上讀東西 ────────────────────────────────────────────────────────
/** 打開應用程式選單，等入口畫出來 */
async function showApps(page, args) {
    // 圖示牆、模組總覽都可以設成「登入後自動打開」（新帳號預設就是）：已經開著就不要再按，按下去是關掉
    await page.waitForTimeout(SETTLE_MS);
    if (!(await page.locator(ANY_ENTRY).count())) {
        if (args.mobile) {
            await page.locator(MOBILE_MENU_BUTTON).first().click();
            await page.locator(MOBILE_ALL_APPS).first().click();
        } else {
            await page.locator(APPS_BUTTON).first().click();
        }
    }
    await page.waitForSelector(ANY_ENTRY, { timeout: WAIT_MS });
    await page.waitForTimeout(SETTLE_MS);
}

/**
 * 打開應用程式選單，回傳「全部入口」那一區畫出來的每一格（照畫面順序）。
 * 圖示牆上面還有「釘選」「最近」兩區會重複列，只讀最後一區（全部）。
 */
async function openApps(page, args) {
    await showApps(page, args);
    return page.evaluate(({ wall, dropdownEntry, homeAll, homeTile }) => {
        const visible = (el) => Boolean(el.offsetWidth || el.offsetHeight);
        const grids = [...document.querySelectorAll(wall)];
        const homeAreas = [...document.querySelectorAll(homeAll)];
        let links;
        let launcher;
        if (homeAreas.length) {
            launcher = "模組總覽";
            links = homeAreas.flatMap((area) => [...area.querySelectorAll(homeTile)]);
        } else if (grids.length) {
            launcher = "圖示牆";
            links = [...grids.at(-1).querySelectorAll("a.dw_app_tile_link")];
        } else {
            launcher = "清單";
            links = [...document.querySelectorAll(dropdownEntry)];
        }
        return {
            launcher,
            entries: links.filter(visible).map((link) => {
                const img = link.querySelector("img");
                return {
                    name: (link.querySelector(".o_qy_tile_name, .dw_app_tile_label") || link).textContent.trim(),
                    xmlid: link.dataset.menuXmlid || "",
                    hasImg: Boolean(img),
                    imgLoaded: Boolean(img && img.complete && img.naturalWidth > 0),
                };
            }),
        };
    }, { wall: WALL, dropdownEntry: DROPDOWN_ENTRY, homeAll: HOME_ALL, homeTile: HOME_TILE });
}

/** 伺服器給這個帳號的入口（選單服務手上的那一份） */
function serverApps(page) {
    return page.evaluate(() =>
        window.odoo.__WOWL_DEBUG__.root.env.services.menu.getApps().map((app) => ({
            id: app.id,
            name: app.name,
            xmlid: app.xmlid,
            icon: app.webIconData || "",
        }))
    );
}

/** 點應用程式選單裡的某個入口（選單要先打開），等它的畫面出來 */
async function clickApp(page, xmlid, readySelector) {
    const onHome = (await page.locator(HOME_ALL).count()) > 0;
    const onWall = !onHome && (await page.locator(WALL).count()) > 0;
    let entry;
    if (onHome) {
        entry = page.locator(HOME_ALL).locator(`a.o_qy_tile_link[data-menu-xmlid="${xmlid}"]`);
    } else if (onWall) {
        entry = page.locator(WALL).last().locator(`a.dw_app_tile_link[data-menu-xmlid="${xmlid}"]`);
    } else {
        entry = page.locator(`${DROPDOWN_ENTRY}[data-menu-xmlid="${xmlid}"]`);
    }
    await entry.first().click();
    await page.waitForSelector(readySelector, { timeout: WAIT_MS });
    await page.waitForTimeout(SETTLE_MS);
}

/** 目前這一頁：在哪個入口、開的是哪個動作、上方選單畫了哪幾項、伺服器說這個入口底下有哪幾項 */
function currentPage(page) {
    return page.evaluate((sectionsSelector) => {
        const env = window.odoo.__WOWL_DEBUG__.root.env;
        const app = env.services.menu.getCurrentApp();
        const tree = app ? env.services.menu.getMenuAsTree(app.id) : null;
        const controller = env.services.action.currentController;
        const sections = document.querySelector(sectionsSelector);
        const visible = (el) => Boolean(el.offsetWidth || el.offsetHeight);
        return {
            appName: app ? app.name : "",
            actionXmlid: (controller && controller.action && controller.action.xml_id) || "",
            serverMenus: tree ? tree.childrenTree.map((child) => child.name) : [],
            shownMenus: sections
                ? [...sections.querySelectorAll(":scope > [data-menu-xmlid]")].filter(visible).map((el) => el.textContent.trim())
                : null,
            title: (document.querySelector(".o_control_panel .o_last_breadcrumb_item") || { textContent: "" }).textContent.trim(),
        };
    }, SECTIONS);
}

// ── 檢查 ────────────────────────────────────────────────────────────────
/** 應用程式選單：兩個入口都在、排在一起、行事曆在前，舊的一個入口不見了 */
async function checkEntries(page, args) {
    const { launcher, entries } = await openApps(page, args);
    const server = await serverApps(page);
    const names = entries.map((entry) => entry.name);
    console.log(`      應用程式選單是「${launcher}」，畫出 ${entries.length} 個入口`);
    check("應用程式選單有畫出入口", entries.length > 0);
    checkEqual("畫出來的入口數＝伺服器給這個帳號的入口數", entries.length, server.length);
    const countOf = (name) => names.filter((item) => item === name).length;
    checkEqual(`沒有舊的入口「${OLD_SINGLE_APP}」`, countOf(OLD_SINGLE_APP), 0);
    checkEqual(`原生「${NATIVE_CALENDAR_APP}」圖示維持收起來`, countOf(NATIVE_CALENDAR_APP), 0);
    if (args.shot) {
        // 截圖是附帶的：它失敗不算檢查不過
        await page
            .screenshot({ path: args.shot, timeout: SHOT_TIMEOUT_MS })
            .catch((error) => console.error(`截圖沒存成：${error.message.split("\n")[0]}`));
    }
    if (args.expect === "none") {
        checkEqual(`這個帳號看不到「${CALENDAR_APP}」入口（跟拆入口前一樣）`, countOf(CALENDAR_APP), 0);
        checkEqual(`這個帳號看不到「${TODO_APP}」入口（跟拆入口前一樣）`, countOf(TODO_APP), 0);
        return null;
    }
    // 「待辦事項」只有一個：我們的入口在，原生待辦事項的圖示維持收起來
    checkEqual(`有一個「${CALENDAR_APP}」入口`, countOf(CALENDAR_APP), 1);
    checkEqual(`有一個「${TODO_APP}」入口`, countOf(TODO_APP), 1);
    const calendarAt = names.indexOf(CALENDAR_APP);
    const todoAt = names.indexOf(TODO_APP);
    if (calendarAt < 0 || todoAt < 0) {
        return null;
    }
    checkEqual(`「${CALENDAR_APP}」的下一格就是「${TODO_APP}」`, todoAt, calendarAt + 1);

    // 圖示：伺服器有給圖、兩張不一樣；選單有畫圖的話（圖示牆）要真的載入
    const iconOf = (xmlid) => (server.find((app) => app.xmlid === xmlid) || { icon: "" }).icon;
    const calendarIcon = iconOf(entries[calendarAt].xmlid);
    const todoIcon = iconOf(entries[todoAt].xmlid);
    check("兩個入口都有圖示", Boolean(calendarIcon) && Boolean(todoIcon), `行事曆 ${calendarIcon.length} 字元、待辦事項 ${todoIcon.length} 字元`);
    check("兩個入口的圖示不一樣", calendarIcon !== todoIcon);
    if (entries[calendarAt].hasImg || entries[todoAt].hasImg) {
        check(`${launcher}上兩個圖示都有載入`, entries[calendarAt].imgLoaded && entries[todoAt].imgLoaded);
    } else {
        console.log("SKIP  這個站的應用程式選單不畫圖示（社群版的清單只有字），圖示有沒有載入不驗");
    }
    return { calendar: entries[calendarAt].xmlid, todo: entries[todoAt].xmlid };
}

/** 上方選單：跟伺服器給的一樣、該有的有、另一邊的沒混進來 */
function checkMenus(label, state, mustHave, mustNotHave, args) {
    for (const name of mustHave) {
        check(`「${label}」底下有「${name}」`, state.serverMenus.includes(name), `伺服器給的：${state.serverMenus.join("、")}`);
    }
    for (const name of mustNotHave) {
        check(`「${label}」底下沒有「${name}」`, !state.serverMenus.includes(name), `伺服器給的：${state.serverMenus.join("、")}`);
    }
    if (args.mobile) {
        console.log(`SKIP  手機的上方選單收在別處，「${label}」畫面上的選單項目不驗`);
        return;
    }
    check(`「${label}」上方選單有畫出來`, state.shownMenus !== null && state.shownMenus.length > 0);
    checkSameList(`「${label}」上方選單畫的＝伺服器給的`, state.shownMenus || [], state.serverMenus);
}

async function checkCalendarApp(page, xmlid, args) {
    await clickApp(page, xmlid, ".o_calendar_renderer");
    const state = await currentPage(page);
    checkEqual(`點「${CALENDAR_APP}」：開的是日曆畫面`, await page.locator(".o_calendar_renderer").count(), 1);
    checkEqual(`點「${CALENDAR_APP}」：開的動作是原生日曆`, state.actionXmlid, CALENDAR_ACTION_XMLID);
    checkEqual(`點「${CALENDAR_APP}」：所在的入口`, state.appName, CALENDAR_APP);
    if (!args.mobile) {
        checkEqual(`點「${CALENDAR_APP}」：抬頭`, state.title, CALENDAR_APP);
    }
    checkMenus(CALENDAR_APP, state, CALENDAR_MENUS, [...TODO_MENUS, ...TODO_ONLY_MENUS], args);
}

async function checkTodoApp(page, xmlid, args) {
    await showApps(page, args);
    // 待辦事項那一頁預設開清單；手機會改開看板
    await clickApp(page, xmlid, ".o_action_manager .o_list_view, .o_action_manager .o_kanban_view");
    const state = await currentPage(page);
    checkEqual(`點「${TODO_APP}」：開的動作是待辦事項那一頁`, state.actionXmlid, TODO_ACTION_XMLID);
    checkEqual(`點「${TODO_APP}」：不是日曆畫面`, await page.locator(".o_calendar_renderer").count(), 0);
    checkEqual(`點「${TODO_APP}」：所在的入口`, state.appName, TODO_APP);
    if (!args.mobile) {
        checkEqual(`點「${TODO_APP}」：抬頭`, state.title, TODO_APP);
    }
    checkMenus(TODO_APP, state, TODO_MENUS, [...CALENDAR_MENUS, ...CALENDAR_ONLY_MENUS], args);
}

// ── 主流程 ──────────────────────────────────────────────────────────────
async function main() {
    const args = parseArgs(process.argv.slice(2));
    const browser = await chromium.launch();
    const context = await browser.newContext({
        viewport: args.mobile ? MOBILE_VIEWPORT : DESKTOP_VIEWPORT,
        hasTouch: args.mobile,
        isMobile: args.mobile,
        locale: "zh-TW",
    });
    if (args.font !== null) {
        await context.addInitScript((px) => {
            const apply = () => {
                const style = document.createElement("style");
                style.textContent = `html { font-size: ${px}px !important; }`;
                document.head.appendChild(style);
            };
            if (document.head) {
                apply();
            } else {
                document.addEventListener("DOMContentLoaded", apply);
            }
        }, Number.parseInt(args.font, 10));
    }
    const page = await context.newPage();
    const pageErrors = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));

    try {
        await page.goto(`${args.base}/web/login?db=${encodeURIComponent(args.db)}`, { timeout: LOGIN_WAIT_MS });
        await page.fill('input[name="login"]', args.login);
        await page.fill('input[name="password"]', args.password);
        await page.locator('form:has(input[name="login"]) button[type="submit"]').click();
        // 登入後不一定落在後台（後台角色帳號會先到手機版首頁），所以只等「離開登入頁」
        await page.waitForURL((url) => !url.pathname.includes("/web/login"), { timeout: LOGIN_WAIT_MS });
        await page.goto(`${args.base}${args.start}`, { timeout: LOGIN_WAIT_MS });
        await page.waitForSelector(args.mobile ? MOBILE_MENU_BUTTON : APPS_BUTTON, { timeout: WAIT_MS });
        await page.waitForFunction(() => window.odoo?.__WOWL_DEBUG__?.root?.env?.services?.menu, null, { timeout: WAIT_MS });
        const fontSize = await page.evaluate(() => getComputedStyle(document.documentElement).fontSize);
        console.log(`      帳號 ${args.login}（預期 ${args.expect}）、後台字級 ${fontSize}${args.mobile ? "、手機大小" : ""}`);

        const found = await checkEntries(page, args);
        if (found) {
            await checkCalendarApp(page, found.calendar, args);
            await checkTodoApp(page, found.todo, args);
        } else if (args.expect === "two") {
            check("兩個入口都點得到（上面沒找到，後面的檢查沒跑）", false);
        }
        checkEqual("沒有跳錯誤視窗", await page.locator(".o_error_dialog, .o_dialog_error").count(), 0);
        check("沒有前端錯誤", pageErrors.length === 0, pageErrors.join(" ／ "));
    } finally {
        await browser.close();
    }

    const failed = results.filter((result) => !result.ok);
    console.log(`\n${results.length - failed.length} 過／${failed.length} 不過（共 ${results.length} 項）`);
    if (!results.length) {
        console.error("一項都沒檢查到");
        return EXIT_BROKEN;
    }
    return failed.length ? EXIT_FAILED : 0;
}

main().then(
    (code) => process.exit(code),
    (error) => {
        console.error(`沒跑完：${error.stack || error}`);
        process.exit(EXIT_BROKEN);
    }
);
