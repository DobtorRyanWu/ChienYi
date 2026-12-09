/** @odoo-module **/

import { useState } from "@odoo/owl";
import { deserializeDate } from "@web/core/l10n/dates";
import { KanbanHeader } from "@web/views/kanban/kanban_header";
import { KanbanRenderer } from "@web/views/kanban/kanban_renderer";
import { HoursColumnProgress } from "../week_board/week_board_header";

const RANGE_DATE_FORMAT = "M/d";
const EMPTY_WEEKS = { bySlot: {} };

/**
 * 月看板的欄頭：標題下面多一行這一週在月內的日期範圍（例如 12/1 – 12/6）；
 * 合計沿用週看板那個帶小數的工時（月看板沒有每日負荷門檻，所以不上色）。
 */
export class MonthBoardHeader extends KanbanHeader {
    static template = "qy_todo.MonthBoardHeader";
    static components = { ...KanbanHeader.components, ColumnProgress: HoursColumnProgress };

    setup() {
        super.setup();
        this.qyMonthWeeks = this.env.qyTodoMonthWeeks ? useState(this.env.qyTodoMonthWeeks) : EMPTY_WEEKS;
    }

    /** 這一欄（週）的日期範圍；「等待排程」沒有日期，回空字串 */
    get qyWeekRange() {
        const week = this.qyMonthWeeks.bySlot[this.props.group.value];
        if (!week) {
            return "";
        }
        const start = deserializeDate(week.start).toFormat(RANGE_DATE_FORMAT);
        const end = deserializeDate(week.end).toFormat(RANGE_DATE_FORMAT);
        return start === end ? start : `${start} – ${end}`;
    }
}

export class MonthBoardRenderer extends KanbanRenderer {
    static components = { ...KanbanRenderer.components, KanbanHeader: MonthBoardHeader };
}
