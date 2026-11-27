/** @odoo-module **/
// 「待辦與重要訊息」（2026-11-27）。淞源 2026-11-26 會議記錄 2.11：公司負責人在儀表板要看的是
// 「這個案子還有什麼待辦的事項」「有公文進來、有比較重要的訊息」；小缺失「他們自己會改善」「很占位置」，不在這裡看。
// 總覽第一頁（看得到的全部工程）與單一工程頁（props.projectId）共用這一個元件。
// 資料：後端 get_dash_todo_news 一次給三塊（待辦／近期行事曆／最近收文），各自帶狀態——讀不到就寫原因，不當成 0。
// 自己在掛上畫面之後才讀資料（不放 onWillStart）：不讓這一塊拖慢整頁第一次出現的時間。
import { Component, onMounted, onWillUpdateProps, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { LOAD_FAILED_MESSAGE, PROJECT_MODEL, STATUS_OK } from "./dash_common";

const CALENDAR_MODEL = "construction.calendar.event";
const OFFICIAL_DOC_MODEL = "construction.official.doc";
const LEVEL_OVERDUE = "overdue";
const ISO_MONTH_DAY_START = 5;          // "2026-11-27" 從第 5 個字起是 "11-27"
const DOC_STATE_PENDING = "pending";    // 公文的辦理狀態「待辦」：藥丸用提醒色

export class DashTodoNews extends Component {
    static template = "construction_company_dashboard.TodoNews";
    static props = {
        projectId: { type: [Number, Boolean], optional: true },
        onSeeAll: { type: Function, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.block = useState({ loading: true, data: null, error: false });
        this.requestSeq = 0;
        onMounted(() => this.load(this.props.projectId));
        onWillUpdateProps((nextProps) => {
            if (nextProps.projectId !== this.props.projectId) {
                this.load(nextProps.projectId);
            }
        });
    }

    async load(projectId) {
        // 換工程時前一次的回應可能比較晚到：只收最後一次要的那份
        const seq = ++this.requestSeq;
        this.block.loading = true;
        try {
            const data = await this.orm.call(PROJECT_MODEL, "get_dash_todo_news", [], { project_id: projectId || false });
            if (seq !== this.requestSeq) {
                return;
            }
            this.block.data = data;
            this.block.error = false;
        } catch (error) {
            if (seq !== this.requestSeq) {
                return;
            }
            // 大聲失敗：讀不到就明講，不留空白
            console.error("待辦與重要訊息讀取失敗", error);
            this.block.data = null;
            this.block.error = LOAD_FAILED_MESSAGE;
        } finally {
            if (seq === this.requestSeq) {
                this.block.loading = false;
            }
        }
    }

    // ── 整塊的狀態 ──────────────────────────────────────────────────────
    get scoped() {
        return Boolean(this.props.projectId);
    }

    /** 整塊讀不到（帳號被擋、別家的工程）時的原因；讀得到是 false */
    get blockMessage() {
        if (this.block.error) {
            return this.block.error;
        }
        const data = this.block.data;
        return data && data.status !== STATUS_OK ? data.message || LOAD_FAILED_MESSAGE : false;
    }

    _part(key) {
        const data = this.block.data;
        return (data && data.status === STATUS_OK && data[key]) || null;
    }

    _partOk(part) {
        return Boolean(part && part.status === STATUS_OK);
    }

    // ── 待辦 ────────────────────────────────────────────────────────────
    get todoTitle() {
        return this.scoped ? "這個案子的待辦" : "各案待辦";
    }

    get todo() {
        return this._part("todo");
    }

    get todoOk() {
        return this._partOk(this.todo);
    }

    get todoMoreCount() {
        return this.todoOk ? this.todo.counts.total - this.todo.items.length : 0;
    }

    get todoDeniedText() {
        return this.todoOk ? this.todo.denied.join("、") : "";
    }

    /** 期限的白話：逾期 3 天／今天到期／還剩 5 天（燈號旁邊一定有這行字，不只靠顏色） */
    deadlineText(item) {
        if (item.days_left < 0) {
            return `逾期 ${-item.days_left} 天`;
        }
        return item.days_left === 0 ? "今天到期" : `還剩 ${item.days_left} 天`;
    }

    isOverdue(item) {
        return item.level === LEVEL_OVERDUE;
    }

    // ── 重要訊息：近期行事曆＋最近收文（沒裝公文行事曆模組就整塊不顯示）───────
    get events() {
        return this._part("events");
    }

    get docs() {
        return this._part("docs");
    }

    get newsShown() {
        const installed = (part) => Boolean(part && (part.status !== STATUS_OK || part.installed));
        return installed(this.events) || installed(this.docs);
    }

    get eventsOk() {
        return this._partOk(this.events);
    }

    get docsOk() {
        return this._partOk(this.docs);
    }

    get eventsMoreCount() {
        return this.eventsOk ? this.events.count - this.events.items.length : 0;
    }

    get docsMoreCount() {
        return this.docsOk ? this.docs.count - this.docs.items.length : 0;
    }

    /** 行事曆的燈：紅＝過了還沒完成、黃＝今天、綠＝之後 */
    eventLamp(item) {
        if (item.overdue) {
            return "overdue";
        }
        return item.is_today ? "today" : "later";
    }

    /** 第二行小字：權責人・工程・地點（有的才列；單一工程頁不重複寫工程名稱） */
    eventSubText(item) {
        return [item.responsible, this.scoped ? "" : item.project_name, item.location].filter(Boolean).join("・");
    }

    /** 第二行小字：來文機關・文號・工程 */
    docSubText(item) {
        return [item.organization, item.doc_number, this.scoped ? "" : item.project_name].filter(Boolean).join("・");
    }

    docPill(item) {
        return item.state === DOC_STATE_PENDING ? "wait" : "muted";
    }

    shortDay(isoDay) {
        return isoDay ? isoDay.slice(ISO_MONTH_DAY_START) : "—";
    }

    // ── 點一筆開單據 ────────────────────────────────────────────────────
    async _openForm(model, resId) {
        await this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: model,
            res_id: resId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    async openTodo(item) {
        await this._openForm(item.model, item.res_id);
    }

    async openEvent(item) {
        await this._openForm(CALENDAR_MODEL, item.id);
    }

    async openDoc(item) {
        await this._openForm(OFFICIAL_DOC_MODEL, item.id);
    }

    seeAll() {
        if (this.props.onSeeAll) {
            this.props.onSeeAll();
        }
    }
}
