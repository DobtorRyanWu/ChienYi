/** @odoo-module **/

import { OfficeCalendarController } from "@construction_office/calendar/office_calendar_view";
import { calendarSources } from "@qy_todo/calendar_overlay/calendar_sources";
import { todoLayerCalendars } from "@qy_todo/calendar_overlay/layer_registry";
import { todoLayerComponents } from "@qy_todo/calendar_overlay/todo_overlay_controller";
import { _t } from "@web/core/l10n/translation";

/**
 * 工程行事曆（工程管理 > 行事曆；公司儀表板「近期行事曆」的「看全部」也是開它）開「我的待辦」圖層。
 * 圖層本身在 qy_todo（掛在所有日曆共用的類別上），這裡只做接上去要的事；樣板在 office_todo_layer.xml。
 * 1.2.0 行事曆互通：工程事項也登記成「來源」，別張開了圖層的日曆（主選單的「行事曆」）會畫出工程事項；
 * 工程行事曆自己則會畫出 qy_todo 登記的會議來源（自己的行程）。開關跟「我的待辦」開關同一個小樣板，樣板不用改。
 */

// 工程行事曆的模型（construction_office）
const OFFICE_CALENDAR_MODEL = "construction.calendar.event";
// FontAwesome 4 的 fa-wrench：工程事項畫到別張日曆上時標題前的小圖示
const OFFICE_EVENT_ICON = "\uf0ad";

// 1. 登記：這個模型的日曆要取待辦、畫待辦；createLabel 是「新增」下拉第一項的字
todoLayerCalendars.add(OFFICE_CALENDAR_MODEL, { createLabel: _t("工程事項") });

// 2. 工程行事曆的 controller 有自己的一份 components，圖層樣板用到的元件（右側清單、新增下拉）要另外加給它
OfficeCalendarController.components = { ...OfficeCalendarController.components, ...todoLayerComponents };

// 3. 行事曆互通：工程事項畫到別張開了圖層的日曆上（來源的欄位說明見 qy_todo 的 calendar_sources.js）。
//    不加條件＝看的人讀得到的全部，跟工程行事曆自己沒下篩選時列的一樣（已完成、取消的也在，灰色）；
//    顏色用燈號（lamp_color：紅＝逾期、黃＝今天、綠＝之後、灰＝已完成或取消），跟工程行事曆上同一個顏色
calendarSources.add(OFFICE_CALENDAR_MODEL, {
    label: _t("工程事項"),
    icon: OFFICE_EVENT_ICON,
    dateStart: "start",
    dateStop: "stop",
    allDay: "allday",
    fields: ["lamp_color"],
    color: (raw) => raw.lamp_color,
});
