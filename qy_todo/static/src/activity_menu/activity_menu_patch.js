/** @odoo-module **/

import { ActivityMenu } from "@mail/core/web/activity_menu";
import { patch } from "@web/core/utils/patch";
// 原生待辦事項加在 ActivityMenu 上的同名方法；先 import，確保我們的 patch 排在它後面
import "@project_todo/web/activity/activity_menu_patch";

// 新增待辦的精靈（wizard/wizard_views.xml）
const TODO_CREATE_ACTION = "qy_todo.action_qy_todo_create_wizard";

/**
 * 原生待辦事項的「Add a To-Do」快捷鍵（Alt+Shift+T，命令面板也叫得到）
 * 原本會建一筆原生待辦事項（沒有專案的私人任務）。1.4.0 起「個人便條」選單拿掉了，
 * 那種待辦在選單裡找不到，所以改成開我們自己的「新增待辦」，建出來的會出現在行事曆與右側清單。
 */
patch(ActivityMenu.prototype, {
    /** @override 不呼叫原生的：原生那條會建 project.task */
    async createActivityTodo() {
        return this.action.doAction(TODO_CREATE_ACTION);
    },
});
