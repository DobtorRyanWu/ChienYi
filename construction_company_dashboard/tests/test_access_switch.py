# -*- coding: utf-8 -*-
"""權限開關表（2026-12-10）：表本體、查表、後台把關——段 1（後台 × 代操作員、公司員工）。

每個開關都要有「關掉前能做、關掉後被拒、開回來又能做」；沒有任何一格被關時行為不變（另見 test_access_baseline）。
表與把關在 construction_supervision_base（access_features／access_switch／access_gate），請求入口接在本模組的 method_gate。
"""
import xmlrpc.client
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from odoo.addons.construction_supervision_base.models import access_features as af
from odoo.addons.construction_supervision_base.models import access_gate
from odoo.addons.construction_supervision_base.models.access_gate import entry_denied
from odoo.addons.construction_supervision_base.models.access_switch import PERM_FIELDS, column_side

from .test_method_gate_http import PASSWORD, TestMethodGateHttp
from .test_scope_rules import DashScopeCase

OPERATOR = 'construction_supervision_base.group_operator'
COMPANY_STAFF = 'construction_supervision_base.group_company_staff'
ENGINEERING_MANAGER = 'construction_supervision_base.group_engineering_manager'
SWITCH = 'construction.access.switch'
OVERRIDE = 'construction.access.override'
ORM_OPERATIONS = {af.OP_CREATE: 'create', af.OP_WRITE: 'write', af.OP_UNLINK: 'unlink'}
DENY_TEXT = '權限開關表'


class SwitchTools:
    """測試共用：改表上的格子、加個人例外。"""

    def _row(self, side, tier, feature):
        row = self.env[SWITCH].search(
            [('side', '=', column_side(side, tier)), ('tier', '=', tier), ('feature', '=', feature)])
        self.assertEqual(len(row), 1, f'表上應該剛好有一列：{side}／{tier}／{feature}')
        return row

    def _switch(self, side, tier, feature, **ops):
        """ops：動作 → True／False，例 _switch('supervision', 'staff', 'b.defect', write=False)。"""
        self._row(side, tier, feature).write({PERM_FIELDS[op]: value for op, value in ops.items()})

    def _override(self, user, feature, op, mode):
        return self.env[OVERRIDE].create({'user_id': user.id, 'feature': feature, 'operation': op, 'mode': mode})

    def _denied(self, user):
        return self.env[SWITCH]._denied_ops(user.id)


@tagged('post_install', '-at_install', 'access_switch')
class TestAccessSwitch(DashScopeCase, SwitchTools):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.operator = cls._user('as_operator', [OPERATOR], company=cls.co_s, companies=cls.co_s | cls.co_a)
        cls.staff_s = cls._user('as_staff_s', [COMPANY_STAFF], company=cls.co_s, companies=cls.co_s)
        cls.staff_a = cls._user('as_staff_a', [COMPANY_STAFF], company=cls.co_a, companies=cls.co_a | cls.co_s,
                                scope=cls.co_a)
        cls.engineer = cls._user('as_engineer', [ENGINEERING_MANAGER], company=cls.co_s, companies=cls.co_s)
        cls.Switch = cls.env[SWITCH]
        cls.model_features = cls.Switch._model_features()
        cls.children = cls.Switch._child_models()

    def _main_models(self, feature_key):
        """這個功能的主檔模型（不含明細列）。"""
        return sorted(name for name, key in self.model_features.items()
                      if key == feature_key and name not in self.children)

    # ── 表本體 ────────────────────────────────────────────────
    def test_seed_matches_feature_list(self):
        """起始值＝access_features.seed_ops；重跑不重建、不蓋掉手動改過的。"""
        rows = {(row.side, row.tier, row.feature): row for row in self.Switch.search([])}
        for feature in af.FEATURES:
            for tier in af.TIERS:
                for side in af.SIDES:
                    seed = af.seed_ops(side, tier, feature)
                    key = (column_side(side, tier), tier, feature.key)
                    if seed is None:
                        self.assertNotIn(key, rows, f'沒有入口的等級不該有列：{key}')
                        continue
                    self.assertIn(key, rows, f'少了起始列：{key}')
                    for op in feature.ops:
                        self.assertEqual(rows[key][PERM_FIELDS[op]], op in seed, f'{key} 的「{af.OP_LABELS[op]}」起始值不對')
        self.assertGreaterEqual(len(rows), len(af.FEATURES), '起始列數不合理（每個功能至少一列）')
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.defect', write=False)
        self.assertFalse(self.Switch._seed_missing(), '重跑起始值不該再建列')
        self.assertFalse(self._row(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.defect').perm_write, '手動關掉的格子被起始值蓋回去')

    def test_open_to_all_seed(self):
        """2026-12-10 使用者：待辦與行事曆、試算表、文件編輯器、心智圖、請款——大家都要能增刪改查。"""
        for key in sorted(af.OPEN_TO_ALL):
            for side in af.SIDES:
                for tier in (af.TIER_BOSS, af.TIER_MANAGER):
                    row = self._row(side, tier, key)
                    self.assertTrue(row.perm_read and row.perm_create and row.perm_write and row.perm_unlink,
                                    f'{key}／{side}／{tier} 應該查增改刪全開')

    def test_access_column(self):
        cases = [
            (self.operator, (af.SIDE_SHARED, af.TIER_OPERATOR)),
            (self.staff_s, (af.SIDE_SUPERVISION, af.TIER_STAFF)),
            (self.staff_a, (af.SIDE_CONTRACTOR, af.TIER_STAFF)),
            (self.sup, (af.SIDE_SUPERVISION, af.TIER_STAFF)),          # 只帶工程後台使用者的內部帳號也算公司員工那一欄
            (self.mgr_a, (af.SIDE_CONTRACTOR, af.TIER_MANAGER)),       # 舊的營造廠主管
            (self.engineer, None), (self.console, None), (self.env.ref('base.user_admin'), None),
        ]
        for user, expected in cases:
            self.assertEqual(user._access_column(), expected, f'{user.login} 在表上的位置不對')
        column = self.portal_a._access_column()
        self.assertEqual(column and column[0], af.SIDE_CONTRACTOR, '前台營造帳號應該在營造方那一頁')
        self.assertIn(column[1], af.LEVEL_TIERS + af.PHONE_ONLY_TIERS)

    def test_seed_denies_nothing_for_full_tiers(self):
        for user in (self.operator, self.staff_s, self.staff_a, self.sup, self.engineer, self.console):
            self.assertEqual(self._denied(user), frozenset(), f'{user.login} 起始值下不該有任何被關的動作')

    # ── 每個開關：關掉前能做、關掉後被拒、開回來又能做 ────────────────
    def test_every_backend_write_switch(self):
        """後台每個功能的增、改、刪：公司員工那一格關掉 → 主檔模型的 has_access 變否、check_access 丟開關表的錯誤；
        代操作員（另一欄）與營造方那一頁的公司員工不受影響；開回來恢復。"""
        tested, skipped = 0, []
        for feature in af.FEATURES:
            if feature.surface != af.SURFACE_BACKEND:
                continue
            for op, operation in ORM_OPERATIONS.items():
                if op not in feature.ops:
                    continue
                models = [name for name in self._main_models(feature.key)
                          if self.env[name].with_user(self.staff_s).has_access(operation)]
                if not models:
                    skipped.append(f'{feature.key}.{op}')    # 公司員工本來就沒有這個權限（或模組沒裝）
                    continue
                others = {(name, user): self.env[name].with_user(user).has_access(operation)
                          for name in models for user in (self.operator, self.staff_a)}
                self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, feature.key, **{op: False})
                for name in models:
                    where = f'{feature.key}（{name}）的「{af.OP_LABELS[op]}」'
                    self.assertFalse(self.env[name].with_user(self.staff_s).has_access(operation), f'{where}關掉後還能做')
                    with self.assertRaises(AccessError, msg=f'{where}關掉後 check_access 沒丟錯') as caught:
                        self.env[name].with_user(self.staff_s).check_access(operation)
                    self.assertIn(DENY_TEXT, str(caught.exception))
                    for user in (self.operator, self.staff_a):
                        self.assertEqual(self.env[name].with_user(user).has_access(operation), others[name, user],
                                         f'{where}：{user.login}（別欄／別頁）不該受影響')
                self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, feature.key, **{op: True})
                for name in models:
                    self.assertTrue(self.env[name].with_user(self.staff_s).has_access(operation),
                                    f'{feature.key}（{name}）的「{af.OP_LABELS[op]}」開回來後還是不能做')
                tested += 1
        self.assertGreaterEqual(tested, 60, f'實際測到的開關太少（{tested} 個；跳過 {skipped}）')

    def test_operator_column_is_shared_between_pages(self):
        self._switch(af.SIDE_SUPERVISION, af.TIER_OPERATOR, 'b.defect', unlink=False)
        self.assertFalse(self.env['general.defect.improvement'].with_user(self.operator).has_access('unlink'))
        self.assertTrue(self.env['general.defect.improvement'].with_user(self.staff_s).has_access('unlink'))

    def test_real_records_create_write_unlink(self):
        """真的建、改、刪一筆（自主檢查樣板）：各關一格、各被拒一次。"""
        Type = self.env['self.inspection.type'].with_user(self.staff_s)
        record = Type.create({'name': 'AS 樣板'})
        record.write({'name': 'AS 樣板 2'})
        key = 'b.inspection_type'
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, key, create=False)
        with self.assertRaises(AccessError):
            Type.create({'name': 'AS 樣板 3'})
        record.write({'name': 'AS 樣板 4'})             # 只關了「增」：改還可以
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, key, create=True, write=False)
        with self.assertRaises(AccessError):
            record.write({'name': 'AS 樣板 5'})
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, key, write=True, unlink=False)
        with self.assertRaises(AccessError):
            record.unlink()
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, key, unlink=True)
        record.unlink()
        self.assertFalse(record.exists())

    def test_child_rows_follow_write(self):
        """明細列跟著主檔的「改」：關「增」「刪」不影響加列、拿掉列；關「改」才擋。"""
        self.assertIn('daily.log.line', self.children)
        self.assertNotIn('daily.log.sheet', self.children)
        Line = self.env['daily.log.line'].with_user(self.staff_s)
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.daily_log', create=False, unlink=False)
        self.assertTrue(Line.has_access('create') and Line.has_access('unlink'), '關掉增、刪後不能替日誌加列／拿掉列')
        self.assertFalse(self.env['daily.log.sheet'].with_user(self.staff_s).has_access('create'))
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.daily_log', write=False)
        self.assertFalse(Line.has_access('create') or Line.has_access('write') or Line.has_access('unlink'))

    def test_read_off_hides_menus_and_blocks_entry(self):
        """每個功能的「查」：關掉 → 那個功能的選單消失、直接打模型被拒、增改刪審一併關掉；只回名稱的方法仍放行。"""
        Menu = self.env['ir.ui.menu']
        feature_of = Menu._access_menu_tree()[0]
        env_staff = self.env(user=self.staff_s)
        tested = 0
        for feature in af.FEATURES:
            if feature.surface != af.SURFACE_BACKEND or feature.read_locked:
                continue
            models = self._main_models(feature.key)
            before = set(Menu.with_user(self.staff_s)._visible_menu_ids())
            operator_before = set(Menu.with_user(self.operator)._visible_menu_ids())
            mine = {menu_id for menu_id in before if feature_of.get(menu_id) == feature.key}
            if not models and not mine:
                continue
            self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, feature.key, read=False)
            after = set(Menu.with_user(self.staff_s)._visible_menu_ids())
            self.assertFalse(mine & after, f'{feature.key} 的「查」關掉後選單還在')
            self.assertLessEqual(after, before)
            for name in models:
                self.assertEqual(entry_denied(env_staff, name, 'web_search_read'), (feature.key, af.OP_READ),
                                 f'{feature.key}（{name}）的「查」關掉後還能直接讀清單')
                self.assertIsNone(entry_denied(env_staff, name, 'name_search'))
                for operation in ORM_OPERATIONS.values():
                    self.assertFalse(self.env[name].with_user(self.staff_s).has_access(operation),
                                     f'{feature.key}（{name}）看不到卻還能 {operation}')
            self.assertEqual(set(Menu.with_user(self.operator)._visible_menu_ids()), operator_before,
                             f'{feature.key}：代操作員那一欄的選單不該受影響')
            self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, feature.key, read=True)
            self.assertEqual(set(Menu.with_user(self.staff_s)._visible_menu_ids()), before,
                             f'{feature.key} 的「查」開回來後選單沒有回到原樣')
            tested += 1
        self.assertGreaterEqual(tested, 25, f'實際測到的「查」開關太少（{tested} 個）')

    def test_read_locked_feature_cannot_be_hidden(self):
        """工程主檔的「查」固定開：表上就算關了也不生效。"""
        row = self._row(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.project')
        row.write({'perm_read': False})
        self.assertNotIn(('b.project', af.OP_READ), self._denied(self.staff_s))
        self.assertIsNone(entry_denied(self.env(user=self.staff_s), 'project.project', 'web_search_read'))

    def test_approve_methods_exist_and_are_gated(self):
        """每個功能列的審核方法：模型上真的有這個方法；「審」關掉 → 從請求入口呼叫被拒；開著 → 不擋。"""
        env_staff = self.env(user=self.staff_s)
        missing, tested = [], 0
        for feature in af.FEATURES:
            if feature.surface != af.SURFACE_BACKEND:
                continue
            for name, methods in feature.approve.items():
                if name not in self.env.registry:
                    continue
                missing += [f'{name}.{method}' for method in methods if not callable(getattr(self.env[name], method, None))]
                for method in methods:
                    self.assertIsNone(entry_denied(env_staff, name, method))
                self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, feature.key, approve=False)
                for method in methods:
                    self.assertEqual(entry_denied(env_staff, name, method), (feature.key, af.OP_APPROVE),
                                     f'{name}.{method}：「審」關掉後還能呼叫')
                    self.assertIsNone(entry_denied(self.env(user=self.operator), name, method))
                self.assertIsNone(entry_denied(env_staff, name, 'web_search_read'), '關「審」不該擋到查')
                self.assertTrue(self.env[name].with_user(self.staff_s).has_access('write'), '關「審」不該擋到改')
                self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, feature.key, approve=True)
                tested += 1
        self.assertFalse(missing, f'功能清單列的審核方法在模型上找不到：{missing}')
        self.assertGreaterEqual(tested, 10, f'實際測到的「審」太少（{tested} 個模型）')

    def test_direct_state_write_counts_as_approve(self):
        """「審」關掉 → 從入口直接改審核狀態被擋；值沒變（表單存檔把沒動的欄位一起送來）不擋。"""
        defect_model = 'general.defect.improvement'
        defect = self.env[defect_model].search([('project_id', '=', self.p_shared.id)], limit=1)
        self.assertTrue(defect, '夾具應該有一張一般式缺失單')
        env_staff = self.env(user=self.staff_s)
        other = next(value for value, _label in self.env[defect_model]._fields['state'].selection if value != defect.state)
        change = [[defect.id], {'state': other}]
        self.assertIsNone(entry_denied(env_staff, defect_model, 'write', change))
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.defect', approve=False)
        self.assertEqual(entry_denied(env_staff, defect_model, 'write', change), ('b.defect', af.OP_APPROVE))
        self.assertEqual(entry_denied(env_staff, defect_model, 'web_save', change), ('b.defect', af.OP_APPROVE))
        self.assertIsNone(entry_denied(env_staff, defect_model, 'write', [[defect.id], {'state': defect.state}]))
        default_state = self.env[defect_model].default_get(['state']).get('state')
        self.assertIsNone(entry_denied(env_staff, defect_model, 'create', [{'state': default_state}]))
        approved = next(value for value, _label in self.env[defect_model]._fields['state'].selection
                        if value != default_state)
        self.assertEqual(entry_denied(env_staff, defect_model, 'create', [[{'state': approved}]]),
                         ('b.defect', af.OP_APPROVE), '新增時直接帶非預設的審核狀態應該被擋')

    # ── 從別的功能順帶寫到的不擋；巢狀指令照擋 ────────────────────
    def test_side_effect_from_other_feature_is_allowed(self):
        Defect = self.env['general.defect.improvement'].with_user(self.staff_s)
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.defect', create=False)
        cases = [(None, False, '沒有入口記號（排程、沒登記的路由）'), ('', False, '入口不屬於任何功能（匯入精靈等）'),
                 ('b.defect', False, '從缺失改善自己的入口'), ('b.inspection', True, '從自主檢查的入口順帶開缺失單')]
        for entered, allowed, label in cases:
            with patch.object(access_gate, 'entry_feature', return_value=entered):
                self.assertEqual(Defect.has_access('create'), allowed, label)

    def test_nested_commands_follow_target_feature(self):
        """從 A 功能的表單用 x2many 指令增改刪 B 功能的列：照 B 的開關。"""
        found = None
        for name, feature in sorted(self.model_features.items()):
            for field in self.env[name]._fields.values():
                target = self.model_features.get(field.comodel_name) if field.type == 'one2many' else None
                if target and target != feature and field.comodel_name not in self.children \
                        and af.OP_CREATE in af.FEATURE_BY_KEY[target].ops:
                    found = (name, field.name, field.comodel_name, target)
                    break
            if found:
                break
        self.assertTrue(found, '找不到跨功能的 one2many（測試前提不成立）')
        model, field_name, _comodel, target = found
        env_staff = self.env(user=self.staff_s)
        args = [[1], {field_name: [(0, 0, {'name': 'x'})]}]
        self.assertIsNone(entry_denied(env_staff, model, 'write', args))
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, target, create=False)
        self.assertEqual(entry_denied(env_staff, model, 'write', args), (target, af.OP_CREATE))
        self.assertEqual(entry_denied(env_staff, model, 'web_save', args), (target, af.OP_CREATE))
        self.assertIsNone(entry_denied(env_staff, model, 'write', [[1], {field_name: [(4, 5)]}]))
        self.assertIsNone(entry_denied(env_staff, model, 'write', [[1], {field_name: [(2, 5)]}]))
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, target, unlink=False)
        self.assertEqual(entry_denied(env_staff, model, 'write', [[1], {field_name: [(2, 5)]}]), (target, af.OP_UNLINK))

    # ── 個人例外 ──────────────────────────────────────────────
    def test_personal_override(self):
        Defect = self.env['general.defect.improvement']
        deny = self._override(self.staff_s, 'b.defect', af.OP_UNLINK, 'deny')
        self.assertFalse(Defect.with_user(self.staff_s).has_access('unlink'), '個人另外關閉沒有生效')
        self.assertTrue(Defect.with_user(self.sup).has_access('unlink'), '個人例外不該影響同等級的別人')
        deny.unlink()
        self.assertTrue(Defect.with_user(self.staff_s).has_access('unlink'), '例外刪掉後沒有恢復')
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.defect', write=False)
        self.assertFalse(Defect.with_user(self.staff_s).has_access('write'))
        self._override(self.staff_s, 'b.defect', af.OP_WRITE, 'allow')
        self.assertTrue(Defect.with_user(self.staff_s).has_access('write'), '個人另外開啟沒有生效')
        self.assertFalse(Defect.with_user(self.sup).has_access('write'), '個人另外開啟不該影響同等級的別人')

    # ── 不受表管的帳號；還沒接上的等級 ──────────────────────────
    def test_ungoverned_and_unwired_accounts(self):
        rows = self.Switch.search([])
        rows.write({field: False for field in PERM_FIELDS.values()})
        for user in (self.engineer, self.console, self.env.ref('base.user_admin')):
            self.assertEqual(self._denied(user), frozenset(), f'{user.login} 不受表管')
        self.assertTrue(self.env['general.defect.improvement'].with_user(self.engineer).has_access('unlink'))
        # 舊的營造廠主管：段 3 起後台照表（營造方的主管那一欄）、手機不受表管（照舊規則）→ 只會有後台的列被關
        mgr_denied = self._denied(self.mgr_a)
        self.assertTrue(mgr_denied, '段 3 起舊的營造廠主管後台照表')
        self.assertTrue(all(key.startswith('b.') for key, _op in mgr_denied), '舊的營造廠主管手機不受表管')
        # 前台帳號（營造方主管）：段 2 起手機那幾列生效；沒有後台，不會有後台的列
        portal_denied = self._denied(self.portal_a)
        self.assertTrue(portal_denied, '全部關掉後前台帳號的手機功能應該被關')
        self.assertTrue(all(key.startswith('p.') for key, _op in portal_denied), '前台帳號只會有手機的列')
        staff_denied = self._denied(self.staff_s)
        self.assertTrue(any(key.startswith('b.') for key, _op in staff_denied), '全部關掉後公司員工的後台應該有被關的動作')
        self.assertTrue(any(key.startswith('p.') for key, _op in staff_denied), '段 2 起公司員工的手機功能也照表')

    # ── 匯出、報表 ────────────────────────────────────────────
    def test_export_and_report_need_read(self):
        # 匯出另外要「匯出」群組（核心 export_data 自己查）；先給，才量得到開關表這一層
        self.staff_s.sudo().write({'groups_id': [(4, self.env.ref('base.group_allow_export').id)]})
        Defect = self.env['general.defect.improvement'].with_user(self.staff_s)
        defect = Defect.search([('project_id', '=', self.p_shared.id)], limit=1)
        self.assertTrue(defect.export_data(['id'])['datas'])
        reports = self.env['ir.actions.report'].search([]).filtered(lambda r: r.model in self.model_features)
        self.assertTrue(reports, '測試庫應該至少有一張掛在開關表管得到的模型上的報表')
        report = reports[0]
        Report = self.env['ir.actions.report'].with_user(self.staff_s)
        feature = self.model_features[report.model]
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.defect', read=False)
        if feature != 'b.defect':
            self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, feature, read=False)
        with self.assertRaises(AccessError) as caught:
            defect.export_data(['id'])
        self.assertIn(DENY_TEXT, str(caught.exception))
        with self.assertRaises(AccessError) as caught:
            Report._get_rendering_context(report.sudo(), [], {})
        self.assertIn(DENY_TEXT, str(caught.exception))

    # ── 畫面用的方法（只有工程管理者）────────────────────────────
    def _cells(self, feature_key):
        matrix = self.Switch.with_user(self.engineer).get_matrix()
        return next(feature for feature in matrix['features'] if feature['key'] == feature_key)['cells']

    def test_matrix_screen_methods(self):
        Switch = self.Switch.with_user(self.engineer)
        matrix = Switch.get_matrix()
        self.assertEqual([tier['key'] for tier in matrix['tiers']], list(af.TIERS))
        self.assertEqual([side['key'] for side in matrix['sides']], list(af.SIDES))
        keys = {feature['key'] for feature in matrix['features']}
        self.assertTrue({'b.defect', 'p.defect', 'b.project'} <= keys, '畫面上少了該有的功能列')
        self.assertEqual(self._cells('b.defect')['supervision:staff']['write'], 'on')
        self.assertIsNone(self._cells('b.defect')['supervision:field'], '現場人員沒有後台入口')
        self.assertEqual(self._cells('b.project')['supervision:staff']['read'], 'pin')
        Defect = self.env['general.defect.improvement']

        Switch.set_cell('supervision', 'staff', 'b.defect', 'write', False)
        self.assertEqual(self._cells('b.defect')['supervision:staff']['write'], 'off')
        self.assertEqual(self._cells('b.defect')['contractor:staff']['write'], 'on', '兩頁要各自獨立')
        self.assertFalse(Defect.with_user(self.staff_s).has_access('write'), '畫面上關掉後沒有立刻生效')
        Switch.set_cell('supervision', 'staff', 'b.defect', 'write', True)
        self.assertTrue(Defect.with_user(self.staff_s).has_access('write'))
        with self.assertRaises(UserError):
            Switch.set_cell('supervision', 'staff', 'b.project', 'read', False)      # 固定開
        with self.assertRaises(UserError):
            Switch.set_cell('supervision', 'field', 'b.defect', 'read', True)        # 沒有入口
        with self.assertRaises(UserError):
            Switch.set_cell('supervision', 'staff', 'b.dashboard', 'write', True)    # 這個功能沒有「改」

        self.assertGreater(Switch.set_column('supervision', 'staff', False), 30)
        denied = self._denied(self.staff_s)
        self.assertIn(('b.defect', af.OP_READ), denied)
        self.assertNotIn(('b.project', af.OP_READ), denied, '整欄全關不該動到固定開的')
        self.assertEqual(self._denied(self.staff_a), frozenset(), '整欄全關只關那一頁的那一欄')
        self.assertEqual(self._denied(self.operator), frozenset())
        Switch.set_column('supervision', 'staff', True)
        self.assertEqual(self._denied(self.staff_s), frozenset(), '整欄全開後應該沒有被關的動作')

        Switch.set_cell('contractor', 'operator', 'b.defect', 'unlink', False)
        self.assertEqual(self._cells('b.defect')['supervision:operator']['unlink'], 'off', '代操作員那一欄兩頁共用')

        for user in (self.staff_s, self.operator, self.mgr_a):
            who = self.Switch.with_user(user)
            for call in (who.get_matrix, who.get_user_choices,
                         lambda who=who: who.set_cell('supervision', 'staff', 'b.defect', 'write', True),
                         lambda who=who: who.set_column('supervision', 'staff', True),
                         lambda who=who: who.get_user_matrix(self.staff_s.id),
                         lambda who=who: who.set_user_override(self.staff_s.id, 'b.defect', 'write', 'allow')):
                with self.assertRaises(AccessError, msg=f'{user.login} 不是工程管理者，不該碰得到開關表'):
                    call()

    def test_personal_screen_methods(self):
        Switch = self.Switch.with_user(self.engineer)
        choices = {choice['id'] for choice in Switch.get_user_choices()}
        self.assertTrue({self.staff_s.id, self.operator.id, self.mgr_a.id} <= choices)
        self.assertFalse({self.engineer.id, self.console.id} & choices, '不受表管的帳號不該出現在個人例外的名單')
        Defect = self.env['general.defect.improvement']

        def cell(op):
            data = Switch.get_user_matrix(self.staff_s.id)
            return next(feature for feature in data['features'] if feature['key'] == 'b.defect')['cell'][op]

        self.assertEqual(cell('unlink'), {'tier': 'on', 'override': False, 'effective': 'on'})
        Switch.set_user_override(self.staff_s.id, 'b.defect', 'unlink', 'deny')
        self.assertEqual(cell('unlink'), {'tier': 'on', 'override': 'deny', 'effective': 'off'})
        self.assertFalse(Defect.with_user(self.staff_s).has_access('unlink'))
        Switch.set_user_override(self.staff_s.id, 'b.defect', 'unlink', False)
        self.assertEqual(cell('unlink'), {'tier': 'on', 'override': False, 'effective': 'on'})
        self.assertTrue(Defect.with_user(self.staff_s).has_access('unlink'))
        Switch.set_cell('supervision', 'staff', 'b.defect', 'write', False)
        Switch.set_user_override(self.staff_s.id, 'b.defect', 'write', 'allow')
        self.assertEqual(cell('write'), {'tier': 'off', 'override': 'allow', 'effective': 'on'})
        self.assertTrue(Defect.with_user(self.staff_s).has_access('write'))
        with self.assertRaises(UserError):
            Switch.get_user_matrix(self.engineer.id)                                    # 不在表上
        with self.assertRaises(UserError):
            Switch.set_user_override(self.engineer.id, 'b.defect', 'unlink', 'deny')
        with self.assertRaises(UserError):
            Switch.set_user_override(self.staff_s.id, 'b.project', 'read', 'deny')      # 固定開不能設例外
        with self.assertRaises(UserError):
            Switch.set_user_override(self.staff_s.id, 'b.defect', 'unlink', 'maybe')


@tagged('post_install', '-at_install', 'access_switch')
class TestAccessSwitchHttp(TestMethodGateHttp, SwitchTools):
    """真的走請求入口：web call_kw／call_button、XML-RPC。cls.sup 是公司員工那一欄（監造方）。"""

    def _assert_switch_denied(self, outcome, what):
        self.assertEqual(outcome[0], 'error', f'{what}：應被開關表拒絕，卻回 {outcome!r}'[:300])
        self.assertIn(DENY_TEXT, outcome[2], f'{what}：不是開關表的拒絕訊息 {outcome!r}'[:300])

    def test_web_entry_read_write_approve(self):
        Type = self.env['self.inspection.type']
        record = Type.create({'name': 'AS 連線樣板'})
        route = '/web/dataset/call_kw'
        listing = self._web(self.sup, route, Type._name, 'web_search_read', [],
                            {'domain': [('id', '=', record.id)], 'specification': {'name': {}}})
        self.assertEqual(listing[0], 'ok', listing)
        saved = self._web(self.sup, route, Type._name, 'write', [[record.id], {'name': 'AS 連線樣板 2'}], login=False)
        self.assertEqual(saved[0], 'ok', saved)

        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.inspection_type', write=False)
        self._assert_switch_denied(
            self._web(self.sup, route, Type._name, 'write', [[record.id], {'name': 'AS 連線樣板 3'}], login=False), '改')
        self.assertEqual(record.name, 'AS 連線樣板 2')
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.inspection_type', write=True, read=False)
        self._assert_switch_denied(
            self._web(self.sup, route, Type._name, 'web_search_read', [],
                      {'domain': [], 'specification': {'name': {}}}, login=False), '查')
        names = self._web(self.sup, route, Type._name, 'name_search', [], {'name': 'AS 連線'}, login=False)
        self.assertEqual(names[0], 'ok', f'「查」關掉後下拉選單要用的 name_search 應該還能用：{names!r}'[:300])
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.inspection_type', read=True)

        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.defect', approve=False)
        self._assert_switch_denied(
            self._web(self.sup, '/web/dataset/call_button', 'general.defect.improvement', 'action_close', [[0]],
                      login=False), '審（按鈕）')

    def test_xmlrpc_entry(self):
        Type = self.env['self.inspection.type']
        record = Type.create({'name': 'AS RPC 樣板'})
        self.assertTrue(self._xmlrpc(self.sup, PASSWORD, Type._name, 'write', [[record.id], {'name': 'AS RPC 2'}]))
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.inspection_type', write=False)
        with self.assertRaises(xmlrpc.client.Fault) as caught:
            self._xmlrpc(self.sup, PASSWORD, Type._name, 'write', [[record.id], {'name': 'AS RPC 3'}])
        self.assertIn(DENY_TEXT, caught.exception.faultString)
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.inspection_type', write=True, read=False)
        with self.assertRaises(xmlrpc.client.Fault) as caught:
            self._xmlrpc(self.sup, PASSWORD, Type._name, 'search_read', [[]], {'fields': ['name'], 'limit': 1})
        self.assertIn(DENY_TEXT, caught.exception.faultString)
        with self.assertRaises(xmlrpc.client.Fault):
            self._xmlrpc(self.sup, 'wrong-password', Type._name, 'search_read', [[]], {'fields': ['name'], 'limit': 1})
