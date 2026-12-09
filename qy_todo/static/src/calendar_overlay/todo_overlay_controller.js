/** @odoo-module **/

import { AttendeeCalendarController } from "@calendar/views/attendee_calendar/attendee_calendar_controller";
import { useEffect, useRef } from "@odoo/owl";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { DropdownItem } from "@web/core/dropdown/dropdown_item";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { CalendarController } from "@web/views/calendar/calendar_controller";
import { FormViewDialog } from "@web/views/view_dialogs/form_view_dialog";
import { isSourceRecord } from "./calendar_sources";
import { hasTodoLayer, todoLayerInfo } from "./layer_registry";
import { useMonthScroll } from "./month_scroll";
import { useSidebarResizer } from "./sidebar_resizer";
import { isTodoRecord } from "./todo_overlay_model";
import { TodoCalendarPanel } from "./todo_panel";

// 從日曆開待辦時用的表單視窗（views/mail_activity_views.xml）
const TODO_FORM_DIALOG_ACTION = "qy_todo.action_qy_todo_form_dialog";
// 新增待辦的精靈（wizard/wizard_views.xml）
const TODO_CREATE_ACTION = "qy_todo.action_qy_todo_create_wizard";
// 核心每一張日曆的樣板最外層都標了這個 ref（web.CalendarController）
const ROOT_REF = "root";
// 滾輪要能擋掉原本的捲動（換了月份就不要再捲新月份的格子），所以不能是 passive
const WHEEL_LISTENER_OPTIONS = { passive: false };
// 「新增」下拉第一項：從按鈕建那張日曆自己的東西時，預設排在下一個整點、佔一小時
const NEW_RECORD_DEFAULT_HOURS = 1;

/**
 * 掛在所有日曆共用的 CalendarController 上（1.5.0 以前只掛在原生日曆的 controller）：
 * - 月檢視滾輪／上下滑換月份：所有日曆都有。
 * - 「我的待辦」圖層的操作（開待辦表單、新增、開關、右側欄拖寬）：方法每張日曆都有，
 *   但只有開了圖層的日曆（layer_registry.js）樣板才會用到。
 */
patch(CalendarController.prototype, {
    /** @override */
    setup() {
        super.setup(...arguments);
        this.qySetupMonthScroll();
        // 右側欄的拖曳調寬（分隔條在 todo_overlay_controller.xml）：跟著待辦圖層走
        this.qySidebar = hasTodoLayer(this.props.resModel) ? useSidebarResizer() : null;
    },

    /**
     * 月檢視：滾輪／上下滑換月份。事件直接掛在最外層的元素上，不寫在樣板裡：
     * 各模組的日曆樣板是各自從核心複製出去改的，改核心樣板傳不到比本模組早載入的那些；
     * 用程式掛，每一張日曆（包含以後新增的）才都有。
     * month_scroll.js 只處理落在月格子（o_calendar_renderer）上的事件，右側欄、工具列照常捲。
     */
    qySetupMonthScroll() {
        const monthScroll = useMonthScroll({
            getScale: () => this.model.scale,
            move: (direction) => this.setDate(direction),
        });
        const rootRef = useRef(ROOT_REF);
        useEffect(
            (root) => {
                if (!root) {
                    return; // 這張日曆的樣板沒有沿用核心的外框：不掛
                }
                const listeners = [
                    ["wheel", monthScroll.onWheel, WHEEL_LISTENER_OPTIONS],
                    ["touchstart", monthScroll.onTouchStart],
                    ["touchend", monthScroll.onTouchEnd],
                    ["touchcancel", monthScroll.onTouchCancel],
                ];
                for (const [type, handler, options] of listeners) {
                    root.addEventListener(type, handler, options);
                }
                return () => {
                    for (const [type, handler, options] of listeners) {
                        root.removeEventListener(type, handler, options);
                    }
                };
            },
            () => [rootRef.el]
        );
    },

    /** 這張日曆現在有沒有「我的待辦」圖層（模型有登記、這個帳號取得到待辦）；樣板用它決定顯不顯示 */
    get qyTodoLayerOn() {
        return Boolean(this.qySidebar && this.model.qyTodoPanel);
    },

    /** 開一筆待辦的表單視窗；關掉後重讀，日曆上的橫條與右側清單才會跟著變 */
    async qyOpenTodoForm(activityId) {
        const action = await this.action.loadAction(TODO_FORM_DIALOG_ACTION);
        return this.action.doAction({ ...action, res_id: activityId }, { onClose: () => this.model.load() });
    },

    /** 右側清單「還有 N 筆更早的逾期」：開自己全部逾期待辦的清單（動作由伺服器組，範圍跟清單的逾期一致） */
    async qyOpenOverdue() {
        const action = await this.model.orm.call("mail.activity", "qy_todo_overdue_action", []);
        return this.action.doAction(action);
    },

    /** 右側清單的「＋」：開新增待辦的精靈 */
    qyCreateTodo() {
        return this.action.doAction(TODO_CREATE_ACTION, { onClose: () => this.model.load() });
    },

    /** 工具列的「我的待辦」開關（格子裡畫不畫待辦的橫條） */
    qyToggleTodos() {
        return this.model.qyToggleTodos();
    },

    /** 工具列上某個來源的開關（格子裡畫不畫別張行事曆的東西；來源見 calendar_sources.js） */
    qyToggleSource(sourceModel) {
        return this.model.qyToggleSource(sourceModel);
    },

    /**
     * 開別張行事曆的一筆紀錄：跳它自己的表單視窗（跟核心日曆開自己的紀錄同一種視窗），人留在這張日曆上。
     * 關掉後重讀：在視窗裡改了時間、狀態，格子裡才會跟著變
     */
    qyOpenSourceRecord(record) {
        return new Promise((resolve) => {
            this.displayDialog(
                FormViewDialog,
                { resModel: record.qySourceModel, resId: record.qySourceId, title: record.title },
                {
                    onClose: () => {
                        resolve();
                        this.model.load();
                    },
                }
            );
        });
    },

    /** 「新增」下拉第一項的字：這張日曆自己的東西叫什麼（登記圖層時給的；原生日曆是「行程」） */
    get qyNativeCreateLabel() {
        return todoLayerInfo(this.props.resModel).createLabel || _t("新增");
    },

    /**
     * 「新增」下拉的第一項：建這張日曆自己的東西，跟沒有下拉以前按「新增」一樣。
     * 原生日曆有自己的新增按鈕動作（開完整的會議表單）就用它；
     * 其他日曆走核心的建立流程（跟點格子一樣），時間預設排在下一個整點
     */
    qyCreateNative() {
        if (typeof this.onClickAddButton === "function") {
            return this.onClickAddButton();
        }
        const start = luxon.DateTime.now().startOf("hour").plus({ hours: 1 });
        return this.createRecord({
            start,
            end: start.plus({ hours: NEW_RECORD_DEFAULT_HOURS }),
            isAllDay: false,
        });
    },
});

/**
 * 待辦開待辦自己的表單（完成、延期的按鈕都在上面），不開日曆那個模型的表單；
 * 別張行事曆的東西也一樣開它自己的表單。
 * 除了掛在共用的 CalendarController，子類別自己覆寫了 editRecord 的也要再掛一次
 * （原生日曆的 controller 整個改寫了它、不會往上呼叫，只掛共用層的話點待辦會拿待辦的鍵去開會議）。
 * 每次呼叫回一份新的物件：同一個物件不能拿去補兩個類別（super 會指錯）。
 */
function todoLayerControllerPatch() {
    return {
        /** @override */
        async editRecord(record) {
            if (isTodoRecord(record)) {
                return this.qyOpenTodoForm(record.qyActivityId);
            }
            if (isSourceRecord(record)) {
                return this.qyOpenSourceRecord(record);
            }
            return super.editRecord(...arguments);
        },
    };
}

/** 別的模組的日曆 controller 自己覆寫了 editRecord 時，對那個類別呼叫一次 */
export function applyTodoLayerToController(ControllerClass) {
    patch(ControllerClass.prototype, todoLayerControllerPatch());
}

applyTodoLayerToController(CalendarController);
applyTodoLayerToController(AttendeeCalendarController);

// 圖層的樣板（todo_overlay_controller.xml）用到的元件：右側清單、「新增」下拉。
// 子類別的 components 是定義時就複製好的一份，所以原生日曆的 controller 要另外加；
// 別的模組要在自己的日曆開圖層時，也要把這一組加進它的 controller
export const todoLayerComponents = { TodoCalendarPanel, Dropdown, DropdownItem };
CalendarController.components = { ...CalendarController.components, ...todoLayerComponents };
AttendeeCalendarController.components = { ...AttendeeCalendarController.components, ...todoLayerComponents };
