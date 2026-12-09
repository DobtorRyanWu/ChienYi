/** @odoo-module **/

import { Domain } from "@web/core/domain";
import { deserializeDate, serializeDate } from "@web/core/l10n/dates";
import { WeekSearchModel } from "../week_board/week_search_model";

const { DateTime } = luxon;

// 與 Python 端 models/week_utils.py 的 DAY_CONTEXT_KEY 同名
export const DAY_CONTEXT_KEY = "qy_day";

/**
 * 天看板的搜尋模型：週看板的條件再縮到「畫面上這一天」。
 * - domain：計畫日期是這一天，或還沒排日期（等待排程）
 * - context：這一天（伺服器據此只給「等待排程」和這一天兩欄）；
 *   這一天所在那一週的週一照舊由週看板的搜尋模型帶，拖卡片換欄才換算得出日期
 */
export class DaySearchModel extends WeekSearchModel {
    setup() {
        super.setup(...arguments);
        this.day = DateTime.local().startOf("day");
    }

    get isToday() {
        return this.day.hasSame(DateTime.local(), "day");
    }

    setDay(day) {
        this.day = day.startOf("day");
        this.weekStart = this.day.startOf("week");
        this._notify();
    }

    shiftDay(delta) {
        this.setDay(this.day.plus({ days: delta }));
    }

    goToToday() {
        this.setDay(DateTime.local());
    }

    _getContext() {
        const context = super._getContext(...arguments);
        context[DAY_CONTEXT_KEY] = serializeDate(this.day);
        return context;
    }

    _getDomain(params = {}) {
        const week = super._getDomain({ ...params, raw: true });
        const day = new Domain([
            "|",
            ["qy_plan_date", "=", false],
            ["qy_plan_date", "=", serializeDate(this.day)],
        ]);
        const domain = Domain.and([week, day]);
        return params.raw ? domain : domain.toList(this.domainEvalContext);
    }

    // 從別的畫面按麵包屑回來時，停在原本那一天
    exportState() {
        const state = super.exportState(...arguments);
        state.qyDay = serializeDate(this.day);
        return state;
    }

    _importState(state) {
        super._importState(...arguments);
        if (state.qyDay) {
            this.day = deserializeDate(state.qyDay);
            this.weekStart = this.day.startOf("week");
        }
    }
}
