/** @odoo-module **/
/**
 * wl_thermal_gauge —— 設備溫度橫條（像汽車水溫計：C ├──▼──┤ H）。
 *
 * 掛在 thermal_gauge_pos（0–100 的粗略位置）上，另外讀同一筆紀錄的
 * thermal_state 與 is_offline，所以 view 裡這兩個欄位都要在：
 *   <field name="thermal_gauge_pos" widget="wl_thermal_gauge"/>
 *
 * 刻意不顯示度數：這條只回答「散熱狀況好不好」。度數在表單的「散熱」那一組另外有欄位。
 */

import { Component } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

const STATE_LABEL = {
    unknown: "未回報",
    normal: "正常",
    warm: "偏高",
    hot: "過熱",
    critical: "危險",
};

export class ThermalGauge extends Component {
    static template = "water_level_core.ThermalGauge";
    static props = { ...standardFieldProps };

    get state() {
        const data = this.props.record.data;
        // 斷線時不要畫出一個看起來很正常的指標
        if (data.is_offline || !data.thermal_state) {
            return "unknown";
        }
        return data.thermal_state;
    }

    get hasNeedle() {
        return this.state !== "unknown";
    }

    get position() {
        const pos = this.props.record.data[this.props.name] || 0;
        return Math.max(0, Math.min(100, pos));
    }

    get label() {
        return STATE_LABEL[this.state] || STATE_LABEL.unknown;
    }
}

export const thermalGauge = {
    component: ThermalGauge,
    displayName: "設備溫度橫條",
    supportedTypes: ["integer"],
};

registry.category("fields").add("wl_thermal_gauge", thermalGauge);
