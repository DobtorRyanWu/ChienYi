# -*- coding: utf-8 -*-
"""手機送審頁（2026-12-01 淞源 m1126-06 文書帳號走查 P4）。

走查：首頁「期限待辦」的材料送審列點了沒反應，手機也沒有送審頁。改成：
* 期限待辦的材料送審、送審管制連到手機送審頁的那一筆（錨點）；
* 送審頁以本人身分列出這個工程的材料送審與送審管制（唯讀），別人的工程讀不到；
* 抽屜選單讀得到才出「送審」入口。
真實前台帳號跑真實路由，模板實際渲染成 HTML。期望值依夾具寫死。
"""
from datetime import timedelta

from odoo.addons.website.tools import MockRequest
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_portal.controllers.portal import ConstructionPortal
from odoo.addons.construction_portal.tests.dash_fixtures import (
    contractor_project_vals, contractor_user_vals, make_contractor)
from odoo.addons.construction_supervision_base.utils.local_date import LOCAL_TZ_NAME, local_today

FIELD = 'construction_supervision_base.group_portal_user'
REVIEW_MODEL = 'supervision.review.application'   # construction_review（選裝）
PLAN_MODEL = 'supervision.plan.control'           # 同上


@tagged('post_install', '-at_install', 'construction_portal')
class TestPortalReviewPage(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        if REVIEW_MODEL not in env or PLAN_MODEL not in env:
            return
        cls.ctrl = ConstructionPortal()
        cls.contractor = make_contractor(env, '送審頁測試營造')

        def project(code):
            return env['project.project'].create({
                'name': code, 'code': code, 'project_type': 'general', 'state': 'construction',
                'company_id': env.company.id, **contractor_project_vals(cls.contractor)})
        cls.project = project('PM-REVIEWPAGE')
        cls.other_project = project('PM-REVIEWPAGE2')
        # 時區要給：送審的「逾期幾天」是照登入者的時區算今天（construction_review 用 context_today），
        # 沒設時區會退回 UTC，台灣 00:00–07:59 跑這支測試就會少一天（2026-12-24 01:04 實際失敗過）。
        cls.worker = env['res.users'].create({
            'name': 'reviewpage_worker', 'login': 'reviewpage_worker', 'tz': LOCAL_TZ_NAME,
            'groups_id': [(6, 0, [env.ref(FIELD).id])], **contractor_user_vals(cls.contractor)})
        env['supervision.project.member'].create({'project_id': cls.project.id, 'user_id': cls.worker.id})
        cls.plain = env['res.users'].with_context(no_reset_password=True).create({
            'name': 'reviewpage_plain', 'login': 'reviewpage_plain',
            'groups_id': [(6, 0, [env.ref('base.group_user').id])]})
        today = local_today()
        Review = env[REVIEW_MODEL]
        cls.late_review = Review.create({
            'name': '鋼筋送審', 'no': 'R-01', 'project_id': cls.project.id,
            'expected_review_date': today - timedelta(days=3)})
        cls.passed_review = Review.create({
            'name': '混凝土送審', 'project_id': cls.project.id, 'expected_review_date': today - timedelta(days=10),
            'review_date': today - timedelta(days=9), 'final_review_result': 'pass',
            'final_review_date': today - timedelta(days=5)})
        cls.their_review = Review.create({
            'name': '別的工程的送審', 'project_id': cls.other_project.id,
            'expected_review_date': today - timedelta(days=3)})
        cls.late_plan = env[PLAN_MODEL].create({
            'name': '品質計畫書', 'item_no': '1', 'project_id': cls.project.id,
            'deadline_date': today - timedelta(days=2)})

    def setUp(self):
        super().setUp()
        if REVIEW_MODEL not in self.env or PLAN_MODEL not in self.env:
            self.skipTest('construction_review 沒裝')

    def _drive(self, user, method, *args):
        """user 跑真實路由。回傳 (values, html)；路由回 redirect 時 values 為 None、html 為 Location。"""
        self.env.flush_all()
        self.env.invalidate_all()
        env = self.env(user=user)
        seen = {}
        with MockRequest(env) as req:
            req.httprequest.files.getlist.return_value = []
            req.httprequest.args = {}
            req.params = {}
            req.render = lambda tpl, vals=None, **k: seen.update(tpl=tpl, vals=vals) or '<render>'
            res = method(*args)
            if 'tpl' not in seen:
                return None, res.headers.get('Location', '')
            html = env['ir.ui.view']._render_template(seen['tpl'], dict(seen['vals']))
        return seen['vals'], html.decode() if isinstance(html, bytes) else html

    def test_deadline_rows_link_to_the_record_on_review_page(self):
        """修前：這兩類的 url 是 False（手機首頁那一列點了沒反應）。"""
        data = self.env['project.project'].with_user(self.worker)._cy_deadline_data(projects=self.project)
        urls = {(item['model'], item['res_id']): item['url'] for item in data['items']}
        page = f'/construction/{self.project.id}/reviews'
        self.assertEqual(urls, {
            (REVIEW_MODEL, self.late_review.id): f'{page}#review-{self.late_review.id}',
            (PLAN_MODEL, self.late_plan.id): f'{page}#plan-{self.late_plan.id}',
        })

    def test_page_lists_own_project_reviews_with_anchors(self):
        values, html = self._drive(self.worker, self.ctrl.portal_construction_reviews, self.project.id)
        self.assertEqual([(s['key'], s['total'], s['records'].ids) for s in values['sections']], [
            ('review_application', 2, [self.passed_review.id, self.late_review.id]),
            ('plan_control', 1, [self.late_plan.id]),
        ])
        # 期限待辦連過來的錨點都在頁面上
        self.assertIn(f'id="review-{self.late_review.id}"', html)
        self.assertIn(f'id="plan-{self.late_plan.id}"', html)
        self.assertIn('R-01 鋼筋送審', html)
        self.assertIn('逾期 3 天', html)
        self.assertIn('逾期 2 天', html)
        self.assertIn('審查結果 合格', html)
        self.assertIn('未送審', html)
        self.assertNotIn('別的工程的送審', html)
        # 抽屜有入口
        self.assertIn(f'href="/construction/{self.project.id}/reviews"', html)

    def test_project_not_visible_redirects_home(self):
        values, location = self._drive(self.worker, self.ctrl.portal_construction_reviews, self.other_project.id)
        self.assertIsNone(values)
        self.assertEqual(location, '/my')

    def test_sections_follow_read_access(self):
        """讀不到送審的帳號：一段都沒有（抽屜不出入口、送審頁寫沒有權限）。"""
        Project = self.env['project.project']
        self.assertEqual([s['key'] for s in Project.with_user(self.worker)._cy_review_page_sections()],
                         ['review_application', 'plan_control'])
        self.assertFalse(self.env[REVIEW_MODEL].with_user(self.plain).has_access('read'), '前提：這個帳號讀不到送審')
        self.assertEqual(Project.with_user(self.plain)._cy_review_page_sections(), [])
