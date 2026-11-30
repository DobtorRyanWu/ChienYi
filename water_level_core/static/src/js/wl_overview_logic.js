/** @odoo-module **/
/**
 * 水位總覽的共用判斷——純函式，不碰 DOM、不發請求。
 *
 * 前台（water_level_frontend.js：工程頁與社區頁）與後台（overview/wl_overview.js）都 import 這一支，
 * 所以「哪些站算警戒中」「地圖標記在每種顯示下長什麼樣」「回看時某一格算哪一級」只有這一份。
 *
 * levelStateFor／alertMarginFor 與 Python 的 _level_state_for／_alert_margin_for（models/water_level_device.py）
 * 是同一條規則的兩份實作：兩邊跑同一份案例表 tests/data/level_state_cases.json
 * （Python：tests/test_overview.py；JS：node tests/js/check_overview_logic.mjs），改規則要兩邊一起改。
 */

// ==================== 標籤 ====================

// 狀態標籤。低水位（社區蓄水池缺水）與高水位（工程河川漲水）共用同一個 state。
export const STATE_LABEL = {
    normal: "正常",
    lv3: "三級警戒", lv2: "二級警戒", lv1: "一級警戒",
    low3: "低水位注意", low2: "低水位警戒", low1: "嚴重缺水",
    offline: "斷線",
    // 回看時那個時段沒有任何讀值
    nodata: "無資料",
    // 社區水池（status）
    ok: "正常", low: "儲水偏低", high: "接近滿水", none: "尚未裝表",
};
export const CHIP_LABEL = {
    normal: "正常",
    lv3: "三級", lv2: "二級", lv1: "一級",
    low3: "低3", low2: "低2", low1: "低1",
    offline: "斷線", nodata: "無資料",
    ok: "正常", low: "偏低", high: "偏高", none: "未裝表",
};
// 未知狀態的顯示。**不要 fallback 成「正常」**——後端加了新狀態而前端沒跟上時，
// 缺水會被標成正常，這種「錯得像對的」比直接壞掉更危險。
export const UNKNOWN_LABEL = "未知狀態";

// 「距下一級警戒」用的線名
export const LINE_LABEL = {
    lv3: "三級", lv2: "二級", lv1: "一級",
    low3: "低水位注意", low2: "低水位警戒", low1: "嚴重缺水",
};

// 設備溫度（像汽車水溫計）：後端只給狀態區段與橫條位置，不給度數
export const THERMAL_LABEL = { normal: "正常", warm: "偏高", hot: "過熱", unknown: "未回報" };
// 抽水機組
export const PUMP_LABEL = { running: "運轉中", standby: "待機", fault: "故障", unknown: "未回報" };
export const CONTROL_MODE_LABEL = { drain: "高水位啟動排水", fill: "低水位啟動補水" };

// ==================== 警戒等級（與 Python 同一規則）====================

// 由輕到重
const HIGH_LINES = ["lv3", "lv2", "lv1"];
const LOW_LINES = ["low3", "low2", "low1"];

function lineValue(levels, key) {
    const v = levels ? levels[key] : null;
    return v ? v : null;   // 0／null／undefined 都是「沒訂這一級」
}

/** 一個水位值算哪一級：由重到輕比對，壓線算越過。direction：high／low／both。 */
export function levelStateFor(value, levels, direction) {
    if (value === null || value === undefined) {
        return "nodata";
    }
    if (direction === "high" || direction === "both") {
        for (const key of [...HIGH_LINES].reverse()) {
            const line = lineValue(levels, key);
            if (line !== null && value >= line) {
                return key;
            }
        }
    }
    if (direction === "low" || direction === "both") {
        for (const key of [...LOW_LINES].reverse()) {
            const line = lineValue(levels, key);
            if (line !== null && value <= line) {
                return key;
            }
        }
    }
    return "normal";
}

/** 離下一條還沒越過的警戒線多遠：{line, value}；沒設警戒或全部越過回 null。 */
export function alertMarginFor(value, levels, direction) {
    if (value === null || value === undefined) {
        return null;
    }
    const candidates = [];
    if (direction === "high" || direction === "both") {
        for (const key of HIGH_LINES) {
            const line = lineValue(levels, key);
            if (line !== null && line > value) {
                candidates.push({ line: key, value: line - value });
            }
        }
    }
    if (direction === "low" || direction === "both") {
        for (const key of LOW_LINES) {
            const line = lineValue(levels, key);
            if (line !== null && line < value) {
                candidates.push({ line: key, value: value - line });
            }
        }
    }
    if (!candidates.length) {
        return null;
    }
    candidates.sort((a, b) => a.value - b.value);
    return candidates[0];
}

/** 社區水池：與 controller 的 _community_tank_payload 同一規則（低於低警戒＝偏低、高於高警戒＝接近滿水）。 */
export function tankStatusFor(fillRate, lowPct, highPct) {
    if (fillRate === null || fillRate === undefined) {
        return "nodata";
    }
    if (lowPct && fillRate < lowPct) {
        return "low";
    }
    if (highPct && fillRate > highPct) {
        return "high";
    }
    return "ok";
}

export function itemStatus(item) {
    // 工程站用 state（normal/lv1…/offline）；社區池用 status（ok/low/high/offline/none）
    return item.state || item.status || "normal";
}

export function isAlertStatus(status) {
    return /^(lv|low)[123]$/.test(status) || status === "low" || status === "high";
}

export function fmtMargin(margin) {
    if (!margin) {
        return "";
    }
    return "距" + (LINE_LABEL[margin.line] || margin.line) + " " + Number(margin.value).toFixed(2) + " m";
}

// ==================== 篩選（狀況列的每一格）====================

export const FILTERS = [
    { key: "all", label: "全部" },
    { key: "alert", label: "警戒中" },
    { key: "offline", label: "斷線" },
    { key: "warm", label: "溫度偏高" },
    { key: "pump", label: "抽水機" },
];
// 回看時溫度與抽水機沒有歷史，這兩個篩選停用
export const LIVE_ONLY_FILTERS = ["warm", "pump"];

function thermalIsWarm(item) {
    return !!(item.thermal && (item.thermal.state === "warm" || item.thermal.state === "hot"));
}

function pumpIsActive(item) {
    const p = item.pumps;
    return !!(p && ((p.running || 0) > 0 || (p.fault || 0) > 0));
}

export function matchesFilter(item, key) {
    const status = itemStatus(item);
    switch (key) {
        case "alert":
            return isAlertStatus(status);
        case "offline":
            return status === "offline";
        case "warm":
            return thermalIsWarm(item);
        case "pump":
            return pumpIsActive(item);
        default:
            return true;
    }
}

/** 狀況列要的計數。hasThermal／hasPumps 為否時，那一格與地圖那種顯示都不出現（沒設定的站畫面與以前一樣）。 */
export function summarize(items) {
    const out = {
        total: items.length, alert: 0, offline: 0, warm: 0,
        pumpTotal: 0, pumpRunning: 0, pumpFault: 0,
        hasThermal: false, hasPumps: false,
    };
    for (const item of items) {
        const status = itemStatus(item);
        if (isAlertStatus(status)) {
            out.alert += 1;
        }
        if (status === "offline") {
            out.offline += 1;
        }
        if (item.thermal) {
            out.hasThermal = true;
            if (thermalIsWarm(item)) {
                out.warm += 1;
            }
        }
        if (item.pumps) {
            out.hasPumps = true;
            out.pumpTotal += item.pumps.total || 0;
            out.pumpRunning += item.pumps.running || 0;
            out.pumpFault += item.pumps.fault || 0;
        }
    }
    return out;
}

// ==================== 地圖：顯示什麼 ====================

export const MAP_MODES = {
    project: [
        { key: "state", label: "狀態" },
        { key: "value", label: "水位" },
        { key: "thermal", label: "溫度" },
        { key: "pump", label: "抽水機" },
    ],
    community: [
        { key: "fill", label: "儲水率" },
        { key: "thermal", label: "溫度" },
        { key: "pump", label: "抽水機" },
    ],
};
// 只有「現在」才有的資料（沒存歷史）：回看時這幾種顯示停用
export const LIVE_ONLY_MODES = ["thermal", "pump"];

// 社區水池的狀態對到哪個色票（核心的 --wb-wl-*）
const TANK_TONE = { ok: "normal", low: "low1", high: "lv3", offline: "offline", none: "offline", nodata: "nodata" };

export function statusTone(status) {
    return TANK_TONE[status] || status;
}

/**
 * 一個標記在某種顯示下的樣子：{tone, text, wide}。
 * tone 對 CSS 的 .wl-marker.is-<tone>；wide＝要放數字或文字，標記改成膠囊形。
 */
export function markerView(item, mode, selected) {
    const status = itemStatus(item);
    let view;
    switch (mode) {
        case "value":
            view = {
                tone: statusTone(status),
                text: item.value === null || item.value === undefined ? "—" : Number(item.value).toFixed(2),
                wide: true,
            };
            break;
        case "fill":
            view = {
                tone: statusTone(status),
                text: item.fill_rate === null || item.fill_rate === undefined ? "—" : Math.round(item.fill_rate) + "%",
                wide: true,
            };
            break;
        case "thermal": {
            const t = item.thermal;
            const key = !t ? "none" : (THERMAL_LABEL[t.state] ? t.state : "unknown");
            view = {
                tone: "thermal-" + key,
                text: key === "none" ? "—" : (key === "unknown" ? "—" : THERMAL_LABEL[key]),
                wide: key !== "none" && key !== "unknown",
            };
            break;
        }
        case "pump": {
            const p = item.pumps;
            if (!p) {
                view = { tone: "pump-none", text: "—", wide: false };
            } else if (p.running === null || p.running === undefined) {
                view = { tone: "pump-unknown", text: "—", wide: false };
            } else if (p.fault) {
                view = { tone: "pump-fault", text: "故障 " + p.fault, wide: true };
            } else {
                view = { tone: p.running ? "pump-running" : "pump-standby", text: p.running + "/" + p.total, wide: true };
            }
            break;
        }
        default:
            // 狀態：有設短標籤就用它（例如 A1），沒設就沿用上下游序——留空的站行為不變
            view = { tone: statusTone(status), text: String(item.map_label || item.seq || ""), wide: false };
    }
    view.selected = !!selected;
    return view;
}

/** 圖例：目前這種顯示的每個顏色代表什麼。 */
export function legendFor(mode, communityMode) {
    switch (mode) {
        case "thermal":
            return [
                { tone: "thermal-normal", label: "正常" },
                { tone: "thermal-warm", label: "偏高" },
                { tone: "thermal-hot", label: "過熱" },
                { tone: "thermal-unknown", label: "未回報" },
            ];
        case "pump":
            return [
                { tone: "pump-running", label: "運轉中（運轉／總台數）" },
                { tone: "pump-standby", label: "待機" },
                { tone: "pump-fault", label: "故障" },
                { tone: "pump-unknown", label: "未回報" },
            ];
        default:
            if (communityMode) {
                return [
                    { tone: "normal", label: "正常" },
                    { tone: "low1", label: "儲水偏低" },
                    { tone: "lv3", label: "接近滿水" },
                    { tone: "offline", label: "斷線／未裝表" },
                ];
            }
            return [
                { tone: "normal", label: "正常" },
                { tone: "lv3", label: "三級" },
                { tone: "lv2", label: "二級" },
                { tone: "lv1", label: "一級" },
                { tone: "offline", label: "斷線" },
            ];
    }
}

// ==================== 回看 ====================

/**
 * 把「現在」的站台清單換成回看那一格的值。
 * timeline＝{epochs, ticks, series:[{id, values}]}；index＝第幾格。
 * 工程站的 series 是水位（公尺），用同一組門檻重新判等級；社區池的 series 是儲水率（%）。
 * 溫度與抽水機沒有歷史，回看時清掉（不拿「現在」的值冒充那個時刻）。
 */
export function replayItems(items, timeline, index, communityMode) {
    const byId = new Map();
    for (const s of timeline.series || []) {
        byId.set(s.id, s.values || []);
    }
    return items.map((item) => {
        const values = byId.get(item.id);
        const out = Object.assign({}, item, { thermal: null, pumps: null, replay: true });
        if (!values) {
            // 社區沒裝表的池：沒有時序，照舊顯示
            return out;
        }
        const raw = values[index];
        const value = raw === undefined ? null : raw;
        if (communityMode) {
            out.fill_rate = value;
            out.volume = value === null || !item.capacity ? null : (item.capacity * value) / 100;
            out.status = tankStatusFor(value, item.low_pct, item.high_pct);
        } else {
            out.value = value;
            out.state = levelStateFor(value, item.levels, item.direction || "high");
            out.margin = alertMarginFor(value, item.levels, item.direction || "high");
        }
        return out;
    });
}

/** 時序資料點（epochs，遞增）裡第一個不早於 target 的位置；都比 target 早就回最後一個。 */
export function indexAtOrAfter(epochs, target) {
    if (!epochs || !epochs.length) {
        return -1;
    }
    let lo = 0;
    let hi = epochs.length - 1;
    if (target > epochs[hi]) {
        return hi;
    }
    while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (epochs[mid] < target) {
            lo = mid + 1;
        } else {
            hi = mid;
        }
    }
    return lo;
}
