#!/usr/bin/env node
/**
 * 日曆「我的待辦」圖層與滾輪換月的畫面檢查（Playwright；容器裡沒有瀏覽器，寫不了 Odoo 內建的畫面測試）。
 * 1.7.0 起也檢查：行事曆的抬頭、「新增」下拉（行程／待辦）、有填時間的待辦、右上角的「活動」畫面。
 * 1.8.0 起也檢查行事曆互通：原生日曆畫出工程事項、工程行事曆畫出自己的行程（開關、拖不動、點了開它自己的表單）。
 *
 * 斷言都打在使用者看得到的結果上，筆數跟伺服器回的逐一比對；
 * 任何一項不過、沒跑到、或這個月沒有待辦可驗，都回非 0。只讀資料庫，不建也不改資料
 * （會動到的只有瀏覽器自己記的「顯示待辦」開關與右側欄寬度，結束前還原）。
 *
 * 用法（在 odoo18-docker 目錄下；Playwright 用 tests/playwright 裝好的那一份）：
 *   node 3rd-party/qy_todo/tests/ui/calendar_layer_check.mjs \
 *       --base http://127.0.0.1:8072 --db qy_dev --login admin --password admin --page native
 *
 *   --page   native  原生日曆（主選單的「行事曆」）           → 要有圖層
 *            office  工程行事曆（工程管理 > 行事曆；要裝 qy_todo_office）→ 要有圖層
 *            tasks   所有任務的日曆                              → 不該有圖層，只有滾輪換月
 *            todo    「待辦事項」自己的日曆                      → 不該有圖層（不然同一筆畫兩次）
 *   --expect layer | none | denied   預設：native／office 是 layer，其餘是 none。
 *            denied＝這個帳號叫不到待辦資料（公司儀表板的方法閘門）：不該有圖層、也不該跳錯誤視窗
 *   --month 2026-11  先切到這個月再檢查（這個月沒有日曆自己的紀錄或待辦可驗時用）
 *   --cids 1-4       這次登入要開哪幾家公司（公司 id 用 - 連起來，同 Odoo 的 cids cookie；
 *                    日曆的紀錄屬於帳號預設公司以外的公司時用）
 *   --font 20     一開始就把後台字級設成 20px（8072 是 16px，8069 與正式站本來就是 20px）
 *   --mobile      用手機大小（390×844）檢查細列上的「我的待辦 N」與上下滑換月
 *   --timed       這段日期一定要有「有填時間」的待辦可驗（沒有就算不過）；不加的話沒有就只印 SKIP
 *   --interop on | off   行事曆互通：native／office 該不該畫出別張行事曆的東西。預設 on（這段日期沒有可驗的就算不過）；
 *                 off＝這個站沒有另一張行事曆（例：沒裝 construction_office 的 8072），不該有來源開關、也不該畫出來
 *   --shot <檔>   結束前存一張截圖
 */
import { createRequire } from "node:module";
import process from "node:process";

const require = createRequire(new URL("../../../../tests/playwright/package.json", import.meta.url));
const { chromium } = require("playwright");

// ── 參數 ────────────────────────────────────────────────────────────────
const PAGES = {
    native: { path: "/odoo/calendar", expect: "layer" },
    office: { path: "/odoo/action-construction_office.action_calendar_event", expect: "layer" },
    tasks: { path: "/odoo/action-project.action_view_all_task?view_type=calendar", expect: "none" },
    todo: { path: "/odoo/action-qy_todo.action_qy_todo_mine?view_type=calendar", expect: "none" },
};
const EXPECTATIONS = ["layer", "none", "denied"];
const DESKTOP_VIEWPORT = { width: 1280, height: 720 };
const MOBILE_VIEWPORT = { width: 390, height: 844 };
const EXIT_FAILED = 1; // 有斷言不過
const EXIT_BROKEN = 2; // 沒跑完（登入不了、畫面沒出來、參數錯）

const WAIT_MS = 30000;
const SHOT_TIMEOUT_MS = 10000;
// 滾輪／滑動之後最多等這麼久讓月份換過去（換月份要重新向伺服器取資料，待辦多的帳號會超過 1 秒）
const MONTH_CHANGE_WAIT_MS = 8000;
// 月份換了之後再等這麼久才讀：確認沒有多跳一個月；也比 month_scroll.js 的 WHEEL_GESTURE_GAP_MS（300）長，
// 下一次滾動才算新的一次
const SETTLE_MS = 700;
const WHEEL_DELTA = 120; // 滑鼠滾一格
const RESIZE_DRAG_PX = 80; // 分隔條往左拖這麼遠
const RESIZE_TOLERANCE_PX = 3;
const SWIPE_DISTANCE_PX = 200; // 手指上下滑的距離（month_scroll.js 要 60 以上）
const SWIPE_STEPS = 6;
const MAX_MONTH_STEPS = 36; // --month 最多往前或往後按幾次
const DRAG_DAYS = 2; // 試著把待辦橫條往右拖幾格
const DRAG_STEPS = 8;
const DIALOG = ".o_dialog .modal-content";
// 1.7.0：「新增」下拉、右上角的「活動」畫面
const PAGE_TITLE = "行事曆";
const CREATE_MENU = ".o_control_panel .o_qy_create_menu";
const CREATE_NATIVE_ITEM = ".o_qy_create_native";
const CREATE_TODO_ITEM = ".o_qy_create_todo";
const CREATE_NATIVE_LABELS = { native: "行程", office: "工程事項" };
const CREATE_TODO_LABEL = "待辦";
const SAMPLE_TIME = "15:00"; // 新增待辦視窗裡試選的時間（不存檔）
const ACTIVITIES_SWITCH = ".o_cp_switch_buttons .o_switch_view.o_qy_activities";
const CALENDAR_SWITCH = ".o_cp_switch_buttons .o_switch_view.o_calendar";
const ACTIVITIES_VIEW = ".o_qy_activities_view";
const ACTIVITIES_LABEL = "活動";
const LIST_PAGE_SIZE = 80; // 清單一頁幾筆（核心預設）
const SLOT_TOLERANCE_PX = 3; // 週檢視：待辦的上緣跟那個時段的格線最多差幾 px
// 1.8.0 行事曆互通：別張行事曆畫進來的東西
const SOURCE_BAR = ".o_calendar_renderer .fc-event.o_qy_source_event";
const SOURCE_TOGGLE = ".o_control_panel .o_qy_source_toggle, .o_calendar_header .o_qy_source_toggle";
const SOURCE_KEY_PREFIX = "qysrc_"; // 來源的紀錄在格子裡的事件編號字首，後面接「模型_id」
const INTEROP_MODES = ["on", "off"];
// 每一頁自己的模型
const PAGE_MODELS = { native: "calendar.event", office: "construction.calendar.event" };
// 每一頁該畫出的來源：模型、開關上的字、是不是只列自己有參加的（mine）
const PAGE_SOURCES = {
    native: { model: "construction.calendar.event", label: "工程事項", mine: false },
    office: { model: "calendar.event", label: "行程", mine: true },
};

function parseArgs(argv) {
    const args = { font: null, mobile: false, timed: false, shot: null, expect: null, month: null, cids: null, interop: "on" };
    for (let i = 0; i < argv.length; i++) {
        const key = argv[i];
        if (key === "--mobile") {
            args.mobile = true;
        } else if (key === "--timed") {
            args.timed = true;
        } else if (key.startsWith("--")) {
            args[key.slice(2)] = argv[++i];
        } else {
            throw new Error(`看不懂的參數：${key}`);
        }
    }
    for (const name of ["base", "db", "login", "password", "page"]) {
        if (!args[name]) {
            throw new Error(`少了 --${name}`);
        }
    }
    if (!PAGES[args.page]) {
        throw new Error(`--page 只能是 ${Object.keys(PAGES).join("／")}`);
    }
    args.expect = args.expect || PAGES[args.page].expect;
    if (!EXPECTATIONS.includes(args.expect)) {
        throw new Error(`--expect 只能是 ${EXPECTATIONS.join("／")}`);
    }
    if (!INTEROP_MODES.includes(args.interop)) {
        throw new Error(`--interop 只能是 ${INTEROP_MODES.join("／")}`);
    }
    if (args.font !== null && !(Number.parseInt(args.font, 10) > 0)) {
        throw new Error("--font 要給正整數（px）");
    }
    if (args.month !== null && !/^\d{4}-\d{2}$/.test(args.month)) {
        throw new Error("--month 的格式是 2026-11");
    }
    if (args.cids !== null && !/^\d+(-\d+)*$/.test(args.cids)) {
        throw new Error("--cids 的格式是 1-4");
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

// ── 畫面上讀東西 ────────────────────────────────────────────────────────
/** 月檢視正在看的月份（"2026-12"）：格子裡第一個屬於本月的日期 */
function shownMonth(page) {
    return page.evaluate(() => {
        const cell = document.querySelector(".o_calendar_renderer .fc-daygrid-day:not(.fc-day-other)[data-date]");
        return cell ? cell.dataset.date.slice(0, 7) : null;
    });
}

/**
 * 跟日曆取資料同一段日期：月格子的第一格到最後一格。
 * 核心的月檢視固定取六週（CalendarModel.computeRange），格子也固定畫六列——最後一列整列都是下個月的日期時也算在內
 * （1.7.0 以前這裡只算「含有本月日期的那幾週」，最後一列有東西時畫面會比伺服器多，1.8.0 驗互通時查到）
 */
function shownRange(page) {
    return page.evaluate(() => {
        const cells = [...document.querySelectorAll(".o_calendar_renderer .fc-daygrid-body .fc-daygrid-day[data-date]")];
        if (!cells.length) {
            return null;
        }
        return [cells[0].dataset.date, cells[cells.length - 1].dataset.date];
    });
}

/** 做一個動作（滾輪或滑動），等月份換過去並穩定下來，回傳最後看到的月份；沒換就回原本的月份 */
async function monthAfter(page, action) {
    const before = await shownMonth(page);
    await action();
    await page
        .waitForFunction(
            (month) => {
                const cell = document.querySelector(
                    ".o_calendar_renderer .fc-daygrid-day:not(.fc-day-other)[data-date]"
                );
                return cell && cell.dataset.date.slice(0, 7) !== month;
            },
            before,
            { timeout: MONTH_CHANGE_WAIT_MS }
        )
        .catch(() => {}); // 等不到＝沒換月份，交給呼叫的人比對
    await page.waitForTimeout(SETTLE_MS);
    return shownMonth(page);
}

function addMonths(month, delta) {
    const [year, monthNumber] = month.split("-").map(Number);
    const date = new Date(Date.UTC(year, monthNumber - 1 + delta, 1));
    return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, "0")}`;
}

/** 伺服器說這段日期有哪些待辦（跟畫面呼叫的是同一支方法、同一個使用者） */
async function serverTodoData(page, [start, end]) {
    const reply = await page.evaluate(
        async ([dateFrom, dateTo]) => {
            const jsonRpc = async (url, params) => {
                const response = await fetch(url, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ jsonrpc: "2.0", method: "call", params }),
                });
                return response.json();
            };
            // 跟畫面用同一份使用者設定（時區、語言、公司）：「今天」是哪一天會影響哪些算逾期
            const session = await jsonRpc("/web/session/get_session_info", {});
            return jsonRpc("/web/dataset/call_kw/mail.activity/qy_todo_calendar_data", {
                model: "mail.activity",
                method: "qy_todo_calendar_data",
                args: [dateFrom, dateTo],
                kwargs: { context: session.result.user_context },
            });
        },
        [start, end]
    );
    return reply.error ? { denied: reply.error.data?.name || "error" } : reply.result;
}

const count = (page, selector) => page.locator(selector).count();
const TODO_BAR = ".o_calendar_renderer .fc-event.o_qy_todo_event";

// ── 各項檢查 ────────────────────────────────────────────────────────────
async function gotoMonthView(page) {
    await page.waitForSelector(".o_calendar_renderer", { timeout: WAIT_MS });
    if (!(await count(page, ".o_calendar_renderer .fc-dayGridMonth-view"))) {
        await page.locator(".o_view_scale_selector button").first().click();
        await page.locator(".o_scale_button_month").click();
    }
    await page.waitForSelector(".o_calendar_renderer .fc-dayGridMonth-view", { timeout: WAIT_MS });
}

/**
 * 把月格子裡捲得動的地方捲到底（"bottom"）或頂（"top"）。
 * 事情多、字又大的時候月格子自己會出現捲軸；設計上是先捲格子、捲到底才換月份（month_scroll.js），
 * 所以要驗換月份，得先站在「已經捲到底／頂」的位置
 */
function scrollGridTo(page, edge) {
    return page.evaluate((toBottom) => {
        for (const el of document.querySelectorAll(".o_calendar_renderer, .o_calendar_renderer *")) {
            if (el.scrollHeight > el.clientHeight && ["auto", "scroll"].includes(getComputedStyle(el).overflowY)) {
                el.scrollTop = toBottom ? el.scrollHeight : 0;
            }
        }
    }, edge === "bottom");
}

/** 用工具列的上一段／下一段（手機沒有這兩顆，用「今天」旁的左右滑不好控制，所以手機不支援）切到指定月份 */
async function gotoMonth(page, wanted) {
    for (let step = 0; step < MAX_MONTH_STEPS; step++) {
        const current = await shownMonth(page);
        if (current === wanted) {
            return;
        }
        const button = current < wanted ? ".o_calendar_button_next" : ".o_calendar_button_prev";
        await monthAfter(page, () => page.locator(button).click());
    }
    throw new Error(`切不到 ${wanted}（現在是 ${await shownMonth(page)}）`);
}

/** 滾輪往下＝下個月、往上＝回來；一次只換一個月 */
async function checkWheel(page) {
    const grid = await page.locator(".o_calendar_renderer").boundingBox();
    const before = await shownMonth(page);
    await page.mouse.move(grid.x + grid.width / 2, grid.y + grid.height / 2);
    await scrollGridTo(page, "bottom");
    const after = await monthAfter(page, () => page.mouse.wheel(0, WHEEL_DELTA));
    checkEqual("月檢視滾輪往下：換到下個月（只換一個月）", after, addMonths(before, 1));
    await scrollGridTo(page, "top");
    const back = await monthAfter(page, () => page.mouse.wheel(0, -WHEEL_DELTA));
    // 往下那一步沒換成功的話，這一步「回到原本」是假的通過，直接算不過
    check("月檢視滾輪往上：回到原本的月份", after !== before && back === before, `畫面 ${back}／應為 ${before}`);
}

/** 手機：手指往上滑＝下個月、往下滑＝回來 */
async function checkSwipe(page) {
    const client = await page.context().newCDPSession(page);
    const grid = await page.locator(".o_calendar_renderer").boundingBox();
    const x = Math.round(grid.x + grid.width / 2);
    const middle = Math.round(grid.y + grid.height / 2);
    async function swipe(fromY, toY) {
        await client.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y: fromY }] });
        for (let step = 1; step <= SWIPE_STEPS; step++) {
            const y = Math.round(fromY + ((toY - fromY) * step) / SWIPE_STEPS);
            await client.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y }] });
        }
        await client.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    }
    const before = await shownMonth(page);
    await scrollGridTo(page, "bottom");
    const after = await monthAfter(page, () => swipe(middle + SWIPE_DISTANCE_PX / 2, middle - SWIPE_DISTANCE_PX / 2));
    checkEqual("手機月檢視往上滑：換到下個月", after, addMonths(before, 1));
    await scrollGridTo(page, "top");
    const back = await monthAfter(page, () => swipe(middle - SWIPE_DISTANCE_PX / 2, middle + SWIPE_DISTANCE_PX / 2));
    check("手機月檢視往下滑：回到原本的月份", after !== before && back === before, `畫面 ${back}／應為 ${before}`);
}

/** 這張日曆應該有圖層：清單、筆數、橫條、開關、拖寬 */
async function checkLayer(page, args) {
    const { mobile } = args;
    const range = await shownRange(page);
    const data = await serverTodoData(page, range);
    if (data.denied) {
        check("伺服器回得出待辦資料", false, `被擋：${data.denied}（這個帳號要用 --expect denied）`);
        return;
    }
    const period = data.items.filter((item) => item.state !== "overdue");
    const expectedCount = data.overdue_count + period.length;
    console.log(
        `      伺服器：${range[0]}～${range[1]} 重疊 ${data.items.length} 筆（本期 ${period.length}）、` +
            `逾期共 ${data.overdue_count} 筆（清單列 ${data.overdue.length}）`
    );
    // 空的不能當作通過：沒有待辦就驗不到橫條
    check("這段日期有待辦可驗（沒有就換一個有待辦的帳號或月份）", data.items.length > 0, `${data.items.length} 筆`);

    if (mobile) {
        const entry = page.locator(".o_qy_todo_mobile_entry");
        check("手機細列有「我的待辦」", (await entry.count()) === 1 && (await entry.isVisible()));
        if (await entry.count()) {
            const shown = Number.parseInt(await page.locator(".o_qy_todo_mobile_count").innerText(), 10);
            checkEqual("手機細列的筆數＝逾期總數＋本期", shown, expectedCount);
        }
    } else {
        const panel = page.locator(".o_calendar_sidebar .o_qy_todo_panel");
        check("右側欄有「我的待辦」清單", (await panel.count()) === 1 && (await panel.isVisible()));
        if (await panel.count()) {
            const badge = Number.parseInt(await page.locator(".o_qy_todo_panel_count").innerText(), 10);
            checkEqual("清單抬頭的筆數＝逾期總數＋本期", badge, expectedCount);
            checkEqual(
                "清單列出的筆數＝列出的逾期＋本期",
                await count(page, ".o_qy_todo_panel .o_qy_todo_panel_item"),
                data.overdue.length + period.length
            );
            const first = panel.evaluate((el) => el.parentElement.firstElementChild === el);
            check("「我的待辦」在右側欄最上面", await first);
        }
    }

    // 格子裡的橫條：有待辦就要畫得出來，而且每一條的標題都是伺服器回的待辦
    const titles = new Set(data.items.map((item) => item.title));
    const barTitles = await page.locator(`${TODO_BAR} .o_event_title`).allTextContents();
    const bars = await count(page, TODO_BAR);
    check("格子裡畫出待辦橫條", data.items.length > 0 && bars > 0, `${bars} 條`);
    check(
        "每一條橫條都對得上伺服器回的待辦",
        barTitles.every((title) => titles.has(title.trim())),
        barTitles.filter((title) => !titles.has(title.trim())).join("、")
    );

    // 開關：關掉橫條消失、清單不受影響；再打開數量跟原本一樣
    const toggle = page.locator(mobile ? ".o_qy_todo_mobile_toggle" : ".o_qy_todo_calendar_toggle");
    check("有「我的待辦」開關", (await toggle.count()) === 1 && (await toggle.isVisible()));
    if (await toggle.count()) {
        await toggle.click();
        await page.waitForFunction((selector) => !document.querySelector(selector), TODO_BAR, { timeout: WAIT_MS });
        checkEqual("開關關掉：橫條消失", await count(page, TODO_BAR), 0);
        await toggle.click();
        await page.waitForSelector(TODO_BAR, { timeout: WAIT_MS });
        checkEqual("開關再打開：橫條數量跟原本一樣", await count(page, TODO_BAR), bars);
    }

    if (!mobile) {
        await checkTodoActions(page);
        await checkResizer(page);
        await checkTimedTodos(page, args, data);
    }
}

/** 等視窗打開、確認裡面是表單，再關掉（不存檔）；回傳有沒有開成 */
async function dialogOpensAndCloses(page, { waitForBars = true } = {}) {
    const opened = await page
        .waitForSelector(`${DIALOG} .o_form_view`, { timeout: WAIT_MS })
        .then(() => true, () => false);
    if (opened) {
        await closeDialog(page);
        if (waitForBars) {
            // 關掉後日曆會重讀一次，等橫條回來再做下一步
            await page.waitForSelector(TODO_BAR, { timeout: WAIT_MS });
        }
    }
    return opened;
}

async function closeDialog(page) {
    await page.locator(`${DIALOG} .modal-header .btn-close`).first().click();
    await page.waitForSelector(DIALOG, { state: "detached", timeout: WAIT_MS });
}

/** 抬頭（麵包屑最後一段）要叫「行事曆」，不是「會議」 */
async function checkTitle(page) {
    const title = await page.locator(".o_control_panel .o_last_breadcrumb_item").first().innerText();
    checkEqual("抬頭叫「行事曆」", title.trim(), PAGE_TITLE);
}

/** 工具列的「新增」下拉：第一項是這張日曆自己的東西、第二項是待辦，各自開對的畫面 */
async function checkCreateMenu(page, args) {
    const menu = page.locator(CREATE_MENU);
    const present = (await menu.count()) === 1 && (await menu.isVisible());
    check("工具列有「新增」下拉", present);
    if (!present) {
        return;
    }
    await menu.click();
    const nativeItem = page.locator(CREATE_NATIVE_ITEM);
    const todoItem = page.locator(CREATE_TODO_ITEM);
    await todoItem.waitFor({ state: "visible", timeout: WAIT_MS });
    checkEqual("新增下拉第一項", (await nativeItem.innerText()).trim(), CREATE_NATIVE_LABELS[args.page]);
    checkEqual("新增下拉第二項", (await todoItem.innerText()).trim(), CREATE_TODO_LABEL);
    if (args.mobile) {
        await page.keyboard.press("Escape");
        return;
    }

    // 第二項：新增待辦的視窗，裡面有「時間」；選了時間才出現「到時間通知」
    await todoItem.click();
    const wizard = await page.waitForSelector(`${DIALOG} .o_form_view`, { timeout: WAIT_MS }).then(() => true, () => false);
    check("新增 > 待辦：開新增待辦視窗", wizard);
    if (wizard) {
        const timeField = `${DIALOG} .o_field_widget[name="due_time"]`;
        const notifyField = `${DIALOG} .o_field_widget[name="notify"]`;
        checkEqual("新增待辦視窗有「時間」欄位", await count(page, timeField), 1);
        checkEqual("沒填時間：不顯示「到時間通知」", await count(page, notifyField), 0);
        if (await count(page, timeField)) {
            await page.locator(`${timeField} select`).selectOption({ label: SAMPLE_TIME });
            await page.waitForSelector(notifyField, { timeout: WAIT_MS }).catch(() => {});
            checkEqual("選了時間：出現「到時間通知」", await count(page, notifyField), 1);
        }
        await closeDialog(page); // 不存檔
        await page.waitForSelector(TODO_BAR, { timeout: WAIT_MS });
    }

    // 第一項：跟以前按「新增」一樣。原生日曆是換到完整的會議表單，工程行事曆是跳表單視窗
    await menu.click();
    await nativeItem.waitFor({ state: "visible", timeout: WAIT_MS });
    await nativeItem.click();
    const formInDialog = `${DIALOG} .o_form_view`;
    const formInPage = ".o_action_manager > .o_action .o_form_view, .o_action_manager > .o_view_controller.o_form_view";
    await page.waitForSelector(`${formInDialog}, ${formInPage}`, { timeout: WAIT_MS }).catch(() => {});
    if (await count(page, formInDialog)) {
        check(`新增 > ${CREATE_NATIVE_LABELS[args.page]}：開表單`, true, "表單視窗");
        await closeDialog(page);
        await page.waitForSelector(TODO_BAR, { timeout: WAIT_MS });
    } else {
        const opened = (await count(page, ".o_action_manager .o_form_view")) > 0;
        check(`新增 > ${CREATE_NATIVE_LABELS[args.page]}：開表單`, opened, "完整表單");
        // 什麼都沒填，回上一頁（空白的新紀錄不會被存起來）
        await page.goBack();
        await gotoMonthView(page);
        if (args.month) {
            await gotoMonth(page, args.month);
        }
        await page.waitForSelector(TODO_BAR, { timeout: WAIT_MS });
    }
}

/** 有填時間的待辦：月檢視畫在截止日那一格並寫出時間、右側清單寫時間、週檢視落在那個時段 */
async function checkTimedTodos(page, args, data) {
    const timed = data.items.filter((item) => item.time);
    if (!timed.length) {
        if (args.timed) {
            check("這段日期有「有填時間」的待辦可驗", false, "0 筆（--timed 要求一定要有）");
        } else {
            console.log("SKIP  有填時間的待辦：這段日期沒有可驗的（要強制驗就加 --timed）");
        }
        return;
    }
    const item = timed[0];
    const eventSelector = `.fc-event[data-event-id="qytodo_${item.id}"]`;
    const shortTime = item.time.replace(/^0/, "");
    const inCell = await count(page, `.fc-daygrid-day[data-date="${item.deadline}"] ${eventSelector}`);
    check("有時間的待辦：月檢視畫在截止日那一格", inCell >= 1, `${item.deadline} 那一格 ${inCell} 個`);
    const barText = inCell ? await page.locator(eventSelector).first().innerText() : "";
    check("有時間的待辦：月檢視的橫條寫出時間", barText.includes(shortTime), `「${barText.replace(/\s+/g, " ").trim()}」要有 ${item.time}`);
    const panelTime = page.locator(`.o_qy_todo_panel_item[data-todo-id="${item.id}"] .o_qy_todo_panel_time`).first();
    checkEqual("有時間的待辦：右側清單在標題前寫時間", (await panelTime.count()) ? (await panelTime.innerText()).trim() : "(沒有)", item.time);

    // 週檢視：落在截止日那一欄、上緣對齊那個時段的格線
    // 切到週檢視看到的是「畫面正在看的那個月」裡的一週：只有正在看本月、截止日又是今天時，切過去才會剛好是那一週
    const today = await page.evaluate(() => document.querySelector(".fc-day-today[data-date]")?.dataset.date || null);
    if (item.deadline !== today || (await shownMonth(page)) !== item.deadline.slice(0, 7)) {
        console.log(`SKIP  有時間的待辦在週檢視的位置：截止日 ${item.deadline} 不在切過去會看到的那一週，沒有驗`);
        return;
    }
    await page.locator(".o_view_scale_selector button").first().click();
    await page.locator(".o_scale_button_week").click();
    await page.waitForSelector(".o_calendar_renderer .fc-timeGridWeek-view", { timeout: WAIT_MS });
    await page.waitForSelector(eventSelector, { timeout: WAIT_MS }).catch(() => {});
    const position = await page.evaluate(
        ([selector, slot]) => {
            const event = document.querySelector(`.fc-timegrid-col ${selector}`);
            const line = document.querySelector(`.fc-timegrid-slot-lane[data-time="${slot}:00"]`);
            if (!event || !line) {
                return null;
            }
            return {
                column: event.closest(".fc-timegrid-col").dataset.date,
                offset: Math.abs(event.getBoundingClientRect().top - line.getBoundingClientRect().top),
            };
        },
        [eventSelector, item.time]
    );
    check(
        "有時間的待辦：週檢視落在截止日那一欄的那個時段",
        Boolean(position) && position.column === item.deadline && position.offset <= SLOT_TOLERANCE_PX,
        position ? `欄 ${position.column}、離 ${item.time} 的格線 ${position.offset.toFixed(1)}px` : "時段格子裡找不到這筆"
    );
    await page.locator(".o_view_scale_selector button").first().click();
    await page.locator(".o_scale_button_month").click();
    await page.waitForSelector(".o_calendar_renderer .fc-dayGridMonth-view", { timeout: WAIT_MS });
    await page.waitForSelector(TODO_BAR, { timeout: WAIT_MS });
}

/** 伺服器說指派給這個帳號的活動有幾筆（跟「活動」畫面同一個範圍） */
async function serverActivityCount(page) {
    const reply = await page.evaluate(async () => {
        const jsonRpc = async (url, params) => {
            const response = await fetch(url, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ jsonrpc: "2.0", method: "call", params }),
            });
            return response.json();
        };
        const session = await jsonRpc("/web/session/get_session_info", {});
        return jsonRpc("/web/dataset/call_kw/mail.activity/search_count", {
            model: "mail.activity",
            method: "search_count",
            args: [[["user_id", "=", session.result.uid]]],
            kwargs: { context: session.result.user_context },
        });
    });
    if (reply.error) {
        throw new Error(`問不到活動筆數：${reply.error.data?.name || reply.error.message}`);
    }
    return reply.result;
}

/** 右上角切換鈕的「活動」：切過去列出指派給自己的全部活動，點一筆開待辦表單，再切回日曆 */
async function checkActivitiesView(page, args) {
    const entry = page.locator(ACTIVITIES_SWITCH);
    const present = (await entry.count()) === 1 && (await entry.isVisible());
    check("右上角切換鈕有「活動」", present);
    if (!present) {
        return;
    }
    checkEqual("切換鈕的名稱", await entry.getAttribute("data-tooltip"), ACTIVITIES_LABEL);
    await entry.click();
    const shown = await page
        .waitForSelector(`${ACTIVITIES_VIEW} .o_list_renderer`, { timeout: WAIT_MS })
        .then(() => true, () => false);
    check("切到「活動」：出現清單", shown);
    if (!shown) {
        return;
    }
    const expected = await serverActivityCount(page);
    if (args.expect === "layer") {
        // 空的不能當作通過：要驗筆數與點開，得有活動。取不到待辦的帳號（denied）本來就可能一筆都沒有，只驗切得過去
        check("這個帳號有活動可驗", expected > 0, `${expected} 筆`);
    }
    await page.waitForFunction(
        ([selector, want]) => document.querySelectorAll(selector).length === want,
        [`${ACTIVITIES_VIEW} .o_list_renderer tbody tr.o_data_row`, Math.min(expected, LIST_PAGE_SIZE)],
        { timeout: WAIT_MS }
    ).catch(() => {});
    checkEqual("活動畫面第一頁的筆數", await count(page, `${ACTIVITIES_VIEW} .o_list_renderer tbody tr.o_data_row`), Math.min(expected, LIST_PAGE_SIZE));
    if (expected > 0) {
        // 一筆都沒有時清單不畫分頁，沒有總筆數可比
        const total = page.locator(`${ACTIVITIES_VIEW} .o_pager_limit`).first();
        checkEqual("活動畫面的總筆數＝伺服器回的", (await total.count()) ? Number((await total.innerText()).replace(/\D/g, "")) : -1, expected);
    }
    checkEqual("抬頭還是「行事曆」", (await page.locator(".o_control_panel .o_last_breadcrumb_item").first().innerText()).trim(), PAGE_TITLE);
    check("切換鈕的「活動」亮著", await page.locator(`${ACTIVITIES_SWITCH}.active`).count() === 1);
    checkEqual("活動畫面有搜尋列", await count(page, `${ACTIVITIES_VIEW} .o_searchview`), 1);
    if (expected > 0) {
        await page.locator(`${ACTIVITIES_VIEW} tr.o_data_row td[name="summary"]`).first().click();
        check("點一筆活動：開待辦表單", await dialogOpensAndCloses(page, { waitForBars: false }));
    }
    await page.locator(CALENDAR_SWITCH).first().click();
    const back = await page
        .waitForSelector(".o_calendar_renderer", { timeout: WAIT_MS })
        .then(() => true, () => false);
    check("從「活動」切回日曆", back && (await count(page, ACTIVITIES_VIEW)) === 0);
}

/** 待辦的操作：點橫條／清單開待辦表單、「＋」開新增視窗、橫條拖不動；日曆自己的紀錄照舊跳小視窗 */
async function checkTodoActions(page) {
    const bar = page.locator(TODO_BAR).first();
    const title = (await bar.locator(".o_event_title").textContent()).trim();
    const dayOf = (text) =>
        page.evaluate(
            ([selector, wanted]) => {
                const found = [...document.querySelectorAll(selector)].find(
                    (el) => el.querySelector(".o_event_title")?.textContent.trim() === wanted
                );
                return found ? found.closest("[data-date]")?.dataset.date : null;
            },
            [TODO_BAR, text]
        );

    // 拖不動：按住往右拖兩格再放開，橫條還在原本那一天
    const dayBefore = await dayOf(title);
    const box = await bar.boundingBox();
    const cell = await page.locator(".o_calendar_renderer .fc-daygrid-day").first().boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width / 2 + cell.width * DRAG_DAYS, box.y + box.height / 2, {
        steps: DRAG_STEPS,
    });
    const mirrors = await count(page, ".o_calendar_renderer .fc-event-mirror, .o_calendar_renderer .fc-event-dragging");
    await page.mouse.up();
    await page.waitForTimeout(SETTLE_MS);
    check("待辦橫條拖不動（還在原本那一天）", mirrors === 0 && (await dayOf(title)) === dayBefore, `${dayBefore} → ${await dayOf(title)}`);
    // 上面那次按下放開可能被當成點了一下而開了視窗：有就先關掉
    if (await count(page, DIALOG)) {
        await page.locator(`${DIALOG} .modal-header .btn-close`).first().click();
        await page.waitForSelector(DIALOG, { state: "detached", timeout: WAIT_MS });
        await page.waitForSelector(TODO_BAR, { timeout: WAIT_MS });
    }

    await page.locator(TODO_BAR).first().click();
    check("點待辦橫條：開待辦表單", await dialogOpensAndCloses(page));
    await page.locator(".o_qy_todo_panel .o_qy_todo_panel_item").first().click();
    check("點清單裡的一筆：開待辦表單", await dialogOpensAndCloses(page));
    await page.locator(".o_qy_todo_panel .o_qy_todo_panel_add").click();
    check("清單的「＋」：開新增待辦", await dialogOpensAndCloses(page));
}

/**
 * 伺服器說這段日期有哪些「別張行事曆的東西」：跟畫面同一個條件、同一個使用者、同一份設定（公司、時區）。
 * 回傳 { records: Map(id → 標題) }，讀不到回 { denied }
 */
async function serverSourceRecords(page, source, [firstDay, lastDay]) {
    const reply = await page.evaluate(
        async ([model, mine, first, last]) => {
            // 畫面自己用的使用者設定：這次開了哪幾家公司、時區都在裡面（工程事項依所屬公司過濾）
            const { user } = window.odoo.loader.modules.get("@web/core/user");
            const { DateTime } = window.luxon;
            const toServer = (value) => value.toUTC().toFormat("yyyy-MM-dd HH:mm:ss");
            // 跟核心日曆取紀錄同一段：第一格的 00:00 到最後一格的 23:59:59
            const domain = [
                ["start", "<=", toServer(DateTime.fromISO(last).endOf("day"))],
                ["stop", ">=", toServer(DateTime.fromISO(first).startOf("day"))],
            ];
            if (mine) {
                domain.push(["partner_ids", "in", [user.partnerId]]);
            }
            const response = await fetch(`/web/dataset/call_kw/${model}/search_read`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    jsonrpc: "2.0",
                    method: "call",
                    params: { model, method: "search_read", args: [domain, ["display_name"]], kwargs: { context: user.context } },
                }),
            });
            return response.json();
        },
        [source.model, source.mine, firstDay, lastDay]
    );
    if (reply.error) {
        return { denied: reply.error.data?.name || "error" };
    }
    return { records: new Map(reply.result.map((record) => [record.id, record.display_name])) };
}

/**
 * 關掉來源的表單視窗，並等日曆重讀完。
 * 視窗關掉後日曆會重讀一次（最後一步是重讀來源），重畫時會把剛跳出來的小視窗收掉；
 * 只等「橫條在畫面上」不夠（重讀前舊的橫條本來就在），所以等到來源那一次讀取回來再繼續
 */
async function closeSourceDialog(page, source) {
    const reloaded = page.waitForResponse(
        (response) => response.url().includes(`/call_kw/${source.model}/search_read`),
        { timeout: WAIT_MS }
    );
    await closeDialog(page);
    await reloaded;
    await page.waitForSelector(SOURCE_BAR, { timeout: WAIT_MS });
    await page.waitForTimeout(SETTLE_MS);
}

/** 行事曆互通：這張日曆畫出別張行事曆的東西（開關、拖不動、點了開它自己的表單視窗） */
async function checkSources(page, args) {
    const source = PAGE_SOURCES[args.page];
    const prefix = `${SOURCE_KEY_PREFIX}${source.model}_`;
    const ownPrefix = `${SOURCE_KEY_PREFIX}${PAGE_MODELS[args.page]}_`;
    const eventOf = (id) => `.o_calendar_renderer .fc-event[data-event-id="${prefix}${id}"]`;
    /**
     * 格子裡的來源紀錄 id（跨週的一筆會畫成好幾段，只算一次）。
     * onlyVisible：只算看得到的——一天畫不完的會被收進「+N 顯示更多」，還在網頁裡但看不到、點不到
     */
    const drawnIds = (onlyVisible = false) =>
        page.evaluate(
            ([keyPrefix, visibleOnly]) => {
                const events = [...document.querySelectorAll(`.o_calendar_renderer .fc-event[data-event-id^="${keyPrefix}"]`)];
                const shown = events.filter(
                    (el) => !visibleOnly || (el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden")
                );
                return [...new Set(shown.map((el) => Number(el.dataset.eventId.slice(keyPrefix.length))))];
            },
            [prefix, onlyVisible]
        );

    if (args.interop === "off") {
        checkEqual("沒有另一張行事曆：沒有來源開關", await count(page, SOURCE_TOGGLE), 0);
        checkEqual("沒有另一張行事曆：格子裡沒有別張行事曆的東西", await count(page, SOURCE_BAR), 0);
        return;
    }

    const server = await serverSourceRecords(page, source, await shownRange(page));
    if (server.denied) {
        check(`伺服器回得出${source.label}`, false, `被擋：${server.denied}`);
        return;
    }
    const total = server.records.size;
    console.log(`      伺服器：這段日期的${source.label} ${total} 筆`);
    // 空的不能當作通過：沒有就驗不到
    check(`這段日期有${source.label}可驗（沒有就換月份或先建一筆）`, total > 0, `${total} 筆`);
    const ids = await drawnIds();
    const visibleIds = await drawnIds(true);
    // 月格子一天畫不完的會收進「+N」，所以看得到的筆數可以比伺服器少，但不能是 0、也不能有伺服器沒回的
    check(
        `格子裡畫出${source.label}`,
        total > 0 && visibleIds.length > 0,
        `看得到 ${visibleIds.length} 筆（含收進「+N」的共 ${ids.length} 筆）／伺服器 ${total} 筆`
    );
    check(
        `畫出來的每一筆都是伺服器回的${source.label}`,
        ids.every((id) => server.records.has(id)),
        ids.filter((id) => !server.records.has(id)).join("、")
    );
    checkEqual(
        "畫進來的都帶著互通的樣式",
        await count(page, `.o_calendar_renderer .fc-event[data-event-id^="${prefix}"]:not(.o_qy_source_event)`),
        0
    );
    checkEqual(
        "這張日曆自己的紀錄沒有被當成來源再畫一次",
        await count(page, `.o_calendar_renderer .fc-event[data-event-id^="${ownPrefix}"]`),
        0
    );
    if (!visibleIds.length) {
        return;
    }
    // 下面的標題、拖曳、點擊都用看得到的第一筆
    const sampleId = visibleIds[0];
    const title = server.records.get(sampleId);
    const bar = page.locator(`${eventOf(sampleId)}:visible`).first();
    checkEqual(`${source.label}的標題`, (await bar.locator(".o_event_title").textContent()).trim(), title);
    const icon = await bar.locator(".o_event_title").evaluate((el) => getComputedStyle(el, "::before").content);
    check(`${source.label}的標題前有小圖示`, Boolean(icon) && !["none", "normal"].includes(icon), `::before content＝${icon}`);
    if (args.mobile) {
        return; // 手機的工具列沒有這顆開關（跟「我的待辦」的電腦開關一樣只在電腦顯示）；點與拖在電腦驗
    }

    // 開關：關掉就消失、待辦不受影響；再打開數量跟原本一樣
    const toggle = page.locator(`.o_qy_source_toggle[data-source="${source.model}"]`);
    const hasToggle = (await toggle.count()) === 1 && (await toggle.isVisible());
    check(`工具列有「${source.label}」開關`, hasToggle);
    if (hasToggle) {
        checkEqual("來源開關上的字", (await toggle.innerText()).trim(), source.label);
        const todoBars = await count(page, TODO_BAR);
        await toggle.click();
        await page.waitForFunction((selector) => !document.querySelector(selector), SOURCE_BAR, { timeout: WAIT_MS });
        checkEqual(`「${source.label}」開關關掉：消失`, await count(page, SOURCE_BAR), 0);
        checkEqual(`「${source.label}」開關關掉：待辦橫條不受影響`, await count(page, TODO_BAR), todoBars);
        await toggle.click();
        await page.waitForSelector(SOURCE_BAR, { timeout: WAIT_MS });
        checkEqual(`「${source.label}」開關再打開：筆數跟原本一樣`, (await drawnIds()).length, ids.length);
    }

    // 拖不動：按住往右拖兩格再放開，還在原本那一天
    const dayOf = () =>
        page.evaluate((selector) => document.querySelector(selector)?.closest("[data-date]")?.dataset.date || null, eventOf(sampleId));
    const dayBefore = await dayOf();
    const box = await bar.boundingBox();
    const cell = await page.locator(".o_calendar_renderer .fc-daygrid-day").first().boundingBox();
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width / 2 + cell.width * DRAG_DAYS, box.y + box.height / 2, { steps: DRAG_STEPS });
    const mirrors = await count(page, ".o_calendar_renderer .fc-event-mirror, .o_calendar_renderer .fc-event-dragging");
    await page.mouse.up();
    await page.waitForTimeout(SETTLE_MS);
    check(`${source.label}拖不動（還在原本那一天）`, mirrors === 0 && (await dayOf()) === dayBefore, `${dayBefore} → ${await dayOf()}`);
    if (await count(page, DIALOG)) {
        // 上面那次按下放開可能被當成點了一下而開了視窗：有就先關掉
        await closeSourceDialog(page, source);
    }

    // 點了跳它自己的表單視窗（不是這張日曆的小視窗），人留在日曆上
    await page.locator(`${eventOf(sampleId)}:visible`).first().click();
    const opened = await page.waitForSelector(`${DIALOG} .o_form_view`, { timeout: WAIT_MS }).then(() => true, () => false);
    check(`點${source.label}：跳它自己的表單視窗`, opened);
    if (opened) {
        const nameField = page.locator(`${DIALOG} .o_field_widget[name="name"]`).first();
        const shownName = await nameField.evaluate((el) => (el.querySelector("input, textarea")?.value ?? el.textContent).trim());
        checkEqual("表單開的是那一筆", shownName, title);
        checkEqual("沒有同時跳日曆的小視窗", await count(page, ".o_cw_popover"), 0);
        checkEqual("人還在日曆上", await count(page, ".o_calendar_renderer"), 1);
        await closeSourceDialog(page, source); // 不存檔
    }
}

/** 日曆自己的紀錄（會議、工程事項）點了照舊跳日曆的小視窗；這個月沒有就明講沒驗到（不算過也不算不過） */
async function checkOwnRecord(page) {
    // :visible：一天畫不完的會被收進「+N 顯示更多」，還在網頁裡但看不到、點不到
    const own = page.locator(".o_calendar_renderer .fc-event:not(.o_qy_todo_event):not(.o_qy_source_event):visible").first();
    if (!(await own.count())) {
        console.log("SKIP  點日曆自己的紀錄：這個月看不到日曆自己的紀錄，沒驗到（可加 --month／--cids）");
        return;
    }
    await own.click();
    const popover = await page.waitForSelector(".o_cw_popover", { timeout: WAIT_MS }).then(() => true, () => false);
    check("點日曆自己的紀錄：照舊跳小視窗", popover);
    await page.keyboard.press("Escape");
    await page.waitForSelector(".o_cw_popover", { state: "detached", timeout: WAIT_MS }).catch(() => {});
}

/** 右側欄分隔條：往左拖變寬、按兩下回預設 */
async function checkResizer(page) {
    const handle = page.locator(".o_qy_todo_sidebar_resizer");
    check("格子與右側欄中間有分隔條", (await handle.count()) === 1);
    if (!(await handle.count())) {
        return;
    }
    const sidebar = page.locator(".o_calendar_sidebar_container");
    const width = async () => Math.round((await sidebar.boundingBox()).width);
    await handle.dblclick(); // 先回預設寬度，量到的才不受上次拖的影響
    const initial = await width();
    const box = await handle.boundingBox();
    const y = box.y + box.height / 2;
    await page.mouse.move(box.x + box.width / 2, y);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width / 2 - RESIZE_DRAG_PX, y, { steps: 8 });
    await page.mouse.up();
    const dragged = await width();
    check(
        `分隔條往左拖 ${RESIZE_DRAG_PX}px：右側欄跟著變寬`,
        Math.abs(dragged - initial - RESIZE_DRAG_PX) <= RESIZE_TOLERANCE_PX,
        `${initial}px → ${dragged}px`
    );
    await handle.dblclick();
    checkEqual("分隔條按兩下：回到預設寬度", await width(), initial);
}

/** 這張日曆不該有圖層 */
async function checkNoLayer(page) {
    for (const [label, selector] of [
        ["我的待辦清單", ".o_qy_todo_panel"],
        ["我的待辦開關", ".o_qy_todo_calendar_toggle"],
        ["分隔條", ".o_qy_todo_sidebar_resizer"],
        ["手機細列的我的待辦", ".o_qy_todo_mobile_entry"],
        ["待辦圖層的橫條", TODO_BAR],
        ["別張行事曆的東西", SOURCE_BAR],
        ["來源開關", SOURCE_TOGGLE],
    ]) {
        checkEqual(`沒有${label}`, await count(page, selector), 0);
    }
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
        // 一開始就設好字級：先畫格子再放大，月格子會多出幾 px 可捲，滑動會被當成「先捲格子」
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
    if (args.cids !== null) {
        await context.addCookies([{ name: "cids", value: args.cids, url: args.base }]);
    }
    const page = await context.newPage();
    const pageErrors = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));

    try {
        await page.goto(`${args.base}/web/login?db=${encodeURIComponent(args.db)}`, { timeout: WAIT_MS });
        await page.fill('input[name="login"]', args.login);
        await page.fill('input[name="password"]', args.password);
        await page.locator('form:has(input[name="login"]) button[type="submit"]').click();
        // 登入後不一定落在後台（後台角色帳號會先到手機版首頁），所以只等「離開登入頁」
        await page.waitForURL((url) => !url.pathname.includes("/web/login"), { timeout: WAIT_MS });

        await page.goto(`${args.base}${PAGES[args.page].path}`, { timeout: WAIT_MS });
        await gotoMonthView(page);
        if (args.month) {
            if (args.mobile) {
                throw new Error("--month 不能跟 --mobile 一起用");
            }
            await gotoMonth(page, args.month);
        }
        const fontSize = await page.evaluate(() => getComputedStyle(document.documentElement).fontSize);
        console.log(`      頁面 ${args.page}（預期 ${args.expect}）、帳號 ${args.login}、後台字級 ${fontSize}`);

        const hubPage = args.page === "native" || args.page === "office";
        if (hubPage && !args.mobile) {
            // 手機的工具列不畫麵包屑（頁面名稱在最上面那條），抬頭只在電腦驗
            await checkTitle(page);
        }
        if (args.expect === "layer") {
            await checkLayer(page, args);
        } else {
            await checkNoLayer(page);
        }
        if (hubPage && args.expect === "layer") {
            await checkSources(page, args);
        }
        if (args.page === "office") {
            // 工程行事曆原本的東西要還在
            check("工程行事曆的「期限待辦」表還在", args.mobile || (await count(page, ".o_office_deadline_panel")) === 1);
        }
        if (args.mobile) {
            await checkSwipe(page);
        } else {
            await checkOwnRecord(page);
            await checkWheel(page);
        }
        if (hubPage && args.expect === "layer") {
            await checkCreateMenu(page, args);
        } else {
            checkEqual("沒有圖層：沒有「新增」下拉", await count(page, CREATE_MENU), 0);
        }
        if (hubPage && !args.mobile) {
            // 「活動」跟待辦圖層無關：取不到待辦資料的帳號也切得過去（走的是清單的標準讀取）
            await checkActivitiesView(page, args);
        }
        checkEqual("沒有跳錯誤視窗", await count(page, ".o_error_dialog, .o_dialog_error"), 0);
        check("沒有前端錯誤", pageErrors.length === 0, pageErrors.join(" ／ "));
    } finally {
        if (args.shot) {
            // 截圖是附帶的：它失敗不能蓋掉上面真正的錯誤，也不算檢查不過
            await page
                .screenshot({ path: args.shot, timeout: SHOT_TIMEOUT_MS })
                .catch((error) => console.error(`截圖沒存成：${error.message.split("\n")[0]}`));
        }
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
