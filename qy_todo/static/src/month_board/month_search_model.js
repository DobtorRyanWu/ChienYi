/** @odoo-module **/

import { Domain } from "@web/core/domain";
import { deserializeDate, serializeDate } from "@web/core/l10n/dates";
import { SearchModel } from "@web/search/search_model";

const { DateTime } = luxon;

// 與 Python 端 models/week_utils.py 的 MONTH_START_CONTEXT_KEY 同名
export const MONTH_START_CONTEXT_KEY = "qy_month_start";

/**
 * 月看板的搜尋模型：在一般搜尋條件之外，再加上「畫面上這個月」。
 * - domain：計畫日期落在這個月，或還沒排日期（等待排程）
 * - context：把這個月的 1 號帶給伺服器——決定要顯示哪幾週的欄，拖卡片換欄時也靠它換算成哪一天
 */
export class MonthSearchModel extends SearchModel {
    setup() {
        super.setup(...arguments);
        this.monthStart = DateTime.local().startOf("month");
    }

    get monthEnd() {
        return this.monthStart.endOf("month").startOf("day");
    }

    get isCurrentMonth() {
        return this.monthStart.hasSame(DateTime.local(), "month");
    }

    shiftMonth(delta) {
        this.monthStart = this.monthStart.plus({ months: delta });
        this._notify();
    }

    goToCurrentMonth() {
        this.monthStart = DateTime.local().startOf("month");
        this._notify();
    }

    _getContext() {
        const context = super._getContext(...arguments);
        context[MONTH_START_CONTEXT_KEY] = serializeDate(this.monthStart);
        return context;
    }

    _getDomain(params = {}) {
        const base = super._getDomain({ ...params, raw: true });
        const month = new Domain([
            "|",
            ["qy_plan_date", "=", false],
            "&",
            ["qy_plan_date", ">=", serializeDate(this.monthStart)],
            ["qy_plan_date", "<=", serializeDate(this.monthEnd)],
        ]);
        const domain = Domain.and([base, month]);
        return params.raw ? domain : domain.toList(this.domainEvalContext);
    }

    // 從別的畫面按麵包屑回來時，停在原本那個月
    exportState() {
        const state = super.exportState(...arguments);
        state.qyMonthStart = serializeDate(this.monthStart);
        return state;
    }

    _importState(state) {
        super._importState(...arguments);
        if (state.qyMonthStart) {
            this.monthStart = deserializeDate(state.qyMonthStart);
        }
    }
}
