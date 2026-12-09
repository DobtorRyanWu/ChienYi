/** @odoo-module **/

import { onWillStart, reactive, useState, useSubEnv } from "@odoo/owl";
import { serializeDate } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { useBus, useService } from "@web/core/utils/hooks";
import { KanbanController } from "@web/views/kanban/kanban_controller";
import { BOARD_MONTH, TodoBoardSwitch } from "../board_switch/board_switch";

const MONTH_LABEL_FORMAT = "yyyy 年 M 月";

export class MonthBoardController extends KanbanController {
    static template = "qy_todo.MonthBoardView";
    static components = { ...KanbanController.components, TodoBoardSwitch };

    setup() {
        super.setup();
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.monthState = useState({ carryCount: 0 });
        // 這個月每一週在月內的起訖日（依欄位值），欄頭（MonthBoardHeader）從 env 讀來顯示日期範圍
        this.monthWeeks = reactive({ bySlot: {} });
        useSubEnv({ qyTodoMonthWeeks: this.monthWeeks });
        onWillStart(() => this.loadMonthInfo());
        // 換月、改搜尋條件時資料會重載，月資訊也跟著更新
        useBus(this.env.searchModel, "update", () => this.loadMonthInfo());
    }

    /** 選月列最左邊的「依緊急程度｜天｜週｜月」：這一張是月 */
    get qyBoard() {
        return BOARD_MONTH;
    }

    get monthStartString() {
        return serializeDate(this.env.searchModel.monthStart);
    }

    get monthLabel() {
        return this.env.searchModel.monthStart.toFormat(MONTH_LABEL_FORMAT);
    }

    get isCurrentMonth() {
        return this.env.searchModel.isCurrentMonth;
    }

    async loadMonthInfo() {
        const info = await this.orm.call("mail.activity", "qy_todo_month_info", [this.monthStartString]);
        this.monthState.carryCount = info.carry_count;
        this.monthWeeks.bySlot = info.weeks;
    }

    shiftMonth(delta) {
        this.env.searchModel.shiftMonth(delta);
    }

    goToCurrentMonth() {
        this.env.searchModel.goToCurrentMonth();
    }

    /** 更早的月份排了卻沒做完的，拉回「等待排程」 */
    async carryOver() {
        const moved = await this.orm.call("mail.activity", "qy_todo_month_carry_over", [this.monthStartString]);
        this.notification.add(_t("已把 %s 項沒做完的待辦放回「等待排程」。", moved), { type: "success" });
        await this.model.load();
        await this.loadMonthInfo();
    }
}
