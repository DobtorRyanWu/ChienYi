# -*- coding: utf-8 -*-
"""公司員工（2026-12-09 分級重整）。

使用者定案：「公司普通員工應該是大家都可以操作整個系統，當初設定代操作只是因為是不同公司的人所以要多設代操作」；
普通員工在手機審核＝「可以，跟後台一致」。

* 公司員工＝群組 construction_supervision_base.group_company_staff（隱含工程後台使用者＋和代操作員同一組的專案使用者、建品項）。
  帶了它的內部帳號，主要公司／範圍公司是營造廠也不算營造方——後台業務資料能改、手機能審核；兩種缺失單都建得出來（2026-12-10）。
* 同樣的公司設定、沒有這個群組的帳號照舊是營造方（後台唯讀）；群組被拿掉就回到唯讀（fail-closed）。
* 伺服器動作「設為公司員工」：五種來源各轉一次；拒絕的情形；營造廠員工看不到本庫主公司、新增公司自動補上。
* 手機：不受限、帶工程後台使用者的內部帳號（含監造公司既有的後台人員）有管理權；仍受限的帳號照舊。

夾具：後台用 DashScopeCase（營造廠 A、B、C，監造公司 S，工程 P（A＋B）、PA、PB、R）；手機用 RolePhoneCase。
斷言打在看得到的結果：看得到哪幾筆、寫不寫得進去、被拒、選單、畫面入口與路由。
"""
from odoo.addons.website.tools import MockRequest
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .test_role_phone import LEVEL_BOSS, SIDE_CONTRACTOR, TestRolePhoneMatrix
from .test_scope_rules import (
    CONSOLE_GROUP, EXPECT_CONTRACTOR_LEVEL, MANAGER_GROUP, OPERATOR, SUPERVISOR_ADMIN, TOTP_FIXTURE_SECRET,
    DashScopeCase,
)

MODULE = 'construction_company_dashboard'
COMPANY_STAFF = 'construction_supervision_base.group_company_staff'
ENGINEERING_MANAGER = 'construction_supervision_base.group_engineering_manager'
ROLE_BOSS = f'{MODULE}.group_role_boss'
ROLE_MANAGER = f'{MODULE}.group_role_manager'
ROLE_SUPERVISION = f'{MODULE}.group_role_supervision'
INBOX_GROUP = 'mail.group_mail_notification_type_inbox'
MULTI_COMPANY_GROUP = 'base.group_multi_company'
PORTAL_GROUP = 'base.group_portal'
MAIN_COMPANY = 'base.main_company'
OFFICIAL_DOC = 'construction.official.doc'      # construction_office（選裝）
# 系統內建帳號：超級使用者、訪客、內部帳號範本、前台帳號範本
BUILTIN_ACCOUNTS = ('base.user_root', 'base.public_user', 'base.default_user', 'base.template_portal_user_id')
# 改程式／改系統設定用的模型：公司員工一樣改不到（只有管理員可以）。沒裝的模組略過
CODE_MODELS = ('ir.module.module', 'ir.actions.server', 'base.automation', 'ir.cron', 'ir.ui.view', 'ir.rule',
               'ir.model.access', 'ir.model.fields', 'ir.config_parameter', 'res.groups', 'res.users')
WRITE_OPERATIONS = ('write', 'create', 'unlink')
# 公司員工在後台要能新增的東西（plan：試算表、線上文件、行事曆、待辦、公文）；沒裝的模組略過
OFFICE_MODELS = ('spreadsheet.spreadsheet', 'doc.document', 'calendar.event', 'construction.calendar.event',
                 OFFICIAL_DOC, 'mail.activity')


@tagged('post_install', '-at_install', MODULE)
class TestCompanyStaff(DashScopeCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.main = cls.env.ref(MAIN_COMPANY)
        both = cls.co_a | cls.co_s
        cls.admin = cls._user('cs_admin', [ENGINEERING_MANAGER], company=cls.co_s, companies=cls.co_s)
        # 公司員工：自家公司是營造廠 A／監造公司 S
        cls.staff_a = cls._user('cs_staff_a', [COMPANY_STAFF], company=cls.co_a, companies=both, scope=cls.co_a)
        cls.staff_s = cls._user('cs_staff_s', [COMPANY_STAFF], company=cls.co_s, companies=cls.co_s)
        # 對照：和 staff_a 同樣的公司設定，只差沒有公司員工群組 → 照舊是營造方
        cls.plain_a = cls._user('cs_plain_a', ['base.group_user', SUPERVISOR_ADMIN], company=cls.co_a,
                                companies=both, scope=cls.co_a)
        # 對照：監造公司的後台人員（兩家允許公司，選單才比得到一起）、代操作員
        cls.sup2 = cls._user('cs_sup2', ['base.group_user', SUPERVISOR_ADMIN], company=cls.co_s, companies=both)
        cls.operator = cls._user('cs_operator', [OPERATOR], company=cls.co_s, companies=both)
        # 後台角色帳號：營造老闆 A、監造主管
        cls.role_cb = cls._user('cs_role_cb', [MANAGER_GROUP, ROLE_BOSS], company=cls.co_s, companies=both,
                                scope=cls.co_a)
        cls.role_sm = cls._user('cs_role_sm', [ROLE_SUPERVISION, ROLE_MANAGER], company=cls.co_s,
                                companies=cls.co_s)
        (cls.role_cb | cls.role_sm).sudo().write({'totp_secret': TOTP_FIXTURE_SECRET})

    # ── 輔助 ────────────────────────────────────────────────────────────
    def _fresh(self, user):
        self.env.flush_all()
        self.env.invalidate_all()
        self.env.registry.clear_cache()
        return self.env['res.users'].browse(user.id)

    def _convert(self, users):
        result = users.with_user(self.admin).action_set_company_staff()
        self.env.flush_all()
        self.env.invalidate_all()
        self.env.registry.clear_cache()
        return result

    def _menus(self, user):
        self.env.registry.clear_cache()
        return set(self.env['ir.ui.menu'].with_user(user)._visible_menu_ids())

    def _root_menus(self, user):
        menus = self.env['ir.ui.menu'].sudo().browse(sorted(self._menus(user)))
        return set(menus.filtered(lambda menu: not menu.parent_id).mapped('complete_name'))

    def _session_info(self, user):
        with MockRequest(self.env(user=user)) as req:
            req.session.uid = user.id
            return self.env(user=user)['ir.http'].session_info()

    def _sheet(self, company):
        return self.docs[('daily.log.sheet', company)][:1]

    def _assert_company_staff(self, user, own, contractor, label):
        """轉換後的樣子：公司員工、不受限、群組只有公司員工＋站內通知（＋隱含的），公司照自家公司的類型。"""
        user = self._fresh(user)
        su = user.sudo()
        staff_groups = self.env.ref(COMPANY_STAFF) | self.env.ref(INBOX_GROUP)
        multi = self.env.ref(MULTI_COMPANY_GROUP)
        self.assertFalse(su.share, f'{label}：是內部帳號')
        self.assertTrue(user._is_company_staff(), f'{label}：是公司員工')
        self.assertFalse(user._dash_is_restricted(), f'{label}：不是受限帳號')
        self.assertTrue(user._portal_review_visible(), f'{label}：手機能審核')
        self.assertEqual(su.groups_id - multi, (staff_groups | staff_groups.trans_implied_ids) - multi,
                         f'{label}：群組只剩公司員工＋站內通知與它們隱含的（載體群組、代操作員、前台群組都拿掉）')
        self.assertEqual(su.notification_type, 'inbox', f'{label}：站內通知')
        self.assertEqual(su.company_id, own, f'{label}：主要公司＝自家公司')
        self.assertFalse(su.is_contractor_org or su.is_supervision_org,
                         f'{label}：兩個組織旗標都清掉（勾了會把缺失單強制成單一種類）')
        self.assertIsNone(user._construction_org_side(), f'{label}：缺失單種類不強制')
        self.assertEqual(user._dash_is_contractor_company_staff(), contractor, label)
        if contractor:
            self.assertEqual(su.dash_scope_company_id, own, f'{label}：範圍公司＝自家營造廠')
            self.assertEqual(su.company_ids, self.env['res.company'].sudo().search([]) - self.main,
                             f'{label}：允許公司＝站上所有公司扣掉本庫主公司')
        else:
            self.assertFalse(su.dash_scope_company_id, f'{label}：監造公司員工沒有範圍公司')
        return user

    # ── 判定 ────────────────────────────────────────────────────────────
    def test_company_staff_is_not_restricted_even_in_contractor_company(self):
        for user, contractor in ((self.staff_a, True), (self.staff_s, False)):
            with self.subTest(user=user.login):
                self.assertFalse(user._dash_is_contractor_side(), '公司員工不算營造方')
                self.assertFalse(user._dash_is_restricted())
                self.assertTrue(user._is_backend_staff())
                self.assertTrue(user._is_company_staff())
                self.assertTrue(user._portal_can_manage(), '手機有管理權')
                self.assertTrue(user._portal_review_visible(), '手機看得到審核按鈕')
                self.assertEqual(user._dash_is_contractor_company_staff(), contractor)
                self.assertIsNone(self.env(user=user)['ir.rule']._dash_scope_kind(), '讀取範圍規則不套用')
                self.assertFalse(self._session_info(user)['dash_totp_missing'], '不強制兩步驟驗證')

    def test_same_companies_without_the_group_stay_restricted(self):
        """換版不會讓既有帳號悄悄變成不受限：公司是營造廠、沒有公司員工群組 → 照舊是營造方。"""
        plain = self.plain_a
        self.assertTrue(plain._dash_is_contractor_side())
        self.assertTrue(plain._dash_is_restricted())
        self.assertFalse(plain._is_company_staff())
        self.assertFalse(plain._portal_can_manage())
        self.assertFalse(plain._portal_review_visible())
        for user in (self.mgr_a, self.role_cb, self.role_sm, self.console, self.portal_a):
            with self.subTest(user=user.login):
                self.assertTrue(user._dash_is_restricted(), '既有受限帳號照舊受限')
                self.assertFalse(user._is_company_staff())

    def test_removing_the_group_falls_back_to_restricted(self):
        staff = self.staff_a
        staff.sudo().write({'groups_id': [(3, self.env.ref(COMPANY_STAFF).id)]})
        staff = self._fresh(staff)
        self.assertIn(self.env.ref(SUPERVISOR_ADMIN), staff.sudo().groups_id,
                      '前提：核心拿掉群組時不會連隱含的工程後台使用者一起拿掉')
        self.assertTrue(staff._dash_is_restricted(), '拿掉公司員工群組：回到營造方＝後台唯讀')
        self.assertFalse(staff._is_company_staff())
        self.assertFalse(staff._portal_review_visible())
        with self.assertRaises(AccessError):
            self._sheet(self.co_a).with_user(staff).write({'notes': '不可寫'})

    def test_cannot_combine_with_restricted_account_groups(self):
        staff_group = self.env.ref(COMPANY_STAFF)
        for xmlid in (MANAGER_GROUP, CONSOLE_GROUP, ROLE_BOSS, ROLE_SUPERVISION):
            with self.subTest(add=xmlid), self.assertRaises(ValidationError):
                self.staff_a.sudo().write({'groups_id': [(4, self.env.ref(xmlid).id)]})
        for user in (self.mgr_a, self.role_cb, self.role_sm, self.console):
            with self.subTest(user=user.login), self.assertRaises(ValidationError):
                user.sudo().write({'groups_id': [(4, staff_group.id)]})

    def test_sql_bypass_does_not_unrestrict(self):
        """就算用 SQL 繞過群組約束：帶載體群組的帳號不會因為公司員工群組變成不受限。"""
        cases = ((self.staff_a, MANAGER_GROUP), (self.staff_s, ROLE_SUPERVISION), (self.staff_s, CONSOLE_GROUP))
        for user, xmlid in cases:
            with self.subTest(user=user.login, add=xmlid):
                self.env.flush_all()
                savepoint = self.env.cr.savepoint()
                try:
                    self.env.cr.execute(
                        'INSERT INTO res_groups_users_rel (gid, uid) VALUES (%s, %s) ON CONFLICT DO NOTHING',
                        [self.env.ref(xmlid).id, user.id])
                    user = self._fresh(user)
                    self.assertTrue(user._dash_is_restricted())
                    self.assertFalse(user._is_company_staff())
                    self.assertFalse(user._portal_review_visible())
                finally:
                    savepoint.close(rollback=True)
                    self._fresh(user)

    # ── 後台：看得到、改得到 ─────────────────────────────────────────────
    def test_backend_reads_all_contractors_and_can_write(self):
        for model in EXPECT_CONTRACTOR_LEVEL:
            docs_a = self.docs[(model, self.co_a)]
            docs_b = self.docs[(model, self.co_b)]
            fixture = docs_a | docs_b
            with self.subTest(model=model):
                self.assertEqual(self.env[model].with_user(self.staff_a).search([('id', 'in', fixture.ids)]),
                                 fixture, '營造廠 A 的公司員工：兩家營造廠的單據都看得到（不套營造方範圍）')
                self.assertEqual(self.env[model].with_user(self.staff_a).search([('id', 'in', fixture.ids)]),
                                 self.env[model].with_user(self.sup2).search([('id', 'in', fixture.ids)]),
                                 '和監造公司的後台人員看到的一樣')
                self.assertFalse(self.env[model].with_user(self.plain_a).search([('id', 'in', docs_b.ids)]),
                                 '對照：沒有公司員工群組的營造方帳號看不到 B 的')
        sheet = self._sheet(self.co_b)
        sheet.with_user(self.staff_a).write({'notes': '公司員工改的'})
        self.assertIn('公司員工改的', sheet.notes or '')
        with self.assertRaises(AccessError):
            self._sheet(self.co_a).with_user(self.plain_a).write({'notes': '不可寫'})
        with self.assertRaises(AccessError):
            self._sheet(self.co_a).with_user(self.role_cb).write({'notes': '不可寫'})

    def test_backend_create_same_as_supervision_staff(self):
        """新增單據：監造公司的後台人員建得了的，營造廠的公司員工也建得了。"""
        created = 0
        for model in ('daily.log.sheet', 'general.defect.improvement', 'general.self.inspection'):
            if (model, self.co_a) not in self.docs:
                continue
            outcome = {}
            for user in (self.sup2, self.staff_a, self.plain_a):
                self.env.flush_all()
                savepoint = self.env.cr.savepoint()
                try:
                    self.env[model].with_user(user).create(self._doc_vals(model, self.p_a))
                    self.env.flush_all()
                    outcome[user] = 'ok'
                except AccessError:
                    outcome[user] = 'denied'
                finally:
                    savepoint.close(rollback=True)
                    self.env.invalidate_all()
            with self.subTest(model=model):
                self.assertEqual(outcome[self.sup2], 'ok', '前提：監造公司的後台人員建得了')
                self.assertEqual(outcome[self.staff_a], 'ok', '營造廠的公司員工建得了')
                self.assertEqual(outcome[self.plain_a], 'denied', '對照：營造方帳號建不了')
                created += 1
        self.assertGreaterEqual(created, 2, '前提：真的比到了兩種以上的單據')

    def test_office_tools_creatable(self):
        """試算表、線上文件、行事曆、公文、待辦：公司員工有新增權（和監造公司的後台人員一樣），營造方角色帳號沒有。"""
        checked = 0
        for model in OFFICE_MODELS:
            if model not in self.env.registry:
                continue
            with self.subTest(model=model):
                self.assertTrue(self.env[model].with_user(self.sup2).has_access('create'),
                                '前提：監造公司的後台人員有新增權')
                self.assertTrue(self.env[model].with_user(self.staff_a).has_access('create'))
                checked += 1
        self.assertGreaterEqual(checked, 1)
        # 段 3（2026-12-10 使用者：試算表、文件編輯器「大家都要能增刪改查」）：角色帳號起始值也有新增權，範圍只限
        # 自己的與自己公司的（test_partner_switch）；表上關掉就沒有
        for model, feature in (('spreadsheet.spreadsheet', 'b.spreadsheet'), ('doc.document', 'b.doc_editor')):
            if model in self.env.registry:
                self.assertTrue(self.env[model].with_user(self.role_cb).has_access('create'),
                                f'角色帳號起始值有 {model} 的新增權（使用者 12-10 決定）')
                row = self.env['construction.access.switch'].search(
                    [('side', '=', 'contractor'), ('tier', '=', 'boss'), ('feature', '=', feature)])
                row.write({'perm_create': False})
                self.assertFalse(self.env[model].with_user(self.role_cb).has_access('create'), '表上關掉就沒有')

    def test_menus_same_as_backend_staff(self):
        self.assertEqual(self._menus(self.staff_a), self._menus(self.operator),
                         '營造廠的公司員工：選單（每一層）和代操作員完全相同')
        # 只帶工程後台使用者的監造公司後台人員少「專案使用者」的三個報表選單（工項分析等），其餘相同
        self.assertLessEqual(self._menus(self.sup2), self._menus(self.staff_a),
                             '監造公司的後台人員看得到的，營造廠的公司員工都看得到')
        self.assertEqual(self._root_menus(self.staff_a), self._root_menus(self.sup2),
                         '第一層模組和監造公司的後台人員相同')
        self.assertGreater(len(self._root_menus(self.staff_a)), len(self._root_menus(self.role_cb)),
                           '比角色帳號（後台唯讀）多')

    def test_same_business_access_as_operator(self):
        """公司員工的模型存取權、選單和代操作員完全相同（使用者：公司員工能操作整個系統）。

        2026-12-10 實測：群組少了代操作員帶的「專案使用者」「建品項」時差 71 項（標單匯入建不了品項、甘特圖連線建不了）。
        代操作員的隱含群組以後有增減，這支會提醒公司員工那一份要跟著改。"""
        operator, differences = self.operator, []
        for staff in (self.staff_a, self.staff_s):
            for name in sorted(self.env.registry.models):
                model = self.env[name]
                if model._abstract:
                    continue
                for operation in ('read',) + WRITE_OPERATIONS:
                    expected = model.with_user(operator).has_access(operation)
                    if model.with_user(staff).has_access(operation) != expected:
                        differences.append('%s %s:%s（代操作員 %s）' % (staff.login, name, operation, expected))
        self.assertTrue(self.env['product.product'].with_user(operator).has_access('create'),
                        '前提：代操作員建得了品項（量法不是恆假）')
        self.assertEqual(differences, [], '公司員工和代操作員的模型存取權要完全相同')
        self.assertEqual(self._menus(self.staff_a), self._menus(operator), '選單（每一層）和代操作員完全相同')

    def test_both_defect_kinds_creatable_after_action(self):
        """「設為公司員工」之後兩種缺失單（監造／營造）都建得出來：後台從哪個選單進去就建哪一種（2026-12-10 使用者定）。

        修前（動作照公司類型勾組織旗標）：營造廠員工只建得出營造缺失單、監造公司員工只建得出監造缺失單。"""
        self._convert(self.plain_a | self.sup2)      # 營造廠 A 的人、監造公司 S 的人
        created = 0
        for user in (self.plain_a, self.sup2):
            staff = self._fresh(user)
            self.assertTrue(staff._is_company_staff())
            for model in ('general.defect.improvement', 'reservation.defect.improvement'):
                if model not in self.env.registry:
                    continue
                for kind in ('supervision', 'contractor'):
                    for how in ('選單（default_record_type）', '表單值'):
                        # 預約式缺失單要掛在預約式工程的通報單底下
                        project = self.r_shared if model.startswith('reservation.') else self.p_a
                        vals = self._doc_vals(model, project)
                        vals.pop('record_type')
                        context = {}
                        if how == '表單值':
                            vals['record_type'] = kind
                        else:
                            context['default_record_type'] = kind
                        with self.subTest(user=staff.login, model=model, kind=kind, how=how):
                            self.env.flush_all()
                            savepoint = self.env.cr.savepoint()
                            try:
                                record = self.env[model].with_user(staff).with_context(**context).create(vals)
                                self.assertEqual(record.record_type, kind)
                                created += 1
                            finally:
                                savepoint.close(rollback=True)
                                self.env.invalidate_all()
        self.assertGreaterEqual(created, 8, '前提：真的建了兩個帳號 × 兩種缺失單 × 兩種帶法')

    def test_code_power_models_stay_admin_only(self):
        """改程式的入口：公司員工一樣改不到（使用者：不是千溢的人不能改程式）。"""
        checked = 0
        for model in CODE_MODELS:
            if model not in self.env.registry:
                continue
            for operation in WRITE_OPERATIONS:
                with self.subTest(model=model, operation=operation):
                    self.assertTrue(self.env[model].with_user(self.admin).has_access(operation),
                                    '前提：管理員做得到（量法不是恆假）')
                    for user in (self.staff_a, self.staff_s):
                        self.assertFalse(self.env[model].with_user(user).has_access(operation), user.login)
                    checked += 1
        self.assertGreaterEqual(checked, 8 * len(WRITE_OPERATIONS))

    # ── 伺服器動作「設為公司員工」────────────────────────────────────────
    def test_action_from_each_source(self):
        op_borrowed = self._user('cs_op_a', [OPERATOR], company=self.co_s, companies=self.co_a | self.co_s)
        # 借代操作員設定的營造廠帳號：先在使用者表單把範圍公司填成自家營造廠（README_ROLE_ACCOUNTS.md §3d）
        op_borrowed.sudo().write({'dash_scope_company_id': self.co_a.id})
        cases = (
            ('前台營造主管', self.portal_a, self.co_a, True),
            ('營造方角色帳號（老闆）', self.role_cb, self.co_a, True),
            ('營造廠主管', self.mgr_a, self.co_a, True),
            ('借代操作員設定的營造廠帳號', op_borrowed, self.co_a, True),
            ('監造方角色帳號（主管）', self.role_sm, self.co_s, False),
            ('監造公司的代操作員', self.operator, self.co_s, False),
            ('監造公司的後台人員', self.sup, self.co_s, False),
        )
        portal_groups_before = self.portal_a.sudo().groups_id
        companies_before = {case[1]: case[1].sudo().company_ids for case in cases if not case[3]}
        for label, user, own, contractor in cases:
            with self.subTest(source=label):
                self._convert(user)
                staff = self._assert_company_staff(user, own, contractor, label)
                if not contractor:
                    self.assertEqual(staff.sudo().company_ids, companies_before[user], f'{label}：允許公司不動')
                # 兩家營造廠的日誌都看得到、改得到
                for company in (self.co_a, self.co_b):
                    sheet = self._sheet(company)
                    self.assertEqual(self.env['daily.log.sheet'].with_user(staff).search([('id', '=', sheet.id)]),
                                     sheet, f'{label}：看得到 {company.name} 的日誌')
                    sheet.with_user(staff).write({'notes': f'{label} 改的'})
        origin = self.portal_a.sudo().dash_role_origin
        self.assertEqual(sorted(origin['groups_id']), sorted(portal_groups_before.ids),
                         '轉換前的群組記在 dash_role_origin')
        self.assertTrue(origin['is_contractor_org'])

    def test_action_keeps_earliest_origin(self):
        """已經有轉換紀錄的帳號（前台 → 角色帳號時記的）：再轉成公司員工不覆寫，保住最早的原值。"""
        marker = {'groups_id': [self.env.ref(PORTAL_GROUP).id], 'note': '最早的紀錄'}
        self.role_cb.sudo().write({'dash_role_origin': marker})
        self._convert(self.role_cb)
        self.assertEqual(self.role_cb.sudo().dash_role_origin, marker)

    def test_action_refusals(self):
        other_admin = self._user('cs_admin2', [ENGINEERING_MANAGER], company=self.co_s, companies=self.co_s)
        with self.assertRaises(AccessError, msg='代操作員不能執行'):
            self.sup.with_user(self.operator).action_set_company_staff()
        with self.assertRaises(AccessError, msg='公司員工自己不能執行'):
            self.sup.with_user(self.staff_s).action_set_company_staff()
        targets = [('自己', self.admin), ('帶系統設定的帳號', other_admin), ('控台讀取帳號', self.console)]
        # 系統內建帳號（審查 #1：訪客、兩個範本帳號原本擋不住，轉得成不受限、手機有管理權的帳號）
        for xmlid in BUILTIN_ACCOUNTS:
            targets.append((xmlid, self.env.ref(xmlid)))
        for label, user in targets:
            with self.subTest(target=label), self.assertRaises(UserError):
                user.with_user(self.admin).action_set_company_staff()
        for xmlid in BUILTIN_ACCOUNTS:
            account = self._fresh(self.env.ref(xmlid))
            self.assertFalse(account._is_company_staff(), f'{xmlid}：沒被轉成公司員工')
        self.assertTrue(self._fresh(self.console)._dash_is_console_reader(), '被拒絕的帳號沒被改到')
        self.assertTrue(self._fresh(other_admin).has_group(ENGINEERING_MANAGER))

    def test_contractor_staff_cannot_see_main_company(self):
        main_project = self.env['project.project'].create({
            'name': 'CS 主公司的工程', 'code': 'CS-MAIN', 'project_type': 'general', 'state': 'construction',
            'company_id': self.main.id})
        self._convert(self.portal_a)
        staff = self._fresh(self.portal_a)
        Project = self.env['project.project'].with_user(staff)
        self.assertNotIn(self.main, staff.sudo().company_ids, '允許公司不含本庫主公司')
        self.assertFalse(Project.search([('id', '=', main_project.id)]), '看不到本庫主公司的工程')
        self.assertEqual(Project.search([('id', 'in', self.projects.ids)]), self.projects,
                         '監造公司底下的工程都看得到（含不是自己承攬的 PB）')

    def test_contractor_staff_official_doc_belongs_to_own_company(self):
        if OFFICIAL_DOC not in self.env.registry:
            self.skipTest('construction_office 沒裝')
        self._convert(self.portal_a | self.role_sm)
        staff_a, staff_s = self._fresh(self.portal_a), self._fresh(self.role_sm)
        Doc = self.env[OFFICIAL_DOC]
        doc = Doc.with_user(staff_a).create({'subject': 'CS 營造廠員工建的公文', 'project_id': self.p_a.id})
        self.assertEqual(doc.sudo().company_id, self.co_a, '工程掛在監造公司底下，公文仍歸自家營造廠')
        self.assertEqual(Doc.with_user(staff_a).search([('id', '=', doc.id)]), doc, '自己讀得到')
        doc_s = Doc.with_user(staff_s).create({'subject': 'CS 監造公司員工建的公文', 'project_id': self.p_a.id})
        self.assertEqual(doc_s.sudo().company_id, self.co_s)

    def test_new_company_is_added_to_contractor_staff_only(self):
        self._convert(self.portal_a | self.role_sm)
        watched = self.portal_a | self.staff_a | self.role_sm | self.staff_s | self.mgr_a | self.plain_a | self.sup
        before = {user: user.sudo().company_ids for user in watched}
        new_company = self.env['res.company'].create({'name': 'CS 新進來的監造公司', 'company_type': 'supervision'})
        self.env.invalidate_all()
        for user in (self.portal_a, self.staff_a):
            self.assertEqual(user.sudo().company_ids, before[user] | new_company,
                             f'{user.login}：營造廠的公司員工自動補上新公司')
        for user in (self.role_sm, self.staff_s, self.mgr_a, self.plain_a, self.sup):
            self.assertEqual(user.sudo().company_ids, before[user], f'{user.login}：其他帳號不動')

    def test_session_flag_opens_all_companies_for_contractor_staff(self):
        expected = ((self.staff_a, True), (self.staff_s, False), (self.sup, False), (self.plain_a, False))
        for user, flag in expected:
            with self.subTest(user=user.login):
                self.assertEqual(bool(self._session_info(user)['dash_show_all_allowed_companies']), flag)


# 手機能力想量的那幾格（TestRolePhoneMatrix 的 _cap_*）：管理類＋審核類
PHONE_MANAGE_CAPS = ('project_new', 'project_edit', 'schedule_extend', 'log_mark_filled', 'insp_confirm',
                     'insp_close', 'defect_notify', 'defect_verify', 'defect_close', 'slip_confirm', 'slip_close')
# 審核類（限監造方）：營造方帳號照舊被擋
PHONE_REVIEW_CAPS = ('insp_close', 'defect_notify', 'defect_verify', 'defect_close', 'slip_confirm', 'slip_close')


@tagged('post_install', '-at_install', MODULE)
class TestCompanyStaffPhone(TestRolePhoneMatrix):
    """手機：公司員工有管理權、看得到審核按鈕、路由放行、寫得進去。能力的量法沿用 TestRolePhoneMatrix 的 _cap_*。
    上層的測試不會在這裡重跑：Odoo 的測試載入器只跑類別自己定義的 test_*（odoo/tests/loader.py）。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        cls.staff_a = Users.create({
            'name': 'cs_phone_staff_a', 'login': 'cs_phone_staff_a',
            'groups_id': [(6, 0, [cls.env.ref(COMPANY_STAFF).id])],
            'company_id': cls.co_a.id, 'company_ids': [(6, 0, (cls.co_a | cls.co_s).ids)],
            'dash_scope_company_id': cls.co_a.id})
        cls.plain_internal = Users.create({
            'name': 'cs_phone_plain', 'login': 'cs_phone_plain',
            'groups_id': [(6, 0, [cls.env.ref('base.group_user').id])],
            'company_id': cls.co_s.id, 'company_ids': [(6, 0, cls.co_s.ids)]})

    def _rows(self, user, caps):
        return {cap: self._attempt(lambda c=cap: getattr(self, f'_cap_{c}')(user)) for cap in caps}

    def _assert_all_allowed(self, user):
        for cap, row in self._rows(user, PHONE_MANAGE_CAPS).items():
            with self.subTest(user=user.login, cap=cap):
                self.assertTrue(row['route'], f'路由放行 {row}')
                if row['entry'] is not None:
                    self.assertTrue(row['entry'], f'畫面看得到入口 {row}')
                if row['write'] is not None:
                    self.assertTrue(row['write'], f'寫得進去 {row}')

    def test_supervision_backend_staff_gets_manage_on_phone(self):
        """監造公司既有的後台人員（工程後台使用者）：換版後手機多了管理權（使用者：跟後台一致）。"""
        self.assertTrue(self.staff._is_company_staff())
        self._assert_all_allowed(self.staff)

    def test_contractor_company_staff_gets_manage_on_phone(self):
        """自家公司是營造廠的公司員工：手機一樣能審核。"""
        self.assertTrue(self.staff_a._is_company_staff())
        self._assert_all_allowed(self.staff_a)

    def _records_created_on_phone(self, user):
        """以 user 在手機各建一筆日誌、自主檢查、缺失單，回傳每一筆的（路由放行, 寫入, 所屬公司, 營造廠歸屬, 缺失類型）；跑完退回。"""
        targets = (('log_create', 'daily.log.sheet', 'supervision_project_id'),
                   ('insp_create', 'general.self.inspection', 'project_id'),
                   ('defect_create', 'general.defect.improvement', 'project_id'))

        def run():
            out = {}
            for cap, model, project_field in targets:
                Model = self.env[model].sudo()
                before = Model.search([(project_field, '=', self.p.id)])
                row = getattr(self, f'_cap_{cap}')(user)
                new = Model.search([(project_field, '=', self.p.id)]) - before
                out[cap] = (row['route'], row['write'], len(new),
                            tuple(new.company_id.ids) if 'company_id' in new._fields else None,
                            tuple(new.contractor_company_id.ids),
                            tuple(new.mapped('record_type')) if 'record_type' in new._fields else None)
            return out
        return self._attempt(run)

    def test_contractor_field_user_main_company_change_keeps_records_the_same(self):
        """現場人員（前台營造帳號）主要公司從監造公司改成自家營造廠（淞源站 sy_site 要這樣改）：
        手機建的日誌、自主檢查、缺失單——建不建得了、歸哪家公司、營造廠歸屬、缺失類型——都和改之前一樣。"""
        field_user = self.field_users.filtered(lambda u: u.sudo().dash_scope_company_id == self.co_a)
        self.assertEqual(len(field_user), 1, '前提：夾具有一個營造方的現場人員')
        self.assertEqual(field_user.sudo().company_id, self.co_s, '前提：主要公司原本是監造公司')
        before = self._records_created_on_phone(field_user)
        for cap, row in before.items():
            self.assertTrue(row[0] and row[1] and row[2] == 1, f'前提：改之前建得了 {cap} {row}')
        field_user.sudo().write({'company_ids': [(4, self.co_a.id)], 'company_id': self.co_a.id})
        self.assertEqual(self._records_created_on_phone(field_user), before)
        self.assertFalse(field_user._portal_can_manage(), '仍是現場人員')

    def test_still_restricted_accounts_unchanged_on_phone(self):
        contractor_boss = self.new[(SIDE_CONTRACTOR, LEVEL_BOSS)]
        for cap, row in self._rows(contractor_boss, PHONE_REVIEW_CAPS).items():
            with self.subTest(cap=cap):
                self.assertFalse(row['route'], f'營造方角色帳號：審核類照舊被擋 {row}')
                self.assertFalse(row['entry'], f'營造方角色帳號：審核按鈕照舊不顯示 {row}')
                self.assertFalse(row['write'], row)
        self.assertFalse(self.plain_internal._is_company_staff())
        self.assertFalse(self.plain_internal._portal_can_manage(),
                         '沒帶工程後台使用者的一般內部帳號：手機沒有管理權（它在後台也改不到業務資料）')
        for user in self.field_users:
            self.assertFalse(user._portal_can_manage(), f'{user.login}：現場人員照舊沒有管理權')
