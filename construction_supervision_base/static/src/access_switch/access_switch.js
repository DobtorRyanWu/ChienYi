/** @odoo-module **/
// 權限開關表（系統設定 > 權限開關表；只有工程管理者）：兩頁（監造方｜營造方）＋個人例外。
// 資料與規則都在伺服器（construction.access.switch 的 get_matrix／set_cell／set_column／get_user_matrix／set_user_override）；
// 這裡只負責畫表與送出點擊。

import { Component, onWillStart, useState } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

const MODEL = "construction.access.switch";
export const ACCESS_SWITCH_TAG = "construction_access_switch_matrix";
const PERSONAL_PAGE = "personal";
const EDITABLE = ["on", "off"];
const STATE_TITLES = {
    on: "開（點一下關掉）",
    off: "關（點一下打開）",
    pin: "固定開，不能關",
    lock: "目前不能開給別家公司的人",
};

export class AccessSwitchMatrix extends Component {
    static template = "construction_supervision_base.AccessSwitchMatrix";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.personalPage = PERSONAL_PAGE;
        this.state = useState({
            page: null,
            matrix: null,
            users: null,
            userId: false,
            userMatrix: null,
        });
        onWillStart(async () => {
            await this.loadMatrix();
            this.state.page = this.state.matrix.sides[0].key;
        });
    }

    // ── 讀資料 ────────────────────────────────────────────────
    async loadMatrix() {
        this.state.matrix = await this.orm.call(MODEL, "get_matrix", []);
    }

    async loadUserMatrix() {
        this.state.userMatrix = this.state.userId
            ? await this.orm.call(MODEL, "get_user_matrix", [this.state.userId])
            : null;
    }

    async openPage(page) {
        this.state.page = page;
        if (page === PERSONAL_PAGE && this.state.users === null) {
            this.state.users = await this.orm.call(MODEL, "get_user_choices", []);
        }
    }

    async onUserChange(ev) {
        this.state.userId = parseInt(ev.target.value) || false;
        await this.loadUserMatrix();
    }

    // ── 畫表用 ────────────────────────────────────────────────
    /** 把功能列照「後台模組／手機功能」分區，並標出每個分類的第一列。 */
    sections(features) {
        const sections = [];
        for (const surface of this.state.matrix.surfaces) {
            const rows = features.filter((feature) => feature.surface === surface.key);
            if (!rows.length) {
                continue;
            }
            let previousGroup = null;
            const marked = rows.map((feature) => {
                const first = feature.group !== previousGroup;
                previousGroup = feature.group;
                return { feature, first };
            });
            sections.push({ surface, rows: marked });
        }
        return sections;
    }

    isWired(surfaceKey, tierKey) {
        return this.state.matrix.wired.includes(`${surfaceKey}:${tierKey}`);
    }

    cellOf(feature, tierKey) {
        return feature.cells[`${this.state.page}:${tierKey}`];
    }

    chipClass(state, override) {
        return `o_as_chip o_as_${state}` + (override ? " o_as_overridden" : "");
    }

    chipTitle(op, state) {
        return `${op.label}：${STATE_TITLES[state] || ""}`;
    }

    overrideTitle(op, info) {
        const tier = info.tier === "on" ? "開" : "關";
        if (info.override === "deny") {
            return `${op.label}：等級是${tier}，這個帳號另外關閉（點一下拿掉例外）`;
        }
        if (info.override === "allow") {
            return `${op.label}：等級是${tier}，這個帳號另外開啟（點一下拿掉例外）`;
        }
        return `${op.label}：照等級（${tier}）。點一下替這個帳號另外${info.tier === "on" ? "關閉" : "開啟"}`;
    }

    isEditable(state) {
        return EDITABLE.includes(state);
    }

    // ── 點擊 ──────────────────────────────────────────────────
    async toggleCell(feature, tier, op) {
        const state = this.cellOf(feature, tier.key)[op.key];
        if (!this.isEditable(state)) {
            return;
        }
        await this.orm.call(MODEL, "set_cell", [this.state.page, tier.key, feature.key, op.key, state !== "on"]);
        await this.loadMatrix();
    }

    setColumn(tier, value) {
        const side = this.state.matrix.sides.find((item) => item.key === this.state.page);
        const where = tier.shared ? tier.label : `${side.label}的${tier.label}`;
        this.dialog.add(ConfirmationDialog, {
            title: value ? "整欄全開" : "整欄全關",
            body: value
                ? `把「${where}」這一欄的每個功能、每個動作都打開？`
                : `把「${where}」這一欄的每個功能、每個動作都關掉？固定開的不會動。`,
            confirmLabel: value ? "全部打開" : "全部關掉",
            cancelLabel: "取消",
            confirm: async () => {
                const changed = await this.orm.call(MODEL, "set_column", [this.state.page, tier.key, value]);
                await this.loadMatrix();
                this.notification.add(`已更新 ${changed} 列。`, { type: "success" });
            },
            cancel: () => {},
        });
    }

    async toggleOverride(feature, op) {
        const info = feature.cell[op.key];
        if (!this.isEditable(info.tier)) {
            return;
        }
        const mode = info.override ? false : info.tier === "on" ? "deny" : "allow";
        await this.orm.call(MODEL, "set_user_override", [this.state.userId, feature.key, op.key, mode]);
        await this.loadUserMatrix();
    }
}

registry.category("actions").add(ACCESS_SWITCH_TAG, AccessSwitchMatrix);
