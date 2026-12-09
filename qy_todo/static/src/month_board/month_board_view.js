/** @odoo-module **/

import { registry } from "@web/core/registry";
import { kanbanView } from "@web/views/kanban/kanban_view";
import { MonthBoardController } from "./month_board_controller";
import { MonthBoardRenderer } from "./month_board_header";
import { MonthSearchModel } from "./month_search_model";

// 月看板＝標準看板＋選月的搜尋模型＋卡片區上方的選月列＋欄頭的日期範圍；在 kanban 的 arch 用 js_class="qy_todo_month_board" 套用
export const monthBoardView = {
    ...kanbanView,
    Controller: MonthBoardController,
    Renderer: MonthBoardRenderer,
    SearchModel: MonthSearchModel,
};

registry.category("views").add("qy_todo_month_board", monthBoardView);
