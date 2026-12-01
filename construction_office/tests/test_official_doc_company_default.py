# -*- coding: utf-8 -*-
"""公文沒指定所屬公司時歸工程所屬公司（2026-12-01，淞源 m1126-06 文書帳號走查 P1）。

營造廠客戶庫（例 songyuan1）：主公司是我們，工程掛在營造廠公司底下；文書帳號是代操作員，
預設公司＝主公司、允許公司＝主公司＋營造廠。手機新增公文沒帶所屬公司 → 原本歸到主公司，
營造廠自己的人看不到、收文號也另起一組。改成：沒指定時，工程所屬公司在登入者的公司範圍內就歸它。
監造方共用庫（例 jt）工程本來就掛監造公司，結果不變。
"""
from odoo.tests import Form, tagged

from .common import ADMIN_GROUP, BOSS, OfficeCase


@tagged('post_install', '-at_install', 'construction_office')
class TestOfficialDocCompanyDefault(OfficeCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 營造廠客戶庫的樣子：工程掛在營造 A 底下
        cls.p_a = cls.env['project.project'].create({
            'name': 'OFFICE 營造 A 自己的工程', 'code': 'OFFICE-PA', 'project_type': 'general',
            'state': 'construction', 'company_id': cls.co_a.id})
        # 只有營造 B 的工程：文書帳號沒有 B 的權限
        cls.p_b = cls.env['project.project'].create({
            'name': 'OFFICE 營造 B 自己的工程', 'code': 'OFFICE-PB', 'project_type': 'general',
            'state': 'construction', 'company_id': cls.co_b.id})
        # 文書帳號＝代操作員：預設公司 S（主公司）、允許 S＋A（照 songyuan1 的 sy_office）
        cls.clerk = cls._user('office_clerk', ['base.group_user', ADMIN_GROUP], cls.co_s, cls.co_s | cls.co_a)
        # 營造 A 自己的後台帳號：只有 A
        cls.a_staff = cls._user('office_a_staff', ['base.group_user', ADMIN_GROUP], cls.co_a)

    def _mobile_create(self, project, **vals):
        """照手機新增公文的寫法：以本人身分 sudo 建立、不帶所屬公司。"""
        values = {'subject': '手機收文', 'project_id': project.id}
        values.update(vals)
        return self.Doc.with_user(self.clerk).sudo().create(values)

    def test_mobile_create_goes_to_project_company_and_its_own_people_see_it(self):
        doc = self._mobile_create(self.p_a)
        self.assertEqual(doc.company_id, self.co_a)
        self.assertEqual(self._visible(self.a_staff, doc), doc, '營造 A 自己的人要看得到文書在手機建的公文')
        # 收文號用營造 A 那一條序號（和在 A 底下明確建的連號）
        backend = self.Doc.with_user(self.clerk).sudo().create({
            'subject': '後台收文', 'project_id': self.p_a.id, 'company_id': self.co_a.id})
        self.assertEqual(int(backend.register_no), int(doc.register_no) + 1)

    def test_project_company_outside_user_companies_keeps_default(self):
        doc = self._mobile_create(self.p_b)
        self.assertEqual(doc.company_id, self.co_s, '登入者沒有工程所屬公司的權限：照原本的預設公司')

    def test_explicit_company_is_kept(self):
        doc = self._mobile_create(self.p_a, company_id=self.co_s.id)
        self.assertEqual(doc.company_id, self.co_s)

    def test_supervision_shared_db_unchanged(self):
        """監造方共用庫：工程掛監造公司 S，後台人員允許 S＋A，結果照舊是 S。"""
        doc = self.Doc.with_user(self.staff).sudo().create({'subject': '共用庫收文', 'project_id': self.p1.id})
        self.assertEqual(doc.company_id, self.co_s)

    def test_portal_supervision_account_keeps_own_company(self):
        """2026-12-01 審查 #2：監造方前台帳號（允許公司含營造 A）在掛營造 A 的工程上新增公文，
        要歸監造方自己的公司、自己看得到；不能被歸給營造 A。"""
        boss = self._user('office_sup_boss_pa', [BOSS], self.co_s, self.co_s | self.co_a,
                          supervision=True, member_of=self.p_a)
        doc = self.Doc.with_user(boss).sudo().create({'subject': '監造方前台建的', 'project_id': self.p_a.id})
        self.assertEqual(doc.company_id, self.co_s)
        self.assertEqual(self._visible(boss, doc), doc)

    def test_backend_form_new_doc_takes_project_company(self):
        form = Form(self.Doc.with_user(self.clerk).with_context(allowed_company_ids=[self.co_s.id, self.co_a.id]))
        form.subject = '後台新增'
        self.assertEqual(form.company_id, self.co_s)
        form.project_id = self.p_a
        self.assertEqual(form.company_id, self.co_a)
        doc = form.save()
        self.assertEqual(doc.company_id, self.co_a)

    def test_backend_form_inactive_company_not_switched(self):
        """後台只開了主公司（沒勾營造 A）：不換成 A，免得存檔時讀不到自己建的單。"""
        form = Form(self.Doc.with_user(self.staff).with_context(allowed_company_ids=[self.co_s.id]))
        form.subject = '只開主公司'
        form.project_id = self.p1
        self.assertEqual(form.company_id, self.co_s)

    def test_changing_project_on_existing_doc_keeps_company(self):
        doc = self._doc('已存在', self.co_s, self.p1)
        form = Form(doc.with_user(self.clerk).with_context(allowed_company_ids=[self.co_s.id, self.co_a.id]))
        form.project_id = self.p_a
        form.save()
        self.assertEqual(doc.company_id, self.co_s, '已存在的公文換工程不改所屬公司（會重編收發文號）')
