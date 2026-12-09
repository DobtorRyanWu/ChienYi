/** @odoo-module **/

import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";

export const BOARD_URGENCY = "urgency";
export const BOARD_DAY = "day";
export const BOARD_WEEK = "week";
export const BOARD_MONTH = "month";

// 「待辦事項」的每一種看板各是一個動作（一個動作每種畫面只能掛一個看板）；
// action＝動作的外部 ID（views/mail_activity_views.xml），陣列順序＝按鈕由左到右的順序。
// 天／週／月指「看的範圍」，跟日曆的日／週／月同一個意思（使用者 12-02 選的）
const BOARDS = [
    {
        key: BOARD_URGENCY,
        action: "qy_todo.action_qy_todo_mine",
        label: _t("依緊急程度"),
        title: _t("緊急／標準／彈性三欄，列出自己全部的待辦"),
    },
    {
        key: BOARD_DAY,
        action: "qy_todo.action_qy_todo_mine_day",
        label: _t("天"),
        title: _t("只看一天：等待排程＋那一天"),
    },
    {
        key: BOARD_WEEK,
        action: "qy_todo.action_qy_todo_mine_week",
        label: _t("週"),
        title: _t("看一週：等待排程＋週一到週日"),
    },
    {
        key: BOARD_MONTH,
        action: "qy_todo.action_qy_todo_mine_month",
        label: _t("月"),
        title: _t("看一個月：等待排程＋每一週一欄"),
    },
];

/**
 * 看板上方的切換「依緊急程度｜天｜週｜月」（使用者 12-02：看板都要，時間的要能像日曆一樣切天／週／月）。
 * 按另一顆＝開另一個動作的看板，取代目前這一頁：麵包屑不會多一層，
 * 右上角的清單／看板／日曆也照舊，之後按「看板」回到的是剛剛選的那一種。
 */
export class TodoBoardSwitch extends Component {
    static template = "qy_todo.TodoBoardSwitch";
    static props = {
        // 目前畫面是哪一種看板（上面 BOARD_* 其中一個）
        active: { type: String, validate: (value) => BOARDS.some((board) => board.key === value) },
    };

    setup() {
        this.actionService = useService("action");
        this.boards = BOARDS;
    }

    switchTo(board) {
        if (board.key === this.props.active) {
            return;
        }
        return this.actionService.doAction(board.action, {
            viewType: "kanban",
            stackPosition: "replaceCurrentAction",
        });
    }
}
