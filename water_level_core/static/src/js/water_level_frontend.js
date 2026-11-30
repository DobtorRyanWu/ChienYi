/** @odoo-module **/
/**
 * 水位監測前台（v12：總覽重做，core 3.4.0）—— vanilla JS，不用 OWL、不用 jQuery。
 *
 * 工程頁（/construction/<工程>/water-level）與社區頁（/community/<社區>/water）共用這一支，
 * 靠 #wlApp 的 data-mode（project／community）與 data-endpoint 切換。版面由上到下：
 *   狀況列（兼篩選）→ 總覽表（一站／一池一列）→ 左明細、右地圖（顯示切換、圖例、回看）→ 逐筆資料
 * 每支 render 都先確認自己的 DOM 在不在，找不到就跳過（兩頁的區塊不完全一樣）。
 *
 * 幾件事寫在前面：
 * - 「算哪一級」「哪些站算警戒中」「標記長什麼樣」都在 wl_overview_logic.js（後台總覽也用同一支），這裡只管畫。
 * - Chart.js 不進 assets_frontend：它 570KB，掛進 bundle 等於每一頁 portal 都揹著它。
 *   這裡只在本頁動態載入 Odoo 內建的 /web/static/lib/Chart/Chart.js（v4.4.1）。
 * - x 軸用 category（後端已把 label 格式化好），不用 time 軸——Chart.js v4 的 time 軸
 *   要另外載 date adapter，為了一條折線背一個外部相依不划算。回看那條直線靠後端多給的 epochs 對位置。
 * - Leaflet 已由 web_leaflet_lib 掛進 frontend bundle，這裡直接用 window.L。
 * - 30 秒輪詢。水位資料 30 秒跟即時沒有實質差別，維護成本差一個數量級。回看中、自訂區間中都暫停輪詢。
 */
import {
    CHIP_LABEL, CONTROL_MODE_LABEL, FILTERS, LIVE_ONLY_FILTERS, LIVE_ONLY_MODES, MAP_MODES, PUMP_LABEL,
    STATE_LABEL, THERMAL_LABEL, UNKNOWN_LABEL,
    fmtMargin, indexAtOrAfter, isAlertStatus, itemStatus, legendFor, markerView, matchesFilter,
    replayItems, statusTone, summarize,
} from "@water_level_core/js/wl_overview_logic";

(function () {
    'use strict';

    var POLL_INTERVAL_MS = 30000;
    var CHART_LIB_URL = '/web/static/lib/Chart/Chart.js';
    var HOURS_PER_DAY = 24;
    var RANGE_WEEK_HOURS = 24 * 7;
    var RANGE_MONTH_HOURS = 24 * 30;
    // 匯出圖上方的抬頭：站名一行 + 區間一行；示範站再多一行紅色警語
    var PNG_HEADER_PX = 44;
    var PNG_HEADER_PX_DEMO = 62;
    var GAUGE_HEADROOM = 1.15;      // 水尺頂端留的餘裕（相對最高警戒線）
    var GAUGE_MIN_TOP = 1.0;        // 沒有任何警戒值時的最小量程（公尺）
    var MINOR_TICK_M = 0.1;         // 10 公分一格
    var MAJOR_TICK_M = 1.0;         // 1 公尺一個數字
    var MAX_TICKS = 120;            // 量程太大時不要畫到瀏覽器跪下
    var TICK_LABEL_CLEAR_PX = 9;    // 警戒線距水尺數字小於此值（像素）就不畫該數字，免得虛線穿過數字
    var TILE_PRIMARY = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
    var TILE_FALLBACK = 'https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png';
    var TILE_FAIL_THRESHOLD = 3;
    var TILE_MAX_ZOOM = 19;
    var MAP_PIN_ZOOM = 15;
    // 地圖標記：圓點（顯示標籤）與膠囊（顯示數字或文字）兩種尺寸
    var MARKER_DOT_PX = 26;
    var MARKER_PILL_W = 56;
    var MARKER_PILL_H = 22;
    // 回看的時段資料多久沒更新就重抓（使用者開始拖的時候才檢查，不跟著輪詢打）
    var TIMELINE_STALE_MS = 5 * 60 * 1000;
    var BUCKET_LABEL = { hour: '該小時最高', day: '該日最高' };

    var CONTROL_LINE_DASH = [2, 3];   // 啟停水位線的虛線樣式（警戒線是 [5, 4]，要分得出來）
    var CONTROL_LINE_LABEL_FONT = '700 10px sans-serif';   // 歷程圖上「啟動」「停止」兩個小字
    var CONTROL_AXIS_PAD_RATIO = 0.08; // 歷程圖 y 軸在啟停水位外側多留的比例（線才不會貼在圖框上）
    var REPLAY_LINE_DASH = [4, 3];     // 歷程圖上「回看到這裡」的直線

    var app = null;
    var state = {
        // 'project' = 工程河川頁（水尺 + 站台）；'community' = 社區蓄水池頁（儲水率）
        mode: 'project',
        endpoint: null,
        timelineEndpoint: null,
        projectId: null,
        hours: 24,
        selectedId: null,
        devices: [],          // 「現在」的站台／水池清單（後端給的原樣，回看時不改它）
        chart: null,
        // 歷程圖上的橫線（警戒線、啟停水位）。放在 state 而不是 renderChart 的區域變數：
        // 畫線的 plugin 只在建圖那一次註冊，用區域變數的話切換站台後線會停在第一次選的那一站。
        annotations: [],
        map: null,
        markers: {},
        timer: null,
        // 自訂區間：{dateFrom, hourFrom, dateTo, hourTo}。一旦設定就停掉輪詢——
        // 歷史區間不會有新資料，繼續輪詢只會在使用者手指底下重繪表格。
        custom: null,
        lastSeries: null,
        pending: false,
        refetch: false,       // 請求進行中又點了別站：回來後再抓一次，不要把那一下吃掉
        filter: 'all',        // 狀況列選的篩選
        mapMode: 'state',     // 地圖標記顯示什麼
        timeline: null,       // 回看用的時段資料 {ticks, epochs, bucket, series, loadedAt}
        replayIndex: null,    // 回看到第幾格；null＝現在
        popupId: null,        // 地圖上開著小卡的那一站
    };

    function $(id) { return document.getElementById(id); }

    function cssVar(name) {
        return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    }

    function rpc(url, params) {
        return fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ jsonrpc: '2.0', method: 'call', params: params || {} }),
        }).then(function (r) { return r.json(); })
          .then(function (data) { return (data && data.result) || {}; });
    }

    function loadChartLib() {
        if (window.Chart) { return Promise.resolve(); }
        return new Promise(function (resolve, reject) {
            var s = document.createElement('script');
            s.src = CHART_LIB_URL;
            s.onload = resolve;
            s.onerror = function () { reject(new Error('Chart.js 載入失敗')); };
            document.head.appendChild(s);
        });
    }

    function isCommunity() { return state.mode === 'community'; }
    function inReplay() { return state.replayIndex !== null; }

    /** 畫面上要顯示的清單：平常就是「現在」，回看時換成那一格的值。 */
    function viewItems() {
        if (inReplay() && state.timeline) {
            return replayItems(state.devices, state.timeline, state.replayIndex, isCommunity());
        }
        return state.devices;
    }

    function selectedOf(items) {
        return items.filter(function (d) { return d.id === state.selectedId; })[0] || null;
    }

    function stateLabel(status) {
        return STATE_LABEL[status] || (UNKNOWN_LABEL + '（' + status + '）');
    }

    function fmtNum(v, digits) {
        return (v === null || v === undefined) ? '—' : Number(v).toFixed(digits);
    }

    function el(tag, cls, text) {
        var node = document.createElement(tag);
        if (cls) { node.className = cls; }
        if (text !== undefined && text !== null) { node.textContent = text; }
        return node;
    }

    // ==================== 水尺 ====================

    function gaugeTop(device) {
        var levels = device.levels || {};
        var control = device.control || {};
        var candidates = [levels.lv1, levels.lv2, levels.lv3, device.value,
                          control.start, control.stop];
        var top = 0;
        candidates.forEach(function (v) { if (v && v > top) { top = v; } });
        return Math.max(top * GAUGE_HEADROOM, GAUGE_MIN_TOP);
    }

    function renderGauge(device) {
        var ticksEl = $('wlGaugeTicks');
        var linesEl = $('wlHeroLines');
        var waterEl = $('wlGaugeWater');
        var surfaceEl = $('wlGaugeSurface');
        if (!ticksEl || !linesEl || !waterEl) { return; }

        var top = gaugeTop(device);
        var pct = function (v) { return Math.max(0, Math.min(100, (v / top) * 100)); };

        // 三條警戒線的位置（像素，距底部）：水尺數字離任何一條太近就不畫，避免虛線穿過數字
        var levels = device.levels || {};
        var gaugeH = linesEl.offsetHeight || ticksEl.offsetHeight;
        var lineLabel = { lv3: '三級', lv2: '二級', lv1: '一級' };
        // 水尺上的橫線：三條警戒線，加上抽水機的啟動、停止水位（有設定才有）
        var lines = [];
        ['lv3', 'lv2', 'lv1'].forEach(function (key) {
            if (levels[key]) {
                lines.push({ key: key, value: levels[key],
                             text: lineLabel[key] + ' ' + levels[key].toFixed(2) });
            }
        });
        var control = device.control || {};
        if (control.start && control.stop) {
            lines.push({ key: 'pump-start', value: control.start,
                         text: '啟動 ' + control.start.toFixed(2) });
            lines.push({ key: 'pump-stop', value: control.stop,
                         text: '停止 ' + control.stop.toFixed(2) });
        }
        var nearLine = function (v) {
            return lines.some(function (line) {
                return Math.abs(pct(v) - pct(line.value)) / 100 * gaugeH < TICK_LABEL_CLEAR_PX;
            });
        };

        // 刻度
        var html = '';
        var stepCount = Math.round(top / MINOR_TICK_M);
        var step = stepCount > MAX_TICKS ? MAJOR_TICK_M : MINOR_TICK_M;
        for (var v = 0; v <= top + 1e-9; v += step) {
            var isMajor = Math.abs(v / MAJOR_TICK_M - Math.round(v / MAJOR_TICK_M)) < 1e-6;
            var width = isMajor ? 18 : 10;
            html += '<div class="wl-gauge-tick' + (isMajor ? ' is-major' : '') +
                    '" style="bottom:' + pct(v) + '%;width:' + width + 'px"></div>';
            if (isMajor && v > 0 && !nearLine(v)) {
                html += '<div class="wl-gauge-tick-label" style="bottom:' + pct(v) + '%">' +
                        v.toFixed(0) + '</div>';
            }
        }
        ticksEl.innerHTML = html;

        // 三條警戒線：橫穿水尺再延伸到右邊，右端標等級與數值。
        // 先畫完所有線再畫標籤，標籤的底色才蓋得住線；標籤底邊貼在自己的線上，
        // 線距太近時往上疊開（以像素算），不互相壓住。
        var lineHtml = '';
        var labelHtml = '';
        lines.slice().sort(function (x, y) { return x.value - y.value; }).forEach(function (line) {
            lineHtml += '<div class="wl-hero-line is-' + line.key + '" style="bottom:' + pct(line.value) + '%"></div>';
            labelHtml += '<div class="wl-hero-line-label is-' + line.key + '" data-bottom="' + pct(line.value) +
                         '">' + line.text + '</div>';
        });
        linesEl.innerHTML = lineHtml + labelHtml;
        var stackTop = 0;
        Array.prototype.forEach.call(linesEl.querySelectorAll('.wl-hero-line-label'), function (el) {
            var bottomPx = Math.max(parseFloat(el.getAttribute('data-bottom')) / 100 * gaugeH, stackTop);
            el.style.bottom = bottomPx + 'px';
            stackTop = bottomPx + el.offsetHeight;
        });

        // 水面（斷線時不要畫出一個看起來很正常的水位）
        var hasValue = device.value !== null && device.value !== undefined;
        waterEl.style.height = hasValue ? pct(device.value) + '%' : '0%';
        if (surfaceEl) {
            surfaceEl.classList.toggle('is-shown', hasValue);
            surfaceEl.style.bottom = hasValue ? pct(device.value) + '%' : '0%';
        }
    }

    // ==================== 選中站：大字與水尺 ====================

    function replayStamp() {
        if (!inReplay() || !state.timeline) { return ''; }
        return '回看 ' + state.timeline.ticks[state.replayIndex] +
               '（' + (BUCKET_LABEL[state.timeline.bucket] || '') + '）';
    }

    function renderHero(device) {
        if (!$('wlStationName') || !device) { return; }   // 社區頁沒有水尺區塊
        $('wlStationName').textContent = device.name;
        $('wlValue').textContent = fmtNum(device.value, 2);
        var statusEl = $('wlStatus');
        statusEl.textContent = stateLabel(device.state);
        statusEl.className = 'wl-status is-' + device.state;
        $('wlSeen').textContent = device.replay ? replayStamp() : device.last_seen;

        // 警戒值已經標在水尺的線上了，這裡只在「一條都沒設」時出面提醒，不重複佔版面
        var levels = device.levels || {};
        var hasLevel = levels.lv1 || levels.lv2 || levels.lv3;
        $('wlLevels').textContent = hasLevel ? fmtMargin(device.margin) : '本站尚未設定警戒水位';
        renderGauge(device);
    }

    /** 社區頁明細欄的標題（選中的是哪個池）。 */
    function renderDetailTitle(item) {
        var title = $('wlDetailTitle');
        if (!title || !item) { return; }
        title.textContent = item.name;
    }

    // ==================== 設備溫度與水位控制 ====================
    // 兩塊都是「後端有給才畫」：沒回報過溫度、沒設啟停水位的站，容器維持 hidden，畫面與以前一樣。

    function renderThermal(item) {
        var wrap = $('wlThermal');
        if (!wrap) { return; }
        var thermal = item && item.thermal;
        if (!thermal) {
            wrap.hidden = true;
            wrap.innerHTML = '';
            return;
        }
        var known = Object.prototype.hasOwnProperty.call(THERMAL_LABEL, thermal.state);
        var stateKey = known ? thermal.state : 'unknown';
        var hasNeedle = stateKey !== 'unknown' && thermal.pos !== null && thermal.pos !== undefined;
        var pos = Math.max(0, Math.min(100, Number(thermal.pos) || 0));
        wrap.hidden = false;
        // 只換狀態 class：模板自己加的版位 class（社區頁的 wl-thermal-row）要留著
        Object.keys(THERMAL_LABEL).forEach(function (key) { wrap.classList.remove('is-' + key); });
        wrap.classList.add('is-' + stateKey);
        wrap.innerHTML =
            '<span class="wl-thermal-title">設備溫度</span>' +
            '<span class="wl-thermal-gauge" role="img" aria-label="設備溫度：' + THERMAL_LABEL[stateKey] + '">' +
            '<span class="wl-thermal-end">C</span>' +
            '<span class="wl-thermal-bar">' +
            (hasNeedle ? '<span class="wl-thermal-needle" style="left:' + pos + '%"></span>' : '') +
            '</span>' +
            '<span class="wl-thermal-end">H</span>' +
            '</span>' +
            '<span class="wl-thermal-label">' + THERMAL_LABEL[stateKey] + '</span>';
    }

    function renderControl(item) {
        var card = $('wlControl');
        var body = $('wlControlBody');
        if (!card || !body) { return; }
        var control = item && item.control;
        if (!control) {
            card.hidden = true;
            body.innerHTML = '';
            return;
        }
        card.hidden = false;
        var html = '';
        if (control.start && control.stop) {
            html += '<div class="wl-control-levels">' +
                    '<span class="wl-control-level is-pump-start"><span class="wl-control-level-name">啟動水位</span>' +
                    '<b>' + control.start.toFixed(2) + '</b><small> m</small></span>' +
                    '<span class="wl-control-level is-pump-stop"><span class="wl-control-level-name">停止水位</span>' +
                    '<b>' + control.stop.toFixed(2) + '</b><small> m</small></span>' +
                    (CONTROL_MODE_LABEL[control.mode]
                        ? '<span class="wl-control-mode">' + CONTROL_MODE_LABEL[control.mode] + '</span>' : '') +
                    '</div>';
        }
        var pumps = control.pumps || [];
        if (item.replay) {
            // 抽水機狀態沒有保存歷史：回看時不拿「現在」的狀態冒充那個時刻
            html += '<div class="wl-control-none">回看時不顯示抽水機狀態（只有現在的狀態，沒有保存歷史）</div>';
            pumps = [];
        } else if (pumps.length) {
            html += '<div class="wl-pumps">';
            pumps.forEach(function (pump) {
                var known = Object.prototype.hasOwnProperty.call(PUMP_LABEL, pump.state);
                var stateKey = known ? pump.state : 'unknown';
                html += '<span class="wl-pump is-' + stateKey + '">' +
                        '<span class="wl-pump-dot"></span>' +
                        '<span class="wl-pump-name"></span>' +
                        '<span class="wl-pump-state">' + PUMP_LABEL[stateKey] + '</span>' +
                        '</span>';
            });
            html += '</div>';
        } else {
            html += '<div class="wl-control-none">尚未登錄抽水機</div>';
        }
        body.innerHTML = html;
        // 機名走 textContent，避免名稱帶 HTML 造成注入
        Array.prototype.forEach.call(body.querySelectorAll('.wl-pump-name'), function (node, idx) {
            node.textContent = pumps[idx].name;
        });
    }

    // ==================== 狀況列（兼篩選） ====================

    function summaryCells(sum) {
        var unit = isCommunity() ? ' 池' : ' 站';
        var cells = [
            { key: 'all', k: '全部', v: sum.total + unit, tone: '' },
            { key: 'alert', k: isCommunity() ? '儲水異常' : '警戒中', v: String(sum.alert), tone: sum.alert ? 'is-alert' : '' },
            { key: 'offline', k: '斷線', v: String(sum.offline), tone: sum.offline ? 'is-off' : '' },
        ];
        if (sum.hasThermal) {
            cells.push({ key: 'warm', k: '溫度偏高', v: inReplay() ? '—' : String(sum.warm), tone: sum.warm && !inReplay() ? 'is-warn' : '' });
        }
        if (sum.hasPumps) {
            // 「抽水機運轉」幾台／共幾台；有故障另外標（字要短，手機一格放得下）
            var pumpText = inReplay() ? '—' : (sum.pumpRunning + '／' + sum.pumpTotal +
                           (sum.pumpFault ? '・故障' + sum.pumpFault : ''));
            cells.push({ key: 'pump', k: '抽水機運轉', v: pumpText, tone: sum.pumpFault && !inReplay() ? 'is-alert' : '' });
        }
        return cells;
    }

    function renderSummary(items) {
        var wrap = $('wlSummary');
        if (!wrap) { return; }
        // 有沒有溫度／抽水機這兩格看「現在」的資料：回看時那兩格要留著（只是停用），不能整格消失
        var live = summarize(state.devices);
        var sum = summarize(items);
        sum.hasThermal = live.hasThermal;
        sum.hasPumps = live.hasPumps;
        wrap.textContent = '';
        summaryCells(sum).forEach(function (cell) {
            var btn = el('button', 'wl-summary-item ' + cell.tone + (state.filter === cell.key ? ' is-active' : ''));
            btn.type = 'button';
            btn.dataset.filter = cell.key;
            btn.setAttribute('aria-pressed', state.filter === cell.key ? 'true' : 'false');
            var liveOnly = LIVE_ONLY_FILTERS.indexOf(cell.key) !== -1;
            if (liveOnly && inReplay()) {
                btn.disabled = true;
                btn.title = '回看時沒有這項資料（只有現在的狀態，沒有保存歷史）';
            }
            btn.appendChild(el('span', 'wl-summary-k', cell.k));
            btn.appendChild(el('span', 'wl-summary-v', cell.v));
            wrap.appendChild(btn);
        });
    }

    function setFilter(key) {
        state.filter = FILTERS.some(function (f) { return f.key === key; }) ? key : 'all';
        renderView();
    }

    // ==================== 總覽表 ====================

    function chip(status) {
        return el('span', 'wl-chip wl-chip-' + statusTone(status), CHIP_LABEL[status] || UNKNOWN_LABEL);
    }

    function thermalCell(item) {
        var t = item.thermal;
        if (!t) { return el('span', 'wl-ov-muted', '—'); }
        var key = THERMAL_LABEL[t.state] ? t.state : 'unknown';
        return el('span', 'wl-ov-thermal is-' + key, THERMAL_LABEL[key]);
    }

    function pumpCell(item) {
        var p = item.pumps;
        if (!p) { return el('span', 'wl-ov-muted', '—'); }
        if (p.running === null || p.running === undefined) { return el('span', 'wl-ov-muted', '未回報'); }
        var span = el('span', 'wl-ov-pump' + (p.running ? ' is-running' : ''), '運轉 ' + p.running + '／' + p.total);
        if (p.fault) {
            span.appendChild(el('b', 'wl-ov-pump-fault', ' 故障 ' + p.fault));
        }
        return span;
    }

    function marginCell(item) {
        if (item.margin) { return el('span', '', fmtMargin(item.margin)); }
        var status = itemStatus(item);
        if (/^(lv|low)[123]$/.test(status)) { return el('span', 'wl-ov-strong', '已達' + (CHIP_LABEL[status] || '')); }
        return el('span', 'wl-ov-muted', '—');
    }

    function td(cls, child) {
        var cell = el('td', cls);
        if (child) { cell.appendChild(child); }
        return cell;
    }

    function projectRow(item) {
        var tr = el('tr', '');
        var tag = el('span', 'wl-ov-tag is-' + statusTone(itemStatus(item)), String(item.map_label || item.seq || ''));
        var nameCell = td('wl-ov-c-name', tag);
        nameCell.appendChild(el('span', 'wl-ov-name', item.name));
        tr.appendChild(nameCell);
        tr.appendChild(td('wl-ov-c-value', document.createTextNode(fmtNum(item.value, 2))));
        tr.appendChild(td('wl-ov-c-state', chip(itemStatus(item))));
        tr.appendChild(td('wl-ov-c-margin', marginCell(item)));
        tr.appendChild(td('wl-ov-c-thermal', item.replay ? el('span', 'wl-ov-muted', '—') : thermalCell(item)));
        tr.appendChild(td('wl-ov-c-pump', item.replay ? el('span', 'wl-ov-muted', '—') : pumpCell(item)));
        tr.appendChild(td('wl-ov-c-seen', el('span', '', item.replay ? '—' : item.last_seen)));
        return tr;
    }

    function communityRow(item) {
        var tr = el('tr', '');
        var nameCell = td('wl-ov-c-name', el('span', 'wl-ov-name', item.name));
        if (item.usage) { nameCell.appendChild(el('span', 'wl-ov-sub', item.usage)); }
        tr.appendChild(nameCell);
        var fillCell = el('td', 'wl-ov-c-fill');
        if (item.has_device) {
            var bar = el('span', 'wl-ov-bar');
            var fill = el('span', 'wl-ov-bar-fill is-' + statusTone(itemStatus(item)));
            fill.style.width = Math.max(0, Math.min(100, item.fill_rate || 0)) + '%';
            bar.appendChild(fill);
            fillCell.appendChild(bar);
            fillCell.appendChild(el('span', 'wl-ov-fill-v', item.fill_rate === null || item.fill_rate === undefined
                ? '—' : Number(item.fill_rate).toFixed(1) + '%'));
        } else {
            fillCell.appendChild(el('span', 'wl-ov-muted', '尚未裝表'));
        }
        tr.appendChild(fillCell);
        tr.appendChild(td('wl-ov-c-volume', el('span', '', (item.volume === null || item.volume === undefined)
            ? ('— / ' + fmtNum(item.capacity, 1) + ' m³')
            : (Number(item.volume).toFixed(1) + ' / ' + fmtNum(item.capacity, 1) + ' m³'))));
        tr.appendChild(td('wl-ov-c-state', chip(itemStatus(item))));
        tr.appendChild(td('wl-ov-c-thermal', item.replay ? el('span', 'wl-ov-muted', '—') : thermalCell(item)));
        tr.appendChild(td('wl-ov-c-pump', item.replay ? el('span', 'wl-ov-muted', '—') : pumpCell(item)));
        tr.appendChild(td('wl-ov-c-seen', el('span', '', item.replay ? '—' : item.last_seen)));
        return tr;
    }

    function renderOverview(items) {
        var body = $('wlOverviewBody');
        if (!body) { return; }
        var table = $('wlOverview');
        var live = summarize(state.devices);
        table.classList.toggle('has-thermal', live.hasThermal);
        table.classList.toggle('has-pumps', live.hasPumps);

        var frag = document.createDocumentFragment();
        var shown = 0;
        items.forEach(function (item) {
            if (!matchesFilter(item, state.filter)) { return; }
            shown += 1;
            var tr = isCommunity() ? communityRow(item) : projectRow(item);
            var status = itemStatus(item);
            var selectable = !isCommunity() || item.has_device;
            tr.className = 'wl-ov-row is-' + statusTone(status) +
                           (isAlertStatus(status) || status === 'offline' ? ' is-flagged' : '') +
                           (item.id === state.selectedId ? ' is-active' : '') +
                           (selectable ? '' : ' is-none');
            tr.dataset.deviceId = String(item.id);
            if (selectable) {
                tr.tabIndex = 0;
                tr.setAttribute('aria-selected', item.id === state.selectedId ? 'true' : 'false');
            }
            frag.appendChild(tr);
        });
        body.textContent = '';
        body.appendChild(frag);
        var empty = $('wlOverviewEmpty');
        if (empty) { empty.hidden = shown > 0; }
    }

    // ==================== 圖表 ====================

    function renderChart(series) {
        var canvas = $('wlChart');
        var emptyEl = $('wlChartEmpty');
        if (!canvas || !window.Chart) { return; }

        var hasData = series && series.values && series.values.length;
        emptyEl.classList.toggle('is-shown', !hasData);
        $('wlChartNote').textContent = chartNoteText(series);

        var device = state.devices.filter(function (d) { return d.id === state.selectedId; })[0] || {};
        var levels = device.levels || {};
        var annotations = [];
        [['lv3', '--wb-wl-lv3'], ['lv2', '--wb-wl-lv2'], ['lv1', '--wb-wl-lv1']].forEach(function (pair) {
            if (levels[pair[0]]) {
                annotations.push({ value: levels[pair[0]], color: cssVar(pair[1]) });
            }
        });
        // 抽水機啟動、停止水位：另一種虛線。y 軸要把這兩條包進來——水位平常就在兩條線之間來回，
        // 不包的話線剛好落在圖的邊界外，看不到。
        var control = device.control || {};
        var yHint = { min: undefined, max: undefined };
        if (control.start && control.stop) {
            annotations.push({ value: control.start, color: cssVar('--wb-wl-pump-start'),
                               dash: CONTROL_LINE_DASH, label: '啟動' });
            annotations.push({ value: control.stop, color: cssVar('--wb-wl-pump-stop'),
                               dash: CONTROL_LINE_DASH, label: '停止' });
            var pad = Math.abs(control.start - control.stop) * CONTROL_AXIS_PAD_RATIO;
            yHint.min = Math.min(control.start, control.stop) - pad;
            yHint.max = Math.max(control.start, control.stop) + pad;
        }
        state.annotations = annotations;

        // 警戒線用自訂 plugin 畫，不引入 annotation plugin（那是外部相依）
        var levelLinePlugin = {
            id: 'wlLevelLines',
            afterDatasetsDraw: function (chart) {
                var yScale = chart.scales.y;
                var ctx = chart.ctx;
                state.annotations.forEach(function (a) {
                    if (a.value < yScale.min || a.value > yScale.max) { return; }
                    var y = yScale.getPixelForValue(a.value);
                    ctx.save();
                    ctx.strokeStyle = a.color;
                    ctx.setLineDash(a.dash || [5, 4]);
                    ctx.lineWidth = 1.5;
                    ctx.beginPath();
                    ctx.moveTo(chart.chartArea.left, y);
                    ctx.lineTo(chart.chartArea.right, y);
                    ctx.stroke();
                    if (a.label) {
                        // 啟停水位線在右端標是哪一條（警戒線沒有標，照舊）
                        ctx.setLineDash([]);
                        ctx.fillStyle = a.color;
                        ctx.font = CONTROL_LINE_LABEL_FONT;
                        ctx.textAlign = 'right';
                        ctx.textBaseline = 'bottom';
                        ctx.fillText(a.label, chart.chartArea.right - 4, y - 2);
                    }
                    ctx.restore();
                });
                // 回看到哪一格：在歷程圖上畫一條直線（用後端給的 epochs 對位置，x 軸本身是字串）
                if (state.replayIndex !== null && state.timeline && state.lastSeries) {
                    var idx = indexAtOrAfter(state.lastSeries.epochs, state.timeline.epochs[state.replayIndex]);
                    if (idx >= 0) {
                        var x = chart.scales.x.getPixelForValue(idx);
                        ctx.save();
                        ctx.strokeStyle = cssVar('--wb-brand');
                        ctx.setLineDash(REPLAY_LINE_DASH);
                        ctx.lineWidth = 1.5;
                        ctx.beginPath();
                        ctx.moveTo(x, chart.chartArea.top);
                        ctx.lineTo(x, chart.chartArea.bottom);
                        ctx.stroke();
                        ctx.restore();
                    }
                }
            },
        };

        var data = {
            labels: (series && series.labels) || [],
            datasets: [{
                data: (series && series.values) || [],
                borderColor: cssVar('--wb-wl-water'),
                backgroundColor: 'rgba(118,159,205,.14)',
                borderWidth: 2,
                tension: 0.3,
                pointRadius: 0,
                fill: true,
            }],
        };

        if (state.chart) {
            state.chart.data = data;
            state.chart.options.plugins.wlLevelLines = {};
            state.chart.options.scales.y.suggestedMin = yHint.min;
            state.chart.options.scales.y.suggestedMax = yHint.max;
            state.chart.update('none');
            return;
        }
        state.chart = new window.Chart(canvas, {
            type: 'line',
            data: data,
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: false,
                interaction: { intersect: false, mode: 'index' },
                plugins: { legend: { display: false } },
                scales: {
                    x: { grid: { display: false }, ticks: { maxTicksLimit: 6, color: cssVar('--wb-t3') } },
                    y: {
                        suggestedMin: yHint.min,
                        suggestedMax: yHint.max,
                        title: { display: true, text: '水位 (m)', color: cssVar('--wb-t3') },
                        ticks: { color: cssVar('--wb-t3') },
                        grid: { color: 'rgba(128,128,128,.16)' },
                    },
                },
            },
            plugins: [levelLinePlugin],
        });
    }

    // ==================== 地圖 ====================

    function markerIcon(item) {
        var view = markerView(item, state.mapMode, item.id === state.selectedId);
        var w = view.wide ? MARKER_PILL_W : MARKER_DOT_PX;
        var h = view.wide ? MARKER_PILL_H : MARKER_DOT_PX;
        var node = el('div', 'wl-marker is-' + view.tone + (view.wide ? ' is-wide' : '') +
                              (view.selected ? ' is-active' : ''), view.text);
        return window.L.divIcon({
            className: '',
            html: node.outerHTML,   // 文字走 textContent 組出來，站名標籤不會被當成 HTML
            iconSize: [w, h],
            iconAnchor: [w / 2, h / 2],
            popupAnchor: [0, -h / 2],
        });
    }

    /** 點標記跳出的小卡：這一站現在（或回看那一刻）的重點，數字都走 textContent。 */
    function popupContent(item) {
        var box = el('div', 'wl-popup');
        box.appendChild(el('div', 'wl-popup-name', item.name));
        function row(k, v) {
            var r = el('div', 'wl-popup-row');
            r.appendChild(el('span', 'wl-popup-k', k));
            r.appendChild(typeof v === 'string' ? el('span', 'wl-popup-v', v) : v);
            box.appendChild(r);
        }
        var status = itemStatus(item);
        if (isCommunity()) {
            row('儲水率', item.fill_rate === null || item.fill_rate === undefined ? '—' : Number(item.fill_rate).toFixed(1) + '%');
        } else {
            row('水位', fmtNum(item.value, 2) + ' m');
        }
        row('狀態', chip(status));
        if (!isCommunity()) {
            row('距警戒', item.margin ? fmtMargin(item.margin).replace(/^距/, '') : '—');
        }
        if (!item.replay) {
            if (item.thermal) { row('設備溫度', thermalCell(item)); }
            if (item.pumps) { row('抽水機', pumpCell(item)); }
            row('更新', item.last_seen || '—');
        } else {
            row('時間', replayStamp().replace(/^回看 /, ''));
        }
        return box;
    }

    function initMap(items) {
        var mapEl = $('wlMap');
        if (!mapEl || !window.L) { return; }
        var located = items.filter(function (d) { return d.latitude && d.longitude; });
        if (!located.length) {
            var card = $('wlMapCard');
            if (card) { card.hidden = true; }   // 沒有任何座標：整張地圖卡收起來（回看也一起收）
            return;
        }
        state.map = window.L.map(mapEl, { zoomControl: false });
        window.L.control.zoom({ position: 'topleft' }).addTo(state.map);
        addTiles();
        var bounds = [];
        located.forEach(function (d) {
            var marker = window.L.marker([d.latitude, d.longitude], { icon: markerIcon(d), keyboard: true })
                .addTo(state.map)
                .on('click', function () {
                    state.popupId = d.id;
                    selectDevice(d.id);
                    openPopup(d.id);
                });
            marker.on('popupclose', function () {
                if (state.popupId === d.id) { state.popupId = null; }
            });
            state.markers[d.id] = marker;
            bounds.push([d.latitude, d.longitude]);
        });
        if (bounds.length === 1) {
            state.map.setView(bounds[0], MAP_PIN_ZOOM);
        } else {
            state.map.fitBounds(bounds, { padding: [30, 30] });
        }
        setTimeout(function () { state.map.invalidateSize(); }, 0);
    }

    function openPopup(id) {
        var marker = state.markers[id];
        var item = viewItems().filter(function (d) { return d.id === id; })[0];
        if (!marker || !item) { return; }
        marker.unbindPopup();
        marker.bindPopup(popupContent(item), { className: 'wl-popup-wrap', closeButton: true, autoPan: true });
        marker.openPopup();
    }

    function addTiles() {
        var failCount = 0;
        var switched = false;
        var primary = window.L.tileLayer(TILE_PRIMARY, {
            attribution: '&copy; OpenStreetMap',
            maxZoom: TILE_MAX_ZOOM,
            crossOrigin: true,
        });
        primary.on('tileerror', function () {
            failCount += 1;
            if (!switched && failCount >= TILE_FAIL_THRESHOLD) {
                switched = true;
                state.map.removeLayer(primary);
                window.L.tileLayer(TILE_FALLBACK, {
                    attribution: '&copy; OpenStreetMap &copy; CARTO',
                    maxZoom: TILE_MAX_ZOOM,
                    subdomains: 'abcd',
                    crossOrigin: true,
                }).addTo(state.map);
            }
        });
        primary.addTo(state.map);
    }

    /** 換標記的樣子（顯示模式、狀態、選中）；不符合篩選的站從地圖上拿掉。視角不動。 */
    function refreshMarkers(items) {
        if (!state.map) { return; }
        items.forEach(function (d) {
            var marker = state.markers[d.id];
            if (!marker) { return; }
            marker.setIcon(markerIcon(d));
            var visible = matchesFilter(d, state.filter);
            var onMap = state.map.hasLayer(marker);
            if (visible && !onMap) {
                marker.addTo(state.map);
            } else if (!visible && onMap) {
                marker.remove();
            }
            if (state.popupId === d.id && marker.isPopupOpen()) {
                marker.setPopupContent(popupContent(d));
            }
        });
    }

    function renderMapModes() {
        var wrap = $('wlMapModes');
        if (!wrap) { return; }
        var live = summarize(state.devices);
        Array.prototype.forEach.call(wrap.querySelectorAll('.wl-map-mode'), function (btn) {
            var mode = btn.dataset.mapMode;
            // 整頁沒有一站有溫度／抽水機：那顆按鈕不出現（沒設定的站畫面與以前一樣）
            if (mode === 'thermal') { btn.hidden = !live.hasThermal; }
            if (mode === 'pump') { btn.hidden = !live.hasPumps; }
            var liveOnly = LIVE_ONLY_MODES.indexOf(mode) !== -1;
            btn.disabled = liveOnly && inReplay();
            btn.title = btn.disabled ? '回看時沒有這項資料（只有現在的狀態，沒有保存歷史）' : '';
            btn.classList.toggle('is-active', mode === state.mapMode);
            btn.setAttribute('aria-pressed', mode === state.mapMode ? 'true' : 'false');
        });
    }

    function renderLegend() {
        var wrap = $('wlMapLegend');
        if (!wrap) { return; }
        wrap.textContent = '';
        legendFor(state.mapMode, isCommunity()).forEach(function (entry) {
            var item = el('span', 'wl-legend-item');
            item.appendChild(el('span', 'wl-legend-swatch is-' + entry.tone));
            item.appendChild(el('span', '', entry.label));
            wrap.appendChild(item);
        });
    }

    function setMapMode(mode) {
        var modes = MAP_MODES[state.mode] || MAP_MODES.project;
        if (!modes.some(function (m) { return m.key === mode; })) { return; }
        if (inReplay() && LIVE_ONLY_MODES.indexOf(mode) !== -1) { return; }
        state.mapMode = mode;
        renderView();
    }

    function focusMarker(id) {
        var marker = state.markers[id];
        if (!state.map || !marker || !state.map.hasLayer(marker)) { return; }
        if (!state.map.getBounds().contains(marker.getLatLng())) {
            state.map.panTo(marker.getLatLng());
        }
    }

    // ==================== 回看 ====================

    function windowParams() {
        // 社區頁的端點不吃自訂區間，這裡用結構擋住，不靠註解提醒
        if (isCommunity()) { return { hours: state.hours }; }
        var params = { hours: state.hours };
        if (state.custom) {
            params.date_from = state.custom.dateFrom;
            params.hour_from = state.custom.hourFrom;
            params.date_to = state.custom.dateTo;
            params.hour_to = state.custom.hourTo;
        }
        return params;
    }

    function loadTimeline() {
        if (!state.timelineEndpoint || !$('wlReplay')) { return Promise.resolve(null); }
        return rpc(state.timelineEndpoint, windowParams()).then(function (res) {
            if (!res || res.error || !res.ticks) { return null; }
            res.loadedAt = Date.now();
            state.timeline = res;
            renderReplayControls();
            return res;
        });
    }

    /** 使用者開始操作回看時：資料太舊（過了 TIMELINE_STALE_MS）就先重抓，最新那幾格才不會缺。 */
    function ensureTimeline() {
        if (state.timeline && Date.now() - state.timeline.loadedAt < TIMELINE_STALE_MS) {
            return Promise.resolve(state.timeline);
        }
        return loadTimeline();
    }

    function renderReplayControls() {
        var range = $('wlReplayRange');
        if (!range) { return; }
        var wrap = $('wlReplay');
        var count = state.timeline ? state.timeline.ticks.length : 0;
        // 最右邊多一格＝「現在」
        range.max = String(count);
        range.value = String(inReplay() ? state.replayIndex : count);
        range.disabled = count === 0;
        wrap.classList.toggle('is-active', inReplay());
        $('wlReplayLabel').textContent = inReplay() ? state.timeline.ticks[state.replayIndex] : '現在';
        $('wlReplayPrev').disabled = count === 0 || (inReplay() && state.replayIndex === 0);
        $('wlReplayNext').disabled = !inReplay();

        var banner = $('wlReplayBanner');
        if (banner) {
            banner.hidden = !inReplay();
            $('wlReplayBannerText').textContent = inReplay()
                ? ('回看中：' + state.timeline.ticks[state.replayIndex] + '（' +
                   (BUCKET_LABEL[state.timeline.bucket] || '') + '）・總覽、地圖、大字都是那個時刻的；自動更新已暫停')
                : '';
        }
    }

    function enterReplay(index) {
        if (!state.timeline) { return; }
        var count = state.timeline.ticks.length;
        if (index >= count) { leaveReplay(true); return; }
        state.replayIndex = Math.max(0, index);
        stopPolling();
        if (LIVE_ONLY_MODES.indexOf(state.mapMode) !== -1) {
            state.mapMode = isCommunity() ? 'fill' : 'state';
        }
        if (LIVE_ONLY_FILTERS.indexOf(state.filter) !== -1) {
            state.filter = 'all';
        }
        renderView();
        redrawChartMarks();
    }

    /** 離開回看。resume＝要不要恢復輪詢並立刻抓一次最新資料（換區間時由呼叫端自己抓，不在這裡抓）。 */
    function leaveReplay(resume) {
        var was = inReplay();
        state.replayIndex = null;
        renderReplayControls();
        if (!was) { return; }
        renderView();
        redrawChartMarks();
        if (resume) {
            if (!state.custom) { startPolling(); }
            fetchData();
        }
    }

    function stepReplay(delta) {
        ensureTimeline().then(function (tl) {
            if (!tl) { return; }
            var count = tl.ticks.length;
            var current = inReplay() ? state.replayIndex : count;
            var next = Math.max(0, Math.min(count, current + delta));
            if (next >= count) { leaveReplay(true); } else { enterReplay(next); }
        });
    }

    function redrawChartMarks() {
        if (state.chart) { state.chart.draw(); }
    }

    // ==================== 整頁重畫（不重抓資料） ====================

    function renderView() {
        var items = viewItems();
        var selected = selectedOf(items);
        renderSummary(items);
        renderOverview(items);
        if (selected) {
            renderHero(selected);
            renderDetailTitle(selected);
        }
        renderThermal(selected);
        renderControl(selected);
        renderMapModes();
        renderLegend();
        refreshMarkers(items);
        renderReplayControls();
    }

    // ==================== 區間摘要 / 逐筆表 / 匯出 ====================
    // 這一段的每支 render 都先確認自己的 DOM 在不在：同一支 JS 也服務社區蓄水池頁，
    // 那一頁沒有這些區塊，找不到就整支跳過（與上面總覽表、狀況列同一套做法）。

    function currentDevice() {
        return state.devices.filter(function (d) { return d.id === state.selectedId; })[0] || {};
    }

    function fmtValue(v) {
        return (v === null || v === undefined) ? '--' : Number(v).toFixed(2);
    }

    function chartNoteText(series) {
        var base = series && series.granularity === 'raw'
            ? '每筆原始資料'
            : '每' + (series && series.granularity === 'day' ? '日' : '小時') + '最高水位';
        if (state.custom && series && series.window) {
            return base + '｜' + series.window.from + ' ~ ' + series.window.to + '・暫停自動更新';
        }
        return base;
    }

    function renderStats(series) {
        if (!$('wlStats')) { return; }
        var stats = (series && series.stats) || {};
        var has = stats.count > 0;
        $('wlStatMax').textContent = has ? fmtValue(stats.max) : '--';
        $('wlStatMin').textContent = has ? fmtValue(stats.min) : '--';
        $('wlStatAvg').textContent = has ? fmtValue(stats.avg) : '--';
        $('wlStatCount').textContent = has ? String(stats.count) : '--';
    }

    /** 超過警戒值的列標色。用與圖上警戒線同一組語意色，不另外發明顏色。 */
    function rowLevelClass(value, levels) {
        if (value === null || value === undefined || !levels) { return ''; }
        if (levels.lv1 && value >= levels.lv1) { return 'is-lv1'; }
        if (levels.lv2 && value >= levels.lv2) { return 'is-lv2'; }
        if (levels.lv3 && value >= levels.lv3) { return 'is-lv3'; }
        return '';
    }

    function tableHeadText(series) {
        if (series && series.granularity === 'day') { return '每日最高 (m)'; }
        if (series && series.granularity === 'hour') { return '每小時最高 (m)'; }
        return '水位 (m)';
    }

    function renderTable(series) {
        var body = $('wlTableBody');
        if (!body) { return; }
        var rows = (series && series.rows) || [];
        var levels = currentDevice().levels;
        var wrap = $('wlTableWrap');
        // 輪詢重繪不該把使用者捲到哪裡看的位置吃掉
        var keepScroll = wrap ? wrap.scrollTop : 0;

        var frag = document.createDocumentFragment();
        rows.forEach(function (row) {
            var tr = document.createElement('tr');
            var cls = rowLevelClass(row[1], levels);
            if (cls) { tr.className = cls; }
            var tdTime = document.createElement('td');
            tdTime.textContent = row[0];
            var tdValue = document.createElement('td');
            tdValue.className = 'wl-table-value';
            tdValue.textContent = fmtValue(row[1]);
            tr.appendChild(tdTime);
            tr.appendChild(tdValue);
            frag.appendChild(tr);
        });
        body.textContent = '';
        body.appendChild(frag);
        if (wrap) { wrap.scrollTop = keepScroll; }

        $('wlTableValueHead').textContent = tableHeadText(series);
        $('wlTableEmpty').classList.toggle('is-shown', rows.length === 0);
        $('wlTableNote').textContent = series
            ? ('區間內共 ' + (series.raw_total || 0) + ' 筆') : '';

        var more = $('wlTableMore');
        var truncated = !!(series && series.row_truncated);
        more.hidden = !truncated;
        if (truncated) {
            more.textContent = '只列出最新 ' + rows.length + ' 筆，完整資料請用「匯出表」下載。';
        }
    }

    /** 空圖不能只說「沒有資料」——要說最後一筆是什麼時候，並給一個看得到東西的去處。 */
    function renderEmptyState(series) {
        var titleEl = $('wlChartEmptyTitle');
        if (!titleEl) { return; }   // 社區頁的空狀態是純文字版，不動它
        var subEl = $('wlChartEmptySub');
        var cta = $('wlChartEmptyCta');
        if (series && series.values && series.values.length) {
            cta.hidden = true;
            return;
        }
        var device = currentDevice();
        titleEl.textContent = '這段期間沒有資料';
        subEl.textContent = device.last_ts
            ? ('這一站最後一筆是 ' + device.last_ts + '（' + device.last_seen + '）')
            : '這一站還沒有任何上報紀錄';

        // 建議一個一定看得到資料的快捷區間；自訂區間是使用者自己選的，不越俎代庖
        var age = device.last_ts_age_h;
        var suggest = null;
        if (!state.custom && age !== null && age !== undefined) {
            if (age < RANGE_WEEK_HOURS && state.hours < RANGE_WEEK_HOURS) {
                suggest = RANGE_WEEK_HOURS;
            } else if (age < RANGE_MONTH_HOURS && state.hours < RANGE_MONTH_HOURS) {
                suggest = RANGE_MONTH_HOURS;
            }
        }
        cta.hidden = !suggest;
        if (suggest) {
            cta.textContent = '改看最近 ' + (suggest / HOURS_PER_DAY) + ' 天';
            cta.dataset.hours = String(suggest);
        }
    }

    function renderCustomNote(series) {
        var note = $('wlCustomNote');
        if (!note) { return; }
        if (!state.custom) {
            note.textContent = note.dataset.default || '';
            note.classList.remove('is-warn');
            return;
        }
        var win = (series && series.window) || {};
        note.textContent = win.notice
            ? (win.notice + '：目前顯示 ' + win.from + ' ~ ' + win.to)
            : ('目前顯示 ' + win.from + ' ~ ' + win.to);
        note.classList.toggle('is-warn', !!win.notice);
    }

    /** CSV 走 GET 連結而不是 fetch＋Blob：手機（尤其 iOS）對 blob: 下載的支援不一致。 */
    function syncExportHref() {
        var link = $('wlExportCsv');
        if (!link) { return; }
        var params = ['device_id=' + encodeURIComponent(state.selectedId || '')];
        if (state.custom) {
            params.push('date_from=' + encodeURIComponent(state.custom.dateFrom));
            params.push('hour_from=' + encodeURIComponent(state.custom.hourFrom));
            params.push('date_to=' + encodeURIComponent(state.custom.dateTo));
            params.push('hour_to=' + encodeURIComponent(state.custom.hourTo));
        } else {
            params.push('hours=' + state.hours);
        }
        link.href = '/construction/' + state.projectId + '/water-level/export.csv?' +
                    params.join('&');
    }

    function exportFilename(device) {
        var win = (state.lastSeries && state.lastSeries.window) || {};
        var stamp = (win.from || '') + '-' + (win.to || '');
        return ((device.is_demo ? '示範資料_' : '') + '水位_' + (device.name || '') + '_' +
                stamp).replace(/[\\/:*?"<>|\s]/g, '_') + '.png';
    }

    function ellipsize(ctx, text, maxWidth) {
        if (ctx.measureText(text).width <= maxWidth) { return text; }
        var cut = text;
        while (cut.length > 1 && ctx.measureText(cut + '…').width > maxWidth) {
            cut = cut.slice(0, -1);
        }
        return cut + '…';
    }

    /** 匯出的圖會離開這一頁單獨流傳，所以站名、區間、示範警語都要畫進像素裡。 */
    function exportPng() {
        if (!state.chart) { return; }
        var src = state.chart.canvas;
        var device = currentDevice();
        var ratio = src.clientWidth ? (src.width / src.clientWidth) : 1;
        var headerH = Math.round(
            (device.is_demo ? PNG_HEADER_PX_DEMO : PNG_HEADER_PX) * ratio);
        var out = document.createElement('canvas');
        out.width = src.width;
        out.height = src.height + headerH;
        var ctx = out.getContext('2d');
        // Chart.js 的 canvas 是透明的，直接存圖在深色背景上會看不到線
        ctx.fillStyle = cssVar('--wb-bg2') || '#ffffff';
        ctx.fillRect(0, 0, out.width, out.height);
        ctx.drawImage(src, 0, headerH);

        // 分行寫，不要擠成一行——站名可以很長，擠在一行會被畫布右緣切掉
        var win = (state.lastSeries && state.lastSeries.window) || {};
        var pad = 12 * ratio;
        var maxWidth = out.width - pad * 2;
        ctx.fillStyle = cssVar('--wb-t1') || '#222222';
        ctx.font = Math.round(14 * ratio) + 'px sans-serif';
        ctx.fillText(ellipsize(ctx, device.name || '', maxWidth), pad, 17 * ratio);
        ctx.fillStyle = cssVar('--wb-t3') || '#666666';
        ctx.font = Math.round(11 * ratio) + 'px sans-serif';
        ctx.fillText(ellipsize(ctx, (win.from || '') + ' ~ ' + (win.to || ''), maxWidth),
                     pad, 34 * ratio);
        if (device.is_demo) {
            ctx.fillStyle = cssVar('--wb-wl-lv1') || '#c0392b';
            ctx.fillText(ellipsize(ctx, '示範資料／系統模擬，不是現場量測值', maxWidth),
                         pad, 52 * ratio);
        }
        deliverPng(out.toDataURL('image/png'), exportFilename(device));
    }

    /** iOS 對 <a download> 的行為不一致（連 data: 都可能直接開新頁），
     *  所以 iOS 一律走「把圖顯示出來讓使用者長按儲存」這條一定成立的路。 */
    function deliverPng(dataUrl, filename) {
        var a = document.createElement('a');
        var isIOS = /iP(hone|ad|od)/.test(navigator.userAgent);
        if (('download' in a) && !isIOS) {
            a.href = dataUrl;
            a.download = filename;
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            return;
        }
        var img = $('wlPngPreview');
        if (!img) { window.open(dataUrl, '_blank'); return; }
        img.src = dataUrl;
        img.hidden = false;
        $('wlPngHint').hidden = false;
        img.scrollIntoView({ block: 'nearest' });
    }

    // ==================== 區間切換 ====================

    function setRangeButtonsActive(hours) {
        Array.prototype.forEach.call(
            document.querySelectorAll('.wl-range'),
            function (el) {
                el.classList.toggle('is-active',
                    hours !== null && parseInt(el.dataset.hours, 10) === hours);
            });
    }

    function applyCustomRange() {
        var dateFrom = $('wlDateFrom');
        var dateTo = $('wlDateTo');
        if (!dateFrom || !dateTo || !dateFrom.value || !dateTo.value) { return; }
        state.custom = {
            dateFrom: dateFrom.value,
            hourFrom: $('wlHourFrom').value,
            dateTo: dateTo.value,
            hourTo: $('wlHourTo').value,
        };
        leaveReplay(false);
        stopPolling();
        setRangeButtonsActive(null);
        fetchData();
        loadTimeline();
    }

    function clearCustomRange() {
        if (!state.custom) { return; }
        state.custom = null;
        leaveReplay(false);
        setRangeButtonsActive(state.hours);
        startPolling();
        fetchData();
        loadTimeline();
    }

    function selectQuickRange(hours) {
        state.custom = null;
        state.hours = hours;
        leaveReplay(false);
        setRangeButtonsActive(hours);
        startPolling();
        fetchData();
        loadTimeline();
    }

    function stopPolling() {
        if (state.timer) {
            clearInterval(state.timer);
            state.timer = null;
        }
    }

    function startPolling() {
        stopPolling();
        state.timer = setInterval(function () {
            // 分頁在背景時不要打——手機切出去再回來會累積一串沒人看的請求
            if (!document.hidden) { fetchData(); }
        }, POLL_INTERVAL_MS);
    }

    // ==================== 資料流 ====================

    function requestParams() {
        var params = windowParams();
        params[isCommunity() ? 'tank_id' : 'device_id'] = state.selectedId;
        return params;
    }

    /** 兩種模式的回應長得不一樣，但都是「一組項目 + 選定項目的時序」 */
    function applyData(res) {
        if (!res || res.error) { return false; }
        var items = isCommunity() ? res.tanks : res.devices;
        if (!items) { return false; }
        state.devices = items;
        state.selectedId = res.selected_id;
        state.lastSeries = res.series;
        renderView();
        renderChart(res.series);
        // 以下幾支在社區頁沒有對應 DOM，會自己 no-op
        renderStats(res.series);
        renderTable(res.series);
        renderEmptyState(res.series);
        renderCustomNote(res.series);
        syncExportHref();
        return true;
    }

    function fetchData() {
        // 上一發還沒回來就不要疊——切站時連點會讓回應亂序，畫面停在舊站的資料；
        // 但這一下不能吃掉：記著，回來後再抓一次（那時 selectedId 已是最後點的那站）
        if (state.pending) {
            state.refetch = true;
            return Promise.resolve(false);
        }
        state.pending = true;
        return rpc(state.endpoint, requestParams()).then(function (res) {
            state.pending = false;
            var ok = applyData(res);
            if (state.refetch) {
                state.refetch = false;
                fetchData();
            }
            return ok;
        }, function (err) {
            state.pending = false;
            state.refetch = false;
            throw err;
        });
    }

    function selectDevice(deviceId) {
        if (!deviceId || deviceId === state.selectedId && !state.pending) {
            // 同一站：不用重抓，但地圖小卡與選取框還是要對齊
            renderView();
            return;
        }
        state.selectedId = deviceId;
        renderView();          // 先把選取框移過去，資料回來再補數字
        focusMarker(deviceId);
        fetchData();
    }

    // ==================== 事件 ====================

    function bindEvents() {
        var summary = $('wlSummary');
        if (summary) {
            summary.addEventListener('click', function (ev) {
                var btn = ev.target.closest('.wl-summary-item');
                if (btn && !btn.disabled) {
                    // 再點一次已選的那格＝回到全部
                    setFilter(btn.dataset.filter === state.filter ? 'all' : btn.dataset.filter);
                }
            });
        }
        var overview = $('wlOverviewBody');
        if (overview) {
            var pick = function (ev) {
                var row = ev.target.closest('.wl-ov-row');
                if (row && !row.classList.contains('is-none')) {
                    selectDevice(parseInt(row.dataset.deviceId, 10));
                }
            };
            overview.addEventListener('click', pick);
            overview.addEventListener('keydown', function (ev) {
                if (ev.key === 'Enter' || ev.key === ' ') {
                    ev.preventDefault();
                    pick(ev);
                }
            });
        }
        var modes = $('wlMapModes');
        if (modes) {
            modes.addEventListener('click', function (ev) {
                var btn = ev.target.closest('.wl-map-mode');
                if (btn && !btn.disabled) { setMapMode(btn.dataset.mapMode); }
            });
        }
        var range = $('wlReplayRange');
        if (range) {
            // 一開始動（按下、鍵盤）就確認時段資料夠新；拖動中逐格套用
            var warm = function () { ensureTimeline(); };
            range.addEventListener('pointerdown', warm);
            range.addEventListener('focus', warm);
            range.addEventListener('input', function () {
                var index = parseInt(range.value, 10);
                if (!state.timeline) { return; }
                if (index >= state.timeline.ticks.length) { leaveReplay(true); } else { enterReplay(index); }
            });
            $('wlReplayPrev').addEventListener('click', function () { stepReplay(-1); });
            $('wlReplayNext').addEventListener('click', function () { stepReplay(1); });
        }
        Array.prototype.forEach.call(document.querySelectorAll('[data-wl-replay-exit]'), function (btn) {
            btn.addEventListener('click', function () { leaveReplay(true); });
        });

        $('wlRanges').addEventListener('click', function (ev) {
            var btn = ev.target.closest('.wl-range');
            if (!btn) { return; }
            selectQuickRange(parseInt(btn.dataset.hours, 10));
        });

        // 以下都是工程頁才有的控制項，社區頁抓不到就不綁
        var toggle = $('wlCustomToggle');
        if (toggle) {
            toggle.addEventListener('click', function () {
                var body = $('wlCustomBody');
                var opening = body.hidden;
                body.hidden = !opening;
                toggle.setAttribute('aria-expanded', opening ? 'true' : 'false');
                toggle.classList.toggle('is-open', opening);
            });
        }
        var tableToggle = $('wlTableToggle');
        if (tableToggle) {
            tableToggle.addEventListener('click', function () {
                var wrap = $('wlTableWrap');
                var opening = wrap.hidden;
                wrap.hidden = !opening;
                tableToggle.setAttribute('aria-expanded', opening ? 'true' : 'false');
                tableToggle.classList.toggle('is-open', opening);
            });
        }
        var apply = $('wlCustomApply');
        if (apply) { apply.addEventListener('click', applyCustomRange); }
        var clear = $('wlCustomClear');
        if (clear) { clear.addEventListener('click', clearCustomRange); }
        var png = $('wlExportPng');
        if (png) { png.addEventListener('click', exportPng); }
        var cta = $('wlChartEmptyCta');
        if (cta) {
            cta.addEventListener('click', function () {
                var hours = parseInt(cta.dataset.hours, 10);
                if (hours) { selectQuickRange(hours); }
            });
        }
    }

    function start() {
        app = $('wlApp');
        if (!app) { return; }   // 不是水位頁就什麼都不做
        state.mode = app.dataset.mode === 'community' ? 'community' : 'project';
        state.mapMode = isCommunity() ? 'fill' : 'state';
        state.projectId = parseInt(app.dataset.projectId, 10);
        // 端點由模板給，同一支 JS 服務工程頁與社區頁
        state.endpoint = app.dataset.endpoint ||
            ('/construction/' + state.projectId + '/water-level/data');
        state.timelineEndpoint = app.dataset.timelineEndpoint ||
            (isCommunity() ? null : ('/construction/' + state.projectId + '/water-level/timeline'));
        state.hours = parseInt(app.dataset.defaultHours, 10) || 24;

        // 自訂區間提示列的原始文字要留著——切回快捷區間時得還原
        var customNote = $('wlCustomNote');
        if (customNote) { customNote.dataset.default = customNote.textContent.trim(); }

        bindEvents();
        loadChartLib().catch(function (err) {
            if (window.console) { console.warn('[water-level]', err); }
        }).then(function () {
            return rpc(state.endpoint, windowParams());
        }).then(function (res) {
            var items = res && (isCommunity() ? res.tanks : res.devices);
            if (!items) { return; }
            initMap(items);
            applyData(res);
            startPolling();
            loadTimeline();
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', start);
    } else {
        start();
    }
})();
