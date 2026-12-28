# -*- coding: utf-8 -*-
from . import test_daily_log_parser
from . import test_role_guards
from . import test_photo_access
from . import test_defect_source
from . import test_record_type_resolution
from . import test_defect_parsers
from . import test_water_level_window
from . import test_water_level_status
from . import test_inspection_type_docx_upload
from . import test_daily_log_materials  # 前台工地材料：本日數量、權限、鎖定
from . import test_daily_log_daily_progress  # 前台日誌填本日實際進度（增量），不碰匯入的累計值
from . import test_inspection_result_layout  # 自主檢查依結果欄位畫按鈕、送勾選值（環境清潔、生態保育）
from . import test_manual_fixes_20261102  # 說明書修正回歸：P1 詳情頁照片、P2 檢試驗工項、本週目標、P17 同日重複日誌
from . import test_manual_fixes_batch2_20261102  # 第 2 批：P4 P8-P16 回歸
from . import test_manual_fixes_batch3_20261103  # 第 3 批線 1：缺失日期、日誌存檔錯誤、error 參數、刪照片權限
from . import test_portal_orm_readonly  # 前台角色 ORM 寫入權收回：權限表、RPC 被擋、正當入口仍可用
from . import test_inspection_timing_multi  # 前台一次勾多個檢查時機都要存（11-06）
from . import test_contractor_scope_portal  # 公司儀表板合約 §3.6：營造方範圍與寫入矩陣（線 A2）
from . import test_portal_get_items_scope  # get-items 只回看得到的樣板（線 H，11-06 抗辯 F9）
from . import test_inspection_type_portal_scope  # 別案專屬樣板非成員讀不到（原前台規則 1=1，2026-11-16）
from . import test_portal_member_state_scope  # 前台成員規則排除未開始／終止工程（2026-11-16）
# S1（2026-11-10）：後台角色帳號在前台的危險閘門與唯讀
from . import test_role_account_gates
# S2（2026-11-11）：F 跨公司寫入驗證、G 工程編號訊息；既有手機測試換成後台角色帳號重跑（規格 I）
from . import test_role_phone_portal
from . import test_role_phone_rerun
# 淞源 C1（2026-11-12）：手機日誌詳情頁列出當天已完成的自主檢查
from . import test_daily_log_day_inspections
# 淞源 C5（2026-11-12）：期限待辦彙整——排序、燈號門檻、件數、台灣日期、工程範圍、讀不到的來源
from . import test_project_deadline
# 淞源 C8（2026-11-12）：期限提醒的每日排程——兩階段、不重複、辦完不提醒、改期限重來、不寄 email
from . import test_deadline_reminder
from . import test_low_fixes_20261116  # 11-16 六件 low：展延送出 savepoint
from . import test_inspection_create_type_scope  # 建立自主檢查時 POST 的樣板 id 要過可見性（2026-11-16）
from . import test_photo_nearby_route  # 附近照片路由缺 import math（2026-11-16）
from . import test_eagle_parity_20261120  # 回復原版：開口合約沒有進度表的前台情境（1118 會議，2026-11-20）
from . import test_boss_type_rule_domain_20261125  # 前台老闆樣板規則 domain（2026-11-25 W5 A1）
from . import test_w5_portal_20261125  # W5 甲組：預約式檢查結果對應鍵、JS 段落名稱跳脫（2026-11-25）
from . import test_deadline_label_20261128
from . import test_daily_log_day_tests_20261130  # 11-30：日誌頁列出當天檢試驗（m1126-14）
from . import test_portal_review_page_20261201
from . import test_project_timeline  # 單一工程的時程彙整：工期、缺失、通報單、行事曆等泳道（甘特圖第二段，2026-12-01）
from . import test_portal_timeline_page_20261201  # 手機工程時程頁：版面換算、路由權限、樣式守則（甘特圖第四段，2026-12-01）
from . import test_contract_amount_locked_20261202  # 有已套用變更單後前台不能改契約金額（2026-12-02，2.47.0）
from . import test_inspection_pdf_and_caption  # 手機列印（PDF）與逐張改照片說明的守衛（淞源 1126，2026-11-30）
from . import test_photo_upload_location  # 照片各讀各的位置，不共用第一張的（淞源 2026-12-28）
from . import test_photo_upload_shot_date  # 手機上傳頁的拍攝日期要真的存進去（淞源 2026-12-09）
from . import test_portal_skin  # 手機前台換皮膚：只改自己的、沒選就是原版、樣式守則（2026-12-23）
from . import test_portal_hud_day_20261224  # 新增自主檢查頁的頂列少了「開工第幾天」（2026-12-24）
from . import test_schedule_reminder  # 施工排程、會議、會勘前一天的站內提醒（1223 會議 m1223-11，2026-12-24）
