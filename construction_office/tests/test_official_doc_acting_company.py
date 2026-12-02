# -*- coding: utf-8 -*-
"""帳號的「代操作公司」決定公文歸哪家公司（2026-12-02，淞源文書帳號，待辦 c-20261202-23）。

拓樸照正式站 songyuan1：主公司是我們；工程掛在**監造公司**底下，營造廠只在工程的營造廠清單上；
文書帳號＝代操作員，主要公司＝主公司，允許公司＝主公司＋營造廠＋兩家監造。
（test_official_doc_company_default.py 的工程是掛在營造廠底下，和正式站不一樣，所以那邊測不到這個問題。）

手機新增用真的 HTTP 請求打（登入、帶 csrf、走真的路由）：手機請求沒有公司選單，可用公司＝帳號全部的允許公司
（dev 與正式站都沒裝 website；2026-12-02 唯讀查過 songyuan1）。
"""
from odoo import http
from odoo.exceptions import ValidationError
from odoo.tests import Form, HttpCase, tagged

from .common import BOSS, DOC_MODEL

OPERATOR_GROUP = 'construction_supervision_base.group_operator'
PASSWORD = 'Acting#Clerk-20261202'
PREFIX = 'ZZ工'


@tagged('post_install', '-at_install', 'construction_office')
class TestOfficialDocActingCompany(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        Company = env['res.company']
        cls.co_m = env.ref('base.main_company')        # 主公司（正式站的文書帳號主要公司就是它）
        cls.co_c = Company.create({'name': 'ACT 營造廠', 'company_type': 'contractor', 'official_doc_prefix': PREFIX})
        cls.co_s1 = Company.create({'name': 'ACT 監造一', 'company_type': 'supervision'})
        cls.co_s2 = Company.create({'name': 'ACT 監造二', 'company_type': 'supervision'})
        cls.all_companies = cls.co_m | cls.co_c | cls.co_s1 | cls.co_s2
        Project = env['project.project']
        cls.p1 = Project.create({
            'name': 'ACT 工程一', 'code': 'ACT-P1', 'project_type': 'general', 'state': 'construction',
            'company_id': cls.co_s1.id, 'contractor_company_ids': [(6, 0, cls.co_c.ids)]})
        cls.p2 = Project.create({
            'name': 'ACT 工程二', 'code': 'ACT-P2', 'project_type': 'general', 'state': 'construction',
            'company_id': cls.co_s2.id, 'contractor_company_ids': [(6, 0, cls.co_c.ids)]})
        Users = env['res.users'].with_context(no_reset_password=True)
        # 文書帳號：代操作員、主要公司＝主公司、允許公司四家（照 songyuan1 的 sy_office）
        cls.clerk = Users.create({
            'name': 'ACT 文書', 'login': 'act_clerk', 'password': PASSWORD,
            'company_id': cls.co_m.id, 'company_ids': [(6, 0, cls.all_companies.ids)],
            'groups_id': [(6, 0, [env.ref('base.group_user').id, env.ref(OPERATOR_GROUP).id])]})
        # 營造廠自己的前台老闆（營造方）：要看得到文書替營造廠登的公文
        cls.c_boss = Users.create({
            'name': 'ACT 營造老闆', 'login': 'act_c_boss',
            'company_id': cls.co_s1.id, 'company_ids': [(6, 0, (cls.co_c | cls.co_s1 | cls.co_s2).ids)],
            'groups_id': [(6, 0, [env.ref(BOSS).id])],
            'is_contractor_org': True, 'dash_scope_company_id': cls.co_c.id})
        cls.Doc = env[DOC_MODEL]

    # ── 共用 ──────────────────────────────────────────────────────────────
    def _mobile_post(self, project, subject, **form):
        """文書用真的 HTTP 請求送手機「新增公文」表單，回傳建出來的公文（沒建出來回空）。"""
        self.authenticate(self.clerk.login, PASSWORD)
        data = dict({'subject': subject, 'csrf_token': http.Request.csrf_token(self)}, **form)
        response = self.url_open('/construction/%d/official-doc/create' % project.id, data=data, allow_redirects=False)
        self.env.invalidate_all()
        doc = self.Doc.search([('subject', '=', subject)])
        return response, doc

    def _backend(self, companies):
        return self.Doc.with_user(self.clerk).with_context(allowed_company_ids=companies.ids)

    def _readable(self, user, doc, companies=None):
        model = self.Doc.with_user(user)
        if companies:
            model = model.with_context(allowed_company_ids=companies.ids)
        return model.search([('id', '=', doc.id)])

    # ── 沒設代操作公司：和原本一樣 ────────────────────────────────────────
    def test_without_acting_company_backend_keeps_project_company(self):
        """沒設：後台新增照舊歸工程所屬公司（監造方共用庫 jt／th／hj 的代操帳號就是這樣）。"""
        form = Form(self._backend(self.all_companies))
        form.subject = '沒設代操作公司'
        self.assertEqual(form.company_id, self.co_m)
        form.project_id = self.p1
        self.assertEqual(form.company_id, self.co_s1)
        self.assertEqual(form.save().company_id, self.co_s1)

    def test_without_acting_company_mobile_keeps_project_company(self):
        """沒設：手機新增照舊歸工程所屬公司（＝正式站 songyuan1 現在的結果：歸監造公司、不帶營造廠的代字）。"""
        response, doc = self._mobile_post(self.p1, '沒設－手機發文', direction='outgoing')
        self.assertEqual(response.status_code, 303, response.headers.get('Location'))
        self.assertEqual(len(doc), 1)
        self.assertEqual(doc.company_id, self.co_s1)
        self.assertFalse((doc.doc_number or '').startswith(PREFIX))

    # ── 設了代操作公司 ────────────────────────────────────────────────────
    def test_mobile_create_goes_to_acting_company(self):
        """設了：手機新增歸營造廠、發文帶營造廠的代字、營造廠自己的人看得到，文書自己在手機也打得開。"""
        self.clerk.office_acting_company_id = self.co_c
        response, doc = self._mobile_post(self.p1, '設了－手機發文', direction='outgoing')
        self.assertEqual(response.status_code, 303, response.headers.get('Location'))
        self.assertEqual(len(doc), 1)
        self.assertEqual(doc.company_id, self.co_c, '手機新增的公文要歸代操作公司')
        self.assertTrue((doc.doc_number or '').startswith(PREFIX + '字第'), doc.doc_number)
        self.assertEqual(self._readable(self.c_boss, doc), doc, '營造廠自己的人要看得到')
        # 建完會導到詳情頁：文書自己要打得開、列表上也要有
        location = response.headers['Location']
        self.assertIn('/official-doc/%d' % doc.id, location)
        detail = self.url_open(location, allow_redirects=False)
        self.assertEqual(detail.status_code, 200, detail.headers.get('Location'))
        self.assertIn('設了－手機發文', detail.text)
        listing = self.url_open('/construction/%d/official-docs' % self.p1.id)
        self.assertIn('設了－手機發文', listing.text)

    def test_mobile_create_on_other_supervisor_project_same_company(self):
        """兩個工程掛在不同監造公司，設了之後都歸同一家營造廠、發文號連號。"""
        self.clerk.office_acting_company_id = self.co_c
        first = self._mobile_post(self.p1, '工程一發文', direction='outgoing')[1]
        second = self._mobile_post(self.p2, '工程二發文', direction='outgoing')[1]
        self.assertEqual((first.company_id, second.company_id), (self.co_c, self.co_c))
        self.assertEqual(int(second.register_no), int(first.register_no) + 1)

    def test_backend_form_defaults_to_acting_company(self):
        """設了、後台四家都勾：一開新增就是營造廠，選了工程也不會被換成監造公司。"""
        self.clerk.office_acting_company_id = self.co_c
        form = Form(self._backend(self.all_companies))
        form.subject = '設了－後台新增'
        self.assertEqual(form.company_id, self.co_c)
        form.project_id = self.p1
        self.assertEqual(form.company_id, self.co_c)
        doc = form.save()
        self.assertEqual(doc.company_id, self.co_c)
        self.assertEqual(self._readable(self.clerk, doc, self.all_companies), doc)

    def test_backend_acting_company_not_ticked_is_not_used(self):
        """設了、但後台這次沒勾營造廠：不歸它（歸了存檔後自己讀不到），照原本的規則。"""
        self.clerk.office_acting_company_id = self.co_c
        form = Form(self._backend(self.co_m | self.co_s1))
        form.subject = '沒勾營造廠'
        self.assertEqual(form.company_id, self.co_m)
        form.project_id = self.p1
        self.assertEqual(form.company_id, self.co_s1)

    def test_explicit_company_is_kept(self):
        """設了：明確指定所屬公司的照指定。"""
        self.clerk.office_acting_company_id = self.co_c
        doc = self._backend(self.all_companies).create({
            'subject': '指定監造一', 'project_id': self.p1.id, 'company_id': self.co_s1.id})
        self.assertEqual(doc.company_id, self.co_s1)

    def test_backend_can_still_edit_after_setting(self):
        """設了之後她仍是代操作員：後台改得動資料（補範圍公司那條路會整個唯讀，2026-12-02 實測）。"""
        self.clerk.office_acting_company_id = self.co_c
        self.assertFalse(self.clerk._dash_is_contractor_side())
        project = self.env['project.project'].with_user(self.clerk).with_context(
            allowed_company_ids=self.all_companies.ids).browse(self.p1.id)
        project.write({'description': '代操作員改得動'})
        self.assertEqual(self._backend(self.all_companies).search_count([]), self.Doc.search_count(
            [('company_id', 'in', self.all_companies.ids)]))

    # ── 欄位本身 ──────────────────────────────────────────────────────────
    def test_acting_company_must_be_allowed_company(self):
        outsider = self.env['res.company'].create({'name': 'ACT 不相干的公司', 'company_type': 'contractor'})
        with self.assertRaises(ValidationError):
            self.clerk.office_acting_company_id = outsider

    def test_acting_company_removed_from_allowed_falls_back(self):
        """設了之後那家公司被移出允許公司：不擋那次修改（允許公司有自動重算的流程），行為退回沒設的樣子。"""
        self.clerk.office_acting_company_id = self.co_c
        self.clerk.company_ids = [(3, self.co_c.id)]
        self.assertFalse(self.clerk._office_acting_company())
        doc = self._backend(self.co_m | self.co_s1 | self.co_s2).create({'subject': '移出之後', 'project_id': self.p1.id})
        self.assertEqual(doc.company_id, self.co_s1)

    def test_portal_account_ignores_acting_company(self):
        """前台帳號不看這一欄（它是某一方的人，照原本的預設公司）。"""
        portal_boss = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'ACT 監造前台', 'login': 'act_sup_boss', 'company_id': self.co_s1.id,
            'company_ids': [(6, 0, (self.co_s1 | self.co_c).ids)], 'groups_id': [(6, 0, [self.env.ref(BOSS).id])],
            'is_supervision_org': True, 'office_acting_company_id': self.co_c.id})
        self.assertFalse(portal_boss._office_acting_company())
        doc = self.Doc.with_user(portal_boss).sudo().create({'subject': '監造前台建的', 'project_id': self.p1.id})
        self.assertEqual(doc.company_id, self.co_s1)
