{
    'name': 'Dobtor Doc Editor',
    # 2.4.1: 自主檢查表「檢查時機」欄位設定改複選（inspection_timing → inspection_timing_ids）
    #        的遷移 —— 該記錄在 noupdate 區塊，既有 DB 升級吃不到 XML，要靠 migration 轉
    # 2.4.0: 支援紙張方向 —— doc.document 新增 page_orientation；載入文件時真的把
    #        紙張格式/方向套到 canvas（以前 page_format 讀了卻沒作用），匯出四處
    #        （列印 HTML／LO 中介 HTML／表格寬度修正／python-docx fallback）一併吃方向
    # 2.4.4: 範本頁籤拿掉 Phase 8；5 個預設範本說明改成中文（migration 只改仍含內部名稱的）；批次匯入視窗的上限改寫成實際值
    # 2.4.5: 前台協作者（share 帳號）不能改文件的別名運算式、docx 樣板、綁定的模型／紀錄／範本、協作者
    #        （PORTAL_PROTECTED_FIELDS）：原本經 RPC 寫別名可在預覽時自升系統管理者、換 docx 樣板可在伺服器執行程式
    # 2.4.6: 預覽別名（preview_content_json）、範本預覽、套印 docx（fill_template）改用匯出同款的加固沙箱＋唯讀代理：
    #        原本內部編輯者（不必是系統管理者）寫別名 user.sudo().write(...) 按預覽就能提權，上傳的 docx 樣板能在主機上執行程式
    # 2.4.9: 文件內容消毒真的生效（doc.sanitizer 以前原樣回傳）＋content_json 移除 iframe 區塊與不安全超連結；
    #        migration 只清既有文件裡含可執行內容的那幾份（前台協作者原本可存入在內部人員瀏覽器執行的內容）
    # 2.4.10: 超過 500KB 的大文件，前台（營造方）協作者存不了（建 ir.attachment 被權限擋）：附件改用 sudo 建立／讀取，
    #        建立前先確認呼叫者對該份文件有寫入權（check_access('write')，含記錄規則）。不需要 migration。
    # 2.4.12: 複製大文件時副本另存自己的內容附件（原本沿用原文件的附件：前台協作者開副本被拒、改原文件連副本一起變）。
    #        不需要 migration；這版之前複製出來的大文件副本仍指到原文件的附件，內部帳號讀取不受影響。
    # 2.5.0（2026-12-11，使用者：文件範本「改」成每家公司各有自己的一份；產生文件用「操作的人自己公司那份」；誰能改「照權限開關表」）：
    #        範本加「所屬公司」「複製自」；共用範本上「複製成本公司的版本」（連簽約人、欄位、選項一起複製）；
    #        文件編輯者只能改自己公司的那一份，全站共用的只有文件管理者能改（security/doc_template_company_rules.xml）；
    #        自動產生文件時用操作的人公司的那份（doc_linked_mixin）。新欄位由升級自動加；既有範本所屬公司空白＝全站共用，行為不變。
#        改完再查一次（models/doc_template_company_guard.py；核心只在改之前查規則，審查第 1 輪：編輯者曾能把自己那份改掛別家、
#        清成共用、把欄位搬進共用範本）；公司那份封存後再按複製＝打開封存的那份。
    # 2.6.0（2026-12-12，使用者挑設計：「印出或匯出文件有固定格式，不能更動!」「後台編輯文件選b」
    #        「範本清單設定頁全部都要但可以切換，我主要要看 B 縮圖卡片牆」）：
    #        文件表單改成整頁預覽（＝匯出 PDF 同一份，/dobtor_doc/page_preview）＋「版面設定」側欄，邊距改公分＋窄／標準／寬
    #        （存的仍是 px）；範本預設卡片牆（縮圖由排程畫）、可切表格（照分類分段）、左欄分類；範本設定頁 C。
    #        產生 PDF／Word／批次 zip 的程式一行不改。migration 只把既有範本標成「縮圖要重畫」。
    'version': '18.0.2.6.0',
    'summary': 'Google Docs 等級的 native Odoo 文件編輯器',
    'description': """
Dobtor Doc Editor v2.1
======================
基於 Odoo 18 html_editor 建立的全功能文件編輯器：
- A4/A3/A5/Letter/Legal 頁面排版
- 自動分頁引擎（PaginationEngine）+ 手動分頁
- 頁首/頁尾（Singleton 模式）
- 欄位變數插入（OWL Dialog 選擇器）
- 多欄排版（2/3 欄 Section）
- AutoSave（Debounce + MaxWait + Idle）
- 離線緩存（OfflineManager）
- PDF / DOCX 匯出（後端 LibreOffice 高品質 + 前端草稿）
- DOCX / ODT 匯入
- 版本快照
- 多公司隔離
    """,
    'category': 'Productivity',
    'author': 'Dobtor',
    'license': 'LGPL-3',
    'depends': [
        'base',
        'web',
        'mail',
        'html_editor',
        'bus',
        'portal',
    ],
    # 外部 Python 套件（import 名稱，非 pip 名稱）：
    #   docx    ← pip python-docx  （.docx 匯入/模板轉換）
    #   docxtpl ← pip docxtpl       （fill_template 填充模板輸出 PDF/DOCX）
    #   odf     ← pip odfpy         （.odt 匯入解析）
    'external_dependencies': {
        'python': ['docx', 'docxtpl', 'odf'],
    },
    'data': [
        'security/doc_groups.xml',
        'security/ir.model.access.csv',
        'security/doc_security.xml',
        'security/doc_template_company_rules.xml',
        'wizards/doc_field_picker_views.xml',
        'wizards/doc_bulk_import_wizard_views.xml',
        'views/doc_document_views.xml',
        'views/doc_template_views.xml',
        'views/portal_templates.xml',
        'views/doc_telemetry_views.xml',
        'views/menu.xml',
        'views/test_layout.xml',
        'data/doc_template_data.xml',
        'data/ir_cron_data.xml',
    ],
    'assets': {
        'web.assets_backend': [
            # CSS
            'dobtor_doc_editor/static/src/css/doc_editor.css',
            # Core 模組（AutoSave / Leader / Offline）
            'dobtor_doc_editor/static/src/core/auto_save_manager.js',
            'dobtor_doc_editor/static/src/core/leader_election.js',
            'dobtor_doc_editor/static/src/core/offline_manager.js',
            'dobtor_doc_editor/static/src/core/lazy_loader.js',
            # P2-4 監控與遙測
            'dobtor_doc_editor/static/src/core/telemetry.js',
            # Canvas 編輯器外部庫（必須在 doc_editor.js 之前載入）
            'dobtor_doc_editor/static/src/lib/canvas_editor/canvas-editor.umd.min.js',
            # shim：為 plugin-docx UMD 建立 window.canvasEditor 別名
            'dobtor_doc_editor/static/src/lib/canvas_editor/canvas-editor-shim.js',
            # DOCX 匯入/匯出 plugin
            'dobtor_doc_editor/static/src/lib/canvas_editor/canvas-editor-plugin-docx.umd.js',
            # Odoo 欄位選擇器 Dialog（Phase 8 ADR-022 復活，必須在 doc_editor.js 之前）
            'dobtor_doc_editor/static/src/components/doc_field_picker/doc_field_picker.xml',
            'dobtor_doc_editor/static/src/components/doc_field_picker/doc_field_picker.js',
            # Sprint G/H：jinja2 變數掃描器（純函式 util，必須在 doc_editor.js 之前）
            'dobtor_doc_editor/static/src/components/doc_editor/jinja2_scanner.js',
            # 範本 HTML 進 canvas-editor 前補欄寬／底色（純函式 util，必須在 doc_editor.js 之前）
            'dobtor_doc_editor/static/src/components/doc_editor/html_table_colwidth.js',
            # 主編輯器 Component
            'dobtor_doc_editor/static/src/components/doc_editor/doc_editor.xml',
            'dobtor_doc_editor/static/src/components/doc_editor/doc_editor.js',
            # 斜線指令選單（依賴 canvas-editor 全域，須在其後；由 doc_editor.js 呼叫 init）
            'dobtor_doc_editor/static/src/components/doc_editor/slash_command.js',
            'dobtor_doc_editor/static/src/components/doc_editor/slash_command.css',
            # 版本歷史面板（W7-8 P1-1）
            'dobtor_doc_editor/static/src/components/doc_version_panel/doc_version_panel.xml',
            'dobtor_doc_editor/static/src/components/doc_version_panel/doc_version_panel.js',
            'dobtor_doc_editor/static/src/components/doc_version_panel/doc_version_panel.css',
            # 後台文件畫面 B（2026-12-12）：整頁預覽＋版面設定側欄
            'dobtor_doc_editor/static/src/components/doc_form_layout/doc_form_layout.xml',
            'dobtor_doc_editor/static/src/components/doc_form_layout/doc_form_layout.js',
            'dobtor_doc_editor/static/src/components/doc_form_layout/doc_form_layout.css',
            'dobtor_doc_editor/static/src/components/doc_form_layout/doc_template_layout.css',
            # --- 以下為 HTML/Wysiwyg 時代舊資源，已停用（保留備查）---
            # 'dobtor_doc_editor/static/src/core/pagination_engine.js',
            # 'dobtor_doc_editor/static/src/js/plugins/doc_page_format_plugin.js',
            # 'dobtor_doc_editor/static/src/js/plugins/doc_export_plugin.js',
            # 'dobtor_doc_editor/static/src/plugins/doc_multi_column_plugin.js',
            # 'dobtor_doc_editor/static/src/plugins/doc_font_family_plugin.js',
            # 'dobtor_doc_editor/static/src/plugins/doc_font_size_plugin.js',
            # 'dobtor_doc_editor/static/src/plugins/doc_line_height_plugin.js',
            # 'dobtor_doc_editor/static/src/plugins/doc_table_merge_plugin.js',
            # 'dobtor_doc_editor/static/src/plugins/doc_list_type_plugin.js',
            # 'dobtor_doc_editor/static/src/plugins/doc_formatting_plugins.xml',
            # 'dobtor_doc_editor/static/src/js/plugins/doc_odoo_field_plugin.js',
            # 'dobtor_doc_editor/static/src/components/doc_ruler/doc_ruler.xml',
            # 'dobtor_doc_editor/static/src/components/doc_ruler/doc_ruler.js',
            # 'dobtor_doc_editor/static/src/components/doc_page_layout/doc_page_layout.xml',
            # 'dobtor_doc_editor/static/src/components/doc_page_layout/doc_page_layout.js',
        ],
        # ── Portal / Website frontend bundle（W2-3 P0-1 最後一哩）──
        # 為什麼必須在 `web.assets_frontend` 而不是自訂 bundle：
        #   Odoo 18 把所有 @odoo-module JS 編譯成 `odoo.define(...)` 呼叫，
        #   而 `odoo.define` 是 `web.assets_frontend` 標準 bundle 啟動時建立的。
        #   自訂 bundle 用 t-call-assets 注入時，`odoo.define` 還未就緒 → TypeError。
        #   Odoo 18 沒有 inter-bundle dependency 機制，唯一可靠做法是放這裡。
        # 副作用：所有 portal 頁面都會下載 1.5MB（含 canvas-editor.umd 184KB），
        #   但只第一次訪問會付出代價，後續走瀏覽器快取。
        'web.assets_frontend': [
            # CSS
            'dobtor_doc_editor/static/src/css/doc_editor.css',
            # Core 模組（AutoSave / Leader / Offline / Telemetry）
            'dobtor_doc_editor/static/src/core/auto_save_manager.js',
            'dobtor_doc_editor/static/src/core/leader_election.js',
            'dobtor_doc_editor/static/src/core/offline_manager.js',
            'dobtor_doc_editor/static/src/core/telemetry.js',
            # Canvas 編輯器外部庫（順序：lib → shim → plugin → component → loader）
            'dobtor_doc_editor/static/src/lib/canvas_editor/canvas-editor.umd.min.js',
            'dobtor_doc_editor/static/src/lib/canvas_editor/canvas-editor-shim.js',
            'dobtor_doc_editor/static/src/lib/canvas_editor/canvas-editor-plugin-docx.umd.js',
            # Odoo 欄位選擇器 Dialog（doc_editor.js import DocFieldPickerDialog，
            # 缺這兩行會讓 portal 前台 bundle 出現 unmet dependency → 編輯器無法掛載。
            # 依賴僅 @odoo/owl + @web/core，frontend bundle 皆有，可安全納入。）
            'dobtor_doc_editor/static/src/components/doc_field_picker/doc_field_picker.xml',
            'dobtor_doc_editor/static/src/components/doc_field_picker/doc_field_picker.js',
            # Sprint G/H：jinja2 變數掃描器（純函式 util，必須在 doc_editor.js 之前）
            'dobtor_doc_editor/static/src/components/doc_editor/jinja2_scanner.js',
            # 範本 HTML 進 canvas-editor 前補欄寬／底色（純函式 util，必須在 doc_editor.js 之前）
            'dobtor_doc_editor/static/src/components/doc_editor/html_table_colwidth.js',
            # 主編輯器 Component
            'dobtor_doc_editor/static/src/components/doc_editor/doc_editor.xml',
            'dobtor_doc_editor/static/src/components/doc_editor/doc_editor.js',
            # 斜線指令選單（依賴 canvas-editor 全域，須在其後；由 doc_editor.js 呼叫 init）
            'dobtor_doc_editor/static/src/components/doc_editor/slash_command.js',
            'dobtor_doc_editor/static/src/components/doc_editor/slash_command.css',
            # 版本歷史面板（讓 portal 協作者也能查看歷次儲存）
            'dobtor_doc_editor/static/src/components/doc_version_panel/doc_version_panel.xml',
            'dobtor_doc_editor/static/src/components/doc_version_panel/doc_version_panel.js',
            'dobtor_doc_editor/static/src/components/doc_version_panel/doc_version_panel.css',
            # Portal 端註冊 entry（在 component 之後載入）
            'dobtor_doc_editor/static/src/components/portal_doc_editor_loader.js',
        ],
    },
    'installable': True,
    'application': True,
    'auto_install': False,
}
