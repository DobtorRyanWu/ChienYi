/** Copyright 2026 QYTech
 *  License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
 *
 *  檔案頁的預覽鈕：影片、錄音各種格式都有。
 */
import {DmsViewerFile} from "./viewer_file.esm";
import {PreviewRecordField} from "@dms/js/fields/preview_binary/preview_record.esm";
import {patch} from "@web/core/utils/patch";

patch(PreviewRecordField.prototype, {
    get qyViewerFile() {
        const {resId, data} = this.props.record;
        return new DmsViewerFile(resId, data.name || data.display_name || "", data.mimetype);
    },

    get qyCanPreview() {
        return Boolean(this.props.record.resId) && this.qyViewerFile.isViewable;
    },

    onFilePreview() {
        this.fileViewer.open(this.qyViewerFile);
    },
});
