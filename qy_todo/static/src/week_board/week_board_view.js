/** @odoo-module **/

import { registry } from "@web/core/registry";
import { kanbanView } from "@web/views/kanban/kanban_view";
import { WeekBoardController } from "./week_board_controller";
import { WeekBoardRenderer } from "./week_board_header";
import { WeekSearchModel } from "./week_search_model";

// 週看板＝標準看板＋選週的搜尋模型＋卡片區上方的選週列＋帶小數的欄頭合計；在 kanban 的 arch 用 js_class="qy_todo_week_board" 套用
export const weekBoardView = {
    ...kanbanView,
    Controller: WeekBoardController,
    Renderer: WeekBoardRenderer,
    SearchModel: WeekSearchModel,
};

registry.category("views").add("qy_todo_week_board", weekBoardView);
