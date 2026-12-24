/** @odoo-module **/
// 公司儀表板「統計圖表」頁多一顆「放進查核簡報」（1223 會議老闆：「可以直接拖進查核簡報的話，那其實就會很棒」）。
// 只記下「哪個工程、哪一種圖、哪段期間」，數字在產出簡報那一刻重算；圖在簡報裡是 PowerPoint 的原生圖表，可以再改。
import { onWillStart, useState } from "@odoo/owl";
import { user } from "@web/core/user";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { CompanyDashboardCharts } from "@construction_company_dashboard/dashboard_page/charts";

const CHART_MODEL = "construction.briefing.chart";
const PROJECT_MODEL = "project.project";
const NOTICE_DELAY = 10000;     // 通知停多久（毫秒）：預設 4 秒，上面那顆「產出查核簡報」來不及按
const ADD_FAILED_MESSAGE = "沒有放進去，請稍後再試；一直失敗請洽系統管理者。";

patch(CompanyDashboardCharts.prototype, {
    setup() {
        super.setup(...arguments);
        this.notification = useService("notification");
        this.briefing = useState({ allowed: false, busy: false });
        onWillStart(async () => {
            try {
                this.briefing.allowed = await user.checkAccessRight(CHART_MODEL, "read");
            } catch {
                this.briefing.allowed = false;      // 問不到就當作不能用：按鈕不出現，頁面照常
            }
        });
    },

    /** 查核簡報是一個工程一份：要先選工程才能放 */
    get briefingHint() {
        return this.state.project === this.allProjects
            ? "先在上面選一個工程，才知道要放進哪一份查核簡報"
            : "產出這個工程的查核簡報時，多一張這張圖（在 PowerPoint 裡可以再改）";
    },

    async onAddToBriefing() {
        if (this.briefing.busy || this.state.project === this.allProjects) {
            return;
        }
        this.briefing.busy = true;
        const projectId = Number(this.state.project);
        const [dateFrom, dateTo] = this.period;
        try {
            const result = await this.orm.call(CHART_MODEL, "add_from_dashboard",
                                               [projectId, this.state.dataset, this.effectiveChartType, dateFrom, dateTo]);
            this.notification.add(`${result.name}\n${result.project}：共加放 ${result.count} 張`, {
                title: result.added ? "已放進查核簡報" : "這張圖已經在查核簡報裡了",
                type: result.added ? "success" : "info",
                autocloseDelay: NOTICE_DELAY,
                buttons: [{ name: "產出查核簡報", primary: true, onClick: () => this.openBriefing(projectId) }],
            });
        } catch (error) {
            console.error("統計圖放進查核簡報失敗", error);
            this.notification.add((error && error.data && error.data.message) || ADD_FAILED_MESSAGE, { type: "danger" });
        } finally {
            this.briefing.busy = false;
        }
    },

    async openBriefing(projectId) {
        await this.actionService.doAction(await this.orm.call(PROJECT_MODEL, "action_open_briefing_wizard", [[projectId]]));
    },
});
