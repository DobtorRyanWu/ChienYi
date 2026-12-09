/** @odoo-module **/

import { useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { KanbanHeader } from "@web/views/kanban/kanban_header";
import { KanbanRenderer } from "@web/views/kanban/kanban_renderer";
import { ColumnProgress } from "@web/views/view_components/column_progress";

const HOURS_DECIMALS = 2;
// 「等待排程」欄不算哪一天，不上負荷顏色（值與 Python 端 week_utils.SLOT_WAITING 相同）
const SLOT_WAITING = "0_waiting";
const EMPTY_LOAD = { dailyHours: 0, overloadHours: 0 };
// 欄頭最多列幾場會議，超過的只顯示「還有 N 場」
const MAX_MEETINGS_SHOWN = 3;
const EMPTY_MEETINGS = { bySlot: {} };

/**
 * 一天的負荷等級：沒排滿不上色、排滿（到一天工時）綠色、排太滿（超過上限）紅色。
 * @returns {"" | "full" | "over"}
 */
export function dailyLoadLevel(hours, dailyHours, overloadHours) {
    if (!dailyHours || hours < dailyHours) {
        return "";
    }
    return hours > overloadHours ? "over" : "full";
}

/**
 * 欄頭的合計。核心的版本用動畫數字、只顯示整數（2.5 小時會變成 3），
 * 工時需要小數，所以換成自己的顯示。
 */
export class HoursColumnProgress extends ColumnProgress {
    static template = "qy_todo.HoursColumnProgress";

    setup() {
        super.setup();
        this.dailyLoad = this.env.qyTodoDailyLoad ? useState(this.env.qyTodoDailyLoad) : EMPTY_LOAD;
    }

    get hours() {
        return Number(this.props.aggregate.value) || 0;
    }

    get hoursLabel() {
        // toFixed 之後再轉回數字，去掉尾巴多餘的 0（2.50 → 2.5、3.00 → 3）
        return String(Number(this.hours.toFixed(HOURS_DECIMALS)));
    }

    get loadLevel() {
        if (this.props.group?.value === SLOT_WAITING) {
            return "";
        }
        return dailyLoadLevel(this.hours, this.dailyLoad.dailyHours, this.dailyLoad.overloadHours);
    }

    get loadTitle() {
        const { dailyHours, overloadHours } = this.dailyLoad;
        if (!dailyHours || this.props.group?.value === SLOT_WAITING) {
            return this.props.aggregate.title || "";
        }
        return _t("這天排了 %(hours)s 小時。一天工作 %(daily)s 小時，超過 %(max)s 小時算排太滿。", {
            hours: this.hoursLabel,
            daily: Number(dailyHours.toFixed(HOURS_DECIMALS)),
            max: Number(overloadHours.toFixed(HOURS_DECIMALS)),
        });
    }
}

/**
 * 欄頭：合計換成帶小數的工時，下面再列出當天自己要參加的會議（點了開那場會議）。
 * 會議清單由 controller 載入後放在 env.qyTodoWeekMeetings，依欄位值（星期幾）分組。
 */
export class WeekBoardHeader extends KanbanHeader {
    static template = "qy_todo.WeekBoardHeader";
    static components = { ...KanbanHeader.components, ColumnProgress: HoursColumnProgress };

    setup() {
        super.setup();
        this.qyActionService = useService("action");
        this.qyWeekMeetings = this.env.qyTodoWeekMeetings
            ? useState(this.env.qyTodoWeekMeetings)
            : EMPTY_MEETINGS;
    }

    get qyMeetings() {
        return this.qyWeekMeetings.bySlot[this.props.group.value] || [];
    }

    get qyMeetingsShown() {
        return this.qyMeetings.slice(0, MAX_MEETINGS_SHOWN);
    }

    get qyMeetingsMoreCount() {
        return Math.max(this.qyMeetings.length - MAX_MEETINGS_SHOWN, 0);
    }

    openMeeting(meetingId) {
        return this.qyActionService.doAction({
            type: "ir.actions.act_window",
            res_model: "calendar.event",
            res_id: meetingId,
            views: [[false, "form"]],
            target: "current",
        });
    }
}

export class WeekBoardRenderer extends KanbanRenderer {
    static components = { ...KanbanRenderer.components, KanbanHeader: WeekBoardHeader };
}
