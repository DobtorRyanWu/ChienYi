/** @odoo-module **/

import { Component, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { standardViewProps } from "@web/views/standard_view_props";
import { View } from "@web/views/view";

/**
 * 「活動」檢視：日曆右上角切換鈕多出來的一種畫面（時鐘圖示）。
 *
 * 內容固定是「指派給我的全部活動」（單據上排給我的後續動作＋我的待辦），跟「待辦事項 > 清單」同一批資料，
 * 差別只是從日曆切過去就看得到，不用換選單。跟它掛在哪個模型的動作上無關，所以任何日曆都能加。
 *
 * 會議（calendar.event）不是活動型模型，用不了核心的 activity 檢視，所以自己註冊一種檢視類型
 * （伺服器端在 models/ir_ui_view.py）。畫面就是內嵌一張 mail.activity 的清單，工具列用清單自己的：
 * 搜尋、篩選、分頁、「新增待辦」都是清單原本的；麵包屑與右上角的切換鈕會跟著外層的動作
 * （核心的內嵌檢視會沿用外層的設定，切換鈕哪一顆亮是記在切換項目自己身上），所以不用自己再畫一條。
 */

// 檢視類型的名字，要跟 models/ir_ui_view.py 的 ACTIVITIES_VIEW_TYPE 一樣
const ACTIVITIES_VIEW_TYPE = "qy_activities";
const ACTIVITY_MODEL = "mail.activity";
// 內嵌清單用哪一張畫面：跟「待辦事項」同一張（views/mail_activity_views.xml）
const LIST_VIEW_XMLID = "qy_todo.view_qy_todo_activity_list_mine";
const SEARCH_VIEW_XMLID = "qy_todo.view_qy_todo_activity_search";
// 點一筆開的表單視窗（完成、延期、開來源單據都在上面）
const TODO_FORM_DIALOG_ACTION = "qy_todo.action_qy_todo_form_dialog";

export class ActivitiesViewController extends Component {
    static template = "qy_todo.ActivitiesView";
    static components = { View };
    static props = { ...standardViewProps };

    setup() {
        this.action = useService("action");
        // 表單視窗關掉後換一個 key，讓內嵌清單整張重讀（完成或延期後清單才會跟著變）
        this.state = useState({ reloadKey: 0 });
    }

    get listProps() {
        return {
            resModel: ACTIVITY_MODEL,
            type: "list",
            // 一定要明講只要這兩種：不給的話內嵌檢視會沿用外層動作的檢視清單，
            // 連日曆、「活動」都拿去向 mail.activity 要，伺服器會說找不到那種檢視
            views: [
                [false, "list"],
                [false, "search"],
            ],
            domain: [["user_id", "=", user.userId]],
            context: { list_view_ref: LIST_VIEW_XMLID, search_view_ref: SEARCH_VIEW_XMLID },
            // 一定要自己接：不接的話清單會叫外層的動作「切到表單」，拿活動的 id 去開會議的表單
            selectRecord: (resId) => this.openActivity(resId),
            createRecord: () => {},
        };
    }

    async openActivity(resId) {
        const action = await this.action.loadAction(TODO_FORM_DIALOG_ACTION);
        return this.action.doAction(
            { ...action, res_id: resId },
            {
                onClose: () => {
                    this.state.reloadKey += 1;
                },
            }
        );
    }
}

registry.category("views").add(ACTIVITIES_VIEW_TYPE, {
    type: ACTIVITIES_VIEW_TYPE,
    Controller: ActivitiesViewController,
    searchMenuTypes: [],
});
