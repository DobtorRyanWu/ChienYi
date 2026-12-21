# -*- coding: utf-8 -*-
"""產出查核簡報的網頁層（瀏覽器真的會走的那幾條路）。

* 公司員工：按工程表單的按鈕（/web/dataset/call_button）開得了視窗、按「產出並下載」拿得到網址、
  照那個網址（/web/content）下載到的是 pptx，檔名是中文也沒問題。
* 同公司另一位公司員工拿同一個網址：下載不到（產出的檔只有按的人自己拿得到）。
* 營造廠主管（受限帳號）：按鈕那一步就被拒。
"""
import base64
import json
from datetime import date
from urllib.parse import unquote

from odoo.tests import HttpCase, tagged

from odoo.addons.construction_company_dashboard.tests.test_scope_rules import login_as_browser

from .common import make_template, read_back

PASSWORD = 'Brief-http-pass1'
STAFF_GROUP = 'construction_supervision_base.group_company_staff'
CONTRACTOR_MANAGER_GROUP = 'construction_company_dashboard.group_contractor_manager'
WIZARD = 'construction.briefing.export.wizard'
PROJECT_NAME = 'BRIEFH 網頁層工程'
HTTP_OK = 200
PPTX_MAGIC = b'PK'
CALL_BUTTON = '/web/dataset/call_button'
CALL_KW = '/web/dataset/call_kw'
CUTOFF = date(2026, 11, 5)


@tagged('post_install', '-at_install', 'construction_briefing')
class TestBriefingHttp(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        Company = env['res.company']
        cls.co_a = Company.create({'name': 'BRIEFH 營造 A', 'company_type': 'contractor'})
        cls.co_s = Company.create({'name': 'BRIEFH 監造 S', 'company_type': 'supervision'})
        cls.project = env['project.project'].create({
            'name': PROJECT_NAME, 'code': 'BRIEFH-P', 'project_type': 'general', 'state': 'construction',
            'company_id': cls.co_s.id, 'contractor_company_ids': [(6, 0, cls.co_a.ids)],
            'contract_start_date': date(2026, 11, 2), 'contract_end_date': date(2026, 11, 30)})
        cls.template = env['construction.briefing.template'].create({
            'name': 'BRIEFH 底版', 'company_id': cls.co_s.id, 'pptx_filename': 'briefh.pptx',
            'pptx_file': base64.b64encode(make_template())})
        Users = env['res.users'].with_context(no_reset_password=True)

        def user(login, groups, companies, **extra):
            return Users.create(dict({
                'name': login, 'login': login, 'password': PASSWORD,
                'groups_id': [(6, 0, [env.ref(group).id for group in groups])],
                'company_id': cls.co_s.id, 'company_ids': [(6, 0, companies.ids)]}, **extra))

        cls.staff = user('briefh_staff', [STAFF_GROUP], cls.co_s)
        cls.staff_two = user('briefh_staff_two', [STAFF_GROUP], cls.co_s)
        cls.mgr = user('briefh_mgr', [CONTRACTOR_MANAGER_GROUP], cls.co_s | cls.co_a, dash_scope_company_id=cls.co_a.id)

    def _web(self, user, route, model, method, args, kwargs=None):
        """以瀏覽器 session 打 /web/dataset/*；回 ('ok', 結果) 或 ('error', 例外名稱, 訊息)。"""
        login_as_browser(self, user.login, PASSWORD)
        payload = {'jsonrpc': '2.0', 'method': 'call', 'id': 1, 'params': {
            'model': model, 'method': method, 'args': args, 'kwargs': dict(kwargs or {}, context={
                'allowed_company_ids': user.company_ids.ids})}}
        response = self.url_open(route, data=json.dumps(payload), headers={'Content-Type': 'application/json'})
        body = response.json()
        if 'error' in body:
            data = body['error'].get('data', {})
            return 'error', data.get('name', ''), data.get('message', '')
        return 'ok', body.get('result')

    def test_company_staff_clicks_and_downloads(self):
        outcome = self._web(self.staff, CALL_BUTTON, 'project.project', 'action_open_briefing_wizard', [[self.project.id]])
        self.assertEqual(outcome[0], 'ok', outcome)
        self.assertEqual(outcome[1]['res_model'], WIZARD)
        # 視窗存檔（畫面按「產出並下載」時先存再叫按鈕）
        outcome = self._web(self.staff, CALL_KW, WIZARD, 'web_save', [[], {
            'project_id': self.project.id, 'template_id': self.template.id, 'date_to': CUTOFF.isoformat()}],
            {'specification': {}})
        self.assertEqual(outcome[0], 'ok', outcome)
        wizard_id = outcome[1][0]['id']
        outcome = self._web(self.staff, CALL_BUTTON, WIZARD, 'action_export', [[wizard_id]])
        self.assertEqual(outcome[0], 'ok', outcome)
        url = outcome[1]['url']
        self.assertEqual(outcome[1]['type'], 'ir.actions.act_url')

        # 按的人照網址下載：拿到 pptx，檔名帶工程名稱（中文）
        response = self.url_open(url)
        self.assertEqual(response.status_code, HTTP_OK)
        self.assertTrue(response.content.startswith(PPTX_MAGIC))
        disposition = unquote(response.headers.get('Content-Disposition', ''))
        self.assertIn('attachment', disposition)
        self.assertIn('查核簡報_%s_%s.pptx' % (PROJECT_NAME, CUTOFF.strftime('%Y%m%d')), disposition)
        result = read_back(response.content)
        self.assertEqual(result['texts'][0][0], '工程：%s（115年11月5日）' % PROJECT_NAME)

        # 同公司另一位公司員工拿同一個網址：下載不到
        login_as_browser(self, self.staff_two.login, PASSWORD)
        other = self.url_open(url)
        self.assertNotEqual(other.status_code, HTTP_OK, '別人不可以用同一個網址下載')
        self.assertFalse(other.content.startswith(PPTX_MAGIC))
        # 沒登入：也下載不到
        self.logout()
        anonymous = self.url_open(url)
        self.assertFalse(anonymous.content.startswith(PPTX_MAGIC))

    def test_restricted_account_cannot_click(self):
        outcome = self._web(self.mgr, CALL_BUTTON, 'project.project', 'action_open_briefing_wizard', [[self.project.id]])
        self.assertEqual(outcome[0], 'error', outcome)
        self.assertIn('AccessError', outcome[1])
        outcome = self._web(self.mgr, CALL_KW, WIZARD, 'web_save', [[], {
            'project_id': self.project.id, 'template_id': self.template.id, 'date_to': CUTOFF.isoformat()}],
            {'specification': {}})
        self.assertEqual(outcome[0], 'error', outcome)
