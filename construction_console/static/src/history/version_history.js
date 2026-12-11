/** @odoo-module **/
/**
 * 換版紀錄（第 C 段，2026-12-11）：每天 18:30 量到的模組版號，跟同一站上一個有量到的那天比出來的。
 *
 * 上半：每站現在落後幾個模組（庫裡跟線上程式不一樣）、從哪天開始；下半：近 60 天每天線上程式換了哪些、哪一站升了哪些。
 * 資料一次從 console.site.day.get_version_history() 拿（照看的人自己的權限讀）。
 * 使用者 12-11 定「先每天量」：一天只看得到一次、沒有 commit 編號；之後若讓換版工具直接寫進來，這頁再加欄位。
 */
import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Layout } from "@web/search/layout";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const CHANGES_SHOWN = 10;        // 一天一站最多先列幾個模組，其餘按「還有 N 個」展開
const TEMPLATE_KIND = "template";
const MATRIX_ACTION = "construction_console.action_console_module_matrix";

export class VersionHistory extends Component {
    static template = "construction_console.VersionHistory";
    static components = { Layout };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.state = useState({ data: null, open: {} });
        onWillStart(async () => {
            this.state.data = await this.orm.call("console.site.day", "get_version_history", []);
        });
    }

    get data() {
        return this.state.data;
    }

    isTemplate(site) {
        return site.kind === TEMPLATE_KIND;
    }

    openMatrix() {
        return this.actionService.doAction(MATRIX_ACTION);
    }

    // ── 落後 ─────────────────────────────────────────────────────────────
    behindLevel(site) {
        return site.behind_count ? "warning" : "ok";
    }

    /** 給共用的記號模板（○ 跟上、△ 落後）用的格子。 */
    markCell(site) {
        return { level: this.behindLevel(site) };
    }

    behindText(site) {
        return site.behind_count ? _t("%s 個", site.behind_count) : _t("全部跟上");
    }

    sinceText(site) {
        if (!site.behind_count) {
            return "";
        }
        return site.since_before_records
            ? _t("%(day)s 紀錄開始時就落後（%(days)s 天以上）", { day: site.since.slice(5), days: site.behind_days })
            : _t("%(day)s 起，第 %(days)s 天", { day: site.since.slice(5), days: site.behind_days });
    }

    modulesText(site) {
        const names = site.behind_modules.join("、");
        return site.behind_more ? _t("%(names)s 等 %(count)s 個", { names, count: site.behind_count }) : names;
    }

    get behindTotal() {
        return this.data.sites.filter((site) => site.behind_count).length;
    }

    // ── 每天的變化 ───────────────────────────────────────────────────────
    blockKey(event, who) {
        return `${event.day}:${who}`;
    }

    shown(event, who, changes) {
        return this.state.open[this.blockKey(event, who)] ? changes : changes.slice(0, CHANGES_SHOWN);
    }

    hiddenCount(event, who, changes) {
        return this.state.open[this.blockKey(event, who)] ? 0 : Math.max(0, changes.length - CHANGES_SHOWN);
    }

    expand(event, who) {
        this.state.open[this.blockKey(event, who)] = true;
    }

    kindLabel(kind) {
        return { up: _t("升"), down: _t("降"), install: _t("新裝"), remove: _t("拿掉") }[kind];
    }

    siteSummary(block) {
        const counts = {};
        for (const change of block.changes) {
            counts[change.kind] = (counts[change.kind] || 0) + 1;
        }
        return ["up", "install", "down", "remove"]
            .filter((kind) => counts[kind])
            .map((kind) => _t("%(kind)s %(count)s 個", { kind: this.kindLabel(kind), count: counts[kind] }))
            .join("，");
    }
}

registry.category("actions").add("construction_console.version_history", VersionHistory);
