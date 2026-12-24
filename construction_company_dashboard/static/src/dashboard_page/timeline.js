/** @odoo-module **/
// 公司儀表板「施工進度表」頁（2026-12-24 以前叫「工程時程」；使用者 2026-12-01：把甘特圖加進工程管理系統）：
// 每個工程一列名稱，右邊上下兩條。
// 2026-12-21 改成兩條（1209 會議老闆：「進度它有兩種，一種是時間的進度，一種是金額的進度」「一個工程就換兩條線」；
// 使用者選「工期一條＋進度一條」，顏色照他跟老闆講好的：預定橘、實際綠）：
//   上面「工期」：整條是契約工期（展延的那一段另一個顏色），綠色從開工日填到今天（有實際完工日就填到完工日），
//                 旁邊寫「第幾／共幾工作天，剩幾工作天」。
//   下面「進度」：淺灰整條＝契約工期全長當 100%，橘色＝累計預定進度，上面疊一條綠色細線＝累計實際進度，
//                 旁邊寫「預定 x%　實際 y%　落後 z%　已估驗 w%」。
//   2026-12-21 再加「已估驗」（使用者：「預定實際進度有一個是工程還有一種是金額……這很重要要做」）：
//                 進度那一條上的紫色圓點＝累計估驗金額占契約金額（後端 dash_estimate_cum_percent），旁邊的字多一段「已估驗 w%」。
//                 預定、實際是進度表與日誌的百分比；已估驗是已經估驗計價的錢。沒填契約金額寫「未填契約金額」；看不到估驗的帳號不顯示。
// 原本另外一條「實際開工～完工」併進工期那條的綠色；實際開工、完工日期照舊寫在工程名稱下面與提示框裡。
// 資料用核心 web_search_read 讀工程的儲存欄位與 dash_workday_*、dash_progress_*（以看的人的權限算，一頁 DASH_PAGE_SIZE 列），
// 沒有新的後端方法；這一頁只做顯示整理，不算任何指標（工作天的數字與總覽頁、單一工程頁同一份）。
// 前台 /construction/dashboard/timeline 那一頁還是一條的畫法（這次沒動）。
// 2026-12-24 兩種看法（1223 會議老闆：「理論上不是應該百分之百要拉齊嘛」「用無因次化百分之百把它拉齊」）：
//   百分比（預設）：每個工程都用同一把 0～100% 的尺——工期＝已過工作天÷總工作天，進度＝累計預定／實際、已估驗占契約金額。
//     大小工程、開工早晚都對得齊，工期走到幾成、進度到幾成上下直接比；左端是開工日、右端是契約完工日。
//   日期：原本照日期畫的那一張（每個工程落在自己的起訖日）。選的那種記在瀏覽器。
//   兩種看法的數字與文字是同一份（shapeTimelineRow），沒有另外算指標。
import { Component, onWillStart, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useSetupAction } from "@web/search/action_hook";
import { Layout } from "@web/search/layout";
import { TimelineChart } from "@construction_progress/components/timeline_chart/timeline_chart";
import { ZOOM_QUARTER, dayOf, daysBetween, formatDate, isoOf } from "@construction_progress/components/timeline_chart/timeline_utils";
import {
    DASH_PAGE_SIZE, DEFAULT_CURRENCY_SYMBOL, LOAD_FAILED_MESSAGE, PROJECT_MODEL, STATUS_NO_ACCESS, TIMELINE_PAGE_NAME, TIMELINE_PAGE_TAG, WORKDAY_BAD_STATES,
    backLabel, formatDateLabel, formatMoney, formatPercent, goBack, groupStatus, openProjectPage, splitKeys, taiwanToday, workdayText,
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
    dash_workday_elapsed: {},
    dash_workday_total: {},
    dash_workday_remaining: {},
    dash_workday_note: {},
    dash_workday_state: {},
    dash_progress_planned: {},
    dash_progress_actual: {},
    dash_progress_variance: {},
    dash_has_schedule: {},
    contract_amount: {},
    currency_id: { fields: { symbol: {} } },
    dash_estimate_cum_amount: {},
    dash_estimate_cum_percent: {},
    dash_denied_keys: {},
    dash_error_keys: {},
};
// 開工日新的排前面；沒填開工日的排最後
const TIMELINE_ROW_ORDER = "contract_start_date desc nulls last, id desc";
const STATE_FIELD = "state";
const STATE_CONSTRUCTION = "construction";
const STATE_ALL = "all";
// 狀態徽章的底色（文字一定寫出狀態名稱，底色只是輔助）
const STATE_TONE = { closed: "good", suspended: "warning", terminated: "critical" };
// 每個工程上下兩條：工期、進度
const TRACK_DURATION = 0;
const TRACK_PROGRESS = 1;
const TRACK_COUNT = 2;
const KIND_PLANNED = "planned";             // 契約工期（共用元件的藍）
const KIND_EXTENSION = "extension";         // 展延（共用元件的橘紅）
const KIND_ELAPSED = "dash_elapsed";        // 已過工期（綠；比契約工期窄一點、疊在它上面，見 timeline.scss）
// 以下三種只有這一頁用，顏色在 timeline.scss
const KIND_SCALE = "dash_scale";                        // 進度那一條的底：契約工期全長＝100%
const KIND_PLANNED_PROGRESS = "dash_planned_progress";  // 累計預定進度（橘）
const KIND_ACTUAL_PROGRESS = "dash_actual_progress";    // 累計實際進度（綠，細線）
const KIND_LABEL_ANCHOR = "dash_label_anchor";          // 看不見的定位點：只用來把「進度：…」那句擺在「工期：…」正下方
const KIND_ESTIMATE = "dash_estimate";                  // 已估驗（紫色圓點）：累計估驗金額占契約金額
const FULL_PROGRESS = 100;
const DURATION_PREFIX = "工期：";
const PROGRESS_PREFIX = "進度：";
const TIMELINE_LEGEND = [
    { kind: KIND_PLANNED, label: "契約工期" },
    { kind: KIND_EXTENSION, label: "展延" },
    { kind: KIND_ELAPSED, label: "已過工期（開工到今天；完工的到完工日）" },
    { kind: KIND_SCALE, label: "進度那一條整條＝100%" },
    { kind: KIND_PLANNED_PROGRESS, label: "累計預定進度" },
    { kind: KIND_ACTUAL_PROGRESS, label: "累計實際進度（細線）", thin: true },
    { kind: KIND_ESTIMATE, label: "已估驗（累計估驗金額占契約金額）", marker: true },
];
const NO_SCHEDULE_TEXT = "未建進度表";
const NO_CONTRACT_AMOUNT_TEXT = "未填契約金額";
const ESTIMATE_PREFIX = "已估驗";
const NO_CONTRACT_DATES_TEXT = "未設定契約工期";

// 兩種看法：百分比（每個工程同一把 0～100% 的尺）、日期
export const VIEW_RATIO = "ratio";
export const VIEW_DATE = "date";
const VIEW_OPTIONS = [
    { key: VIEW_RATIO, label: "百分比", title: "每個工程都拉到同一把 0～100% 的尺：工期走到幾成、進度到幾成，上下直接比" },
    { key: VIEW_DATE, label: "日期", title: "照日期畫：每個工程落在自己的開工日到完工日" },
];
const VIEW_STORAGE_KEY = "construction_company_dashboard.timeline_view";
const RATIO_TICKS = [0, 25, 50, 75, 100];
// 百分比那一種的圖例：跟日期那一種同色、同名，只有「已過工期」的說明不同
const RATIO_LEGEND = [
    { kind: KIND_PLANNED, label: "契約工期（整條＝100%）" },
    { kind: KIND_EXTENSION, label: "展延" },
    { kind: KIND_ELAPSED, label: "已過工期（工作天）" },
    { kind: KIND_PLANNED_PROGRESS, label: "累計預定進度" },
    { kind: KIND_ACTUAL_PROGRESS, label: "累計實際進度（細線）", thin: true },
    { kind: KIND_ESTIMATE, label: "已估驗（占契約金額）", marker: true },
];

const percent = (value) => `${formatPercent(value)}%`;
/** 畫在尺上的位置：壓在 0～100 之間（超過的照畫到底，實際數字寫在旁邊的文字） */
const onScale = (value) => Math.min(Math.max(Number(value) || 0, 0), FULL_PROGRESS);
/** 提示文字：一行一項「名稱　數值」 */
const tipText = (lines) => lines.map(([label, value]) => `${label}　${value}`).join("\n");

/** 進度差的說法：落後 2.5%／超前 1.0%／沒有差就不寫 */
function varianceText(variance) {
    if (variance < 0) {
        return `落後 ${percent(-variance)}`;
    }
    return variance > 0 ? `超前 ${percent(variance)}` : "";
}

/**
 * 已估驗（金額）那一段：累計估驗金額占契約金額。回 { text（接在進度那句後面；空字串＝不寫）, lines（提示框）, percent（畫圓點用；null＝不畫） }。
 * 看不到估驗的帳號整段不顯示（總覽頁同一欄是「無權限查看」，這一頁不必每列重複）；讀取失敗、沒填契約金額各寫一句，不寫 0%。
 */
export function estimateSummary(record, status) {
    if (!status.ok) {
        const text = status.status === STATUS_NO_ACCESS ? "" : `${ESTIMATE_PREFIX}${status.message}`;
        return { text, lines: text ? [[ESTIMATE_PREFIX, status.message]] : [], percent: null };
    }
    const symbol = (record.currency_id && record.currency_id.symbol) || DEFAULT_CURRENCY_SYMBOL;
    const contractAmount = Number(record.contract_amount) || 0;
    const cumulative = Number(record.dash_estimate_cum_amount) || 0;
    if (contractAmount <= 0) {
        return {
            text: `${ESTIMATE_PREFIX}：${NO_CONTRACT_AMOUNT_TEXT}`,
            lines: [["累計估驗金額", formatMoney(cumulative, symbol)], ["契約金額", NO_CONTRACT_AMOUNT_TEXT]],
            percent: null,
        };
    }
    const value = Number(record.dash_estimate_cum_percent) || 0;
    return {
        text: `${ESTIMATE_PREFIX} ${percent(value)}`,
        lines: [
            ["累計估驗金額", formatMoney(cumulative, symbol)],
            ["契約金額", formatMoney(contractAmount, symbol)],
            ["已估驗占契約金額", percent(value)],
        ],
        percent: value,
    };
}

/**
 * 工期那一條旁邊的一句話。讀不到、缺日曆、缺日期時與總覽頁同一句（workdayText）；
 * 算得出來時多寫剩幾天：「第 120／300 工作天，剩 180 工作天」。已完工的寫完工日、不寫剩餘（後端對已完工的剩餘一律給 0）；
 * 超過工期的也不寫剩餘（備註已經寫「超過 N 工作天」）。
 */
export function durationText(workday, finishedOn) {
    if (!workday.ok || workday.bad) {
        return workdayText(workday);
    }
    let tail = "";
    if (finishedOn) {
        tail = `，${formatDate(finishedOn)} 完工`;
    } else if (workday.elapsed <= workday.total) {
        tail = `，剩 ${workday.remaining} 工作天`;
    }
    return `第 ${workday.elapsed}／${workday.total} 工作天${tail}${workday.note ? `（${workday.note}）` : ""}`;
}

/** 展延那一段從尺上幾 % 開始：起算日到原契約完工日，占起算日到展延後完工日的多少。實際開工比原完工日還晚的從 0 開始 */
export function extensionRatio(workStart, original, end) {
    if (dayOf(original) < dayOf(workStart)) {
        return 0;
    }
    return onScale((daysBetween(workStart, original) / daysBetween(workStart, end)) * FULL_PROGRESS);
}

/** web_search_read 的一筆工程 → 時程元件的一列（上面工期、下面進度） */
export function shapeTimelineRow(record, stateLabels, today) {
    const denied = splitKeys(record.dash_denied_keys);
    const failed = splitKeys(record.dash_error_keys);
    const progress = groupStatus(denied, failed, "progress");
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
    // 已估驗（金額）：接在進度那一句後面，提示框也多幾行
    const estimate = estimateSummary(record, groupStatus(denied, failed, "estimate"));
    const scheduleLabel = progressNote || `預定 ${percent(planned)}　實際 ${percent(actual)}${gap ? `　${gap}` : ""}`;
    const progressLabel = estimate.text ? `${scheduleLabel}　${estimate.text}` : scheduleLabel;
    const progressLines = [
        ...(progressNote
            ? [["進度", progressNote]]
            : [["累計預定進度", percent(planned)], ["累計實際進度", percent(actual)], ...(gap ? [["進度差", gap]] : [])]),
        ...estimate.lines,
    ];
    const markers = [];

    // 工期的文字與數字：後端現成的工作天欄位（與總覽頁、單一工程頁同一份，這裡不另外算）
    const workday = {
        ...groupStatus(denied, failed, "workday"),
        bad: WORKDAY_BAD_STATES.includes(record.dash_workday_state),
        elapsed: record.dash_workday_elapsed || 0,
        total: record.dash_workday_total || 0,
        remaining: record.dash_workday_remaining || 0,
        note: record.dash_workday_note || "",
    };
    // 起算日與算到哪一天，跟後端工作天同一套：開工日＝實際開工日，沒有就契約開工日；
    // 算到今天，已有實際完工日就算到完工日（完工日填的是未來的日期時還是算到今天）
    const actualStart = record.actual_start_date || false;
    const actualEnd = record.actual_end_date || false;
    const workStart = actualStart || start;
    const finishedOn = actualEnd && dayOf(actualEnd) <= dayOf(today) ? actualEnd : false;
    const elapsedTo = finishedOn || today;
    const durationLabel = `${DURATION_PREFIX}${durationText(workday, finishedOn)}`;
    const workdayLines = !workday.ok || workday.bad
        ? [["工作天", workdayText(workday)]]
        : [
            ["已過工作天", `${workday.elapsed} 天`],
            ["總工作天", `${workday.total} 天`],
            ...(!finishedOn && workday.elapsed <= workday.total ? [["剩餘工作天", `${workday.remaining} 天`]] : []),
            ...(workday.note ? [["備註", workday.note]] : []),
        ];

    // 工期那一條畫到最右邊的是哪一段：旁邊的文字接在它後面（已過工期超出契約完工日時，文字要接在綠色那段後面）
    let durationLast = null;
    const pushDuration = (bar) => {
        bars.push(bar);
        if (!durationLast || dayOf(bar.end) >= dayOf(durationLast.end)) {
            durationLast = bar;
        }
    };

    if (start && end) {
        const extended = Boolean(original && dayOf(original) < dayOf(end) && dayOf(original) >= dayOf(start));
        const totalDays = daysBetween(start, end);
        pushDuration({
            key: "contract",
            start,
            end: extended ? original : end,
            kind: KIND_PLANNED,
            track: TRACK_DURATION,
            tip: {
                title: "契約工期",
                lines: [["契約開工", formatDate(start)], ["契約完工", formatDate(end)], ["工期", `${totalDays} 天`], ...workdayLines],
            },
        });
        sub.push(`契約 ${formatDate(start)}～${formatDate(end)}`);
        if (extended) {
            const extensionStart = isoOf(dayOf(original) + 1);
            const extensionDays = daysBetween(extensionStart, end);
            pushDuration({
                key: "extension",
                start: extensionStart,
                end,
                kind: KIND_EXTENSION,
                track: TRACK_DURATION,
                tip: {
                    title: "展延",
                    lines: [["原契約完工", formatDate(original)], ["展延後完工", formatDate(end)], ["展延", `${extensionDays} 天`]],
                },
            });
            sub.push(`展延 ${extensionDays} 天`);
        }

        // 進度那一條：淺灰整條＝契約工期全長（100%）；橘色、綠色細線各畫到「契約工期 × 累計預定／實際進度」那一天
        const daysOf = (value) => Math.round((totalDays * Math.min(Math.max(value, 0), FULL_PROGRESS)) / FULL_PROGRESS);
        bars.push({
            key: "progress_scale",
            start,
            end,
            kind: KIND_SCALE,
            track: TRACK_PROGRESS,
            tip: { title: "進度", lines: [...progressLines, ["整條", "契約工期全長＝100%"]] },
        });
        const plannedDays = daysOf(planned);
        if (!progressNote && plannedDays > 0) {
            bars.push({
                key: "progress_planned",
                start,
                end: isoOf(dayOf(start) + plannedDays - 1),
                kind: KIND_PLANNED_PROGRESS,
                track: TRACK_PROGRESS,
                tip: { title: "進度", lines: progressLines },
            });
        }
        // 細線不接滑鼠（共用元件的規則），它的數字寫在底下橫條的提示框與旁邊的文字裡
        const actualDays = daysOf(actual);
        if (!progressNote && actualDays > 0) {
            bars.push({
                key: "progress_actual",
                start,
                end: isoOf(dayOf(start) + actualDays - 1),
                kind: KIND_ACTUAL_PROGRESS,
                track: TRACK_PROGRESS,
                thin: true,
            });
        }
        // 已估驗的圓點：落在「契約工期 × 已估驗占契約金額」那一天（超過 100% 的畫在最右端）；0% 畫在開工日
        if (estimate.percent !== null) {
            markers.push({
                key: "estimate",
                date: isoOf(dayOf(start) + Math.max(daysOf(estimate.percent) - 1, 0)),
                kind: KIND_ESTIMATE,
                track: TRACK_PROGRESS,
                tip: { title: "已估驗（金額）", lines: estimate.lines },
            });
        }
    } else {
        sub.push(NO_CONTRACT_DATES_TEXT);
        if (!progressNote) {
            sub.push(progressLabel);
        }
    }

    // 已過工期（綠）：從開工日填到今天或完工日。還沒到開工日就不畫
    if (workStart && dayOf(elapsedTo) >= dayOf(workStart)) {
        const startText = `${formatDate(workStart)}（${actualStart ? "實際開工" : "契約開工，未填實際開工日"}）`;
        const toText = finishedOn ? `${formatDate(finishedOn)}（實際完工）` : `${formatDate(today)}（今天${actualEnd ? "" : "，未填實際完工日"}）`;
        pushDuration({
            key: "elapsed",
            start: workStart,
            end: elapsedTo,
            kind: KIND_ELAPSED,
            track: TRACK_DURATION,
            tip: {
                title: "已過工期",
                lines: [
                    ["開工日", startText],
                    ["算到", toText],
                    ...workdayLines,
                    ...(start && end ? [["契約工期", `${formatDate(start)}～${formatDate(end)}`]] : []),
                ],
            },
        });
    }
    if (durationLast) {
        durationLast.label = durationLabel;
        if (start && end) {
            // 「進度：…」擺在「工期：…」正下方（同一個水平位置），兩句對齊著讀。
            // 不接在進度那一條後面：契約早就到期的工程，那一條整個在畫面左邊外面，字會跟著被切掉（2026-12-21 實看）
            bars.push({
                key: "progress_label",
                start: durationLast.end,
                end: durationLast.end,
                kind: KIND_LABEL_ANCHOR,
                track: TRACK_PROGRESS,
                thin: true,
                label: `${PROGRESS_PREFIX}${progressLabel}`,
            });
        }
    }
    if (actualStart) {
        sub.push(`實際 ${formatDate(actualStart)}～${actualEnd ? formatDate(actualEnd) : ""}`);
    }

    // 百分比那一種：同一把 0～100% 的尺。工期用工作天算（跟旁邊「第幾／共幾工作天」同一份數字）；
    // 展延從原契約完工日占全長的比例開始（只有這一項用日曆天，工作天沒有分段的數字）。
    // 尺的 0% 是 workStart（實際開工日優先），展延也要從同一天算起，兩段才對得上
    const workdayUsable = workday.ok && !workday.bad && workday.total > 0;
    const extensionBar = bars.find((bar) => bar.kind === KIND_EXTENSION);
    const ratio = {
        startLabel: workStart ? formatDate(workStart) : "",
        endLabel: end ? formatDate(end) : "",
        duration: {
            ok: workdayUsable,
            elapsed: workdayUsable ? onScale((workday.elapsed / workday.total) * FULL_PROGRESS) : 0,
            // 真正的占比（可以超過 100）：文字與測試用
            elapsedValue: workdayUsable ? (workday.elapsed / workday.total) * FULL_PROGRESS : null,
            extensionFrom: extensionBar ? extensionRatio(workStart, original, end) : null,
            text: workdayUsable
                ? `已過 ${percent((workday.elapsed / workday.total) * FULL_PROGRESS)}　${durationText(workday, finishedOn)}`
                : durationText(workday, finishedOn),
            tip: tipText([...workdayLines, ...(start && end ? [["契約工期", `${formatDate(start)}～${formatDate(end)}`]] : [])]),
        },
        progress: {
            ok: !progressNote,
            planned: onScale(planned),
            actual: onScale(actual),
            estimate: estimate.percent === null ? null : onScale(estimate.percent),
            text: progressLabel,
            tip: tipText(progressLines),
        },
    };

    return {
        id: record.id,
        ratio,
        label: record.name || "",
        sublabel: sub.join("　"),
        badge: { text: stateLabels[record.state] || record.state || "", tone: STATE_TONE[record.state] || "neutral" },
        clickable: true,
        bars,
        markers,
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
            view: this.storedView(),
        });
        useSetupAction({
            getLocalState: () => ({ offset: this.state.offset, search: this.state.search, stateFilter: this.state.stateFilter }),
        });
        if (this.env.config && typeof this.env.config.setDisplayName === "function") {
            this.env.config.setDisplayName(TIMELINE_PAGE_NAME);   // 直接開網址時麵包屑不要顯示「未命名的」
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
            console.error("施工進度表讀取失敗", error);
            this.state.rows = [];
            this.state.count = 0;
            this.state.error = LOAD_FAILED_MESSAGE;
        } finally {
            this.state.loading = false;
        }
    }

    /** 每個工程固定上下兩條：工期、進度 */
    get tracks() {
        return TRACK_COUNT;
    }

    get legend() {
        return TIMELINE_LEGEND;
    }

    // ── 兩種看法：百分比／日期 ───────────────────────────────────────────
    get viewOptions() {
        return VIEW_OPTIONS;
    }

    get isRatioView() {
        return this.state.view === VIEW_RATIO;
    }

    get ratioLegend() {
        return RATIO_LEGEND;
    }

    get ratioTicks() {
        return RATIO_TICKS;
    }

    /** 上次選的那一種；沒選過、或存的值不認得，就是百分比 */
    storedView() {
        let stored = null;
        try {
            stored = browser.localStorage.getItem(VIEW_STORAGE_KEY);
        } catch {
            stored = null;      // 瀏覽器不給用儲存空間：用預設的看法
        }
        return VIEW_OPTIONS.some((option) => option.key === stored) ? stored : VIEW_RATIO;
    }

    setView(key) {
        this.state.view = key;
        try {
            browser.localStorage.setItem(VIEW_STORAGE_KEY, key);
        } catch {
            // 記不住只影響下次打開的預設，這一次照樣切換
        }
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
