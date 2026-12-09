/** @odoo-module **/

import { onWillUnmount, useExternalListener, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";

/**
 * 原生日曆右側欄的「拖曳調寬」：格子與右側欄中間放一條分隔條，按住左右拖。
 *
 * 寬度記在瀏覽器（每台電腦、每個瀏覽器各記各的），不存資料庫。
 * 核心有 @web/core/resizable_panel，但它要把整個側欄包進自己的外框，
 * 會動到別的模組也在擴充的樣板結構，所以這裡只借用它的做法、自己處理分隔條。
 * 樣板在 todo_overlay_controller.xml，樣式在 todo_overlay.scss。
 */

// 瀏覽器記住右側欄寬度的鍵
const SIDEBAR_WIDTH_STORAGE_KEY = "qy_todo.calendar_sidebar_width";
// 還沒拖過時的寬度：原生是 210px，待辦標題只看得到八個字左右
export const SIDEBAR_DEFAULT_WIDTH = 320;
// 最窄寬度用 rem 算，跟著後台字級走：8069 和正式站的基底模組把後台字放大到 20px（原本 16px），
// 寫死 px 的話，大字下拖到最窄，抬頭「我的待辦」會一字一行、筆數被截掉、小月曆被切。
// 15rem＝小字 240px、大字 300px（大字實量 300px 起抬頭才排成一行）
const SIDEBAR_MIN_WIDTH_REM = 15;
// 讀不到根元素字級時，當成瀏覽器預設的 16px
const FALLBACK_ROOT_FONT_SIZE = 16;
// 最寬到「格子＋右側欄」那一列的一半，行事曆格子才不會被擠不見
export const SIDEBAR_MAX_RATIO = 0.5;
// 樣式用這個 CSS 變數決定右側欄的寬度
const WIDTH_CSS_VARIABLE = "--qy-todo-sidebar-width";
// 拖曳中掛在 body 上：整個畫面的游標都是左右箭頭，也不會選到文字
const DRAGGING_CLASS = "o_qy_todo_sidebar_dragging";
const SIDEBAR_CONTAINER_SELECTOR = ".o_calendar_sidebar_container";
const PRIMARY_BUTTON = 0;

/** 現在的最窄寬度（px）：15rem 乘上根元素的字級 */
export function sidebarMinWidth() {
    const rootFontSize = Number.parseFloat(getComputedStyle(document.documentElement).fontSize);
    const fontSize = Number.isFinite(rootFontSize) && rootFontSize > 0 ? rootFontSize : FALLBACK_ROOT_FONT_SIZE;
    return Math.round(SIDEBAR_MIN_WIDTH_REM * fontSize);
}

/** 預設寬度；字級大到最窄寬度超過預設時，以最窄寬度為準 */
function defaultSidebarWidth() {
    return Math.max(SIDEBAR_DEFAULT_WIDTH, sidebarMinWidth());
}

/**
 * 把寬度限制在最小寬度與「可用寬度的一半」之間。
 * 畫面太窄（一半還不到最小寬度）時以最小寬度為準。
 */
export function clampSidebarWidth(width, availableWidth, minWidth = sidebarMinWidth()) {
    const maxWidth = Math.max(minWidth, Math.floor(availableWidth * SIDEBAR_MAX_RATIO));
    return Math.min(Math.max(Math.round(width), minWidth), maxWidth);
}

/** 上次存的寬度；沒存過或存的不是數字就用預設。以前存的比現在的最窄還窄（例如小字時存的 210），拉回最窄 */
function readStoredWidth() {
    const stored = Number.parseInt(browser.localStorage.getItem(SIDEBAR_WIDTH_STORAGE_KEY), 10);
    return Number.isFinite(stored) ? Math.max(stored, sidebarMinWidth()) : defaultSidebarWidth();
}

export function useSidebarResizer() {
    const state = useState({ width: readStoredWidth() });
    // 拖曳中的暫存：{ handle, pointerId, container, wrapper, rtl, grabOffset, width, minWidth }
    let drag = null;

    /** 滑鼠目前位置換算成右側欄的寬度（還沒套上下限） */
    function widthAt(ev) {
        const rect = drag.container.getBoundingClientRect();
        const distance = drag.rtl ? ev.clientX - rect.left : rect.right - ev.clientX;
        return distance + drag.grabOffset;
    }

    // 排好、還沒執行的「通知日曆重算寬度」；同一個畫面更新週期只通知一次
    let gridResizeFrame = null;

    /**
     * 日曆格子（FullCalendar）只在視窗大小改變時重算欄寬，右側欄變寬變窄它不會知道，
     * 拖到一半最右邊那幾天會被切掉。所以拖曳中用同一個事件通知它跟著重排。
     */
    function requestGridResize() {
        if (gridResizeFrame !== null) {
            return;
        }
        gridResizeFrame = browser.requestAnimationFrame(() => {
            gridResizeFrame = null;
            window.dispatchEvent(new Event("resize"));
        });
    }

    function stopDragging() {
        if (drag.handle.hasPointerCapture(drag.pointerId)) {
            drag.handle.releasePointerCapture(drag.pointerId);
        }
        document.body.classList.remove(DRAGGING_CLASS);
        drag = null;
    }

    function onPointerMove(ev) {
        if (!drag) {
            return;
        }
        // 拖曳中只改畫面上的寬度，不動元件狀態：每動一下就整個重畫日曆會很頓
        drag.width = clampSidebarWidth(widthAt(ev), drag.wrapper.clientWidth, drag.minWidth);
        drag.container.style.setProperty(WIDTH_CSS_VARIABLE, `${drag.width}px`);
        requestGridResize();
    }

    /** 放開（或拖曳被系統中斷）：存起來，並讓日曆照新的寬度重畫一次 */
    function onPointerUp() {
        if (!drag) {
            return;
        }
        const width = drag.width;
        stopDragging();
        browser.localStorage.setItem(SIDEBAR_WIDTH_STORAGE_KEY, String(width));
        state.width = width;
    }

    // 拖曳中的移動與放開在整個頁面層級收（核心的 resizable_panel 也是這樣），
    // 不靠分隔條自己收事件：滑鼠拖得比分隔條快、或事件沒送到分隔條時，拖曳才不會斷在半路
    const listenerOptions = { capture: true };
    useExternalListener(document, "pointermove", onPointerMove, listenerOptions);
    useExternalListener(document, "pointerup", onPointerUp, listenerOptions);
    useExternalListener(document, "pointercancel", onPointerUp, listenerOptions);
    onWillUnmount(() => {
        if (drag) {
            stopDragging();
        }
        if (gridResizeFrame !== null) {
            browser.cancelAnimationFrame(gridResizeFrame);
        }
    });

    return {
        /** 右側欄容器的 style：把目前的寬度交給樣式 */
        get style() {
            return `${WIDTH_CSS_VARIABLE}: ${state.width}px`;
        },

        onPointerDown(ev) {
            if (ev.button !== PRIMARY_BUTTON) {
                return;
            }
            const handle = ev.currentTarget;
            const wrapper = handle.parentElement;
            const container = wrapper.querySelector(SIDEBAR_CONTAINER_SELECTOR);
            if (!container) {
                return;
            }
            ev.preventDefault();
            const rect = container.getBoundingClientRect();
            const rtl = getComputedStyle(container).direction === "rtl";
            const distance = rtl ? ev.clientX - rect.left : rect.right - ev.clientX;
            drag = {
                handle,
                pointerId: ev.pointerId,
                container,
                wrapper,
                rtl,
                // 按下的位置跟右側欄邊緣差幾 px：拖的時候補回去，一按下才不會跳一下
                grabOffset: rect.width - distance,
                width: state.width,
                // 字級拖曳中不會變，按下時算一次就好，不用每動一下都讀一次樣式
                minWidth: sidebarMinWidth(),
            };
            handle.setPointerCapture(ev.pointerId);
            document.body.classList.add(DRAGGING_CLASS);
        },

        /** 按兩下分隔條：回到預設寬度 */
        reset() {
            browser.localStorage.removeItem(SIDEBAR_WIDTH_STORAGE_KEY);
            state.width = defaultSidebarWidth();
        },
    };
}
