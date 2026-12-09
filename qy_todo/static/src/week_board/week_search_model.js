/** @odoo-module **/

import { Domain } from "@web/core/domain";
import { deserializeDate, serializeDate } from "@web/core/l10n/dates";
import { SearchModel } from "@web/search/search_model";

const { DateTime } = luxon;

// 與 Python 端 models/week_utils.py 的 WEEK_START_CONTEXT_KEY 同名
export const WEEK_START_CONTEXT_KEY = "qy_week_start";
const LAST_DAY_OFFSET = 6;

/**
 * 週看板的搜尋模型：在一般搜尋條件之外，再加上「畫面上這一週」。
 * - domain：計畫日期落在這一週，或還沒排日期（等待排程）
 * - context：把這一週的週一帶給伺服器，拖卡片換欄時才知道要換算成哪一天
 */
export class WeekSearchModel extends SearchModel {
    setup() {
        super.setup(...arguments);
        // luxon 的 startOf("week") 是 ISO 週，從週一開始
        this.weekStart = DateTime.local().startOf("week");
    }

    get weekEnd() {
        return this.weekStart.plus({ days: LAST_DAY_OFFSET });
    }

    get isCurrentWeek() {
        return this.weekStart.hasSame(DateTime.local().startOf("week"), "day");
    }

    shiftWeek(delta) {
        this.weekStart = this.weekStart.plus({ weeks: delta });
        this._notify();
    }

    goToCurrentWeek() {
        this.weekStart = DateTime.local().startOf("week");
        this._notify();
    }

    _getContext() {
        const context = super._getContext(...arguments);
        context[WEEK_START_CONTEXT_KEY] = serializeDate(this.weekStart);
        return context;
    }

    _getDomain(params = {}) {
        const base = super._getDomain({ ...params, raw: true });
        const week = new Domain([
            "|",
            ["qy_plan_date", "=", false],
            "&",
            ["qy_plan_date", ">=", serializeDate(this.weekStart)],
            ["qy_plan_date", "<=", serializeDate(this.weekEnd)],
        ]);
        const domain = Domain.and([base, week]);
        return params.raw ? domain : domain.toList(this.domainEvalContext);
    }

    // 從別的畫面按麵包屑回來時，停在原本那一週
    exportState() {
        const state = super.exportState(...arguments);
        state.qyWeekStart = serializeDate(this.weekStart);
        return state;
    }

    _importState(state) {
        super._importState(...arguments);
        if (state.qyWeekStart) {
            this.weekStart = deserializeDate(state.qyWeekStart);
        }
    }
}
