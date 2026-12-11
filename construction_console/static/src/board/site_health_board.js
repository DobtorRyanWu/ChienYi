/** @odoo-module **/
/**
 * 站台健康頁：同一份燈號，三種長相（檢查表／待處理／站卡），用控制列右邊的切換鈕換；第四顆鈕開原本的清單。
 *
 * 資料一次從 console.site.get_board() 拿（照看的人自己的權限讀）；點任何一格都呼叫模型上現成的
 * action_open_<類別>，開出來的明細跟清單、表單點進去的完全一樣。燈號由 NAS 上的工具判，這裡只負責顯示。
 */
import { Component, onWillStart, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Layout } from "@web/search/layout";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const STORAGE_KEY = "construction_console.site_health_view";   // 記住上次看哪一種（存在這台瀏覽器）
const DEFAULT_VIEW = "sheet";
const SITE_LIST_ACTION = "construction_console.action_console_site";
const MEASURE_ACTION = "construction_console.action_console_measure_source";
const HOST_KIND = "host";
const TEMPLATE_KIND = "template";

const ICONS = {
    web: "fa-globe",
    version: "fa-code-fork",
    data: "fa-exchange",
    key: "fa-key",
    project: "fa-building-o",
    backup: "fa-archive",
    cert: "fa-lock",
    cron: "fa-clock-o",
    error: "fa-bug",
    disk: "fa-hdd-o",
    database: "fa-database",
};
const STAMP_ANGLES = [-9, -5, -12, -4, -8, -6];        // 判定章蓋歪一點（照列輪流），看起來像手蓋的
const QUIET_OK_VALUES = new Set(["正常", "一致"]);      // 檢查表裡綠燈寫這兩個字的不寫（○ 就夠了）
const NOT_APPLICABLE = "不適用";
const PERCENT_RE = /(\d+(?:\.\d+)?)\s*%/;

export class SiteHealthBoard extends Component {
    static template = "construction_console.SiteHealthBoard";
    static components = { Layout };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.views = [
            { key: "sheet", label: _t("檢查表"), icon: "fa fa-table" },
            { key: "triage", label: _t("待處理"), icon: "fa fa-tasks" },
            { key: "cards", label: _t("站卡"), icon: "fa fa-th-large" },
        ];
        const saved = browser.localStorage.getItem(STORAGE_KEY);
        this.state = useState({
            view: this.views.some((view) => view.key === saved) ? saved : DEFAULT_VIEW,
            board: null,
        });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.board = await this.orm.call("console.site", "get_board", []);
    }

    get board() {
        return this.state.board;
    }

    get isEmpty() {
        return !this.board.sites.length && !this.board.host;
    }

    // ── 切換 ───────────────────────────────────────────────────────────
    switchView(key) {
        this.state.view = key;
        browser.localStorage.setItem(STORAGE_KEY, key);
    }

    openList() {
        return this.actionService.doAction(SITE_LIST_ACTION, { viewType: "list" });
    }

    openMeasureState() {
        return this.actionService.doAction(MEASURE_ACTION);
    }

    /** 主機那兩格（磁碟、資料庫）。模板裡的箭頭函式要經過 this 呼叫，不然 hostCell 裡的 this 是 undefined。 */
    openHost(category) {
        const cell = this.hostCell(category);
        return cell ? this.openCell(this.board.host, cell) : undefined;
    }

    async openCell(site, cell) {
        const action = await this.orm.call("console.site", `action_open_${cell.category}`, [[site.id]]);
        return this.actionService.doAction(action);
    }

    // ── 顯示用的小工具 ─────────────────────────────────────────────────
    icon(category) {
        return `fa ${ICONS[category] || "fa-circle-o"}`;
    }

    isTemplate(site) {
        return site.kind === TEMPLATE_KIND;
    }

    /** 一行說明：有明細就寫第一筆（多筆加「共 N 筆」），沒有明細才寫燈號說明。12-11 使用者選的：明細比規則文字有用。 */
    detail(cell) {
        if (cell.first_finding) {
            return cell.finding_count > 1
                ? _t("%(first)s（共 %(count)s 筆）", { first: cell.first_finding, count: cell.finding_count })
                : cell.first_finding;
        }
        return cell.note;
    }

    cellTitle(site, cell) {
        const detail = this.detail(cell);
        const streak = this.streakText(cell);
        return `${site.name}：${cell.label} ${cell.value}${streak ? ` ${streak}` : ""}${detail ? `（${detail}）` : ""}`;
    }

    /** 黃、紅燈連續亮了幾天（第 C 段；每天的紀錄算出來的，中間有一天沒量到就從 1 重算）。 */
    streakText(cell) {
        return cell.streak_days ? _t("第 %s 天", cell.streak_days) : "";
    }

    hostGrowth() {
        return this.board.host ? this.board.host.growth_text : "";
    }

    sheetText(site, cell) {
        if (cell.level === "ok" && QUIET_OK_VALUES.has(cell.value)) {
            return "";
        }
        if (this.isTemplate(site) && cell.value === NOT_APPLICABLE) {
            return "";
        }
        return cell.value;
    }

    stampText(site) {
        return { danger: _t("異常"), warning: _t("注意"), ok: _t("正常") }[site.overall_level] || site.overall_value;
    }

    stampStyle(index) {
        return `transform: rotate(${STAMP_ANGLES[index % STAMP_ANGLES.length]}deg)`;
    }

    stampNote(site) {
        return site.overall_level === "ok" ? _t("全部正常") : site.overall_level === "muted" ? "" : site.overall_value;
    }

    hostCell(category) {
        return this.board.host ? this.board.host.lights.find((cell) => cell.category === category) : null;
    }

    hostLevel(category) {
        const cell = this.hostCell(category);
        return cell ? cell.level : "muted";
    }

    hostValue(category) {
        const cell = this.hostCell(category);
        return cell ? cell.value : "—";
    }

    get diskPercent() {
        const match = PERCENT_RE.exec(this.hostValue("disk"));
        return match ? Math.min(100, Number(match[1])) : null;
    }

    get legend() {
        return [
            { level: "ok", text: _t("正常") },
            { level: "warning", text: _t("注意") },
            { level: "danger", text: _t("異常") },
            { level: "muted", text: _t("不量或不適用") },
        ];
    }

    get siteCounts() {
        const counts = this.board.counts;
        const parts = [
            { level: "danger", text: _t("異常 %s 站", counts.danger) },
            { level: "warning", text: _t("注意 %s 站", counts.warning) },
            { level: "ok", text: _t("正常 %s 站", counts.ok) },
        ];
        if (counts.muted) {
            parts.push({ level: "muted", text: _t("未量或過時 %s 站", counts.muted) });
        }
        return parts;
    }

    /** 待處理：異常一組、注意一組；主機排在最前面，接著照站台順序、類別順序。 */
    get problemGroups() {
        const rows = (this.board.host ? [this.board.host] : []).concat(this.board.sites);
        const groups = [
            { level: "danger", title: _t("異常"), hint: _t("先處理"), items: [] },
            { level: "warning", title: _t("注意"), hint: _t("這幾天內看一下"), items: [] },
        ];
        for (const site of rows) {
            for (const cell of site.lights) {
                const group = groups.find((g) => g.level === cell.level);
                if (group) {
                    group.items.push({ key: `${site.id}-${cell.category}`, site, cell });
                }
            }
        }
        return groups.filter((group) => group.items.length);
    }

    get problemTotal() {
        return this.problemGroups.reduce((total, group) => total + group.items.length, 0);
    }

    overallIcon(level) {
        return {
            danger: "fa fa-times-circle",
            warning: "fa fa-exclamation-triangle",
            ok: "fa fa-check-circle",
        }[level] || "fa fa-minus-circle";
    }
}

registry.category("actions").add("construction_console.site_health_board", SiteHealthBoard);
