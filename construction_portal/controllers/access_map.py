# -*- coding: utf-8 -*-
"""手機（前台）路由總表：網址樣式 →（功能, 動作）。權限開關表段 2（2026-12-10）。

每條手機路由在這裡登記它屬於開關表上的哪一格。進 controller 之前（models/ir_http.py 的 _pre_dispatch）統一查表：
受表管的帳號那一格沒開就拒絕；同時把這一格記在 request 上，controller 裡的守衛（_require_write、_require_review…）
看的就是它。功能代號與動作的值見 construction_supervision_base/models/access_features.py（p. 開頭的是手機功能）。

* 鍵是路由寫在 @http.route 裡的網址樣式（一條路由有多個網址就各登記一次），不分 GET／POST。
* 動作可以是一組（tuple）：入口只要其中一個開著就放行，細分由路由自己判斷（例：樣板存檔＝新增或編輯）。
* 不進表的路由列在 UNGATED／UNGATED_PREFIXES：通知、參觀帳號專用頁、照片與附件的供圖端點（各種單據共用，各自有
  逐筆的存取檢查）、公開頁、導頁用的舊網址。
* **新增手機路由一定要來這裡登記**（登記到某一格，或列進不進表的清單）：測試 test_phone_access.py 會列舉
  PHONE_PREFIXES 底下的所有路由，沒登記的就失敗。沒登記的路由不會被擋，但也不會照開關表——守衛會退回寫死的舊規則。
* 其他模組（construction_office、construction_helpdesk、construction_release、construction_company_dashboard、dobtor_*）
  的手機路由也登記在這裡：一張表才看得到全貌；那個模組沒裝，多出來的鍵沒有作用。
"""
from odoo.addons.construction_supervision_base.models.access_features import (
    OP_APPROVE, OP_CREATE, OP_READ, OP_UNLINK, OP_WRITE)
from odoo.addons.construction_supervision_base.models.access_gate import SWITCH_MODEL

# 這些前綴底下的路由一定要登記（測試列舉用）
PHONE_PREFIXES = ('/construction', '/my/documents', '/my/spreadsheet', '/my/spreadsheets')
# 不進表：整個前綴（參觀帳號專用頁，各自對照授權表——construction_office controllers/portal_visit.py）
UNGATED_PREFIXES = ('/construction/visit',)

ROUTES = {
    # p.calendar
    '/construction/calendar': ('p.calendar', OP_READ),
    '/construction/calendar/<int:event_id>/done': ('p.calendar', OP_READ),  # 標為已完成：權責人本人一定可以，其餘看「改」——路由裡判斷
    '/construction/calendar/<int:event_id>/reschedule': ('p.calendar', OP_WRITE),
    '/construction/calendar/<int:event_id>/update': ('p.calendar', OP_WRITE),
    '/construction/calendar/create': ('p.calendar', OP_CREATE),
    '/construction/calendar/new': ('p.calendar', OP_CREATE),
    # p.daily_log
    '/construction/<int:project_id>/daily-log/<int:log_id>': ('p.daily_log', OP_READ),
    '/construction/<int:project_id>/daily-log/<int:log_id>/edit': ('p.daily_log', OP_WRITE),
    '/construction/<int:project_id>/daily-log/<int:log_id>/mark-filled': ('p.daily_log', OP_APPROVE),
    '/construction/<int:project_id>/daily-log/<int:log_id>/unlock': ('p.daily_log', OP_APPROVE),  # 日誌鎖已拿掉（2026-11-25），路由留著
    '/construction/<int:project_id>/daily-log/<int:log_id>/update': ('p.daily_log', OP_WRITE),
    '/construction/<int:project_id>/daily-log/new': ('p.daily_log', OP_CREATE),
    '/construction/<int:project_id>/daily-logs': ('p.daily_log', OP_READ),
    '/construction/<int:project_id>/daily-logs/import': ('p.daily_log', OP_CREATE),
    '/construction/<int:project_id>/daily-logs/import': ('p.daily_log', OP_CREATE),
    '/construction/<int:project_id>/daily-logs/page/<int:page>': ('p.daily_log', OP_READ),
    '/construction/daily-log/<int:log_id>/photo/<int:att_id>/delete': ('p.daily_log', OP_WRITE),  # 刪別人上傳的另看 p.photo 的「刪」（_require_photo_deleter）
    '/construction/daily-log/<int:log_id>/photo/upload': ('p.daily_log', OP_WRITE),  # 單據上的照片算改那張單
    '/construction/daily-log/create': ('p.daily_log', OP_CREATE),
    # p.dashboard
    '/construction/dashboard': ('p.dashboard', OP_READ),
    '/construction/dashboard/timeline': ('p.dashboard', OP_READ),
    # p.defect
    '/construction/<int:project_id>/defect/new': ('p.defect', OP_CREATE),
    '/construction/<int:project_id>/defects': ('p.defect', OP_READ),
    '/construction/<int:project_id>/defects/enrich': ('p.defect', OP_WRITE),
    '/construction/<int:project_id>/defects/enrich': ('p.defect', OP_WRITE),
    '/construction/<int:project_id>/defects/import': ('p.defect', OP_CREATE),
    '/construction/<int:project_id>/defects/import': ('p.defect', OP_CREATE),
    '/construction/<int:project_id>/defects/import-docx': ('p.defect', OP_CREATE),
    '/construction/<int:project_id>/defects/import-docx': ('p.defect', OP_CREATE),
    '/construction/<int:project_id>/defects/page/<int:page>': ('p.defect', OP_READ),
    '/construction/defect/<int:defect_id>': ('p.defect', OP_READ),
    '/construction/defect/<int:defect_id>/close': ('p.defect', OP_APPROVE),
    '/construction/defect/<int:defect_id>/improve': ('p.defect', OP_WRITE),
    '/construction/defect/<int:defect_id>/notify': ('p.defect', OP_APPROVE),
    '/construction/defect/<int:defect_id>/photo/<int:line_id>/delete': ('p.defect', OP_WRITE),
    '/construction/defect/<int:defect_id>/photo/upload': ('p.defect', OP_WRITE),
    '/construction/defect/<int:defect_id>/verify': ('p.defect', OP_APPROVE),
    '/construction/defect/create': ('p.defect', OP_CREATE),
    # p.docs
    '/my/documents': ('p.docs', OP_READ),
    '/my/documents/<int:doc_id>': ('p.docs', OP_READ),
    '/my/documents/page/<int:page>': ('p.docs', OP_READ),
    '/my/spreadsheet/<int:spreadsheet_id>': ('p.docs', OP_READ),
    '/my/spreadsheet/<int:spreadsheet_id>/data': ('p.docs', OP_READ),
    '/my/spreadsheet/<int:spreadsheet_id>/save': ('p.docs', OP_WRITE),
    '/my/spreadsheets': ('p.docs', OP_READ),
    '/my/spreadsheets/page/<int:page>': ('p.docs', OP_READ),
    # p.document
    '/construction/<int:project_id>/document/upload': ('p.document', OP_CREATE),
    '/construction/<int:project_id>/documents': ('p.document', OP_READ),
    '/construction/<int:project_id>/documents/page/<int:page>': ('p.document', OP_READ),
    '/construction/<int:project_id>/reviews': ('p.document', OP_READ),
    # p.feedback
    '/construction/feedback': ('p.feedback', OP_READ),
    '/construction/feedback/<int:ticket_id>': ('p.feedback', OP_READ),
    '/construction/feedback/<int:ticket_id>/verify': ('p.feedback', OP_READ),  # 回報人確認「已解決／仍有問題」：看得到自己的單就能回
    '/construction/feedback/create': ('p.feedback', OP_CREATE),
    '/construction/feedback/new': ('p.feedback', OP_CREATE),
    # p.inspection
    '/construction/<int:project_id>/inspection/new': ('p.inspection', OP_CREATE),
    '/construction/<int:project_id>/inspections': ('p.inspection', OP_READ),
    '/construction/<int:project_id>/inspections/import': ('p.inspection', OP_CREATE),
    '/construction/<int:project_id>/inspections/import': ('p.inspection', OP_CREATE),
    '/construction/<int:project_id>/inspections/page/<int:page>': ('p.inspection', OP_READ),
    '/construction/<int:project_id>/reservation-inspection/new': ('p.inspection', OP_CREATE),
    '/construction/<int:project_id>/reservation-inspections': ('p.inspection', OP_READ),
    '/construction/<int:project_id>/reservation-inspections/page/<int:page>': ('p.inspection', OP_READ),
    '/construction/inspection/<int:inspection_id>': ('p.inspection', OP_READ),
    '/construction/inspection/<int:inspection_id>/confirm': ('p.inspection', OP_APPROVE),
    '/construction/inspection/<int:inspection_id>/export': ('p.inspection', OP_READ),
    '/construction/inspection/<int:inspection_id>/export/pdf': ('p.inspection', OP_READ),
    '/construction/inspection/<int:inspection_id>/inspect': ('p.inspection', OP_WRITE),
    '/construction/inspection/<int:inspection_id>/photo/<int:att_id>/delete': ('p.inspection', OP_WRITE),
    '/construction/inspection/<int:inspection_id>/photo/upload': ('p.inspection', OP_WRITE),
    '/construction/inspection/create': ('p.inspection', OP_CREATE),
    '/construction/inspection/get-items': ('p.inspection', OP_READ),
    '/construction/reservation-inspection/<int:inspection_id>': ('p.inspection', OP_READ),
    '/construction/reservation-inspection/<int:inspection_id>/export': ('p.inspection', OP_READ),
    '/construction/reservation-inspection/<int:inspection_id>/export/pdf': ('p.inspection', OP_READ),
    '/construction/reservation-inspection/<int:inspection_id>/photo/<int:att_id>/delete': ('p.inspection', OP_WRITE),
    '/construction/reservation-inspection/<int:inspection_id>/photo/upload': ('p.inspection', OP_WRITE),
    '/construction/reservation-inspection/create': ('p.inspection', OP_CREATE),
    # p.inspection_close
    '/construction/inspection/<int:inspection_id>/close': ('p.inspection_close', OP_APPROVE),  # 結案是另一列
    # p.inspection_type
    '/construction/inspection-types': ('p.inspection_type', OP_READ),
    '/construction/inspection-types/<int:type_id>': ('p.inspection_type', OP_READ),
    '/construction/inspection-types/<int:type_id>/delete': ('p.inspection_type', OP_UNLINK),
    '/construction/inspection-types/<int:type_id>/edit': ('p.inspection_type', OP_WRITE),
    '/construction/inspection-types/<int:type_id>/template/download': ('p.inspection_type', OP_READ),
    '/construction/inspection-types/<int:type_id>/toggle': ('p.inspection_type', OP_WRITE),
    '/construction/inspection-types/new': ('p.inspection_type', OP_CREATE),
    '/construction/inspection-types/save': ('p.inspection_type', (OP_CREATE, OP_WRITE)),  # 新增與編輯共用：入口兩個開一個就放行，路由裡再分
    # p.office_doc
    '/construction/<int:project_id>/official-doc/<int:doc_id>': ('p.office_doc', OP_READ),
    '/construction/<int:project_id>/official-doc/<int:doc_id>/done': ('p.office_doc', OP_WRITE),
    '/construction/<int:project_id>/official-doc/<int:doc_id>/reopen': ('p.office_doc', OP_WRITE),
    '/construction/<int:project_id>/official-doc/autofill': ('p.office_doc', OP_CREATE),
    '/construction/<int:project_id>/official-doc/create': ('p.office_doc', OP_CREATE),
    '/construction/<int:project_id>/official-doc/new': ('p.office_doc', OP_CREATE),
    '/construction/<int:project_id>/official-docs': ('p.office_doc', OP_READ),
    '/construction/<int:project_id>/official-docs/page/<int:page>': ('p.office_doc', OP_READ),
    '/construction/official-doc/<int:doc_id>': ('p.office_doc', OP_READ),
    '/construction/official-doc/<int:doc_id>/done': ('p.office_doc', OP_WRITE),
    '/construction/official-doc/<int:doc_id>/file/<int:att_id>': ('p.office_doc', OP_READ),
    '/construction/official-doc/<int:doc_id>/reopen': ('p.office_doc', OP_WRITE),
    '/construction/official-docs': ('p.office_doc', OP_READ),
    '/construction/official-docs/page/<int:page>': ('p.office_doc', OP_READ),
    # p.photo
    '/construction/<int:project_id>/photo/upload': ('p.photo', OP_CREATE),
    '/construction/<int:project_id>/photos': ('p.photo', OP_READ),
    '/construction/<int:project_id>/photos/api/area-photos': ('p.photo', OP_READ),
    '/construction/<int:project_id>/photos/api/markers': ('p.photo', OP_READ),
    '/construction/<int:project_id>/photos/api/nearby': ('p.photo', OP_READ),
    '/construction/<int:project_id>/photos/grid': ('p.photo', OP_READ),
    '/construction/<int:project_id>/photos/grid/page/<int:page>': ('p.photo', OP_READ),
    '/construction/<int:project_id>/photos/map': ('p.photo', OP_READ),
    '/construction/<int:project_id>/photos/page/<int:page>': ('p.photo', OP_READ),
    '/construction/<int:project_id>/signboard/photo/upload': ('p.photo', OP_CREATE),
    '/construction/<int:project_id>/test/<int:test_id>/photo/upload': ('p.photo', OP_CREATE),  # 檢試驗這一列只有「查」，照片上傳看「照片」的「增」
    '/construction/photo/<int:photo_id>': ('p.photo', OP_READ),
    '/construction/photo/<int:photo_id>/describe': ('p.photo', OP_WRITE),
    '/construction/photo/upload': ('p.photo', OP_CREATE),
    '/construction/photo/upload/ajax': ('p.photo', OP_CREATE),
    # p.project
    '/construction': ('p.project', OP_READ),
    '/construction/<int:project_id>': ('p.project', OP_READ),
    '/construction/<int:project_id>/code/update': ('p.project', OP_WRITE),  # 改工程編號
    '/construction/<int:project_id>/edit': ('p.project', OP_WRITE),
    '/construction/<int:project_id>/info': ('p.project', OP_READ),
    '/construction/<int:project_id>/update': ('p.project', OP_WRITE),
    '/construction/nearest': ('p.project', OP_READ),
    '/construction/page/<int:page>': ('p.project', OP_READ),
    '/construction/project/create': ('p.project', OP_CREATE),
    '/construction/project/new': ('p.project', OP_CREATE),
    '/construction/splash-preview': ('p.project', OP_READ),
    '/construction/switch-project': ('p.project', OP_READ),
    # p.release_note
    '/construction/announcements': ('p.release_note', OP_READ),
    '/construction/announcements/read': ('p.release_note', OP_READ),  # 記下「我讀過了」，不算改資料
    # p.schedule
    '/construction/<int:project_id>/schedule/<int:schedule_id>/extend': ('p.schedule', OP_APPROVE),
    '/construction/<int:project_id>/schedule/extend': ('p.schedule', OP_APPROVE),
    '/construction/<int:project_id>/timeline': ('p.schedule', OP_READ),
    # p.slip
    '/construction/<int:project_id>/slip/<int:slip_id>': ('p.slip', OP_READ),
    '/construction/<int:project_id>/slip/<int:slip_id>/close': ('p.slip', OP_APPROVE),
    '/construction/<int:project_id>/slip/<int:slip_id>/confirm': ('p.slip', OP_APPROVE),
    '/construction/<int:project_id>/slip/<int:slip_id>/photo/upload': ('p.slip', OP_WRITE),
    '/construction/<int:project_id>/slip/<int:slip_id>/set-geo': ('p.slip', OP_WRITE),
    '/construction/<int:project_id>/slips': ('p.slip', OP_READ),
    '/construction/<int:project_id>/slips/page/<int:page>': ('p.slip', OP_READ),
    # p.test
    '/construction/<int:project_id>/test/<int:test_id>': ('p.test', OP_READ),
    '/construction/<int:project_id>/tests': ('p.test', OP_READ),
    '/construction/<int:project_id>/tests/page/<int:page>': ('p.test', OP_READ),
    # p.water
    '/construction/<int:project_id>/water-level': ('p.water', OP_READ),
    '/construction/<int:project_id>/water-level/data': ('p.water', OP_READ),
    '/construction/<int:project_id>/water-level/export.csv': ('p.water', OP_READ),
    '/construction/<int:project_id>/water-level/timeline': ('p.water', OP_READ),
}
# 不進表的單一網址
UNGATED = frozenset({
    '/construction/<int:project_id>/notifications',
    '/construction/doc/<int:att_id>',
    '/construction/img/<int:att_id>',
    '/construction/img/<int:att_id>/<int:width>x<int:height>',
    # 後台角色帳號在後台按「開啟線上文件」的唯讀預覽頁（dobtor_doc_editor_chienyi；不是手機頁，只是網址掛在 /construction 底下）：
    # 路由自己把關（不是角色帳號、單據讀不到一律 404）
    '/construction/linked-doc/<string:model>/<int:res_id>',
    '/construction/settings',
    '/contactus',
    '/my',
    '/my/construction',
    '/my/construction/<path:subpath>',
    '/my/home',
})


def cell_for(rule_path):
    """網址樣式（werkzeug rule 字串）→ (功能 key, 動作或一組動作)；不進表、沒登記回 None。"""
    return ROUTES.get(rule_path)


def is_registered(rule_path):
    """這個網址樣式有沒有登記（登記到某一格，或明列為不進表）。"""
    return (rule_path in ROUTES or rule_path in UNGATED
            or any(rule_path == prefix or rule_path.startswith(prefix + '/') for prefix in UNGATED_PREFIXES))


def is_phone_path(rule_path):
    """這個網址樣式屬於一定要登記的範圍（PHONE_PREFIXES）。"""
    return any(rule_path == prefix or rule_path.startswith(prefix + '/')
               for prefix in PHONE_PREFIXES)


def phone_cell_allowed(env, cell):
    """表上 env.user 准不准用這一格（cell＝(功能 key, 動作或一組動作)）：True／False；手機不受表管回 None。

    一組動作＝其中一個開著就算准（細分由路由自己判斷）。
    """
    feature, op = cell
    ops = op if isinstance(op, tuple) else (op,)
    verdicts = [env[SWITCH_MODEL]._phone_allowed(env.user, feature, one) for one in ops]
    return None if verdicts[0] is None else any(verdicts)
