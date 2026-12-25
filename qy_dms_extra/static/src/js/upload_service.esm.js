/** Copyright 2026 QYTech
 *  License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
 *
 *  上傳：一次一個檔，每個檔切成小段依序送，後端再接起來。
 *  Cloudflare 限制的是一次請求 100 MB，切段之後檔案大小就跟它無關；斷線也只要補送那一段。
 */
import {Component, reactive, useState} from "@odoo/owl";
import {_t} from "@web/core/l10n/translation";
import {registry} from "@web/core/registry";

const CHUNK_BYTES = 20 * 1024 * 1024;
const PENDING_DELAY = 3000;
const PENDING_TRIES = 200; // 最多等十分鐘
const RETRY_DELAYS = [1000, 3000, 8000]; // 斷線或主機忙，隔幾毫秒再試

export class QyDmsUploadPanel extends Component {
    static template = "qy_dms_extra.UploadPanel";
    static props = {state: Object};

    setup() {
        this.state = useState(this.props.state);
    }
}

/** 送一個請求；連不上、逾時、主機錯誤都回傳 null，由呼叫的人決定要不要再試。 */
function post(url, values, onProgress = () => {}) {
    return new Promise((resolve) => {
        const data = new FormData();
        data.append("csrf_token", odoo.csrf_token);
        for (const [key, value] of Object.entries(values)) {
            data.append(key, value);
        }
        const xhr = new XMLHttpRequest();
        xhr.open("POST", url);
        xhr.upload.addEventListener("progress", (ev) => onProgress(ev.loaded));
        xhr.addEventListener("load", () => {
            try {
                resolve(JSON.parse(xhr.responseText));
            } catch {
                resolve(null);
            }
        });
        xhr.addEventListener("error", () => resolve(null));
        xhr.addEventListener("abort", () => resolve(null));
        xhr.send(data);
    });
}

async function postWithRetry(...args) {
    for (const delay of RETRY_DELAYS) {
        const result = await post(...args);
        if (result) {
            return result;
        }
        await new Promise((resolve) => setTimeout(resolve, delay));
    }
    return (await post(...args)) || {error: _t("連線中斷，沒有傳完。請重新整理頁面再試一次。")};
}

async function send(file, directoryId, onProgress) {
    const token = [...crypto.getRandomValues(new Uint8Array(16))]
        .map((byte) => byte.toString(16).padStart(2, "0"))
        .join("");
    const total = file.size;
    let offset = 0;
    do {
        const start = offset;
        const result = await postWithRetry(
            "/qy/dms/upload/chunk",
            {token, offset, total, ufile: file.slice(offset, offset + CHUNK_BYTES)},
            (loaded) => onProgress(total ? Math.min(100, Math.round(((start + loaded) / total) * 100)) : 100)
        );
        if (result.error) {
            return result;
        }
        offset = result.received; // 以後端收到的為準：上一段其實有收到的話，就從下一段接著送
    } while (offset < total);
    const values = {token, total, name: file.name, directory_id: directoryId || ""};
    for (let tries = 0; tries < PENDING_TRIES; tries++) {
        const result = await postWithRetry("/qy/dms/upload/finish", values);
        if (!result.pending) {
            return result;
        }
        await new Promise((resolve) => setTimeout(resolve, PENDING_DELAY));
    }
    return {error: _t("主機處理太久，請稍後重新整理頁面，看檔案有沒有出現。")};
}

export const qyDmsUploadService = {
    dependencies: ["notification"],
    start(env, {notification}) {
        const state = reactive({name: "", percent: 0, done: 0, total: 0});
        registry.category("main_components").add("QyDmsUploadPanel", {
            Component: QyDmsUploadPanel,
            props: {state},
        });
        let queue = Promise.resolve();
        // 還在傳就關掉分頁的話，先提醒一聲（在 Odoo 裡切換頁面不影響）
        window.addEventListener("beforeunload", (ev) => {
            if (state.total) {
                ev.preventDefault();
            }
        });

        async function run(files, directoryId) {
            const uploaded = [];
            for (const file of files) {
                state.name = file.name;
                state.percent = 0;
                const result = await send(file, directoryId, (percent) => (state.percent = percent));
                state.done += 1;
                if (result.error) {
                    notification.add(`${file.name}：${result.error}`, {type: "danger", sticky: true});
                } else {
                    uploaded.push(result);
                }
            }
            if (state.done === state.total) {
                state.done = state.total = 0;
            }
            if (uploaded.length) {
                notification.add(
                    _t("已上傳 %(count)s 個檔案到「%(folder)s」。", {
                        count: uploaded.length,
                        folder: uploaded[0].directory,
                    }),
                    {type: "success"}
                );
            }
            return uploaded.length;
        }

        return {
            /** 依序上傳；前一批還沒傳完就排在後面。回傳成功的個數。 */
            upload(files, directoryId) {
                state.total += files.length;
                const result = queue.then(() => run(files, directoryId));
                queue = result.catch(() => {});
                return result;
            },
        };
    },
};

registry.category("services").add("qy_dms_upload", qyDmsUploadService);
