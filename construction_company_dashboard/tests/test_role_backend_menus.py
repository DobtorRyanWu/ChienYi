# -*- coding: utf-8 -*-
"""後台角色帳號的後台開到和代操作員同一套選單（2026-11-26 使用者決定，分段；A1＝現場資料）。

沿用 test_role_accounts.RoleMatrixCase 的夾具（營造老闆 A、營造主管 A、監造老闆、監造主管；工程 P（A＋B）、PA、PB、PS2、
PD、PT、R；A1 新開的模型每個工程各一筆）。「看得到哪幾筆」的逐筆比對在 test_role_accounts 的矩陣（四種角色 × 模型，兩個方向）；
這裡驗 A1 另外幾件事，期望值都由測試獨立寫出：

1. 表單上「跳到相關清單」的按鈕只放角色帳號；放行的每一支原始碼沒有 sudo、沒有寫入（之後有人加了會紅）。
2. 範圍外的單據按這些按鈕：讀自己欄位的那幾支直接 AccessError；不讀欄位的那幾支開出來的清單是空的。
3. 新開的模型寫不進去；只用電腦的營造廠主管、前台營造帳號、控台讀取帳號一筆都讀不到（範圍不變）。
   例外：材料送審 2026-11-28 起營造廠主管與前台營造帳號也看得到自己承攬工程的（使用者定）。
4. 多營造廠共用的工程：檢試驗數據只看得到自己營造廠那一筆；人機項目主檔 2026-11-28 起照舊系統全開
   （合計是整個工程的，含別家與未歸屬日誌）。
5. 外部標案：老闆主管都讀得到自己公司的（2026-11-28 前只給老闆）；標案地圖的外部標案圖層角色帳號也看得到同一批。
6. 原本被選單群組擋住的三個選單看得到；四個只會寫入的入口照舊不開、精靈建不起來。
"""
import inspect
import re

from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.construction_company_dashboard.models import method_gate
from odoo.addons.construction_company_dashboard.models.method_gate import gate_verdict, is_custom_module

from .test_role_accounts import MODULE, RoleMatrixCase
from .test_scope_rules import DENIED

# 表單上「跳到相關清單」的按鈕（測試獨立寫一份；與 method_gate.ROLE_NAV_METHODS 逐項對帳）
EXPECT_NAV_METHODS = {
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
    # A3（2026-11-27）：設定類清單表單上的按鈕
    ('price.library.item', 'action_view_sources'),
    ('price.library.item', 'action_view_history'),
    ('price.library.category', 'action_view_items'),
    ('self.inspection.type', 'action_view_inspections'),
    ('supervision.test.standard', 'action_view_test_records'),
    ('supervision.test.standard', 'action_view_statistics'),
    ('supervision.document.category', 'action_view_documents'),
    ('document.template', 'action_download_template'),
}
# 這些按鈕的原始碼裡不可以出現的寫法：提權、換身分、寫入、直接下 SQL、發訊息
FORBIDDEN_IN_NAV_SOURCE = re.compile(
    r'\bsudo\s*\(|\bwith_user\s*\(|\.write\s*\(|\.create\s*\(|\.unlink\s*\(|\.copy\s*\(|cr\.execute|message_post|'
    r'\bwith_company\s*\(|\.su\b')
# 表單上會寫入的流程按鈕與匯出按鈕（抽幾個當反證：角色帳號照舊被閘門擋）
STILL_BLOCKED_METHODS = (
    ('daily.log.sheet', 'action_unlock'),
    ('general.self.inspection', 'action_confirm'),
    ('reservation.notification.slip', 'action_start'),
    ('general.defect.improvement', 'action_verify_pass'),
    ('acceptance.final', 'action_export_acceptance_template'),      # 驗收紀錄匯出（A2 沒開；檢試驗的匯出 A2 已開，見 test_role_downloads）
    ('project.project', 'action_create_standard_folders'),
    # A3 沒開的：樣板表單上會寫入或提權的按鈕、檢試驗項目上開精靈的按鈕
    ('document.template', 'action_duplicate'),
    ('document.template', 'action_open_in_editor'),
    ('document.template', 'action_download_default_template'),
)
# 原本被選單自己的群組擋住的三個選單（進度明細早就在允許清單裡，卻一直看不到）
GROUP_RESTRICTED_MENUS = (
    'construction_progress.menu_progress_schedule_line',
    'construction_daily_log.menu_contract_material',
    f'{MODULE}.menu_external_tender',
    # A3（2026-11-27）：整個「系統設定」、檢試驗的「設定」、照片分類
    'construction_supervision_base.menu_system_config_root',
    'construction_test.menu_test_config',
    'construction_photo.menu_photo_category',
)
# 只會寫入的四支精靈（模型；沒裝的略過）
WRITE_ONLY_WIZARDS = (
    'supervision.folder.upload.wizard',
    'supervision.photo.upload.wizard',
    'price.library.import.wizard',
    'construction.visit.account.wizard',
)
# A1 新開、角色帳號專屬的模型（測試獨立寫一份）：別的受限帳號一筆都讀不到
A1_ROLE_ONLY_MODELS = (
    'construction.contract.material', 'supervision.project.member',
    'supervision.test.frequency.condition', 'daily.log.man.machine', 'supervision.test.record.value',
    'construction.external.tender', 'supervision.photo.category', 'supervision.photo.tag', 'personnel.type',
    # A3（2026-11-27）：設定類清單新開的
    'defect.improvement.prefix.config', 'supervision.test.formula.variable', 'supervision.test.formula.template',
    'supervision.test.formula.template.variable', 'document.template', 'price.library.category',
    'price.library.item', 'price.library.item.history', 'price.library.item.source', 'construction.visit.grant',
)


@tagged('post_install', '-at_install', MODULE)
class TestRoleBackendMenusA1(RoleMatrixCase):

    def _installed(self, pairs):
        return [(model, method) for model, method in sorted(pairs) if model in self.env]

    # ── 1. 跳到相關清單的按鈕 ─────────────────────────────────────────────
    def test_nav_methods_list_matches(self):
        self.assertEqual(set(method_gate.ROLE_NAV_METHODS), EXPECT_NAV_METHODS)

    def test_nav_methods_only_for_role_accounts(self):
        pairs = self._installed(EXPECT_NAV_METHODS)
        self.assertGreaterEqual(len(pairs), 15, '前提：這些模型大多有裝')
        for model, method in pairs:
            self.assertTrue(callable(getattr(type(self.env[model]), method, None)), f'{model}.{method} 不存在')
            for user in self.roles:
                self.assertEqual(gate_verdict(self.env(user=user), model, method), [],
                                 f'{user.login}：{model}.{method} 要放行')
            for user in (self.mgr_a, self.portal_a, self.console):
                self.assertTrue(gate_verdict(self.env(user=user), model, method),
                                f'{user.login}：{model}.{method} 照舊被閘門擋（只放角色帳號）')
            # 反證：監造方後台人員本來就不受閘門管
            self.assertEqual(gate_verdict(self.env(user=self.sup), model, method), [])

    def test_nav_methods_source_has_no_sudo_or_write(self):
        """放行的每一支，自訂模組的每一層實作都只能讀自己、回動作。掃描器要真的掃到東西。"""
        scanned = 0
        for model, method in self._installed(EXPECT_NAV_METHODS):
            for cls in type(self.env[model]).mro():
                if method not in vars(cls):
                    continue
                module = (getattr(cls, '__module__', '') or '').split('.')
                if len(module) < 3 or module[:2] != ['odoo', 'addons'] or not is_custom_module(module[2]):
                    continue        # 官方模組的實作不經過閘門（照原本的 ACL 與規則）
                source = inspect.getsource(vars(cls)[method])
                hit = FORBIDDEN_IN_NAV_SOURCE.search(source)
                self.assertFalse(hit, f'{model}.{method}（{cls.__module__}）出現 {hit.group(0) if hit else ""!r}：'
                                      '這支只准讀自己、回動作；要加提權或寫入就不能留在 ROLE_NAV_METHODS')
                self.assertIn('return', source)
                scanned += 1
        self.assertGreaterEqual(scanned, 15, f'掃描器至少要掃到 15 支實作：{scanned}')

    def test_workflow_and_export_buttons_still_blocked(self):
        for model, method in self._installed(STILL_BLOCKED_METHODS):
            self.assertTrue(callable(getattr(type(self.env[model]), method, None)), f'{model}.{method} 不存在')
            for user in self.roles:
                self.assertTrue(gate_verdict(self.env(user=user), model, method),
                                f'{user.login}：{model}.{method} 會寫入或匯出，照舊被擋')

    # ── 2. 範圍外的單據 ─────────────────────────────────────────────────
    def test_nav_on_out_of_scope_record(self):
        """營造老闆 A 對 B 的工程 PB：讀工程名稱的按鈕直接 AccessError；不讀欄位的按鈕回的清單是空的。"""
        env = self._env_of(self.cb)
        outside = env['project.project'].browse(self.p_b.id)
        with self.assertRaises(AccessError):
            outside.action_view_photos()            # 動作名稱用到工程名稱 → 以本人身分讀不到
        action = outside.action_view_folders()      # 不讀任何欄位：回一個只帶條件的動作
        self.assertEqual(action['res_model'], 'supervision.folder')
        self.assertFalse(env[action['res_model']].search(action['domain']), '範圍外工程的資料夾一筆都列不出來')
        # 範圍內：照常回動作，清單就是那個工程的
        inside = env['project.project'].browse(self.p_a.id)
        action = inside.action_view_tasks()
        tasks = env[action['res_model']].search(action['domain'])
        self.assertEqual(tasks, env['project.task'].browse(self.tasks[self.p_a].id))

    # ── 3. 唯讀、別的受限帳號不變 ───────────────────────────────────────────
    def test_new_models_read_only(self):
        material = self.env['construction.contract.material'].search(
            [('project_id', '=', self.p_a.id), ('name', '=', 'ROLE 契約材料')])
        self.assertEqual(len(material), 1)
        for user in self.cb | self.sb:
            env = self._env_of(user)
            record = env['construction.contract.material'].browse(material.id)
            self.assertEqual(record.name, 'ROLE 契約材料', f'{user.login}：前提：讀得到')
            with self.assertRaises(AccessError, msg=f'{user.login} 改'):
                record.write({'name': 'ROLE 改掉'})
            with self.assertRaises(AccessError, msg=f'{user.login} 建'):
                env['construction.contract.material'].create({'project_id': self.p_a.id, 'name': 'ROLE 新增'})
            with self.assertRaises(AccessError, msg=f'{user.login} 刪'):
                record.unlink()
            with self.assertRaises(AccessError, msg=f'{user.login} 建照片標籤'):
                env['supervision.photo.tag'].create({'name': 'ROLE 不該建得起來'})
        self.assertEqual(material.name, 'ROLE 契約材料')

    def test_other_restricted_accounts_read_nothing_new(self):
        """只用電腦的營造廠主管、前台營造帳號、控台讀取帳號：A1 新開的模型一筆都讀不到（ACL 擋或範圍規則擋）。"""
        checked = 0
        for model in A1_ROLE_ONLY_MODELS:
            if model not in self.env:
                continue
            self.assertTrue(self.env[model].sudo().search_count([]), f'前提：{model} 有資料')
            for user in (self.mgr_a, self.portal_a, self.console):
                try:
                    count = self._env_of(user)[model].search_count([])
                except AccessError:
                    count = 0
                self.assertEqual(count, 0, f'{user.login} × {model}')
                checked += 1
        self.assertGreaterEqual(checked, 21)

    def test_project_form_count_fields_readable(self):
        """工程案件表單上的「初始設定」數量欄位會以本人身分去數幾個設定模型（人員機具設定、編號前綴…）；
        沒有讀取權的要算成 0，不能讓整張表單開不起來（真瀏覽器實測：修前 AccessError）。
        A3（2026-11-27）起角色帳號讀得到編號前綴設定：數到的是自己看得到的那個工程的筆數；
        沒有讀取權的例子改用只用電腦的營造廠主管。"""
        names = ['init_equipment_count', 'init_inspection_count', 'init_test_count', 'init_template_count',
                 'init_prefix_count']
        Prefix = self.env['defect.improvement.prefix.config']
        for user in self.roles:
            project = self._env_of(user)['project.project'].browse(self.expect_projects[user][:1].id)
            values = project.read(names)[0]
            configured = Prefix.search_count([('project_id', '=', project.id)])
            self.assertEqual(configured, 1, '前提：這個工程配了一筆編號前綴')
            self.assertTrue(self._env_of(user)['defect.improvement.prefix.config'].has_access('read'), user.login)
            self.assertEqual(values['init_prefix_count'], configured, user.login)
        # 沒有讀取權的帳號（只用電腦的營造廠主管）：算成 0，表單照樣讀得出來
        self.assertFalse(self._env_of(self.mgr_a)['defect.improvement.prefix.config'].has_access('read'),
                         '前提：營造廠主管沒有編號前綴設定的讀取權')
        visible = self._env_of(self.mgr_a)['project.project'].search([('id', 'in', self.all_projects.ids)], limit=1)
        self.assertTrue(visible, '前提：營造廠主管至少讀得到一個測試工程')
        self.assertEqual(visible.read(names)[0]['init_prefix_count'], 0)
        # 反證：有讀取權的監造方後台人員照常數得到（PD 建工程時配了一筆編號前綴）
        self.assertEqual(self.env['defect.improvement.prefix.config'].search_count(
            [('project_id', '=', self.p_draft.id)]), 1, '前提：PD 有一筆編號前綴設定')
        staff = self._env_of(self.sup)['project.project'].browse(self.p_draft.id)
        self.assertEqual(staff.read(['init_prefix_count'])[0]['init_prefix_count'], 1)

    # ── 4. 多營造廠共用的工程 ───────────────────────────────────────────────
    def test_shared_project_contractor_sees_only_own(self):
        values = self.env['supervision.test.record.value'].search([('item_name', '=', 'ROLE 試驗數據')])
        on_shared = values.filtered(lambda v: v.record_id.project_id == self.p_shared)
        self.assertEqual(set(on_shared.mapped('record_id.contractor_company_id').ids), {self.co_a.id, self.co_b.id},
                         '前提：共用工程 P 上 A、B 各有一筆檢試驗數據')
        own = on_shared.filtered(lambda v: v.record_id.contractor_company_id == self.co_a)
        for user in self.contractor_roles:
            seen = self._visible_ids(user, 'supervision.test.record.value', [('id', 'in', on_shared.ids)])
            self.assertEqual(seen, set(own.ids), f'{user.login}：共用工程只看得到自己營造廠的檢試驗數據')
        self.assertEqual(self._visible_ids(self.sb, 'supervision.test.record.value', [('id', 'in', on_shared.ids)]),
                         set(on_shared.ids), '監造老闆兩家的都看得到')
        if self.has_man_machine:
            # 人機項目主檔：2026-11-28 起照舊系統全開，共用工程營造方也看得到（主管限被加入的工程，P 有加入）
            shared = self.env['daily.log.man.machine'].search([('project_id', '=', self.p_shared.id)])
            self.assertTrue(shared)
            for user in self.contractor_roles | self.sb:
                self.assertEqual(self._visible_ids(user, 'daily.log.man.machine', [('id', 'in', shared.ids)]),
                                 set(shared.ids), user.login)

    def test_man_machine_master_open_like_old_system(self):
        """人機項目主檔 2026-11-28 起照舊系統全開：舊系統一個工程一家承包商，成員都看整個工程的累積數量。
        修前（A1）：合計含別家（撤權後殘留）或未歸屬日誌的出工量時，營造方整筆看不到——現在看得到，合計就是整個工程的。"""
        if not self.has_man_machine:
            self.skipTest('沒裝 construction_equipment')
        Detail = self.env['daily.log.man.machine.detail']
        ptype = self.env['personnel.type'].create({'name': 'ROLE 全開測試工', 'company_id': self.co_s.id})
        own_log = self.docs[('daily.log.sheet', self.co_a)].filtered(lambda log: log.project_id == self.p_a)[:1]
        self.assertTrue(own_log, '前提：PA 上有一張歸 A 的日誌')
        Detail.create({'daily_log_id': own_log.id, 'personnel_type_id': ptype.id, 'quantity': 2.0, 'hours': 8.0})
        master = self.env['daily.log.man.machine'].search(
            [('project_id', '=', self.p_a.id), ('personnel_type_id', '=', ptype.id)])
        self.assertEqual(len(master), 1)
        # 撤權後殘留：PA 上另一張日誌歸 B，它的明細加進同一筆主檔的合計
        other_log = self._make_doc('daily.log.sheet', self.p_a, self.co_a)
        Detail.create({'daily_log_id': other_log.id, 'personnel_type_id': ptype.id, 'quantity': 100.0, 'hours': 800.0})
        self.env.flush_all()
        self.env.cr.execute('UPDATE daily_log_sheet SET contractor_company_id = %s WHERE id = %s',
                            [self.co_b.id, other_log.id])
        master.invalidate_recordset()
        self.assertEqual((master.total_quantity, master.total_hours), (102.0, 808.0), '前提：合計含 B 的 100 與 800')
        self.env.invalidate_all()
        self.assertEqual(self._visible_ids(self.cb, 'daily.log.man.machine', [('id', '=', master.id)]), {master.id},
                         '營造老闆 A 看得到整個工程的合計')
        record = self._env_of(self.cb)['daily.log.man.machine'].browse(master.id)
        self.assertEqual((record.total_quantity, record.total_hours), (102.0, 808.0))
        # 範圍外照舊看不到：營造主管沒被加入 PA
        self.assertEqual(self._visible_ids(self.cm, 'daily.log.man.machine', [('id', '=', master.id)]), set())

    # ── 5. 外部標案 ────────────────────────────────────────────────────
    def test_external_tender_own_company_for_boss_and_manager(self):
        """外部標案：老闆主管都讀得到自己公司的（2026-11-28 前只給老闆）；標案地圖的外部標案圖層也是同一批。
        營造廠主管、前台營造帳號、控台讀取照舊讀不到、地圖也不顯示。"""
        ids = [tender.id for tender in self.tenders.values()]
        own_a, own_s = {self.tenders[self.co_a].id}, {self.tenders[self.co_s].id}
        expected = {self.cb: own_a, self.cm: own_a, self.sb: own_s, self.sm: own_s}
        for user, own in expected.items():
            self.assertEqual(self._visible_ids(user, 'construction.external.tender', [('id', 'in', ids)]), own,
                             user.login)
        # 營造方的允許公司裡有監造公司 S：照一般公司規則會連它的一起讀到，所以範圍明寫只看範圍公司
        self.assertIn(self.co_s, self.cb.company_ids)
        # 夾具的階段是預設的「招標中」，會畫在地圖上
        for user, own in expected.items():
            extras = self._env_of(user)['project.project'].get_dash_map_extras()
            self.assertEqual(extras['external']['status'], 'ok', user.login)
            self.assertFalse(extras['external']['can_edit'], user.login)
            self.assertEqual({item['id'] for item in extras['external']['items']} & set(ids), own, user.login)
        for user in (self.mgr_a, self.portal_a, self.console):
            try:
                seen = self._visible_ids(user, 'construction.external.tender', [('id', 'in', ids)])
            except AccessError:
                seen = set()        # 前台、控台讀取帳號連讀取權都沒有
            self.assertEqual(seen, set(), user.login)
            if user.share:
                continue    # 前台帳號進不了後台地圖頁
            extras = self._env_of(user)['project.project'].get_dash_map_extras()
            self.assertEqual(extras['external']['items'], [], user.login)

    def test_review_application_for_contractor_manager_and_portal(self):
        """材料送審：只用電腦的營造廠主管與前台營造帳號也看得到自己承攬工程的（2026-11-28 使用者定；照計畫書送審）。
        修前：營造廠主管沒有讀取權、前台營造帳號被範圍規則擋，儀表板會多一行「沒有權限查看：材料送審」。"""
        if not self.has_review:
            self.skipTest('沒裝 construction_review')
        Review = self.env['supervision.review.application']
        apps = {project: Review.create({'name': f'ROLE 材料送審 {project.code}', 'project_id': project.id})
                for project in (self.p_a, self.p_b)}
        ids = [app.id for app in apps.values()]
        for user in (self.mgr_a, self.portal_a):
            self.assertTrue(self._env_of(user)[Review._name].has_access('read'), user.login)
            self.assertEqual(self._visible_ids(user, Review._name, [('id', 'in', ids)]), {apps[self.p_a].id},
                             f'{user.login}：只看得到 A 承攬的工程 PA 的，看不到 B 的 PB')
            with self.assertRaises(AccessError, msg=user.login):
                self._env_of(user)[Review._name].browse(apps[self.p_a].id).write({'name': 'ROLE 改掉'})
        # 控台讀取帳號照舊讀不到
        try:
            seen = self._visible_ids(self.console, Review._name, [('id', 'in', ids)])
        except AccessError:
            seen = set()
        self.assertEqual(seen, set())

    # ── 5b. 按了會被擋的按鈕看不到（2026-11-28）────────────────────────────────
    def _object_buttons(self, user, model):
        from lxml import etree
        arch = self.env(user=user)[model].get_view(view_type='form')['arch']
        root = etree.fromstring(arch)
        return {(node.get('name')) for node in root.xpath("//*[(self::button or self::a) and @type='object' and @name]")
                if not list(node.iterancestors('field'))}

    def test_blocked_buttons_hidden_for_role_accounts(self):
        """使用者 2026-11-28：A1 的「看得到、按了才擋」改成看不到。角色帳號的表單上，留下來的按鈕閘門都放行；
        監造方後台人員看到的照舊；跳清單的按鈕還在。修前：角色帳號表單上有 action_unlock 這類按了被擋的按鈕。"""
        checked = 0
        for model, nav in (('daily.log.sheet', 'action_view_lines'), ('project.project', 'action_view_tasks'),
                           ('supervision.test.record', 'action_view_attachments')):
            if model not in self.env:
                continue
            staff = self._object_buttons(self.sup, model)
            self.assertIn(nav, staff, f'前提：{model} 表單有 {nav}')
            for user in self.roles:
                seen = self._object_buttons(user, model)
                self.assertIn(nav, seen, f'{user.login} × {model}：跳清單的按鈕要留著')
                blocked = {method for method in staff if gate_verdict(self.env(user=user), model, method)}
                self.assertEqual(seen, staff - blocked, f'{user.login} × {model}：剛好拿掉閘門會擋的那幾顆')
                if model == 'daily.log.sheet':
                    self.assertIn('action_unlock', blocked, '前提：申請解鎖對角色帳號會被擋')
                    self.assertNotIn('action_unlock', seen)
                checked += 1
        self.assertGreaterEqual(checked, 8)
        # 只用電腦的營造廠主管不在這次範圍：畫面照舊（按了由閘門擋）
        self.assertIn('action_unlock', self._object_buttons(self.mgr_a, 'daily.log.sheet'))

    # ── 5c. 線上文件：只看已建好的（2026-11-28）────────────────────────────────
    def test_linked_doc_readonly_for_role_accounts(self):
        """使用者 2026-11-28 定「開，只看已建好的」：角色帳號按「開啟線上文件」——文件已建好就開唯讀預覽頁，
        還沒建就提示，不建文件、不寫單據；範圍外的單據 AccessError；只用電腦的營造廠主管照舊被閘門擋。
        修前：閘門一律擋角色帳號（A1 的保守預設）。"""
        if not self.has_review or 'doc.linked.mixin' not in self.env \
                or 'linked_doc_id' not in self.env['supervision.review.application']._fields:
            self.skipTest('沒裝 construction_review 或 dobtor_doc_editor_chienyi')
        from odoo.exceptions import UserError
        Review = self.env['supervision.review.application']
        Doc = self.env['doc.document'].sudo()
        with_doc = Review.create({'name': 'ROLE 有線上文件', 'project_id': self.p_a.id})
        without_doc = Review.create({'name': 'ROLE 沒有線上文件', 'project_id': self.p_a.id})
        with_doc.action_open_linked_doc()           # 監造方（測試的超級使用者）先建好文件
        self.assertTrue(with_doc.linked_doc_id, '前提：文件建好了')
        docs_before = Doc.search_count([])
        method = 'action_open_linked_doc'
        for user in (self.cb, self.sb):             # 兩個老闆都看得到 PA
            self.assertEqual(gate_verdict(self.env(user=user), Review._name, method), [], f'{user.login}：閘門放行')
            record = self._env_of(user)[Review._name].browse(with_doc.id)
            action = record.action_open_linked_doc()
            self.assertEqual(action['type'], 'ir.actions.act_url', user.login)
            self.assertIn('/construction/linked-doc/supervision.review.application/%d' % with_doc.id, action['url'])
            title, body = record._role_linked_doc_html()
            self.assertEqual(title, with_doc.linked_doc_id.name)
            self.assertIsInstance(body, str)
            with self.assertRaises(UserError, msg=f'{user.login}：沒有文件只提示'):
                self._env_of(user)[Review._name].browse(without_doc.id).action_open_linked_doc()
        self.assertFalse(without_doc.linked_doc_id, '沒有文件的那筆不會被建出文件')
        self.assertEqual(Doc.search_count([]), docs_before, '角色帳號按了不會多出任何文件')
        # 範圍外：營造主管沒被加入 PA
        with self.assertRaises(AccessError):
            self._env_of(self.cm)[Review._name].browse(with_doc.id)._role_linked_doc_html()
        # 只用電腦的營造廠主管：照舊被閘門擋
        self.assertTrue(gate_verdict(self.env(user=self.mgr_a), Review._name, method))

    def test_linked_doc_foreign_attachment_not_shown(self):
        """審查 F1（2026-11-28）：大文件的內容附件指到別的單據的附件（角色帳號讀不到）——預覽頁不可以印出它。
        修前：預覽以 sudo 取文件內容，跳過 dobtor「別的附件照呼叫者權限讀」的檢查，印出範圍外的內容。"""
        if not self.has_review or 'doc.linked.mixin' not in self.env \
                or 'linked_doc_id' not in self.env['supervision.review.application']._fields:
            self.skipTest('沒裝 construction_review 或 dobtor_doc_editor_chienyi')
        from odoo.exceptions import UserError
        Review = self.env['supervision.review.application']
        inside = Review.create({'name': 'ROLE 範圍內', 'project_id': self.p_a.id})
        outside = Review.create({'name': 'ROLE 範圍外', 'project_id': self.p_b.id})
        secret = self.env['ir.attachment'].create({
            'name': 'secret.html', 'raw': b'<p>ROLE-TOPSECRET</p>', 'mimetype': 'text/html',
            'res_model': Review._name, 'res_id': outside.id})
        with self.assertRaises(AccessError, msg='前提：營造老闆 A 讀不到範圍外單據的附件'):
            self._env_of(self.cb)['ir.attachment'].browse(secret.id).check('read')
        doc = self.env['doc.document'].create({'name': 'ROLE 大文件', 'is_large_document': True,
                                               'content_attachment_id': secret.id})
        inside.linked_doc_id = doc
        self.env.invalidate_all()
        record = self._env_of(self.cb)[Review._name].browse(inside.id)
        with self.assertRaises(UserError):
            record._role_linked_doc_html()

    # ── 6. 選單 ────────────────────────────────────────────────────────
    def test_group_restricted_menus_visible_and_others_unchanged(self):
        self.env.registry.clear_cache()
        role_group = self.env.ref(f'{MODULE}.group_role_manager')
        for xmlid in GROUP_RESTRICTED_MENUS:
            menu = self.env.ref(xmlid)
            self.assertIn(role_group, menu.groups_id, f'{xmlid} 要加上角色群組')
            self.assertGreater(len(menu.groups_id), 1, f'{xmlid}：原有的群組要留著（只加不拿掉）')
            for user in self.roles:
                self.assertIn(menu.id, self.env(user=user)['ir.ui.menu']._visible_menu_ids(), f'{user.login} × {xmlid}')
            # 只用電腦的營造廠主管、沒有工程群組的內部帳號照舊看不到
            self.assertNotIn(menu.id, self.env(user=self.mgr_a)['ir.ui.menu']._visible_menu_ids(), xmlid)

    def test_write_only_wizards_stay_closed(self):
        """四支只會寫入的精靈：建立的規則條件是「一律拒絕」（核心在 INSERT 之後才查建立規則，
        所以這裡比規則條件，再拿「上傳檔案」真的建一次）；選單也看不到（test_role_accounts 的選單測試）。"""
        checked = 0
        for model in WRITE_ONLY_WIZARDS:
            if model not in self.env:
                continue
            self.assertTrue(self.env[model]._transient, model)
            for user in self.roles:
                self.assertEqual(self._env_of(user)['ir.rule']._compute_domain(model, 'create'), DENIED,
                                 f'{user.login} × {model}')
                checked += 1
        self.assertGreaterEqual(checked, 4, '至少「上傳檔案」那一支一定有裝')
        folder = self.env['supervision.folder'].create({'name': 'ROLE 資料夾', 'project_id': self.p_a.id})
        for user in self.cb | self.sm:
            self.assertIn(folder.id, self._visible_ids(user, 'supervision.folder', [('id', '=', folder.id)]),
                          f'{user.login}：前提：資料夾本身讀得到')
            with self.assertRaises(AccessError, msg=user.login):
                self._env_of(user)['supervision.folder.upload.wizard'].create({
                    'project_id': self.p_a.id, 'folder_id': folder.id})
