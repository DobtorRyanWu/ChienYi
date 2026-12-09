/** @odoo-module **/

/**
 * 月檢視上下捲動換月份（使用者 12-02 要的；原生 Odoo 18 行事曆沒有這個功能）：
 * - 電腦：在月格子上滾滑鼠滾輪，往下＝下個月、往上＝上個月。
 * - 手機：在月格子上用手指上下滑，往上滑＝下個月、往下滑＝上個月（原生的左右滑照舊）。
 *
 * 只管月檢視的格子：右側欄、日／週檢視（要捲時段）、年檢視都照原本的捲動。
 * 格子裡如果有真的捲得動的地方（例如「+N 則」展開的小視窗），先讓它捲，捲到底才換月份。
 *
 * 狀態放在控制器（這個 hook）上，不放在格子元件上：格子換月份時會整個重建，
 * 放在格子上的話，觸控板慣性還在送滾輪事件時就會被當成新的一次，一口氣跳好幾個月。
 */

const MONTH_SCALE = "month";
const RENDERER_SELECTOR = ".o_calendar_renderer";
// 正在拖曳會議時（核心的拖曳替身），手指上下動是在搬會議，不是要換月份
const DRAG_MIRROR_SELECTOR = ".o_event.fc-mirror";

// 滾輪累積到這個距離才換月份：一般滑鼠滾一格約 100px，觸控板輕輕一撥也會超過
const WHEEL_SWITCH_DISTANCE = 50;
// 滾輪停下超過這麼久，才算下一次捲動。同一次捲動（含觸控板的慣性）只換一個月
const WHEEL_GESTURE_GAP_MS = 300;
// 滾輪以「行」為單位時（Firefox），一行折算成多少 px
const WHEEL_LINE_HEIGHT = 16;
// FullCalendar 的月格子常因為進位多出幾 px 可以捲（20px 大字下量到 7px）；
// 這種假捲動不算，不然第一次滾只會動那幾 px、要滾第二次才換月份
const MIN_REAL_OVERFLOW = 24;

// 手指上下滑至少這麼遠才換月份
const SWIPE_MIN_DISTANCE = 60;
// 上下位移要大於左右位移的這個倍數，才算上下滑
const SWIPE_DIRECTION_RATIO = 1.5;
// 按住太久才放開的是拖曳或長按，不是滑
const SWIPE_MAX_DURATION_MS = 800;
// 核心的左右滑：左右位移超過格子寬度的 1/6 就換（web CalendarRenderer 的 swipeDistanceRatio）。
// 超過的交給它，不然斜斜一滑會左右、上下各換一次
const CORE_SWIPE_DISTANCE_RATIO = 6;

/** 這個元素能不能再往 direction（正＝往下、負＝往上）捲 */
function canElementScroll(el, direction) {
    const overflowY = getComputedStyle(el).overflowY;
    if (overflowY !== "auto" && overflowY !== "scroll") {
        return false;
    }
    const maxScrollTop = el.scrollHeight - el.clientHeight;
    if (maxScrollTop < MIN_REAL_OVERFLOW) {
        return false;
    }
    return direction > 0 ? el.scrollTop < maxScrollTop - 1 : el.scrollTop > 1;
}

/** 從 target 往外找到 boundary（含）為止，有沒有哪一層還能往 direction 捲 */
function canScrollWithin(target, boundary, direction) {
    for (let el = target; el && el.nodeType === Node.ELEMENT_NODE; el = el.parentElement) {
        if (canElementScroll(el, direction)) {
            return true;
        }
        if (el === boundary) {
            break;
        }
    }
    return false;
}

function wheelPixels(ev) {
    return ev.deltaMode === WheelEvent.DOM_DELTA_LINE ? ev.deltaY * WHEEL_LINE_HEIGHT : ev.deltaY;
}

/**
 * @param {Object} params
 * @param {() => string} params.getScale 日曆現在的檢視（day／week／month／year）
 * @param {(move: "next" | "previous") => any} params.move 換到下一段／上一段（核心的 setDate）
 */
export function useMonthScroll({ getScale, move }) {
    const wheel = { distance: 0, lastAt: 0, switched: false };
    let touch = null;

    function monthRenderer(ev) {
        if (getScale() !== MONTH_SCALE || !(ev.target instanceof Element)) {
            return null;
        }
        return ev.target.closest(RENDERER_SELECTOR);
    }

    return {
        /** @param {WheelEvent} ev */
        onWheel(ev) {
            const renderer = monthRenderer(ev);
            // Ctrl＋滾輪是縮放畫面；左右滾輪（觸控板橫撥）不換月份
            if (!renderer || ev.ctrlKey || !ev.deltaY || Math.abs(ev.deltaX) > Math.abs(ev.deltaY)) {
                return;
            }
            const now = Date.now();
            const newGesture = now - wheel.lastAt > WHEEL_GESTURE_GAP_MS;
            wheel.lastAt = now;
            if (newGesture) {
                wheel.distance = 0;
                wheel.switched = false;
            } else if (wheel.switched) {
                // 這一次捲動已經換過了：剩下的（慣性）吃掉，也不要捲到新月份的格子
                ev.preventDefault();
                return;
            }
            if (canScrollWithin(ev.target, renderer, ev.deltaY)) {
                return;
            }
            ev.preventDefault();
            wheel.distance += wheelPixels(ev);
            if (Math.abs(wheel.distance) < WHEEL_SWITCH_DISTANCE) {
                return;
            }
            wheel.switched = true;
            move(wheel.distance > 0 ? "next" : "previous");
        },

        /** @param {TouchEvent} ev */
        onTouchStart(ev) {
            const renderer = monthRenderer(ev);
            if (!renderer || ev.touches.length !== 1) {
                touch = null;
                return;
            }
            const { clientX, clientY } = ev.touches[0];
            touch = {
                x: clientX,
                y: clientY,
                at: Date.now(),
                width: renderer.getBoundingClientRect().width,
                // 手指一放下時格子還捲得動的方向，交給原生捲動；捲到底以後再滑一次才換月份
                canScrollDown: canScrollWithin(ev.target, renderer, 1),
                canScrollUp: canScrollWithin(ev.target, renderer, -1),
            };
        },

        /** @param {TouchEvent} ev */
        onTouchEnd(ev) {
            const start = touch;
            touch = null;
            if (!start || getScale() !== MONTH_SCALE || document.querySelector(DRAG_MIRROR_SELECTOR)) {
                return;
            }
            const { clientX, clientY } = ev.changedTouches[0];
            const dx = clientX - start.x;
            const dy = clientY - start.y;
            if (
                Date.now() - start.at > SWIPE_MAX_DURATION_MS ||
                Math.abs(dy) < SWIPE_MIN_DISTANCE ||
                Math.abs(dy) < Math.abs(dx) * SWIPE_DIRECTION_RATIO ||
                Math.abs(dx) > start.width / CORE_SWIPE_DISTANCE_RATIO
            ) {
                return;
            }
            // 手指往上滑（dy < 0）跟滾輪往下一樣：下個月
            if (dy < 0 && !start.canScrollDown) {
                move("next");
            } else if (dy > 0 && !start.canScrollUp) {
                move("previous");
            }
        },

        onTouchCancel() {
            touch = null;
        },
    };
}
