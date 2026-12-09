/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";

/**
 * 「我的待辦」圖層要開在哪些日曆上：登記表，鍵是日曆的模型名。
 *
 * 圖層＝右側欄最上面的「我的待辦」清單、格子裡的待辦橫條與開關、右側欄可拖曳調寬、手機細列的入口。
 * 程式掛在所有日曆共用的類別上（todo_overlay_model.js、todo_overlay_renderer.js、todo_overlay_controller.js），
 * 但只有登記在這裡的模型才會真的去取待辦、畫出來。
 *
 * 要在另一張日曆開圖層，別的模組要做的事（例：qy_todo_office 把工程行事曆接上來）：
 * 1. 登記模型：registry.category("qy_todo.layer_calendars").add("<模型名>", { createLabel: "<這張日曆自己的東西叫什麼>" });
 *    createLabel 是「新增」下拉第一項的字（原生日曆是「行程」）；不給就顯示「新增」。
 * 2. 在那張日曆的 controller 樣板呼叫 todo_overlay_controller.xml 的小樣板（開關、分隔條、清單、新增下拉），
 *    並把 todoLayerComponents（todo_overlay_controller.js）加進那個 controller 的 components。
 * 3. 那張日曆的類別如果自己覆寫了下面的方法，對它再掛一次（共用類別上的會被子類別蓋掉）：
 *    模型的 updateData／updateRecord → applyTodoLayerToModel；controller 的 editRecord → applyTodoLayerToController；
 *    事件元件在核心之後又加樣式的，照 todo_overlay_renderer.js 檔尾的做法處理。沒覆寫的不用。
 *
 * 4. （1.8.0 行事曆互通）要讓那張日曆的紀錄也畫到別張開了圖層的日曆上，另外把它登記成「來源」（calendar_sources.js）；
 *    開了圖層的日曆會自動畫出所有不是它自己模型的來源，開關跟「我的待辦」的開關同一個小樣板，不用再接。
 *
 * 不要登記「紀錄本身就是待辦」的日曆（mail.activity；「待辦事項」「待辦總覽」的日曆）：同一筆會畫兩次。
 * 滾輪／上下滑換月份不在這張表上，所有日曆都有。
 */
const LAYER_CALENDARS_CATEGORY = "qy_todo.layer_calendars";
// 原生日曆（會議）的模型
const NATIVE_CALENDAR_MODEL = "calendar.event";

export const todoLayerCalendars = registry.category(LAYER_CALENDARS_CATEGORY);

// 使用者 12-03：新增要像蘋果／Google 的行事曆一樣可以選類型，會議在選單上叫「行程」
todoLayerCalendars.add(NATIVE_CALENDAR_MODEL, { createLabel: _t("行程") });

/** 這個模型的日曆有沒有開「我的待辦」圖層 */
export function hasTodoLayer(resModel) {
    return todoLayerCalendars.contains(resModel);
}

/** 這個模型登記時給的設定（沒登記回空物件） */
export function todoLayerInfo(resModel) {
    return todoLayerCalendars.get(resModel, {});
}
