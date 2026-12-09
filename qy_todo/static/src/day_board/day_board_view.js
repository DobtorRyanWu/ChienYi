/** @odoo-module **/

import { registry } from "@web/core/registry";
import { weekBoardView } from "../week_board/week_board_view";
import { DayBoardController } from "./day_board_controller";
import { DaySearchModel } from "./day_search_model";

// 天看板＝週看板（欄頭的工時與會議照舊）＋選日期的搜尋模型＋卡片區上方的選日期列；
// 在 kanban 的 arch 用 js_class="qy_todo_day_board" 套用
export const dayBoardView = {
    ...weekBoardView,
    Controller: DayBoardController,
    SearchModel: DaySearchModel,
};

registry.category("views").add("qy_todo_day_board", dayBoardView);
