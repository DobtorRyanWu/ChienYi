# -*- coding: utf-8 -*-
"""受限帳號的自訂方法閘門：判定（合約 §0b-24；線 I）。呼叫路徑的攔截在 controllers/method_gate.py。

受限帳號＝res.users._dash_is_restricted()（全系統唯一一份）：營造方（後台營造廠主管、前台營造帳號）、控台讀取帳號、後台角色帳號。
營造廠主管與控台讀取帳號隱含 base.group_user，於是繼承了內部帳號「從外部呼叫每個自訂模組公開方法」的路徑；
這些方法裡常以 sudo 讀寫（ir.rule 擋不到，11-06 抗辯：資料夾上傳精靈改掛任意附件），逐一檢查一定會漏，
所以把能力拿掉（judgment-rubrics L4：多加一道檢查不如把能力拿掉）：

外部呼叫的方法，只要**模型類別 MRO 上任何一層定義了這個名稱的類別**來自自訂模組（CORE_ADDONS_DIR 之外），就拒絕。例外：
* ORM_READ_API：ORM 的讀取／介面 API（名稱照放行）。
* ORM_WRITE_API：寫建刪的名稱照放行，交給拒寫規則（rule_scope）拒。
* DASHBOARD_METHODS：儀表板自己的方法，(模型, 方法) 逐一列。
* ROLE_ONLY_METHODS：只放後台角色帳號（_is_role_account）的方法，(模型, 方法) 逐一列；營造廠主管、控台讀取、前台營造帳號照擋。
* ROLE_NAV_METHODS：同上，只放後台角色帳號；表單上「跳到相關清單」的按鈕（A1，2026-11-26）。
* ROLE_DOWNLOAD_METHODS（A2）、ROLE_LINKED_DOC_METHODS（2026-11-28，線上文件唯讀）：同上，只放範圍合格的角色帳號。
* NARROWING_ONLY_OVERRIDES：本模組自己只做收窄的覆寫（message_post、message_notify）不算自訂實作；
  USER_DECIDED_OVERRIDES：本模組照使用者決定放寬的覆寫（@ 建議名單，S2 fix2-U）也不算。
只由 Odoo 官方模組實作的方法不經過這道閘門（照原本的 ACL 與規則；例：啟用兩步驟驗證、改密碼、建 API 金鑰）。
伺服器動作（/web/action/run、ir.actions.server.run）是第四條路，另見 server_action_gate.py。
監造方與其他帳號完全不受影響。
"""
import functools
import logging
import os

import odoo
from odoo.exceptions import AccessError, MissingError
from odoo.modules.module import get_module_path

from odoo.addons.construction_supervision_base.models.access_features import FEATURE_BY_KEY

_logger = logging.getLogger(__name__)

# 「核心」＝Odoo 官方發行版的模組，全部在 odoo 套件目錄的 addons/ 下（容器 /usr/lib/python3/dist-packages/odoo/addons，
# 含 base、web、mail、auth_totp）。本專案模組在 /mnt/extra-addons（construction_*、dobtor_*、water_level_*…），
# 第三方在 /mnt/3rd-party-addons（uptime_monitor、base_geoengine、spreadsheet_oca…），都不在這裡 → 自訂。
# 以來源目錄判定、不用名稱前綴：之後新裝的任何非官方模組自動落在閘門內（預設拒絕，同 §0b-1 的精神）。
CORE_ADDONS_DIR = os.path.realpath(os.path.join(os.path.dirname(odoo.__file__), 'addons'))
ADDON_PACKAGE_PREFIX = 'odoo.addons.'

# ORM 的讀取／介面 API：自訂模組常覆寫它們（加欄位、改預設值；base_geoengine 對每個模型覆寫 fields_get），
# 但它們只讀資料、受 ACL 與 ir.rule 管，後台每一頁都要用。
ORM_READ_API = frozenset({
    # 經典讀取 API（XML-RPC 用戶端、控台拉資料）
    'read', 'search', 'search_read', 'search_count', 'name_search', 'read_group',
    # 18.0 web client 的清單／表單／看板／分組讀取
    'web_search_read', 'web_read', 'web_read_group', 'read_progress_bar',
    # 搜尋面板
    'search_panel_select_range', 'search_panel_select_multi_range',
    # 畫面定義、新紀錄預設值、表單的 onchange（偏好設定、啟用兩步驟驗證的表單都會叫；
    # onchange 帶範圍外 id 讀 sudo 值由線 H 的守衛擋，合約 §0b-23）
    'fields_get', 'get_views', 'default_get', 'onchange',
    # 權限查詢（只回准不准）
    'check_access', 'has_access', 'check_access_rights', 'check_access_rule',
})
# 寫建刪的入口名稱：照放行，交給拒寫規則（rule_scope：受限帳號對業務模型寫建刪一律拒，精靈只留帳號自助）。
# copy、action_archive 這類「會寫但不是寫建刪名稱」的，自訂模組覆寫時一樣被閘門拒（核心實作照舊走規則）。
ORM_WRITE_API = frozenset({'create', 'write', 'unlink', 'web_save', 'name_create'})
# 儀表板自己的方法（方法內以看的人的權限計算，或先查群組／check_access）
DASHBOARD_METHODS = frozenset({
    ('project.project', 'get_dash_company_kpis'),       # 公司儀表板看板的公司合計（company_dashboard_kanban.js）
    ('project.project', 'action_dash_drilldown'),       # 看板卡片下鑽（同上；先 check_access 再回動作）
    ('project.project', 'get_project_dashboard_data'),  # 單一工程頁（progress_dashboard.js、progress_dashboard_patch.js；先 check_access）
    ('project.project', 'get_progress_chart_data'),     # 進度表圖表（progress_chart.js、progress_dashboard.js；以本人身分讀進度表）
    ('project.project', 'dash_console_overview'),       # 控台取資料（合約 §8.1；非控台讀取帳號一律 AccessError）
    ('project.project', 'dash_console_usage'),          # 控台取使用度（小控台第 D 段；同上，只回數字）
    # 即時損益（S1，2026-11-10；construction_general）：以看的人的權限查（不 sudo），先 check_access 工程；
    # 回傳 can_edit 讓畫面唯讀。存支出 save_profit_loss_expense 不放（受限帳號照擋）
    ('project.project', 'get_profit_loss_data'),
    # 更新公告（construction_release，後台啟動時叫）：讀已發布公告；按「知道了」只把呼叫者自己加進已讀名單（release.py:422-436）
    ('construction.release', 'get_startup_notices'),
    ('construction.release', 'mark_announcements_read'),
    # 統計圖表頁（淞源 C9，2026-11-12；dashboard_charts.py）：以看的人的權限用 _read_group 算，讀不到的模型回無權限；
    # 帳號被預設拒絕時不算任何數字（先查 _dash_blocked_reason）
    ('project.project', 'get_dash_chart_catalog'),
    ('project.project', 'get_dash_chart_data'),
    # 總覽頁的期限待辦、近期行事曆、每月估驗（淞源 C5／C7，2026-11-12；dashboard_deadlines.py）：
    # 同樣以看的人的權限算，帳號被預設拒絕時不算任何數字
    ('project.project', 'get_dash_deadline_items'),
    ('project.project', 'get_dash_week_calendar'),
    ('project.project', 'get_dash_monthly_estimates'),
    # 待辦與重要訊息（2026-11-27；淞源 11-26 記錄 2.11）：總覽第一頁與單一工程頁共用；帶工程 id 時先 check_access
    ('project.project', 'get_dash_todo_news'),
    # 甘特圖第二段（2026-12-01）：單一工程頁的時程卡片（dashboard_timeline.py；先 check_access 工程，其餘以看的人的權限讀）、
    # 進度表區間的橫條（construction_progress 的 get_progress_bar_data；和 get_progress_chart_data 一樣以本人身分讀進度表）
    ('project.project', 'get_dash_project_timeline'),
    ('project.project', 'get_progress_bar_data'),
    # 甘特圖第三段（2026-12-01）：契約工項施工時程的讀取（construction_progress task_schedule.py；以本人身分讀工項與日誌明細，
    # 回 can_edit 讓畫面唯讀）。填預定日期的 project.task.set_planned_dates 不放（受限帳號照擋）
    ('project.project', 'get_task_schedule_data'),
    # 標案地圖的額外資料與「用地點文字自動定位」（淞源 C6，2026-11-13；project_geo.py）。
    # 自動定位是寫入：方法裡對受限帳號直接拒絕（閘門放行只是讓前端的呼叫清單對得上）
    ('project.project', 'get_dash_map_extras'),
    ('project.project', 'action_dash_geocode'),
})
# 只放後台角色帳號的方法（S1 fix2-X，2026-11-10）。營造廠主管、控台讀取帳號、前台營造帳號照擋（_is_role_account 為否）。
# 方法本身另有一道守衛，不靠閘門：
#   估驗匯出（construction_template/models/payment_estimate.py）：受限的內部帳號只能匯出讀得到的估驗（範圍外的 id 在任何套印、
#   寫入之前就 AccessError）、template_type 只准表單上那四顆按鈕（計價單、估驗詳細表、估驗照片、進度報告表）；
#   套印資料以本人身分讀、匯出檔不掛在單據上也不刪別人的附件、xlsx 不走試算表預覽（template_export_mixin.py 檔頭）。
ROLE_ONLY_METHODS = frozenset({
    ('payment.estimate', 'action_export_estimate_template'),
})
# 只放後台角色帳號的「跳到相關清單」按鈕（A1，2026-11-26）：表單上的數量按鈕與「查看…」按鈕。
# 逐一讀過原始碼才列進來：只讀自己這一筆的欄位（以本人身分，讀不到就 AccessError）、回一個視窗動作或網址，
# 沒有 sudo、沒有寫入；開出來的清單照樣以本人的讀取範圍載入。tests/test_role_backend_menus.py 會掃這些方法的原始碼，
# 之後有人在裡面加 sudo 或寫入，測試會紅。會寫入的流程按鈕（確認、送審、鎖定…）與匯出按鈕不在這裡。
# 只放「範圍合格」的角色帳號（_dash_scope_ok）：設定不合格的照擋（fail-closed，見 gate_verdict）。
ROLE_NAV_METHODS = frozenset({
    ('project.project', 'action_view_schedules'),
    ('project.project', 'action_view_photos'),
    ('project.project', 'action_view_folders'),
    ('project.project', 'action_view_tasks'),
    ('project.project', 'action_view_change_orders'),
    ('daily.log.sheet', 'action_view_lines'),
    ('daily.log.sheet', 'action_view_progress_schedule'),
    ('contract.change.order', 'action_view_lines'),
    ('general.self.inspection', 'action_view_defect_improvements'),
    ('reservation.self.inspection', 'action_view_defect_improvements'),
    ('reservation.defect.improvement', 'action_view_source_inspections'),
    ('reservation.notification.slip', 'action_view_self_inspections'),
    ('reservation.notification.slip', 'action_view_defect_improvements'),
    ('reservation.notification.slip', 'action_view_uncorrected_defects'),
    ('supervision.folder', 'action_view_all_files'),
    ('supervision.folder', 'action_open_source'),
    ('supervision.plan.control', 'action_view_attachments'),
    ('supervision.review.application', 'action_view_attachments'),
    ('supervision.test.record', 'action_view_attachments'),
    ('supervision.photo', 'action_view_on_map'),
    ('ir.attachment', 'action_open_attachment_source'),
    # A3（2026-11-27）：設定類清單表單上的按鈕（同樣逐一讀過原始碼：只讀自己、回視窗動作或下載網址）
    ('price.library.item', 'action_view_sources'),
    ('price.library.item', 'action_view_history'),
    ('price.library.category', 'action_view_items'),
    ('self.inspection.type', 'action_view_inspections'),
    ('supervision.test.standard', 'action_view_test_records'),
    ('supervision.test.standard', 'action_view_statistics'),
    ('supervision.document.category', 'action_view_documents'),
    # 樣板表單的「下載樣板」：只回樣板附件的下載網址，讀不讀得到由附件自己的檢查決定（跟著樣板的讀取範圍）
    ('document.template', 'action_download_template'),
})
# 本模組自己為了「收窄」而覆寫的公開方法（fix5，2026-11-11）：restricted_mail.py 的 message_post／message_notify
# 只拿掉 sms 的「另外傳簡訊到這些號碼」參數、不放寬任何事。它們讓每個 mail.thread 模型的 MRO 都多一層本模組，
# 閘門原本因此經 RPC 擋下核心的 message_post／message_notify（含既有營造廠主管；審查 skeptic r3 F4），
# 使用者 11-11 決定：受限帳號經 RPC 在對話發訊息要照常。所以判定時不把「本模組的這幾支」算成自訂實作；
# 其他自訂模組覆寫同名方法照算（照擋）。業務紀錄上留言、冒用作者，由訊息守衛擋（restricted_mail.py 檔頭二、三），不靠閘門。
THIS_MODULE = __name__.split('.')[2]
NARROWING_ONLY_OVERRIDES = frozenset({'message_post', 'message_notify'})
# 本模組照使用者決定放寬的覆寫（S2 fix2-U，使用者 11-11 暫定）：@ 建議名單在私訊／群組對話另列讀得到的內部同事
# （restricted_mail.py 檔頭九）。核心的同名方法本來就讓受限帳號呼叫；本模組多一層覆寫不該讓閘門把它擋掉。
USER_DECIDED_OVERRIDES = frozenset({'get_mention_suggestions_from_channel'})
# 被拒訊息的開頭（測試與 rpc_scope_check 用它認「是閘門擋的」）
GATE_NOTE = '公司儀表板方法閘門'


def _addon_of(cls):
    """類別所屬的 Odoo 模組名；不在 odoo.addons 底下（odoo.models 等 Odoo 本體）回 None。"""
    name = getattr(cls, '__module__', '') or ''
    if not name.startswith(ADDON_PACKAGE_PREFIX):
        return None
    return name[len(ADDON_PACKAGE_PREFIX):].split('.', 1)[0]


@functools.lru_cache(maxsize=None)
def is_custom_module(module):
    """模組來源不在 CORE_ADDONS_DIR 底下＝自訂；找不到來源也當自訂（拒絕方向）。"""
    path = get_module_path(module, display_warning=False)
    if not path:
        return True
    return not os.path.realpath(path).startswith(CORE_ADDONS_DIR + os.sep)


def custom_implementations(model_class, method):
    """模型類別 MRO 上「定義了 method 的類別」之中來自自訂模組的模組名（MRO 順序、不重複）。
    本模組只做收窄的覆寫（NARROWING_ONLY_OVERRIDES）不算。"""
    modules = []
    for cls in model_class.mro():
        if method in vars(cls):
            module = _addon_of(cls)
            if module == THIS_MODULE and (method in NARROWING_ONLY_OVERRIDES or method in USER_DECIDED_OVERRIDES):
                continue
            if module and is_custom_module(module) and module not in modules:
                modules.append(module)
    return modules


# 只放範圍合格的後台角色帳號的下載與匯出（A2，2026-11-27，使用者明說開下載入口）。
# 精靈的按鈕：取件都以本人身分（讀不到的不會被打包），結果檔寫在本人建的精靈紀錄上；精靈能不能建由 rule_scope 的
#   ROLE_DOWNLOAD_TRANSIENT 決定，兩邊要一起看。
# 表單上的匯出按鈕：方法裡另有守衛（construction_template 的 _restricted_export_guard）——唯讀帳號只能匯出讀得到的單據、
#   樣板類型只准表單上那幾顆按鈕；套印資料以本人身分讀、匯出檔不掛在單據上（template_export_mixin.py 檔頭）。
# 會寫入業務資料的精靈與流程按鈕不在這裡；tests/test_role_downloads.py 逐一對帳。
ROLE_DOWNLOAD_METHODS = frozenset({
    ('batch.download.wizard', 'action_preview'),
    ('batch.download.wizard', 'action_download'),
    ('batch.download.wizard', 'action_reset'),
    ('batch.download.preview', 'action_back'),
    ('completion.package.wizard', 'action_build'),
    ('completion.package.wizard', 'action_reset'),
    ('supervision.attachment.download.wizard', 'action_preview'),
    ('supervision.attachment.download.wizard', 'action_download'),
    ('supervision.photo.download.wizard', 'action_preview'),
    ('supervision.photo.download.wizard', 'action_download'),
    ('supervision.photo.download.wizard', 'action_clear_selection'),
    ('supervision.photo.download.wizard', 'action_reset'),
    ('supervision.photo.download.preview', 'action_back'),
    ('supervision.photo.download.preview', 'action_download'),
    # 檔案總覽清單勾選後的「下載」：替勾選的附件開文件批次下載精靈（附件讀不讀得到由核心 ir.attachment 的檢查決定）
    ('ir.attachment', 'action_download_selected'),
    # 表單上的匯出按鈕
    ('daily.log.sheet', 'action_export_daily_log_template'),
    ('reservation.notification.slip', 'action_export_slip_template'),
    ('general.self.inspection', 'action_export_inspection_form'),
    ('reservation.self.inspection', 'action_export_inspection_form'),
    ('supervision.test.record', 'action_export_test_template'),
})

# 線上文件的「開啟線上文件」：只放範圍合格的後台角色帳號（使用者 2026-11-28 定「開，只看已建好的」）。
# 角色帳號按下去不會建文件、不會寫單據：dobtor_doc_editor_chienyi 的 linked_doc_role_readonly.py 覆寫成
# 「單據讀得到、文件已建好才開唯讀預覽頁，否則提示」。模型＝掛 doc.linked.mixin 的那幾個（沒裝的不影響）。
ROLE_LINKED_DOC_METHODS = frozenset((model, 'action_open_linked_doc') for model in (
    'general.self.inspection', 'reservation.self.inspection', 'general.defect.improvement', 'payment.estimate',
    'construction.meeting.record', 'supervision.review.application'))


# gate_verdict 的 args 預設值：畫面上判斷按鈕要不要顯示，不知道是哪幾筆
FOR_BUTTON = object()
SWITCH_MODEL = 'construction.access.switch'
OP_APPROVE = 'approve'

OP_READ, OP_CREATE, OP_WRITE = 'read', 'create', 'write'
# 段 3b：表上某一格有開就放行的自訂方法（不是審核；審核類列在 access_features 各功能的 approve，看「審」那一格）。
# (模型, 方法) → (功能, 要哪一格)。逐一讀過原始碼才列：只用呼叫者本人的權限讀寫（沒有 sudo、沒有 SQL），
# 方法裡的讀寫照常經過核心的存取權、開關表、範圍規則；入口另外先確認要動的那幾筆在範圍內（approve_targets_in_scope）。
SWITCH_METHODS = {
    # 請款與工程驗收單（construction_payment payment_claim.py、work_acceptance.py）
    ('payment.claim', 'action_submit'): ('b.claim', OP_WRITE),            # 驗證後 self.write 狀態
    ('payment.claim', 'action_print_claim'): ('b.claim', OP_READ),        # 只回一個關視窗的動作
    ('work.acceptance', 'action_start_inspection'): ('b.claim', OP_WRITE),  # 檢查有明細後 self.write 狀態
    ('work.acceptance', 'action_create_estimate'): ('b.claim', OP_READ),  # 只回開估驗表單的動作（建估驗照「估驗計價」）
    # 心智圖（3rd-party qy_mindmap；審查筆記 PARTNER_APP_mindmap.md）。同步到工程建任務時，任務的建立照「工程主檔
    # 與工項」那一列與範圍規則（核心 _create 建完會再查一次規則），指到別家工程建不出來。
    ('qy.mindmap.sheet', 'action_open_editor'): ('b.mindmap', OP_READ),
    ('qy.mindmap.sheet', 'qy_mindmap_load'): ('b.mindmap', OP_READ),
    ('qy.mindmap.sheet', 'qy_mindmap_save'): ('b.mindmap', OP_WRITE),
    ('qy.mindmap.sheet', 'qy_mindmap_sync_from_project'): ('b.mindmap', OP_WRITE),
    ('qy.mindmap.sheet', 'qy_mindmap_sync_to_project'): ('b.mindmap', OP_WRITE),
    ('qy.mindmap.workbook', 'action_open_editor'): ('b.mindmap', OP_READ),
    ('qy.mindmap.workbook', 'action_add_sheet'): ('b.mindmap', OP_CREATE),
    ('project.project', 'action_qy_mindmap_open'): ('b.mindmap', OP_READ),       # 沒有活頁簿時會建一本（照「增」）
    ('project.project', 'qy_mindmap_open_for_project'): ('b.mindmap', OP_READ),  # @api.model，args[0]＝工程 id
    # 待辦與行事曆（qy_todo、qy_todo_office；審查筆記 PARTNER_APP_todo.md）。看板與日曆資料都以 user_id＝本人搜尋；
    # 精靈指到哪一筆待辦、指派給誰由 partner_guard 檢查。只被其他 Python 呼叫的（qy_todo_calendar_items、qy_todo_cancel、
    # qy_todo_postpone、qy_todo_week_meetings）不列＝照擋。
    ('mail.activity', 'qy_todo_calendar_data'): ('b.todo', OP_READ),
    ('mail.activity', 'qy_todo_overdue_action'): ('b.todo', OP_READ),
    ('mail.activity', 'qy_todo_week_info'): ('b.todo', OP_READ),
    ('mail.activity', 'qy_todo_month_info'): ('b.todo', OP_READ),
    ('mail.activity', 'qy_todo_carry_over'): ('b.todo', OP_WRITE),
    ('mail.activity', 'qy_todo_month_carry_over'): ('b.todo', OP_WRITE),
    ('mail.activity', 'action_qy_done_wizard'): ('b.todo', OP_READ),
    ('mail.activity', 'action_qy_postpone_wizard'): ('b.todo', OP_READ),
    ('mail.activity', 'action_qy_cancel_wizard'): ('b.todo', OP_READ),
    ('qy.weekly.report', 'action_open_for_week'): ('b.todo', OP_READ),
    ('qy.weekly.report', 'action_generate'): ('b.todo', OP_WRITE),
    ('qy.weekly.report', 'action_confirm'): ('b.todo', OP_WRITE),
    ('qy.weekly.report', 'action_reset_draft'): ('b.todo', OP_WRITE),
    ('qy.todo.log', 'action_open_document'): ('b.todo', OP_READ),
    ('qy.todo.create.wizard', 'action_create'): ('b.todo', OP_CREATE),
    ('qy.todo.done.wizard', 'action_done'): ('b.todo', OP_WRITE),
    ('qy.todo.postpone.wizard', 'action_postpone'): ('b.todo', OP_WRITE),
    ('qy.todo.cancel.wizard', 'action_cancel'): ('b.todo', OP_WRITE),
    # 文件編輯器（dobtor_doc_editor doc_document.py；審查筆記 PARTNER_APP_doc_editor.md）。編輯器本身全走
    # /dobtor_doc/* 路由（每條都先對呼叫者 check_access_rule），這裡只有表單上的四顆按鈕。
    ('doc.document', 'action_open_editor'): ('b.doc_editor', OP_READ),
    ('doc.document', 'action_quick_preview'): ('b.doc_editor', OP_READ),
    ('doc.document', 'action_reapply_template'): ('b.doc_editor', OP_WRITE),
    ('doc.document', 'action_save_version'): ('b.doc_editor', OP_WRITE),
    # 2026-12-11：表單上的匯出 PDF／DOCX——渲染以呼叫者身分讀單據，最後建一個附件掛在這份文件上
    # （附件要文件「改」得動，見 rule_scope PARTNER_ATTACHMENT）
    ('doc.document', 'action_export_pdf'): ('b.doc_editor', OP_READ),
    ('doc.document', 'action_export_docx'): ('b.doc_editor', OP_READ),
    # 2026-12-11 文件範本每家公司各一份：共用範本上「複製成本公司的版本」（以本人身分建，所屬公司只能是自己的——
    # rule_scope SWITCH_WRITE_SPEC 'doc.template'、partner_guard）；自己公司那份上的兩顆對映按鈕（寫範本本身，全站共用的寫不動）
    ('doc.template', 'action_copy_for_company'): ('b.doc_editor', OP_CREATE),
    ('doc.template', 'action_auto_init_aliases'): ('b.doc_editor', OP_WRITE),
    ('doc.template', 'action_clear_aliases'): ('b.doc_editor', OP_WRITE),
    # 試算表（spreadsheet_oca、spreadsheet_workspace；審查筆記 PARTNER_APP_spreadsheet.md §2、§4）。協作操作列的讀寫在
    # spreadsheet_workspace 內「先對試算表本身檢查權限、再 sudo」。維持擋的：「加入試算表」精靈、加入儀表板、公開分享、
    # 儀表板（後三項只有系統管理員有按鈕，不是別家公司的人才有的限制）。
    ('spreadsheet.spreadsheet', 'get_spreadsheet_data'): ('b.spreadsheet', OP_READ),
    ('spreadsheet.spreadsheet', 'open_spreadsheet'): ('b.spreadsheet', OP_READ),
    ('spreadsheet.spreadsheet', 'action_edit_metadata'): ('b.spreadsheet', OP_READ),
    ('spreadsheet.spreadsheet', 'action_view_versions'): ('b.spreadsheet', OP_READ),
    ('spreadsheet.spreadsheet', 'action_export_xlsx'): ('b.spreadsheet', OP_READ),
    ('spreadsheet.spreadsheet', 'action_open_save_version'): ('b.spreadsheet', OP_WRITE),
    ('spreadsheet.spreadsheet', 'action_save_version'): ('b.spreadsheet', OP_WRITE),
    ('spreadsheet.spreadsheet', 'action_create_blank'): ('b.spreadsheet', OP_CREATE),
    ('spreadsheet.spreadsheet', 'action_promote_to_template'): ('b.spreadsheet', OP_CREATE),
    # 2026-12-11：匯入 xlsx——以呼叫者身分讀剛上傳的附件（沒掛單據的附件只有上傳的人讀得到）、建試算表、刪附件
    ('spreadsheet.spreadsheet', 'create_document_from_attachment'): ('b.spreadsheet', OP_CREATE),
    # 編輯器的協作訊息：送操作列（要寫入權）或游標（讀取權），方法本身再各自檢查；表上要有「改」才放（唯讀者開檔只會用到讀的那幾種，
    # 但編輯器一律先送一則 CLIENT_JOINED，所以用 read 放行，寫入由方法內的 check_access('write') 把關）
    ('spreadsheet.spreadsheet', 'send_spreadsheet_message'): ('b.spreadsheet', OP_READ),
    ('spreadsheet.workspace.template', 'get_spreadsheet_data'): ('b.spreadsheet', OP_READ),
    ('spreadsheet.workspace.template', 'open_spreadsheet'): ('b.spreadsheet', OP_READ),
    ('spreadsheet.workspace.template', 'action_preview'): ('b.spreadsheet', OP_READ),
    ('spreadsheet.workspace.template', 'action_create_spreadsheet'): ('b.spreadsheet', OP_CREATE),
    ('spreadsheet.workspace.template', 'send_spreadsheet_message'): ('b.spreadsheet', OP_READ),
    ('spreadsheet.workspace.folder', 'action_view_spreadsheets'): ('b.spreadsheet', OP_READ),
    ('spreadsheet.workspace.version', 'action_compare_with_latest'): ('b.spreadsheet', OP_READ),
    ('spreadsheet.workspace.version', 'get_compare_payload'): ('b.spreadsheet', OP_READ),
    ('spreadsheet.workspace.version.save', 'action_confirm'): ('b.spreadsheet', OP_WRITE),
    ('ir.model', 'has_parent_relation'): ('b.spreadsheet', OP_READ),   # @api.model，全域篩選設定畫面
    # 2026-12-11（使用者：已知限制 2「做」）：回覆自己的邀請（models/calendar_reply.py 只准本人那一列、行程要讀得到）
    ('calendar.attendee', 'do_accept'): ('b.todo', OP_READ),
    ('calendar.attendee', 'do_decline'): ('b.todo', OP_READ),
    ('calendar.attendee', 'do_tentative'): ('b.todo', OP_READ),
}
# 上面那些裡的 @api.model 方法：參數不是單據 id，只以本人（user_id＝自己）讀寫——不做「要動的單據在範圍內」的檢查
SWITCH_MODEL_LEVEL_METHODS = frozenset({
    ('mail.activity', 'qy_todo_calendar_data'), ('mail.activity', 'qy_todo_overdue_action'),
    ('mail.activity', 'qy_todo_week_info'), ('mail.activity', 'qy_todo_month_info'),
    ('mail.activity', 'qy_todo_carry_over'), ('mail.activity', 'qy_todo_month_carry_over'),
    ('qy.weekly.report', 'action_open_for_week'),
    ('spreadsheet.spreadsheet', 'action_create_blank'), ('ir.model', 'has_parent_relation'),
    ('spreadsheet.spreadsheet', 'create_document_from_attachment'),   # 畫面呼叫時 ids 是空字串，附件 id 在第二個參數
})


def switch_method_op(env, model_name, method):
    """權限開關表段 3：這個方法要表上哪一列哪一格：(功能, 動作)；不是開關表管的方法回 None。"""
    if SWITCH_MODEL not in env.registry:
        return None
    feature_key = env[SWITCH_MODEL]._model_features().get(model_name)
    feature = FEATURE_BY_KEY.get(feature_key)
    if feature is not None and method in feature.approve.get(model_name, ()):
        return feature_key, OP_APPROVE
    return SWITCH_METHODS.get((model_name, method))


def switch_approve_method(env, model_name, method):
    """權限開關表段 3：表上那一格（審核方法看「審」、SWITCH_METHODS 看登記的那一格）有開的方法。

    只看別家公司的人（內部受限帳號：後台角色帳號、舊的營造廠主管，範圍合格）；前台帳號、控台讀取、不受表管的一律否。
    """
    user = env.user
    if user.share or SWITCH_MODEL not in env.registry or not user._dash_scope_ok():
        return False
    hit = switch_method_op(env, model_name, method)
    return hit is not None and env[SWITCH_MODEL]._backend_allowed(user, *hit)


def approve_targets_in_scope(env, model_name, args):
    """審核方法要動的那幾筆都在這個帳號讀得到的範圍內（args[0] 是 id 或 id 清單）；認不出來、讀不到一律否。"""
    ids = args[0] if args else None
    if isinstance(ids, int) and not isinstance(ids, bool):
        ids = [ids]
    if not isinstance(ids, (list, tuple)) or not ids \
            or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        return False
    try:
        records = env[model_name].browse(ids)
        if len(records.exists()) != len(set(ids)):
            return False
        records.check_access('read')
    except (AccessError, MissingError, ValueError):
        return False
    return True


def gate_verdict(env, model_name, method, args=FOR_BUTTON):
    """env.user 呼叫 model_name.method 會不會被閘門拒：拒回自訂實作的模組清單，放行回空清單。

    args：實際呼叫的參數（入口傳進來）；畫面判斷按鈕時不傳（FOR_BUTTON）。只有表上「審」開了的審核方法會用到它——
    要動的那幾筆都在範圍內才放行（畫面判斷時只看表）。
    """
    if env.su or not isinstance(model_name, str) or not isinstance(method, str):
        return []
    if not env.user or not env.user._dash_is_restricted():
        return []                       # 監造方與其他帳號：不受影響
    if method in ORM_READ_API or method in ORM_WRITE_API or (model_name, method) in DASHBOARD_METHODS:
        return []
    if (model_name, method) in ROLE_ONLY_METHODS and env.user._is_role_account():
        return []
    # 跳清單的按鈕、下載與匯出（A2）另外要求範圍合格：設定不合格的角色帳號（組合不合法、沒開兩步驟驗證而被要求時）照舊什麼自訂方法都叫不到
    if ((model_name, method) in ROLE_NAV_METHODS or (model_name, method) in ROLE_DOWNLOAD_METHODS
            or (model_name, method) in ROLE_LINKED_DOC_METHODS) \
            and env.user._is_role_account() and env.user._dash_scope_ok():
        return []
    model_class = env.registry.get(model_name)
    if model_class is None:
        return []                       # 模型不存在：交給核心報錯
    modules = custom_implementations(model_class, method)
    if modules and switch_approve_method(env, model_name, method) \
            and (args is FOR_BUTTON or (model_name, method) in SWITCH_MODEL_LEVEL_METHODS
                 or approve_targets_in_scope(env, model_name, args)):
        return []                       # 權限開關表段 3：「審」有開、要審的都在範圍內
    return modules


def check_method_call(env, model_name, method, via, args=()):
    """閘門：受限帳號呼叫自訂實作的方法 → 記 WARNING 並丟 AccessError；其他情況不做事。args＝實際呼叫的參數。"""
    modules = gate_verdict(env, model_name, method, args)
    if not modules:
        return
    user = env.user
    _logger.warning('%s擋下：帳號 %s（id %s）經 %s 呼叫 %s.%s（自訂模組 %s 實作）',
                    GATE_NOTE, user.login, user.id, via, model_name, method, '、'.join(modules))
    description = env[model_name]._description or model_name
    if user._is_role_account():
        # 後台角色帳號（含監造方老闆、主管）：不能叫他們「洽監造單位」（fix1-I）
        raise AccessError(
            f'{GATE_NOTE}：您的帳號是後台唯讀帳號，不能執行「{description}」的「{method}」（{model_name}.{method}）。')
    raise AccessError(
        f'{GATE_NOTE}：您的帳號是唯讀的營造廠／控台讀取帳號，不能執行「{description}」的「{method}」'
        f'（{model_name}.{method}）。這個操作限監造單位使用，如有需要請洽監造單位。')
