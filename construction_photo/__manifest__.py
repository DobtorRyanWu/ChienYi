# -*- coding: utf-8 -*-
{
    'name': '工程監造系統 - 照片管理模組',
    # 1.4.0: 修復照片刪不掉（unlink 註解說會檢查「有無其他關聯」卻沒檢查，
    #        撞缺失照片行的 RESTRICT FK）+ 新增 _photo_source_line_refs() 反向級聯掛鉤
    # 1.3.0: 修復 photo.sync.mixin 對 project.project 失效（工程告示牌照片不同步）
    #        + 新增 _get_sync_project() 可覆寫掛鉤 + 既有告示牌照片一次性回填
    # 2.0.0: 伺服器端 EXIF GPS 解析（一處涵蓋所有照片入口，Pillow 為官方 image 內建）
    #        + 新增 gps_source 欄位區分「實拍座標」與「推定座標」
    #        + 座標繼承掛鉤 _get_photo_fallback_geo()：僅工程告示牌 opt-in
    # 3.0.0: 照片資料表收斂 —— 照片從 12 張表（本表 + 2 張缺失照片行 + 9 張 M2M）
    #        收斂成 supervision_photo 一張。新增 photo_stage / signboard_project_id
    #        與 _photo_source_field_map() 掛載規則；photo.sync.mixin 整個退場；
    #        unlink() 的 S→L→A 順序與遞迴防護大幅簡化（只剩一個 RESTRICT FK）。
    # 3.1.0: 新增後台批次上傳精靈 supervision.photo.upload.wizard —— 一次補回
    #        「檢試驗／通報單後台沒有上傳入口」與 3.0.0 改 One2many 後失去的
    #        「一次拖多檔」能力；三個描述欄位採整批共用預設值、事後可逐張改
    # 3.2.0: 座標兜底全面化 —— 原本只有工程告示牌與通報單會繼承座標，改為
    #        **每張照片最後都退到所屬工程案件的經緯度**（精確度：通報單 >
    #        告示牌工程 > 所屬工程）。繼承來的一律標 gps_source='inherit'，
    #        所以「實拍位置 vs 推定位置」在畫面上仍分得出來
    # 3.3.0: 後台照片頁籤統一改用共用嵌入式看板（照片在上、下方五個欄位），取代原本每個頁籤各自內嵌一份 <list>
    # 3.4.0: 手動改座標時 gps_source 跟著變成「前台輸入」（原本只在 create 判定，事後改座標仍顯示舊來源）；照片頁籤關掉無效的「加入」按鈕
    # 3.5.0: 新增後台批次下載精靈 supervision.photo.download.wizard ——
    #        依工程／拍攝日期區間／來源分類／材料分類／標籤篩選，打包成 zip，
    #        zip 內目錄結構三選一（月份／月份+分類／分類+拍攝日）。
    #        先預覽（張數 + MB + 縮圖看板）再打包，超過 500 MB 擋下來。
    #        同時把死碼 action_download() 接上入口（照片表單的「下載原檔」按鈕）
    #        —— 它自 3.0.0 起就沒有任何視圖呼叫得到。
    # 3.6.0: source_model（來源分類）Selection 調整 —— 新增 estimate（估驗計價）
    #        與 signboard（工程告示牌），兩者原本都被塞進 'other' 而分不開；
    #        移除 acceptance（驗收，全庫 0 筆且無模組產生）。
    #        連動改動：construction_payment 的 _photo_source_model_code() 改回
    #        'estimate'、construction_geoengine 兩支 photo_map_*.js 的
    #        SOURCE_COLORS / SOURCE_LABELS 補上兩個新值，
    #        migrations/18.0.3.6.0 重新歸類既有資料。
    # 3.6.1: 批次下載精靈的「zip 內目錄結構」選項只留名稱，實際長相改由下方
    #        「範例」那一行動態顯示（隨選擇變化）。範例的資料夾部分呼叫
    #        _folder_for() —— 與實際打包同一個函式，不會兩邊寫兩份而漂移。
    # 3.7.0: 代操人員 2026-08-27 回報的兩件事。
    #        (a) 清單／看板加 import="0" 關掉 Odoo 標準的「匯入記錄」——那支
    #            精靈只吃 CSV/XLSX，代操以為能丟 jpg，還被導到英文官方 docs。
    #            同時把既有的批次上傳精靈放上 <header display="always">（常駐在
    #            「新增」旁邊）與選單，並讓它能在「沒有來源記錄」時獨立使用
    #            （新增 project_id 讓使用者自選工程案件）。
    #        (b) 搜尋語意：主搜尋的 filter_domain 與 _name_search() 都補上
    #            分類(category_id)、標籤(tag_ids)、工程編號(project_id.code)，
    #            兩處共用同一份欄位清單（_SEARCH_FIELDS）避免再度漂移；
    #            搜尋欄標籤由「照片」改為「照片／工程／分類」，因為使用者正是
    #            看到「照片」兩字才以為只比對相片名稱。
    # 3.7.3: 照片完整表單關閉「新增」（上傳一律走批次上傳精靈）；緯度、經度不在分組列加總；
    #        前台三個群組拿掉照片的 unlink 權（前台刪照片一律走 sudo 路由並檢查上傳者，
    #        原本可直接呼叫 ORM 刪掉全庫任何一張）
    # 3.7.4: 前台三個角色（老闆／主管／現場）的 ORM 寫入權收回（ir.model.access.csv 改 1,0,0,0）。前台頁面一律走 sudo＋controller 守衛寫入，不受影響；營造廠帳號不能再繞過前台直接打 RPC 改資料
    # 3.13.1（2026-12-28，淞源）：手機照片抓不到位置——Odoo 存附件時把大於 1920 的圖縮小、EXIF 整個丟掉，之後才讀 GPS 就讀不到。
    #        縮圖前先取出 GPS、縮完放回檔案（models/ir_attachment.py），所有照片入口都適用。沒有資料庫欄位異動。
    'version': '18.0.3.14.0',  # 3.14.0（2026-12-31）：照片管理拆成獨立的應用程式，不再掛在「檔案管理」底下；只動選單，模型、欄位、資料表不變。 3.13.0（2026-12-09，淞源）：後台「批次上傳照片」多一格「拍攝日期」（預設台灣的今天），補傳以前拍的照片改成當天，整批存成那天台灣時間中午；沒改＝上傳當下，與原本相同。日期換成 shot_at 的規則放在 supervision.photo._shot_at_from_local_date()，手機上傳頁共用（construction_portal 2.48.1）。只有精靈（暫存表）多一個欄位，要 -u。 3.12.0（2026-11-27，角色帳號後台 A2 下載入口）：照片批次下載精靈的勾選清單先過本人的讀取權（selected_photo_ids._origin._filtered_access），傳別人工程的照片 id 進來不會被打包。 3.11.0（2026-11-20 回復原版 5/6）：拍攝日期可以晚於現在。 3.10.0（2026-11-20）：後台照片管理（工程照片兩個選單動作帶 photo_manager_delete）不能刪來自單據（自主檢查、缺失改善、檢試驗、估驗、通報單）的照片，要回那張單據刪；每日照片等照舊可以刪。只擋這條路，單據自己刪照片、刪整張單據、刪整個工程、匯入的內嵌照片移除與刪舊匯入工程的腳本都照舊。 3.9.0（2026-11-12，S4）：工程照片補全域公司規則（security/company_rules.xml；走紀錄所屬工程的公司，子表沿父單；說明在 construction_supervision_base/security/company_rules.xml）。 3.8.0: shot_date 改台灣日期（原本是 UTC 日期，台灣 00:00–07:59 上傳的落到前一天），migration 補空值與改舊公式算錯的（公司儀表板合約 §5.3）
    'category': 'Construction/Supervision',
    'summary': '工程照片管理與 GPS 追蹤',
    'description': """
工程監造系統 - 照片管理模組
============================

此模組提供工程照片管理功能：

主要功能
--------
* 工程照片上傳與管理 (supervision.photo)
* 照片標籤分類系統 (supervision.photo.tag)
* GPS 位置記錄與追蹤
* 來源追蹤 (施工日誌、自主檢查、缺失改善等)
* 拍攝資訊記錄

技術特點
--------
* 使用 ir.attachment 存儲照片檔案
* 支援多標籤分類
* GPS 位置資訊記錄
* 完整來源追蹤機制
    """,
    'author': 'Engineering Supervision System',
    'website': '',
    'license': 'LGPL-3',
    'depends': [
        'construction_supervision_base',
        'mail',
    ],
    'data': [
        # Security
        'security/security.xml',
        'security/ir.model.access.csv',
        'security/company_rules.xml',  # 全域公司隔離（S4）
        # Wizard 必須排在所有 views 之前：supervision_project_views.xml 等多個
        # 視圖用 %(action_photo_upload_wizard)d 引用這裡的 action，
        # 排在後面會噴 "External ID not found in the system"。
        'wizard/supervision_photo_upload_wizard_views.xml',
        # 同上：supervision_photo_views.xml 的清單頂端用
        # %(action_photo_download_wizard)d 引用這裡的 action
        'wizard/supervision_photo_download_wizard_views.xml',
        # Views (photo_views first for action reference)
        'views/supervision_photo_views.xml',
        'views/supervision_photo_tag_views.xml',
        'views/supervision_photo_category_views.xml',
        'views/supervision_project_views.xml',
        'views/menu.xml',
        # Master data (loaded after views so menus can reference actions)
        'data/supervision_photo_category_data.xml',
    ],
    'demo': [],
    'installable': True,
    'application': True,
    'auto_install': False,
    'sequence': 25,
}
