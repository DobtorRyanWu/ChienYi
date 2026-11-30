/** @odoo-module **/
/**
 * 後台「水位總覽」（品質安全／水位監測的第一個選單）——全部場域的站一頁看完。
 *
 * 版面與前台同一套：狀況列（兼篩選）→ 總覽表 → 左明細、右地圖（顯示切換、圖例、回看）。
 * 「算哪一級」「哪些站算警戒中」「標記長什麼樣」都用前台同一支 wl_overview_logic.js，不另寫一份。
 *
 * 資料只走 ORM 的讀取 API（search_read、read_group），**不呼叫任何自訂方法**：
 * 公司儀表板的方法閘門（construction_company_dashboard/models/method_gate.py）會擋受限帳號呼叫自訂方法，
 * 只用讀取 API 時，監造方角色帳號照它原本的讀取範圍（rule_scope）看得到自己範圍內的站，不用另外開洞。
 * 度數（device_temp_c）不讀：這頁跟前台一樣只顯示正常／偏高／過熱。
 */
import { Component, onMounted, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";
import { loadJS } from "@web/core/assets";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { session } from "@web/session";
import { Layout } from "@web/search/layout";
import {
    CHIP_LABEL, CONTROL_MODE_LABEL, FILTERS, LIVE_ONLY_FILTERS, LIVE_ONLY_MODES, MAP_MODES, PUMP_LABEL,
    STATE_LABEL, THERMAL_LABEL, UNKNOWN_LABEL,
    fmtMargin, indexAtOrAfter, isAlertStatus, itemStatus, legendFor, markerView, matchesFilter,
    replayItems, statusTone, summarize,
} from "@water_level_core/js/wl_overview_logic";

const { DateTime } = luxon;

const DEVICE_MODEL = "water.level.device";
const READING_MODEL = "water.level.reading";
const DEVICE_FIELDS = [
    "name", "site_id", "seq", "map_label", "is_demo", "latitude", "longitude",
    "last_value", "last_seen", "level_state", "is_offline", "alert_direction",
    "level_1", "level_2", "level_3", "low_level_1", "low_level_2", "low_level_3",
    "alert_margin", "alert_margin_line",
    "thermal_state", "thermal_gauge_pos", "temp_reported_at",
    "pump_count", "pump_running_count", "pump_fault_count",
    "pump_start_level", "pump_stop_level", "pump_control_mode",
];
// 前台只分三段：後台的「危險」在這頁也寫「過熱」（與 _frontend_status_payload 同一個對應）
const FRONTEND_THERMAL = { normal: "normal", warm: "warm", hot: "hot", critical: "hot" };
const RANGES = [
    { hours: 24, label: "24 小時" },
    { hours: 24 * 7, label: "7 天" },
    { hours: 24 * 30, label: "30 天" },
];
const RAW_HOURS_LIMIT = 24;          // 24 小時以內畫原始點，再長就分桶（與前台歷程圖同一條界線）
const HOUR_BUCKET_LIMIT = 24 * 7;    // 7 天以內每小時一格，再長每天一格
const RAW_POINT_LIMIT = 2000;
const POLL_INTERVAL_MS = 60000;      // 後台一分鐘重抓一次就夠（前台是 30 秒）
const CHART_LIB_URL = "/web/static/lib/Chart/Chart.js";
const MS_PER_HOUR = 3600 * 1000;
const MS_PER_MINUTE = 60 * 1000;
const MINUTES_PER_HOUR = 60;
const MINUTES_PER_DAY = 60 * 24;
const BUCKET_LABEL = { hour: "該小時最高", day: "該日最高" };
// 底圖：與公司儀表板同一套（OSM，連不到就換 CARTO）；Referer 規則見 construction_company_dashboard/…/map.js
const OSM_TILE_URL = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
const OSM_ATTRIBUTION = "&copy; OpenStreetMap contributors";
const TILE_REFERRER_POLICY = "strict-origin-when-cross-origin";
const FALLBACK_TILE_URL = "https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png";
const FALLBACK_ATTRIBUTION = "&copy; OpenStreetMap &copy; CARTO";
const MAX_ZOOM = 19;
const SINGLE_MARKER_ZOOM = 15;
const FIT_PADDING = [36, 36];
const MARKER_DOT_PX = 26;
const MARKER_PILL_W = 56;
const MARKER_PILL_H = 22;
const LINE_DASH_LEVEL = [5, 4];
const LINE_DASH_CONTROL = [2, 3];
const LINE_DASH_REPLAY = [4, 3];

function parseUtc(value) {
    // ORM 回的 Datetime 是 'YYYY-MM-DD HH:MM:SS'（UTC）
    return value ? Date.parse(value.replace(" ", "T") + "Z") : null;
}

function relativeText(ms) {
    if (!ms) {
        return "從未上報";
    }
    const minutes = Math.floor((Date.now() - ms) / MS_PER_MINUTE);
    if (minutes < 1) {
        return "剛剛更新";
    }
    if (minutes < MINUTES_PER_HOUR) {
        return `${minutes} 分鐘前`;
    }
    if (minutes < MINUTES_PER_DAY) {
        return `${Math.floor(minutes / MINUTES_PER_HOUR)} 小時前`;
    }
    return `${Math.floor(minutes / MINUTES_PER_DAY)} 天前`;
}

/** search_read 的一筆 → 與前台 payload 同形狀（wl_overview_logic 的函式才能共用） */
function shapeDevice(rec, hasProject) {
    const offline = rec.is_offline;
    const thermal = rec.temp_reported_at
        ? { state: offline ? "unknown" : (FRONTEND_THERMAL[rec.thermal_state] || "unknown"),
            pos: offline ? null : rec.thermal_gauge_pos }
        : null;
    const lastMs = parseUtc(rec.last_seen);
    return {
        id: rec.id,
        name: rec.name,
        site: rec.site_id || [0, ""],
        project: hasProject && rec.project_id ? rec.project_id : null,
        seq: rec.seq,
        map_label: rec.map_label || "",
        is_demo: rec.is_demo,
        latitude: rec.latitude,
        longitude: rec.longitude,
        value: offline ? null : rec.last_value,
        state: offline ? "offline" : rec.level_state,
        direction: rec.alert_direction,
        levels: {
            lv3: rec.level_3 || null, lv2: rec.level_2 || null, lv1: rec.level_1 || null,
            low3: rec.low_level_3 || null, low2: rec.low_level_2 || null, low1: rec.low_level_1 || null,
        },
        margin: offline || !rec.alert_margin_line ? null : { line: rec.alert_margin_line, value: rec.alert_margin },
        thermal,
        pumps: rec.pump_count
            ? { total: rec.pump_count, running: offline ? null : rec.pump_running_count,
                fault: offline ? null : rec.pump_fault_count }
            : null,
        control: rec.pump_start_level && rec.pump_stop_level
            ? { start: rec.pump_start_level, stop: rec.pump_stop_level, mode: rec.pump_control_mode || null }
            : null,
        lastMs,
        last_seen: relativeText(lastMs),
    };
}

export class WaterLevelOverview extends Component {
    static template = "water_level_core.Overview";
    static components = { Layout };
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.display = { controlPanel: {} };
        this.mapRef = useRef("map");
        this.chartRef = useRef("chart");
        this.ranges = RANGES;
        this.mapModes = MAP_MODES.project;
        this.labels = { STATE_LABEL, CHIP_LABEL, THERMAL_LABEL, PUMP_LABEL, CONTROL_MODE_LABEL, UNKNOWN_LABEL };
        this.state = useState({
            loading: true,
            error: null,
            devices: [],
            siteId: 0,
            filter: "all",
            mapMode: "state",
            selectedId: null,
            hours: RANGES[0].hours,
            series: null,
            timeline: null,
            replayIndex: null,
            tileFallback: false,
            refreshedAt: null,
        });
        this.markers = {};
        this.map = null;
        this.chart = null;
        this.hasLeaflet = Boolean(window.L);

        onWillStart(async () => {
            const fields = await this.orm.call(DEVICE_MODEL, "fields_get", [], { attributes: ["type"] });
            this.hasProject = "project_id" in fields;
            await this.loadDevices();
        });
        onMounted(async () => {
            this.initMap();
            await this.loadSelected();
            this.loadTimeline();
            this.timer = setInterval(() => {
                if (!document.hidden && this.state.replayIndex === null) {
                    this.refresh();
                }
            }, POLL_INTERVAL_MS);
        });
        onWillUnmount(() => {
            clearInterval(this.timer);
            if (this.chart) {
                this.chart.destroy();
            }
            if (this.map) {
                this.map.remove();
                this.map = null;
            }
        });
    }

    // ==================== 資料 ====================

    async loadDevices() {
        try {
            const fields = this.hasProject ? [...DEVICE_FIELDS, "project_id"] : DEVICE_FIELDS;
            const records = await this.orm.searchRead(DEVICE_MODEL, [], fields, { order: "site_id, seq, id" });
            this.state.devices = records.map((rec) => shapeDevice(rec, this.hasProject));
            this.state.error = null;
            this.state.refreshedAt = DateTime.now().toFormat("HH:mm");
            if (!this.state.devices.some((d) => d.id === this.state.selectedId)) {
                this.state.selectedId = this.state.devices.length ? this.state.devices[0].id : null;
            }
        } catch (error) {
            this.state.error = "讀不到監測站（" + ((error && error.message) || error) + "）";
        } finally {
            this.state.loading = false;
        }
    }

    async refresh() {
        await this.loadDevices();
        this.renderMarkers();
        await this.loadSelected();
    }

    windowStart() {
        return new Date(Date.now() - this.state.hours * MS_PER_HOUR);
    }

    ormDatetime(date) {
        return date.toISOString().replace("T", " ").slice(0, 19);
    }

    bucketOf(hours) {
        return hours > HOUR_BUCKET_LIMIT ? "day" : "hour";
    }

    /** 選中那一站的歷程：24 小時內畫原始點；更長用 read_group 分桶取最高（與前台同一條規則）。 */
    async loadSelected() {
        const id = this.state.selectedId;
        if (!id) {
            this.state.series = null;
            return;
        }
        const start = this.ormDatetime(this.windowStart());
        let points = [];
        let granularity = "raw";
        if (this.state.hours <= RAW_HOURS_LIMIT) {
            const rows = await this.orm.searchRead(READING_MODEL, [["device_id", "=", id], ["ts", ">=", start]],
                ["ts", "value"], { order: "ts asc", limit: RAW_POINT_LIMIT });
            points = rows.map((r) => ({ ms: parseUtc(r.ts), value: r.value }));
        }
        if (this.state.hours > RAW_HOURS_LIMIT || points.length >= RAW_POINT_LIMIT) {
            granularity = this.bucketOf(this.state.hours);
            const groupby = `ts:${granularity}`;
            const groups = await this.orm.readGroup(READING_MODEL, [["device_id", "=", id], ["ts", ">=", start]],
                ["value:max"], [groupby], { lazy: false });
            points = groups.filter((g) => g.__range && g.__range[groupby])
                .map((g) => ({ ms: parseUtc(g.__range[groupby].from), value: g.value }))
                .sort((a, b) => a.ms - b.ms);
        }
        if (id !== this.state.selectedId) {
            return;   // 等資料的時候已經點了別站
        }
        this.state.series = { granularity, points };
        this.renderChart();
    }

    /** 回看：每站每個時段的最高水位。只用 read_group（device_id × 時段），不呼叫自訂方法。 */
    async loadTimeline() {
        const ids = this.state.devices.map((d) => d.id);
        if (!ids.length) {
            this.state.timeline = null;
            return;
        }
        const bucket = this.bucketOf(this.state.hours);
        const groupby = `ts:${bucket}`;
        const groups = await this.orm.readGroup(READING_MODEL,
            [["device_id", "in", ids], ["ts", ">=", this.ormDatetime(this.windowStart())]],
            ["value:max"], ["device_id", groupby], { lazy: false });
        // 時段＝有任何一站有讀值的時段（全部站都沒資料的時段不列）；某站在某時段沒資料＝null（顯示「無資料」）
        const epochs = [...new Set(groups.filter((g) => g.__range && g.__range[groupby])
            .map((g) => parseUtc(g.__range[groupby].from)))].sort((a, b) => a - b);
        const position = new Map(epochs.map((ms, i) => [ms, i]));
        const byDevice = new Map(ids.map((id) => [id, epochs.map(() => null)]));
        for (const g of groups) {
            if (!g.device_id || !g.__range || !g.__range[groupby]) {
                continue;
            }
            const values = byDevice.get(g.device_id[0]);
            const i = position.get(parseUtc(g.__range[groupby].from));
            if (values && i !== undefined) {
                values[i] = g.value;
            }
        }
        const fmt = bucket === "day" ? "MM/dd" : "MM/dd HH:00";
        this.state.timeline = {
            bucket,
            epochs,
            ticks: epochs.map((ms) => DateTime.fromMillis(ms).toFormat(fmt)),
            series: ids.map((id) => ({ id, values: byDevice.get(id) })),
        };
    }

    // ==================== 衍生資料（畫面用） ====================

    get sites() {
        const seen = new Map();
        for (const d of this.state.devices) {
            if (d.site[0] && !seen.has(d.site[0])) {
                seen.set(d.site[0], d.site[1]);
            }
        }
        return [...seen.entries()].map(([id, name]) => ({ id, name }));
    }

    get inReplay() {
        return this.state.replayIndex !== null && Boolean(this.state.timeline);
    }

    /** 這個場域的站；回看時換成那一格的值 */
    get scopedItems() {
        let items = this.state.devices;
        if (this.state.siteId) {
            items = items.filter((d) => d.site[0] === this.state.siteId);
        }
        if (this.inReplay) {
            items = replayItems(items, this.state.timeline, this.state.replayIndex, false);
        }
        return items;
    }

    get visibleItems() {
        return this.scopedItems.filter((d) => matchesFilter(d, this.state.filter));
    }

    get selected() {
        return this.scopedItems.find((d) => d.id === this.state.selectedId) || null;
    }

    get liveSummary() {
        const items = this.state.siteId
            ? this.state.devices.filter((d) => d.site[0] === this.state.siteId) : this.state.devices;
        return summarize(items);
    }

    get summaryCells() {
        const sum = summarize(this.scopedItems);
        const live = this.liveSummary;
        const cells = [
            { key: "all", k: "全部", v: `${sum.total} 站`, tone: "" },
            { key: "alert", k: "警戒中", v: String(sum.alert), tone: sum.alert ? "is-alert" : "" },
            { key: "offline", k: "斷線", v: String(sum.offline), tone: sum.offline ? "is-off" : "" },
        ];
        if (live.hasThermal) {
            cells.push({ key: "warm", k: "溫度偏高", v: this.inReplay ? "—" : String(sum.warm),
                         tone: sum.warm && !this.inReplay ? "is-warn" : "" });
        }
        if (live.hasPumps) {
            cells.push({ key: "pump", k: "抽水機運轉",
                         v: this.inReplay ? "—" : `${sum.pumpRunning}／${sum.pumpTotal}${sum.pumpFault ? "・故障" + sum.pumpFault : ""}`,
                         tone: sum.pumpFault && !this.inReplay ? "is-alert" : "" });
        }
        return cells.map((c) => ({
            ...c,
            active: this.state.filter === c.key,
            disabled: this.inReplay && LIVE_ONLY_FILTERS.includes(c.key),
        }));
    }

    get showSiteColumn() {
        return !this.state.siteId && this.sites.length > 1;
    }

    get legend() {
        return legendFor(this.state.mapMode, false);
    }

    get replayLabel() {
        return this.inReplay ? this.state.timeline.ticks[this.state.replayIndex] : "現在";
    }

    get replayBanner() {
        if (!this.inReplay) {
            return "";
        }
        return `回看中：${this.replayLabel}（${BUCKET_LABEL[this.state.timeline.bucket] || ""}）・總覽、地圖、大字都是那個時刻的；自動更新已暫停`;
    }

    get replayMax() {
        return this.state.timeline ? this.state.timeline.ticks.length : 0;
    }

    modeVisible(mode) {
        const live = this.liveSummary;
        return (mode !== "thermal" || live.hasThermal) && (mode !== "pump" || live.hasPumps);
    }

    modeDisabled(mode) {
        return this.inReplay && LIVE_ONLY_MODES.includes(mode);
    }

    statusOf(item) {
        return itemStatus(item);
    }

    toneOf(item) {
        return statusTone(itemStatus(item));
    }

    rowClass(item) {
        const status = itemStatus(item);
        return {
            o_wl_row: true,
            [`is-${statusTone(status)}`]: true,
            "is-flagged": isAlertStatus(status) || status === "offline",
            "is-active": item.id === this.state.selectedId,
        };
    }

    chipLabel(item) {
        return CHIP_LABEL[itemStatus(item)] || UNKNOWN_LABEL;
    }

    stateLabel(item) {
        const status = itemStatus(item);
        return STATE_LABEL[status] || `${UNKNOWN_LABEL}（${status}）`;
    }

    marginText(item) {
        if (item.margin) {
            return fmtMargin(item.margin);
        }
        const status = itemStatus(item);
        return /^(lv|low)[123]$/.test(status) ? `已達${CHIP_LABEL[status]}` : "—";
    }

    thermalKey(item) {
        if (!item.thermal) {
            return null;
        }
        return THERMAL_LABEL[item.thermal.state] ? item.thermal.state : "unknown";
    }

    pumpText(item) {
        const p = item.pumps;
        if (!p) {
            return "—";
        }
        if (p.running === null || p.running === undefined) {
            return "未回報";
        }
        return `運轉 ${p.running}／${p.total}${p.fault ? `・故障 ${p.fault}` : ""}`;
    }

    fmtValue(value) {
        return value === null || value === undefined ? "—" : Number(value).toFixed(2);
    }

    // ==================== 操作 ====================

    onSiteChange(ev) {
        this.state.siteId = parseInt(ev.target.value, 10) || 0;
        const first = this.scopedItems[0];
        if (first && !this.scopedItems.some((d) => d.id === this.state.selectedId)) {
            this.state.selectedId = first.id;
            this.loadSelected();
        }
        this.renderMarkers(true);
    }

    setFilter(cell) {
        if (cell.disabled) {
            return;
        }
        this.state.filter = this.state.filter === cell.key ? "all" : cell.key;
        this.renderMarkers();
    }

    setMapMode(mode) {
        if (this.modeDisabled(mode)) {
            return;
        }
        this.state.mapMode = mode;
        this.renderMarkers();
    }

    async selectDevice(id, fromMap = false) {
        if (id !== this.state.selectedId) {
            this.state.selectedId = id;
            this.renderMarkers();
            await this.loadSelected();
        }
        const marker = this.markers[id];
        if (marker && this.map) {
            if (fromMap) {
                this.openPopup(id);
            } else if (this.map.hasLayer(marker) && !this.map.getBounds().contains(marker.getLatLng())) {
                this.map.panTo(marker.getLatLng());
            }
        }
    }

    onRowKey(ev, id) {
        if (ev.key === "Enter" || ev.key === " ") {
            ev.preventDefault();
            this.selectDevice(id);
        }
    }

    async setRange(hours) {
        this.state.hours = hours;
        this.leaveReplay();
        this.state.timeline = null;
        await this.loadSelected();
        await this.loadTimeline();
    }

    onReplayInput(ev) {
        const index = parseInt(ev.target.value, 10);
        if (!this.state.timeline || index >= this.state.timeline.ticks.length) {
            this.leaveReplay();
        } else {
            this.enterReplay(index);
        }
    }

    stepReplay(delta) {
        if (!this.state.timeline) {
            return;
        }
        const count = this.state.timeline.ticks.length;
        const current = this.inReplay ? this.state.replayIndex : count;
        const next = Math.max(0, Math.min(count, current + delta));
        if (next >= count) {
            this.leaveReplay();
        } else {
            this.enterReplay(next);
        }
    }

    enterReplay(index) {
        this.state.replayIndex = Math.max(0, index);
        if (LIVE_ONLY_MODES.includes(this.state.mapMode)) {
            this.state.mapMode = "state";
        }
        if (LIVE_ONLY_FILTERS.includes(this.state.filter)) {
            this.state.filter = "all";
        }
        this.renderMarkers();
        this.renderChart();
    }

    leaveReplay() {
        if (this.state.replayIndex === null) {
            return;
        }
        this.state.replayIndex = null;
        this.renderMarkers();
        this.renderChart();
        this.refresh();
    }

    openRecord(model, id) {
        this.actionService.doAction({
            type: "ir.actions.act_window", res_model: model, res_id: id, views: [[false, "form"]], target: "current",
        });
    }

    openList(model, name, domain) {
        this.actionService.doAction({
            type: "ir.actions.act_window", name, res_model: model, domain,
            views: [[false, "list"], [false, "form"]], target: "current",
        });
    }

    openDevice() {
        this.openRecord(DEVICE_MODEL, this.state.selectedId);
    }

    openEvents() {
        const d = this.selected;
        this.openList("water.level.event", `水位事件：${d ? d.name : ""}`, [["device_id", "=", this.state.selectedId]]);
    }

    openReadings() {
        const d = this.selected;
        this.openList(READING_MODEL, `水位紀錄：${d ? d.name : ""}`, [["device_id", "=", this.state.selectedId]]);
    }

    // ==================== 地圖 ====================

    initMap() {
        const el = this.mapRef.el;
        if (!el || !window.L) {
            return;
        }
        const L = window.L;
        this.map = L.map(el, { zoomControl: false });
        L.control.zoom({ position: "topleft" }).addTo(this.map);
        const tileUrl = session["leaflet.tile_url"] || OSM_TILE_URL;
        const attribution = session["leaflet.copyright"] || OSM_ATTRIBUTION;
        let loaded = 0;
        this.tiles = L.tileLayer(tileUrl, { attribution, maxZoom: MAX_ZOOM, referrerPolicy: TILE_REFERRER_POLICY })
            .addTo(this.map);
        this.tiles.on("tileload", () => { loaded += 1; });
        this.tiles.on("tileerror", () => {
            if (loaded || this.state.tileFallback || !this.map) {
                return;
            }
            this.state.tileFallback = true;
            this.map.removeLayer(this.tiles);
            this.tiles = L.tileLayer(FALLBACK_TILE_URL, {
                attribution: FALLBACK_ATTRIBUTION, subdomains: "abcd", maxZoom: MAX_ZOOM, referrerPolicy: TILE_REFERRER_POLICY,
            }).addTo(this.map);
        });
        this.renderMarkers(true);
        setTimeout(() => this.map && this.map.invalidateSize(), 0);
    }

    markerIcon(item) {
        const view = markerView(item, this.state.mapMode, item.id === this.state.selectedId);
        const w = view.wide ? MARKER_PILL_W : MARKER_DOT_PX;
        const h = view.wide ? MARKER_PILL_H : MARKER_DOT_PX;
        const node = document.createElement("div");
        node.className = `o_wl_mk is-${view.tone}${view.wide ? " is-wide" : ""}${view.selected ? " is-active" : ""}`;
        node.textContent = view.text;   // 標籤走 textContent，不拼 HTML
        return window.L.divIcon({ className: "", html: node.outerHTML, iconSize: [w, h], iconAnchor: [w / 2, h / 2],
                                  popupAnchor: [0, -h / 2] });
    }

    popupNode(item) {
        const box = document.createElement("div");
        box.className = "o_wl_popup";
        const add = (k, v) => {
            const row = document.createElement("div");
            row.className = "o_wl_popup_row";
            const ks = document.createElement("span");
            ks.className = "text-muted";
            ks.textContent = k;
            const vs = document.createElement("b");
            vs.textContent = v;
            row.append(ks, vs);
            box.appendChild(row);
        };
        const title = document.createElement("div");
        title.className = "o_wl_popup_name";
        title.textContent = item.name;
        box.appendChild(title);
        add("場域", item.site[1] || "—");
        add("水位", `${this.fmtValue(item.value)} m`);
        add("狀態", this.stateLabel(item));
        add("距警戒", item.margin ? fmtMargin(item.margin).replace(/^距/, "") : "—");
        if (item.replay) {
            add("時間", this.replayLabel);
        } else {
            if (item.thermal) {
                add("設備溫度", THERMAL_LABEL[this.thermalKey(item)]);
            }
            if (item.pumps) {
                add("抽水機", this.pumpText(item));
            }
            add("更新", item.last_seen);
        }
        return box;
    }

    openPopup(id) {
        const marker = this.markers[id];
        const item = this.scopedItems.find((d) => d.id === id);
        if (!marker || !item) {
            return;
        }
        this.popupId = id;
        marker.unbindPopup();
        marker.bindPopup(this.popupNode(item), { className: "o_wl_popup_wrap" });
        marker.openPopup();
    }

    /** 重畫標記。fit＝要不要重新取景（換場域、第一次畫）。 */
    renderMarkers(fit = false) {
        if (!this.map) {
            return;
        }
        const L = window.L;
        const items = this.scopedItems;
        const visibleIds = new Set(items.filter((d) => matchesFilter(d, this.state.filter)).map((d) => d.id));
        const bounds = [];
        for (const item of this.state.devices) {
            let marker = this.markers[item.id];
            if (!item.latitude || !item.longitude) {
                continue;
            }
            const shown = items.find((d) => d.id === item.id);
            if (!marker) {
                marker = L.marker([item.latitude, item.longitude], { icon: this.markerIcon(shown || item) });
                marker.on("click", () => this.selectDevice(item.id, true));
                marker.on("popupclose", () => { if (this.popupId === item.id) { this.popupId = null; } });
                this.markers[item.id] = marker;
            }
            if (shown) {
                marker.setIcon(this.markerIcon(shown));
            }
            const visible = Boolean(shown) && visibleIds.has(item.id);
            if (visible && !this.map.hasLayer(marker)) {
                marker.addTo(this.map);
            } else if (!visible && this.map.hasLayer(marker)) {
                marker.remove();
            }
            if (visible) {
                bounds.push([item.latitude, item.longitude]);
                if (this.popupId === item.id && marker.isPopupOpen()) {
                    marker.setPopupContent(this.popupNode(shown));
                }
            }
        }
        if (fit && bounds.length) {
            if (bounds.length === 1) {
                this.map.setView(bounds[0], SINGLE_MARKER_ZOOM);
            } else {
                this.map.fitBounds(bounds, { padding: FIT_PADDING });
            }
        }
    }

    // ==================== 歷程圖 ====================

    async renderChart() {
        const canvas = this.chartRef.el;
        const series = this.state.series;
        if (!canvas || !series) {
            return;
        }
        await loadJS(CHART_LIB_URL);
        const item = this.state.devices.find((d) => d.id === this.state.selectedId);
        if (!item || !this.chartRef.el) {
            return;
        }
        const css = getComputedStyle(canvas);
        const color = (name, fallback) => css.getPropertyValue(name).trim() || fallback;
        const lines = [];
        for (const [key, cssName] of [["lv3", "--o-wl-lv3"], ["lv2", "--o-wl-lv2"], ["lv1", "--o-wl-lv1"],
                                      ["low3", "--o-wl-low3"], ["low2", "--o-wl-low2"], ["low1", "--o-wl-low1"]]) {
            if (item.levels[key]) {
                lines.push({ value: item.levels[key], color: color(cssName, "#d68b1a"), dash: LINE_DASH_LEVEL });
            }
        }
        if (item.control) {
            lines.push({ value: item.control.start, color: color("--o-wl-pump-start", "#0f8f8a"), dash: LINE_DASH_CONTROL, label: "啟動" });
            lines.push({ value: item.control.stop, color: color("--o-wl-pump-stop", "#64748b"), dash: LINE_DASH_CONTROL, label: "停止" });
        }
        const fmt = series.granularity === "day" ? "MM/dd" : (this.state.hours > RAW_HOURS_LIMIT ? "MM/dd HH:mm" : "HH:mm");
        const epochs = series.points.map((p) => p.ms);
        const self = this;
        const plugin = {
            id: "oWlLines",
            afterDatasetsDraw(chart) {
                const { ctx, chartArea, scales } = chart;
                for (const line of lines) {
                    if (line.value < scales.y.min || line.value > scales.y.max) {
                        continue;
                    }
                    const y = scales.y.getPixelForValue(line.value);
                    ctx.save();
                    ctx.strokeStyle = line.color;
                    ctx.setLineDash(line.dash);
                    ctx.lineWidth = 1.5;
                    ctx.beginPath();
                    ctx.moveTo(chartArea.left, y);
                    ctx.lineTo(chartArea.right, y);
                    ctx.stroke();
                    if (line.label) {
                        ctx.setLineDash([]);
                        ctx.fillStyle = line.color;
                        ctx.font = "700 10px sans-serif";
                        ctx.textAlign = "right";
                        ctx.fillText(line.label, chartArea.right - 4, y - 3);
                    }
                    ctx.restore();
                }
                // 回看到哪一格：畫一條直線
                if (self.inReplay) {
                    const idx = indexAtOrAfter(epochs, self.state.timeline.epochs[self.state.replayIndex]);
                    if (idx >= 0) {
                        const x = scales.x.getPixelForValue(idx);
                        ctx.save();
                        ctx.strokeStyle = color("--o-wl-brand", "#769FCD");
                        ctx.setLineDash(LINE_DASH_REPLAY);
                        ctx.lineWidth = 1.5;
                        ctx.beginPath();
                        ctx.moveTo(x, chartArea.top);
                        ctx.lineTo(x, chartArea.bottom);
                        ctx.stroke();
                        ctx.restore();
                    }
                }
            },
        };
        const data = {
            labels: series.points.map((p) => DateTime.fromMillis(p.ms).toFormat(fmt)),
            datasets: [{
                data: series.points.map((p) => p.value),
                borderColor: color("--o-wl-water", "#769FCD"),
                backgroundColor: "rgba(118,159,205,.14)",
                borderWidth: 2, tension: 0.3, pointRadius: 0, fill: true,
            }],
        };
        if (this.chart) {
            this.chart.destroy();
        }
        this.chart = new window.Chart(canvas, {
            type: "line",
            data,
            options: {
                responsive: true, maintainAspectRatio: false, animation: false,
                interaction: { intersect: false, mode: "index" },
                plugins: { legend: { display: false } },
                scales: {
                    x: { grid: { display: false }, ticks: { maxTicksLimit: 6 } },
                    y: { title: { display: true, text: "水位 (m)" } },
                },
            },
            plugins: [plugin],
        });
    }

    get chartNote() {
        const s = this.state.series;
        if (!s) {
            return "";
        }
        if (s.granularity === "raw") {
            return "每筆原始資料";
        }
        return s.granularity === "day" ? "每日最高水位" : "每小時最高水位";
    }
}

registry.category("actions").add("wl_overview", WaterLevelOverview);
