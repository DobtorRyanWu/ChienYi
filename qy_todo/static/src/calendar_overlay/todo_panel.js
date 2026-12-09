/** @odoo-module **/

import { Component } from "@odoo/owl";
import { deserializeDate } from "@web/core/l10n/dates";
import { formatInteger } from "@web/views/fields/formatters";
import { todoPanelCount } from "./todo_overlay_model";

const PANEL_DATE_FORMAT = "M/d";
const URGENT = "urgent";
// 清單小標：跟著日曆的日／週／月／年切換寫出實際範圍（還沒載入時用通稱）
const PERIOD_FALLBACK_LABEL = "這段期間";
const DAY_LABEL_FORMAT = "M/d（ccc）";
const MONTH_LABEL_FORMAT = "M 月";
const YEAR_LABEL_FORMAT = "yyyy 年";

/**
 * 原生日曆右側欄最上面的「我的待辦」清單：逾期的排最前面，再來是畫面這段期間的。
 * 逾期只列最近幾筆，其餘收成一行「還有 N 筆更早的逾期」，點了開完整清單（逾期太多時本期才看得到）。
 * 點一筆開待辦表單，右上角的「＋」開新增待辦。資料由 todo_overlay_model.js 跟著日曆一起載入。
 */
export class TodoCalendarPanel extends Component {
    static template = "qy_todo.TodoCalendarPanel";
    static props = {
        panel: Object, // { overdue: [...], overdueCount, period: [...] }
        openTodo: Function,
        openOverdue: Function,
        createTodo: Function,
    };

    get count() {
        return todoPanelCount(this.props.panel);
    }

    /** 沒列出來的逾期筆數（0 就不顯示那一行） */
    get hiddenOverdue() {
        return this.props.panel.overdueCount - this.props.panel.overdue.length;
    }

    get hiddenOverdueLabel() {
        return formatInteger(this.hiddenOverdue);
    }

    /**
     * 小標寫畫面正在看的那一段：日「12/1（週二）」、週「11/30 – 12/6」、月「12 月」、年「2026 年」。
     * 月、年用日曆正在看的那一天決定（月檢視的格子會帶到前後月的幾天，範圍不是剛好一個月）。
     */
    get periodLabel() {
        const { scale, date, start, end } = this.props.panel;
        if (!scale || !date) {
            return PERIOD_FALLBACK_LABEL;
        }
        switch (scale) {
            case "day":
                return date.toFormat(DAY_LABEL_FORMAT);
            case "week":
                return `${start.toFormat(PANEL_DATE_FORMAT)} – ${end.toFormat(PANEL_DATE_FORMAT)}`;
            case "month":
                return date.toFormat(MONTH_LABEL_FORMAT);
            case "year":
                return date.toFormat(YEAR_LABEL_FORMAT);
            default:
                return PERIOD_FALLBACK_LABEL;
        }
    }

    isUrgent(item) {
        return item.urgency === URGENT;
    }

    /** 逾期的顯示截止日；其餘顯示畫在日曆上的起訖日（同一天只寫一個） */
    dateLabel(item, overdue) {
        if (overdue) {
            return deserializeDate(item.deadline).toFormat(PANEL_DATE_FORMAT);
        }
        const start = deserializeDate(item.start).toFormat(PANEL_DATE_FORMAT);
        const stop = deserializeDate(item.stop).toFormat(PANEL_DATE_FORMAT);
        // 跟標題排在同一行，起訖中間不留空白，少佔一點寬度
        return start === stop ? start : `${start}–${stop}`;
    }
}
