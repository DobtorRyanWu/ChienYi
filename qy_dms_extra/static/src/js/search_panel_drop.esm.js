/** Copyright 2026 QYTech
 *  License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
 *
 *  左側資料夾樹接受「卡片拖曳」：放開就把檔案搬到那個資料夾（權限由後端 qy_move_to_directory 驗）。
 */
import {SearchPanel} from "@web/search/search_panel/search_panel";
import {_t} from "@web/core/l10n/translation";
import {patch} from "@web/core/utils/patch";
import {useService} from "@web/core/utils/hooks";

const DRAG_MIME = "application/x-qy-dms-items";

patch(SearchPanel.prototype, {
    setup() {
        super.setup(...arguments);
        this.qyOrm = useService("orm");
        this.qyNotification = useService("notification");
    },

    _qyIsDirectoryDrop(ev, section) {
        return (
            section.fieldName === "directory_id" &&
            this.env.searchModel.resModel === "dms.file" &&
            Array.from(ev.dataTransfer.types || []).includes(DRAG_MIME)
        );
    },

    qyOnDragOver(ev, section) {
        if (this._qyIsDirectoryDrop(ev, section)) {
            ev.preventDefault();
            ev.currentTarget.classList.add("bg-success-subtle");
        }
    },

    qyOnDragLeave(ev) {
        ev.currentTarget.classList.remove("bg-success-subtle");
    },

    async qyOnDrop(ev, section, value) {
        if (!this._qyIsDirectoryDrop(ev, section)) {
            return;
        }
        ev.preventDefault();
        ev.currentTarget.classList.remove("bg-success-subtle");
        let payload;
        try {
            payload = JSON.parse(ev.dataTransfer.getData(DRAG_MIME));
        } catch {
            return;
        }
        if (payload.model !== "dms.file" || !Array.isArray(payload.ids)) {
            return;
        }
        await this.qyOrm.call("dms.file", "qy_move_to_directory", [payload.ids, value.id]);
        this.qyNotification.add(_t("該文件已被移動。"), {type: "success"});
        this.env.searchModel.search();
    },
});
