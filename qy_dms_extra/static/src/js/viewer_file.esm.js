/** Copyright 2026 QYTech
 *  License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
 *
 *  預覽器用的檔案物件。不借用討論區的附件資料：兩邊的編號各編各的，共用會互相蓋掉。
 */
import {FileModel} from "@web/core/file_viewer/file_model";

const VIDEO_TYPES = ["mp4", "m4v", "mov", "webm", "mkv", "ogv"];
const AUDIO_TYPES = ["mp3", "ogg", "oga", "opus", "wav", "aac", "mpa", "flac", "m4a", "weba"];

/** 核心預覽器只認幾種類型；其他影音換成它認得的，實際能不能播由瀏覽器決定。 */
export function previewMimetype(name, mimetype) {
    const ext = (name || "").split(".").pop().toLowerCase();
    if (VIDEO_TYPES.includes(ext) || (mimetype || "").startsWith("video/")) {
        return "video/mp4";
    }
    if (AUDIO_TYPES.includes(ext) || (mimetype || "").startsWith("audio/")) {
        return "audio/mpeg";
    }
    return mimetype;
}

export class DmsViewerFile extends FileModel {
    constructor(resId, name, mimetype) {
        super();
        this.id = resId;
        this.name = name;
        this.filename = name;
        this.mimetype = previewMimetype(name, mimetype);
    }

    get urlRoute() {
        return "/web/content";
    }

    get urlQueryParams() {
        return {model: "dms.file", id: this.id, field: "content", filename_field: "name"};
    }
}
