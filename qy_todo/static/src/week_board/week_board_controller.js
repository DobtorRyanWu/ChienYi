/** @odoo-module **/

import { onWillStart, reactive, useState, useSubEnv } from "@odoo/owl";
import { serializeDate } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { useBus, useService } from "@web/core/utils/hooks";
import { KanbanController } from "@web/views/kanban/kanban_controller";
import { BOARD_WEEK, TodoBoardSwitch } from "../board_switch/board_switch";

const WEEK_LABEL_START = "yyyy/MM/dd";
const WEEK_LABEL_END = "MM/dd";

export class WeekBoardController extends KanbanController {
    static template = "qy_todo.WeekBoardView";
    static components = { ...KanbanController.components, TodoBoardSwitch };

    setup() {
        super.setup();
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.weekState = useState({ carryCount: 0, reportId: false });
        // 每天工時負荷的門檻，欄頭（HoursColumnProgress）從 env 讀來決定顏色
        this.dailyLoad = reactive({ dailyHours: 0, overloadHours: 0 });
        // 這一週自己要參加的會議（依欄位值分組），欄頭（WeekBoardHeader）從 env 讀來列在當天那一欄
        this.weekMeetings = reactive({ bySlot: {} });
        useSubEnv({ qyTodoDailyLoad: this.dailyLoad, qyTodoWeekMeetings: this.weekMeetings });
        onWillStart(() => this.loadWeekInfo());
        // 換週、改搜尋條件時資料會重載，週資訊也跟著更新
        useBus(this.env.searchModel, "update", () => this.loadWeekInfo());
    }

    /** 選週列最左邊的「依緊急程度｜天｜週｜月」：這一張是週 */
    get qyBoard() {
        return BOARD_WEEK;
    }

    get weekStartString() {
        return serializeDate(this.env.searchModel.weekStart);
    }

    get weekLabel() {
        const { weekStart, weekEnd } = this.env.searchModel;
        return _t("%(start)s – %(end)s（第 %(week)s 週）", {
            start: weekStart.toFormat(WEEK_LABEL_START),
            end: weekEnd.toFormat(WEEK_LABEL_END),
            week: weekStart.weekNumber,
        });
    }

    get isCurrentWeek() {
        return this.env.searchModel.isCurrentWeek;
    }

    async loadWeekInfo() {
        const info = await this.orm.call("mail.activity", "qy_todo_week_info", [this.weekStartString]);
        this.weekState.carryCount = info.carry_count;
        this.weekState.reportId = info.report_id;
        this.dailyLoad.dailyHours = info.daily_hours;
        this.dailyLoad.overloadHours = info.daily_overload_hours;
        this.weekMeetings.bySlot = info.meetings || {};
    }

    shiftWeek(delta) {
        this.env.searchModel.shiftWeek(delta);
    }

    goToCurrentWeek() {
        this.env.searchModel.goToCurrentWeek();
    }

    /** 更早的週排了卻沒做完的，拉回「等待排程」 */
    async carryOver() {
        const moved = await this.orm.call("mail.activity", "qy_todo_carry_over", [this.weekStartString]);
        this.notification.add(_t("已把 %s 項沒做完的待辦放回「等待排程」。", moved), { type: "success" });
        await this.model.load();
        await this.loadWeekInfo();
    }

    async openWeeklyReport() {
        const action = await this.orm.call("qy.weekly.report", "action_open_for_week", [this.weekStartString]);
        await this.actionService.doAction(action);
    }
}
