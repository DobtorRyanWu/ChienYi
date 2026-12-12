/** @odoo-module **/
/**
 * 後台文件畫面 B（2026-12-12，使用者：「後台編輯文件選b」）
 *
 * doc_page_preview：表單中間的整頁預覽。內容＝按「匯出 PDF」拿到的同一份檔
 *   （/dobtor_doc/page_preview/<id>，伺服器呼叫同一個 _generate_pdf），用 Odoo 內建的 PDF 檢視器顯示。
 *   存檔後 write_date 變了，網址跟著變，預覽就會重新產生。
 * doc_side_toggle：表單上方「版面設定」按鈕，開關右側的設定欄；開或關記在這台瀏覽器。
 *   新文件（還沒存檔）一律打開，因為名稱、範本要先填。
 */
import { Component, useEffect, useRef, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

const SIDE_OPEN_KEY = "dobtor_doc_editor.doc_form_side_open";
const SIDE_OPEN_CLASS = "o_doc_side_open";

export class DocPagePreview extends Component {
    static template = "dobtor_doc_editor.DocPagePreview";
    static props = { ...standardWidgetProps };

    get isNew() {
        return this.props.record.isNew || !this.props.record.resId;
    }

    get isDirty() {
        return this.props.record.dirty;
    }

    get src() {
        const record = this.props.record;
        const writeDate = record.data.write_date;
        const version = writeDate && writeDate.toMillis ? writeDate.toMillis() : "";
        const file = `/dobtor_doc/page_preview/${record.resId}?v=${version}`;
        return `/web/static/lib/pdfjs/web/viewer.html?file=${encodeURIComponent(file)}#page=1&zoom=page-width&pagemode=none`;
    }
}

export const docPagePreview = {
    component: DocPagePreview,
    fieldDependencies: [{ name: "write_date", type: "datetime" }],
};
registry.category("view_widgets").add("doc_page_preview", docPagePreview);

export class DocSideToggle extends Component {
    static template = "dobtor_doc_editor.DocSideToggle";
    static props = { ...standardWidgetProps };

    setup() {
        this.rootRef = useRef("root");
        this.state = useState({ open: this.initialOpen() });
        useEffect(
            (open) => {
                const form = this.rootRef.el && this.rootRef.el.closest(".o_form_view");
                if (form) {
                    form.classList.toggle(SIDE_OPEN_CLASS, open);
                }
            },
            () => [this.state.open]
        );
    }

    initialOpen() {
        if (this.props.record.isNew || !this.props.record.resId) {
            return true;
        }
        return browser.localStorage.getItem(SIDE_OPEN_KEY) === "1";
    }

    toggle() {
        this.state.open = !this.state.open;
        browser.localStorage.setItem(SIDE_OPEN_KEY, this.state.open ? "1" : "0");
    }
}

export const docSideToggle = { component: DocSideToggle };
registry.category("view_widgets").add("doc_side_toggle", docSideToggle);
