# -*- coding: utf-8 -*-
"""權限開關表段 2（2026-12-10）：手機——路由總表、進路由前統一查表、四個手機等級改成查表。

* 手機路由全部登記在路由總表（construction_portal controllers/access_map.py），沒登記的就失敗。
* 起始值 ≡ 寫死的舊規則（15 個夾具帳號逐格比；使用者決定要開的水位、意見回饋另外斷言）。
* 每條登記的路由：那一格開著入口放行、關掉入口拒絕；關掉後按鈕與選單跟著消失；表可以開到超過現況。
* 真的走 HTTP 抽樣：證明 ir.http._pre_dispatch 有接上。
夾具沿用現況對照檔那 15 個帳號（test_access_baseline.TestAccessBaselinePhone）。
"""
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, tagged

from odoo.addons.construction_portal.controllers import access_map
from odoo.addons.construction_portal.tests.dash_fixtures import contractor_user_vals
from odoo.addons.construction_supervision_base.models import access_features as af
from odoo.addons.construction_supervision_base.models.access_gate import entry_feature, phone_cell
from odoo.addons.website.tools import MockRequest

from .test_access_baseline import PHONE_OPENED_ACCOUNTS, TestAccessBaselinePhone
from .test_access_switch import OPERATOR, OVERRIDE, SWITCH, SwitchTools
from .test_role_phone import P_VIEWER, SIDE_CONTRACTOR

OPENED_CELLS = {('p.water', af.OP_READ), ('p.feedback', af.OP_READ), ('p.feedback', af.OP_CREATE)}
# 2026-12-11 使用者（手機上五項要不要也對現場人員、閱覽者開：「要」）：行事曆的增、改起始值所有等級都開；
# 舊規則只有老闆、主管能（現場人員、閱覽者這兩格和舊規則不同）
CALENDAR_OPENED_CELLS = {('p.calendar', af.OP_CREATE), ('p.calendar', af.OP_WRITE)}
PHONE_FEATURES = [feature for feature in af.FEATURES if feature.surface == af.SURFACE_PHONE]
TICKET = 'construction.service.ticket'
MIN_PHONE_ROUTES = 100      # 手機路由至少這麼多條（少於這個數＝列舉壞了，不是真的沒有路由）


@tagged('post_install', '-at_install', 'access_switch', 'phone_access')
class TestPhoneAccess(TestAccessBaselinePhone, SwitchTools):

    def setUp(self):
        super().setUp()
        self.Switch = self.env[SWITCH]
        self.Switch.search([]).unlink()     # 一律從現在的起始值開始（測試庫裡可能留著舊的列）
        self.Switch._seed_missing()

    def _gate(self, user, path):
        """以 user 身分過一次路由入口；回傳 (記下的那一格, ORM 入口記號)。被擋丟 AccessError。"""
        with MockRequest(self.env(user=user)):
            self.env['ir.http']._phone_access_gate(path)
            return phone_cell(), entry_feature()

    # ── 路由總表 ─────────────────────────────────────────────────────────
    def test_routes_registered(self):
        rules = {rule.rule for rule in self.env['ir.http'].routing_map().iter_rules()}
        phone = sorted(path for path in rules if access_map.is_phone_path(path))
        self.assertGreater(len(phone), MIN_PHONE_ROUTES, '列舉到的手機路由太少')
        self.assertEqual([path for path in phone if not access_map.is_registered(path)], [],
                         '這些手機路由沒有登記在路由總表（construction_portal/controllers/access_map.py）')
        for path, (feature_key, op) in access_map.ROUTES.items():
            feature = af.FEATURE_BY_KEY[feature_key]
            self.assertEqual(feature.surface, af.SURFACE_PHONE, path)
            for one in (op if isinstance(op, tuple) else (op,)):
                self.assertIn(one, feature.ops, f'{path}：「{feature.label}」沒有「{one}」這個動作')
        optional = ('construction_office', 'construction_helpdesk', 'construction_release', 'dobtor_doc_editor',
                    'dobtor_spreadsheet_editor')
        installed = self.env['ir.module.module'].sudo().search([('name', 'in', optional), ('state', '=', 'installed')])
        if len(installed) == len(optional):
            self.assertEqual(sorted(set(access_map.ROUTES) - rules), [], '路由總表上有已經不存在的網址')
            self.assertEqual(sorted(set(access_map.UNGATED) - rules), [], '不進表的清單上有已經不存在的網址')

    # ── 起始值 ≡ 舊規則 ───────────────────────────────────────────────────
    def test_seed_matches_legacy(self):
        checked = 0
        for key, user in sorted(self.accounts.items()):
            self.assertIsNotNone(self.Switch._phone_column(user.id), f'{key} 的手機應該受表管')
            for feature in PHONE_FEATURES:
                for op in feature.ops:
                    table = self.Switch._phone_allowed(user, feature.key, op)
                    if (feature.key, op) in CALENDAR_OPENED_CELLS:
                        self.assertTrue(table, f'{key}｜{feature.label}｜{op}：使用者 12-11 決定大家都開')
                        continue
                    if (feature.key, op) in OPENED_CELLS:
                        self.assertTrue(table, f'{key}｜{feature.label}｜{op}：使用者決定大家都開')
                        if key not in PHONE_OPENED_ACCOUNTS:
                            self.assertTrue(user._phone_legacy(feature.key, op), f'{key}｜{feature.label}｜{op}')
                        continue
                    self.assertEqual(table, user._phone_legacy(feature.key, op),
                                     f'{key}｜{feature.label}｜{op}：起始值和寫死的舊規則不一樣')
                    checked += 1
        self.assertGreater(checked, len(self.accounts) * len(PHONE_FEATURES), '比對到的格子太少')

    def test_ungoverned_accounts_follow_legacy(self):
        """手機不受表管的帳號：表怎麼關都照舊規則。"""
        Users = self.env['res.users'].with_context(no_reset_password=True)
        admin = self.env.ref('base.user_admin')
        no_role = Users.create({'name': 'pa_norole', 'login': 'pa_norole',
                                'groups_id': [(6, 0, [self.env.ref('base.group_portal').id])],
                                'company_id': self.co_s.id, 'company_ids': [(6, 0, self.co_s.ids)]})
        restricted_operator = Users.create({
            'name': 'pa_op_c', 'login': 'pa_op_c', 'groups_id': [(6, 0, [self.env.ref(OPERATOR).id])],
            'company_id': self.co_a.id, 'company_ids': [(6, 0, (self.co_a | self.co_s).ids)]})
        for tier in af.TIERS:
            for side in af.SIDES:
                self._switch(side, tier, 'p.defect', create=False, approve=False)
        for user in (admin, no_role, restricted_operator):
            self.assertIsNone(self.Switch._phone_column(user.id), user.login)
            for op in (af.OP_CREATE, af.OP_APPROVE):
                self.assertIsNone(self.Switch._phone_allowed(user, 'p.defect', op))
                self.assertEqual(user._phone_can('p.defect', op), user._phone_legacy('p.defect', op), user.login)
            self.assertEqual(self._gate(user, '/construction/defect/create')[0], ('p.defect', af.OP_CREATE),
                             '不受表管的帳號：入口只記格子、不擋（照路由裡原本的守衛）')
        self.assertTrue(admin._phone_can('p.defect', af.OP_APPROVE))
        self.assertFalse(no_role._phone_can('p.defect', af.OP_CREATE))
        self.assertFalse(restricted_operator._phone_can('p.defect', af.OP_APPROVE), '被判成營造方的代操作員：審核類照舊被擋')

    # ── 每條登記的路由：開著放行、關掉拒絕 ───────────────────────────────────
    def test_gate_every_route(self):
        staff = self.accounts['staff/supervision']
        for path, (feature_key, op) in sorted(access_map.ROUTES.items()):
            feature = af.FEATURE_BY_KEY[feature_key]
            ops = op if isinstance(op, tuple) else (op,)
            self.assertEqual(self._gate(staff, path), ((feature_key, op), feature_key), path)
            if feature.read_locked and ops == (af.OP_READ,):
                continue        # 「查」固定開的功能
            self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, feature_key, **{one: False for one in ops})
            with self.assertRaises(AccessError, msg=f'{path}：關掉後入口應該拒絕'):
                self._gate(staff, path)
            self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, feature_key, **{one: True for one in ops})
        for path in sorted(access_map.UNGATED):
            self.assertEqual(self._gate(staff, path), (None, None), f'{path}：不進表的路由不記格子')

    # ── 關掉：路由被拒、按鈕與選單消失；開回來恢復 ───────────────────────────
    def test_switch_off_denies_and_hides(self):
        boss = self.accounts['boss/supervision/phone']
        on = self._attempt(lambda: self._cap_defect_verify(boss))
        self.assertEqual((on['entry'], on['route'], on['write']), (True, True, True), '前提：監造老闆能驗證缺失')
        self._switch(af.SIDE_SUPERVISION, af.TIER_BOSS, 'p.defect', approve=False)
        off = self._attempt(lambda: self._cap_defect_verify(boss))
        self.assertEqual((off['entry'], off['route'], off['write']), (False, False, False), '「審」關掉：按鈕消失、路由被拒')
        self._switch(af.SIDE_SUPERVISION, af.TIER_BOSS, 'p.defect', approve=True)
        back = self._attempt(lambda: self._cap_defect_verify(boss))
        self.assertEqual((back['entry'], back['route'], back['write']), (True, True, True), '開回來恢復')
        # 另一頁（營造方）、另一欄（主管）不受影響
        self._switch(af.SIDE_SUPERVISION, af.TIER_BOSS, 'p.daily_log', approve=False)
        other = self._attempt(lambda: self._cap_log_mark_filled(self.accounts['manager/supervision/phone']))
        self.assertTrue(other['route'], '只關老闆那一欄，主管不受影響')
        self.assertFalse(self._attempt(lambda: self._cap_log_mark_filled(boss))['route'])

    def test_read_off_hides_menu_and_page(self):
        boss = self.accounts['boss/supervision/phone']
        link = f'/construction/{self.p.id}/defects'
        html = self._html(boss, self.ctrl.portal_construction_project_detail, self.p.id)
        self.assertIn(link, html, '前提：底部導航有缺失改善')
        self.assertEqual(self._call(boss, self.ctrl.portal_construction_defects, self.p.id)[0], 'render')
        self._switch(af.SIDE_SUPERVISION, af.TIER_BOSS, 'p.defect', read=False)
        html = self._html(boss, self.ctrl.portal_construction_project_detail, self.p.id)
        self.assertNotIn(link + '"', html, '「查」關掉：入口消失')
        self.assertEqual(self._call(boss, self.ctrl.portal_construction_defects, self.p.id)[0], 'denied')
        self.assertFalse(self._attempt(lambda: self._cap_defect_create(boss))['route'], '「查」關掉：增也一併關掉')

    # ── 表可以開到超過現況 ─────────────────────────────────────────────────
    def test_open_beyond_legacy(self):
        observer = self.accounts['observer/supervision']
        before = self._attempt(lambda: self._cap_defect_create(observer))
        self.assertEqual((before['route'], before['write']), (False, False), '前提：閱覽者建不了缺失單')
        self._switch(af.SIDE_SUPERVISION, af.TIER_OBSERVER, 'p.defect', create=True)
        after = self._attempt(lambda: self._cap_defect_create(observer))
        self.assertEqual((after['route'], after['write']), (True, True), '閱覽者那格開了「增」就建得了')
        self.assertFalse(self._attempt(lambda: self._cap_log_create(observer))['route'], '別的功能不受影響')
        # 現場人員開「審」：能驗證缺失
        field = self.accounts['field/supervision']
        self.assertFalse(self._attempt(lambda: self._cap_defect_verify(field))['route'])
        self._switch(af.SIDE_SUPERVISION, af.TIER_FIELD, 'p.defect', approve=True)
        opened = self._attempt(lambda: self._cap_defect_verify(field))
        self.assertEqual((opened['entry'], opened['route'], opened['write']), (True, True, True))

    def test_personal_override(self):
        field = self.accounts['field/supervision']
        boss = self.accounts['boss/supervision/phone']
        self.assertFalse(field._phone_can('p.defect', af.OP_APPROVE))
        self._override(field, 'p.defect', af.OP_APPROVE, 'allow')
        self.assertTrue(field._phone_can('p.defect', af.OP_APPROVE), '個人另外開啟')
        self.assertTrue(self._attempt(lambda: self._cap_defect_verify(field))['route'])
        self._override(boss, 'p.defect', af.OP_APPROVE, 'deny')
        self.assertFalse(self._attempt(lambda: self._cap_defect_verify(boss))['route'], '個人另外關閉')
        self.assertTrue(self._attempt(lambda: self._cap_defect_verify(self.accounts['boss/supervision/role']))['route'],
                        '同一欄的另一個帳號不受影響')

    def test_photo_delete_others_follows_photo_row(self):
        field = self.accounts['field/supervision']
        self.assertFalse(self._attempt(lambda: self._cap_photo_delete_others(field))['route'])
        self._switch(af.SIDE_SUPERVISION, af.TIER_FIELD, 'p.photo', unlink=True)
        self.assertTrue(self._attempt(lambda: self._cap_photo_delete_others(field))['route'], '「照片」的「刪」開了就能刪別人上傳的')
        boss = self.accounts['boss/supervision/phone']
        self._switch(af.SIDE_SUPERVISION, af.TIER_BOSS, 'p.photo', unlink=False)
        self.assertFalse(self._attempt(lambda: self._cap_photo_delete_others(boss))['route'])

    def test_inspection_type_locked_for_others(self):
        """樣板庫的增改刪：只有自家人那兩欄能開（固定規則），別的等級表上鎖住、個人例外也開不了。"""
        boss = self.accounts['boss/supervision/phone']
        with self.assertRaises(UserError):
            self.Switch.set_cell(af.SIDE_SUPERVISION, af.TIER_BOSS, 'p.inspection_type', af.OP_CREATE, True)
        self._override(boss, 'p.inspection_type', af.OP_CREATE, 'allow')
        self.assertFalse(boss._phone_can('p.inspection_type', af.OP_CREATE))
        staff = self.accounts['staff/supervision']
        self.assertTrue(staff._phone_can('p.inspection_type', af.OP_UNLINK))
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'p.inspection_type', unlink=False)
        self.assertFalse(staff._phone_can('p.inspection_type', af.OP_UNLINK))
        with MockRequest(self.env(user=staff)):
            flags = self.ctrl._inspection_type_flags()
        self.assertEqual(flags, {'can_create': True, 'can_write': True, 'can_unlink': False})

    # ── 使用者 2026-12-10：水位大家都可以查、意見回饋大家都可以增加 ─────────────────
    def test_water_open_to_contractor(self):
        for key in PHONE_OPENED_ACCOUNTS:
            row = self._attempt(lambda k=key: self._cap_water_level(self.accounts[k]))
            self.assertEqual((row['entry'], row['route']), (True, True), f'{key}：水位看得到')
        boss_c = self.accounts['boss/contractor/phone']
        self._switch(af.SIDE_CONTRACTOR, af.TIER_BOSS, 'p.water', read=False)
        off = self._attempt(lambda: self._cap_water_level(boss_c))
        self.assertEqual((off['entry'], off['route']), (False, False), '營造方老闆那格關掉就看不到')
        self.assertTrue(self._attempt(lambda: self._cap_water_level(self.accounts['boss/supervision/phone']))['route'])

    def test_feedback_open_to_everyone(self):
        if TICKET not in self.env.registry:
            self.skipTest('沒裝 construction_helpdesk')
        from odoo.addons.construction_helpdesk.controllers.portal_feedback import HelpdeskPortal
        ctrl = HelpdeskPortal()
        category = self.env['construction.service.category'].search([], limit=1)
        self.assertTrue(category, '前提：有客服類別')
        made = {}
        for key, user in sorted(self.accounts.items()):
            subject = f'PA 意見 {key}'
            status, _value = self._call(user, ctrl.portal_feedback_create, category_id=str(category.id),
                                        subject=subject, description='手機開關表測試')
            ticket = self.env[TICKET].sudo().search([('subject', '=', subject)])
            self.assertEqual(len(ticket), 1, f'{key}：建得了意見回饋（{status}）')
            self.assertEqual(ticket.create_uid, user, f'{key}：單是本人的')
            made[key] = ticket
            self.assertEqual(self._call(user, ctrl.portal_feedback_list)[0], 'render', key)
        for key in PHONE_OPENED_ACCOUNTS:
            user = self.accounts[key]
            mine = self.env[TICKET].with_user(user).search([])
            self.assertEqual(mine, made[key], f'{key}：只看得到自己提的')
        observer_c = self.accounts['observer/contractor']
        self._switch(af.SIDE_CONTRACTOR, af.TIER_OBSERVER, 'p.feedback', create=False)
        self.assertEqual(self._call(observer_c, ctrl.portal_feedback_create, category_id=str(category.id),
                                    subject='PA 關掉後', description='x')[0], 'denied')
        self.assertFalse(self.env[TICKET].sudo().search([('subject', '=', 'PA 關掉後')]))

    def test_phone_entry_not_blocked_by_backend_cell(self):
        """後台、手機分開勾：後台「客服服務」的「增」關掉，手機「意見回饋」開著 → 從手機照樣建得了。"""
        if TICKET not in self.env.registry:
            self.skipTest('沒裝 construction_helpdesk')
        from odoo.addons.construction_helpdesk.controllers.portal_feedback import HelpdeskPortal
        ctrl = HelpdeskPortal()
        staff = self.accounts['staff/supervision']
        category = self.env['construction.service.category'].search([], limit=1)
        self._switch(af.SIDE_SUPERVISION, af.TIER_STAFF, 'b.helpdesk', create=False)
        with self.assertRaises(AccessError):
            self.env[TICKET].with_user(staff).check_access('create')
        self._call(staff, ctrl.portal_feedback_create, category_id=str(category.id), subject='PA 手機進來',
                   description='後台那格關著')
        self.assertEqual(len(self.env[TICKET].sudo().search([('subject', '=', 'PA 手機進來')])), 1)


@tagged('post_install', '-at_install', 'access_switch', 'phone_access')
class TestPhoneAccessHttp(HttpCase, SwitchTools):
    """真的走 HTTP：進路由前的統一入口（ir.http._pre_dispatch）有接上。"""

    PASSWORD = 'PA-http-pass1'

    def test_pre_dispatch_gate(self):
        from .test_role_phone import COMPANY_TYPE_SUPERVISION, make_contractor
        env = self.env
        Switch = env[SWITCH]
        Switch.search([]).unlink()
        Switch._seed_missing()
        co_s = env['res.company'].create({'name': 'PA 監造', 'company_type': COMPANY_TYPE_SUPERVISION})
        co_a = make_contractor(env, 'PA 營造')
        project = env['project.project'].create({
            'name': 'PA 入口測試', 'code': 'PA-H', 'project_type': 'general', 'state': 'construction',
            'company_id': co_s.id, 'contractor_company_ids': [(6, 0, co_a.ids)]})
        viewer = env['res.users'].with_context(no_reset_password=True).create({
            'name': 'pa_http', 'login': 'pa_http', 'password': self.PASSWORD,
            'groups_id': [(6, 0, [env.ref(P_VIEWER).id])], 'company_id': co_s.id,
            'company_ids': [(6, 0, co_s.ids)], **contractor_user_vals(co_a)})
        env['supervision.project.member'].create({'project_id': project.id, 'user_id': viewer.id})
        self.assertEqual(Switch._phone_column(viewer.id), (SIDE_CONTRACTOR, af.TIER_OBSERVER))
        self.authenticate(viewer.login, self.PASSWORD)
        url = f'/construction/{project.id}/daily-logs'
        self.assertEqual(self.url_open(url).status_code, 200, '前提：閱覽者看得到施工日誌清單')
        water = self.url_open(f'/construction/{project.id}/water-level')
        self.assertEqual(water.status_code, 200, '營造方閱覽者看得到水位（使用者 2026-12-10）')
        self._switch(SIDE_CONTRACTOR, af.TIER_OBSERVER, 'p.daily_log', read=False)
        self.assertEqual(self.url_open(url).status_code, 403, '「查」關掉：頁面被擋')
        self.assertEqual(self.url_open(f'/construction/{project.id}/photos/grid').status_code, 200, '別的功能不受影響')
        self.assertNotIn(url + '"', self.url_open(f'/construction/{project.id}/info').text, '底部導航的入口消失')
        self._switch(SIDE_CONTRACTOR, af.TIER_OBSERVER, 'p.daily_log', read=True)
        self.assertEqual(self.url_open(url).status_code, 200, '開回來恢復')
