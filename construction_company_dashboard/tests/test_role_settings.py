# -*- coding: utf-8 -*-
"""A3（2026-11-27）：角色帳號後台的設定類清單（全部唯讀）。

逐筆「誰看得到哪一筆」在 test_role_accounts 的矩陣裡（夾具 _a3_fixtures）；這裡鎖三件矩陣沒涵蓋的事：
1. 「系統設定」「檢試驗管理 > 設定」底下，角色帳號看得到的入口剛好就是允許的那幾個清單——
   同一層會寫入的入口（開參觀帳號、從價格庫匯入工項）照舊看不到。
2. 目前公司就是自己營造廠的營造方帳號（一庫一客戶的站）：老闆主管都看得到自己公司的公司層級樣板
   （2026-11-28 前主管不給），看不到別家的。
3. 新開的設定模型只能讀：改、建、刪都被拒，資料沒有被動到。
"""
from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.construction_company_dashboard.models.ir_ui_menu import ROLE_MENU_XMLIDS

from .test_role_accounts import (
    DEFAULT_MARK, MANAGER_GROUP, MODULE, ROLE_BOSS, ROLE_MANAGER, TEMPLATE_FIXTURE_TYPE, RoleMatrixCase)

SYSTEM_CONFIG_ROOT = 'construction_supervision_base.menu_system_config_root'
TEST_CONFIG_ROOT = 'construction_test.menu_test_config'
# 這兩個上層底下，角色帳號看得到的入口（測試獨立寫一份；價格庫、樣板、參觀帳號是選裝，沒裝的略過）
EXPECT_SYSTEM_CONFIG_ENTRIES = (
    'construction_template.menu_document_template_all',
    'construction_template.menu_document_template_daily_log',
    'construction_template.menu_document_template_inspection',
    'construction_template.menu_document_template_defect',
    'construction_template.menu_document_template_estimate',
    'construction_template.menu_document_template_progress',
    'construction_quality.menu_self_inspection_type_library',
    'construction_price_library.menu_price_library_category',
    'construction_price_library.menu_price_library_item',
    'construction_price_library.menu_price_library_item_history',
    'construction_office.menu_visit_grant',
)
EXPECT_TEST_CONFIG_ENTRIES = ('construction_test.menu_test_formula_template',)
# 會寫入的入口：照舊看不到（沒裝的略過）
WRITE_ENTRIES = (
    'construction_office.menu_visit_account_wizard',            # 開參觀帳號
    'construction_price_library.menu_price_library_import',     # 從價格庫匯入工項
)
# A3 新開讀取權的模型（測試獨立寫一份；選裝的沒裝就略過）
A3_READ_ONLY_MODELS = (
    'defect.improvement.prefix.config', 'supervision.test.formula.variable', 'supervision.test.formula.template',
    'supervision.test.formula.template.variable', 'document.template', 'price.library.category',
    'price.library.item', 'price.library.item.history', 'price.library.item.source', 'construction.visit.grant',
)
MIN_SYSTEM_CONFIG_ENTRIES = 1       # 「自主檢查項目樣板庫」所在的模組一定有裝
MIN_READ_ONLY_CHECKS = 8            # 4 個帳號 × 至少 2 個模型（編號前綴、公式範本一定有裝）


@tagged('post_install', '-at_install', MODULE)
class TestRoleSettingsA3(RoleMatrixCase):

    # ── 1. 選單 ────────────────────────────────────────────────────────
    def _installed_ids(self, xmlids):
        menus = [self.env.ref(xmlid, raise_if_not_found=False) for xmlid in xmlids]
        return {menu.id for menu in menus if menu}

    def _entries_under(self, root_xmlid):
        """root 底下所有帶動作的選單（不管誰看得到）。"""
        Menu = self.env['ir.ui.menu'].sudo().with_context(**{'ir.ui.menu.full_list': True})
        return set(Menu.search([('id', 'child_of', self.env.ref(root_xmlid).id), ('action', '!=', False)]).ids)

    def test_config_entries_are_exactly_the_allowed_lists(self):
        self.env.registry.clear_cache()
        admin = self.env.ref('base.user_admin')
        admin_visible = self.env(user=admin)['ir.ui.menu']._visible_menu_ids()
        write_entries = self._installed_ids(WRITE_ENTRIES)
        self.assertTrue(write_entries, '前提：至少裝了一個會寫入的入口')
        # 反證：管理者看得到這些會寫入的入口（下面的「看不到」不是因為選單不存在或被關掉）
        self.assertEqual(write_entries - admin_visible, set())
        # 兩道門都要在：允許清單本身不可以列會寫入的入口。就算列了，核心也會因為角色帳號沒有那支精靈的讀取權而不顯示
        # （突變實測 2026-11-27：只驗下面的「看不到」守不住清單），所以這裡直接對清單
        self.assertFalse(set(ROLE_MENU_XMLIDS) & set(WRITE_ENTRIES), '允許清單不可以列會寫入的入口')
        for root, expected_xmlids, minimum in (
                (SYSTEM_CONFIG_ROOT, EXPECT_SYSTEM_CONFIG_ENTRIES, MIN_SYSTEM_CONFIG_ENTRIES),
                (TEST_CONFIG_ROOT, EXPECT_TEST_CONFIG_ENTRIES, len(EXPECT_TEST_CONFIG_ENTRIES))):
            expected = self._installed_ids(expected_xmlids)
            self.assertGreaterEqual(len(expected), minimum, f'前提：{root} 底下允許的入口有裝')
            under = self._entries_under(root)
            self.assertEqual(expected - under, set(), f'前提：允許的入口都掛在 {root} 底下')
            self.assertGreater(len(under & admin_visible), len(expected) if root == SYSTEM_CONFIG_ROOT else 0,
                               f'前提：管理者在 {root} 底下看得到的入口不比角色帳號少')
            for user in self.roles:
                env = self.env(user=user)
                self.assertFalse(env.su)
                visible = env['ir.ui.menu']._visible_menu_ids()
                self.assertEqual(visible & under, expected, f'{user.login}：{root} 底下看得到的入口')
                self.assertFalse(visible & write_entries, f'{user.login}：會寫入的入口照舊看不到')

    # ── 2. 一庫一客戶的站：目前公司就是自己的營造廠 ─────────────────────────
    def test_own_company_site_contractor_sees_own_company_templates(self):
        if not self.has_templates:
            self.skipTest('沒裝 construction_template')
        allowed = self.co_a | self.co_s | self.co_s2
        boss = self._role_user('role_cb_own', [MANAGER_GROUP, ROLE_BOSS], self.co_a, allowed, self.co_a)
        manager = self._role_user('role_cm_own', [MANAGER_GROUP, ROLE_MANAGER], self.co_a, allowed, self.co_a)
        self.env.registry.clear_cache()
        Template = self.env['document.template'].sudo()
        company_level = {company: Template.search([
            ('name', '=', f'ROLE 公司樣板 {company.name}'), ('template_type', '=', TEMPLATE_FIXTURE_TYPE),
            ('project_id', '=', False)]) for company in (self.co_a, self.co_b, self.co_s)}
        for company, template in company_level.items():
            self.assertEqual(len(template), 1, f'前提：{company.name} 有一份公司層級樣板')
        fixture_ids = [template.id for template in company_level.values()]
        self.assertTrue(self.default_template, '前提：庫裡有系統預設樣板')

        def seen(user):
            return set(self._visible_ids(user, 'document.template', [('id', 'in', fixture_ids)]))

        for user in (boss, manager):
            self.assertEqual(seen(user), {company_level[self.co_a].id},
                             f'{user.login}：只看得到自己公司（A）的公司層級樣板')
        for user in (boss, manager):
            self.assertIn(self.default_template.id, self._visible_ids(
                user, 'document.template', [('id', '=', self.default_template.id)]), f'{user.login}：系統預設看得到')
        # 看得到也只能讀
        own = self._env_of(boss)['document.template'].browse(company_level[self.co_a].id)
        self.assertEqual(own.name, f'ROLE 公司樣板 {self.co_a.name}')
        with self.assertRaises(AccessError):
            own.write({'name': 'ROLE 改掉'})
        self.assertEqual(company_level[self.co_a].name, f'ROLE 公司樣板 {self.co_a.name}')

    # ── 3. 只能讀 ───────────────────────────────────────────────────────
    def test_settings_models_read_only(self):
        merged = self._matrix_meta()
        checked = 0
        for model in A3_READ_ONLY_MODELS:
            if model not in self.env:
                continue
            rows = merged.get(model) or {}
            self.assertTrue(rows, f'前提：{model} 有夾具')
            for user in self.roles:
                env = self._env_of(user)
                readable = env[model].search([('id', 'in', list(rows))])
                if not readable:
                    continue        # 這個帳號一筆都讀不到（例：營造方 × 參觀帳號、主管 × 價格庫）：矩陣測試在管
                # 系統預設樣板的刪除另有一道「預設樣板不能刪」的檢查會先跳出來，這裡要驗的是權限：挑非預設的那一筆
                if model == 'document.template':
                    readable = readable.filtered(lambda template: not template.is_default)
                    self.assertTrue(readable, f'{user.login}：前提：讀得到至少一份非預設樣板')
                record = readable[:1]
                field = 'name' if 'name' in record._fields else record._rec_name or 'display_name'
                before = record.sudo().read([field])[0][field]
                with self.assertRaises(AccessError, msg=f'{user.login} 改 {model}'):
                    record.write({field: before})
                with self.assertRaises(AccessError, msg=f'{user.login} 刪 {model}'):
                    record.unlink()
                with self.assertRaises(AccessError, msg=f'{user.login} 建 {model}'):
                    record.copy()
                self.assertTrue(record.sudo().exists(), f'{model}：紀錄還在')
                checked += 1
        self.assertGreaterEqual(checked, MIN_READ_ONLY_CHECKS, f'實際檢查到的（帳號×模型）組數：{checked}')

    def test_default_template_visible_but_not_marked_fixture(self):
        """夾具自我檢查：矩陣裡系統預設樣板那一筆真的是系統預設（否則「系統預設都看得到」沒有被測到）。"""
        if not self.has_templates:
            self.skipTest('沒裝 construction_template')
        rows = self.a1_meta.get('document.template') or {}
        marked = [record_id for record_id, (_project, mark) in rows.items() if mark == DEFAULT_MARK]
        self.assertEqual(marked, self.default_template.ids)
        self.assertTrue(self.default_template.is_default)
