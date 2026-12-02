/** @odoo-module **/

import { Component, onWillStart, useRef, onWillUnmount, useState, onPatched } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { loadJS } from "@web/core/assets";
import { TimelineChart } from "../timeline_chart/timeline_chart";
import { ZOOM_MONTH, dayOf, formatDate } from "../timeline_chart/timeline_utils";

// 進度表的兩種看法（使用者 2026-12-01：進度表以曲線為主，可以切換成橫條）
const VIEW_CURVE = "curve";
const VIEW_BARS = "bars";
// 橫條的顏色照區間的狀態（get_progress_bar_data 的 status）；狀態文字一定同時寫在名稱旁與提示框
const BAR_STATUS_KIND = { delayed: "critical", ahead: "good", on_track: "good", future: "neutral" };
const BAR_KIND_CHANGE = "extension";
const BAR_LEGEND = [
    { kind: "good", label: "正常或超前" },
    { kind: "critical", label: "落後" },
    { kind: "neutral", label: "還沒開始" },
    { kind: BAR_KIND_CHANGE, label: "契約變更日", marker: true },
];
const BARS_FAILED_MESSAGE = "載入進度表區間失敗";
const PERCENT_DIGITS = 2;

const percent = (value) => `${Number(value).toFixed(PERCENT_DIGITS)}%`;
const signedPercent = (value) => `${value > 0 ? "+" : ""}${percent(value)}`;

/** get_progress_bar_data 的結果 → 時程元件的列：一個區間一列（數字都是後端給的，這裡只排版） */
export function shapeProgressBarRows(data) {
    const changeDays = (data.change_days || []).map((iso) => ({ iso, day: dayOf(iso) }));
    return data.lines.map((line, index) => {
        const span = `${formatDate(line.date_start)}～${formatDate(line.date_end)}`;
        const started = line.cum_actual !== null;
        const tipLines = [["期間", span], ["這一段預定", percent(line.planned)], ["期末累計預定", percent(line.cum_planned)]];
        // 名稱下面那一行只放「計畫」的兩個數字（名稱欄不寬）；實際與進度差寫在橫條旁、徽章與提示框
        const parts = [`這一段預定 ${percent(line.planned)}`, `期末累計 ${percent(line.cum_planned)}`];
        if (started) {
            tipLines.push([`累計實際（到 ${formatDate(line.as_of)}）`, percent(line.cum_actual)]);
            tipLines.push(["進度差", `${signedPercent(line.variance)}（${line.status_label}）`]);
        }
        const kind = BAR_STATUS_KIND[line.status] || "neutral";
        const start = dayOf(line.date_start);
        const end = dayOf(line.date_end);
        return {
            id: `line-${line.id}`,
            label: `${index + 1}. ${span}`,
            sublabel: parts.join("｜"),
            badge: { text: line.current ? `${line.status_label}（今天在這一段）` : line.status_label, tone: kind },
            bars: [{
                key: "line",
                start: line.date_start,
                end: line.date_end,
                kind,
                label: started ? `實際 ${percent(line.cum_actual)}／預定 ${percent(line.cum_planned_as_of)}` : `預定 ${percent(line.cum_planned)}`,
                tip: { title: `第 ${index + 1} 個區間`, lines: tipLines },
            }],
            markers: changeDays
                .filter((change) => change.day >= start && change.day <= end)
                .map((change) => ({
                    key: `change-${change.iso}`,
                    date: change.iso,
                    kind: BAR_KIND_CHANGE,
                    tip: { title: "契約變更（新版進度表生效）", lines: [["日期", formatDate(change.iso)]] },
                })),
        };
    });
}

export class ProgressDashboard extends Component {
    static template = "construction_progress.ProgressDashboard";
    static props = ["*"];
    static components = { TimelineChart };

    setup() {
        this.orm = useService("orm");
        this.chartRef = useRef("chart");
        this.chart = null;
        this._pendingChartData = null;
        // 曲線｜橫條：預設曲線；橫條的資料第一次切過去才讀
        this._pendingChartResize = false;
        this.VIEW = { curve: VIEW_CURVE, bars: VIEW_BARS };
        this.barLegend = BAR_LEGEND;
        this.barZoom = ZOOM_MONTH;
        this.bars = useState({ loading: false, loaded: false, error: false, rows: [], today: false, focus: false });

        this.state = useState({
            projects: [],
            selectedProjectId: null,
            loading: false,
            chartLoading: false,
            noData: false,
            error: null,
            viewMode: VIEW_CURVE,
            // 儀表板資料
            dashboardData: null,
            dashboardLoading: false,
        });

        onWillStart(async () => {
            // 載入 Chart.js 及相關外掛
            await loadJS("/web/static/lib/Chart/Chart.js");
            await loadJS("/construction_supervision_base/static/lib/chartjs_plugins/chartjs-adapter-date-fns.bundle.min.js");
            await loadJS("/construction_supervision_base/static/lib/chartjs_plugins/chartjs-plugin-annotation.min.js");
            await loadJS("/construction_supervision_base/static/lib/chartjs_plugins/hammer.min.js");
            await loadJS("/construction_supervision_base/static/lib/chartjs_plugins/chartjs-plugin-zoom.min.js");

            // 載入有進度表的工程列表
            await this.loadProjects();
        });

        // DOM 更新後繪製圖表
        onPatched(() => {
            if (this._pendingChartData) {
                const data = this._pendingChartData;
                this._pendingChartData = null;
                this.drawChart(data);
            }
            // 從橫條切回曲線：畫布剛剛是藏起來的（量到 0 寬），重新量一次
            if (this._pendingChartResize) {
                this._pendingChartResize = false;
                if (this.chart) {
                    this.chart.resize();
                }
            }
        });

        onWillUnmount(() => {
            if (this.chart) {
                this.chart.destroy();
            }
        });
    }

    async loadProjects() {
        this.state.loading = true;
        try {
            // 查找所有有進度表的工程案件
            const schedules = await this.orm.searchRead(
                "progress.schedule",
                [],
                ["project_id"],
                { order: "project_id" }
            );

            // 取得不重複的工程 ID
            const projectIdSet = new Set();
            const projectList = [];
            for (const s of schedules) {
                if (s.project_id && !projectIdSet.has(s.project_id[0])) {
                    projectIdSet.add(s.project_id[0]);
                    projectList.push({
                        id: s.project_id[0],
                        name: s.project_id[1],
                    });
                }
            }

            this.state.projects = projectList;
        } catch (error) {
            console.error("Failed to load projects:", error);
            this.state.error = "載入工程列表失敗";
        } finally {
            this.state.loading = false;
        }
    }

    async onProjectChange(ev) {
        const projectId = parseInt(ev.target.value);
        if (!projectId) {
            this.state.selectedProjectId = null;
            this.state.noData = false;
            this.state.dashboardData = null;
            this.resetBars();
            if (this.chart) {
                this.chart.destroy();
                this.chart = null;
            }
            return;
        }

        this.state.selectedProjectId = projectId;
        this.resetBars();
        // 並行載入圖表與儀表板資料
        await Promise.all([
            this.loadChart(projectId),
            this.loadDashboardData(projectId),
            // 正在看橫條時換工程：橫條也跟著換
            this.state.viewMode === VIEW_BARS ? this.loadBars(projectId) : Promise.resolve(),
        ]);
    }

    // ── 曲線｜橫條 ──────────────────────────────────────────────────────
    resetBars() {
        this.bars.loaded = false;
        this.bars.error = false;
        this.bars.rows = [];
    }

    async setViewMode(mode) {
        if (mode === this.state.viewMode) {
            return;
        }
        this.state.viewMode = mode;
        if (mode === VIEW_CURVE) {
            this._pendingChartResize = true;
        } else if (!this.bars.loaded && this.state.selectedProjectId) {
            await this.loadBars(this.state.selectedProjectId);
        }
    }

    async loadBars(projectId) {
        this.bars.loading = true;
        this.bars.error = false;
        try {
            const data = await this.orm.call("project.project", "get_progress_bar_data", [projectId]);
            // 等資料的時候使用者可能已經換到別的工程：舊的結果不要蓋上去
            if (projectId !== this.state.selectedProjectId) {
                return;
            }
            this.bars.rows = shapeProgressBarRows(data);
            this.bars.today = data.today;
            // 今天不在進度表的期間裡（早就做完、或還沒開始）：一開始先看第一個區間，不然畫面上一條橫條都沒有
            const first = data.lines[0];
            const last = data.lines[data.lines.length - 1];
            const outside = first && (dayOf(data.today) < dayOf(first.date_start) || dayOf(data.today) > dayOf(last.date_end));
            this.bars.focus = outside ? first.date_start : false;
            this.bars.loaded = true;
        } catch (error) {
            console.error("Failed to load progress bar data:", error);
            this.bars.error = BARS_FAILED_MESSAGE;
        } finally {
            this.bars.loading = false;
        }
    }

    async loadDashboardData(projectId) {
        this.state.dashboardLoading = true;
        try {
            const data = await this.orm.call(
                "project.project",
                "get_project_dashboard_data",
                [projectId]
            );
            this.state.dashboardData = data;
        } catch (error) {
            console.error("Failed to load dashboard data:", error);
            this.state.dashboardData = null;
        } finally {
            this.state.dashboardLoading = false;
        }
    }

    // === 格式化輔助方法 ===

    formatCurrency(value) {
        if (value === null || value === undefined) return '-';
        if (value >= 100000000) {
            return (value / 100000000).toFixed(2) + ' 億';
        }
        if (value >= 10000) {
            return (value / 10000).toFixed(1) + ' 萬';
        }
        return value.toLocaleString();
    }

    formatPercent(value) {
        if (value === null || value === undefined) return '-';
        return value.toFixed(2) + '%';
    }

    getVarianceClass() {
        const ds = this.state.dashboardData;
        if (!ds || !ds.progress_summary) return '';
        const status = ds.progress_summary.variance_status;
        if (status === 'ahead') return 'text-success';
        if (status === 'delayed') return 'text-danger';
        return 'text-warning';
    }

    getVarianceBorderClass() {
        const ds = this.state.dashboardData;
        if (!ds || !ds.progress_summary) return '';
        const status = ds.progress_summary.variance_status;
        if (status === 'ahead') return 'border-success';
        if (status === 'delayed') return 'border-danger';
        return 'border-warning';
    }

    async loadChart(projectId) {
        this.state.chartLoading = true;
        this.state.noData = false;
        this.state.error = null;

        if (this.chart) {
            this.chart.destroy();
            this.chart = null;
        }

        try {
            const data = await this.orm.call(
                "project.project",
                "get_progress_chart_data",
                [projectId]
            );

            if (!data.dates || data.dates.length === 0) {
                this.state.noData = true;
                this.state.chartLoading = false;
                return;
            }

            // 先更新狀態讓 canvas 顯示出來，再透過 onPatched 繪圖
            this._pendingChartData = data;
            this.state.chartLoading = false;
        } catch (error) {
            console.error("Failed to load chart data:", error);
            this.state.error = "載入圖表資料失敗";
            this.state.chartLoading = false;
        }
    }

    resetZoom() {
        if (this.chart) {
            this.chart.resetZoom();
        }
    }

    drawChart(data) {
        const canvasEl = this.chartRef.el;
        if (!canvasEl) {
            console.error("Canvas element not found");
            return;
        }

        const ctx = canvasEl.getContext("2d");

        // === 準備標註 ===
        const annotations = {};

        // 1. 今日標記線（2026-11-27：已完工不畫；時間軸範圍由伺服器給 axis_start／axis_end，今日線不再把軸撐開）
        if (data.today && data.show_today !== false) {
            annotations.todayLine = {
                type: "line",
                xMin: data.today,
                xMax: data.today,
                borderColor: "#F39C12",
                borderWidth: 2,
                borderDash: [5, 5],
                label: {
                    display: true,
                    content: "今日",
                    position: "start",
                    backgroundColor: "#F39C12",
                    color: "#fff",
                    font: {
                        size: 11,
                    },
                },
            };
        }

        // 2. 契約變更標記線（版本變更點）
        if (data.version_changes && data.version_changes.length > 0) {
            data.version_changes.forEach((change, index) => {
                if (!change.date) return;

                let labelContent = `v${change.version}`;

                annotations[`versionChange${index}`] = {
                    type: "line",
                    xMin: change.date,
                    xMax: change.date,
                    borderColor: "#9B59B6",
                    borderWidth: 2,
                    borderDash: [10, 5],
                    label: {
                        display: true,
                        content: labelContent,
                        position: "end",
                        backgroundColor: "#9B59B6",
                        color: "#fff",
                        font: {
                            size: 10,
                            weight: "bold",
                        },
                        padding: 4,
                    },
                };
            });
        }

        if (this.chart) {
            this.chart.destroy();
        }

        // 將數據轉換為 {x, y} 格式（供時間軸使用）
        const plannedData = data.dates.map((date, i) => ({
            x: date,
            y: data.planned[i],
        }));
        // 實際進度線只畫累計有變的日子（actual_points，其他是 null），點跟點連直線（2026-11-27）；
        // 提示框照每一天的值（data.actual，跟首頁、日報同一個數字）
        const actualSeries = data.actual_points && data.actual_points.length ? data.actual_points : data.actual;
        const actualData = data.dates.map((date, i) => ({
            x: date,
            y: actualSeries[i],
        }));

        this.chart = new Chart(ctx, {
            type: "line",
            data: {
                datasets: [
                    {
                        label: "累計預定進度 (%)",
                        data: plannedData,
                        borderColor: "#00A7E1",
                        backgroundColor: "rgba(0, 167, 225, 0.1)",
                        borderWidth: 3,
                        pointRadius: function(context) {
                            const index = context.dataIndex;
                            const type = data.point_types ? data.point_types[index] : 'normal';
                            return type === 'key' ? 4 : 0;
                        },
                        pointHoverRadius: 6,
                        tension: 0.1,
                        fill: false,
                    },
                    {
                        label: "累計實際進度 (%)",
                        data: actualData,
                        borderColor: "#E74C3C",
                        backgroundColor: "rgba(231, 76, 60, 0.1)",
                        borderWidth: 3,
                        pointRadius: function(context) {
                            const index = context.dataIndex;
                            const type = data.point_types ? data.point_types[index] : 'normal';
                            return type === 'key' ? 4 : 0;
                        },
                        pointHoverRadius: 6,
                        tension: 0,
                        spanGaps: true,
                        fill: false,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: true,
                aspectRatio: 2.0,
                plugins: {
                    title: {
                        display: true,
                        text: "工程進度曲線圖",
                        font: {
                            size: 18,
                            weight: "bold",
                        },
                        padding: {
                            top: 10,
                            bottom: 20,
                        },
                    },
                    legend: {
                        display: true,
                        position: "top",
                        labels: {
                            usePointStyle: true,
                            padding: 15,
                            font: {
                                size: 13,
                            },
                        },
                    },
                    tooltip: {
                        mode: "index",
                        intersect: false,
                        callbacks: {
                            label: function (context) {
                                let label = context.dataset.label || "";
                                if (label) {
                                    label += ": ";
                                }
                                // 今天之後的實際進度是 null，不顯示數值
                                if (context.parsed.y === null || Number.isNaN(context.parsed.y)) {
                                    return label + "-";
                                }
                                label += context.parsed.y.toFixed(2) + "%";
                                return label;
                            },
                            afterBody: function (context) {
                                const rawX = context[0].raw?.x || context[0].label;
                                let dateStr = rawX;
                                if (typeof rawX === 'number') {
                                    dateStr = new Date(rawX).toISOString().split('T')[0];
                                }

                                const versionChange = data.version_changes?.find(
                                    change => change.date === dateStr
                                );

                                // 這一天不是實際進度線上的點 → 提示框補上這一天的累計實際（沿用最後一次的數字）
                                const extra = [];
                                const idx = context[0].dataIndex;
                                const hasActual = context.some(item => item.datasetIndex === 1);
                                if (!hasActual && data.actual && data.actual[idx] !== null && data.actual[idx] !== undefined) {
                                    extra.push(`累計實際進度 (%): ${Number(data.actual[idx]).toFixed(2)}%`);
                                }

                                if (versionChange) {
                                    const info = [
                                        '',
                                        `📋 進度表版本 v${versionChange.version}`,
                                        versionChange.reason || '',
                                    ];

                                    if (versionChange.change_orders?.length > 0) {
                                        info.push(`契約變更：${versionChange.change_orders.join(', ')}`);
                                    }

                                    return extra.concat(info);
                                }
                                return extra;
                            },
                        },
                    },
                    annotation: Object.keys(annotations).length > 0 ? {
                        annotations: annotations,
                    } : undefined,
                    zoom: {
                        zoom: {
                            wheel: {
                                enabled: true,
                                speed: 0.1,
                            },
                            pinch: {
                                enabled: true,
                            },
                            mode: 'x',
                        },
                        pan: {
                            enabled: true,
                            mode: 'x',
                            modifierKey: null,
                        },
                        limits: {
                            x: {
                                min: 'original',
                                max: 'original',
                            },
                        },
                    },
                },
                scales: {
                    x: {
                        type: 'time',
                        min: data.axis_start || undefined,
                        max: data.axis_end || undefined,
                        display: true,
                        title: {
                            display: true,
                            text: "時間 (日期)",
                            font: {
                                size: 14,
                                weight: "bold",
                            },
                        },
                        time: {
                            unit: 'day',
                            displayFormats: {
                                day: 'yyyy-MM-dd',
                            },
                            tooltipFormat: 'yyyy-MM-dd',
                        },
                        ticks: {
                            maxRotation: 45,
                            minRotation: 45,
                            font: {
                                size: 11,
                            },
                            autoSkip: true,
                            maxTicksLimit: 20,
                        },
                        grid: {
                            color: "rgba(0, 0, 0, 0.05)",
                        },
                    },
                    y: {
                        display: true,
                        title: {
                            display: true,
                            text: "進度 (%)",
                            font: {
                                size: 14,
                                weight: "bold",
                            },
                        },
                        // 不設固定 min/max：實際進度可為負（施工日誌負修正）或超界，
                        // 交給 Chart.js 依資料自動縮放，避免負值被截在 0。
                        ticks: {
                            callback: function (value) {
                                return value + "%";
                            },
                            font: {
                                size: 11,
                            },
                        },
                        grid: {
                            color: "rgba(0, 0, 0, 0.1)",
                        },
                    },
                },
                interaction: {
                    mode: "nearest",
                    axis: "x",
                    intersect: false,
                },
            },
        });
    }
}

registry.category("actions").add("progress_chart_dashboard", ProgressDashboard);
