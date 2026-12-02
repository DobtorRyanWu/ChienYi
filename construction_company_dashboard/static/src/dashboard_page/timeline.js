/** @odoo-module **/
// 公司儀表板「工程時程」頁（使用者 2026-12-01：把甘特圖加進工程管理系統）：每個工程一列，
// 一條契約工期的橫條（展延的那一段另一個顏色），上面疊一條細線表示實際進度做到契約工期的幾成，旁邊寫累計預定／實際進度。
// 工程有填實際開工日時，下面多一條實際開工～完工的橫條（還沒完工就畫到今天）；整頁都沒填就不留那一條的位置。
// 資料用核心 web_search_read 讀工程的儲存欄位與 dash_progress_*（以看的人的權限算，一頁 DASH_PAGE_SIZE 列），
// 沒有新的後端方法；這一頁只做顯示整理，不算任何指標。
import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useSetupAction } from "@web/search/action_hook";
import { Layout } from "@web/search/layout";
import { TimelineChart } from "@construction_progress/components/timeline_chart/timeline_chart";
import { ZOOM_QUARTER, dayOf, daysBetween, formatDate, isoOf } from "@construction_progress/components/timeline_chart/timeline_utils";
import {
    DASH_PAGE_SIZE, LOAD_FAILED_MESSAGE, PROJECT_MODEL, TIMELINE_PAGE_TAG, backLabel, formatDateLabel, formatPercent,
    goBack, groupStatus, openProjectPage, splitKeys, taiwanToday,
} from "./dash_common";

// 一列要讀的欄位
export const TIMELINE_ROW_SPECIFICATION = {
    code: {},
    name: {},
    state: {},
    contract_start_date: {},
    contract_end_date: {},
    original_contract_end_date: {},
    actual_start_date: {},
    actual_end_date: {},
    dash_progress_planned: {},
    dash_progress_actual: {},
    dash_progress_variance: {},
    dash_has_schedule: {},
    dash_denied_keys: {},
    dash_error_keys: {},
};
// 開工日新的排前面；沒填開工日的排最後
const TIMELINE_ROW_ORDER = "contract_start_date desc nulls last, id desc";
const STATE_FIELD = "state";
const STATE_CONSTRUCTION = "construction";
const STATE_ALL = "all";
// 已經不在施工的狀態：沒填實際完工日時，實際那一條不畫到今天
const FINISHED_STATES = ["completion", "acceptance", "closed", "terminated"];
// 狀態徽章的底色（文字一定寫出狀態名稱，底色只是輔助）
const STATE_TONE = { closed: "good", suspended: "warning", terminated: "critical" };
const TRACK_CONTRACT = 0;
const TRACK_ACTUAL = 1;
const KIND_PLANNED = "planned";
const KIND_EXTENSION = "extension";
const KIND_ACTUAL = "actual";
const KIND_PROGRESS = "progress";
const FULL_PROGRESS = 100;
const LEGEND_CONTRACT = [
    { kind: KIND_PLANNED, label: "契約工期" },
    { kind: KIND_EXTENSION, label: "展延" },
    { kind: KIND_PROGRESS, label: "實際進度（細線：做到契約工期的幾成）", thin: true },
];
const LEGEND_ACTUAL = { kind: KIND_ACTUAL, label: "實際開工～完工（未完工畫到今天）" };
const NO_SCHEDULE_TEXT = "未建進度表";
const NO_CONTRACT_DATES_TEXT = "未設定契約工期";

const percent = (value) => `${formatPercent(value)}%`;

/** 進度差的說法：落後 2.5%／超前 1.0%／沒有差就不寫 */
function varianceText(variance) {
    if (variance < 0) {
        return `落後 ${percent(-variance)}`;
    }
    return variance > 0 ? `超前 ${percent(variance)}` : "";
}

/** web_search_read 的一筆工程 → 時程元件的一列 */
export function shapeTimelineRow(record, stateLabels, today) {
    const progress = groupStatus(splitKeys(record.dash_denied_keys), splitKeys(record.dash_error_keys), "progress");
    const hasSchedule = Boolean(record.dash_has_schedule);
    const planned = Number(record.dash_progress_planned) || 0;
    const actual = Number(record.dash_progress_actual) || 0;
    const variance = Number(record.dash_progress_variance) || 0;
    // 進度那一格的三種文字：讀不到／沒有進度表／數字
    const progressNote = !progress.ok ? progress.message : hasSchedule ? "" : NO_SCHEDULE_TEXT;
    const start = record.contract_start_date || false;
    const end = record.contract_end_date || false;
    const original = record.original_contract_end_date || false;
    const bars = [];
    const sub = [];

    // 進度的文字：預定 62.0%　實際 58.3%　落後 3.7%（讀不到或沒有進度表時只寫那一句）
    const gap = varianceText(variance);
    const progressLabel = progressNote || `預定 ${percent(planned)}　實際 ${percent(actual)}${gap ? `　${gap}` : ""}`;
    const progressLines = progressNote
        ? [["進度", progressNote]]
        : [["累計預定進度", percent(planned)], ["累計實際進度", percent(actual)], ...(gap ? [["進度差", gap]] : [])];

    if (start && end) {
        const extended = Boolean(original && dayOf(original) < dayOf(end) && dayOf(original) >= dayOf(start));
        const totalDays = daysBetween(start, end);
        bars.push({
            key: "contract",
            start,
            end: extended ? original : end,
            kind: KIND_PLANNED,
            track: TRACK_CONTRACT,
            label: extended ? "" : progressLabel,
            tip: {
                title: "契約工期",
                lines: [["契約開工", formatDate(start)], ["契約完工", formatDate(end)], ["工期", `${totalDays} 天`], ...progressLines],
            },
        });
        sub.push(`契約 ${formatDate(start)}～${formatDate(end)}`);
        if (extended) {
            const extensionStart = isoOf(dayOf(original) + 1);
            const extensionDays = daysBetween(extensionStart, end);
            bars.push({
                key: "extension",
                start: extensionStart,
                end,
                kind: KIND_EXTENSION,
                track: TRACK_CONTRACT,
                label: progressLabel,
                tip: {
                    title: "展延",
                    lines: [["原契約完工", formatDate(original)], ["展延後完工", formatDate(end)], ["展延", `${extensionDays} 天`]],
                },
            });
            sub.push(`展延 ${extensionDays} 天`);
        }
        // 實際進度細線：從契約開工畫到「契約工期 × 累計實際進度」那一天（沒有進度、讀不到就不畫）
        const doneDays = Math.round((totalDays * Math.min(Math.max(actual, 0), FULL_PROGRESS)) / FULL_PROGRESS);
        if (!progressNote && doneDays > 0) {
            bars.push({
                key: "progress",
                start,
                end: isoOf(dayOf(start) + doneDays - 1),
                kind: KIND_PROGRESS,
                track: TRACK_CONTRACT,
                thin: true,
                tip: { title: "實際進度", lines: progressLines },
            });
        }
    } else {
        sub.push(NO_CONTRACT_DATES_TEXT);
        if (!progressNote) {
            sub.push(progressLabel);
        }
    }

    const actualStart = record.actual_start_date || false;
    if (actualStart) {
        const finished = Boolean(record.actual_end_date);
        const running = !finished && !FINISHED_STATES.includes(record.state);
        // 沒有實際完工日：還在施工的畫到今天；已經不在施工的只畫開工那一天（資料沒填，不替它猜）
        const actualEnd = record.actual_end_date || (running && dayOf(today) >= dayOf(actualStart) ? today : actualStart);
        const endText = finished ? formatDate(record.actual_end_date) : running ? "施工中（畫到今天）" : "未填";
        bars.push({
            key: "actual",
            start: actualStart,
            end: actualEnd,
            kind: KIND_ACTUAL,
            track: TRACK_ACTUAL,
            label: `實際開工 ${formatDate(actualStart)}`,
            tip: { title: "實際開工～完工", lines: [["實際開工", formatDate(actualStart)], ["實際完工", endText]] },
        });
        sub.push(`實際 ${formatDate(actualStart)}～${finished ? formatDate(record.actual_end_date) : ""}`);
    }

    return {
        id: record.id,
        label: record.name || "",
        sublabel: sub.join("　"),
        badge: { text: stateLabels[record.state] || record.state || "", tone: STATE_TONE[record.state] || "neutral" },
        clickable: true,
        hasActual: Boolean(actualStart),
        bars,
        markers: [],
    };
}

export class CompanyDashboardTimeline extends Component {
    static template = "construction_company_dashboard.TimelinePage";
    static components = { Layout, TimelineChart };
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        // 不顯示控制列（麵包屑那一列）：抬頭卡已經寫了頁名，再一列是重複（使用者 2026-12-02）；回上一頁用抬頭卡的返回按鈕
        this.display = { controlPanel: false };
        this.today = taiwanToday();
        this.todayLabel = formatDateLabel(this.today);
        this.defaultZoom = ZOOM_QUARTER;
        this.stateAll = STATE_ALL;
        this.stateLabels = {};
        this.stateOptions = [];
        // 點進單一工程再按麵包屑回來：留在原本的篩選條件與那一頁
        const restored = this.props.state || {};
        this.state = useState({
            loading: true,
            error: false,
            rows: [],
            count: 0,
            offset: restored.offset || 0,
            search: restored.search || "",
            stateFilter: restored.stateFilter || STATE_CONSTRUCTION,
        });
        useSetupAction({
            getLocalState: () => ({ offset: this.state.offset, search: this.state.search, stateFilter: this.state.stateFilter }),
        });
        if (this.env.config && typeof this.env.config.setDisplayName === "function") {
            this.env.config.setDisplayName("工程時程");   // 直接開網址時麵包屑不要顯示「未命名的」
        }
        onWillStart(async () => {
            await this.loadStateLabels();
            await this.loadRows();
        });
    }

    // ── 資料 ────────────────────────────────────────────────────────────
    async loadStateLabels() {
        try {
            const info = await this.orm.call(PROJECT_MODEL, "fields_get", [[STATE_FIELD], ["selection"]]);
            const selection = (info[STATE_FIELD] && info[STATE_FIELD].selection) || [];
            this.stateLabels = Object.fromEntries(selection);
            this.stateOptions = selection.map(([key, label]) => ({ key, label }));
        } catch (error) {
            console.error("工程狀態選項讀取失敗", error);
            this.state.error = LOAD_FAILED_MESSAGE;
        }
    }

    get domain() {
        const domain = [["active", "=", true]];
        if (this.state.stateFilter !== STATE_ALL) {
            domain.push([STATE_FIELD, "=", this.state.stateFilter]);
        }
        const query = this.state.search.trim();
        if (query) {
            domain.push("|", ["name", "ilike", query], ["code", "ilike", query]);
        }
        return domain;
    }

    async loadRows() {
        this.state.loading = true;
        this.state.error = false;
        try {
            const result = await this.orm.webSearchRead(PROJECT_MODEL, this.domain, {
                specification: TIMELINE_ROW_SPECIFICATION,
                offset: this.state.offset,
                limit: DASH_PAGE_SIZE,
                order: TIMELINE_ROW_ORDER,
            });
            this.state.rows = result.records.map((record) => shapeTimelineRow(record, this.stateLabels, this.today));
            this.state.count = result.length;
        } catch (error) {
            console.error("工程時程讀取失敗", error);
            this.state.rows = [];
            this.state.count = 0;
            this.state.error = LOAD_FAILED_MESSAGE;
        } finally {
            this.state.loading = false;
        }
    }

    /** 這一頁有工程填了實際開工日，才留「實際開工～完工」那一條的位置與圖例 */
    get hasActualTrack() {
        return this.state.rows.some((row) => row.hasActual);
    }

    get tracks() {
        return this.hasActualTrack ? 2 : 1;
    }

    get legend() {
        return this.hasActualTrack ? [...LEGEND_CONTRACT, LEGEND_ACTUAL] : LEGEND_CONTRACT;
    }

    // ── 篩選與分頁 ──────────────────────────────────────────────────────
    async onStateChange(ev) {
        this.state.stateFilter = ev.target.value;
        this.state.offset = 0;
        await this.loadRows();
    }

    onSearchInput(ev) {
        this.state.search = ev.target.value || "";
    }

    async onSearchSubmit(ev) {
        if (ev && ev.key && ev.key !== "Enter") {
            return;
        }
        this.state.offset = 0;
        await this.loadRows();
    }

    get pageLabel() {
        if (!this.state.count) {
            return "0 / 0";
        }
        const start = this.state.offset + 1;
        const end = Math.min(this.state.offset + this.state.rows.length, this.state.count);
        return `${start}–${end} / ${this.state.count}`;
    }

    get hasPrev() {
        return this.state.offset > 0;
    }

    get hasNext() {
        return this.state.offset + this.state.rows.length < this.state.count;
    }

    async prevPage() {
        if (this.hasPrev) {
            this.state.offset = Math.max(0, this.state.offset - DASH_PAGE_SIZE);
            await this.loadRows();
        }
    }

    async nextPage() {
        if (this.hasNext) {
            this.state.offset += DASH_PAGE_SIZE;
            await this.loadRows();
        }
    }

    async openProject(row) {
        await openProjectPage(this.actionService, row.id, row.label);
    }

    /** 抬頭卡左邊的返回按鈕（控制列不顯示之後，回上一頁靠它） */
    get backLabel() {
        return backLabel(this.env);
    }

    goBack() {
        return goBack(this.env, this.actionService);
    }
}

registry.category("actions").add(TIMELINE_PAGE_TAG, CompanyDashboardTimeline);
