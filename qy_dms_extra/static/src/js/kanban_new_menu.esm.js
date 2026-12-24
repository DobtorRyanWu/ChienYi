/** Copyright 2026 QYTech
 *  License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
 *
 *  檔案的看板與清單：「新增」是一顆下拉鈕，上傳檔案、資料夾、網址連結、請求文件、填表單新增都在裡面。
 *  目前選的資料夾會當成預設值。
 *  （12-23 以前看板上是五顆按鈕排成一列，擠成兩行、把標題都蓋掉了。）
 */
import {Component} from "@odoo/owl";
import {Dropdown} from "@web/core/dropdown/dropdown";
import {DropdownItem} from "@web/core/dropdown/dropdown_item";
import {FileKanbanView} from "@dms/js/views/file_kanban_view.esm";
import {FileListView} from "@dms/js/views/file_list_view.esm";
import {KanbanController} from "@web/views/kanban/kanban_controller";
import {ListController} from "@web/views/list/list_controller";
import {useService} from "@web/core/utils/hooks";

export class QyDmsNewMenu extends Component {
    static template = "qy_dms_extra.NewMenu";
    static components = {Dropdown, DropdownItem};
    static props = {onUpload: Function, onForm: Function};

    setup() {
        this.action = useService("action");
    }

    /** 從搜尋面板目前選的資料夾取得 id；沒選回傳 false。 */
    get directoryId() {
        const domain = (this.env.searchModel && this.env.searchModel.domain) || [];
        for (const item of domain) {
            if (Array.isArray(item) && item[0] === "directory_id" && ["=", "child_of"].includes(item[1])) {
                return item[2];
            }
        }
        return false;
    }

    addUrl() {
        this.action.doAction("qy_dms_extra.qy_dms_url_add_action", {
            additionalContext: {default_directory_id: this.directoryId},
        });
    }

    addFolder() {
        this.action.doAction("qy_dms_extra.qy_dms_folder_quick_action", {
            additionalContext: {default_parent_id: this.directoryId},
        });
    }

    requestFile() {
        this.action.doAction("qy_dms_extra.qy_dms_file_request_action", {
            viewType: "form",
            additionalContext: {default_directory_id: this.directoryId},
        });
    }
}

export class QyFileKanbanController extends KanbanController {
    static template = "qy_dms_extra.FileKanbanController";
    static components = {...KanbanController.components, QyDmsNewMenu};
}

export class QyFileListController extends ListController {
    static template = "qy_dms_extra.FileListController";
    static components = {...ListController.components, QyDmsNewMenu};
}

FileKanbanView.Controller = QyFileKanbanController;
FileListView.Controller = QyFileListController;
