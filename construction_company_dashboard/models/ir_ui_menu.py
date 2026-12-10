# -*- coding: utf-8 -*-
"""營造廠主管與後台角色帳號的選單允許清單（合約 §3.7；角色帳號 S1，2026-11-10）。

* 營造廠主管：只看得到「公司儀表板」「進度表圖表」與它們的上層選單（不給工程案件選單：工程表單的數量按鈕會讀到看不到的模型而報錯）。
* 後台角色帳號：公司儀表板、估驗計價、成本分析、即時損益、契約工項、契約變更單、進度表／進度明細／進度表圖表／進度報告、
  手機版（S2：回手機首頁）。2026-11-26 起分段開到和代操作員同一套選單（全部唯讀；A1＝現場資料、A2＝下載入口、A3＝設定類清單）。
  有些選單自己或上層限定「工程後台使用者」群組（進度明細、契約材料清單、外部標案；A3：整個「系統設定」、
  檢試驗的「設定」、照片分類）：角色帳號不帶那個群組，
  改在 security/role_menu_groups.xml 把角色群組加到選單上（只加不拿掉，別的帳號看到的選單不變）。
  判斷排在營造廠主管之前（營造方角色帳號也帶營造廠主管群組）。
選單 xmlid 先定成常數：沒裝的模組（成本分析是選裝）或還沒建的選單略過。
"""
from odoo import api, models, tools

from odoo.addons.construction_supervision_base.models import access_features as af
from .rule_scope import DENY_DOMAIN

SWITCH_MODEL = 'construction.access.switch'
ROLE_READ_BOTH = 'both'     # access_features：原本的角色帳號白名單就讀得到的功能
# 段 3b：儀表板（試算表那一列涵蓋的兩個儀表板模組）對別家公司的人維持擋（審查筆記 PARTNER_APP_spreadsheet.md），
# 選單也不給
PARTNER_MENU_EXCLUDED_ADDONS = frozenset({'spreadsheet_dashboard', 'spreadsheet_dashboard_oca'})
# App 自己的「使用者」群組：選單限定這些群組時由權限開關表代替（別家公司的帳號不能帶其他群組，res_users_guard）；
# 其他群組（系統管理、App 的管理群組、技術功能）照核心，本人沒有就不給（開發站實測 12-10：設定 › 技術、各 App 的設定與管理選單）
PARTNER_APP_USER_GROUPS = ('spreadsheet_oca.group_user', 'dobtor_doc_editor.group_doc_editor')

ALLOWED_MENU_XMLIDS = (
    'construction_company_dashboard.menu_company_dashboard',
    'construction_progress.menu_progress_chart_dashboard',
)
# 後台角色帳號（xmlid 逐一讀 views/menu.xml 確認）
ROLE_MENU_XMLIDS = (
    'construction_company_dashboard.menu_company_dashboard',        # 工程管理 > 工程總覽 > 公司儀表板
    'construction_supervision_base.menu_estimate',                  # 計價請款 > 估驗計價（construction_payment 掛上 action）
    'construction_cost_analysis.menu_cost_analysis',                # 計價請款 > 成本分析（選裝）
    'construction_general.menu_general_realtime_profit',            # 計價請款 > 即時損益
    'construction_supervision_base.menu_supervision_task',          # 工程管理 > 工程總覽 > 契約工項
    'construction_contract_change.menu_contract_change_order',      # 工程管理 > 契約管理 > 契約變更單
    'construction_progress.menu_progress_schedule',                 # 工程管理 > 進度管理 > 進度表
    'construction_progress.menu_progress_schedule_line',            # 進度明細
    'construction_progress.menu_progress_chart_dashboard',          # 進度表圖表
    'construction_progress.menu_progress_task_schedule',            # 工項施工時程（甘特圖第三段，2026-12-01；唯讀）
    'construction_general.menu_general_progress_report',            # 進度報告
    'construction_company_dashboard.menu_role_phone_home',          # 手機版（回 /construction；S2）
    'construction_office.menu_official_doc',                        # 檔案管理 > 公文（選裝；淞源 C10）
    'construction_office.menu_calendar_event',                      # 工程管理 > 行事曆（選裝；淞源 C7）
    # ── A1（2026-11-26）：和代操作員同一套選單的第一段「現場資料」。只列葉節點（列上層會把底下全部放行）──
    'construction_daily_log.menu_daily_log_my',                     # 施工執行 > 施工日誌 > 我的日誌
    'construction_daily_log.menu_daily_log_all',                    # 所有日誌
    'construction_daily_log.menu_weekly_schedule',                  # 施工排程
    'construction_daily_log.menu_contract_material',                # 契約材料清單
    'construction_quality.menu_general_self_inspection',            # 品質安全 > 自主檢查 > 一般式自主檢查
    'construction_quality.menu_reservation_self_inspection',        # 預約式自主檢查
    'construction_general.menu_general_defect_improvement_contractor',      # 品質安全 > 缺失管理（一般式三個）
    'construction_general.menu_general_defect_improvement_supervision',
    'construction_general.menu_general_defect_improvement_overdue',
    'construction_quality.menu_reservation_defect_improvement_contractor',  # 缺失管理（預約式三個）
    'construction_quality.menu_reservation_defect_improvement_supervision',
    'construction_quality.menu_reservation_defect_improvement_overdue',
    'construction_test.menu_test_record',                           # 品質安全 > 檢試驗管理 > 檢(試)驗管制記錄
    'construction_test.menu_test_task_statistics',                  # 工項檢試驗統計
    'construction_test.menu_test_warning',                          # 檢驗預警通知
    'construction_notification_slip.menu_notification_slip_list',   # 通報單管理 > 通報單
    'construction_notification_slip.menu_notification_slip_in_progress',    # 執行中通報單
    'construction_photo.menu_supervision_photo',                    # 檔案管理 > 照片管理 > 工程照片
    'construction_supervision_base.menu_supervision_attachment_all',        # 檔案管理 > 文件管理 > 檔案總覽
    'construction_supervision_base.menu_supervision_folder',        # 文件管理 > 設定 > 資料夾管理
    'construction_supervision_base.menu_supervision_project',       # 工程管理 > 工程總覽 > 工程案件
    'construction_review.menu_review_application_all',              # 工程管理 > 送審管制表（選裝）
    'construction_review.menu_plan_control',                        # 工程管理 > 計畫書管制表（選裝）
    'construction_equipment.menu_daily_log_man_machine',            # 工程管理 > 人機管理 > 所有人機紀錄（選裝）
    'construction_equipment.menu_daily_log_man_machine_personnel',  # 人員出工統計
    'construction_equipment.menu_daily_log_man_machine_equipment',  # 機具使用統計
    'construction_company_dashboard.menu_external_tender',          # 工程管理 > 工程總覽 > 外部標案（只有老闆讀得到資料）
    'construction_contract_change.menu_contract_change_order_applied',      # 工程管理 > 契約管理 > 已套用變更單
    # ── A2（2026-11-27，使用者明說「開」）：六個下載入口。只列葉節點——同一層的「上傳檔案」「批次上傳照片」不在清單裡，照舊看不到 ──
    'construction_batch.menu_report_download_center',               # 報表／下載 > 批次下載（選裝）
    'construction_batch.menu_daily_log_batch_download',             # 施工執行 > 施工日誌 > 批次下載（同一支精靈）
    'construction_batch.menu_payment_batch_download',               # 計價請款 > 報表下載 > 批次下載（同一支精靈）
    'construction_batch.menu_completion_package',                   # 報表／下載 > 竣工打包
    'construction_supervision_base.menu_supervision_attachment_download',   # 檔案管理 > 文件管理 > 批次下載
    'construction_photo.menu_photo_batch_download',                 # 檔案管理 > 照片管理 > 批次下載照片
    # ── A3（2026-11-27）：設定類清單，全部唯讀。只列葉節點——同一層的「從價格庫匯入工項」「開參觀帳號」不在清單裡，照舊看不到 ──
    'construction_equipment.menu_personnel_type',                   # 工程管理 > 人機管理 > 人員機具設定（選裝）
    'construction_test.menu_test_standard',                         # 品質安全 > 檢試驗管理 > 檢試驗項目設定
    'construction_test.menu_test_formula_template',                 # 檢試驗管理 > 設定 > 公式範本庫
    'construction_quality.menu_defect_improvement_prefix_config',   # 品質安全 > 缺失管理 > 編號前綴設定
    'construction_quality.menu_self_inspection_type',               # 品質安全 > 自主檢查 > 自主檢查類型設定
    'construction_quality.menu_self_inspection_type_library',       # 系統設定 > 樣板設定 > 自主檢查項目樣板庫
    'construction_supervision_base.menu_document_category',         # 檔案管理 > 文件管理 > 設定 > 文件分類
    'construction_photo.menu_photo_category',                       # 檔案管理 > 照片管理 > 照片分類
    'construction_photo.menu_photo_tag',                            # 照片標籤
    'construction_price_library.menu_price_library_category',       # 系統設定 > 價格庫（選裝；只有老闆讀得到自己公司的）
    'construction_price_library.menu_price_library_item',
    'construction_price_library.menu_price_library_item_history',
    'construction_office.menu_visit_grant',                         # 系統設定 > 參觀帳號 > 已開的參觀帳號（選裝；只有監造方讀得到）
    'construction_template.menu_document_template_all',             # 系統設定 > 樣板設定 > 全部樣板與依類型的五個
    'construction_template.menu_document_template_daily_log',
    'construction_template.menu_document_template_inspection',
    'construction_template.menu_document_template_defect',
    'construction_template.menu_document_template_estimate',
    'construction_template.menu_document_template_progress',
)


class IrUiMenu(models.Model):
    _inherit = 'ir.ui.menu'

    def _dash_allowed_menu_ids(self, xmlids=ALLOWED_MENU_XMLIDS):
        """允許清單選單＋它們的上層（parent_path 取）＋底下的子選單。"""
        Menu = self.sudo().with_context(**{'ir.ui.menu.full_list': True, 'active_test': False})
        ids = set()
        for xmlid in xmlids:
            menu = self.env.ref(xmlid, raise_if_not_found=False)
            if not menu:
                continue
            menu = menu.sudo()
            ids.update(int(i) for i in (menu.parent_path or '').split('/') if i)
            ids.update(Menu.search([('id', 'child_of', menu.id)]).ids)
        return ids

    @api.model
    @tools.ormcache('uid')
    def _dash_switch_menu_ids(self, uid):
        """權限開關表段 3：表上替這個帳號開了「查」、但不在原本白名單設計裡（role_read 不是 both）的後台功能，它們的選單
        ＋上層（frozenset）。選單屬於哪個功能：選單 xmlid 的模組在功能的 addons、動作的模型歸那個功能、或列在功能的 menus。
        表一改就清快取（access_switch._switch_changed）；群組變動核心自己會清。"""
        if SWITCH_MODEL not in self.env.registry:
            return frozenset()
        Switch = self.env[SWITCH_MODEL]
        user = self.env['res.users'].sudo().browse(uid)
        wanted = {feature.key: feature for feature in af.FEATURES
                  if feature.surface == af.SURFACE_BACKEND and feature.role_read != ROLE_READ_BOTH
                  and Switch._backend_allowed(user, feature.key, af.OP_READ)}
        if not wanted:
            return frozenset()
        model_features = Switch._entry_features()
        by_menu_xmlid = {xmlid: key for key, feature in wanted.items() for xmlid in feature.menus}
        by_module = {addon: key for key, feature in wanted.items() for addon in feature.addons}
        Menu = self.sudo().with_context(**{'ir.ui.menu.full_list': True, 'active_test': False})
        modules = {data.res_id: (data.module, f'{data.module}.{data.name}') for data in self.env['ir.model.data'].sudo().search(
            [('model', '=', 'ir.ui.menu')])}
        # 選單鏈上每一層限定的群組本人都要有；App 自己的使用者群組由表代替；技術功能（group_no_one）不給
        no_one = self.env.ref('base.group_no_one', raise_if_not_found=False)
        satisfied = set(user.groups_id.ids) - ({no_one.id} if no_one else set())
        satisfied |= {group.id for group in (self.env.ref(xmlid, raise_if_not_found=False)
                                             for xmlid in PARTNER_APP_USER_GROUPS) if group}
        menus = Menu.search([])
        groups_of = {menu.id: set(menu.groups_id.ids) for menu in menus}

        def groups_ok(menu):
            chain = (int(i) for i in (menu.parent_path or '').split('/') if i)
            return all(not groups_of.get(mid) or groups_of[mid] & satisfied for mid in chain)

        ids = set()
        for menu in menus:
            module, xmlid = modules.get(menu.id, (None, None))
            action_model = getattr(menu.action, 'res_model', None) if menu.action else None
            if not menu.active or module in PARTNER_MENU_EXCLUDED_ADDONS or not groups_ok(menu):
                continue
            if action_model and not self._dash_can_read(user, action_model):
                continue    # 打開的模型這個人讀不到（沒有存取權或範圍規則拒）：打開也是被拒，選單不給
            if menu.action and getattr(menu.action, 'groups_id', False) and not (menu.action.groups_id & user.groups_id):
                continue    # 動作本身限群組：核心載入動作時會拒
            if (xmlid in by_menu_xmlid or module in by_module
                    or (action_model and model_features.get(action_model) in wanted)):
                ids.update(int(i) for i in (menu.parent_path or '').split('/') if i)
        return frozenset(ids)

    def _dash_can_read(self, user, model_name):
        """user 讀得到 model_name 的紀錄嗎：模型存取權有讀，而且範圍規則不是「全拒」。"""
        if model_name not in self.env:
            return False
        if not self.env['ir.model.access'].with_user(user).check(model_name, 'read', raise_exception=False):
            return False
        domain = self.env['ir.rule'].with_user(user)._compute_domain(model_name, 'read')
        return [tuple(leaf) for leaf in (domain or []) if not isinstance(leaf, str)] != list(DENY_DOMAIN)

    @api.model
    def _visible_menu_ids(self, debug=False):
        visible = super()._visible_menu_ids(debug)
        user = self.env.user
        if not user or user._is_public():
            return visible
        # 表上開了的功能的選單（_dash_switch_menu_ids）不再和核心的群組過濾取交集：別家公司的帳號不能帶其他群組
        # （res_users_guard），而試算表等 App 的頂層選單綁了 App 自己的使用者群組。改由 _dash_switch_menu_ids 自己判斷
        # （選單有效、動作沒限群組、打開的模型讀得到）；紀錄的讀寫照常由存取權與範圍規則把關。
        if user._is_role_account():
            return (visible & self._dash_allowed_menu_ids(ROLE_MENU_XMLIDS)) | self._dash_switch_menu_ids(user.id)
        if user._dash_is_contractor_manager():
            return (visible & self._dash_allowed_menu_ids()) | self._dash_switch_menu_ids(user.id)
        return visible
