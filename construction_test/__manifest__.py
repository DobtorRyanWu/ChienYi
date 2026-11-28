# -*- coding: utf-8 -*-
{
    'name': '工程監造系統 - 檢試驗管理模組',
    # 2.0.0: 照片收斂 —— related_photo_ids 從唯讀 computed 改成真 One2many，
    #        後台檢試驗表單因此才能有上傳入口
    # 2.1.0: 後台「關聯照片」頁籤補上批次上傳入口（原本只有唯讀反查，完全無法上傳）
    # 2.2.0: 關聯照片改用共用看板（原本是自訂的圖左文右卡片）
    # 2.3.0: 同上，關掉照片頁籤的「加入」按鈕
    # 2.4.0: 修「統計分析」smart button —— action_view_statistics 原本 env.ref 三個
    #        不存在的 xmlid（view_test_statistics_*），改指向真的存在的
    #        supervision.test.task.statistics 三視圖
    # 2.5.0: 配合工程會新版「材料設備檢（試）驗管制總表」，新增「預定進場日期」
    #        (expected_in_site_date)，原 in_site_date 標籤改為「實際進場日期」
    #        （技術名稱不動：_order、累計計算、匯入工具都吃它）
    # 2.6.0: 表單「基本資訊」區新增唯讀的「契約詳細表項次」(task_item_no)，
    #        由材料名稱自動帶出；套印管制表的同一欄也改以此欄位為準
    # 2.6.1: 序列 data 加 noupdate：-u 不再把序列重置成 1（當月靜默重號）
    # 2.7.0: 新北契約附表11「材料設備品質抽(查)驗紀錄表」要的欄位：供料廠商、出廠證明文件、
    #        堆置地點、抽(查)驗方式（5 個勾選＋其他說明）、樣品保存地點、送樣／試驗日期、
    #        混凝土澆置位置、試驗機構、試驗報告編號（不沿用歸檔編號，那欄實際存的是簽核紀錄）；
    #        新子表 supervision.test.record.value（試驗項目／合格值／試驗值），只給後台、
    #        全域公司隔離規則。全部可空，免 migration。後台表單新增「抽(查)驗紀錄表」頁籤。
    # 2.7.3: 前台三個角色（老闆／主管／現場）的 ORM 寫入權收回（ir.model.access.csv 改 1,0,0,0）。前台頁面一律走 sudo＋controller 守衛寫入，不受影響；營造廠帳號不能再繞過前台直接打 RPC 改資料
    # 2.7.4: 檢(試)驗記錄補前台成員讀取規則（老闆另加公司範圍）：原本庫內前台帳號讀得到每個工程的檢試驗記錄、也能留言
    # 2.7.5: 檢試驗項目、統計、預警、公式變數、頻率條件補前台成員讀取規則（不屬任何工程的共用項目照常可讀）
    'version': '18.0.2.11.1',  # 2.11.1（2026-11-28，低風險 S4-a）：檢試驗項目、頻率條件的公司隔離規則拿掉用不到的「工程空白放行」。規則隨 -u 更新。 2.11.0（2026-11-22，使用者逐條決定，對照鈺鈞的意見表）：加回「進場數量、抽樣數量不可為負數」（清單 TS-05）。
    #        2.10.0（2026-11-20 回復原版 5/6）：進場數量、抽樣數量可以是負數。 2.9.0（2026-11-20）：檢試驗項目的「關聯契約工項」（多選）算引用——刪契約工項時還連著就擋並列出、標單匯入精靈覆蓋前的引用檢查也算，精靈上新增「清除這些連結」（先列出會受影響的檢試驗項目與紀錄，確認後才清、chatter 留紀錄；精靈只加欄位、不新增資料表）；檢試驗紀錄沒選材料（契約工項）時表單上方提醒、清單加「沒有對應工項」篩選，存檔照樣放行；同一檢試驗項目同一種頻率條件只能設一次（含停用的）。 2.8.2（2026-11-16）：migration 把「/」的試驗紀錄依工程公司、依取樣日→進場日→建立日補號。 2.8.1（2026-11-16）：試驗紀錄單號依工程所屬公司取號（ir.sequence._next_by_code_for_project）。 2.8.0（2026-11-12，S4）：檢試驗項目、統計、記錄、預警、頻率條件補全域公司規則（security/company_rules.xml；走紀錄所屬工程的公司，子表沿父單；說明在 construction_supervision_base/security/company_rules.xml）。
    'category': 'Construction/Test',
    'summary': '工程監造檢試驗項目管理與管制記錄',
    'description': """
工程監造系統 - 檢試驗管理模組
============================

此模組提供工程檢試驗管理功能：

主要功能
--------
* 檢試驗項目管理 (supervision.test.standard)
  - 試驗工項/材料設定
  - 依據方法與規範要求
  - 頻率與下限設定
  - 取樣規則與條件
  - 關聯契約工項

* 檢(試)驗管制記錄 (supervision.test.record)
  - 材料進場記錄
  - 取樣記錄與累計統計
  - 抽驗人員記錄
  - 試驗結果判定
  - 歸檔編號管理
  - 檢驗報告附件

技術特點
--------
* 自動計算累計進場數量與累計取樣數量
* 自動計算取樣率
* 支援多公司資料隔離
* 完整的狀態追蹤

舊系統對應
--------
* testStandard -> supervision.test.standard
* testRecord -> supervision.test.record
    """,
    'author': 'Engineering Supervision System',
    'website': '',
    'license': 'LGPL-3',
    'depends': [
        'construction_supervision_base',
        'construction_daily_log',
        'construction_photo',
        'mail',
    ],
    'data': [
        # Security
        # 注意：ir.model.access.csv 必須先載入，才能刪除舊群組
        'security/ir.model.access.csv',
        'security/security.xml',
        'security/company_rules.xml',  # 全域公司隔離（S4）
        # Data
        'data/ir_sequence_data.xml',
        'data/ir_cron_data.xml',  # 定期任務
        'data/mail_activity_data.xml',  # 活動類型
        'data/formula_template_data.xml',  # 公式範本預建資料
        # Wizard
        'wizard/check_test_requirement_wizard_views.xml',
        'wizard/apply_formula_template_wizard_views.xml',
        'wizard/tender_import_wizard_test_links_views.xml',  # 標單覆蓋前「清除這些連結」
        # Views
        'views/test_formula_template_views.xml',  # 公式範本庫
        'views/test_standard_views.xml',  # 定義 action_test_standard
        'views/test_record_views.xml',    # 定義 action_test_record
        'views/test_warning_views.xml',   # 定義 action_test_warning（預警通知）
        'views/menu.xml',                 # 定義 menu_test_management_root，參照上述 actions
        'views/test_task_statistics_views.xml',  # 參照 menu_test_management_root
    ],
    'demo': [],
    'installable': True,
    'application': False,
    'auto_install': False,
    'sequence': 10,
}
