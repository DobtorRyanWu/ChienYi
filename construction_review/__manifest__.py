# -*- coding: utf-8 -*-
{
    'name': '工程監造系統 - 送審管制模組',
    # 附件自動歸類：掛 supervision.attachment.mixin，上傳的附件自動帶所屬工程與文件分類
    # 1.3.0: 計畫書管制表項次自動編號與唯一性檢查
    # 1.4.0: 新增 review_document_no（審查函號）——來源管制表的「審查日期」格子
    #        是「日期＋監造審查發文字號」兩行，舊版只接得住日期，
    #        文號只能擠進審查意見（把真正的審查意見擠掉）或丟掉。
    # 1.4.2: 前台三個角色（老闆／主管／現場）的 ORM 寫入權收回（ir.model.access.csv 改 1,0,0,0）。前台頁面一律走 sudo＋controller 守衛寫入，不受影響；營造廠帳號不能再繞過前台直接打 RPC 改資料
    # 1.4.3: 前台成員讀取規則補到掛在工程底下的業務資料（老闆另加公司範圍）：原本前台讀得到、沒有任何前台規則，非成員經 RPC 讀得到別案：計畫管制、送審
    'version': '18.0.1.10.1',  # 1.10.1（2026-11-27，對照舊系統後修正）：兩個日期欄位的標籤改回舊系統的意思——review_date＝「送審-實際日期」、final_review_date＝「審查日期」（2026-01 起是對調的；舊資料照欄位名搬、管制表樣板也照舊系統印，所以舊資料在表單上兩個日期是反的）。表單與清單上兩個欄位的位置跟著對調，畫面看起來不變；送審延遲天數、送審已逾期、逾期天數、附件資料夾名稱的日期改看實際送審日期（review_date）。資料不搬、不加任何檢查。migration 重算既有記錄的送審延遲天數。注意：在後台照舊標籤填過的記錄，兩個日期會是反的。 1.10.0（2026-11-27，淞源 11-26「什麼時候要送、實際什麼時候送、有沒有逾期」）：材料設備送審新增「送審已逾期」（預定日已過、還沒填實際日、狀態編輯中）與「逾期天數」（今天－預定日），都不儲存、每次以今天算；清單逾期整列變紅並多「延遲天數」「逾期天數」兩欄、搜尋多「送審已逾期」篩選、表單逾期時顯示逾期天數。公司儀表板與手機的期限待辦另由 construction_portal 2.38.0 把它列為來源。沒有資料庫欄位異動。 1.9.0（2026-11-22，鈺鈞補列、使用者決定，清單 RV-06）：新建送審記錄、還沒存檔時也能填最終審查日期（原本表單上 readonly="id == False"）。
    #        1.8.0（2026-11-20 回復原版 4/6）：新增送審時已結案／終止的工程也選得到。 1.7.0（2026-11-20 回復原版 3/6）：已完成的送審記錄可以刪。 1.6.0（2026-11-18，S5）：計畫書送審管制補全域公司規則（security/company_rules.xml）。 1.5.1（2026-11-16）：送審編號依工程所屬公司取號（ir.sequence._next_by_code_for_project）。 1.5.0（2026-11-12，S4）：送審補全域公司規則（security/company_rules.xml；走紀錄所屬工程的公司，子表沿父單；說明在 construction_supervision_base/security/company_rules.xml）。
    'category': 'Construction/Review',
    'summary': '工程監造材料送審管制與追蹤',
    'description': """
工程監造系統 - 送審管制模組
============================

此模組提供工程材料送審管制功能：

主要功能
--------
* 送審管制 - supervision.review.application
* 計畫書管制表 - supervision.plan.control
  (監造計畫、職安衛計畫、整體施工/品質計畫、營造綜合保險等的送審與核定追蹤；
  欄位結構同時可容納分項計畫與施工圖送審，目前只啟用計畫書)
* 材料型錄、樣品、測試報告送審追蹤
* 審查結果管理 (合格/條件式通過/不合格)
* 廠驗與取樣試驗管理
* 歸檔編號管理

技術特點
--------
* 完整狀態流程 (draft -> submitted -> reviewing -> approved/rejected)
* 送審日期追蹤 (預定/實際)
* 支援多種送審資料類型
* 附件管理
* 多公司資料隔離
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
        # Data
        'data/ir_sequence_data.xml',
        # Views
        'views/review_application_views.xml',
        'views/plan_control_views.xml',
        'views/menu.xml',
    ],
    'demo': [],
    'installable': True,
    'application': False,
    'auto_install': False,
    'sequence': 15,
}
