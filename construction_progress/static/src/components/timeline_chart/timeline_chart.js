/** @odoo-module **/
// 時程橫條（甘特圖）共用元件：左邊一欄名稱、右邊時間軸，每一列可以有幾條橫條與標記點。
// 多工程時程、單一工程時程、進度表橫條、契約工項施工時程都用這一個。
// 這裡只負責畫：要畫哪些列、每條橫條的起訖與說明文字，都由使用它的頁面整理好傳進來。
//
// rows 的形狀：
//   { id, label, sublabel?, badge?: {text, tone}, depth?, hasChildren?, collapsed?, isGroup?, clickable?,
//     tracks?（這一列上下幾條軌道；沒給就用 props.tracks）,
//     creatable?（可以在這一列的空白處拖一段，建立新的橫條；要同時給 props.onBarCreate）,
//     bars:    [{ key, start, end, kind, track?, ghost?, thin?, label?, tip?: {title, lines: [[名稱, 值], …]} }],
//              editable＝可以拖曳整條改日期、拖兩端改開始或結束（要同時給 props.onBarChange）
//              thin＝細線，疊在同一條軌道的粗橫條上（例：契約工期橫條上的「實際進度做到哪」）。細線不接滑鼠與鍵盤
//              （不然會擋住底下那條橫條的說明），所以它代表的數字要同時寫在底下橫條的 tip 與 label 裡
//     markers: [{ key, date, kind, track?, tip? }] }
// start、end、date 都是 "YYYY-MM-DD"（含當天）；kind 決定顏色（見 timeline_chart.scss 的 o_cy_tl_k_*）。
// legend 的形狀：[{ kind, label, marker?（圓點）, thin?（細線） }]。
// 顏色只表示「這是哪一種橫條」；數值與狀態一定同時用文字寫出來（列名稱下方、橫條旁、提示框），不只靠顏色。
import { Component, onMounted, onPatched, onWillRender, onWillUnmount, useEffect, useExternalListener, useRef, useState } from "@odoo/owl";
import { ZOOMS, ZOOM_KEYS, ZOOM_MONTH, barGeometry, buildHeader, computeRange, dayOf, isoOf, xOfDay } from "./timeline_utils";

const LABEL_WIDTH = 300;            // 左邊名稱欄的寬度
const LABEL_WIDTH_NARROW = 150;     // 手機或半個視窗時名稱欄縮窄，時間軸才有位置
const NARROW_VIEWPORT = 640;
const TRACK_HEIGHT = 22;            // 一條軌道的高度（一列可以有上下幾條）
const ROW_PADDING = 10;
const MIN_ROW_HEIGHT = 46;          // 名稱欄有兩行字（名稱＋底下的日期），一列至少這麼高才放得下
const GROUP_ROW_HEIGHT = 30;        // 分組標題列
const BAR_THICKNESS = 14;
const THIN_BAR_THICKNESS = 4;       // 疊在粗橫條上的細線
const MIN_BAR_WIDTH = 3;            // 只有一天的橫條在「季」刻度下不到 2 像素，至少畫這麼寬才看得到
const MARKER_SIZE = 12;
const LABEL_GAP = 6;                // 橫條與旁邊文字的距離
// 橫條旁的文字如果超出時間軸右端，時間軸右邊要多留空白放它（不然會把可捲動範圍撐得比表頭寬）。
// 文字寬度用字數估：全形字（中文、全形空白與標點）一個字寬＝字級，其他字約 0.6 個字寬；估寬一點沒關係。
const LABEL_FONT_PX = 12;           // 與 timeline_chart.scss 的 $o-cy-tl-font-small 相同
const HALF_WIDTH_RATIO = 0.6;
const FULL_WIDTH_FROM = 0x2e80;     // 這個字碼以後當全形字算
const LABEL_END_PADDING = 16;
const INDENT_PER_DEPTH = 16;
const TODAY_VIEW_RATIO = 0.7;       // 捲到「今天」時，今天線放在時間軸可見寬度的這個比例（過去的看得多、未來的看得少）
const ROW_SCROLL_MARGIN = 60;       // 點「橫條在畫面外」的箭頭捲過去時，橫條開頭離名稱欄多遠
const TIP_OFFSET = 14;              // 提示框離游標多遠
const TIP_FLIP_MARGIN = 300;        // 游標離視窗右緣不到這個距離時，提示框改放游標左邊
// 拖曳編輯（只有給了 onBarChange／onBarCreate 的畫面才有）
const DRAG_MOVE = "move";            // 拖整條：開始與結束一起移
const DRAG_START = "start";          // 拖左端：改開始日
const DRAG_END = "end";              // 拖右端：改結束日
const DRAG_CREATE = "create";        // 在空白處拖一段：建立新的橫條
const CREATE_MIN_PIXELS = 4;        // 空白處要拖超過這麼多像素才算建立（單純點一下不算）
const MOUSE_BUTTON_MAIN = 0;
const TOUCH_POINTER = "touch";       // 觸控不在空白處拖曳建立（那個手勢要留給捲動畫面）

function estimateTextWidth(text) {
    let width = 0;
    for (const char of text) {
        width += char.codePointAt(0) >= FULL_WIDTH_FROM ? LABEL_FONT_PX : LABEL_FONT_PX * HALF_WIDTH_RATIO;
    }
    return width;
}

export class TimelineChart extends Component {
    static template = "construction_progress.TimelineChart";
    static props = {
        rows: Array,
        today: { type: [String, Boolean], optional: true },
        legend: { type: Array, optional: true },
        tracks: { type: Number, optional: true },
        defaultZoom: { type: String, optional: true },
        rangeStart: { type: [String, Boolean], optional: true },
        rangeEnd: { type: [String, Boolean], optional: true },
        labelTitle: { type: String, optional: true },
        emptyText: { type: String, optional: true },
        // 名稱欄的寬度（像素）；名稱下面那一行字比較長的畫面可以給寬一點。手機寬度一律用窄的
        labelWidth: { type: Number, optional: true },
        // 一開始把哪一天捲到畫面左邊（"YYYY-MM-DD"）；沒給就把今天放在畫面偏右。早就結束的工程用它先看到橫條
        focusDate: { type: [String, Boolean], optional: true },
        onRowClick: { type: Function, optional: true },
        onToggleRow: { type: Function, optional: true },
        // 拖曳編輯：onBarChange(列, 橫條, 新開始, 新結束)、onBarCreate(列, 開始, 結束)，日期是 "YYYY-MM-DD"；可以回 Promise
        onBarChange: { type: Function, optional: true },
        onBarCreate: { type: Function, optional: true },
        // 目前選取的那一列（id），畫面會標出來
        selectedId: { type: [String, Number, Boolean], optional: true },
    };
    static defaultProps = {
        today: false,
        legend: [],
        tracks: 1,
        defaultZoom: ZOOM_MONTH,
        rangeStart: false,
        rangeEnd: false,
        labelTitle: "",
        emptyText: "沒有可以顯示的時程",
        labelWidth: LABEL_WIDTH,
        focusDate: false,
        selectedId: false,
    };

    setup() {
        this.scrollerRef = useRef("scroller");
        this.zooms = ZOOM_KEYS.map((key) => ({ key, label: ZOOMS[key].label }));
        this.DRAG = { move: DRAG_MOVE, start: DRAG_START, end: DRAG_END };
        this.state = useState({
            zoom: ZOOM_KEYS.includes(this.props.defaultZoom) ? this.props.defaultZoom : ZOOM_MONTH,
            labelWidth: this.currentLabelWidth(),
            tip: null,
        });
        this.layout = null;
        onWillRender(() => {
            this.layout = this.computeLayout();
        });
        this.scrollFrame = null;
        // 拖曳中的狀態（不是畫面狀態：拖的時候直接改那一條的位置，放開才通知頁面，不然每移一格整張圖重畫一次）
        this.drag = null;
        useExternalListener(window, "pointermove", (ev) => this.onDragMove(ev));
        useExternalListener(window, "pointerup", () => this.onDragEnd());
        useExternalListener(window, "pointercancel", () => this.cancelDrag());
        onMounted(() => this.scrollToStart());
        // 畫面更新後重新標出哪些列的橫條整條在畫面外（那些列顯示可以點的箭頭）
        onPatched(() => this.markOffscreenRows());
        onWillUnmount(() => {
            if (this.scrollFrame) {
                cancelAnimationFrame(this.scrollFrame);
            }
        });
        // 換刻度後整張圖的寬度變了，重新把今天捲進畫面
        useEffect(
            () => {
                this.scrollToStart();
            },
            () => [this.state.zoom]
        );
        useExternalListener(window, "resize", () => {
            this.state.labelWidth = this.currentLabelWidth();
        });
    }

    currentLabelWidth() {
        return window.innerWidth < NARROW_VIEWPORT ? LABEL_WIDTH_NARROW : this.props.labelWidth;
    }

    // ── 版面 ────────────────────────────────────────────────────────────
    rowHeight(tracks) {
        return Math.max(tracks * TRACK_HEIGHT + ROW_PADDING, MIN_ROW_HEIGHT);
    }

    /** 某一條軌道的上緣：這一列的幾條軌道合起來在列裡上下置中 */
    trackTop(track, tracks) {
        return (this.rowHeight(tracks) - tracks * TRACK_HEIGHT) / 2 + (track || 0) * TRACK_HEIGHT;
    }

    tipAria(tip) {
        if (!tip) {
            return "";
        }
        const lines = (tip.lines || []).map(([name, value]) => `${name} ${value}`);
        return [tip.title, ...lines].filter(Boolean).join("，");
    }

    decorateBar(bar, range, pxPerDay, tracks) {
        const geometry = barGeometry(bar.start, bar.end, range, pxPerDay, MIN_BAR_WIDTH);
        if (!geometry) {
            return null;
        }
        const thickness = bar.thin ? THIN_BAR_THICKNESS : BAR_THICKNESS;
        const top = this.trackTop(bar.track, tracks) + (TRACK_HEIGHT - thickness) / 2;
        return {
            key: bar.key,
            left: geometry.left,
            right: geometry.left + geometry.width,
            thin: Boolean(bar.thin),
            raw: bar,
            startDay: dayOf(bar.start),
            endDay: dayOf(bar.end),
            editable: Boolean(bar.editable && this.props.onBarChange && !bar.thin),
            cls: `o_cy_tl_k_${bar.kind}${bar.ghost ? " o_cy_tl_ghost" : ""}${bar.thin ? " o_cy_tl_thin" : ""}`,
            style: `left:${geometry.left}px;width:${geometry.width}px;top:${top}px;height:${thickness}px;`,
            label: bar.label || "",
            labelStyle: `left:${geometry.left + geometry.width + LABEL_GAP}px;top:${this.trackTop(bar.track, tracks)}px;line-height:${TRACK_HEIGHT}px;`,
            tip: bar.tip || null,
            aria: this.tipAria(bar.tip),
        };
    }

    decorateMarker(marker, range, pxPerDay, tracks) {
        const day = dayOf(marker.date);
        if (day === null) {
            return null;
        }
        // 標記點畫在那一天的正中間
        const center = xOfDay(day, range, pxPerDay) + pxPerDay / 2;
        const top = this.trackTop(marker.track, tracks) + (TRACK_HEIGHT - MARKER_SIZE) / 2;
        return {
            key: marker.key,
            left: center - MARKER_SIZE / 2,
            right: center + MARKER_SIZE / 2,
            cls: `o_cy_tl_k_${marker.kind}`,
            style: `left:${center - MARKER_SIZE / 2}px;top:${top}px;width:${MARKER_SIZE}px;height:${MARKER_SIZE}px;`,
            tip: marker.tip || null,
            aria: this.tipAria(marker.tip),
        };
    }

    computeLayout() {
        const zoom = this.state.zoom;
        const pxPerDay = ZOOMS[zoom].pxPerDay;
        const range = computeRange(this.props.rows, this.props.today, this.props.rangeStart, this.props.rangeEnd);
        const daysWidth = (range.end - range.start + 1) * pxPerDay;
        const header = buildHeader(range, zoom);
        const todayDay = dayOf(this.props.today);
        const todayInRange = todayDay !== null && todayDay >= range.start && todayDay <= range.end;
        const rows = this.props.rows.map((row) => {
            const tracks = row.tracks || this.props.tracks;
            const bars = (row.bars || []).map((bar) => this.decorateBar(bar, range, pxPerDay, tracks)).filter(Boolean);
            const markers = (row.markers || []).map((marker) => this.decorateMarker(marker, range, pxPerDay, tracks)).filter(Boolean);
            const marks = [...bars, ...markers];
            return {
                id: row.id,
                raw: row,
                label: row.label || "",
                sublabel: row.sublabel || "",
                badge: row.badge || null,
                isGroup: Boolean(row.isGroup),
                hasChildren: Boolean(row.hasChildren),
                collapsed: Boolean(row.collapsed),
                clickable: Boolean(row.clickable && this.props.onRowClick),
                creatable: Boolean(row.creatable && this.props.onBarCreate),
                selected: this.props.selectedId !== false && row.id === this.props.selectedId,
                tracks,
                indent: (row.depth || 0) * INDENT_PER_DEPTH,
                height: row.isGroup ? GROUP_ROW_HEIGHT : this.rowHeight(tracks),
                bars,
                markers,
                // 這一列所有橫條與標記點的最左與最右（像素）：整列都在畫面外時顯示箭頭
                extentLeft: marks.length ? Math.min(...marks.map((mark) => mark.left)) : null,
                extentRight: marks.length ? Math.max(...marks.map((mark) => mark.right)) : null,
            };
        });
        // 最右邊的橫條旁如果有文字，時間軸右端多留放得下它的空白
        let labelOverflow = 0;
        for (const row of rows) {
            for (const bar of row.bars) {
                if (bar.label) {
                    const labelRight = bar.right + LABEL_GAP + estimateTextWidth(bar.label) + LABEL_END_PADDING;
                    labelOverflow = Math.max(labelOverflow, labelRight - daysWidth);
                }
            }
        }
        const timeWidth = daysWidth + labelOverflow;
        const focusDay = dayOf(this.props.focusDate);
        return {
            rows,
            header,
            timeWidth,
            range,
            pxPerDay,
            // 一開始要看的那一天（有給 focusDate 而且在範圍裡）
            focusX: focusDay !== null && focusDay >= range.start && focusDay <= range.end ? xOfDay(focusDay, range, pxPerDay) : null,
            totalWidth: this.state.labelWidth + timeWidth,
            // 今天線畫在今天那一格的左緣
            todayX: todayInRange ? xOfDay(todayDay, range, pxPerDay) : null,
        };
    }

    get labelStyle() {
        return `width:${this.state.labelWidth}px;min-width:${this.state.labelWidth}px;`;
    }

    get timeStyle() {
        return `width:${this.layout.timeWidth}px;min-width:${this.layout.timeWidth}px;`;
    }

    get gridStyle() {
        return `left:${this.state.labelWidth}px;width:${this.layout.timeWidth}px;`;
    }

    cellStyle(cell) {
        return `left:${cell.left}px;width:${cell.width}px;`;
    }

    // ── 操作 ────────────────────────────────────────────────────────────
    setZoom(zoom) {
        this.state.zoom = zoom;
    }

    /** 時間軸看得到的寬度（扣掉固定在左邊的名稱欄） */
    visibleTimeWidth(el) {
        return Math.max(0, el.clientWidth - this.state.labelWidth);
    }

    /** 一開始（與換刻度後）捲到哪：有指定要看的那一天就捲到那裡，否則把今天捲進畫面 */
    scrollToStart() {
        const el = this.scrollerRef.el;
        if (el && this.layout && this.layout.focusX !== null) {
            el.scrollLeft = Math.max(0, this.layout.focusX - ROW_SCROLL_MARGIN);
            this.markOffscreenRows();
        } else {
            this.scrollToToday();
        }
    }

    scrollToToday() {
        const el = this.scrollerRef.el;
        if (el && this.layout) {
            const offset = this.visibleTimeWidth(el) * TODAY_VIEW_RATIO;
            el.scrollLeft = this.layout.todayX === null ? 0 : Math.max(0, this.layout.todayX - offset);
            this.markOffscreenRows();
        }
    }

    onScroll() {
        if (this.scrollFrame) {
            return;
        }
        this.scrollFrame = requestAnimationFrame(() => {
            this.scrollFrame = null;
            this.markOffscreenRows();
        });
    }

    /**
     * 橫條整條在畫面左邊或右邊外面的列，標上 data-off（樣式據此顯示箭頭）。
     * 捲動時每一格都會跑，所以直接改 DOM 屬性、不經過重新繪製（工項多的時候有上千列）。
     */
    markOffscreenRows() {
        const el = this.scrollerRef.el;
        if (!el) {
            return;
        }
        const viewLeft = el.scrollLeft;
        const viewRight = viewLeft + this.visibleTimeWidth(el);
        for (const track of el.querySelectorAll(".o_cy_tl_track[data-min]")) {
            const min = Number(track.dataset.min);
            const max = Number(track.dataset.max);
            const off = max <= viewLeft ? "left" : min >= viewRight ? "right" : "";
            if (track.dataset.off !== off) {
                track.dataset.off = off;
            }
        }
    }

    /** 把某一列的橫條開頭捲進畫面 */
    scrollToRow(row) {
        const el = this.scrollerRef.el;
        if (el && row.extentLeft !== null) {
            el.scrollLeft = Math.max(0, row.extentLeft - ROW_SCROLL_MARGIN);
        }
    }

    onRowClick(row) {
        if (row.clickable) {
            this.props.onRowClick(row.raw);
        }
    }

    onToggle(row) {
        if (this.props.onToggleRow) {
            this.props.onToggleRow(row.raw);
        }
    }

    // ── 提示框：滑鼠停在橫條或標記上、或用鍵盤移到它時顯示；內容在列名稱下方或橫條旁也看得到 ─────
    placeTip(x, y, tip) {
        const flip = x > window.innerWidth - TIP_FLIP_MARGIN;
        this.state.tip = { title: tip.title || "", lines: tip.lines || [], x, y, flip };
    }

    showTip(ev, tip) {
        if (tip && !this.drag) {
            this.placeTip(ev.clientX, ev.clientY, tip);
        }
    }

    moveTip(ev) {
        if (this.state.tip) {
            this.state.tip.x = ev.clientX;
            this.state.tip.y = ev.clientY;
            this.state.tip.flip = ev.clientX > window.innerWidth - TIP_FLIP_MARGIN;
        }
    }

    focusTip(ev, tip) {
        if (tip && !this.drag) {
            const rect = ev.currentTarget.getBoundingClientRect();
            this.placeTip(rect.left, rect.bottom, tip);
        }
    }

    hideTip() {
        this.state.tip = null;
    }

    // ── 拖曳編輯 ────────────────────────────────────────────────────────
    /** 在橫條上按下：mode 是移整條、改開始、還是改結束（兩端各有一小段把手） */
    onBarPointerDown(ev, row, bar, mode) {
        if (!bar.editable || ev.button !== MOUSE_BUTTON_MAIN) {
            return;
        }
        const el = ev.currentTarget.closest(".o_cy_tl_bar");
        this.hideTip();
        this.drag = {
            mode, row, bar, el,
            originX: ev.clientX,
            left: bar.left,
            width: bar.right - bar.left,
            days: 0,
            pxPerDay: this.layout.pxPerDay,
            length: bar.endDay - bar.startDay + 1,
        };
        el.classList.add("o_cy_tl_dragging");
        ev.preventDefault();
        ev.stopPropagation();
    }

    /**
     * 在可以建立橫條的列按下：開始拉一段新的。
     * 按在空白處，或按在淡色的橫條上（那是由下層彙總出來的，不是這一列自己的，直接在它上面拉一段就是替這一列建立）。
     */
    onTrackPointerDown(ev, row) {
        const onBlank = ev.target === ev.currentTarget;
        const onGhost = ev.target.classList.contains("o_cy_tl_ghost") && !ev.target.classList.contains("o_cy_tl_thin");
        if (!row.creatable || ev.button !== MOUSE_BUTTON_MAIN || ev.pointerType === TOUCH_POINTER || !(onBlank || onGhost)) {
            return;
        }
        const track = ev.currentTarget;
        const pxPerDay = this.layout.pxPerDay;
        const startIndex = Math.floor((ev.clientX - track.getBoundingClientRect().left) / pxPerDay);
        const el = document.createElement("div");
        el.className = "o_cy_tl_bar o_cy_tl_k_planned o_cy_tl_ghost o_cy_tl_creating";
        const top = this.trackTop(0, row.tracks) + (TRACK_HEIGHT - BAR_THICKNESS) / 2;
        el.style.cssText = `left:${startIndex * pxPerDay}px;width:${pxPerDay}px;top:${top}px;height:${BAR_THICKNESS}px;`;
        track.appendChild(el);
        this.hideTip();
        this.drag = { mode: DRAG_CREATE, row, el, originX: ev.clientX, startIndex, endIndex: startIndex, pxPerDay, pixels: 0 };
        ev.preventDefault();
    }

    onDragMove(ev) {
        const drag = this.drag;
        if (!drag) {
            return;
        }
        const dx = ev.clientX - drag.originX;
        const days = Math.round(dx / drag.pxPerDay);
        if (drag.mode === DRAG_CREATE) {
            drag.pixels = Math.max(drag.pixels, Math.abs(dx));
            drag.endIndex = drag.startIndex + days;
            const first = Math.min(drag.startIndex, drag.endIndex);
            const last = Math.max(drag.startIndex, drag.endIndex);
            drag.el.style.left = `${first * drag.pxPerDay}px`;
            drag.el.style.width = `${(last - first + 1) * drag.pxPerDay}px`;
            return;
        }
        // 改開始不能超過結束、改結束不能早於開始（至少留一天）
        const limit = drag.length - 1;
        drag.days = drag.mode === DRAG_START ? Math.min(days, limit) : drag.mode === DRAG_END ? Math.max(days, -limit) : days;
        const shift = drag.days * drag.pxPerDay;
        if (drag.mode === DRAG_MOVE) {
            drag.el.style.left = `${drag.left + shift}px`;
        } else if (drag.mode === DRAG_START) {
            drag.el.style.left = `${drag.left + shift}px`;
            drag.el.style.width = `${drag.width - shift}px`;
        } else {
            drag.el.style.width = `${drag.width + shift}px`;
        }
    }

    async onDragEnd() {
        const drag = this.drag;
        if (!drag) {
            return;
        }
        this.drag = null;
        if (drag.mode === DRAG_CREATE) {
            const first = this.layout.range.start + Math.min(drag.startIndex, drag.endIndex);
            const last = this.layout.range.start + Math.max(drag.startIndex, drag.endIndex);
            try {
                if (drag.pixels >= CREATE_MIN_PIXELS) {
                    await this.props.onBarCreate(drag.row.raw, isoOf(first), isoOf(last));
                }
            } finally {
                drag.el.remove();
            }
            return;
        }
        drag.el.classList.remove("o_cy_tl_dragging");
        const restore = () => {
            // 把拖的時候直接改掉的位置還原：頁面存檔成功會重新畫到新位置，失敗就留在原位
            drag.el.style.left = `${drag.left}px`;
            drag.el.style.width = `${drag.width}px`;
        };
        if (!drag.days) {
            restore();
            return;
        }
        const start = drag.bar.startDay + (drag.mode === DRAG_END ? 0 : drag.days);
        const end = drag.bar.endDay + (drag.mode === DRAG_START ? 0 : drag.days);
        try {
            await this.props.onBarChange(drag.row.raw, drag.bar.raw, isoOf(start), isoOf(end));
        } finally {
            restore();
        }
    }

    cancelDrag() {
        const drag = this.drag;
        if (!drag) {
            return;
        }
        this.drag = null;
        if (drag.mode === DRAG_CREATE) {
            drag.el.remove();
        } else {
            drag.el.classList.remove("o_cy_tl_dragging");
            drag.el.style.left = `${drag.left}px`;
            drag.el.style.width = `${drag.width}px`;
        }
    }

    get tipStyle() {
        const tip = this.state.tip;
        const horizontal = tip.flip ? `right:${window.innerWidth - tip.x + TIP_OFFSET}px;` : `left:${tip.x + TIP_OFFSET}px;`;
        return `${horizontal}top:${tip.y + TIP_OFFSET}px;`;
    }
}
