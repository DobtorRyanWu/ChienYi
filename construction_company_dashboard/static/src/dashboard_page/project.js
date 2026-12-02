/** @odoo-module **/
// 公司儀表板的單一工程頁（合約 §0b-33）：抬頭（工程名稱、工期三格大字、預定／實際長條）、今天做什麼、進度曲線、
// 這個案子的待辦、重要訊息（todo_news.js）、本期估驗摘要、現場照片。
// 2026-12-01（甘特圖第二段）：進度曲線可以切換成橫條（父類 ProgressDashboard 的功能）；多一張「時程」卡片，
// 第一次按「展開」才讀 get_dash_project_timeline（資料彙整在 construction_portal 的 _cy_timeline_data，這裡只排版）。
// 2026-11-27：拿掉「交辦進度：缺失改善」「待補檢驗紀錄」兩塊（淞源 11-26 會議記錄 2.11：現場的人才要看）。
// 繼承既有「工程進度儀表板」元件（construction_progress 的 ProgressDashboard，本模組 progress_dashboard_patch.js 已 patch 區塊錯誤處理）：
// Chart.js 的 S 曲線、get_project_dashboard_data／get_progress_chart_data 的呼叫都直接沿用；只換模板、多帶 context 旗標拿「今天做什麼」。
import { useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Layout } from "@web/search/layout";
import { ProgressDashboard } from "@construction_progress/components/progress_dashboard/progress_dashboard";
import { TimelineChart } from "@construction_progress/components/timeline_chart/timeline_chart";
import { ZOOM_MONTH } from "@construction_progress/components/timeline_chart/timeline_utils";
import {
    ESTIMATE_PILL, LOAD_FAILED_MESSAGE, NO_ACCESS_MESSAGE, OVERVIEW_PAGE_TAG, PROJECT_MODEL, PROJECT_PAGE_TAG,
    STATUS_OK, formatAmount, formatDateLabel, formatMoney, formatPercent, formatQty, isAccessError, photoThumbUrl, splitKeys,
    groupStatus,
} from "./dash_common";
import { DashTodoNews } from "./todo_news";

// models/progress_dashboard_ext.py 的 PAGE_BLOCKS_CONTEXT_KEY：帶了才多拿 today_work
const PAGE_BLOCKS_CONTEXT = { dash_page_blocks: true };
const PAGE_BLOCK_TITLES = {
    today_work: "今天做什麼",
};
// 抬頭要的欄位：工程名、起迄、工作天與進度三值（dash_* 以看的人的權限算；read 是 ORM 讀取 API，閘門放行）
const HEAD_FIELDS = [
    "name", "code", "contract_start_date", "contract_end_date", "actual_start_date", "actual_end_date",
    "dash_workday_elapsed", "dash_workday_total", "dash_workday_remaining", "dash_workday_note", "dash_workday_state",
    "dash_progress_planned", "dash_progress_actual", "dash_progress_variance", "dash_has_schedule",
    "dash_denied_keys", "dash_error_keys",
];
const WORKDAY_BAD_STATES = ["no_calendar", "no_dates", "error"];
const PHOTO_THUMBS_LIMIT = 8;
// 「時程」卡片的圖例：顏色的意思（每一列的狀態與日期另外用文字寫在名稱下面與徽章裡，不只靠顏色）
const TIMELINE_LEGEND = [
    { kind: "planned", label: "預定、期限以前" },
    { kind: "extension", label: "展延、延後" },
    { kind: "actual", label: "實際" },
    { kind: "good", label: "完成、正常或超前" },
    { kind: "critical", label: "逾期、落後" },
    { kind: "neutral", label: "停工、保固、還沒開始" },
];
const TIMELINE_LANE_INDENT = 1;      // 泳道底下的列往內縮一層
const TIMELINE_LABEL_WIDTH = 380;    // 名稱欄比預設寬：名稱下面那一行要放得下期限、完成日等說明
const TIMELINE_DURATION_LANE = "duration";

export class CompanyDashboardProject extends ProgressDashboard {
    static template = "construction_company_dashboard.ProjectPage";
    static components = { Layout, DashTodoNews, TimelineChart };

    setup() {
        super.setup();
        this.actionService = useService("action");
        // 不顯示控制列（麵包屑那一列）：抬頭已經有工程名稱與「← 返回總覽」，再一列是重複（使用者 2026-12-02）
        this.display = { controlPanel: false };
        this.blockTitles = { ...this.blockTitles, ...PAGE_BLOCK_TITLES };
        this.head = useState({ loading: false, data: null, error: false });
        // 時程卡片：open＝展開了沒；projectId＝目前的資料是哪個工程的（換工程要重讀）；collapsed＝收起來的泳道
        this.timeline = useState({ open: false, loading: false, error: false, data: null, projectId: null, collapsed: {} });
        this.timelineLegend = TIMELINE_LEGEND;
        this.timelineZoom = ZOOM_MONTH;
        this.timelineLabelWidth = TIMELINE_LABEL_WIDTH;
        this.todayLabel = formatDateLabel();
    }

    /** 不需要父類的工程下拉選單（它會把所有進度表掃一遍）；openRequestedProject 讀不到名稱時會自己補 */
    async loadProjects() {
        this.state.projects = [];
    }

    /** progress_dashboard_patch.js 的鉤子：多帶 context 旗標拿「今天做什麼」 */
    dashboardCallKwargs() {
        return { context: PAGE_BLOCKS_CONTEXT };
    }

    async onProjectChange(ev) {
        const projectId = parseInt(ev.target.value);
        await Promise.all([
            super.onProjectChange(ev),
            projectId ? this.loadHead(projectId) : Promise.resolve(),
            // 時程卡片開著時換工程：跟著重讀；沒開就等使用者按展開
            projectId && this.timeline.open ? this.loadTimeline(projectId) : Promise.resolve(),
        ]);
    }

    // ── 時程卡片 ────────────────────────────────────────────────────────
    async toggleTimeline() {
        this.timeline.open = !this.timeline.open;
        const projectId = this.state.selectedProjectId;
        if (this.timeline.open && projectId && (this.timeline.projectId !== projectId || this.timeline.error)) {
            await this.loadTimeline(projectId);
        }
    }

    async loadTimeline(projectId) {
        this.timeline.loading = true;
        this.timeline.error = false;
        try {
            const data = await this.orm.call(PROJECT_MODEL, "get_dash_project_timeline", [projectId]);
            // 等資料的時候使用者可能已經換到別的工程：舊的結果不要蓋上去
            if (projectId !== this.state.selectedProjectId) {
                return;
            }
            if (data.status !== STATUS_OK) {
                this.timeline.data = null;
                this.timeline.error = data.message || LOAD_FAILED_MESSAGE;
            } else {
                this.timeline.data = data;
                this.timeline.collapsed = {};
            }
            this.timeline.projectId = projectId;
        } catch (error) {
            console.error("單一工程時程讀取失敗", error);
            this.timeline.data = null;
            this.timeline.error = isAccessError(error) ? NO_ACCESS_MESSAGE : LOAD_FAILED_MESSAGE;
        } finally {
            this.timeline.loading = false;
        }
    }

    /** 泳道標題列後面那句話：讀不到／出錯的原因、沒有資料、或只列出一部分 */
    timelineLaneNote(lane) {
        if (lane.status !== STATUS_OK) {
            return { text: lane.message, tone: "warning" };
        }
        if (!lane.rows.length) {
            return { text: lane.empty, tone: "neutral" };
        }
        return lane.more ? { text: `列出 ${lane.rows.length} 筆，共 ${lane.total} 筆`, tone: "neutral" } : null;
    }

    /** 後端的泳道 → 時程元件的列：每條泳道一列標題（可以收合），底下是它的列 */
    get timelineRows() {
        const data = this.timeline.data;
        const rows = [];
        for (const lane of (data && data.lanes) || []) {
            const collapsed = Boolean(this.timeline.collapsed[lane.key]);
            rows.push({
                id: `lane-${lane.key}`,
                laneKey: lane.key,
                label: lane.label,
                isGroup: true,
                hasChildren: lane.rows.length > 0,
                collapsed,
                badge: this.timelineLaneNote(lane),
                bars: [],
                markers: [],
            });
            if (!collapsed) {
                for (const row of lane.rows) {
                    rows.push({ ...row, id: `${lane.key}:${row.id}`, depth: TIMELINE_LANE_INDENT });
                }
            }
        }
        return rows;
    }

    /**
     * 一開始看哪一天：今天在契約工期裡就照預設（看今天）；工程早就結束或還沒開始，先看契約開工日，
     * 不然一展開畫面上一條橫條都沒有。
     */
    get timelineFocus() {
        const data = this.timeline.data;
        const lane = ((data && data.lanes) || []).find((item) => item.key === TIMELINE_DURATION_LANE);
        const bars = lane && lane.rows.length ? lane.rows[0].bars : [];
        if (!bars.length) {
            return false;
        }
        const start = bars[0].start;
        const end = bars[bars.length - 1].end;
        return data.today < start || data.today > end ? start : false;
    }

    onTimelineToggle(row) {
        if (row.laneKey) {
            this.timeline.collapsed[row.laneKey] = !this.timeline.collapsed[row.laneKey];
        }
    }

    async loadHead(projectId) {
        this.head.loading = true;
        this.head.error = false;
        try {
            const [record] = await this.orm.read(PROJECT_MODEL, [projectId], HEAD_FIELDS);
            const denied = splitKeys(record.dash_denied_keys);
            const failed = splitKeys(record.dash_error_keys);
            const variance = Number(record.dash_progress_variance) || 0;
            if (this.env.config && typeof this.env.config.setDisplayName === "function") {
                this.env.config.setDisplayName(record.name || "單一工程");
            }
            this.head.data = {
                id: record.id,
                name: record.name || "",
                code: record.code || "",
                start: record.actual_start_date || record.contract_start_date || "",
                end: record.contract_end_date || "",
                startIsActual: Boolean(record.actual_start_date),
                // 已完工：大字只留「施工天數」與「工期」，不顯示剩餘（後端對已完工的工程剩餘一律給 0）
                finished: Boolean(record.actual_end_date),
                workday: {
                    ...groupStatus(denied, failed, "workday"),
                    bad: WORKDAY_BAD_STATES.includes(record.dash_workday_state),
                    elapsed: record.dash_workday_elapsed || 0,
                    total: record.dash_workday_total || 0,
                    remaining: record.dash_workday_remaining || 0,
                    // 超過工期的工作天數（0＝沒超過）：有值時「剩餘」那一格改成紅色的「超過」
                    over: Math.max(0, (record.dash_workday_elapsed || 0) - (record.dash_workday_total || 0)),
                    note: record.dash_workday_note || "",
                },
                progress: {
                    ...groupStatus(denied, failed, "progress"),
                    has: Boolean(record.dash_has_schedule),
                    planned: Number(record.dash_progress_planned) || 0,
                    actual: Number(record.dash_progress_actual) || 0,
                    variance,
                    behind: variance < 0,
                },
            };
        } catch (error) {
            console.error("單一工程抬頭讀取失敗", error);
            this.head.data = null;
            this.head.error = isAccessError(error) ? NO_ACCESS_MESSAGE : LOAD_FAILED_MESSAGE;
        } finally {
            this.head.loading = false;
        }
    }

    // ── 區塊取用（失敗的區塊在 dashExt.blockErrors，有原因就顯示原因） ──
    get data() {
        return this.state.dashboardData || {};
    }

    block(key) {
        return this.data[key] || null;
    }

    blockError(key) {
        return (this.dashExt.blockErrors && this.dashExt.blockErrors[key]) || false;
    }

    get estimateSummary() {
        const est = this.block("estimate");
        if (!est) {
            return null;
        }
        const basic = this.block("basic_info");
        const contract = basic ? Number(basic.contract_amount) || 0 : 0;
        return {
            latest: est.latest || null,
            cumulative: est.cumulative_amount || 0,
            month: est.month_amount || 0,
            contract,
            ratio: contract ? ((est.cumulative_amount || 0) / contract) * 100 : null,
            symbol: est.currency || "NT$",
        };
    }

    get photoIds() {
        const photos = this.block("today_photos");
        return photos ? (photos.photos || []).slice(0, PHOTO_THUMBS_LIMIT) : [];
    }

    estimatePill(latest) {
        return (latest && ESTIMATE_PILL[latest.state]) || "muted";
    }

    /** 今天做什麼：沒有明細時的一句話（沒填／非工作天／缺日曆各自講清楚，不以空白冒充） */
    todayWorkEmptyText(work) {
        const log = this.block("today_log") || {};
        if (!work) {
            return "";
        }
        if (work.log_state === "filled") {
            return "今日日誌尚未填工項明細";
        }
        if (work.log_state === "missing") {
            return "今日未填";
        }
        if (work.log_state === "no_calendar") {
            return log.message || "缺政府辦公日曆";
        }
        return "今日非工作天，無施工日誌";
    }

    /** 父類畫完後把 Chart.js 自己的標題與圖例關掉：卡片標題與下方圖例已經有了 */
    drawChart(data) {
        super.drawChart(data);
        const plugins = this.chart && this.chart.options && this.chart.options.plugins;
        if (plugins) {
            if (plugins.title) {
                plugins.title.display = false;
            }
            if (plugins.legend) {
                plugins.legend.display = false;
            }
            this.chart.update();
        }
    }

    headWorkdayText() {
        const w = this.head.data && this.head.data.workday;
        if (!w) {
            return "";
        }
        if (!w.ok) {
            return w.message;
        }
        if (w.bad) {
            return w.note || "工作天無法計算";
        }
        return `第 ${w.elapsed}／${w.total} 工作天${w.note ? `（${w.note}）` : ""}`;
    }

    formatAmount(value) {
        return formatAmount(value);
    }

    formatMoney(value, symbol) {
        return formatMoney(value, symbol);
    }

    formatPercent1(value) {
        return formatPercent(value);
    }

    formatQty(value) {
        return formatQty(value);
    }

    thumbUrl(photoId) {
        return photoThumbUrl(photoId);
    }

    /** 「← 返回總覽」：有歷史就回上一頁（breadcrumb），否則直接開總覽 */
    async backToOverview() {
        if (this.env.config && typeof this.env.config.historyBack === "function") {
            this.env.config.historyBack();
            return;
        }
        await this.actionService.doAction({ type: "ir.actions.client", tag: OVERVIEW_PAGE_TAG, name: "公司儀表板" });
    }
}

registry.category("actions").add(PROJECT_PAGE_TAG, CompanyDashboardProject);
