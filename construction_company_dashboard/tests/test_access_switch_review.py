# -*- coding: utf-8 -*-
"""權限開關表審查：可重現的失敗案例（斷言寫成「正確行為」，有問題時紅）。"""
import json
import logging

from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.construction_supervision_base.models import access_features as af
from odoo.addons.construction_supervision_base.models.access_gate import entry_denied

from .test_access_switch import (
    COMPANY_STAFF, DENY_TEXT, OPERATOR, SWITCH, OVERRIDE, SwitchTools, TestAccessSwitch, TestAccessSwitchHttp)
from .test_method_gate_http import PASSWORD
from .test_scope_rules import login_as_browser

_logger = logging.getLogger(__name__)
DEFECT = 'general.defect.improvement'


@tagged('post_install', '-at_install', 'access_review', 'access_switch')
class TestAccessReview(TestAccessSwitch):

    def test_r1_self_switch_company_keeps_column(self):
        """公司員工自己改主要公司（核心 SELF_WRITEABLE_FIELDS 含 company_id）不能換到別頁的欄（審查 #3）。

        方別看範圍公司（只有系統管理者改得到），所以改了主要公司仍在原來那一頁，被關的格子照樣關著。
        """
        self._switch(af.SIDE_CONTRACTOR, af.TIER_STAFF, 'b.defect', write=False)
        Defect = self.env[DEFECT]
        self.assertFalse(Defect.with_user(self.staff_a).has_access('write'), '前提：營造方那頁關掉改')
        self.staff_a.with_user(self.staff_a).write({'company_id': self.co_s.id})
        self.staff_a.invalidate_recordset()
        self.assertEqual(self.staff_a.company_id, self.co_s, '前提：主要公司真的換成監造公司了')
        self.assertEqual(self.staff_a._access_column(), (af.SIDE_CONTRACTOR, af.TIER_STAFF), '改主要公司不該換頁')
        self.assertFalse(Defect.with_user(self.staff_a).has_access('write'),
                         '員工自己把主要公司換成監造公司後，營造方那頁被關的「改」就失效了')
        # 反方向：監造公司的員工把主要公司換成營造廠，也不會跑到營造方那一頁
        self.staff_s.sudo().write({'company_ids': [(4, self.co_a.id)]})
        self.staff_s.with_user(self.staff_s).write({'company_id': self.co_a.id})
        self.staff_s.invalidate_recordset()
        self.assertEqual(self.staff_s._access_column(), (af.SIDE_SUPERVISION, af.TIER_STAFF))
        with self.assertRaises(AccessError, msg='範圍公司只有系統管理者改得到'):
            self.staff_a.with_user(self.staff_a).write({'dash_scope_company_id': False})

    def test_r2_cache_company_type_flip(self):
        """範圍公司的類型改了（營造廠 → 監造公司），帳號換頁，快取要跟著清。"""
        self._switch(af.SIDE_CONTRACTOR, af.TIER_STAFF, 'b.defect', write=False)
        Defect = self.env[DEFECT]
        self.assertFalse(Defect.with_user(self.staff_a).has_access('write'), '前提：營造方那頁關掉改')
        self.co_a.sudo().write({'company_type': 'supervision'})
        self.staff_a.invalidate_recordset()
        self.assertEqual(self.staff_a._access_column(), (af.SIDE_SUPERVISION, af.TIER_STAFF), '前提：欄已換到監造方')
        self.assertTrue(Defect.with_user(self.staff_a).has_access('write'), '公司類型改了，快取沒清，還用舊的欄')

    def test_r3_cache_group_change_user_side(self):
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.defect', write=False)
        self.assertTrue(self._denied(self.staff_s))
        self.staff_s.sudo().write({'groups_id': [(4, self.env.ref('construction_supervision_base.group_engineering_manager').id)]})
        self.assertIsNone(self.staff_s._access_column(), '前提：變成工程管理者')
        self.assertEqual(self._denied(self.staff_s), frozenset(), '升成工程管理者後快取沒清，還被表管')

    def test_r4_cache_group_change_group_side(self):
        self._switch(af.SIDE_SHARED, af.TIER_OPERATOR, 'b.defect', write=False)
        self.assertTrue(self._denied(self.operator))
        self.env.ref(OPERATOR).sudo().write({'users': [(3, self.operator.id)]})
        self.operator.invalidate_recordset()
        self.assertEqual(self.operator._access_column(), (af.SIDE_SUPERVISION, af.TIER_STAFF), '前提：欄換成公司員工')
        self.assertEqual(self._denied(self.operator), frozenset(), '從群組那邊移除成員後快取沒清（代操作員欄的關閉還在）')

    def test_r5_non_manager_cannot_touch_tables(self):
        for user in (self.staff_s, self.operator, self.sup):
            for model in (SWITCH, OVERRIDE):
                M = self.env[model].with_user(user)
                for call in (lambda: M.search([]), lambda: M.create({}), lambda: M.search([]).write({}),
                             lambda: M.browse(1).unlink()):
                    with self.assertRaises(AccessError, msg=f'{user.login} 碰得到 {model}'):
                        call()

    def test_r6_inherits_cross_feature(self):
        """_inherits：子模型與父模型不同功能 → 從子模型入口改父模型欄位會被當成「順帶寫到」而放行。"""
        found = []
        for name, feature in self.model_features.items():
            for parent in self.env[name]._inherits:
                pf = self.model_features.get(parent)
                if pf and pf != feature:
                    found.append((name, feature, parent, pf))
        self.assertFalse(found, f'跨功能的 _inherits：{found}')

    def test_r7_unmapped_models_logged(self):
        """建設類模組（construction_*／qy_*）定義、公司員工能寫、卻不屬於任何功能的非暫存模型（不受表管）。"""
        mapped = self.model_features
        missing = []
        for name, cls in self.env.registry.items():
            module = getattr(cls, '_original_module', None) or cls._module
            if cls._abstract or cls._transient or name in mapped or not (module.startswith('construction_') or module.startswith('qy_')):
                continue
            if self.env[name].with_user(self.staff_s).has_access('write') or self.env[name].with_user(self.staff_s).has_access('create'):
                missing.append(f'{name}({module})')
        self.assertFalse(missing, f'不受開關表管的建設類模型：{sorted(missing)}')

    def test_r8_entry_methods_read_off(self):
        """「查」關掉：只問畫面定義的 get_views 也被擋？（其他功能表單的 x2many 子畫面）"""
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.defect', read=False)
        env_staff = self.env(user=self.staff_s)
        for method in ('get_views', 'default_get', 'onchange', 'web_read'):
            _logger.warning('R8 read-off %s -> %s', method, entry_denied(env_staff, DEFECT, method))
        self.assertIsNone(entry_denied(env_staff, DEFECT, 'get_views'), 'get_views 被擋')


    def test_r14b_context_default_nested_create_entry(self):
        """context 的 default_<one2many> 帶指令去建「增」被關的功能的列：請求入口要擋（審查 #2）。

        審查員原本的版本用 patch 模擬入口記號、直接打 ORM；修法在入口（外部的 context 只從那裡進來），所以改量入口判定。
        """
        env_staff = self.env(user=self.staff_s)
        tried = 0
        for name, bfeat in sorted(self.model_features.items()):
            for field in self.env[name]._fields.values():
                if field.type != 'one2many':
                    continue
                afeat = self.model_features.get(field.comodel_name)
                if not afeat or afeat == bfeat or field.comodel_name in self.children:
                    continue
                kwargs = {'context': {f'default_{field.name}': [(0, 0, {'name': 'AS-ctx'})]}}
                self.assertIsNone(entry_denied(env_staff, name, 'create', [{}], kwargs))
                self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, afeat, create=False)
                self.assertEqual(entry_denied(env_staff, name, 'create', [{}], kwargs), (afeat, af.OP_CREATE),
                                 f'{name}.{field.name} → {field.comodel_name}：context 預設值繞過了「增」')
                self.assertIsNone(entry_denied(env_staff, name, 'web_search_read', [], kwargs),
                                  '只是讀清單，不該因為 context 帶了預設值被擋')
                self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, afeat, create=True)
                tried += 1
        self.assertGreaterEqual(tried, 10, f'掃到的跨功能 one2many 太少（{tried} 組）')

    def test_context_default_state_and_import(self):
        """「審」關掉：context 的 default_state、匯入精靈帶狀態欄、明細指令改狀態都要擋。"""
        env_staff = self.env(user=self.staff_s)
        default_state = self.env[DEFECT].default_get(['state']).get('state')
        other = next(value for value, _label in self.env[DEFECT]._fields['state'].selection if value != default_state)
        sneaky = {'context': {'default_state': other}}
        harmless = {'context': {'default_state': default_state}}
        self.assertIsNone(entry_denied(env_staff, DEFECT, 'create', [{}], sneaky))
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.defect', approve=False)
        self.assertEqual(entry_denied(env_staff, DEFECT, 'create', [{}], sneaky), ('b.defect', af.OP_APPROVE))
        self.assertIsNone(entry_denied(env_staff, DEFECT, 'create', [{}], harmless))
        self.assertIsNone(entry_denied(env_staff, DEFECT, 'web_search_read', [], sneaky))
        self.assertEqual(entry_denied(env_staff, DEFECT, 'load', [['name', 'state'], [['x', other]]]),
                         ('b.defect', af.OP_APPROVE))
        self.assertIsNone(entry_denied(env_staff, DEFECT, 'load', [['name'], [['x']]]))
        if 'base_import.import' in self.env.registry:
            wizard = self.env['base_import.import'].create({'res_model': DEFECT})
            self.assertEqual(entry_denied(env_staff, 'base_import.import', 'execute_import',
                                          [[wizard.id], ['name', 'state'], ['名稱', '狀態'], {}]),
                             ('b.defect', af.OP_APPROVE))
            self.assertIsNone(entry_denied(env_staff, 'base_import.import', 'execute_import',
                                           [[wizard.id], ['name'], ['名稱'], {}]))


@tagged('post_install', '-at_install', 'access_review', 'access_switch')
class TestAccessReviewHttp(TestAccessSwitchHttp):

    def _defect(self):
        Prefix = self.env['defect.improvement.prefix.config'].sudo()
        if not Prefix.search([('project_id', '=', self.p_a.id)]):
            Prefix.create({'project_id': self.p_a.id, 'supervision_prefix': 'ASS', 'contractor_prefix': 'ASC'})
        return self.env[DEFECT].sudo().create({
            'project_id': self.p_a.id, 'contractor_company_id': self.co_a.id, 'record_type': 'supervision',
            'check_type': 'construction', 'defect_category': 'workmanship', 'defect_description': 'AS 審查',
            'defect_location': 'B1', 'source_type': 'daily_check', 'state': 'notified'})

    def _raw(self, route, model, method, args, kwargs):
        payload = {'jsonrpc': '2.0', 'method': 'call', 'id': 1,
                   'params': {'model': model, 'method': method, 'args': args, 'kwargs': kwargs}}
        body = self.url_open(route, data=json.dumps(payload), headers={'Content-Type': 'application/json'}).json()
        if 'error' in body:
            data = body['error'].get('data', {})
            return 'error', data.get('name', ''), data.get('message', '')
        return 'ok', body.get('result')

    def _other_state(self, defect):
        return next(v for v, _l in self.env[DEFECT]._fields['state'].selection if v != defect.state)

    def test_r10_load_changes_state_when_approve_off(self):
        defect = self._defect()
        before = defect.state
        other = self._other_state(defect)
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.defect', approve=False)
        login_as_browser(self, self.sup.login, PASSWORD)
        outcome = self._raw('/web/dataset/call_kw', DEFECT, 'load', [['.id', 'state'], [[str(defect.id), other]]], {})
        defect.invalidate_recordset()
        self.assertEqual(defect.state, before, f'「審」關掉卻能用 load 改審核狀態：{outcome!r}'[:300])

    def test_r11_xmlrpc_vals_in_kwargs_state(self):
        defect = self._defect()
        other = self._other_state(defect)
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.defect', approve=False)
        try:
            self.xmlrpc_object.execute_kw(self.env.cr.dbname, self.sup.id, PASSWORD, DEFECT, 'write',
                                          [[defect.id]], {'vals': {'state': other}})
        except Exception as e:  # noqa: BLE001
            _logger.warning('R11 %r', e)
        defect.invalidate_recordset()
        self.assertEqual(defect.state, 'notified', 'vals 放 kwargs 繞過「審」')

    def test_r12_xmlrpc_execute_positional_state(self):
        defect = self._defect()
        other = self._other_state(defect)
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.defect', approve=False)
        try:
            self.xmlrpc_object.execute(self.env.cr.dbname, self.sup.id, PASSWORD, DEFECT, 'write', [defect.id],
                                       {'state': other})
        except Exception as e:  # noqa: BLE001
            _logger.warning('R12 %r', e)
        defect.invalidate_recordset()
        self.assertEqual(defect.state, 'notified', 'execute 位置參數繞過「審」')

    def test_r13_xmlrpc_bare_int_id_state(self):
        defect = self._defect()
        other = self._other_state(defect)
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.defect', approve=False)
        try:
            self.xmlrpc_object.execute_kw(self.env.cr.dbname, self.sup.id, PASSWORD, DEFECT, 'write',
                                          [defect.id, {'state': other}])
        except Exception as e:  # noqa: BLE001
            _logger.warning('R13 %r', e)
        defect.invalidate_recordset()
        self.assertEqual(defect.state, 'notified', '單一 int id 繞過「審」')

    def test_r16_context_default_http_payment_estimate(self):
        """真的走 HTTP：payment.estimate（b.estimate 之類）建立時用 context default_spreadsheet_ids 建出被關「增」的試算表。"""
        from odoo import fields
        Sheet = self.env['spreadsheet.spreadsheet']
        feature = self.env[SWITCH]._model_features()['spreadsheet.spreadsheet']
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, feature, create=False)
        login_as_browser(self, self.sup.login, PASSWORD)
        ctx = {'allowed_company_ids': self.sup.company_ids.ids}
        vals = {'project_id': self.p_a.id, 'estimate_date': str(fields.Date.today())}
        control = self._raw('/web/dataset/call_kw', 'payment.estimate', 'create',
                            [dict(vals, spreadsheet_ids=[[0, 0, {'name': 'AS-ctrl-sheet'}]])], {'context': ctx})
        attempt = self._raw('/web/dataset/call_kw', 'payment.estimate', 'create', [dict(vals, estimate_date='2020-01-02')],
                            {'context': dict(ctx, default_spreadsheet_ids=[[0, 0, {'name': 'AS-ctx-sheet'}]])})
        self.assertFalse(Sheet.sudo().search([('name', '=', 'AS-ctx-sheet')]),
                         f'「增」被關卻用 context default 建出試算表；對照組={control!r} 嘗試={attempt!r}'[:500])

    def test_r14_context_default_nested_create(self):
        """用 context 的 default_<one2many> 讓主檔 create 順帶建出被關掉「增」的別功能的列。"""
        Folder = self.env['supervision.folder']
        feature = self.env[SWITCH]._model_features()['supervision.folder']
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, feature, create=False)
        login_as_browser(self, self.sup.login, PASSWORD)
        ctx = {'allowed_company_ids': self.sup.company_ids.ids}
        control = self._raw('/web/dataset/call_kw', 'project.project', 'create',
                            [{'name': 'AS 控制組', 'folder_ids': [[0, 0, {'name': 'AS-ctrl-folder'}]]}], {'context': ctx})
        _logger.warning('R14 control=%r', control)
        attempt = self._raw('/web/dataset/call_kw', 'project.project', 'create', [{'name': 'AS ctx 專案'}],
                            {'context': dict(ctx, default_folder_ids=[[0, 0, {'name': 'AS-ctx-folder'}]])})
        _logger.warning('R14 attempt=%r', attempt)
        self.assertFalse(Folder.sudo().search([('name', '=', 'AS-ctx-folder')]),
                         f'「增」被關卻用 context default 建出資料夾；對照組={control!r} 嘗試={attempt!r}'[:400])
