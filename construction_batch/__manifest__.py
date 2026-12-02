# -*- coding: utf-8 -*-
# Copyright 2024-2025 Engineering Supervision System
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

{
    'name': '工程監造系統 - 批次操作',
    # 2.7.3: 修「設了日期區間 + 有記錄日期空白時，按下載跳 UncaughtPromiseError」——
    #        _get_download_action() 缺 views，被塞進 display_notification 的 next 後
    #        不會經過 clean_action 補值，前端 action.views.map 直接掛掉
    'version': '18.0.2.14.0',  # 2.14.0（2026-12-02，甘特圖第五段）：工程預定進度表改成自動帶工作項目與長條（construction_template 3.23.0）之後，這裡跟著改兩處——批次下載中心那段「工作項目與甘特長條需自行填寫」的說明改掉；竣工打包只有在工程還沒有任何工項填預定日期時才把這張表算成空白表單（有預定日期就算有資料）。沒有資料庫欄位異動。 2.13.0（2026-11-30，淞源 1126 清單 m1126-07「竣工打包補完整」）：竣工打包精靈新增 10 個勾選——檢試驗（附表11、材料試驗報告）、缺失改善處理紀錄、送審（附表7）、進度（預定進度表、進度報告）、驗收、通報單、估驗明細與照片、契約附表、單據附件（檢試驗／送審／送審計畫）、公文附件；全部接各模組現成的樣板套印（template_render.render），不重寫表單產出。模組沒裝的類別（用模型在不在判斷、不加相依）勾選不可勾、打包略過；讀不到的類別、單一匯出失敗的項目寫進壓縮檔裡的「未收錄說明.txt」，其他照打；只有空白表頭的契約附表、預定進度表不算「有資料」。資料庫欄位：只有精靈（TransientModel）新增布林欄位，沒有正式資料表異動。 2.12.0（2026-11-27，角色帳號後台 A2 下載入口）：批次下載與竣工打包開給唯讀角色帳號——找樣板改走 construction_template 的 _export_template_model；日誌清單彙總的提交人姓名、竣工打包的照片附件以 sudo 讀（都只限本人查得到的日誌與照片）。後台人員行為不變。 2.11.0（2026-11-12，淞源 1110 會議 C12）：竣工打包精靈——選工程，一包 zip：施工日誌、估驗計價、管制表、自主檢查表（樣板套印，與批次下載同一條路）、工程文件、照片，各自一個資料夾；附清冊（每個檔一列）與缺漏清單（工作天沒有日誌、未完成的日誌／估驗、估驗期別跳號、沒有照片的檢查、未上傳的應交文件）。空工程不產空檔；份數與大小超過上限會停下來說明怎麼分批。 2.10.0: 新北市政府工程契約附表（construction_template 3.7.0）——下載類型新增「契約附表」（只帶表頭的 8 張：施工計畫／品質計畫審查意見表、品管人員／工地相關人員登錄表、專任工程人員督察紀錄表、施工日誌之技術士簽章表、施工品質評量表、土石方運送附件），工程案件層級、不篩日期；計畫送審表單加「匯出計畫送審核章表」（附表6-2）、材料送審表單加「匯出材料設備申請及審查紀錄表」（附表7）——兩個模型屬 construction_review，construction_template 不依賴它，所以掛在這個模組。不篩日期的類型（契約附表、工程預定進度表）匯出時不帶起訖日期（畫面上藏起來的舊值不能影響填表日期與進度）。 2.9.1: 修「開啟報表/下載就 KeyError: None」——2.8.0 的 field=None 只補了讀取端三處，onchange 清空、action_reset 重設仍直接迭代 RECORD_SOURCES；改為統一迭代 SELECTION_FIELDS，並新增 tests/。 2.9.0: 通報單「依篩選條件自動選取」排除退單（construction_notification_slip 18.0.3.0.0 新增退單狀態），手動挑選不受限。 2.8.0: 下載中心新增「自主檢查表（單張）」——一張檢查紀錄一份 Word、多筆打包 zip。它與既有類型有兩點不同：(a) 模型是動態的（一般式/預約式由工程案件的 project_type 決定），所以新增 _record_model() 當單一入口，_get_record_domain/_get_records/_date_source 全部改用它；(b) 樣板來自檢查類型上傳的檔而非 document.template，所以不能沿用「一個專案查一次樣板」的快取，改為逐筆呼叫render_inspection_form()。另外它不提供手動選取（兩式是不同模型，一個 M2M 裝不下），field=None，相關三處都補了 None 判斷。 2.7.2: 預覽摘要拿掉多餘的日期欄位備註
    'category': 'Construction/Supervision',
    'summary': '報表 / 下載中心：各式正式表單的統一下載入口',
    'description': """
批次操作模組
============

「報表 / 下載」中心，把散落在各表單 header 的樣板匯出收攏成單一入口。

主要功能
--------
* 批次下載精靈 (batch.download.wizard)，支援 10 種下載類型：
    - 通報單（預約式工程施工回報單）
    - 施工日誌（監造日報表一/二、施工日誌一/二營造版）
    - 送審管制表
    - 計畫書管制表（計畫書送審管制總表，含工程保險）
    - 自主檢查（自主檢查總表）
    - 缺失改善（缺失管制表、矯正與預防處理紀錄）
    - 檢(試)驗管制紀錄（全案彙總表）
    - 估驗計價表（計價單、估驗詳細表、估驗照片）
    - 進度報告（general.progress.report）
    - 工程預定進度表（只帶工程名稱與工期，工項需自行填寫）

* 支援功能
    - 日期區間篩選（透過 context 傳給 construction_template 的對照表）
    - 輸出格式：正式表單（樣板套印）／清單彙總（Excel）
    - 多筆自動 ZIP 打包

設計說明
--------
* 正式表單一律呼叫 construction_template 的 get_template_for_report()
  與 template_render.render()，與各表單 header 匯出按鈕走同一條路，
  不自行產生版面
* 使用 TransientModel 精靈模式
    """,
    'author': 'Engineering Supervision System',
    'website': 'https://github.com/engineering-supervision',
    'license': 'LGPL-3',
    'depends': [
        'construction_supervision_base',
        'construction_daily_log',
        'construction_payment',
        # 樣板套印引擎（正式表單的產出全靠它）
        'construction_template',
        # 下列模組提供各下載類型的資料來源模型。不宣告的話，使用者選到該類型
        # 才會在 runtime 炸 KeyError，而不是安裝時就擋下來。
        'construction_general',       # general.progress.report / 一般式缺失
        'construction_quality',       # 自主檢查、預約式缺失
        'construction_test',          # supervision.test.record
        'construction_review',        # supervision.review.application
        'construction_notification_slip',   # reservation.notification.slip
    ],
    'data': [
        # Security
        'security/ir.model.access.csv',
        # Wizards
        # 預覽的 view 要先載入：batch_download_wizard 的 action_preview() 用 env.ref
        # 取它的 id，而精靈自己的 view 沒有這個相依關係
        'wizard/batch_download_preview_views.xml',
        'wizard/batch_download_wizard_views.xml',
        # Views
        'views/menu.xml',
        # 竣工打包精靈（淞源 C12）：選單掛在「報表 / 下載」底下，所以排在 menu.xml 之後
        'wizard/completion_package_wizard_views.xml',
        # 計畫送審、材料送審表單上的契約表單匯出按鈕（附表6-2、附表7）
        'views/contract_form_export_views.xml',
    ],
    'installable': True,
    'auto_install': False,
    'application': True,
    'sequence': 50,
}
