# 各工作線要加的模型檔由主迴圈依回報在此 import（合約 §10）
# 線 A1：讀取範圍與拒寫、營造廠歸屬
from . import rule_scope
from . import contractor_attribution
# 線 A1'：帳號設定、允許公司同步、session 旗標、選單允許清單
from . import res_users_guard
from . import project_company_sync
from . import ir_http
from . import ir_ui_menu
# 線 A3：選裝模組模型的營造廠主管讀取 ACL（合約 §0b-10）
from . import optional_access
# 線 B：政府辦公日曆、工程工作天、指標
from . import official_calendar
from . import project_workday
from . import res_company
from . import project_dashboard
# 線 C：單一工程頁區塊、看板設定
from . import progress_dashboard_ext
# 線 E：控台取資料方法（合約 §8.1）
from . import console_overview
from . import console_usage     # 2026-12-11 小控台第 D 段：控台取使用度
# 線 I：受限帳號不在公開頻道、讀不到內部備註時訊息搜尋不出錯（合約 §0b-25）
from . import restricted_mail
# 線 I：伺服器動作也是呼叫自訂方法的路（合約 §0b-24）
from . import server_action_gate
# 主迴圈 11-06：新建公司的畫面必選公司類型（合約 §0b-30）
from . import company_type_choice
# S3（2026-11-11）：受限帳號唯一清單（解除安裝硬擋、換版工具 qd.py、runbook 共用）
from . import restricted_accounts
# 淞源 C9（2026-11-12）：統計圖表頁的資料（柱狀／圓餅／雷達）
from . import dashboard_charts
# 淞源 C5（2026-11-12）：總覽頁的期限待辦與每月估驗
from . import dashboard_deadlines
# 甘特圖第二段（2026-12-01）：單一工程頁的時程卡片
from . import dashboard_timeline
# 淞源 C6（2026-11-13）：外部標案、標案地圖的定位（地圖上點、地點文字自動定位）
from . import external_tender
from . import project_geo
from . import role_button_hide    # 2026-11-28：角色帳號看不到按了會被擋的按鈕（get_view 後處理，判斷用方法閘門本身）
from . import partner_guard     # 2026-12-10 權限開關表段 3b：別家公司的人寫入時，對象要看得到、改完還在範圍內
from . import calendar_reply    # 2026-12-11 權限開關表段 3：別家公司的人回覆自己的邀請（不放寬行程的「改」）
