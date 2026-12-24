/** @odoo-module **/

import { registry } from "@web/core/registry";
import { listView } from "@web/views/list/list_view";
import { ListRenderer } from "@web/views/list/list_renderer";

// 「待辦事項」清單（依到期狀況分區）的區標題列合計（1.10.2，使用者 12-21）：
// ① 合計是 0 的不顯示：即將逾期那一區的「累計違約金」、已逾期那一區的「逾期每日計罰」一定是 0，顯示出來只是雜訊
// ② 即將逾期那一區不顯示「每日違約金」的合計：那一區每列的金額改放在「逾期每日計罰」，兩個合計會是同一個數
// 在 list 的 arch 用 js_class="qy_todo_due_list" 套用
const DUE_BUCKET_FIELD = "qy_due_bucket";
const DUE_SOON = "1_soon";
const HIDDEN_IN_SOON_GROUP = ["qy_penalty_daily"];

export class QyTodoDueListRenderer extends ListRenderer {
    formatAggregateValue(group, column) {
        if (column.name in group.aggregates && !group.aggregates[column.name]) {
            return "";
        }
        if (group.groupByField?.name === DUE_BUCKET_FIELD && group.serverValue === DUE_SOON
                && HIDDEN_IN_SOON_GROUP.includes(column.name)) {
            return "";
        }
        return super.formatAggregateValue(group, column);
    }
}

export const qyTodoDueListView = {
    ...listView,
    Renderer: QyTodoDueListRenderer,
};

registry.category("views").add("qy_todo_due_list", qyTodoDueListView);
