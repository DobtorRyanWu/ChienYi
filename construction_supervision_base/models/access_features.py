# -*- coding: utf-8 -*-
"""權限開關表：功能清單（表的「列」）、等級（表的「欄」）與起始值。

2026-12-10 使用者定案（原話見 .claude/scratch/20261209-company-staff/HANDOFF.md）：
等級留著對外展示，每個等級能做什麼改成千溢在表上手動開關；每格 查／增／改／刪／審；
表分兩頁（監造方、營造方）；換版當下照現在的權限先勾好。

這個檔是**純資料**，不 import odoo：模型、測試、起始值預覽頁的產生器都直接讀它。
* 後台功能用「模組 → 功能」歸屬（模型屬於哪個模組看 registry[model]._original_module），
  少數模型用 models 個別指定（優先於模組歸屬）。不屬於任何功能的模型完全不受開關表影響。
* 手機功能的路由對照表在 construction_portal（controllers/access_map.py）。
* 起始值＝2026-12-10 當下寫死在程式裡的行為（seed_ops）；之後新增功能要在這裡寫明起始值。
"""
from collections import namedtuple

# ── 動作（每格的五個勾）────────────────────────────────────────────────
OP_READ, OP_CREATE, OP_WRITE, OP_UNLINK, OP_APPROVE = 'read', 'create', 'write', 'unlink', 'approve'
OPS = (OP_READ, OP_CREATE, OP_WRITE, OP_UNLINK, OP_APPROVE)
OP_LABELS = {OP_READ: '查', OP_CREATE: '增', OP_WRITE: '改', OP_UNLINK: '刪', OP_APPROVE: '審'}
CRUD = (OP_READ, OP_CREATE, OP_WRITE, OP_UNLINK)
CRUD_APPROVE = OPS
READ_ONLY = (OP_READ,)

# ── 頁（方別）與欄（等級）──────────────────────────────────────────────
SIDE_SUPERVISION, SIDE_CONTRACTOR = 'supervision', 'contractor'
SIDE_SHARED = 'shared'  # 代操作員：千溢的人，不分方別，兩頁看到同一欄
SIDES = (SIDE_SUPERVISION, SIDE_CONTRACTOR)
SIDE_LABELS = {SIDE_SUPERVISION: '監造方', SIDE_CONTRACTOR: '營造方'}

TIER_OPERATOR, TIER_STAFF = 'operator', 'staff'
TIER_BOSS, TIER_MANAGER, TIER_FIELD, TIER_OBSERVER = 'boss', 'manager', 'field', 'observer'  # 同 res_users 的層級值
TIERS = (TIER_OPERATOR, TIER_STAFF, TIER_BOSS, TIER_MANAGER, TIER_FIELD, TIER_OBSERVER)
TIER_LABELS = {
    TIER_OPERATOR: '代操作員', TIER_STAFF: '公司員工', TIER_BOSS: '老闆',
    TIER_MANAGER: '主管', TIER_FIELD: '現場人員', TIER_OBSERVER: '閱覽者',
}
FULL_TIERS = (TIER_OPERATOR, TIER_STAFF)          # 自家人：起始值全開
LEVEL_TIERS = (TIER_BOSS, TIER_MANAGER)           # 老闆、主管：後台是受限的角色帳號
PHONE_ONLY_TIERS = (TIER_FIELD, TIER_OBSERVER)    # 沒有後台入口

SURFACE_BACKEND, SURFACE_PHONE = 'backend', 'phone'
SURFACE_LABELS = {SURFACE_BACKEND: '後台模組', SURFACE_PHONE: '手機功能'}

# 已經接上把關的組合：(後台／手機, 等級)。還沒接上的，表上的值不生效（畫面會標「尚未接上」）；各段做完往這裡加
WIRED = frozenset({
    (SURFACE_BACKEND, TIER_OPERATOR), (SURFACE_BACKEND, TIER_STAFF),                       # 段 1
    (SURFACE_PHONE, TIER_OPERATOR), (SURFACE_PHONE, TIER_STAFF), (SURFACE_PHONE, TIER_BOSS),  # 段 2：手機六欄
    (SURFACE_PHONE, TIER_MANAGER), (SURFACE_PHONE, TIER_FIELD), (SURFACE_PHONE, TIER_OBSERVER),
    # 段 3：後台的老闆、主管（共用站上別家公司的人＝後台角色帳號、舊的營造廠主管）。表只能再收窄；要放寬還得
    # 範圍規則與存取權跟著開（construction_company_dashboard rule_scope._dash_switch_write_domain、optional_access）
    (SURFACE_BACKEND, TIER_BOSS), (SURFACE_BACKEND, TIER_MANAGER),
})

# 別家公司的人（後台的老闆、主管）對這個功能能開到哪裡
PARTNER_SCOPED = 'scoped'        # 有公司／工程範圍：可以開
PARTNER_REFERENCE = 'reference'  # 全站共用的參考資料：只能開「查」
PARTNER_LOCKED = 'locked'        # 資料還沒有公司歸屬：先鎖住

Feature = namedtuple('Feature', (
    'key', 'surface', 'group', 'label', 'ops',
    'addons',          # 這些模組最先定義的模型都歸這個功能
    'models',          # 個別指定的模型（優先於 addons）
    'menus',           # 入口不是模型清單的功能（儀表板、下載中心）：用選單 xmlid 認
    'approve',         # {模型: (審核方法, ...)}；「審」關掉時這些方法被拒、按鈕不出現
    'read_locked',     # 「查」不能關（別的功能都靠它）
    'partner',         # 見 PARTNER_*
    'role_read',       # 2026-12-10 後台角色帳號（老闆、主管）的選單白名單上有這個功能：'both'／None
    'pending',         # 起始值還要逐條核對（預覽頁會標出來）
    'hint',            # 補充說明（例：這一列的「審」指什麼）
))


def _f(key, surface, group, label, ops=CRUD, addons=(), models=(), menus=(), approve=None,
       read_locked=False, partner=PARTNER_SCOPED, role_read=None, pending=False, hint=''):
    return Feature(key, surface, group, label, tuple(ops), tuple(addons), tuple(models), tuple(menus),
                   dict(approve or {}), read_locked, partner, role_read, pending, hint)


_B, _P = SURFACE_BACKEND, SURFACE_PHONE
_DEFECT_APPROVE = ('action_verify_pass', 'action_verify_fail', 'action_close', 'action_reopen')

FEATURES = (
    # ════ 後台 ════
    # 2026-12-11 拆成「工程主檔」「工項」兩列：使用者（問心智圖「同步到工程」要不要開）答「開，本來就要可以新增工項」——
    # 同步就是在工程底下建、改工項；不拆的話開「增」連別家公司的人建工程也一起開了（見 ROLE_SEED_OPS）
    _f('b.project', _B, '工程管理', '工程主檔', role_read='both', read_locked=True,
       models=('project.project', 'project.milestone', 'project.project.stage', 'project.update',
               'project.collaborator', 'supervision.project.member',
               # 2026-12-20 工程停工紀錄與停工／復工／終止精靈
               'supervision.project.suspension', 'supervision.project.state.wizard')),
    _f('b.task', _B, '工程管理', '工項', role_read='both', read_locked=True,
       models=('project.task', 'project.task.type', 'project.tags', 'project.task.recurrence', 'project.task.version'),
       hint='心智圖「同步到工程」要這一列的增、改'),
    _f('b.progress', _B, '工程管理', '進度與排程', CRUD_APPROVE, role_read='both',
       addons=('construction_progress', 'construction_timeline', 'qy_gantt'),
       models=('general.progress.report', 'general.progress.report.line'), pending=True),
    _f('b.contract_change', _B, '工程管理', '契約變更', CRUD_APPROVE, role_read='both',
       addons=('construction_contract_change',),
       approve={'contract.change.order': ('action_review', 'action_approve', 'action_reject',
                                          'action_do_reject')}),
    _f('b.review', _B, '工程管理', '送審管制', role_read='both', addons=('construction_review',)),
    _f('b.acceptance', _B, '工程管理', '驗收與結案', CRUD_APPROVE, addons=('construction_acceptance',),
       approve={'acceptance.preliminary': ('action_review', 'action_close'),
                'acceptance.final': ('action_review', 'action_approve', 'action_close', 'action_return_revision'),
                'project.closure': ('action_review', 'action_approve', 'action_close', 'action_return_revision'),
                'acceptance.defect': ('action_recheck_pass', 'action_close', 'action_reopen')}),
    _f('b.equipment', _B, '工程管理', '機具與人機', role_read='both', addons=('construction_equipment',)),
    _f('b.partner', _B, '工程管理', '廠商名錄', addons=('construction_partner',), partner=PARTNER_REFERENCE),
    _f('b.price_library', _B, '工程管理', '價格庫', role_read='both', addons=('construction_price_library',),
       hint='別家公司的人只有老闆讀得到自己公司的資料（範圍規則）'),
    _f('b.cost', _B, '工程管理', '成本分析與即時損益', CRUD_APPROVE, role_read='both',
       addons=('construction_cost_analysis',),
       models=('general.realtime.profit', 'general.realtime.profit.cost', 'profit.loss.entry'),
       approve={'general.realtime.profit': ('action_review', 'action_approve', 'action_return')}),
    _f('b.tender', _B, '工程管理', '外部標案', role_read='both', models=('construction.external.tender',),
       hint='別家公司的人只有老闆讀得到資料（範圍規則）'),
    _f('b.dashboard', _B, '工程管理', '公司儀表板', READ_ONLY, role_read='both',
       menus=('construction_company_dashboard.menu_company_dashboard',)),
    _f('b.photo', _B, '檔案管理', '照片', role_read='both', addons=('construction_photo',)),
    _f('b.meeting', _B, '檔案管理', '會議記錄', addons=('construction_meeting_record', 'qy_meeting')),
    _f('b.office', _B, '檔案管理', '公文與行事曆', role_read='both', addons=('construction_office',)),
    _f('b.document', _B, '檔案管理', '工程文件',
       role_read='both', models=('supervision.document', 'supervision.document.category', 'supervision.folder')),
    _f('b.daily_log', _B, '施工執行', '施工日誌', CRUD_APPROVE, role_read='both',
       addons=('construction_daily_log',),
       approve={'daily.log.sheet': ('action_unlock', 'action_approve_unlock_request',
                                    'action_reject_unlock_request', 'action_relock')}),
    _f('b.weekly', _B, '施工執行', '週排程', role_read='both',
       models=('construction.weekly.schedule', 'construction.weekly.schedule.line')),
    _f('b.batch', _B, '施工執行', '報表下載', READ_ONLY, role_read='both',
       menus=('construction_batch.menu_report_download_center', 'construction_batch.menu_completion_package')),
    _f('b.slip', _B, '通報單管理', '通報單', CRUD_APPROVE, role_read='both',
       addons=('construction_notification_slip', 'construction_reservation'),
       approve={'reservation.notification.slip': ('action_confirm', 'action_close', 'action_return_to_draft',
                                                  'action_cancel_slip', 'action_uncancel')}),
    _f('b.inspection', _B, '品質安全', '自主檢查', CRUD_APPROVE, role_read='both',
       models=('general.self.inspection', 'general.self.inspection.item', 'general.self.inspection.measure.line',
               'reservation.self.inspection', 'reservation.self.inspection.item',
               'reservation.self.inspection.measure.line'),
       approve={'general.self.inspection': ('action_confirm', 'action_close'),
                'reservation.self.inspection': ('action_confirm',)}),
    _f('b.inspection_type', _B, '品質安全', '自主檢查樣板', role_read='both', partner=PARTNER_REFERENCE,
       models=('self.inspection.type', 'self.inspection.type.item', 'self.inspection.type.measure',
               'self.inspection.type.stage', 'self.inspection.type.timing')),
    _f('b.defect', _B, '品質安全', '缺失改善', CRUD_APPROVE, role_read='both',
       models=('general.defect.improvement', 'reservation.defect.improvement', 'defect.improvement.prefix.config'),
       approve={'general.defect.improvement': _DEFECT_APPROVE, 'reservation.defect.improvement': _DEFECT_APPROVE}),
    _f('b.test', _B, '品質安全', '檢試驗', role_read='both', addons=('construction_test',)),
    _f('b.water', _B, '品質安全', '水位', addons=('water_level_core', 'construction_water_level')),
    _f('b.payment', _B, '計價請款', '估驗計價', CRUD_APPROVE, role_read='both',
       models=('payment.estimate', 'payment.estimate.line', 'payment.estimate.extra.item',
               'payment.estimate.extra.line'),
       approve={'payment.estimate': ('action_approve_with_check', 'action_approve')}),
    _f('b.claim', _B, '計價請款', '請款與工程驗收單', CRUD_APPROVE,
       models=('payment.claim', 'work.acceptance', 'work.acceptance.line'),
       # 段 3（2026-12-10）：標記已付款、作廢、退回草稿會改掉已核准的結果，算「審」；驗收通過、要求改善也是
       approve={'payment.claim': ('action_approve', 'action_reject', 'action_mark_paid', 'action_cancel',
                                  'action_reset_to_draft'),
                'work.acceptance': ('action_accept', 'action_request_fix', 'action_reject', 'action_reset_to_draft')}),
    _f('b.template', _B, '系統設定', '文件樣板', role_read='both', addons=('construction_template',),
       partner=PARTNER_REFERENCE),
    _f('b.audit', _B, '系統設定', '稽核紀錄', READ_ONLY, addons=('construction_audit',), partner=PARTNER_LOCKED),
    # 待辦就是核心 mail.activity（qy_todo 擴充它）；不歸進來的話它不屬於任何功能，表管不到、別家公司的人也開不了（段 3b）
    _f('b.todo', _B, '其他', '待辦與行事曆', addons=('qy_todo', 'qy_todo_office', 'calendar'), models=('mail.activity',)),
    _f('b.spreadsheet', _B, '其他', '試算表',
       addons=('spreadsheet_oca', 'spreadsheet_workspace', 'spreadsheet_dashboard', 'spreadsheet_dashboard_oca')),
    _f('b.doc_editor', _B, '其他', '文件編輯器', addons=('dobtor_doc_editor', 'dobtor_doc_editor_chienyi')),
    _f('b.helpdesk', _B, '其他', '客服服務', addons=('construction_helpdesk',)),
    _f('b.release_note', _B, '其他', '更新公告', READ_ONLY,
       models=('construction.release.entry', 'construction.release.entry.line')),
    _f('b.hr', _B, '其他', '人事（員工、考勤、休假）', addons=('hr', 'hr_attendance', 'hr_holidays'),
       partner=PARTNER_LOCKED),
    _f('b.crm', _B, '其他', 'CRM', addons=('crm',), partner=PARTNER_LOCKED),
    _f('b.mindmap', _B, '其他', '心智圖', addons=('qy_mindmap',)),
    _f('b.planning', _B, '其他', '規劃', partner=PARTNER_LOCKED,
       addons=('qy_planning', 'qy_planning_attendance', 'qy_planning_field_service',
               'qy_planning_field_service_worksheet')),
    _f('b.booking', _B, '其他', '預約與會議室', partner=PARTNER_LOCKED,
       addons=('qy_booking', 'resource_booking', 'qy_resource_booking', 'qy_room')),
    # ════ 手機 ════（路由 → 功能 的對照在 construction_portal/controllers/access_map.py）
    _f('p.project', _P, '工程', '工程（首頁、工程資料、建工程）', (OP_READ, OP_CREATE, OP_WRITE), read_locked=True),
    _f('p.dashboard', _P, '工程', '儀表板', READ_ONLY),
    _f('p.schedule', _P, '工程', '進度與工期展延', (OP_READ, OP_APPROVE)),
    _f('p.daily_log', _P, '現場', '施工日誌', (OP_READ, OP_CREATE, OP_WRITE, OP_APPROVE),
       hint='審＝主管標記已填'),
    _f('p.inspection', _P, '現場', '自主檢查', (OP_READ, OP_CREATE, OP_WRITE, OP_APPROVE),
       hint='審＝主管確認；結案在下一列'),
    _f('p.inspection_close', _P, '現場', '自主檢查結案', (OP_APPROVE,), hint='審＝監造結案'),
    _f('p.inspection_type', _P, '現場', '自主檢查樣板庫', CRUD),
    # 手機沒有刪缺失單的功能，所以沒有「刪」；刪別人上傳的照片一律看「照片」那一列的「刪」
    _f('p.defect', _P, '現場', '缺失改善', (OP_READ, OP_CREATE, OP_WRITE, OP_APPROVE)),
    _f('p.photo', _P, '現場', '照片', CRUD, hint='刪＝刪別人上傳的照片（自己上傳的一定可以刪）；各種單據上的照片也看這一格'),
    _f('p.slip', _P, '現場', '通報單', (OP_READ, OP_WRITE, OP_APPROVE)),
    _f('p.document', _P, '現場', '文件與檔案', (OP_READ, OP_CREATE)),
    _f('p.test', _P, '現場', '檢試驗', READ_ONLY),
    _f('p.water', _P, '其他', '水位', READ_ONLY),
    # 公文與行事曆在手機上分兩列：現況兩者規則不同（公文現場人員以上能建、行事曆要老闆主管），一列表達不了
    _f('p.office_doc', _P, '其他', '公文', (OP_READ, OP_CREATE, OP_WRITE), hint='改＝標為已辦、重新開啟'),
    _f('p.calendar', _P, '其他', '行事曆', (OP_READ, OP_CREATE, OP_WRITE),
       hint='改＝改時間、標為已完成（權責人本人一定可以標完成）'),
    _f('p.docs', _P, '其他', '線上文件與試算表', (OP_READ, OP_WRITE),
       hint='每份文件看不看得到、能不能改，還要看它的分享設定'),
    _f('p.feedback', _P, '其他', '意見回饋', (OP_READ, OP_CREATE), hint='每個人只看得到自己提的'),
    _f('p.release_note', _P, '其他', '更新公告', READ_ONLY),
)
FEATURE_BY_KEY = {f.key: f for f in FEATURES}

# 手機上「限監造單位」的功能（營造方看不到）：2026-12-10 以前寫死在 res.users._portal_other_data_visible()。
# 起始值已經不照它（見 PHONE_OPEN_TO_ALL）；留著給不受表管的帳號照舊規則判斷（res.users._phone_legacy）。
PHONE_SUPERVISION_ONLY = frozenset({'p.water', 'p.feedback'})
# 2026-12-11 使用者（問「舊的營造廠主管帳號（沒轉換過的）還不能送意見回饋，要不要處理」答「處理」）：
# 舊的營造廠主管手機不受表管（照 _phone_legacy），意見回饋的查、增另外放行給範圍合格的（每人仍只看得到自己提的）。
PHONE_LEGACY_MANAGER_OPEN = frozenset({'p.feedback'})
# 手機上起始值對所有等級、兩頁都全開的功能：
#   p.water、p.feedback——使用者 2026-12-10：「水位也是大家都可以查」「意見回饋大家都要可以增加，要不然就無法所有使用者
#   都寫意見回饋」（起始值裡不照現況的地方：對照檔比對時要另外斷言）；
#   p.docs——現況就是每份文件的分享設定（模型存取權＋紀錄規則）決定，沒有等級之分，表只是多一道總開關。
PHONE_OPEN_TO_ALL = frozenset({'p.water', 'p.feedback', 'p.docs'})
# 手機上「增／改」限管理層級（老闆、主管，不分方別）的功能：行事曆（construction_office portal_calendar：_portal_can_manage）
# ——現在只剩不受表管的帳號照這條（_phone_legacy）；起始值見下一條。
PHONE_MANAGE_WRITE = frozenset({'p.calendar'})
# 2026-12-11 使用者（問「手機上這五項要不要也對現場人員、閱覽者開」答「要」）：五項在手機上對應的是行事曆（p.calendar；
# 線上文件與試算表 p.docs 本來就全開，請款、心智圖、待辦手機沒有）。起始值所有等級、兩頁都全開。
# 只改起始值：不受表管的帳號照舊規則（_phone_legacy 不看這個常數）。
PHONE_SEED_OPEN_TO_ALL = frozenset({'p.calendar'})
# 手機上限「監造方後台人員」才能增改刪的功能（portal.py _can_manage_inspection_types）
PHONE_BACKEND_STAFF_ONLY = frozenset({'p.inspection_type'})
# 手機上「審」是主管確認類的功能：兩方的老闆、主管都能做（_require_manage），不限監造單位
# （日誌「標記已填」、自主檢查「確認」；2026-12-10 現況對照檔 baseline/phone.json 的 log_mark_filled、insp_confirm）
PHONE_MANAGE_APPROVE = frozenset({'p.daily_log', 'p.inspection'})
# 手機上「增／改」本身就是審核類（限監造單位的管理層級）的功能：建工程、改工程資訊（_require_review）
PHONE_REVIEW_GATED_WRITE = frozenset({'p.project'})

_NONE = frozenset()


# 2026-12-11 使用者（問心智圖「同步到工程」要不要開）：「開，本來就要可以新增工項」——後台的老闆、主管對「工項」
# 起始值開查、增、改（同步會建工項、也會改已對應的工項）；刪他沒說，照現在（不開）。不屬於上面兩組，對照檔另外斷言。
ROLE_SEED_OPS = {'b.task': frozenset({OP_READ, OP_CREATE, OP_WRITE})}
# 2026-12-10 使用者（看過起始值預覽後）：「待辦與行事曆、試算表、文件編輯器、心智圖、請款與工程驗收單——
# 以上大家都要能增刪改查（到時候再關）」。這五項的後台起始值對老闆、主管也開查增改刪；
# 「審」他沒提，照現在（不開）。這是起始值裡唯一不照現況的地方：對照檔比對時這五項要另外斷言。
OPEN_TO_ALL = frozenset({'b.todo', 'b.spreadsheet', 'b.doc_editor', 'b.mindmap', 'b.claim'})
# 2026-12-10 使用者：「水位也是大家都可以查」——後台的老闆、主管也開「查」（只開查；資料範圍照固定規則，段 3 接上）
READ_OPEN_TO_ALL = frozenset({'b.water'})
_CRUD_SET = frozenset(CRUD)


def seed_ops(side, tier, feature):
    """某一頁（side）某等級對某功能的起始值：回傳打勾的動作（frozenset）；這個等級沒有這個入口回 None。

    代操作員不分頁：side 傳哪一頁結果都一樣。規則逐條對應 2026-12-10 的程式行為（出處寫在各分支）。
    """
    ops = frozenset(feature.ops)
    if tier in FULL_TIERS:
        # 代操作員、公司員工：後台與手機都全開（_is_company_staff → _portal_can_manage／_portal_review_visible）
        return ops
    if feature.surface == SURFACE_BACKEND:
        if tier in PHONE_ONLY_TIERS:
            return None  # 現場人員、閱覽者沒有後台
        # 老闆、主管的後台帳號：角色帳號白名單上的功能只有「查」，其餘全關
        # （construction_company_dashboard ir_ui_menu.ROLE_MENU_XMLIDS、rule_scope 非 read 一律拒）
        if feature.key in ROLE_SEED_OPS:
            return ops & ROLE_SEED_OPS[feature.key]
        if feature.key in OPEN_TO_ALL:
            return ops & _CRUD_SET
        if feature.role_read == 'both' or feature.key in READ_OPEN_TO_ALL:
            return frozenset({OP_READ})
        return _NONE
    # ── 手機 ──
    if feature.key in PHONE_OPEN_TO_ALL or feature.key in PHONE_SEED_OPEN_TO_ALL:
        return ops
    contractor = side == SIDE_CONTRACTOR
    if tier == TIER_OBSERVER:
        return ops & {OP_READ}  # 閱覽者只能看（_portal_can_write 為否）
    on = set(ops & {OP_READ, OP_CREATE, OP_WRITE})  # 現場人員以上能填（PORTAL_WRITE_LEVELS）
    manage = tier in LEVEL_TIERS
    if manage:
        on |= ops & {OP_UNLINK}  # 刪別人的照片等：管理層級（_portal_can_delete_others_photos）
        if not contractor or feature.key in PHONE_MANAGE_APPROVE:
            on |= ops & {OP_APPROVE}  # 審核類：管理層級而且不是營造方（_portal_review_visible）；主管確認類不分方別
    if feature.key in PHONE_BACKEND_STAFF_ONLY:
        on &= {OP_READ}  # 樣板庫：前台帳號與角色帳號只能看和下載
    if feature.key in PHONE_REVIEW_GATED_WRITE and not (manage and not contractor):
        on &= {OP_READ}  # 建工程、改工程資訊：限監造方的老闆、主管
    if feature.key in PHONE_MANAGE_WRITE and not manage:
        on &= {OP_READ}  # 行事曆：新增、改時間限老闆、主管
    return frozenset(on)


def partner_cap(feature):
    """別家公司的人（後台的老闆、主管）對這個後台功能最多能開哪些動作。"""
    if feature.partner == PARTNER_LOCKED:
        return _NONE
    if feature.partner == PARTNER_REFERENCE:
        return frozenset(feature.ops) & {OP_READ}
    return frozenset(feature.ops)


def tier_cap(feature, tier):
    """這個等級對這個功能最多能開哪些動作（固定規則；表與個人例外都開不過它，畫面上是鎖住的格子）。

    * 後台：別家公司的人（老闆、主管）照 partner_cap。
    * 手機的樣板庫：增改刪只有自家人（代操作員、公司員工）能開——樣板是各工程共用的，而且樣板 docx 的套印引擎
      沒有沙箱（construction_portal portal.py _can_manage_inspection_types）。
    """
    ops = frozenset(feature.ops)
    if feature.surface == SURFACE_BACKEND:
        return partner_cap(feature) if tier in LEVEL_TIERS else ops
    if feature.key in PHONE_BACKEND_STAFF_ONLY and tier not in FULL_TIERS:
        return ops & {OP_READ}
    return ops


def build_model_map(models):
    """後台功能管得到的模型：{模型名: 功能 key}。

    models＝可疊代的 (模型名, 最先定義它的模組)（呼叫端從 registry 取 _original_module；抽象與暫存模型不要傳進來）。
    個別指定（Feature.models）優先於模組歸屬（Feature.addons）；兩邊都沒列到的模型不在結果裡＝不受開關表影響。
    """
    by_model, by_addon = {}, {}
    for feature in FEATURES:
        if feature.surface != SURFACE_BACKEND:
            continue
        for name in feature.models:
            by_model[name] = feature.key
        for addon in feature.addons:
            by_addon[addon] = feature.key
    result = {}
    for name, addon in models:
        key = by_model.get(name) or by_addon.get(addon)
        if key:
            result[name] = key
    return result
