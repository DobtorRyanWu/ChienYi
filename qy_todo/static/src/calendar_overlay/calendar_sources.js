/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { hasTodoLayer } from "./layer_registry";

/**
 * 行事曆互通（1.8.0；使用者 12-03「行事曆互通做」）：開了待辦圖層的日曆，也畫出「別張行事曆的東西」。
 * 原生日曆（主選單的「行事曆」）看得到工程事項，工程行事曆看得到自己的行程，兩張內容實質是同一張。
 *
 * 這裡是「來源」的登記表，鍵是來源的模型名。一張開了圖層的日曆會畫出所有「不是它自己那個模型」的來源：
 * 來源的紀錄用標準的 search_read 讀（照看的人自己的權限與紀錄規則，不另外寫伺服器方法），
 * 組成跟日曆事件同樣形狀的物件放進 data.records（todo_overlay_model.js），鍵是 "qysrc_<模型>_<id>"。
 * 畫出來的樣子盡量跟它在自己那張行事曆上一樣（顏色由來源決定），標題前多一個小圖示表示「這是另一種」；
 * 不能拖曳，點了開它自己的表單視窗（todo_overlay_renderer.js、todo_overlay_controller.js）。
 * 工具列上每個來源一顆開關（todo_overlay_controller.xml），瀏覽器記住開或關。
 * 這個帳號讀不到來源的模型時（AccessError），那個來源整個不顯示，也不跳錯誤。
 *
 * 登記一個來源：
 *   registry.category("qy_todo.calendar_sources").add("<模型名>", {
 *       label,       // 這種東西叫什麼（開關上的字）
 *       icon,        // 標題前的小圖示：FontAwesome 的字元（例 "\uf133"）；不給就不加
 *       dateStart,   // 開始時間的欄位（datetime）
 *       dateStop,    // 結束時間的欄位（datetime）
 *       allDay,      // 「整天」的欄位（boolean）；沒有就不給
 *       fields,      // 另外要讀的欄位（給下面幾個函式用）
 *       domain,      // () => 除了日期範圍以外的條件；不給就是看的人讀得到的全部
 *       color,       // (raw) => 顏色：數字（核心的色票編號）或 CSS 色碼；跟日曆檢視的 color 屬性同一套
 *       isStriked,   // (raw) => 要不要畫刪除線；不給就都不畫
 *   });
 * 本模組登記原生日曆的會議；工程行事曆的事項由 qy_todo_office 登記。
 */
const CALENDAR_SOURCES_CATEGORY = "qy_todo.calendar_sources";
// 來源的紀錄在 data.records 裡的鍵的字首
const SOURCE_KEY_PREFIX = "qysrc_";
// 原生日曆（會議）的模型
const NATIVE_CALENDAR_MODEL = "calendar.event";
// 會議的回覆狀態（calendar.attendee.state）：婉拒
const MEETING_DECLINED = "declined";
// FontAwesome 4 的 fa-calendar-o（跟「新增」下拉裡「行程」那一項同一個圖示）
const MEETING_ICON = "\uf133";

export const calendarSources = registry.category(CALENDAR_SOURCES_CATEGORY);

// 會議畫到別張日曆上時叫「行程」（跟「新增」下拉同一個叫法）。
// 只畫自己有參加的：原生日曆預設也是只勾自己；別人的會議有隱私設定，不拿到別張日曆上畫。
// 顏色用自己的色票（原生日曆上自己的會議就是這個顏色）；婉拒的畫刪除線
calendarSources.add(NATIVE_CALENDAR_MODEL, {
    label: _t("行程"),
    icon: MEETING_ICON,
    dateStart: "start",
    dateStop: "stop",
    allDay: "allday",
    fields: ["current_status"],
    domain: () => [["partner_ids", "in", [user.partnerId]]],
    color: () => user.partnerId,
    isStriked: (raw) => raw.current_status === MEETING_DECLINED,
});

/**
 * 這張日曆要畫哪些來源：有開待辦圖層的日曆（layer_registry.js）才畫，而且不畫它自己那個模型。
 * 回傳 [{ model, ...登記的設定 }]
 */
export function calendarSourcesFor(resModel) {
    if (!hasTodoLayer(resModel)) {
        return [];
    }
    return calendarSources
        .getEntries()
        .filter(([model]) => model !== resModel)
        .map(([model, source]) => ({ model, ...source }));
}

/** 來源的一筆紀錄在 data.records 裡的鍵 */
export function sourceRecordKey(model, id) {
    return `${SOURCE_KEY_PREFIX}${model}_${id}`;
}

export function isSourceRecord(record) {
    return Boolean(record && record.qySourceModel);
}
