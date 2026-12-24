/** Copyright 2026 QYTech
 *  License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
 *
 *  檔案看板卡片的補強：
 *   1. 點縮圖開全螢幕預覽時，把同一頁所有可預覽的檔案一起交給預覽器（左右鍵／箭頭可切換）。
 *   2. 網址文件：點卡片在新分頁開網址（只認 http／https，不把內容嵌進頁面）。
 *   3. 卡片可拖曳：拖到左側資料夾樹的節點就搬過去（放開的處理在 search_panel_drop）。
 */
import {FileKanbanRecord} from "@dms/js/views/file_kanban_record.esm";
import {onMounted, onWillUnmount} from "@odoo/owl";
import {patch} from "@web/core/utils/patch";

export const QY_DMS_DRAG_MIME = "application/x-qy-dms-items";
const VIDEO_TYPES = ["x-matroska", "mp4", "webm"];
const AUDIO_TYPES = ["mp3", "ogg", "wav", "aac", "mpa", "flac", "m4a"];
const SAFE_URL = /^https?:\/\//i;

function previewMimetype(data) {
    const ext = (data.name || "").split(".").pop();
    if (VIDEO_TYPES.includes(ext)) {
        return `video/${ext}`;
    }
    if (AUDIO_TYPES.includes(ext)) {
        return "audio/mpeg";
    }
    return data.mimetype;
}

patch(FileKanbanRecord.prototype, {
    setup() {
        super.setup(...arguments);
        this._qyDragStart = (ev) => {
            const record = this.props.record;
            ev.dataTransfer.setData(
                QY_DMS_DRAG_MIME,
                JSON.stringify({model: record.resModel, ids: [record.resId]})
            );
            ev.dataTransfer.effectAllowed = "move";
        };
        onMounted(() => {
            const el = this.rootRef && this.rootRef.el;
            if (el && this.props.record.resModel === "dms.file") {
                el.setAttribute("draggable", "true");
                el.addEventListener("dragstart", this._qyDragStart);
            }
        });
        onWillUnmount(() => {
            const el = this.rootRef && this.rootRef.el;
            if (el) {
                el.removeEventListener("dragstart", this._qyDragStart);
            }
        });
    },

    /** 把同一頁的檔案轉成預覽器要的附件物件。 */
    _qyViewerAttachments() {
        const records = this.props.record.model.root.records || [];
        return records
            .filter((rec) => !rec.data.qy_url)
            .map((rec) =>
                this.store.Attachment.insert({
                    id: rec.data.id,
                    filename: rec.data.name,
                    name: rec.data.name,
                    mimetype: previewMimetype(rec.data),
                    model_name: rec.resModel,
                })
            );
    },

    onGlobalClick(ev) {
        const data = this.props.record.data;
        if (data.qy_url && !ev.target.closest(".o_dropdown_kanban")) {
            if (SAFE_URL.test(data.qy_url)) {
                window.open(data.qy_url, "_blank", "noopener,noreferrer");
            }
            return;
        }
        if (ev.target.closest(".o_kanban_dms_file_preview")) {
            const attachments = this._qyViewerAttachments();
            const current = attachments.find((att) => att.id === data.id);
            if (current) {
                this.fileViewer.open(current, attachments);
                return;
            }
        }
        return super.onGlobalClick(ev);
    },
});
