# 線 A1：讀取範圍與拒寫、營造廠歸屬、監造方不變
from . import test_scope_rules
from . import test_attribution
from . import test_supervision_unchanged
# 線 A1'：帳號設定、選單允許清單
from . import test_account_setup
from . import test_menu_allowlist
# 線 B：工作天、指標
from . import test_workday
from . import test_dashboard_indicators
# 線 C：後台畫面
from . import test_dashboard_views
# 線 D：前台公司儀表板、前台審核按鈕隱藏
from . import test_portal_dashboard
# 線 E：控台取資料方法
from . import test_console_overview
from . import test_console_usage
# 線 F1：RPC 呼叫路徑（覆寫保留 _api）
from . import test_rpc_dispatch
# 線 F1：合約 §0b-20（檢試驗預警歸工程層級、營造方藏入口）
from . import test_contract_0b20
# 線 F1：範本使用者加群組不推給受限帳號（合約 §10 F 列的風險）
from . import test_template_groups
# 主迴圈 11-06：呼叫端自帶的 context 旗標不能打開範圍規則
from . import test_context_spoof
# 主迴圈 11-06：本庫主公司不算營造廠（新庫 1 號公司預設是施工廠商）
from . import test_main_company_not_contractor
# 線 H：呼叫端給的關聯 id 不能拿來以 sudo 讀資料（11-06 抗辯 F1–F6、F9，各種帳號）
from . import test_relational_input_guard_roles
# 線 I：受限帳號收回能力（精靈、自訂方法閘門、公開頻道、內部備註、共用篩選、回填、歸屬約束；合約 §0b-24～26）
from . import test_restricted_capabilities
from . import test_method_gate_http
from . import test_invited_docs  # 合約 §0b-29 受邀協作
from . import test_company_type_choice  # 合約 §0b-30 新建公司必選類型
# 主迴圈 11-06：「儀表板」App 的兩個入口（合約 §0b-32）
from . import test_spreadsheet_dashboard
# 主迴圈 11-07：雛型版三頁（總覽／單一工程／標案地圖）與 log_filled 合計（合約 §0b-33）
from . import test_dashboard_page
# S1（2026-11-10）：後台角色帳號（營造老闆／營造主管／監造老闆／監造主管，後台唯讀）
from . import test_role_accounts
# S1 fix2-X（2026-11-10）：角色帳號匯出估驗四份文件（construction_template 沒裝就略過）
from . import test_role_estimate_export
# S2（2026-11-11）：角色帳號的手機能力＝舊前台帳號（能力矩陣）、F5、轉換與改回、沒開 TOTP、登入導向、手機動作的通知、水位
from . import test_role_phone
# S2 fix2（2026-11-11）：對話 @ 內部同事（暫定）、意見回饋開給監造方角色帳號、沒開 TOTP 照發通知
from . import test_role_fix2
# S3（2026-11-11）：估驗類 18 個模型的全域公司隔離（規則在各模組 security/company_rules.xml）
from . import test_company_isolation
# S3：受限帳號唯一清單（dash_restricted_account_logins）與解除安裝硬擋（uninstall_hook）
from . import test_restricted_account_list
# S2 fix3（2026-11-11）：@ 沒有 email 的同事、可 @ 同事一份定義、編輯訊息收窄、意見回饋留言與驗證、受限內部帳號 RPC 只收 API key
from . import test_role_fix3
# 淞源 C10（2026-11-12）：受限帳號看公文——所屬公司＝自己的公司、後台主管再限參與的工程（沒裝 construction_office 就略過）
from . import test_office_scope
# 淞源 C7（2026-11-12）：受限帳號看行事曆——同公文，另外自己負責的事項一定看得到
from . import test_office_calendar_scope
# 淞源 C9（2026-11-12）：統計圖表頁的資料——合計＝search_count、受限帳號只數自家、閘門放行
from . import test_dashboard_charts
# 淞源 C5／C7（2026-11-12）：總覽頁的期限待辦、近期行事曆、每月估驗——誰看得到什麼、合計、閘門放行
from . import test_dashboard_deadlines
# 淞源 C6（2026-11-13）：標案地圖的定位與外部標案——誰能定位、自動定位只送地點文字、受限帳號拿不到
from . import test_map_extras
# W5 A3（2026-11-25）：公文、行事曆事項的所屬公司寫後檢查（沒裝 construction_office 就略過）
from . import test_office_write_guard_20261125
# A1（2026-11-26）：角色帳號後台開到和代操作員同一套選單——跳清單的按鈕、唯讀、共用工程、外部標案、選單
from . import test_role_backend_menus
from . import test_role_downloads   # A2（2026-11-27）：下載入口與表單匯出只放範圍合格的角色帳號、下載不超出本人範圍
from . import test_role_settings    # A3（2026-11-27）：設定類清單——系統設定底下只看得到允許的入口、一庫一客戶站的公司樣板、只能讀
from . import test_followers_20261128
from . import test_report_403_20261128
from . import test_doc_version_20261128
# 淞源 m1126-01（2026-11-30）：公司儀表板精簡——今日出工、估驗準時燈號、拿掉今日照片與檢驗待補兩欄
from . import test_dashboard_20261130
from . import test_dashboard_timeline   # 2026-12-01 工程時程頁（甘特圖第一段）：資源登記、讀的欄位、排序、總覽入口
from . import test_portal_dashboard_timeline   # 2026-12-01 前台多工程時程頁（甘特圖第四段）：列＝卡片頁的工程、橫條、分頁
from . import test_dashboard_estimate_toggle_20261204   # 2026-12-04 總覽頁估驗金額「本月｜累計」切換（淞源 m1126-30）
# 2026-12-09 分級重整：公司員工（自家公司的人，監造營造都算）——後台全部能改、手機能審核；仍受限的帳號照舊
from . import test_company_staff
from . import test_access_baseline
from . import test_access_switch
from . import test_access_switch_review
from . import test_phone_access
from . import test_phone_access_review
from . import test_partner_switch
from . import test_review_stage3
from . import test_doc_template_company_guard
from . import test_photo_attach_attribution
