/** @odoo-module **/
// 公司儀表板「統計圖表」頁多一顆「放進查核簡報」（1223 會議老闆：「可以直接拖進查核簡報的話，那其實就會很棒」）。
// 只記下「哪個工程、哪一種圖、哪段期間」，數字在產出簡報那一刻重算；圖在簡報裡是 PowerPoint 的原生圖表，可以再改。
import { onWillStart, useState } from "@odoo/owl";
import { user } from "@web/core/user";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { CompanyDashboardCharts, PERIOD_CUSTOM } from "@construction_company_dashboard/dashboard_page/charts";
import { CompanyDashboardTimeline } from "@construction_company_dashboard/dashboard_page/timeline";

const CHART_MODEL = "construction.briefing.chart";
const PROJECT_MODEL = "project.project";
const SCHEDULE_DATASET = "schedule";    // models/briefing_chart.py 的 SCHEDULE_DATASET
const NOTICE_DELAY = 10000;     // 通知停多久（毫秒）：預設 4 秒，上面那顆「產出查核簡報」來不及按
const ADD_FAILED_MESSAGE = "沒有放進去，請稍後再試；一直失敗請洽系統管理者。";

/** 統計圖表頁與施工進度表頁共用：能不能產出查核簡報（問不到就當作不能用：按鈕不出現，頁面照常） */
function setupBriefing(page) {
    page.notification = useService("notification");
    page.briefing = useState({ allowed: false, busy: false });
    onWillStart(async () => {
        try {
            page.briefing.allowed = await user.checkAccessRight(CHART_MODEL, "read");
        } catch {
            page.briefing.allowed = false;
        }
    });
}

async function openBriefing(page, projectId) {
    await page.actionService.doAction(await page.orm.call(PROJECT_MODEL, "action_open_briefing_wizard", [[projectId]]));
}

/** 記下一張圖，說明放進了哪個工程、現在共幾張 */
async function addToBriefing(page, projectId, ...chart) {
    if (page.briefing.busy) {
        return;
    }
    page.briefing.busy = true;
    try {
        const result = await page.orm.call(CHART_MODEL, "add_from_dashboard", [projectId, ...chart]);
        page.notification.add(`${result.name}\n${result.project}：共加放 ${result.count} 張`, {
            title: result.added ? "已放進查核簡報" : "這張圖已經在查核簡報裡了",
            type: result.added ? "success" : "info",
            autocloseDelay: NOTICE_DELAY,
            buttons: [{ name: "產出查核簡報", primary: true, onClick: () => openBriefing(page, projectId) }],
        });
    } catch (error) {
        console.error("統計圖放進查核簡報失敗", error);
        page.notification.add((error && error.data && error.data.message) || ADD_FAILED_MESSAGE, { type: "danger" });
    } finally {
        page.briefing.busy = false;
    }
}

patch(CompanyDashboardCharts.prototype, {
    setup() {
        super.setup(...arguments);
        setupBriefing(this);
    },

    /** 查核簡報是一個工程一份：要先選工程才能放 */
    get briefingHint() {
        return this.state.project === this.allProjects
            ? "先在上面選一個工程，才知道要放進哪一份查核簡報"
            : "產出這個工程的查核簡報時，多一張這張圖（在 PowerPoint 裡可以再改）";
    },

    async onAddToBriefing() {
        if (this.state.project === this.allProjects) {
            return;
        }
        // 本月／近 3 個月／今年的結束日是「今天」，不是使用者選的：存下來的話，之後新增的資料就進不了簡報。
        // 不存結束日＝產出時算到資料截止日；只有「自訂」才照使用者填的結束日
        const [dateFrom, periodTo] = this.period;
        const dateTo = this.state.period === PERIOD_CUSTOM ? periodTo : false;
        await addToBriefing(this, Number(this.state.project), this.state.dataset, this.effectiveChartType, dateFrom, dateTo);
    },
});

// 施工進度表（使用者 2026-12-24：「放進查核簡報」「只放那個工程的」）：每個工程那一列一顆，只放那個工程的工期與進度
patch(CompanyDashboardTimeline.prototype, {
    setup() {
        super.setup(...arguments);
        setupBriefing(this);
    },

    async onScheduleToBriefing(row) {
        await addToBriefing(this, row.id, SCHEDULE_DATASET, "bar");
    },
});
