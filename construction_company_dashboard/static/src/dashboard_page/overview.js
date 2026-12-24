/** @odoo-module **/
// 公司儀表板總覽（合約 §0b-33）。2026-11-26 重排（老闆 11-25：沒有重點、字小）：打開第一眼只有三個大數字
// （今日日誌未填／逾期缺失／進度落後工程）和「各工程現況」；其餘合計收成一行小字（數字照舊可點）；
// 期限待辦、行事曆、每月估驗、今日現場照片移到分頁，第一次點開才讀那一頁的資料。
// 2026-11-27：三個大數字下面加「待辦與重要訊息」（todo_news.js；淞源 11-26 會議記錄 2.11）。
// 資料：公司合計用既有 get_dash_company_kpis／action_dash_drilldown；表用核心 web_search_read 讀 dash_* 欄位
// （一頁 DASH_PAGE_SIZE 列、以看的人的權限算，合約 §1-5）。頁面本身不算指標。
import { Component, onWillStart, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { session } from "@web/session";
import { useSetupAction } from "@web/search/action_hook";
import { Layout } from "@web/search/layout";
import {
    DASH_PAGE_SIZE, DEFAULT_DOMAIN, LOAD_FAILED_MESSAGE, MAP_PAGE_TAG, OVERVIEW_PAGE_TAG, PROJECT_MODEL,
    ROW_ORDER, ROW_SPECIFICATION, STATUS_OK, TIMELINE_PAGE_NAME, TIMELINE_PAGE_TAG, formatAmount, formatDateLabel, formatMoney, formatPercent, formatQty,
    loadSelectionLabels, openProjectPage, photoThumbUrl, shapeRow, workdayText,
} from "./dash_common";
import { CHARTS_PAGE_TAG } from "./charts";
import { DashTodoNews } from "./todo_news";

const DEADLINE_FILTER_ALL = "all";

const KPI_NOT_APPLICABLE = "not_applicable";
// 分頁：總覽以外的三頁第一次點開才讀資料
const TAB_OVERVIEW = "overview";
const TAB_DEADLINE = "deadline";
const TAB_ESTIMATE = "estimate";
const TAB_PHOTOS = "photos";
const TABS = [
    { key: TAB_OVERVIEW, label: "總覽" },
    { key: TAB_DEADLINE, label: "期限與行事曆" },
    { key: TAB_ESTIMATE, label: "估驗" },
    { key: TAB_PHOTOS, label: "照片" },
];
const TAB_KEYS = TABS.map((tab) => tab.key);
// 估驗金額看本月還是累計（2026-12-04，淞源 11-26 清單 m1126-30：兩個都要看，用切換的）。
// 一顆切換管兩個地方：合計那一行的「估驗」、各工程現況「最近一期估驗」那一格的第二個數字。
// 選的記在瀏覽器（下次打開還是上次選的）；單一工程頁是明細頁，照舊兩個都列、不受這顆切換影響。
const EST_MODE_MONTH = "month";
const EST_MODE_CUM = "cum";
const EST_MODE_DEFAULT = EST_MODE_CUM;      // 預設累計：沒按過切換的人，工程列表看到的和改版前一樣
const EST_MODE_STORAGE_KEY = "construction_company_dashboard.estimate_mode";
// kpi＝get_dash_company_kpis 回傳的合計鍵（點數字下鑽也用它）
const EST_MODES = [
    { key: EST_MODE_MONTH, label: "本月", kpi: "month_estimate" },
    { key: EST_MODE_CUM, label: "累計", kpi: "estimate_cum" },
];
const EST_LINE_SLOT = "estimate";           // 合計那一行裡「估驗」這一項（本月／累計擇一顯示）
const EST_LINE_LABEL = "估驗";
// 三個大數字以外的合計排成一行小字（這裡的順序＝畫面順序）；標籤用後端給的（估驗那一項除外：看切換）
const LINE_KPIS = [
    { key: "pending_test", unit: "件" },
    { key: EST_LINE_SLOT, unit: "" },
    { key: "today_photo", unit: "張" },
    { key: "log_today", unit: "張" },
    { key: "unattributed", unit: "件" },
];
const KPI_COUNT_UNIT = "件";
const PHOTO_THUMBS_PER_PROJECT = 6;

export class CompanyDashboardOverview extends Component {
    static template = "construction_company_dashboard.Overview";
    static components = { Layout, DashTodoNews };
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        // 總覽是根頁：自己有抬頭，不再顯示控制列（單一工程頁與地圖才靠麵包屑返回）
        this.display = { controlPanel: false };
        this.totpMissing = Boolean(session.dash_totp_missing);
        this.labels = {};
        this.kpi = useState({ loading: true, data: null, error: false, openKey: null });
        this.table = useState({ loading: true, error: false, rows: [], count: 0, offset: 0, search: "" });
        // 估驗金額看本月還是累計（上次選的記在瀏覽器）
        this.est = useState({ mode: this._storedEstMode() });
        this.estModes = EST_MODES;
        // 分頁上的三塊：requested＝讀過了沒（分頁第一次點開才讀；還沒讀之前畫面顯示「載入中」）
        this.deadline = useState({ loading: true, requested: false, data: null, error: false, filter: DEADLINE_FILTER_ALL });
        this.monthly = useState({ loading: true, requested: false, data: null, error: false });
        this.calendar = useState({ loading: true, requested: false, data: null, error: false });
        this.pageSize = DASH_PAGE_SIZE;
        this.tabs = TABS;
        this.TAB = { overview: TAB_OVERVIEW, deadline: TAB_DEADLINE, estimate: TAB_ESTIMATE, photos: TAB_PHOTOS };
        // 從分頁點一筆進單據、再按麵包屑回來：回到原本那個分頁（不是每次都跳回總覽）
        const restoredTab = this.props.state && this.props.state.tab;
        this.view = useState({ tab: TAB_KEYS.includes(restoredTab) ? restoredTab : TAB_OVERVIEW });
        useSetupAction({ getLocalState: () => ({ tab: this.view.tab }) });
        // 不是從選單進來時（別頁按「返回總覽」、直接開網址、重新整理），這一頁沒有名稱：
        // 從這裡點數字開清單，麵包屑的上一層會顯示「未命名的」。其他三頁同樣自己設名稱
        if (this.env.config && typeof this.env.config.setDisplayName === "function") {
            this.env.config.setDisplayName("公司儀表板");
        }
        onWillStart(async () => {
            this.labels = await loadSelectionLabels(this.orm);
            await Promise.all([this.loadKpis(), this.loadRows(), this.loadTab(this.view.tab)]);
        });
    }

    // ── 分頁 ────────────────────────────────────────────────────────────
    async openTab(key) {
        this.kpi.openKey = null;
        this.view.tab = key;
        await this.loadTab(key);
    }

    /** 第一頁「待辦」的「看全部」：完整的期限清單（含缺失改善）在這個分頁 */
    async openDeadlineTab() {
        await this.openTab(TAB_DEADLINE);
    }

    /** 沒讀過、或上次讀取失敗（再點一次分頁就重讀）才需要讀 */
    _needsLoad(block) {
        return !block.requested || Boolean(block.error);
    }

    /** 讀這個分頁要的資料；總覽與照片用一進來就讀的合計與工程列，不用另外讀 */
    async loadTab(key) {
        const jobs = [];
        if (key === TAB_DEADLINE) {
            if (this._needsLoad(this.deadline)) {
                jobs.push(this.loadDeadlines());
            }
            if (this._needsLoad(this.calendar)) {
                jobs.push(this.loadCalendar());
            }
        } else if (key === TAB_ESTIMATE && this._needsLoad(this.monthly)) {
            jobs.push(this.loadMonthly());
        }
        await Promise.all(jobs);
    }

    // ── 公司合計 ────────────────────────────────────────────────────────
    async loadKpis() {
        this.kpi.loading = true;
        try {
            this.kpi.data = await this.orm.call(PROJECT_MODEL, "get_dash_company_kpis", []);
            this.kpi.error = false;
        } catch (error) {
            // 大聲失敗：合計讀不到就明講，不留空白
            console.error("公司合計讀取失敗", error);
            this.kpi.data = null;
            this.kpi.error = LOAD_FAILED_MESSAGE;
        } finally {
            this.kpi.loading = false;
        }
    }

    get kpis() {
        return (this.kpi.data && this.kpi.data.kpis) || null;
    }

    get blockedMessage() {
        return (this.kpi.data && this.kpi.data.blocked_message) || false;
    }

    get todayLabel() {
        return formatDateLabel(this.kpi.data && this.kpi.data.today);
    }

    /** 合計上的一個數字：讀得到才有 value（可點下鑽）；讀不到帶原因，畫面寫原因、不當成 0 */
    _num(entry) {
        const ok = Boolean(entry && entry.status === STATUS_OK);
        return {
            entry,
            ok,
            value: ok ? String(entry.count) : "",
            message: ok ? false : (entry && entry.message) || LOAD_FAILED_MESSAGE,
        };
    }

    /** 一張大數字卡：main 是大數字、subs 是下面那一行（{label, num, unit} 可點，或 {text} 純文字）。
     *  大數字大於 0 標紅、等於 0 標綠（三張都是「越少越好」的數字） */
    _bigCard(key, label, main, subs) {
        const count = main.ok ? main.entry.count : null;
        return { key, label, main, unit: KPI_COUNT_UNIT, subs, alert: count > 0, good: count === 0 };
    }

    get bigCards() {
        const k = this.kpis;
        if (!k) {
            return [];
        }
        // ① 今日日誌未填：未填與已填出自同一份工作天狀態表，已填＋未填＝今天該填的工程數
        const missing = this._num(k.log_missing);
        const filled = this._num(k.log_filled);
        const logSubs = [];
        if (missing.ok && filled.ok) {
            const required = filled.entry.count + missing.entry.count;
            if (required) {
                logSubs.push({ text: `應填 ${required} ${KPI_COUNT_UNIT}` });
                logSubs.push({ label: "已填", num: filled, unit: KPI_COUNT_UNIT });
            } else {
                // 例假日、國定假日：沒有工程該填（不是「全部已填」）
                logSubs.push({ text: "今日非工作天" });
            }
        } else if (filled.ok) {
            // 未填算不出來（例：缺政府辦公日曆，原因寫在大數字的位置）、已填算得出來：已填照顯示
            logSubs.push({ label: "已填", num: filled, unit: KPI_COUNT_UNIT });
        }
        return [
            this._bigCard("log_missing", "今日日誌未填", missing, logSubs),
            // ② 逾期缺失；下面是全部待改的件數
            this._bigCard("overdue_defect", "逾期缺失", this._num(k.overdue_defect),
                [{ label: "待改缺失", num: this._num(k.open_defect), unit: KPI_COUNT_UNIT }]),
            // ③ 進度落後工程；下面是施工中工程的件數
            this._bigCard("behind_project", "進度落後工程", this._num(k.behind_project),
                [{ label: "施工中工程", num: this._num(k.construction_project), unit: KPI_COUNT_UNIT }]),
        ];
    }

    /** 大數字以外的合計：一行小字，每一項「標籤 數字 單位（附註）」；不適用的不列 */
    get lineItems() {
        const k = this.kpis;
        if (!k) {
            return [];
        }
        const items = [];
        for (const { key: slot, unit } of LINE_KPIS) {
            // 估驗那一項：本月／累計擇一，讀切換選的那個合計；其餘各項的位置鍵＝合計鍵
            const isEstimate = slot === EST_LINE_SLOT;
            const key = isEstimate ? this.estMode.kpi : slot;
            const entry = k[key];
            if (!entry || entry.status === KPI_NOT_APPLICABLE) {
                continue;
            }
            const num = this._num(entry);
            const item = { slot, key, label: isEstimate ? EST_LINE_LABEL : entry.label, num, unit, note: "", toggle: isEstimate };
            if (num.ok && isEstimate) {
                num.value = formatMoney(entry.amount);
                item.note = `${entry.count} 期，不含草稿`;
            }
            items.push(item);
        }
        return items;
    }

    // ── 估驗金額：本月｜累計切換 ────────────────────────────────────────
    /** 上次選的（記在瀏覽器）；沒選過、值不認得、或瀏覽器不給用儲存空間 → 預設 */
    _storedEstMode() {
        let stored = null;
        try {
            stored = browser.localStorage.getItem(EST_MODE_STORAGE_KEY);
        } catch {
            stored = null;
        }
        return EST_MODES.some((mode) => mode.key === stored) ? stored : EST_MODE_DEFAULT;
    }

    /** 現在選的那一種：{key, label, kpi} */
    get estMode() {
        return EST_MODES.find((mode) => mode.key === this.est.mode);
    }

    setEstMode(key) {
        if (!EST_MODES.some((mode) => mode.key === key) || key === this.est.mode) {
            return;
        }
        this.kpi.openKey = null;
        this.est.mode = key;
        try {
            browser.localStorage.setItem(EST_MODE_STORAGE_KEY, key);
        } catch {
            // 記不住只影響下次打開的預設，這一次照樣切換
        }
    }

    /** 各工程現況「最近一期估驗」那一格跟著切換的金額（本月或累計；都不含草稿） */
    estRowAmount(row) {
        return this.est.mode === EST_MODE_MONTH ? row.estimate.month : row.estimate.cum;
    }

    /** 這張大卡上，正在選資料來源的那個數字（沒有就 null） */
    openEntryOf(card) {
        const nums = [card.main, ...card.subs.map((sub) => sub.num).filter(Boolean)];
        const found = nums.find((num) => num.ok && num.entry.key === this.kpi.openKey);
        return found ? found.entry : null;
    }

    /** 一行小字裡，正在選資料來源的那一項（沒有就 null） */
    get lineOpenEntry() {
        const found = this.lineItems.find((item) => item.num.ok && item.key === this.kpi.openKey);
        return found ? found.num.entry : null;
    }

    async onKpiClick(entry) {
        if (!entry || entry.status !== STATUS_OK) {
            return;
        }
        if (entry.parts.length > 1) {
            // 多個資料來源（缺失分一般式／預約式、未歸屬 8 種）：先選要看哪一種
            this.kpi.openKey = this.kpi.openKey === entry.key ? null : entry.key;
            return;
        }
        await this.drilldown(entry.key, entry.parts.length ? entry.parts[0].model : null);
    }

    async drilldown(key, modelName) {
        this.kpi.openKey = null;
        const action = await this.orm.call(PROJECT_MODEL, "action_dash_drilldown", [[], key, modelName]);
        await this.actionService.doAction(action);
    }

    // ── 期限待辦、每月估驗（淞源 C5）────────────────────────────────────
    /** 讀一個區塊的資料：讀不到就明講（不留空白、不當成 0）。
     *  fetch 由呼叫端給（方法名稱要寫成字串常值，tests/test_dashboard_page.py 的掃描器才看得到、才比得到閘門清單）。 */
    async _loadBlock(block, fetch, what) {
        block.loading = true;
        block.requested = true;
        try {
            block.data = await fetch();
            block.error = false;
        } catch (error) {
            console.error(`${what}讀取失敗`, error);
            block.data = null;
            block.error = LOAD_FAILED_MESSAGE;
        } finally {
            block.loading = false;
        }
    }

    async loadDeadlines() {
        await this._loadBlock(
            this.deadline, () => this.orm.call(PROJECT_MODEL, "get_dash_deadline_items", []), "期限待辦");
    }

    async loadMonthly() {
        await this._loadBlock(
            this.monthly, () => this.orm.call(PROJECT_MODEL, "get_dash_monthly_estimates", []), "每月估驗");
    }

    get deadlineOk() {
        return Boolean(this.deadline.data && this.deadline.data.status === STATUS_OK);
    }

    get deadlineCounts() {
        return this.deadlineOk ? this.deadline.data.counts : null;
    }

    /** 「7 天內」那一格其實是「超過緊急門檻、到提醒門檻為止」：寫成 4–7 天，不和「3 天內」重疊 */
    get deadlineSoonLabel() {
        const data = this.deadline.data;
        return `${data.manager_days + 1}–${data.site_days} 天`;
    }

    get deadlineMoreCount() {
        return this.deadlineOk ? this.deadlineCounts.total - this.deadline.data.items.length : 0;
    }

    /** 清單上方的篩選鈕：全部／逾期／N 天內／N–M 天（數字是全部的件數，不是清單上列出的筆數） */
    get deadlineFilters() {
        const data = this.deadline.data;
        const counts = this.deadlineCounts;
        return [
            { key: DEADLINE_FILTER_ALL, label: "全部", count: counts.total, lamp: null },
            { key: "overdue", label: "逾期", count: counts.overdue, lamp: "overdue" },
            { key: "urgent", label: `${data.manager_days} 天內`, count: counts.urgent, lamp: "urgent" },
            { key: "soon", label: this.deadlineSoonLabel, count: counts.soon, lamp: "soon" },
        ];
    }

    setDeadlineFilter(key) {
        this.deadline.filter = key;
    }

    /** 照篩選鈕過濾後要畫的列（後端給的順序：逾期在最上、期限由近到遠） */
    get deadlineVisibleItems() {
        if (!this.deadlineOk) {
            return [];
        }
        const items = this.deadline.data.items;
        return this.deadline.filter === DEADLINE_FILTER_ALL ? items : items.filter((item) => item.level === this.deadline.filter);
    }

    get deadlineDeniedText() {
        return this.deadlineOk ? this.deadline.data.denied.join("、") : "";
    }

    /** 期限的白話：逾期 3 天／今天到期／還剩 5 天（燈號旁邊一定有這行字，不只靠顏色） */
    deadlineText(item) {
        if (item.days_left < 0) {
            return `逾期 ${-item.days_left} 天`;
        }
        return item.days_left === 0 ? "今天到期" : `還剩 ${item.days_left} 天`;
    }

    async openDeadlineItem(item) {
        await this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: item.model,
            res_id: item.res_id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    // ── 近期行事曆（淞源 C7；construction_office 沒裝就整塊不顯示）─────────
    async loadCalendar() {
        await this._loadBlock(
            this.calendar, () => this.orm.call(PROJECT_MODEL, "get_dash_week_calendar", []), "近期行事曆");
    }

    /** 沒裝行事曆模組＝整塊不顯示；讀取失敗要顯示（不然壞了沒人知道） */
    get calendarShown() {
        return Boolean(this.calendar.error || (this.calendar.data && this.calendar.data.installed));
    }

    get calendarOk() {
        return Boolean(this.calendar.data && this.calendar.data.status === STATUS_OK);
    }

    get calendarMoreCount() {
        return this.calendarOk ? this.calendar.data.count - this.calendar.data.items.length : 0;
    }

    /** 行事曆燈號滑過去的說明（燈號的級別由後端 _office_lamp_level 給：overdue／today／later） */
    calendarLampTitle(item) {
        return { overdue: "逾期還沒完成", today: "今天" }[item.level] || "之後";
    }

    /** 第二行小字：權責人・工程・地點（有的才列） */
    calendarSubText(item) {
        return [item.responsible, item.project_name, item.location].filter(Boolean).join("・");
    }

    async openCalendarItem(item) {
        await this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: "construction.calendar.event",
            res_id: item.id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    async openCalendar() {
        await this.actionService.doAction("construction_office.action_calendar_event");
    }

    get monthlyOk() {
        return Boolean(this.monthly.data && this.monthly.data.status === STATUS_OK);
    }

    /** 橫條長度：相對於這 12 個月裡金額最高的那個月 */
    monthBarStyle(row) {
        const max = this.monthly.data.max_amount || 0;
        return `width: ${max ? Math.round((row.amount / max) * 100) : 0}%`;
    }

    /** 滑鼠停在一列上的說明（橫條本身沒有數字） */
    monthTitle(row) {
        return row.count ? `${row.month}：${row.count} 期，${formatMoney(row.amount)}` : `${row.month}：沒有估驗`;
    }

    formatMoney(value) {
        return formatMoney(value);
    }

    // ── 各工程現況 ──────────────────────────────────────────────────────
    async loadRows() {
        this.table.loading = true;
        this.table.error = false;
        try {
            const domain = [...DEFAULT_DOMAIN];
            const query = this.table.search.trim();
            if (query) {
                domain.push("|", ["name", "ilike", query], ["code", "ilike", query]);
            }
            const result = await this.orm.webSearchRead(PROJECT_MODEL, domain, {
                specification: ROW_SPECIFICATION,
                offset: this.table.offset,
                limit: DASH_PAGE_SIZE,
                order: ROW_ORDER,
            });
            this.table.rows = result.records.map((record) => shapeRow(record, this.labels));
            this.table.count = result.length;
        } catch (error) {
            console.error("各工程現況讀取失敗", error);
            this.table.rows = [];
            this.table.count = 0;
            this.table.error = LOAD_FAILED_MESSAGE;
        } finally {
            this.table.loading = false;
        }
    }

    get pageLabel() {
        if (!this.table.count) {
            return "0 / 0";
        }
        const start = this.table.offset + 1;
        const end = Math.min(this.table.offset + this.table.rows.length, this.table.count);
        return `${start}–${end} / ${this.table.count}`;
    }

    get hasPrev() {
        return this.table.offset > 0;
    }

    get hasNext() {
        return this.table.offset + this.table.rows.length < this.table.count;
    }

    async prevPage() {
        if (this.hasPrev) {
            this.table.offset = Math.max(0, this.table.offset - DASH_PAGE_SIZE);
            await this.loadRows();
        }
    }

    async nextPage() {
        if (this.hasNext) {
            this.table.offset += DASH_PAGE_SIZE;
            await this.loadRows();
        }
    }

    async onSearchInput(ev) {
        this.table.search = ev.target.value || "";
    }

    async onSearchSubmit(ev) {
        if (ev && ev.key && ev.key !== "Enter") {
            return;
        }
        this.table.offset = 0;
        await this.loadRows();
    }

    /** 今日現場照片（「照片」分頁）：總覽那一頁工程裡今天有照片的，每工程一列縮圖 */
    get photoGroups() {
        return this.table.rows
            .filter((row) => row.photos.ok && row.photos.ids.length)
            .map((row) => ({
                id: row.id,
                name: row.name,
                count: row.photos.count,
                ids: row.photos.ids.slice(0, PHOTO_THUMBS_PER_PROJECT),
            }));
    }

    workdayText(row) {
        return workdayText(row.workday);
    }

    formatQty(value) {
        return formatQty(value);
    }

    formatPercent(value) {
        return formatPercent(value);
    }

    formatAmount(value) {
        return formatAmount(value);
    }

    thumbUrl(photoId) {
        return photoThumbUrl(photoId);
    }

    async openProject(row) {
        await openProjectPage(this.actionService, row.id, row.name);
    }

    async openCharts() {
        await this.actionService.doAction({ type: "ir.actions.client", tag: CHARTS_PAGE_TAG, name: "統計圖表" });
    }

    async openMap() {
        await this.actionService.doAction({ type: "ir.actions.client", tag: MAP_PAGE_TAG, name: "標案地圖" });
    }

    async openTimeline() {
        await this.actionService.doAction({ type: "ir.actions.client", tag: TIMELINE_PAGE_TAG, name: TIMELINE_PAGE_NAME });
    }
}

registry.category("actions").add(OVERVIEW_PAGE_TAG, CompanyDashboardOverview);
