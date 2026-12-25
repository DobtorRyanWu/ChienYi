# -*- coding: utf-8 -*-
# Copyright 2024-2025 Engineering Supervision System
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).

{
    "name": "工程監造系統 - 施工日誌",
    # 2.0.0: 照片收斂 —— photo_ids 從 M2M(ir.attachment) 改成 One2many(supervision.photo)
    # 2.1.0: 後台照片頁籤加上批次上傳精靈按鈕（鎖定且未解鎖時隱藏）
    # 2.2.0: 照片頁籤改用共用看板
    # 2.3.0: 同上，關掉照片頁籤的「加入」按鈕
    # 2.4.0: 契約工項 actual_qty 改由施工日誌自動計算（只計已確認日誌）
    # 2.6.0: 同上，補 post-migration 重算既有工項的 actual_qty 與下游金額/完成率
    #        （欄位早就存在，Odoo 不會自動排程重算）
    # 2.8.0: 新增施工項目精靈的「已選工項」清單加上父工項欄（與選取對話框一致）
    # 2.9.0: 新增「營造業特定項目」頁籤（daily.log.specific.item），
    #        欄位與工地材料管理相同：項目/單位/契約數量/本日完成數量/累計完成數量/備註
    # 2.9.1: 「營造業特定項目」頁籤改排到施工日誌明細之後、工地材料管理之前
    #        （page 的 sequence 屬性在 Odoo 18 不參與排序，只能靠 XML 文件順序）
    # 2.9.2: 日誌的「報備單（通報單）」下拉排除退單的通報單
    #        （construction_notification_slip 18.0.3.0.0 新增退單狀態）
    # 2.10.0: 新增「契約材料清單」（construction.contract.material，每案一份，來源是 PCCES
    #         契約檔的契約資源統計表）。標為「重要材料」的項目在建立施工日誌時自動帶入第三節
    #         「工地材料管理概況」（名稱/單位/契約數量），現場只填本日數量；連結列的累計由
    #         daily.log.material 依日期顯式重算（補登、刪除、改日期都會重算；未連結的人工手填列
    #         完全不受影響）。日誌新增「帶入重要材料」按鈕；清單新增「套用到未鎖定日誌」。
    #         清單有全域公司隔離規則、前台群組沒有讀權（前台一律 sudo 讀）：jt 是多家公司共用的庫，
    #         清單含契約單價。
    # 2.10.4: 日誌標題固定用中文日期格式，不再因重算當下沒帶語言變成英文；migration 重算既有日誌標題；完整名稱的工程名稱固定讀中文那格
    # 2.10.5: 同一人同一天的重疊檢查讓前台匯入補傳放行（context DAILY_LOG_IMPORT_ALLOW_SAME_DAY）
    # 2.10.6: 前台三個角色（老闆／主管／現場）的 ORM 寫入權收回（ir.model.access.csv 改 1,0,0,0）。前台頁面一律走 sudo＋controller 守衛寫入，不受影響；營造廠帳號不能再繞過前台直接打 RPC 改資料
    # 2.11.0: 公司儀表板（合約 §13-8）：日誌解鎖 can_unlock 拿掉 hr 管理群組（hr.group_hr_manager 不再能解鎖），其他分支不變；沒有 schema 變更
    # 2.18.1（2026-12-24，反重力驗收後修正）：來源是「施工日誌」但沒掛日誌的照片（日誌刪掉後留下的、手機上傳時選施工日誌的）也掛得回去
    # 2.18.2（2026-12-25，第三次驗收後修正）：已歸屬營造廠的照片只掛同一家的日誌、好幾家共用的工程不猜，掛不上的寫明原因；刪日誌時清掉「依日期掛上」的記號
    "version": "18.0.2.18.2",  # 2.18.0（2026-12-24，1223 會議 m1223-04）：工程表單「工程照片」頁多「掛到施工日誌」——沒有單據的一般照片依拍攝日期掛到同工程同一天的日誌；同一天有好幾張日誌時掛到唯一有寫工作摘要的那一張，分不出來的列出來不掛（要掛就由人選掛到誰填的那張）；可重複按、可整批取消。刪日誌改成只解除連結、不再連照片一起刪（supervision_photo.daily_log_id 的 ondelete 由 cascade 改 set null）。多一個欄位 daily_log_by_date，要 -u，不需要 migration。 2.17.0（2026-11-20 回復原版 補）：整包項（is_lump_sum）可以選進日誌明細（模型約束、工項下拉、日誌上「新增工項」挑選視窗都只排除比例項）；舊系統「式」的費用項在日誌裡照樣有數量欄，且舊系統轉進來的工程大多數工項被標成整包項。 2.16.0（2026-11-20 回復原版 5/6）：本日完成數量可以是負數。 2.15.0（2026-11-20 回復原版，1118 會議）：日誌不再因為超過 14 天而鎖定（修改、刪除、明細、材料、前台都不擋）；滿 14 天還在編輯中的日誌由排程自動標成已填寫（原本是轉自動鎖定，計算上等價）；migration 把既有「自動鎖定」改回「已填寫」。 2.14.0（2026-11-20；origin 上原編 2.13.0，與本機另一批異動的版號相撞，合併時重編）：同一工程同一天只能一張日誌、不分填表人（重複檢查拿掉 employee_id、改 sudo 找；前台匯入補傳的 context 例外保留）；日誌日期不能早於工程的契約開工日（約束）；日誌建立後不能改日期（write 擋、後台日期欄 readonly="id"）；日誌明細的工項下拉、日誌上「新增工項」挑選視窗（daily_log_add_items_wizard_views.xml 兩處，瀏覽器點測時補）排除比例項（tax_misc_rate）與整包項（is_lump_sum），新增明細或改工項時也擋（只看工項欄，既有舊列改其他欄位不受影響）。 2.13.0（2026-11-18，S5）：週施工排程（＋明細）補全域公司規則（security/company_rules.xml）。 2.12.2（2026-11-16）：已鎖定（超過 14 天未解鎖）日誌的明細不能新增／修改／刪除、不能搬進搬出（daily.log.line 守衛，唯一放行是本交易剛建立的日誌）；action_revert_to_draft 遇鎖定日誌直接擋。 2.12.1（2026-11-16）：天氣列日期檢查改比對日誌日期 log_date（原本讀已移除的 date_start／date_end 而 AttributeError）。 2.12.0（2026-11-12，S4）：施工日誌、明細、材料、特定項目、天氣補全域公司規則（security/company_rules.xml；走紀錄所屬工程的公司，子表沿父單；說明在 construction_supervision_base/security/company_rules.xml）。 2.11.1（2026-11-11，S2）：can_unlock 改看 res.users._portal_review_visible()（審核類，含不是營造方），加 depends_context('uid')
    "category": "Construction/Supervision",
    "summary": "施工日誌管理 - 參考 hr_timesheet_sheet 設計模式",
    "description": """
施工日誌模組
============

此模組提供施工日誌管理功能，參考 hr_timesheet_sheet 的 Sheet 聚合模式設計。

主要功能
--------
* 施工日誌表單 (daily.log.sheet) - 聚合多日日誌
* 施工日誌明細 (daily.log.line) - 繼承 account.analytic.line
* 每日天氣紀錄 (daily.log.weather)
* 四態工作流程：新建 -> 草稿 -> 待審核 -> 已核准
* 多公司資料隔離 (施工廠商只能看自己公司的日誌)
* 與 hr_timesheet 整合

參考設計
--------
* hr_timesheet_sheet: Sheet 聚合模式 + 審核流程
* account.analytic.line: 工時表行整合
    """,
    "author": "Engineering Supervision System",
    "website": "https://github.com/engineering-supervision",
    "license": "LGPL-3",
    "depends": [
        "construction_supervision_base",
        "construction_notification_slip",
        "construction_photo",
        "hr_timesheet",
    ],
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "security/contract_material_security.xml",
        "security/company_rules.xml",  # 全域公司隔離（S4）
        "data/mail_activity_data.xml",
        "data/daily_log_cron.xml",
        "wizard/daily_log_unlock_wizard_views.xml",
        "wizard/daily_log_add_items_wizard_views.xml",
        "wizard/weekly_schedule_add_items_wizard_views.xml",
        "wizard/daily_log_photo_attach_wizard_views.xml",
        "views/daily_log_views.xml",
        "views/contract_material_views.xml",
        "views/construction_weekly_schedule_views.xml",
        "views/menu.xml",
        "report/daily_log_report.xml",
    ],
    "installable": True,
    "auto_install": False,
    "application": False,
    "sequence": 10,
}
