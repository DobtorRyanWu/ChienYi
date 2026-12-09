/** @odoo-module **/

import { AttendeeCalendarCommonRenderer } from "@calendar/views/attendee_calendar/common/attendee_calendar_common_renderer";
import { patch } from "@web/core/utils/patch";
import { CalendarCommonRenderer } from "@web/views/calendar/calendar_common/calendar_common_renderer";
import { isSourceRecord } from "./calendar_sources";
import { isTodoRecord } from "./todo_overlay_model";

// 核心替「已經過去的事件」加的樣式（變淡）。逾期的待辦要更顯眼而不是變淡，所以拿掉
const PAST_EVENT_CLASS = "o_past_event";
// 原生日曆依與會者回覆狀態加的樣式字首；待辦沒有回覆狀態
const ATTENDEE_STATUS_CLASS_PREFIX = "o_attendee_status_";
const URGENT = "urgent";
// 別張行事曆畫進來的東西（calendar_sources.js）：共用的樣式名，與標題前小圖示的 CSS 變數（樣式在 todo_overlay.scss）
const SOURCE_EVENT_CLASS = "o_qy_source_event";
const SOURCE_ICON_CSS_VAR = "--qy-source-icon";

/** 圖層畫進來、不是這張日曆自己的紀錄：待辦，或別張行事曆的東西。都不能拖，點了開它自己的表單 */
function isOverlayRecord(record) {
    return isTodoRecord(record) || isSourceRecord(record);
}

/**
 * 日／週／月檢視：待辦用自己的外觀，點了直接開待辦表單（日曆自己的紀錄才跳小視窗）。
 * 別張行事曆的東西（1.8.0 行事曆互通）外觀照它自己的顏色，只多一個樣式名與標題前的小圖示，點了開它自己的表單。
 *
 * 掛在所有日曆共用的 CalendarCommonRenderer 上；每一段都先認「這筆是不是圖層畫進來的」，
 * 沒有待辦圖層的日曆（data.records 裡不會有這些）行為完全不變。
 */
patch(CalendarCommonRenderer.prototype, {
    /** @override */
    eventClassNames({ event }) {
        const classNames = super.eventClassNames(...arguments);
        const record = this.props.model.records[event.id];
        if (isSourceRecord(record)) {
            classNames.push(SOURCE_EVENT_CLASS);
            return classNames;
        }
        if (!isTodoRecord(record)) {
            return classNames;
        }
        const todoClassNames = classNames.filter((name) => name !== PAST_EVENT_CLASS);
        // qyState：overdue（逾期）、today（今天到期）、planned（還沒到期）
        todoClassNames.push("o_qy_todo_event", `o_qy_todo_${record.qyState}`);
        if (record.qyUrgency === URGENT) {
            todoClassNames.push("o_qy_todo_urgent");
        }
        return todoClassNames;
    },

    /**
     * @override
     * 共用的日曆只要模型可編輯，整張的事件都能拖；待辦與別張行事曆的東西一律不能拖
     * （真的拖了也寫不進去：模型的 updateRecord 會擋，但畫面不該讓人拖得動）。
     */
    convertRecordToEvent(record) {
        const event = super.convertRecordToEvent(...arguments);
        if (isOverlayRecord(record)) {
            event.editable = false;
        }
        return event;
    },

    /**
     * @override
     * 別張行事曆的東西：標題前的小圖示。圖示是哪一個由來源決定（登記時給的字元），
     * 寫成事件元素上的 CSS 變數交給樣式畫；不直接往標題裡塞元素，標題重畫時才不會不見
     */
    onEventDidMount({ el, event }) {
        super.onEventDidMount(...arguments);
        const record = this.props.model.records[event.id];
        if (isSourceRecord(record) && record.qySourceIcon) {
            el.style.setProperty(SOURCE_ICON_CSS_VAR, JSON.stringify(record.qySourceIcon));
        }
    },

    /** @override */
    onClick(info) {
        const record = this.props.model.records[info.event.id];
        if (isOverlayRecord(record)) {
            return this.props.editRecord(record);
        }
        return super.onClick(...arguments);
    },

    /** @override */
    onDblClick(info) {
        const record = this.props.model.records[info.event.id];
        if (isOverlayRecord(record)) {
            return this.props.editRecord(record);
        }
        return super.onDblClick(...arguments);
    },
});

/**
 * 原生日曆自己還會在核心之後加「與會者回覆狀態」的樣式（上面那段補丁在它之前跑，拿不掉），
 * 所以在它這一層再把待辦（與別張行事曆的東西）身上的回覆狀態樣式拿掉。
 */
patch(AttendeeCalendarCommonRenderer.prototype, {
    /** @override */
    eventClassNames({ event }) {
        const classNames = super.eventClassNames(...arguments);
        if (!isOverlayRecord(this.props.model.records[event.id])) {
            return classNames;
        }
        return classNames.filter((name) => !name.startsWith(ATTENDEE_STATUS_CLASS_PREFIX));
    },
});
