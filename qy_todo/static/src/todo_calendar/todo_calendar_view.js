/** @odoo-module **/

import { registry } from "@web/core/registry";
import { calendarView } from "@web/views/calendar/calendar_view";

// 待辦日曆（「待辦事項」「待辦總覽」的日曆）行為就是標準日曆。
// 另外註冊一個名字，只是為了讓畫面外框多一個 o_qy_todo_calendar_view 的 class：
// calendar 的 arch 不能寫 class，樣式（todo_overlay.scss）要靠它才鎖得到這一張。
// 在 calendar 的 arch 用 js_class="qy_todo_calendar" 套用
registry.category("views").add("qy_todo_calendar", { ...calendarView });
