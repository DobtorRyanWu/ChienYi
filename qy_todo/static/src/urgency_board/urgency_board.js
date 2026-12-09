/** @odoo-module **/

import { registry } from "@web/core/registry";
import { KanbanController } from "@web/views/kanban/kanban_controller";
import { kanbanView } from "@web/views/kanban/kanban_view";
import { BOARD_URGENCY, TodoBoardSwitch } from "../board_switch/board_switch";

/**
 * 緊急程度看板＝標準看板＋卡片區上方一列（切到天／週／月看板）。
 * 分欄、空欄、欄的順序都是標準看板的行為（欄位的 group_expand），這裡不另外處理。
 */
export class UrgencyBoardController extends KanbanController {
    static template = "qy_todo.UrgencyBoardView";
    static components = { ...KanbanController.components, TodoBoardSwitch };

    get qyBoard() {
        return BOARD_URGENCY;
    }
}

// 在 kanban 的 arch 用 js_class="qy_todo_urgency_board" 套用
export const urgencyBoardView = {
    ...kanbanView,
    Controller: UrgencyBoardController,
};

registry.category("views").add("qy_todo_urgency_board", urgencyBoardView);
