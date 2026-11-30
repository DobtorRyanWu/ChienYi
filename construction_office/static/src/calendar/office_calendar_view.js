/** @odoo-module **/
// 後台行事曆：右側欄最上面放「期限待辦」表（使用者 2026-11-28 定案）。
// 事項的顏色由後端的 lamp_color 欄位給（CSS 色碼，月曆核心直接當背景色），這裡只加側欄。
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { calendarView } from "@web/views/calendar/calendar_view";
import { CalendarController } from "@web/views/calendar/calendar_controller";
import { Component, onWillStart, useState } from "@odoo/owl";

// 燈號與月曆事項同一套（逾期紅、今天黃、之後綠；後端 _office_lamp_level 的意思）：
// 表上的期限不分「3 天內／7 天內」，圖例只有三色，所以這裡也只分三色
const DASH_STATUS_OK = "ok";             // get_dash_deadline_items 的 status
const PANEL_LIMIT = 10;                 // 表最多列幾筆（與後端 get_deadline_panel 的 DEADLINE_PANEL_LIMIT 同）
const LAMP_CLASS = {
    overdue: "o_office_lamp_overdue",
    today: "o_office_lamp_today",
    later: "o_office_lamp_later",
};

export class OfficeDeadlinePanel extends Component {
    static template = "construction_office.DeadlinePanel";
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ loaded: false, items: [], more: 0, total: 0, denied: [], message: "" });
        onWillStart(() => this.load());
    }

    async load() {
        // 資料由後端依看的人的權限讀；前端不拼網域。
        // 先用公司儀表板的 get_dash_deadline_items：後台唯讀角色帳號與營造廠主管被「自訂方法閘門」擋掉其他自訂方法，
        // 只放行儀表板自己的（construction_company_dashboard 的 method_gate）。沒裝儀表板（呼叫失敗）才改用本模組的方法。
        let data;
        try {
            data = await this.orm.call("project.project", "get_dash_deadline_items", []);
        } catch {
            data = null;
        }
        if (data && data.status === DASH_STATUS_OK) {
            const items = data.items.slice(0, PANEL_LIMIT);
            const total = data.counts.total;
            Object.assign(this.state, { items, total, more: Math.max(total - items.length, 0), denied: data.denied });
        } else if (data) {
            this.state.message = data.message || "";     // 帳號被儀表板預設拒絕：照它的說法顯示，不冒充「沒有待辦」
        } else {
            const own = await this.orm.call("construction.calendar.event", "get_deadline_panel", []);
            Object.assign(this.state, own);
        }
        this.state.loaded = true;
    }

    lampClass(item) {
        if (item.days_left < 0) {
            return LAMP_CLASS.overdue;
        }
        return item.days_left === 0 ? LAMP_CLASS.today : LAMP_CLASS.later;
    }

    daysText(item) {
        if (item.days_left < 0) {
            return `逾期 ${-item.days_left} 天`;
        }
        return item.days_left === 0 ? "今天" : `${item.days_left} 天後`;
    }

    openItem(item) {
        // 開後台那筆單據的表單；點進去後用麵包屑回到月曆
        return this.action.doAction({
            type: "ir.actions.act_window",
            res_model: item.model,
            res_id: item.res_id,
            views: [[false, "form"]],
            target: "current",
        });
    }
}

export class OfficeCalendarController extends CalendarController {
    static template = "construction_office.CalendarController";
    static components = { ...CalendarController.components, OfficeDeadlinePanel };
}

registry.category("views").add("office_calendar", { ...calendarView, Controller: OfficeCalendarController });
