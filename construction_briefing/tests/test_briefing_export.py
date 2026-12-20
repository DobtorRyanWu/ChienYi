# -*- coding: utf-8 -*-
"""產出查核簡報（精靈 → pptx）：用儀表板測試的夾具工程 PA，把產出的檔讀回來比數字。

鎖住三件事：
1. 簡報上的數字就是系統那一份（工期 4／21 剩 17、進度預定 12 實際 5 落後 7 與儀表板同一份；送審表列數＝申請筆數；
   缺失圓餅＝各類件數）。
2. 只有工程管理者（系統管理員）能用；代操作員、公司員工、後台一般使用者叫不到。
3. 底版分公司：別家公司的底版選不到、硬塞也不出檔。
"""
import base64
from datetime import date

from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.construction_company_dashboard.tests.test_dashboard_indicators import (
    FOUND_DATE, FROZEN_NOW, SUPERVISOR_ADMIN, TODAY, DashIndicatorCase,
)

from .common import break_package, make_template, read_back

OPERATOR_GROUP = 'construction_supervision_base.group_operator'
MANAGER_GROUP = 'construction_supervision_base.group_engineering_manager'    # 工程管理者＝代操作員＋系統管理員
STAFF_GROUP = 'construction_supervision_base.group_company_staff'
ROWS_PER_SLIDE = 3
PPTX_FILL_LOGGER = 'odoo.addons.construction_briefing.utils.pptx_fill'
REVIEW_COUNT = 5
# PA 夾具的缺失都是 workmanship（施工）共 6 筆，這裡再加職安 2、環境 1、截止日之後才發現的職安 1（不算）
EXPECTED_DEFECTS = (['職安', '環境', '施工'], [2.0, 1.0, 6.0])
EXPECTED_DEFECT_TOTAL = 9
EXPECTED_DEFECT_CLOSED = 1
AFTER_CUTOFF = date(2026, 11, 20)


@tagged('post_install', '-at_install', 'construction_briefing')
class TestBriefingExport(DashIndicatorCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.operator = cls._user('brief_operator', [OPERATOR_GROUP], cls.co_s)
        cls.manager = cls._user('brief_manager', [MANAGER_GROUP], cls.co_s)
        # 兩家公司都能切換的工程管理者：看得到別家公司的底版，但拿它產這個工程的簡報要被擋
        cls.multi = cls._user('brief_multi', [MANAGER_GROUP], cls.co_s, cls.co_s | cls.co_a)
        cls.staff = cls._user('brief_staff', [STAFF_GROUP], cls.co_s)
        cls.template = cls.env['construction.briefing.template'].create({
            'name': 'BRIEF 底版', 'company_id': cls.co_s.id, 'pptx_filename': 'brief.pptx',
            'pptx_file': base64.b64encode(make_template(three_d=True, body_rows=ROWS_PER_SLIDE))})
        Application = cls.env['supervision.review.application']
        for number in range(1, REVIEW_COUNT + 1):
            Application.create({
                'project_id': cls.pa.id, 'name': 'BRIEF 材料 %d' % number,
                'expected_review_date': date(2026, 10, number),
                # 1、2 已送且合格；3 已送、條件式通過；4 截止日之後才送；5 還沒送
                'review_date': {1: date(2026, 10, 5), 2: date(2026, 10, 6), 3: date(2026, 10, 7),
                                4: AFTER_CUTOFF}.get(number),
                'final_review_date': {1: date(2026, 10, 8), 2: date(2026, 10, 9), 3: date(2026, 10, 10)}.get(number),
                'final_review_result': {1: 'pass', 2: 'pass', 3: 'conditional'}.get(number),
            })
        safety = {'check_type': 'safety_env', 'defect_category': 'safety'}
        cls._defect(cls.pa, 'notified', extra=safety)
        cls._defect(cls.pa, 'notified', extra=safety)
        cls._defect(cls.pa, 'notified', extra={'check_type': 'safety_env', 'defect_category': 'environment'})
        cls._defect(cls.pa, 'notified', extra=dict(safety, found_date=AFTER_CUTOFF, notification_date=AFTER_CUTOFF))

    def _wizard(self, user, project=None, template=None):
        self.env.invalidate_all()
        return self.env['construction.briefing.export.wizard'].with_user(user).create({
            'project_id': (project or self.pa).id, 'template_id': (template or self.template).id, 'date_to': TODAY})

    def _export(self, user, **kwargs):
        action = self._wizard(user, **kwargs).action_export()
        self.assertEqual(action['type'], 'ir.actions.act_url')
        attachment_id = int(action['url'].split('/web/content/')[1].split('?')[0])
        return self.env['ir.attachment'].browse(attachment_id)

    @freeze_time(FROZEN_NOW)
    def test_exported_numbers_are_the_system_numbers(self):
        attachment = self._export(self.manager)
        self.assertTrue(attachment.name.endswith('_20261105.pptx'))
        self.assertEqual((attachment.res_model, attachment.res_id), ('project.project', self.pa.id))
        result = read_back(attachment.raw)
        # 文字：工程名稱照原樣（夾具的名稱故意放了 <script> 與引號）、截止日民國寫法
        self.assertEqual(result['texts'][0][0], '工程：%s（115年11月5日）' % self.pa.name)
        # 工期、進度：與儀表板同一份（PA：第 4／21 工作天剩 17；預定 12、實際 5、落後 7）
        pa = self._as(self.manager, self.pa)
        self.assertEqual((pa.dash_workday_elapsed, pa.dash_workday_total, pa.dash_workday_remaining), (4, 21, 17))
        self.assertEqual(
            result['texts'][0][1],
            '工期 第 4／21 工作天，剩 17 工作天；進度 預定 %.1f%%　實際 %.1f%%　落後 %.1f%%；缺失 %d 件、已結案 %d 件' % (
                pa.dash_progress_planned, pa.dash_progress_actual, -pa.dash_progress_variance,
                EXPECTED_DEFECT_TOTAL, EXPECTED_DEFECT_CLOSED))
        # 表：5 筆、一張 3 筆 → 兩張；列數＝申請筆數、照預定送審日期排
        body = [row for table in result['tables'] for row in table[1:]]
        self.assertEqual(len(result['tables']), 2)
        self.assertEqual([row[1] for row in body], ['BRIEF 材料 %d' % number for number in range(1, REVIEW_COUNT + 1)])
        self.assertEqual([row[0] for row in body], ['1', '2', '3', '4', '5'])
        self.assertEqual([row[2] for row in body], ['合格', '合格', '條件通過', '', ''])
        self.assertEqual(result['texts'][1][0], '送審表（第 1／2 張）應送 5 項')
        # 圖：缺失依類別；截止日之後才發現的那一筆不算。底版的立體圓餅還是立體圓餅
        self.assertEqual(result['chart'], EXPECTED_DEFECTS)
        self.assertTrue(result['pie3d'])
        self.assertEqual(result['slides'], 4)

    @freeze_time(FROZEN_NOW)
    def test_review_counts_respect_cutoff(self):
        data = self._as(self.manager, self.pa)._briefing_data(TODAY)
        self.assertEqual((data['values']['review.total'], data['values']['review.submitted'],
                          data['values']['review.approved']), ('5', '3', '3'))
        later = self._as(self.manager, self.pa)._briefing_data(AFTER_CUTOFF)
        self.assertEqual(later['values']['review.submitted'], '4', '截止日往後移，11-20 才送的那一筆就算已送')
        self.assertEqual(later['values']['defect.safety'], '3', '截止日往後移，11-20 才發現的職安缺失就算進來')
        self.assertEqual(data['values']['defect.safety'], '2')

    @freeze_time(FROZEN_NOW)
    def test_reexport_replaces_previous_file_only(self):
        """同一天再產一次：上一次產出的那一份換掉，不累積；使用者自己傳到工程上的同名檔不動。"""
        first = self._export(self.manager)
        mine = self.env['ir.attachment'].create({
            'name': first.name, 'raw': b'user file', 'res_model': 'project.project', 'res_id': self.pa.id})
        second = self._export(self.manager)
        self.assertFalse(first.exists())
        self.assertTrue(second.exists())
        self.assertTrue(mine.exists(), '沒有匯出標記的附件不可以被刪')

    @freeze_time(FROZEN_NOW)
    def test_only_engineering_manager_can_export(self):
        self._export(self.manager)
        for user in (self.operator, self.staff, self.sup, self.plain):
            with self.subTest(user.login):
                self.assertFalse(self.env['construction.briefing.template'].with_user(user).has_access('read'))
                with self.assertRaises(AccessError):
                    self._wizard(user).action_export()
                with self.assertRaises(AccessError):
                    self._as(user, self.pa).action_open_briefing_wizard()
                with self.assertRaises(AccessError):
                    self._as(user, self.pa)._briefing_data(TODAY)

    @freeze_time(FROZEN_NOW)
    def test_template_of_another_company_is_not_usable(self):
        other = self.env['construction.briefing.template'].create({
            'name': 'BRIEF 別家底版', 'company_id': self.co_a.id, 'pptx_filename': 'other.pptx',
            'pptx_file': base64.b64encode(make_template())})
        Template = self.env['construction.briefing.template'].with_user(self.manager)
        self.assertEqual(Template.search([('name', 'like', 'BRIEF')]), self.template,
                         '這位工程管理者只在監造 S 公司：看不到營造 A 的底版')
        # 看不到的底版硬塞給精靈：讀它的時候就被記錄規則擋下（AccessError）
        with self.assertRaises(AccessError):
            self._wizard(self.manager, template=other).action_export()
        self.assertIn(other, self.env['construction.briefing.template'].with_user(self.multi).search([]))
        with self.assertRaises(UserError):
            self._wizard(self.multi, template=other).action_export()

    def test_template_upload_is_checked(self):
        Template = self.env['construction.briefing.template']
        with self.assertRaises(ValidationError):
            Template.create({'name': 'BRIEF 壞檔', 'company_id': self.co_s.id, 'pptx_filename': 'bad.pptx',
                             'pptx_file': base64.b64encode(b'not a pptx')})
        with self.assertRaises(ValidationError):
            Template.create({'name': 'BRIEF 舊格式', 'company_id': self.co_s.id, 'pptx_filename': 'old.ppt',
                             'pptx_file': base64.b64encode(make_template())})
        with self.assertRaises(ValidationError), self.assertLogs(PPTX_FILL_LOGGER, 'WARNING'):
            Template.create({'name': 'BRIEF 裡面壞掉', 'company_id': self.co_s.id, 'pptx_filename': 'broken.pptx',
                             'pptx_file': base64.b64encode(
                                 break_package(make_template(), drop='ppt/slides/slide2.xml'))})
        unknown = Template.create({
            'name': 'BRIEF 有不認得的代號', 'company_id': self.co_s.id, 'pptx_filename': 'unknown.pptx',
            'pptx_file': base64.b64encode(make_template(extra_text='{{no.such}}'))})
        self.assertIn('{{no.such}}', unknown.scan_problem)
        self.assertEqual(unknown.slide_count, 3)
        self.assertFalse(self.template.scan_problem, '測試底版用的代號、表、圖系統都認得')
        with freeze_time(FROZEN_NOW), self.assertRaises(UserError):
            self._wizard(self.manager, template=unknown).action_export()

    def test_found_date_constant_is_before_cutoff(self):
        """夾具前提：PA 原本 6 筆缺失的發現日在截止日以前（不然上面的件數對不上不是程式的問題）。"""
        self.assertLess(FOUND_DATE, TODAY)
        self.assertTrue(self.env.ref(SUPERVISOR_ADMIN))
