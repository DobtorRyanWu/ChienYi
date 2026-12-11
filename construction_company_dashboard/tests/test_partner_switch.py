# -*- coding: utf-8 -*-
"""權限開關表段 3（2026-12-10）：共用站上別家公司的人——後台的老闆、主管（後台角色帳號兩方、舊的營造廠主管）。

表上替他們開了增改刪、審、查之後：
* 寫得到的只有自己範圍內的（範圍＝讀取範圍：工程、營造廠、公司歸屬），別家的照樣寫不到；關回去又寫不到。
* 全站共用的參考資料（樣板等）怎麼開都寫不到；前台帳號（手機）不受後台那幾格影響。
* 審核方法：「審」開了才放行，而且要審的單都要在範圍內。
* 選單、存取權（ACL）跟著表出現、消失。
起始值下（沒有人動表）和換版前一模一樣，見 test_access_baseline。
"""
from odoo.api import call_kw
from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.construction_supervision_base.models import access_features as af

from ..models.method_gate import gate_verdict
from ..models.optional_access import MODULE as DASH_MODULE, SWITCH_ACL_PREFIX
from .test_access_switch import SwitchTools
from .switch_helpers import close_partner_defaults
from .test_role_accounts import RoleMatrixCase

SUP, CON = af.SIDE_SUPERVISION, af.SIDE_CONTRACTOR
BOSS, MANAGER = af.TIER_BOSS, af.TIER_MANAGER
LOG = 'daily.log.sheet'
ESTIMATE = 'payment.estimate'
APPROVE_METHOD = 'action_approve'
HELPDESK_MODULE = 'construction_helpdesk'
WATER_MODULE = 'water_level_core'
TICKET = 'construction.service.ticket'


@tagged('post_install', '-at_install', 'access_switch', 'partner_switch')
class TestPartnerSwitch(RoleMatrixCase, SwitchTools):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 監造方角色帳號範圍外的日誌：S2 監造公司的工程（sb 只看得到 S1 的）
        cls.log_s2 = cls._make_doc(LOG, cls.p_s2, cls.co_a)

    def setUp(self):
        super().setUp()
        # 表一律用現在的起始值重建（測試庫裡可能留著舊的列）
        Switch = self.env['construction.access.switch']
        Switch.search([]).unlink()
        Switch._seed_missing()

    def _write_log(self, user, log):
        log.with_user(user).write({'important_matters': f'段3 {user.login}'})

    def _can_write_log(self, user, log):
        try:
            with self.env.cr.savepoint():
                self._write_log(user, log)
        except AccessError:
            return False
        return True

    # ── 增改刪：只在自己範圍內 ─────────────────────────────────────────────────
    def test_write_opens_only_within_scope(self):
        log_a, log_b = self.docs[(LOG, self.co_a)][:1], self.docs[(LOG, self.co_b)][:1]
        self.assertTrue(log_a and log_b, '前提：營造 A、B 各有一張日誌')
        self.assertFalse(self._can_write_log(self.cb, log_a), '起始值：營造方角色老闆改不了日誌')
        self._switch(CON, BOSS, 'b.daily_log', write=True)
        self.assertTrue(self._can_write_log(self.cb, log_a), '「改」開了：改得到自己公司的日誌')
        self.assertFalse(self._can_write_log(self.cb, log_b), '別家營造廠的日誌照樣改不到')
        self.assertFalse(self._can_write_log(self.cm, log_a), '只開了老闆那一欄：主管不受影響')
        self._switch(CON, BOSS, 'b.daily_log', write=False)
        self.assertFalse(self._can_write_log(self.cb, log_a), '關回去就改不了')

    def test_supervision_role_scope(self):
        log_b = self.docs[(LOG, self.co_b)][:1]
        self._switch(SUP, BOSS, 'b.daily_log', write=True)
        self.assertTrue(self._can_write_log(self.sb, log_b), '監造方角色老闆：自己監造公司工程上的日誌改得到')
        self.assertFalse(self._can_write_log(self.sb, self.log_s2), '別的監造公司的工程改不到')

    def test_personal_override_opens_and_closes(self):
        log_a = self.docs[(LOG, self.co_a)][:1]
        self._override(self.cb, 'b.daily_log', af.OP_WRITE, 'allow')
        self.assertTrue(self._can_write_log(self.cb, log_a), '個人另外開啟：改得到')
        self.assertFalse(self._can_write_log(self.cm, log_a), '例外只給那一個人')
        self._switch(CON, BOSS, 'b.daily_log', write=True)
        self.env['construction.access.override'].search([('user_id', '=', self.cb.id)]).unlink()
        self._override(self.cb, 'b.daily_log', af.OP_WRITE, 'deny')
        self.assertFalse(self._can_write_log(self.cb, log_a), '表上開著、個人另外關閉：改不了')

    def test_reference_data_never_writable(self):
        """全站共用的樣板：表上鎖住（固定規則），個人另外開啟也開不過去；範圍規則也不放。"""
        self.assertNotIn(af.OP_WRITE, af.tier_cap(af.FEATURE_BY_KEY['b.inspection_type'], BOSS))
        self._override(self.sb, 'b.inspection_type', af.OP_WRITE, 'allow')
        self.assertFalse(self.env['construction.access.switch']._backend_allowed(self.sb, 'b.inspection_type',
                                                                                 af.OP_WRITE))
        self.assertIsNone(self.env['ir.rule'].with_user(self.sb)._dash_switch_write_domain(
            'self.inspection.type', 'write', self.sb, 'supervision_role'))
        with self.assertRaises(AccessError):
            self.itype.with_user(self.sb).write({'name': '段3 改樣板'})

    def test_phone_accounts_not_affected(self):
        """前台帳號（手機）的寫入走路由與 sudo：後台那幾格開了也不經範圍規則放行。"""
        self._switch(CON, BOSS, 'b.daily_log', write=True)
        log_a = self.docs[(LOG, self.co_a)][:1]
        self.assertIsNone(self.env['ir.rule'].with_user(self.portal_a)._dash_switch_write_domain(
            LOG, 'write', self.portal_a, 'contractor'))
        self.assertFalse(self._can_write_log(self.portal_a, log_a))

    def test_never_unbounded(self):
        """開了的格子，寫入範圍一定是有條件的（空條件＝不限，絕不能出現）。"""
        Rule = self.env['ir.rule']
        for feature in af.FEATURES:
            if feature.surface != af.SURFACE_BACKEND:
                continue
            for tier in (BOSS, MANAGER):
                for side in (SUP, CON):
                    self._switch(side, tier, feature.key, **{op: True for op in feature.ops
                                                             if op in af.tier_cap(feature, tier)})
        Switch = self.env['construction.access.switch']
        for user, kind in ((self.cb, 'contractor'), (self.cm, 'contractor'), (self.sb, 'supervision_role'),
                           (self.sm, 'supervision_role'), (self.mgr_a, 'contractor')):
            for model_name in Switch._model_features():
                for mode in ('create', 'write', 'unlink'):
                    domain = Rule.with_user(user)._dash_switch_write_domain(model_name, mode, user, kind)
                    self.assertTrue(domain is None or domain, f'{user.login} {model_name} {mode}：不可以是空條件')

    # ── 審 ─────────────────────────────────────────────────────────────────
    def test_approve_method_follows_switch_and_scope(self):
        inside = self.estimates.filtered(lambda e: e.project_id == self.p_a)[:1]
        outside = self.extra_estimates.filtered(lambda e: e.project_id == self.p_s2)[:1]
        self.assertTrue(inside and outside, '前提：範圍內、外各一張估驗')
        env = self.env(user=self.sb)
        self.assertTrue(gate_verdict(env, ESTIMATE, APPROVE_METHOD, [inside.ids]), '起始值：審核方法被擋')
        self.assertTrue(gate_verdict(env, ESTIMATE, APPROVE_METHOD), '起始值：按鈕也不出現')
        self._switch(SUP, BOSS, 'b.payment', approve=True)
        self.assertEqual(gate_verdict(env, ESTIMATE, APPROVE_METHOD, [inside.ids]), [], '「審」開了：範圍內的可以審')
        self.assertEqual(gate_verdict(env, ESTIMATE, APPROVE_METHOD), [], '按鈕出現')
        self.assertTrue(gate_verdict(env, ESTIMATE, APPROVE_METHOD, [outside.ids]), '範圍外的照擋')
        self.assertTrue(gate_verdict(env, ESTIMATE, APPROVE_METHOD, [(inside | outside).ids]), '混一張範圍外的也擋')
        self.assertTrue(gate_verdict(env, ESTIMATE, APPROVE_METHOD, []), '認不出要審哪幾張：擋')
        self.assertTrue(gate_verdict(self.env(user=self.sm), ESTIMATE, APPROVE_METHOD, [inside.ids]),
                        '只開了老闆那一欄：主管照擋')

    # ── 查：選單 ────────────────────────────────────────────────────────────
    def _module_menus(self, user, module):
        data = self.env['ir.model.data'].sudo().search([('model', '=', 'ir.ui.menu'), ('module', '=', module)])
        visible = self.env['ir.ui.menu'].with_user(user)._visible_menu_ids()
        return set(data.mapped('res_id')) & set(visible)

    def test_switch_menus_keep_admin_only_menus_hidden(self):
        """開發站實測（12-10 20:30）：表上開的功能的選單沒看選單自己（含上層）限定的群組，「設定 › 技術 › 活動概覽」、
        日曆「配置」、文件編輯器的範本、待辦的管理與設定都跑出來。選單鏈上每一層限定的群組本人都要有；只有 App 自己的
        使用者群組（ir_ui_menu PARTNER_APP_USER_GROUPS）由表代替（別家公司的帳號不能帶其他群組）。"""
        from ..models.ir_ui_menu import PARTNER_APP_USER_GROUPS
        Menu = self.env['ir.ui.menu']
        no_one = self.env.ref('base.group_no_one')
        app_groups = self.env['res.groups'].browse(
            [g.id for g in (self.env.ref(x, raise_if_not_found=False) for x in PARTNER_APP_USER_GROUPS) if g])
        checked = 0
        for user in self.roles:
            satisfied = (user.groups_id - no_one) | app_groups
            switch = Menu.with_user(user)._dash_switch_menu_ids(user.id)
            checked += len(switch)
            for menu in Menu.browse(sorted(Menu.with_user(user)._visible_menu_ids())):
                chain = menu
                while chain:
                    self.assertTrue(not chain.groups_id or chain.groups_id & satisfied,
                                    f'{user.login}：{menu.complete_name} 上層「{chain.name}」限 '
                                    f'{chain.groups_id.mapped("full_name")}，本人沒有')
                    chain = chain.parent_id
        self.assertTrue(checked, '起始值五項全開：應該有表上開的選單可驗（否則上面恆真）')

    def test_menu_follows_read(self):
        """水位的選單跟著「查」出現、消失（水位選單沒有限定群組）。"""
        if 'water.level.device' not in self.env.registry:
            self.skipTest('這個庫沒有水位模組')
        close_partner_defaults(self.env)
        self.assertEqual(self._module_menus(self.sb, WATER_MODULE), set(), '關著：角色帳號看不到水位的選單')
        self._switch(SUP, BOSS, 'b.water', read=True)
        self.assertTrue(self._module_menus(self.sb, WATER_MODULE), '「查」開了：看得到')
        self.assertEqual(self._module_menus(self.sm, WATER_MODULE), set(), '主管那一欄沒開')
        self._switch(SUP, BOSS, 'b.water', read=False)
        self.assertEqual(self._module_menus(self.sb, WATER_MODULE), set(), '關回去就消失')

    def test_helpdesk_agent_menus_stay_hidden(self):
        """客服服務的後台選單限客服人員群組（千溢處理客服單的人）：表上開了「查」也不給別家公司的人
        （自己提的單在手機的意見回饋）。"""
        self.assertEqual(self._module_menus(self.sb, HELPDESK_MODULE), set(), '起始值：角色帳號看不到客服服務的選單')
        self._switch(SUP, BOSS, 'b.helpdesk', read=True)
        self.assertEqual(self._module_menus(self.sb, HELPDESK_MODULE), set(), '「查」開了：選單限客服人員，照樣不給')

    # ── 存取權跟著表 ────────────────────────────────────────────────────────
    def _switch_acl(self, model_name, code='role'):
        return self.env.ref(f"{DASH_MODULE}.{SWITCH_ACL_PREFIX}{code}_{model_name.replace('.', '_')}",
                            raise_if_not_found=False)

    def test_acl_follows_switch(self):
        self.assertFalse(self._switch_acl(TICKET), '起始值：沒有這張 ACL')
        self._switch(SUP, BOSS, 'b.helpdesk', read=True, create=True)
        acl = self._switch_acl(TICKET)
        self.assertTrue(acl, '開了就建')
        self.assertEqual((acl.perm_read, acl.perm_create, acl.perm_write, acl.perm_unlink), (True, True, False, False))
        self._switch(SUP, BOSS, 'b.helpdesk', create=False)
        self.assertEqual(self._switch_acl(TICKET).perm_create, False, '關掉一格就改')
        self._switch(SUP, BOSS, 'b.helpdesk', read=False)
        self.assertFalse(self._switch_acl(TICKET), '全關就刪')
        self._override(self.sm, 'b.helpdesk', af.OP_READ, 'allow')
        self.assertTrue(self._switch_acl(TICKET), '個人另外開啟也算')


@tagged('post_install', '-at_install', 'access_switch', 'partner_switch')
class TestPartnerSwitchApps(RoleMatrixCase, SwitchTools):
    """段 3b：使用者 12-10 說「大家都要能增刪改查」的功能、「水位大家都可以查」——對別家公司的人的資料範圍。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.claims = {}
        if 'payment.claim' in env.registry:
            for key, project, company in (('a', cls.p_a, cls.co_a), ('b', cls.p_b, cls.co_b), ('s', cls.p_a, cls.co_s)):
                cls.claims[key] = env['payment.claim'].create({
                    'project_id': project.id, 'company_id': company.id, 'claim_amount': 100})
            cls.acceptances = {key: env['work.acceptance'].create({
                'project_id': project.id, 'contractor_company_id': company.id})
                for key, project, company in (('a', cls.p_a, cls.co_a), ('b', cls.p_b, cls.co_b))}
        cls.devices = {}
        if 'water.level.site' in env.registry and 'project_id' in env['water.level.site']._fields:
            for key, project in (('a', cls.p_a), ('b', cls.p_b)):
                site = env['water.level.site'].create({'name': f'段3 場域 {key}', 'site_type': 'project',
                                                       'project_id': project.id})
                cls.devices[key] = env['water.level.device'].create({
                    'name': f'段3 站 {key}', 'site_id': site.id, 'device_uid': f'PARTNER-SWITCH-{key}'})
        cls.workbooks = {}
        if 'qy.mindmap.workbook' in env.registry:
            Workbook = env['qy.mindmap.workbook']
            cls.workbooks = {
                'a': Workbook.create({'name': '段3 A 的圖', 'company_id': cls.co_a.id, 'project_id': cls.p_a.id}),
                'b': Workbook.create({'name': '段3 B 的圖', 'company_id': cls.co_b.id, 'project_id': cls.p_b.id}),
                # 公司填 A、工程是 B 的：工程不在 cb 範圍內，看不到
                'a_on_b': Workbook.create({'name': '段3 掛別家工程', 'company_id': cls.co_a.id,
                                           'project_id': cls.p_b.id}),
            }

    def setUp(self):
        super().setUp()
        Switch = self.env['construction.access.switch']
        Switch.search([]).unlink()
        Switch._seed_missing()

    def _visible(self, user, records):
        return records.with_user(user).search([('id', 'in', records.ids)])

    def _need(self, mapping, what):
        if not mapping:
            self.skipTest(f'這個庫沒裝{what}')

    def test_claim_scope(self):
        self._need(self.claims, '請款模組')
        a, b, s = self.claims['a'], self.claims['b'], self.claims['s']
        everything = a | b | s
        self.assertEqual(self._visible(self.cb, everything), a, '營造方老闆：只看得到自己營造廠的請款')
        self.assertEqual(self._visible(self.sb, everything), s, '監造方老闆：只看得到自己監造公司的請款')
        a.with_user(self.cb).write({'claim_amount': 200})
        with self.assertRaises(AccessError):
            b.with_user(self.cb).write({'claim_amount': 200})
        with self.assertRaises(AccessError):
            self.env['payment.claim'].with_user(self.cb).create(
                {'project_id': self.p_b.id, 'company_id': self.co_b.id, 'claim_amount': 1})
        mine = self.env['payment.claim'].with_user(self.cb).create(
            {'project_id': self.p_a.id, 'company_id': self.co_a.id, 'claim_amount': 1})
        self.assertTrue(mine.exists())
        self._switch(CON, BOSS, 'b.claim', read=False)
        self.assertFalse(self._visible(self.cb, everything), '「查」關掉：什麼都看不到')

    def test_acceptance_scope(self):
        self._need(self.claims, '請款模組')
        both = self.acceptances['a'] | self.acceptances['b']
        self.assertEqual(self._visible(self.cb, both), self.acceptances['a'], '營造方：只看自己營造廠的驗收單')
        self.assertEqual(self._visible(self.sb, both), both, '監造方：自己工程上各營造廠的都看得到')
        line_model = self.env['work.acceptance.line']
        self.assertFalse(line_model.with_user(self.cb).search([('acceptance_id', '=', self.acceptances['b'].id)]))

    def test_claim_submit_method(self):
        self._need(self.claims, '請款模組')
        env = self.env(user=self.cb)
        a, b = self.claims['a'], self.claims['b']
        self.assertEqual(gate_verdict(env, 'payment.claim', 'action_submit', [a.ids]), [], '「改」開著：可以提送自己的')
        self.assertTrue(gate_verdict(env, 'payment.claim', 'action_submit', [b.ids]), '別家的照擋')
        self.assertTrue(gate_verdict(env, 'payment.claim', 'action_approve', [a.ids]), '起始值「審」沒開：核准照擋')
        self._switch(CON, BOSS, 'b.claim', write=False)
        self.assertTrue(gate_verdict(env, 'payment.claim', 'action_submit', [a.ids]), '「改」關掉：提送也擋')

    def test_water_read(self):
        self._need(self.devices, '水位模組')
        both = self.devices['a'] | self.devices['b']
        self.assertEqual(self._visible(self.cb, both), self.devices['a'], '營造方（使用者 12-10「水位大家都可以查」）')
        self.assertEqual(self._visible(self.mgr_a, both), self.devices['a'], '舊的營造廠主管也一樣')
        with self.assertRaises(AccessError):
            self.devices['a'].with_user(self.cb).write({'name': '段3 改名'})
        self._switch(CON, BOSS, 'b.water', read=False)
        self.assertFalse(self._visible(self.cb, both))

    def test_mindmap_scope(self):
        self._need(self.workbooks, '心智圖模組')
        everything = self.workbooks['a'] | self.workbooks['b'] | self.workbooks['a_on_b']
        Workbook = self.env['qy.mindmap.workbook'].with_user(self.cb)
        own = Workbook.create({'name': '段3 cb 自己的'})
        self.assertEqual(own.user_id, self.cb)
        self.assertEqual(self._visible(self.cb, everything | own), self.workbooks['a'] | own,
                         '自己的＋自己公司在範圍內工程上的')
        sheets = self.env['qy.mindmap.sheet'].with_user(self.cb).search(
            [('workbook_id', 'in', everything.ids)])
        self.assertEqual(sheets.workbook_id, self.workbooks['a'], '工作表跟著活頁簿')
        with self.assertRaises(AccessError):
            self.workbooks['b'].with_user(self.cb).write({'name': '段3 改別家的'})
        env = self.env(user=self.cb)
        sheet_a = self.workbooks['a'].sheet_ids[:1]
        self.assertEqual(gate_verdict(env, 'qy.mindmap.sheet', 'qy_mindmap_load', [sheet_a.ids]), [])
        self.assertTrue(gate_verdict(env, 'qy.mindmap.sheet', 'qy_mindmap_load',
                                     [self.workbooks['b'].sheet_ids[:1].ids]), '別家的圖打不開')
        self.assertEqual(gate_verdict(env, 'project.project', 'qy_mindmap_open_for_project', [self.p_a.id]), [])
        self.assertTrue(gate_verdict(env, 'project.project', 'qy_mindmap_open_for_project', [self.p_b.id]))

    def test_mindmap_sync_to_own_project(self):
        """2026-12-11 使用者（問心智圖「同步到工程」要不要開）：「開，本來就要可以新增工項」。起始值：後台老闆、主管的「工項」
        開查增改（刪不開）→ 別家公司的人把自己範圍內工程的圖同步過去，建得出工項、改得了已對應的工項；別家的工程照舊建不出來
        （審查 U1：自己填別家工程，建立時 partner_guard 擋；活頁簿已經掛著別家工程，同步建工項被範圍擋）；「工項」的增關掉就同步不了。
        修前：核心給一般內部帳號的寫入規則只有「自己的私人任務（不掛工程）」，自己範圍內的工程也建不出來。"""
        self._need(self.workbooks, '心智圖模組')
        from odoo.addons.qy_mindmap.models.mindmap_tree import dump_document, empty_document, load_document, make_node
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                self.env['qy.mindmap.workbook'].with_user(self.cb).create({'name': '段3 填別家', 'project_id': self.p_b.id})

        def sheet_for(project, *names):
            workbook = self.env['qy.mindmap.workbook'].create(
                {'name': f'同步 {project.name} {names[0]}', 'project_id': project.id, 'user_id': self.cb.id})
            doc = empty_document(project.name)
            for name in names:
                doc['root']['children'].append(make_node(name))
            sheet = workbook.sheet_ids[:1].with_user(self.cb)
            sheet.data = dump_document(doc)     # 以本人身分存圖（心智圖的「改」）
            return sheet

        Task = self.env['project.task']
        before = Task.search_count([('project_id', '=', self.p_b.id)])
        sheet_b = sheet_for(self.p_b, '同步 別家任務')
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                sheet_b.qy_mindmap_sync_to_project()
        self.assertEqual(Task.search_count([('project_id', '=', self.p_b.id)]), before, '別家的工程建不出工項')

        sheet_a = sheet_for(self.p_a, '同步 自己任務一', '同步 自己任務二')
        self.assertEqual(sheet_a.qy_mindmap_sync_to_project()['created'], 2, '自己範圍內的工程：建得出工項')
        tasks = Task.search([('project_id', '=', self.p_a.id), ('name', 'like', '同步 自己任務')])
        self.assertEqual((len(tasks), tasks.create_uid), (2, self.cb), '建立者是本人')
        doc = load_document(sheet_a.data, sheet_a.name)
        first = doc['root']['children'][0]['data']
        first['text'] = '同步 自己任務一（改）'
        first.pop('richText', None)
        sheet_a.data = dump_document(doc)
        self.assertEqual(sheet_a.qy_mindmap_sync_to_project()['updated'], 1, '改圖再同步：改得了已對應的工項')
        self.assertEqual(Task.search_count([('project_id', '=', self.p_a.id), ('name', '=', '同步 自己任務一（改）')]), 1)

        # 直接用 ORM 也是同一個範圍：自己的工程建得了；別家的工程建不了、也不能把工項改掛過去；刪照舊不行（起始值沒開）；
        # 站主建的工項（契約工項：單價、數量會流進估驗）改不了——改、刪只限自己建的
        own = Task.with_user(self.cb).create({'name': '同步 直接建', 'project_id': self.p_a.id})
        own.write({'name': '同步 直接建（改自己的）'})
        host_task = Task.create({'name': '站主的契約工項', 'project_id': self.p_a.id})
        self.assertTrue(host_task.with_user(self.cb).search([('id', '=', host_task.id)]), '前提：讀得到站主的工項')
        for label, attempt in (
                ('改站主的工項', lambda: host_task.with_user(self.cb).write({'name': '別家改站主的'})),
                ('建在別家工程', lambda: Task.with_user(self.cb).create({'name': '同步 x', 'project_id': self.p_b.id})),
                ('改掛別家工程', lambda: own.write({'project_id': self.p_b.id})),
                ('刪', lambda: own.unlink())):
            with self.subTest(label):
                with self.assertRaises(AccessError):
                    with self.env.cr.savepoint():
                        attempt()
        self.assertEqual(own.sudo().project_id, self.p_a)

        self._switch(CON, BOSS, 'b.task', create=False)
        sheet_c = sheet_for(self.p_a, '同步 關掉之後')
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                sheet_c.qy_mindmap_sync_to_project()
        self.assertFalse(Task.search_count([('name', '=', '同步 關掉之後')]), '「工項」的增關掉就同步不了')


@tagged('post_install', '-at_install', 'access_switch', 'partner_switch')
class TestPartnerGuard(RoleMatrixCase, SwitchTools):
    """段 3b：待辦與行事曆、文件編輯器的範圍，與 partner_guard 的兩道把關（對象要看得到、改完還在範圍內）。"""

    def setUp(self):
        super().setUp()
        Switch = self.env['construction.access.switch']
        Switch.search([]).unlink()
        Switch._seed_missing()

    def _need(self, model):
        if model not in self.env.registry:
            self.skipTest(f'這個庫沒有 {model}')

    def _claim(self, project, company):
        return self.env['payment.claim'].create({'project_id': project.id, 'company_id': company.id,
                                                 'claim_amount': 100})

    def test_cannot_move_record_out_of_scope(self):
        """修前：核心只在改之前查規則，「改」開著就能把自己的單改掛到別家的工程（改完自己也看不到了）。"""
        self._need('payment.claim')
        claim = self._claim(self.p_a, self.co_a)
        claim.with_user(self.cb).write({'claim_amount': 300})
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                claim.with_user(self.cb).write({'project_id': self.p_b.id})
        self.assertEqual(claim.project_id, self.p_a)
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                claim.with_user(self.cb).write({'company_id': self.co_b.id})
        self.assertEqual(claim.company_id, self.co_a)

    def test_company_defaults_to_own(self):
        """營造方角色帳號的目前公司是監造公司：沒填公司時帶範圍公司，不是監造公司。"""
        self._need('payment.claim')
        self.assertNotEqual(self.cb.company_id, self.co_a, '前提：cb 的目前公司不是範圍公司')
        claim = self.env['payment.claim'].with_user(self.cb).create(
            {'project_id': self.p_a.id, 'claim_amount': 1})
        self.assertEqual(claim.company_id, self.co_a)

    def test_activity_scope_and_assignee(self):
        self._need('mail.activity')
        claim = self._claim(self.p_a, self.co_a)
        Activity = self.env['mail.activity']
        base = {'res_model_id': self.env['ir.model']._get_id('payment.claim'), 'res_id': claim.id}
        mine = Activity.with_user(self.cb).create(dict(base, summary='段3 自己的', user_id=self.cb.id))
        others = Activity.create(dict(base, summary='段3 別人的', user_id=self.sb.id))
        self.assertEqual(Activity.with_user(self.cb).search([('id', 'in', (mine | others).ids)]), mine,
                         '只看得到自己的待辦')
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                Activity.with_user(self.cb).create(dict(base, summary='段3 指派給別家', user_id=self.sb.id))
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                mine.with_user(self.cb).write({'user_id': self.sb.id})
        self.assertEqual(mine.user_id, self.cb)

    def test_todo_wizard_cannot_point_to_others(self):
        """審查 2-B：精靈的摘要是 sudo 算的，指到別人的待辦就讀得到別人的摘要——建精靈時就擋。"""
        self._need('qy.todo.done.wizard')
        claim = self._claim(self.p_a, self.co_a)
        others = self.env['mail.activity'].create({
            'res_model_id': self.env['ir.model']._get_id('payment.claim'), 'res_id': claim.id,
            'summary': '段3 別人的祕密', 'user_id': self.sb.id})
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                self.env['qy.todo.done.wizard'].with_user(self.cb).create({'activity_id': others.id})

    def test_calendar_scope(self):
        self._need('calendar.event')
        Event = self.env['calendar.event']
        start = '2026-12-11 01:00:00'
        stop = '2026-12-11 02:00:00'
        invited = Event.create({'name': '段3 邀請 cb', 'start': start, 'stop': stop,
                                'partner_ids': [(6, 0, self.cb.partner_id.ids)]})
        public = Event.create({'name': '段3 別人的公開行程', 'start': start, 'stop': stop, 'privacy': 'public',
                               'partner_ids': [(6, 0, self.sb.partner_id.ids)]})
        Mine = Event.with_user(self.cb)
        self.assertEqual(Mine.search([('id', 'in', (invited | public).ids)]), invited, '只有自己的和被邀請的')
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                invited.with_user(self.cb).write({'name': '段3 被邀請的人改名'})
        own = Mine.create({'name': '段3 cb 自己的', 'start': start, 'stop': stop,
                           'partner_ids': [(6, 0, self.cb.partner_id.ids)]})
        self.assertEqual(own.user_id, self.cb)
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                own.write({'partner_ids': [(4, self.sb.partner_id.id)]})

    def test_doc_document_scope(self):
        self._need('doc.document')
        Doc = self.env['doc.document']
        other = Doc.create({'name': '段3 B 的文件', 'company_id': self.co_b.id})
        shared = Doc.create({'name': '段3 邀請 cb', 'company_id': self.co_b.id,
                             'collaborator_ids': [(6, 0, self.cb.ids)]})
        self.assertEqual(Doc.with_user(self.cb).search([('id', 'in', (other | shared).ids)]), shared,
                         '別家公司的看不到；被邀請協作的看得到')
        mine = Doc.with_user(self.cb).create({'name': '段3 cb 的文件'})
        self.assertEqual(mine.company_id, self.co_a, '沒填公司：帶範圍公司')
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                Doc.with_user(self.cb).create({'name': '段3 塞進別家', 'company_id': self.co_b.id})
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                mine.write({'collaborator_ids': [(4, self.sb.id)]})
        template = self.env['doc.template'].search([], limit=1)
        if template:
            with self.assertRaises(AccessError):
                template.with_user(self.cb).write({'name': '段3 改共用範本'})


@tagged('post_install', '-at_install', 'access_switch', 'partner_switch')
class TestPartnerSpreadsheet(RoleMatrixCase, SwitchTools):
    """段 3b：試算表（審查筆記 PARTNER_APP_spreadsheet.md）——別家公司的人只看得到自己的、自己公司的；
    協作操作列（內容＝整份試算表）絕不能直接讀，編輯器路徑改成檢查權限後 sudo。"""

    def setUp(self):
        super().setUp()
        Switch = self.env['construction.access.switch']
        Switch.search([]).unlink()
        Switch._seed_missing()
        for model in ('spreadsheet.spreadsheet', 'spreadsheet.workspace.folder', 'spreadsheet.oca.revision'):
            if model not in self.env.registry:
                self.skipTest(f'這個庫沒有 {model}')
        # 別家公司的帳號不能帶試算表的使用者群組（res_users_guard）：存取權來自開關表的 ACL 同步（optional_access），
        # 選單見 ir_ui_menu _dash_switch_menu_ids；這裡照正式的帳號原樣測
        Sheet = self.env['spreadsheet.spreadsheet']
        self.sheet_a = Sheet.create({'name': '段3 A 的', 'company_id': self.co_a.id, 'owner_id': self.sb.id})
        self.sheet_b = Sheet.create({'name': '段3 B 的', 'company_id': self.co_b.id, 'owner_id': self.sb.id})
        self.sheet_blank = Sheet.create({'name': '段3 公司空白', 'owner_id': self.sb.id})
        for sheet in (self.sheet_a, self.sheet_b):
            self.env['spreadsheet.oca.revision'].create({
                'model': sheet._name, 'res_id': sheet.id, 'type': 'REMOTE_REVISION', 'client_id': 'c',
                'server_revision_id': 's', 'next_revision_id': 'n', 'commands': '{"secret": "%s"}' % sheet.name})

    def test_read_scope(self):
        Sheet = self.env['spreadsheet.spreadsheet'].with_user(self.cb)
        mine = Sheet.create({'name': '段3 cb 自己建的'})
        self.assertEqual(mine.company_id, self.co_a, '沒填公司：帶範圍公司')
        ids = (self.sheet_a | self.sheet_b | self.sheet_blank | mine).ids
        seen = Sheet.search([('id', 'in', ids)])
        self.assertIn(self.sheet_a.id, seen.ids, '自己公司的看得到')
        self.assertIn(mine.id, seen.ids)
        self.assertNotIn(self.sheet_b.id, seen.ids, '別家公司的看不到')
        self.assertNotIn(self.sheet_blank.id, seen.ids, '公司空白別人的看不到')

    def test_revisions_not_readable_directly(self):
        """操作列的內容＝整份試算表：別家的與自己公司的都不能直接讀（要走編輯器的 sudo 路徑）。"""
        Revision = self.env['spreadsheet.oca.revision'].with_user(self.cb)
        try:
            rows = Revision.search_read([('res_id', 'in', (self.sheet_a | self.sheet_b).ids)], ['commands'])
        except AccessError:
            return      # 連 ACL 都沒有：也算擋住
        self.assertEqual(rows, [], '規則把操作列全部擋掉（回空）')

    def test_editor_path_reads_own_revisions_only(self):
        data = self.sheet_a.with_user(self.cb).get_spreadsheet_data()
        self.assertEqual(len(data['revisions']), 1, '自己公司的試算表：未合併的操作要帶出來')
        with self.assertRaises(AccessError):
            self.sheet_b.with_user(self.cb).get_spreadsheet_data()
        message = {'type': 'CLIENT_JOINED'}
        with self.assertRaises(AccessError):
            self.sheet_b.with_user(self.cb).send_spreadsheet_message(message)

    def test_save_own_and_reject_other(self):
        Sheet = self.env['spreadsheet.spreadsheet'].with_user(self.cb)
        mine = Sheet.create({'name': '段3 cb 的表'})
        message = {'type': 'REMOTE_REVISION', 'clientId': 'c', 'serverRevisionId': 's', 'nextRevisionId': 'n2',
                   'commands': []}
        mine.send_spreadsheet_message(message)
        count = self.env['spreadsheet.oca.revision'].search_count([('model', '=', mine._name), ('res_id', '=', mine.id)])
        self.assertEqual(count, 1, '送出的操作列有存進去（sudo 建）')
        raw = mine.get_spreadsheet_data()['spreadsheet_raw']
        mine.write({'spreadsheet_raw': raw, 'name': '段3 cb 改名'})
        self.assertEqual(mine.name, '段3 cb 改名')
        count = self.env['spreadsheet.oca.revision'].search_count([('model', '=', mine._name), ('res_id', '=', mine.id)])
        self.assertEqual(count, 0, '存檔後未合併的操作列要清掉（受限帳號自己讀不到，要 sudo 清）')
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                self.sheet_b.with_user(self.cb).send_spreadsheet_message(message)
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                self.sheet_b.with_user(self.cb).write({'name': '段3 偷改'})

    def test_cannot_move_to_other_company_or_group_share(self):
        Sheet = self.env['spreadsheet.spreadsheet'].with_user(self.cb)
        mine = Sheet.create({'name': '段3 cb 的表'})
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                mine.write({'company_id': self.co_b.id})
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                mine.write({'company_id': False})
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                mine.write({'reader_group_ids': [(4, self.env.ref('base.group_user').id)]})
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                mine.write({'contributor_ids': [(4, self.env['res.users'].create(
                    {'name': '段3 別家的人', 'login': 'ss_other_user', 'company_id': self.co_b.id,
                     'company_ids': [(6, 0, self.co_b.ids)]}).id)]})
        self.assertEqual(mine.company_id, self.co_a)

    def test_folder_scope_and_refs(self):
        Folder = self.env['spreadsheet.workspace.folder']
        mine = Folder.create({'name': '段3 A 夾', 'company_id': self.co_a.id})
        other = Folder.create({'name': '段3 B 夾', 'company_id': self.co_b.id})
        shared = Folder.create({'name': '段3 共用夾', 'company_id': False})
        seen = Folder.with_user(self.cb).search([('id', 'in', (mine | other | shared).ids)])
        self.assertEqual(seen, mine, '只看得到自己公司的資料夾（公司空白的共用夾也不給）')
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                self.env['spreadsheet.spreadsheet'].with_user(self.cb).create(
                    {'name': '段3 塞別家夾', 'folder_id': other.id})


@tagged('post_install', '-at_install', 'access_switch', 'partner_switch')
class TestPartnerAttachment(RoleMatrixCase, SwitchTools):
    """2026-12-11（使用者對已知限制 4、5「解決既有問題」）：別家公司的人建、改、刪附件（rule_scope PARTNER_ATTACHMENT）。

    只能動自己建的、不公開的；掛的單據只能是自己改得動的（核心 ir.attachment.check 查掛的那一筆的 write）或不掛單據。
    用到的畫面：試算表匯入 xlsx、插圖片，文件表單上的匯出 PDF／DOCX。"""

    def setUp(self):
        super().setUp()
        Switch = self.env['construction.access.switch']
        Switch.search([]).unlink()
        Switch._seed_missing()
        if 'spreadsheet.spreadsheet' not in self.env.registry:
            self.skipTest('這個庫沒有試算表')
        self.Att = self.env['ir.attachment'].with_user(self.cb)
        Sheet = self.env['spreadsheet.spreadsheet']
        self.mine = Sheet.with_user(self.cb).create({'name': '段3 附件 cb 的表'})
        self.others = Sheet.create({'name': '段3 附件 A 公司別人的', 'company_id': self.co_a.id, 'owner_id': self.sb.id})
        self.other_company = Sheet.create({'name': '段3 附件 B 的', 'company_id': self.co_b.id, 'owner_id': self.sb.id})

    def _attach(self, record=None, **vals):
        values = {'name': '段3.png', 'raw': b'\x89PNG'}
        if record is not None:
            values.update(res_model=record._name, res_id=record.id)
        values.update(vals)
        return self.Att.create(values)

    def _denied(self, func):
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                func()

    def test_attach_to_own_writable_record_or_nothing(self):
        loose = self._attach()
        self.assertEqual(loose.create_uid, self.cb)
        on_mine = self._attach(self.mine)
        token = on_mine.generate_access_token()       # 插圖片：產生圖片網址的金鑰（寫自己的附件）
        self.assertTrue(token and token[0])
        self.assertEqual(self.Att.search([('id', 'in', (loose | on_mine).ids)]), loose | on_mine)
        on_mine.unlink()
        loose.unlink()

    def test_cannot_attach_to_records_not_writable(self):
        self.assertTrue(self.others.with_user(self.cb).search([('id', '=', self.others.id)]), '前提：看得到別人的表')
        self._denied(lambda: self._attach(self.others))           # 看得到、改不動
        self._denied(lambda: self._attach(self.other_company))    # 別家公司的
        self._denied(lambda: self._attach(self.p_a))              # 工程：不是表上可寫的模型

    def test_cannot_publish_or_move_or_touch_others(self):
        self._denied(lambda: self._attach(self.mine, public=True))
        own = self._attach(self.mine)
        self._denied(lambda: own.write({'public': True}))
        self._denied(lambda: own.write({'res_id': self.other_company.id}))
        self._denied(lambda: own.write({'res_model': 'project.project', 'res_id': self.p_a.id}))
        self.assertEqual((own.public, own.res_model, own.res_id), (False, self.mine._name, self.mine.id))
        theirs = self.env['ir.attachment'].create({'name': '段3 別人放的.png', 'raw': b'x',
                                                   'res_model': self.mine._name, 'res_id': self.mine.id})
        self._denied(lambda: theirs.with_user(self.cb).unlink())
        self._denied(lambda: theirs.with_user(self.cb).write({'name': '段3 改別人的'}))
        self.assertTrue(theirs.exists())

    def test_switch_closed_blocks_attaching(self):
        self._switch(CON, BOSS, 'b.spreadsheet', write=False)
        self._denied(lambda: self._attach(self.mine))
        self._attach()      # 不掛單據的照樣可以（只有自己讀得到）

    def test_portal_account_still_cannot_create(self):
        field = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': '段3 前台', 'login': 'p3_att_portal', 'company_id': self.co_a.id, 'company_ids': [(6, 0, self.co_a.ids)],
            'groups_id': [(6, 0, [self.env.ref('base.group_portal').id])]})
        self.assertTrue(field.share, '前提：前台帳號')
        self._denied(lambda: self.env['ir.attachment'].with_user(field).create({'name': '段3 前台.png', 'raw': b'x'}))

    def test_import_xlsx(self):
        import io
        import xlsxwriter
        buf = io.BytesIO()
        book = xlsxwriter.Workbook(buf, {'in_memory': True})
        book.add_worksheet('工作表1').write(0, 0, '段3 匯入')
        book.close()
        upload = self._attach(name='段3 匯入.xlsx', raw=buf.getvalue(),
                              mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        env = self.env(user=self.cb)
        self.assertEqual(gate_verdict(env, 'spreadsheet.spreadsheet', 'create_document_from_attachment',
                                      ['', [upload.id]]), [], '匯入的方法放行')
        before = self.env['spreadsheet.spreadsheet'].search_count([])
        self.env['spreadsheet.spreadsheet'].with_user(self.cb).create_document_from_attachment([upload.id])
        self.assertEqual(self.env['spreadsheet.spreadsheet'].search_count([]), before + 1)
        created = self.env['spreadsheet.spreadsheet'].search([('name', '=', '段3 匯入.xlsx')])
        self.assertEqual((created.owner_id, created.company_id), (self.cb, self.co_a))
        self.assertFalse(upload.exists(), '上傳的檔案用完刪掉')
        self._switch(CON, BOSS, 'b.spreadsheet', create=False)
        self.assertTrue(gate_verdict(env, 'spreadsheet.spreadsheet', 'create_document_from_attachment', ['', []]),
                        '表上「增」關掉：匯入擋')

    def test_doc_export_buttons_allowed_and_can_attach_to_own_doc(self):
        if 'doc.document' not in self.env.registry:
            self.skipTest('這個庫沒有文件編輯器')
        doc = self.env['doc.document'].with_user(self.cb).create({'name': '段3 匯出'})
        env = self.env(user=self.cb)
        for method in ('action_export_pdf', 'action_export_docx'):
            self.assertEqual(gate_verdict(env, 'doc.document', method, [doc.ids]), [], method)
        self._attach(doc, name='段3 匯出.pdf')
        other = self.env['doc.document'].create({'name': '段3 B 的文件', 'company_id': self.co_b.id})
        self.assertTrue(gate_verdict(env, 'doc.document', 'action_export_pdf', [other.ids]), '別家的文件：閘門擋')



@tagged('post_install', '-at_install', 'access_switch', 'partner_switch')
class TestPartnerCalendarView(RoleMatrixCase, SwitchTools):
    """段 4 實際登入抓到的（2026-12-11）：別家公司的老闆打開系統行事曆，hr_calendar 用登入者身分讀出席者的
    員工資料與公司工時 → 讀不到 → 整個畫面跳「存取錯誤」。修法：受限帳號不畫上班時間灰底（calendar_reply.py）。"""

    def test_calendar_working_hours_do_not_raise(self):
        Partner = self.env['res.partner']
        if 'hr_calendar' not in self.env.registry._init_modules:
            self.skipTest('這個庫沒有裝 hr_calendar')
        attendees = (self.cb | self.sb | self.env.user).partner_id.ids     # 自己＋監造方的人＋管理員
        args = [attendees, '2026-12-14', '2026-12-20']
        # 走網頁呼叫的同一條路（call_kw 依 @api.model 決定第一個參數是不是單據 id；方法閘門也接在這條路上）
        for everybody in (False, True):
            hours = call_kw(Partner.with_user(self.cb), 'get_working_hours_for_all_attendees', args,
                            {'everybody': everybody})
            self.assertEqual(hours, [], '受限帳號不畫灰底、也不報錯')
        # 不受限的照核心算（管理員）：沒有被這個覆寫攔下、參數沒有錯位
        admin_hours = call_kw(Partner, 'get_working_hours_for_all_attendees', args, {})
        self.assertIsInstance(admin_hours, list)

    def test_event_form_unavailable_attendees_do_not_raise(self):
        """開行程表單（含快速建立）會讀 unavailable_partner_ids（審查員 12-11 重現：受限帳號 AccessError）。"""
        if 'unavailable_partner_ids' not in self.env['calendar.event']._fields:
            self.skipTest('這個庫沒有裝 hr_calendar')
        partners = (self.cb | self.sb | self.env.user).partner_id
        Event = self.env['calendar.event']
        timed = Event.create({'name': '段4 有時間', 'start': '2026-12-15 01:00:00', 'stop': '2026-12-15 02:00:00',
                              'partner_ids': [(6, 0, partners.ids)]})
        allday = Event.create({'name': '段4 整天', 'allday': True, 'start_date': '2026-12-16', 'stop_date': '2026-12-16',
                               'partner_ids': [(6, 0, partners.ids)]})
        events = timed | allday
        seen = Event.with_user(self.cb).search([('id', 'in', events.ids)])
        self.assertEqual(seen, events.with_user(self.cb), '前提：受邀的行程讀得到')
        rows = call_kw(Event.with_user(self.cb), 'web_read', [events.ids], {'specification': {
            'name': {}, 'unavailable_partner_ids': {}}})
        self.assertEqual([row['unavailable_partner_ids'] for row in rows], [[], []], '受限帳號不標、也不報錯')
        # 不受限的照核心算：沒有被攔下（值依工時而定，只確認讀得出來）
        self.env.invalidate_all()
        admin_rows = call_kw(Event, 'web_read', [events.ids], {'specification': {'unavailable_partner_ids': {}}})
        self.assertEqual(len(admin_rows), 2)


@tagged('post_install', '-at_install', 'access_switch', 'partner_switch', 'doc_template_company')
class TestDocTemplateCompany(RoleMatrixCase, SwitchTools):
    """2026-12-11 使用者：文件範本「改」成每家公司各有自己的一份；產生文件用「操作的人自己公司那份」；誰能改「照權限開關表」。

    * 全站共用的範本（所屬公司空白）：只有文件管理者能改，公司員工、別家公司的人都改不了（修前：公司員工連自己公司的也沒得改）。
    * 「複製成本公司的版本」：連簽約人、欄位、選項一起複製，所屬公司＝操作的人的公司（別家營造廠的人＝範圍公司）；再按一次打開同一份。
    * 自己公司那份改得了，別家公司那份改不了；別家公司的人不能把所屬公司改成別家、也不能清成空白。
    * 產生文件時用操作的人公司那份，沒有就用共用的。表上「文件編輯器」的增關掉就複製不了。
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if 'doc.template' not in cls.env.registry or 'company_id' not in cls.env['doc.template']._fields:
            return
        cls.shared = cls.env.ref('dobtor_doc_editor.template_meeting_record')
        staff_groups = ['construction_supervision_base.group_supervisor_admin']
        cls.staff_s = cls._user('dtc_staff_s', staff_groups, company=cls.co_s, companies=cls.co_s)
        cls.staff_s2 = cls._user('dtc_staff_s2', staff_groups, company=cls.co_s2, companies=cls.co_s2)

    def setUp(self):
        super().setUp()
        if 'company_id' not in self.env['doc.template']._fields:
            self.skipTest('這個庫的文件編輯器還沒有「所屬公司」')
        Switch = self.env['construction.access.switch']
        Switch.search([]).unlink()
        Switch._seed_missing()

    def _copy(self, user, template=None):
        """走真的 RPC 入口（方法閘門）按「複製成本公司的版本」，回傳打開的那一份。"""
        Template = self.env['doc.template'].with_user(user)
        action = call_kw(Template, 'action_copy_for_company', [(template or self.shared).ids], {})
        return self.env['doc.template'].browse(action['res_id'])

    def _denied(self, fn):
        with self.assertRaises(AccessError):
            with self.env.cr.savepoint():
                fn()

    def test_staff_own_company_copy(self):
        shared = self.shared
        self.assertFalse(shared.company_id, '前提：會議記錄範本是全站共用的')
        self._denied(lambda: shared.with_user(self.staff_s).write({'content_html': '<p>改共用</p>'}))
        mine = self._copy(self.staff_s)
        self.assertEqual((mine.company_id, mine.source_template_id), (self.co_s, shared))
        self.assertEqual((len(mine.signer_ids), len(mine.field_ids), len(mine.field_ids.option_ids)),
                         (len(shared.signer_ids), len(shared.field_ids), len(shared.field_ids.option_ids)),
                         '簽約人、欄位、選項一起複製')
        self.assertTrue(mine.field_ids.signer_id <= mine.signer_ids, '欄位接到新的簽約人')
        self.assertEqual(self._copy(self.staff_s), mine, '再按一次打開同一份，不重複建')
        mine.with_user(self.staff_s).write({'content_html': '<p>S 公司的會議記錄</p>'})
        mine.field_ids[:1].option_ids[:1].with_user(self.staff_s).write({'value': 'S 公司會議室'})
        # 別家公司（另一家監造公司的員工）：改不了 S 的那份，複製出自己公司的一份
        self._denied(lambda: mine.with_user(self.staff_s2).write({'content_html': '<p>S2 改 S 的</p>'}))
        self._denied(lambda: mine.field_ids[:1].with_user(self.staff_s2).write({'placeholder_text': 'x'}))
        theirs = self._copy(self.staff_s2)
        self.assertEqual(theirs.company_id, self.co_s2)
        self.assertNotEqual(theirs, mine)
        self.assertNotIn('S 公司', theirs.content_html or '', '複製的是共用那份，不是別家改過的')

    def test_generated_document_uses_own_company_copy(self):
        mine = self._copy(self.staff_s)
        Template = self.env['doc.template']
        self.assertEqual(Template.with_user(self.staff_s)._doc_owner_company(), self.co_s)
        self.assertEqual(self.shared._doc_variant_for(self.co_s), mine)
        self.assertEqual(self.shared._doc_variant_for(self.co_s2), self.shared, '那家公司沒有自己的一份就用共用的')
        record = self.env['construction.meeting.record'].create({'name': '範本公司版 會議'})
        # 以操作的人身分（目前公司＝他的公司）走產生文件那一支；sudo 只為了不受會議記錄的公司隔離影響（這裡量的是挑範本）
        doc_s = record.with_user(self.staff_s).sudo()._create_linked_doc()
        self.assertEqual(doc_s.template_id, mine, '操作的人是 S 公司的：用 S 公司那份')
        doc_s2 = record.with_user(self.staff_s2).sudo()._create_linked_doc()
        self.assertEqual(doc_s2.template_id, self.shared, '操作的人公司沒有自己的一份：用共用的')
        # 別家營造廠的人（目前公司是站主的公司）：自己的公司是範圍公司
        self.assertEqual(Template.with_user(self.cb)._doc_owner_company(), self.co_a)

    def test_partner_copy_follows_switch(self):
        shared = self.shared
        self._denied(lambda: shared.with_user(self.cb).write({'content_html': '<p>改共用</p>'}))
        staff_copy = self._copy(self.staff_s)
        mine = self._copy(self.cb)
        self.assertEqual(mine.company_id, self.co_a, '別家營造廠的人：所屬公司是範圍公司，不是站主的公司')
        self.assertEqual(mine.create_uid, self.cb)
        mine.with_user(self.cb).write({'content_html': '<p>A 營造的會議記錄</p>'})
        mine.signer_ids[:1].with_user(self.cb).write({'name': 'A 填寫者'})
        for label, attempt in (
                ('改站主公司那份', lambda: staff_copy.with_user(self.cb).write({'content_html': '<p>x</p>'})),
                ('改站主那份的欄位', lambda: staff_copy.field_ids[:1].with_user(self.cb).write({'placeholder_text': 'x'})),
                ('把自己那份改成別家公司的', lambda: mine.with_user(self.cb).write({'company_id': self.co_s.id})),
                ('把自己那份清成全站共用', lambda: mine.with_user(self.cb).write({'company_id': False})),
                ('把自己的簽約人掛到別家那份',
                 lambda: mine.signer_ids[:1].with_user(self.cb).write({'template_id': staff_copy.id}))):
            with self.subTest(label):
                self._denied(attempt)
        self.assertEqual(mine.sudo().company_id, self.co_a)
        # 監造方的別家公司的人（站主公司的角色帳號）：同一家公司，打開的是同一份、改得了
        self.assertEqual(self._copy(self.sb), staff_copy)
        staff_copy.with_user(self.sb).write({'description': 'sb 改說明'})
        # 表上「文件編輯器」的增關掉：營造方老闆複製不了（已有的那份照「改」還能改）
        self._switch(CON, BOSS, 'b.doc_editor', create=False)
        other = self.env.ref('dobtor_doc_editor.template_self_inspection')
        self._denied(lambda: self._copy(self.cb, other))
        mine.with_user(self.cb).write({'description': '增關掉，改照舊'})
