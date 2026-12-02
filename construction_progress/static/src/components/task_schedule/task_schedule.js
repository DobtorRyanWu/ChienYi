/** @odoo-module **/
// 契約工項施工時程（甘特圖第三段，使用者 2026-12-01：把甘特圖加進工程管理系統）。
// 一個工程的契約工項排成一張時程圖，每個工項兩條：
//   預定——工項的預定開始／完成；可以拖整條移動、拖兩端拉長縮短、在空白處拖一段建立，或選一列在上方直接填日期。
//           上層工項自己沒填時由子項彙總（淡色，不能拖；在那一列拖一段或填日期就變成它自己的）。
//   實際——已確認的施工日誌裡有施作數量的最早與最晚日期（後端算好，這裡只畫）。
// 資料與存檔都在後端（project.project.get_task_schedule_data、project.task.set_planned_dates，以看的人的權限）；
// 這裡只排版。can_edit 是 False（受限帳號、沒有工項寫入權）時整個畫面唯讀。
import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { useSetupAction } from "@web/search/action_hook";
import { Layout } from "@web/search/layout";
import { TimelineChart } from "../timeline_chart/timeline_chart";
import { ZOOM_MONTH, daysBetween, formatDate } from "../timeline_chart/timeline_utils";

export const TASK_SCHEDULE_TAG = "progress_task_schedule";
const PROJECT_MODEL = "project.project";
const TASK_MODEL = "project.task";
const PROJECT_ORDER = "name";
const KIND_PLANNED = "planned";
const KIND_ACTUAL = "actual";
const TRACK_PLANNED = 0;
const TRACK_ACTUAL = 1;
const ROW_TRACKS = 2;
const LABEL_WIDTH = 380;            // 名稱欄比預設寬：工項名稱長，下面還有一行預定／實際的日期
const LEGEND = [
    { kind: KIND_PLANNED, label: "預定（淡色＝由子項彙總）" },
    { kind: KIND_ACTUAL, label: "實際（已確認的施工日誌有施作的最早～最晚日期）" },
];
const LOAD_FAILED_MESSAGE = "讀取失敗";
const NO_ACCESS_MESSAGE = "無權限查看";
const SAVE_FAILED_MESSAGE = "預定日期沒有存成功";

function isAccessError(error) {
    const name = error && error.data && error.data.name;
    return Boolean(name && String(name).includes("AccessError"));
}

/** 伺服器回的錯誤訊息（例如「預定完成不可以早於預定開始」）；拿不到就用預設的那一句 */
function errorMessage(error, fallback) {
    return (error && error.data && error.data.message) || fallback;
}

const span = (start, end) => `${formatDate(start)}～${formatDate(end)}`;

/** 後端的一個工項 → 時程元件的一列 */
export function shapeTaskRow(task, collapsed, canEdit) {
    const bars = [];
    const parts = [];
    if (task.planned_start && task.planned_end) {
        const days = daysBetween(task.planned_start, task.planned_end);
        bars.push({
            key: "planned",
            start: task.planned_start,
            end: task.planned_end,
            kind: KIND_PLANNED,
            track: TRACK_PLANNED,
            ghost: !task.planned_own,
            editable: canEdit && task.planned_own,
            label: `${days} 天`,
            tip: {
                title: task.planned_own ? "預定" : "預定（由子項彙總）",
                lines: [["預定開始", formatDate(task.planned_start)], ["預定完成", formatDate(task.planned_end)], ["工期", `${days} 天`]],
            },
        });
        parts.push(`預定 ${span(task.planned_start, task.planned_end)}${task.planned_own ? "" : "（彙總）"}`);
    } else {
        parts.push("預定 未填");
    }
    if (task.actual_start && task.actual_end) {
        bars.push({
            key: "actual",
            start: task.actual_start,
            end: task.actual_end,
            kind: KIND_ACTUAL,
            track: TRACK_ACTUAL,
            label: `完成 ${task.completion_rate}%`,
            tip: {
                title: "實際（施工日誌）",
                lines: [["最早施作", formatDate(task.actual_start)], ["最晚施作", formatDate(task.actual_end)], ["完成率", `${task.completion_rate}%`]],
            },
        });
        parts.push(`實際 ${span(task.actual_start, task.actual_end)}`);
    }
    return {
        id: task.id,
        label: task.item_no ? `${task.item_no}　${task.name}` : task.name,
        sublabel: parts.join("｜"),
        depth: task.depth,
        hasChildren: task.has_children,
        collapsed,
        clickable: true,
        tracks: ROW_TRACKS,
        // 自己還沒有預定的列（沒填，或只有子項彙總的淡色橫條）可以在空白處拖一段建立
        creatable: canEdit && !task.planned_own,
        bars,
        markers: [],
    };
}

export class TaskSchedule extends Component {
    static template = "construction_progress.TaskSchedule";
    static components = { Layout, TimelineChart };
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.display = { controlPanel: {} };
        this.legend = LEGEND;
        this.zoom = ZOOM_MONTH;
        this.labelWidth = LABEL_WIDTH;
        this.rowTracks = ROW_TRACKS;
        const action = this.props.action || {};
        const context = action.context || {};
        const params = action.params || {};
        const restored = this.props.state || {};
        // 從工程案件表單的按鈕進來：按鈕帶著那個工程（active_id）；從選單進來要自己選
        const requested = restored.projectId || params.project_id
            || (context.active_model === PROJECT_MODEL && context.active_id) || false;
        this.state = useState({
            projects: [],
            projectId: requested || false,
            loading: false,
            saving: false,
            error: false,
            data: null,
            collapsed: {},          // 收起來的工項 id
            selectedId: false,
            editStart: "",
            editEnd: "",
        });
        useSetupAction({ getLocalState: () => ({ projectId: this.state.projectId }) });
        if (this.env.config && typeof this.env.config.setDisplayName === "function") {
            this.env.config.setDisplayName("工項施工時程");   // 直接開網址時麵包屑不要顯示「未命名的」
        }
        onWillStart(async () => {
            await this.loadProjects();
            if (this.state.projectId) {
                await this.loadData(true);
            }
        });
    }

    // ── 資料 ────────────────────────────────────────────────────────────
    async loadProjects() {
        try {
            this.state.projects = await this.orm.searchRead(PROJECT_MODEL, [["active", "=", true]], ["name", "code"], { order: PROJECT_ORDER });
        } catch (error) {
            console.error("工程清單讀取失敗", error);
            this.state.error = LOAD_FAILED_MESSAGE;
        }
    }

    /** fresh＝換了工程（或第一次讀）：收合狀態重設成「只看大項」、取消選取；存檔後重讀不重設 */
    async loadData(fresh) {
        const projectId = this.state.projectId;
        this.state.loading = true;
        this.state.error = false;
        try {
            const data = await this.orm.call(PROJECT_MODEL, "get_task_schedule_data", [projectId]);
            if (projectId !== this.state.projectId) {
                return;     // 等資料的時候已經換到別的工程
            }
            this.state.data = data;
            if (fresh) {
                this.collapseToTop(data);
                this.clearSelection();
            } else if (this.state.selectedId && !data.tasks.some((task) => task.id === this.state.selectedId)) {
                this.clearSelection();
            } else if (this.state.selectedId) {
                this.fillEditor(this.selectedTask);
            }
        } catch (error) {
            console.error("工項施工時程讀取失敗", error);
            this.state.data = null;
            this.state.error = isAccessError(error) ? NO_ACCESS_MESSAGE : LOAD_FAILED_MESSAGE;
        } finally {
            this.state.loading = false;
        }
    }

    async onProjectChange(ev) {
        this.state.projectId = parseInt(ev.target.value) || false;
        this.state.data = null;
        if (this.state.projectId) {
            await this.loadData(true);
        }
    }

    get canEdit() {
        return Boolean(this.state.data && this.state.data.can_edit);
    }

    get today() {
        return this.state.data ? this.state.data.today : false;
    }

    /** 工程早就結束或還沒開始：一開始先看契約開工日（不然畫面上可能一條橫條都沒有） */
    get focusDate() {
        const project = this.state.data && this.state.data.project;
        if (!project || !project.contract_start) {
            return false;
        }
        const outside = this.today < project.contract_start || (project.contract_end && this.today > project.contract_end);
        return outside ? project.contract_start : false;
    }

    // ── 展開與收合 ──────────────────────────────────────────────────────
    /** 只看大項：有子項的工項全部收起來 */
    collapseToTop(data) {
        const collapsed = {};
        for (const task of (data || this.state.data).tasks) {
            if (task.has_children) {
                collapsed[task.id] = true;
            }
        }
        this.state.collapsed = collapsed;
    }

    expandAll() {
        this.state.collapsed = {};
    }

    onToggleRow(row) {
        this.state.collapsed[row.id] = !this.state.collapsed[row.id];
    }

    /** 畫面上要列的列：收起來的工項底下全部不列 */
    get rows() {
        const data = this.state.data;
        const rows = [];
        let hideDeeperThan = null;
        for (const task of data ? data.tasks : []) {
            if (hideDeeperThan !== null) {
                if (task.depth > hideDeeperThan) {
                    continue;
                }
                hideDeeperThan = null;
            }
            const collapsed = Boolean(task.has_children && this.state.collapsed[task.id]);
            rows.push(shapeTaskRow(task, collapsed, this.canEdit));
            if (collapsed) {
                hideDeeperThan = task.depth;
            }
        }
        return rows;
    }

    get counts() {
        const tasks = this.state.data ? this.state.data.tasks : [];
        return {
            total: tasks.length,
            planned: tasks.filter((task) => task.planned_own).length,
            actual: tasks.filter((task) => task.actual_start).length,
        };
    }

    // ── 選一列填日期 ────────────────────────────────────────────────────
    get selectedTask() {
        const data = this.state.data;
        return (data && data.tasks.find((task) => task.id === this.state.selectedId)) || null;
    }

    fillEditor(task) {
        this.state.editStart = task && task.planned_own ? task.planned_start : "";
        this.state.editEnd = task && task.planned_own ? task.planned_end : "";
    }

    onRowClick(row) {
        this.state.selectedId = row.id;
        this.fillEditor(this.selectedTask);
    }

    clearSelection() {
        this.state.selectedId = false;
        this.fillEditor(null);
    }

    onEditStart(ev) {
        this.state.editStart = ev.target.value || "";
    }

    onEditEnd(ev) {
        this.state.editEnd = ev.target.value || "";
    }

    async saveEditor() {
        await this.savePlanned(this.state.selectedId, this.state.editStart || false, this.state.editEnd || false);
    }

    async clearPlanned() {
        await this.savePlanned(this.state.selectedId, false, false);
    }

    // ── 存檔（拖曳、建立、填日期都走這裡）──────────────────────────────────
    async savePlanned(taskId, start, end) {
        if (!taskId || this.state.saving) {
            return;
        }
        this.state.saving = true;
        try {
            await this.orm.call(TASK_MODEL, "set_planned_dates", [[taskId], start, end]);
        } catch (error) {
            // 伺服器不收（例如完成早於開始、沒有權限）是預期內的事：跳一則說明就好，不當成程式錯誤；
            // 也不再往上丟，不然畫面還會多跳一個系統錯誤視窗
            console.warn("預定日期沒有存成功", error);
            this.notification.add(errorMessage(error, SAVE_FAILED_MESSAGE), { title: SAVE_FAILED_MESSAGE, type: "danger" });
            if (error && typeof error.preventDefault === "function") {
                error.preventDefault();
            }
        } finally {
            this.state.saving = false;
        }
        // 不管成功或失敗都重讀：成功要看到上層彙總跟著變；失敗要回到資料庫裡真正的樣子
        await this.loadData(false);
    }

    async onBarChange(row, bar, start, end) {
        await this.savePlanned(row.id, start, end);
    }

    async onBarCreate(row, start, end) {
        await this.savePlanned(row.id, start, end);
    }
}

registry.category("actions").add(TASK_SCHEDULE_TAG, TaskSchedule);
