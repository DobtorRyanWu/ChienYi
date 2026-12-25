# -*- coding: utf-8 -*-
"""照片依日期掛到施工日誌 × 營造廠歸屬（2026-12-25，反重力第三次驗收）。

修前：精靈只比對工程與拍攝日期。共用工程上 A 營造廠的照片會被掛到 B 營造廠（或還沒歸屬）的日誌，
歸屬跟著日誌被改掉；「整批取消」只解除連結，歸屬回不來——B 看得到 A 的照片、A 自己反而看不到。
"""
from datetime import date

from odoo.tests import tagged

from odoo.addons.construction_daily_log.models.daily_log_sheet import DAILY_LOG_IMPORT_ALLOW_SAME_DAY

from .test_scope_rules import DashScopeCase

DAY_BOTH = date(2026, 3, 2)         # A、B 各一張日誌，只有 B 那張寫了摘要（修前：三張照片全掛到 B）
DAY_ONLY_B = date(2026, 3, 3)       # 只有 B 的日誌
DAY_BLANK_LOG = date(2026, 3, 4)    # 只有一張還沒歸屬的日誌
DAY_TWO_A = date(2026, 3, 5)        # A 兩張（一張有摘要）＋ B 一張（有摘要）
DAY_SINGLE = date(2026, 3, 6)       # 只有一家營造廠的工程


@tagged('post_install', '-at_install', 'construction_company_dashboard')
class TestPhotoAttachAttribution(DashScopeCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # 共用資料在這些工程上本來就各有幾張照片：先封存，下面的張數才只算這裡建的
        cls.env['supervision.photo'].search([('project_id', 'in', cls.projects.ids)]).active = False

    def _log(self, project, day, company, **vals):
        return self.env['daily.log.sheet'].with_context(**{DAILY_LOG_IMPORT_ALLOW_SAME_DAY: True}).create(dict({
            'supervision_project_id': project.id, 'employee_id': self.employee.id, 'log_date': day,
            'contractor_company_id': company.id if company else False}, **vals)).with_context({})

    def _photo(self, project, day, company):
        Photo = self.env['supervision.photo']
        att = self.env['ir.attachment'].create({'name': 'p.jpg', 'raw': b'x', 'mimetype': 'image/jpeg'})
        photo = Photo.create({
            'project_id': project.id, 'attachment_id': att.id, 'shot_at': Photo._shot_at_from_local_date(day),
            'contractor_company_id': company.id if company else False})
        self.assertEqual((photo.shot_date, photo.contractor_company_id), (day, company or self.env['res.company']))
        return photo

    def _wizard(self, project):
        return self.env['daily.log.photo.attach.wizard'].create({'project_id': project.id})

    def test_shared_project_each_photo_goes_to_its_own_contractor_log(self):
        """共用工程同一天 A、B 各一張日誌：A 的照片掛 A 的、B 的掛 B 的；還沒歸屬的不替它猜。掛上、取消後歸屬都不變。"""
        log_a = self._log(self.p_shared, DAY_BOTH, self.co_a)
        log_b = self._log(self.p_shared, DAY_BOTH, self.co_b, work_summary='乙營造廠寫的')
        photo_a = self._photo(self.p_shared, DAY_BOTH, self.co_a)
        photo_b = self._photo(self.p_shared, DAY_BOTH, self.co_b)
        photo_blank = self._photo(self.p_shared, DAY_BOTH, False)
        wizard = self._wizard(self.p_shared)
        self.assertEqual((wizard.attach_photo_count, wizard.attach_log_count, wizard.skipped_photo_count), (2, 2, 1))
        self.assertIn('還沒標是哪一家的', str(wizard.skipped_html))
        wizard.action_attach()
        self.assertEqual((photo_a.daily_log_id, photo_b.daily_log_id), (log_a, log_b), 'A 的照片不能掛到 B 的日誌')
        self.assertFalse(photo_blank.daily_log_id, '還沒歸屬的照片不能掛到某一家的日誌')
        self.env.flush_all()
        self.assertEqual((photo_a.contractor_company_id, photo_b.contractor_company_id), (self.co_a, self.co_b))
        self.assertFalse(photo_blank.contractor_company_id)
        self._wizard(self.p_shared).action_detach()
        self.env.flush_all()
        self.assertFalse((photo_a | photo_b).daily_log_id)
        self.assertEqual((photo_a.contractor_company_id, photo_b.contractor_company_id), (self.co_a, self.co_b),
                         '整批取消後歸屬要跟掛之前一樣')
        self.assertFalse(photo_blank.contractor_company_id)

    def test_photo_is_not_attached_to_another_contractor_log(self):
        """當天只有 B 的日誌：A 的照片不掛（修前：當天只有一張就直接掛，照片變成 B 的）。"""
        self._log(self.p_shared, DAY_ONLY_B, self.co_b)
        photo_a = self._photo(self.p_shared, DAY_ONLY_B, self.co_a)
        wizard = self._wizard(self.p_shared)
        self.assertEqual((wizard.attach_photo_count, wizard.skipped_photo_count), (0, 1))
        html = str(wizard.skipped_html)
        self.assertIn(self.co_a.name, html)
        self.assertIn('沒有這家營造廠的日誌', html)
        self.assertFalse(photo_a.daily_log_id)
        self.assertEqual(photo_a.contractor_company_id, self.co_a)

    def test_attributed_photo_is_not_attached_to_a_blank_log(self):
        """當天只有一張還沒歸屬的日誌：A 的照片不掛（修前：掛上去歸屬被清空，A 看不到自己的照片）；還沒歸屬的照片照掛。"""
        log_blank = self._log(self.p_shared, DAY_BLANK_LOG, False)
        self.assertFalse(log_blank.contractor_company_id, '前提：日誌還沒歸屬')
        photo_a = self._photo(self.p_shared, DAY_BLANK_LOG, self.co_a)
        photo_blank = self._photo(self.p_shared, DAY_BLANK_LOG, False)
        self._wizard(self.p_shared).action_attach()
        self.env.flush_all()
        self.assertFalse(photo_a.daily_log_id)
        self.assertEqual(photo_a.contractor_company_id, self.co_a)
        self.assertEqual(photo_blank.daily_log_id, log_blank)
        self.assertFalse(photo_blank.contractor_company_id)

    def test_same_contractor_logs_still_use_the_summary_rule(self):
        """A 當天兩張日誌（一張有摘要）、B 一張（也有摘要）：A 的照片只在 A 的兩張裡挑，B 那張不會害它分不出來。"""
        other = self.env['hr.employee'].create({'name': 'DASH 填表人二', 'company_id': self.co_s.id})
        log_a = self._log(self.p_shared, DAY_TWO_A, self.co_a, work_summary='甲營造廠寫的')
        self._log(self.p_shared, DAY_TWO_A, self.co_a, employee_id=other.id)
        self._log(self.p_shared, DAY_TWO_A, self.co_b, employee_id=other.id, work_summary='乙營造廠寫的')
        photo_a = self._photo(self.p_shared, DAY_TWO_A, self.co_a)
        self._wizard(self.p_shared).action_attach()
        self.assertEqual(photo_a.daily_log_id, log_a)

    def test_single_contractor_project_keeps_working(self):
        """只有一家營造廠的工程：還沒歸屬的舊照片照舊掛得上；跟已歸屬的照片掛到同一張日誌時只算一張日誌。"""
        log = self._log(self.p_a, DAY_SINGLE, self.co_a)
        photo_a = self._photo(self.p_a, DAY_SINGLE, self.co_a)
        photo_blank = self._photo(self.p_a, DAY_SINGLE, False)
        wizard = self._wizard(self.p_a)
        self.assertEqual((wizard.attach_photo_count, wizard.attach_log_count, wizard.skipped_photo_count), (2, 1, 0))
        wizard.action_attach()
        self.assertEqual((photo_a | photo_blank).daily_log_id, log)
