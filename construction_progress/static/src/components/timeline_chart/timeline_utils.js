/** @odoo-module **/
// 時程橫條（甘特圖）的日期與版面換算。
// 日期一律是伺服器給的 "YYYY-MM-DD" 字串（已換成台灣日期），這裡用「距 1970-01-01 幾天」的整數計算，
// 不經過瀏覽器的時區，所以不會有差一天的問題。

const MS_PER_DAY = 86400000;
const DAYS_PER_WEEK = 7;
const MONDAY = 1;
const MONTHS_PER_QUARTER = 3;
// 整張圖的時間範圍前後各多留幾天，橫條才不會貼到邊
const RANGE_PADDING_DAYS = 14;
// 沒有任何日期時，以今天為中心畫這麼多天
const EMPTY_RANGE_HALF_DAYS = 90;
// 表頭格子比這個寬度窄就不寫字（頭尾不完整的那一格），不要讓字被裁掉一半
const MIN_CELL_LABEL_WIDTH = 36;

export const ZOOM_WEEK = "week";
export const ZOOM_MONTH = "month";
export const ZOOM_QUARTER = "quarter";
// 每一種縮放：一天畫幾個像素
export const ZOOMS = {
    [ZOOM_WEEK]: { label: "週", pxPerDay: 14 },
    [ZOOM_MONTH]: { label: "月", pxPerDay: 5 },
    [ZOOM_QUARTER]: { label: "季", pxPerDay: 1.8 },
};
export const ZOOM_KEYS = [ZOOM_WEEK, ZOOM_MONTH, ZOOM_QUARTER];

/** "2026-12-01" → 距 1970-01-01 的天數；格式不對回 null */
export function dayOf(iso) {
    if (!iso || typeof iso !== "string") {
        return null;
    }
    const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
    if (!match) {
        return null;
    }
    return Math.round(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])) / MS_PER_DAY);
}

/** 天數 → "2026-12-01" */
export function isoOf(day) {
    return new Date(day * MS_PER_DAY).toISOString().slice(0, 10);
}

function partsOf(day) {
    const date = new Date(day * MS_PER_DAY);
    return { year: date.getUTCFullYear(), month: date.getUTCMonth(), date: date.getUTCDate(), weekday: date.getUTCDay() };
}

function dayOfParts(year, month, date) {
    return Math.round(Date.UTC(year, month, date) / MS_PER_DAY);
}

function monthStart(day) {
    const { year, month } = partsOf(day);
    return dayOfParts(year, month, 1);
}

function nextMonthStart(day) {
    const { year, month } = partsOf(day);
    return dayOfParts(year, month + 1, 1);
}

function weekStart(day) {
    const { weekday } = partsOf(day);
    return day - ((weekday - MONDAY + DAYS_PER_WEEK) % DAYS_PER_WEEK);
}

/**
 * 整張圖的時間範圍：涵蓋所有橫條、標記與今天，前後留白，再對齊到月初／月底。
 * @returns {{start: number, end: number}} end 是最後一天（含）
 */
export function computeRange(rows, today, fixedStart, fixedEnd) {
    let min = dayOf(fixedStart);
    let max = dayOf(fixedEnd);
    if (min === null || max === null) {
        const days = [];
        for (const row of rows) {
            for (const bar of row.bars || []) {
                days.push(dayOf(bar.start), dayOf(bar.end));
            }
            for (const marker of row.markers || []) {
                days.push(dayOf(marker.date));
            }
        }
        const todayDay = dayOf(today);
        if (todayDay !== null) {
            days.push(todayDay);
        }
        const known = days.filter((day) => day !== null);
        if (!known.length) {
            const center = Math.round(Date.now() / MS_PER_DAY);
            known.push(center - EMPTY_RANGE_HALF_DAYS, center + EMPTY_RANGE_HALF_DAYS);
        }
        min = min === null ? Math.min(...known) - RANGE_PADDING_DAYS : min;
        max = max === null ? Math.max(...known) + RANGE_PADDING_DAYS : max;
    }
    return { start: monthStart(min), end: nextMonthStart(max) - 1 };
}

/** 某一天在時間軸上的 x（像素，從範圍第一天的左緣起算） */
export function xOfDay(day, range, pxPerDay) {
    return (day - range.start) * pxPerDay;
}

/** 橫條的位置：start、end 都含當天，所以寬度要多算一天 */
export function barGeometry(startIso, endIso, range, pxPerDay, minWidth) {
    const start = dayOf(startIso);
    const end = dayOf(endIso);
    if (start === null || end === null || end < start) {
        return null;
    }
    const left = xOfDay(start, range, pxPerDay);
    return { left, width: Math.max((end - start + 1) * pxPerDay, minWidth) };
}

function cell(label, from, to, range, pxPerDay) {
    const start = Math.max(from, range.start);
    const end = Math.min(to, range.end + 1);
    const width = (end - start) * pxPerDay;
    return { key: `${from}`, label: width >= MIN_CELL_LABEL_WIDTH ? label : "", left: xOfDay(start, range, pxPerDay), width };
}

/**
 * 表頭兩層的格子。
 * 週：上層「2026年11月」、下層每週一的日期；月：上層年、下層月；季：上層年、下層 Q1～Q4。
 */
export function buildHeader(range, zoom) {
    const pxPerDay = ZOOMS[zoom].pxPerDay;
    const top = [];
    const bottom = [];
    const last = range.end + 1;
    if (zoom === ZOOM_WEEK) {
        for (let day = monthStart(range.start); day < last; day = nextMonthStart(day)) {
            const { year, month } = partsOf(day);
            top.push(cell(`${year}年${month + 1}月`, day, nextMonthStart(day), range, pxPerDay));
        }
        for (let day = weekStart(range.start); day < last; day += DAYS_PER_WEEK) {
            const { month, date } = partsOf(Math.max(day, range.start));
            bottom.push(cell(`${month + 1}/${date}`, day, day + DAYS_PER_WEEK, range, pxPerDay));
        }
        return { top, bottom };
    }
    const firstYear = partsOf(range.start).year;
    const lastYear = partsOf(range.end).year;
    for (let year = firstYear; year <= lastYear; year++) {
        top.push(cell(`${year}`, dayOfParts(year, 0, 1), dayOfParts(year + 1, 0, 1), range, pxPerDay));
    }
    if (zoom === ZOOM_MONTH) {
        for (let day = monthStart(range.start); day < last; day = nextMonthStart(day)) {
            bottom.push(cell(`${partsOf(day).month + 1}月`, day, nextMonthStart(day), range, pxPerDay));
        }
        return { top, bottom };
    }
    for (let year = firstYear; year <= lastYear; year++) {
        for (let quarter = 0; quarter < 12 / MONTHS_PER_QUARTER; quarter++) {
            const from = dayOfParts(year, quarter * MONTHS_PER_QUARTER, 1);
            const to = dayOfParts(year, (quarter + 1) * MONTHS_PER_QUARTER, 1);
            if (to > range.start && from < last) {
                bottom.push(cell(`Q${quarter + 1}`, from, to, range, pxPerDay));
            }
        }
    }
    return { top, bottom };
}

/** "2026-12-01" → "2026/12/01"（畫面上的日期寫法）；沒有就回空字串 */
export function formatDate(iso) {
    return iso ? String(iso).slice(0, 10).replaceAll("-", "/") : "";
}

/** 起訖含頭含尾共幾天；任一個沒有就回 null */
export function daysBetween(startIso, endIso) {
    const start = dayOf(startIso);
    const end = dayOf(endIso);
    return start === null || end === null ? null : end - start + 1;
}
