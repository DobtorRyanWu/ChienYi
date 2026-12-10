# -*- coding: utf-8 -*-
{
    'name': '工程監造系統 - 一般式工程管理',
    # 2.1.0: 缺失照片刪不掉修正（attachment_id ondelete restrict→set null、
    #        照片行 write/unlink 拆鎖、註冊進 supervision.photo 反向級聯、
    #        缺失本體 unlink 先 ORM 刪照片行避免 PG cascade 留孤兒）
    # 3.0.0: 照片收斂 —— 移除 general.defect.improvement.photo 照片行模型與
    #        兩個 legacy M2M；照片改用 One2many 直接指向 supervision.photo
    # 3.1.0: 一般式缺失後台照片頁籤加上批次上傳精靈按鈕（矯正前／中／後各一顆）
    # 3.2.0: 一般式缺失三階段照片改垂直排列 + 共用看板
    # 3.3.0: 同上，關掉照片頁籤的「加入」按鈕
    # 附件自動歸類：掛 supervision.attachment.mixin，上傳的附件自動帶所屬工程與文件分類
    # 3.5.0: 自主檢查轉缺失單不再自動帶 responsible_company_id
    #        （自主檢查的承攬廠商已改為純文字，見 construction_quality 4.6.0）
    # 3.5.1: 缺失單精靈補訊息 —— 自主檢查的量測列不合格會讓 has_defect 為真，
    #        但精靈只能從檢查項目建（量測列沒有項目名稱可當缺失描述）。
    #        原本會回「所有缺失項目皆已建立缺失改善單」，與事實不符。
    # 3.5.2: 序列 data 加 noupdate：-u 不再把序列重置成 1（當月靜默重號）
    # 3.5.4: 一般式缺失清單「已逾期」改 column_invisible（原本整欄空白）；損益看板的圖表外掛改用本機內建，不連外部 CDN
    # 3.5.5: 前台三個角色（老闆／主管／現場）的 ORM 寫入權收回（ir.model.access.csv 改 1,0,0,0）。前台頁面一律走 sudo＋controller 守衛寫入，不受影響；營造廠帳號不能再繞過前台直接打 RPC 改資料
    # 3.6.0（2026-11-10，S1 後台角色帳號）：即時損益 get_profit_loss_data 先 check_access 工程、回傳 can_edit（畫面支出欄依此唯讀）；
    #        缺失定義欄位鎖改看 _is_backend_staff()（原本看 share，內部唯讀帳號會被放行）
    'version': '18.0.3.13.1',  # 3.13.1（2026-12-10，審查重現）：紙本不合格的檢查單已經有缺失單時，「建立缺失改善」改成打開既有那張，不再每按一次多一張（精靈開兩次也只建一張）。只改 Python。 3.13.0（2026-12-10，淞源吳宗駿書面需求第 3 項）：施工自主檢查統計表（選工程與日期區間 → 每種檢查類型一列：編號、施工項目、檢查次數、合格次數、不合格次數、備註；清單有合計、可匯出）＋條形圖（畫統計表那幾列，每種施工項目一根，預設檢查次數、可切成合格／不合格次數；統計表與條形圖可互相切換）；新增「不合格追蹤」動作（一般式缺失改善全部，給 construction_company_dashboard 的「檢驗紀錄」選單用）；紙本檢查結果不合格、又沒有逐項缺失時，「建立缺失改善」照樣開精靈選監造／營造，確認後依這張檢查建一張缺失單並打開（以前會跳「所有缺失項目皆已建立缺失改善單」）。只有兩個暫存模型，沒有正式資料表異動。 3.12.2（2026-12-06）：一般式缺失單「編號資訊」說明框多一條：前綴改了，舊的單怎麼換成新前綴（當日序號先改成沒用過的數字存檔、再改回來存檔）；只改畫面。缺失編號不再全庫唯一、前綴格式限制拿掉在 construction_quality 18.0.6.22.0。 3.12.1（2026-11-24，pg18 本地、尚未進 repo）：進度報告的累計預定／實際改用進度模組的共用算法（到期間結束日，含當天），跟首頁、進度曲線、印出來的日報同一個數字；以前預定取期間結束日所在那一段結束時的值、實際含期間結束日之後的日誌。沒裝 construction_progress 照舊。不需要 migration（舊報告按「同步」才會更新）。 3.12.0（2026-11-22，使用者逐條決定，對照鈺鈞的意見表）：加回一般式缺失「改善期限不得早於發現日期」「通知改善日期不得早於發現日期」（清單 DF-11）。
    #        3.11.0（2026-11-20 回復原版 補 2，使用者決定拿掉）：一般式缺失離開草稿後，缺失說明、類別、嚴重度、發現日期、檢查類型不再鎖（原本擋監造方後台人員以外的帳號）。 3.10.0（2026-11-20 回復原版 5/6）：缺失的期限、通知日不再跟發現日比先後；進度報告期間不再比對起迄。 3.9.0（2026-11-20 回復原版 3/6）：一般式缺失不是草稿也能刪。 3.8.3（2026-11-20）：刪整張缺失單時照片照刪（從照片管理動作帶進來的 photo_manager_delete 不算）。 3.8.2（2026-11-16）：單號依工程所屬公司取號（ir.sequence._next_by_code_for_project），欄位預設值改「/」。 3.8.1（2026-11-13）：缺失改掛工程／改日期時重新取當日序號的測試（tests/test_defect_resequence.py）；程式不變，實作在 construction_quality 的 construction.daily.defect.mixin。
    # 3.8.0（2026-11-12，S4）：一般式缺失補全域公司規則（security/company_rules.xml，走 project_id.company_id；原本的公司隔離是 Internal User 群組規則，被「工程後台使用者 (1=1)」OR 掉）。 3.7.1（2026-11-11，S3 fix1）：公司規則檔頭註解收成一份（說明在 construction_supervision_base/security/company_rules.xml），規則本體不變。 3.7.0（2026-11-11，S3）：進度報告（＋明細）、即時損益（＋成本列）、損益支出補全域公司規則（security/company_rules.xml；原本的公司隔離是 Internal User 群組規則，被「工程後台使用者 (1=1)」OR 掉）。  # 3.6.1（2026-11-11，S2）：缺失類型改看 res.users._construction_org_side()。 3.5.6（2026-11-06）：缺失表單「複查資訊」加「成果確認」（construction_quality 6.7.0 的 outcome_result）
    'category': 'Construction/General',
    'summary': '一般式工程專用管理模組',
    'description': """
工程監造系統 - 一般式工程管理
============================

此模組提供一般式工程的專屬管理功能：

主要功能
--------
* 一般式自主檢查擴展 - 增加與缺失改善的整合
* 一般式缺失改善 - 獨立於通報單的缺失追蹤與改善
* 進度報告 - 定期記錄工程進度與施工狀況
* 即時損益 - 計算與追蹤工程即時損益

技術特點
--------
* 適用於 project_type = 'general' 的工程案件
* 完整的狀態流程與工作流
* 多公司資料隔離
* 與品質管理模組整合
    """,
    'author': 'Engineering Supervision System',
    'website': '',
    'license': 'LGPL-3',
    'depends': [
        'construction_supervision_base',
        'construction_quality',
        'construction_photo',
        'construction_payment',
        'mail',
    ],
    'data': [
        # Security
        # 注意：ir.model.access.csv 必須先載入，才能刪除舊群組
        'security/ir.model.access.csv',
        'security/security.xml',
        'security/company_rules.xml',  # 全域公司隔離（S3）
        # Data
        'data/ir_sequence_data.xml',
        'data/ir_cron_data.xml',  # 缺失逾期狀態更新與通知（原掛 NCR，改掛一般式）
        # Views
        'views/general_defect_improvement_views.xml',
        'views/general_progress_report_views.xml',
        'views/general_realtime_profit_views.xml',
        'views/general_self_inspection_extend_views.xml',
        'views/create_defect_wizard_views.xml',
        'views/self_inspection_stat_views.xml',
        'views/menu.xml',
        'report/print_reports.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'construction_general/static/src/components/profit_loss_dashboard/profit_loss_dashboard.js',
            'construction_general/static/src/components/profit_loss_dashboard/profit_loss_dashboard.xml',
        ],
    },
    'demo': [],
    'installable': True,
    'application': False,
    'auto_install': False,
    'sequence': 15,
}
