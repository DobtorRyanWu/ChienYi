/** @odoo-module **/
/**
 * 客戶使用度（第 D 段）：每個客戶站近 7 天有沒有在用。
 *
 * 一站一列、三個數（有在用的人、日誌填寫率、上傳照片），每個數下面寫上週多少、再畫近 4 週每天的小折線。
 * 只算客戶自己的人（千溢的管理員、代操作員、控台讀取帳號不算），由客戶站自己算好，NAS 每天 18:30 拉回來。
 * 資料一次從 console.tenant.get_usage_board() 拿（照看的人自己的權限讀）。
 */
import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Layout } from "@web/search/layout";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const SPARK_WIDTH = 120;          // 小折線的 viewBox 寬
const SPARK_HEIGHT = 28;          // 小折線的 viewBox 高
const SPARK_PAD = 3;              // 上下留白（線不要貼邊）
const SPARK_MIN_POINTS = 2;       // 少於兩天畫不出線
const STATE_OK = "ok";
const STATE_FAILED = "failed";
const STATE_NEVER = "never";

export class UsageBoard extends Component {
    static template = "construction_console.UsageBoard";
    static components = { Layout };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.state = useState({ data: null });
        onWillStart(async () => {
            this.state.data = await this.orm.call("console.tenant", "get_usage_board", []);
        });
    }

    get data() {
        return this.state.data;
    }

    get metrics() {
        return [
            { key: "active_users", label: _t("有在用的人"), unit: _t(" 人") },
            { key: "log_rate", label: _t("日誌填寫率"), unit: "%" },
            { key: "photo_count", label: _t("上傳照片"), unit: _t(" 張") },
        ];
    }

    // ── 狀態 ─────────────────────────────────────────────────────────────
    stateLevel(row) {
        if (row.state === STATE_FAILED) {
            return "danger";
        }
        if (row.state === STATE_OK) {
            return "ok";
        }
        return row.state === STATE_NEVER ? "muted" : "warning";
    }

    markCell(row) {
        return { level: this.stateLevel(row) };
    }

    stateText(row) {
        if (row.state === STATE_NEVER) {
            return _t("還沒量到");
        }
        if (row.state === STATE_FAILED) {
            return row.has_data ? _t("量不到（下面是上次量到的）") : _t("量不到");
        }
        return _t("%(state)s，%(time)s 量", { state: row.state_label, time: row.computed_at });
    }

    // ── 數字 ─────────────────────────────────────────────────────────────
    valueText(row, metric) {
        const value = row[metric.key];
        if (!row.has_data) {
            return "—";
        }
        return value === null || value === undefined ? "—" : `${value}${metric.unit}`;
    }

    detailText(row, metric) {
        if (!row.has_data) {
            return "";
        }
        if (metric.key === "active_users") {
            return _t("其中登入 %s 人", row.login_users);
        }
        if (metric.key === "log_rate") {
            return row.log_workdays
                ? _t("%(filled)s／%(days)s 個工作天", { filled: row.log_filled, days: row.log_workdays })
                : _t("沒有施工中的工程");
        }
        return "";
    }

    /** 跟上週比：{text, dir}；沒有上週回 null。 */
    compare(row, metric) {
        const previous = row.previous;
        if (!row.has_data || !previous) {
            return null;
        }
        const now = row[metric.key];
        const before = previous[metric.key];
        const beforeText = before === null ? "—" : `${before}${metric.unit}`;
        if (now === null || before === null || now === before) {
            return { text: _t("上週 %s", beforeText), dir: "same" };
        }
        const diff = now - before;
        const sign = diff > 0 ? "+" : "−";
        const unit = metric.key === "log_rate" ? _t(" 個百分點") : metric.unit;
        return { text: _t("上週 %(before)s，%(sign)s%(diff)s%(unit)s", {
            before: beforeText, sign, diff: Math.abs(diff), unit }), dir: diff > 0 ? "up" : "down" };
    }

    // ── 小折線 ───────────────────────────────────────────────────────────
    sparkPoints(row, metric) {
        const values = row.trend.map((day) => day[metric.key]);
        const known = values.filter((value) => value !== null && value !== undefined);
        if (known.length < SPARK_MIN_POINTS) {
            return "";
        }
        const top = Math.max(...known);
        const bottom = Math.min(...known);
        const span = top - bottom || 1;
        const step = values.length > 1 ? SPARK_WIDTH / (values.length - 1) : 0;
        const points = [];
        values.forEach((value, index) => {
            if (value === null || value === undefined) {
                return;
            }
            const y = SPARK_HEIGHT - SPARK_PAD - ((value - bottom) / span) * (SPARK_HEIGHT - 2 * SPARK_PAD);
            points.push(`${(index * step).toFixed(1)},${y.toFixed(1)}`);
        });
        return points.join(" ");
    }

    sparkTitle(row, metric) {
        if (!row.trend.length) {
            return "";
        }
        return _t("%(label)s：%(first)s 到 %(last)s 每天的近 7 天數字", {
            label: metric.label, first: row.trend[0].day.slice(5), last: row.trend.at(-1).day.slice(5) });
    }

    get sparkBox() {
        return `0 0 ${SPARK_WIDTH} ${SPARK_HEIGHT}`;
    }

    get excludedTotal() {
        return this.data.rows.reduce((sum, row) => sum + (row.has_data ? row.excluded_users : 0), 0);
    }
}

registry.category("actions").add("construction_console.usage_board", UsageBoard);
