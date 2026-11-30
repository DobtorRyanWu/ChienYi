# -*- coding: utf-8 -*-
"""施工日誌「施工取樣試驗紀錄」欄：檢(試)驗管制記錄也帶進當天（淞源 11-26 書面需求 m1126-14）。

自主檢查原本就會帶進這一欄（C1），檢試驗不會。清單由 construction_quality 的
self.inspection.daily.summary 產生（後台表單、手機日誌頁、匯出共用），這裡驗：
* 抽樣日期＝日誌日期、同工程的檢試驗會帶進；別天、別工程、沒有抽樣日期的不會；
* 自主檢查在前、檢試驗在後，兩者共用 5 筆上限；
* 沒裝 construction_test（模型不在 env）時照舊，不報錯。
"""
from datetime import timedelta
from unittest import mock

from odoo import fields
from odoo.api import Environment
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.construction_quality.models.self_inspection_daily_summary import (
    BLOCK_HEADING, BLOCK_HEADING_WITH_TEST, TEST_RECORD_MODEL)
from odoo.addons.construction_template.mappings import daily_log_c1

MANUAL = '手填取樣'


@tagged('post_install', '-at_install', 'construction_template')
class TestDailyLogTestRecords(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env.company
        Project = cls.env['project.project']
        cls.project = Project.create({
            'name': '日誌帶入檢試驗測試', 'code': 'TPL-DLTEST',
            'project_type': 'general', 'state': 'construction', 'company_id': company.id})
        cls.other_project = Project.create({
            'name': '日誌帶入檢試驗測試（別的工程）', 'code': 'TPL-DLTEST2',
            'project_type': 'general', 'state': 'construction', 'company_id': company.id})
        cls.employee = cls.env['hr.employee'].create(
            {'name': '日誌帶入檢試驗員工', 'company_id': company.id})
        cls.today = fields.Date.today()
        cls.sheet = cls.env['daily.log.sheet'].create({
            'supervision_project_id': cls.project.id, 'company_id': company.id,
            'employee_id': cls.employee.id, 'log_date': cls.today,
            'sampling_test_record': MANUAL})
        cls.itype = cls.env['self.inspection.type'].create({'name': '模板組立'})
        cls.standard = cls.env['supervision.test.standard'].create({
            'name': '混凝土抗壓強度', 'material': '預拌混凝土', 'project_id': cls.project.id})
        cls.other_standard = cls.env['supervision.test.standard'].create({
            'name': '混凝土抗壓強度', 'material': '預拌混凝土', 'project_id': cls.other_project.id})

    def _test_record(self, sample_date=None, project=None, result='pass'):
        project = project or self.project
        standard = self.standard if project == self.project else self.other_standard
        return self.env[TEST_RECORD_MODEL].create({
            'project_id': project.id, 'standard_id': standard.id,
            'sample_date': self.today if sample_date is None else sample_date,
            'result': result})

    def _insp(self, state='inspected'):
        insp = self.env['general.self.inspection'].create({
            'project_id': self.project.id, 'inspection_type_id': self.itype.id,
            'inspection_date': self.today, 'sub_project_name': '擋土牆',
            'inspection_location': 'A 區'})
        insp.checklist_ids.unlink()
        self.env['general.self.inspection.item'].create(
            {'inspection_id': insp.id, 'check_item': '題目', 'check_result': 'pass'})
        insp.write({'state': state})
        return insp

    def _sample(self):
        return daily_log_c1.build_context(self.sheet)['constructionSample'].split('\n')

    def test_same_day_test_record_is_appended(self):
        self._test_record(result='fail')
        self.assertEqual(self._sample(), [
            MANUAL, BLOCK_HEADING_WITH_TEST, '1. 混凝土抗壓強度：不合格'])
        # 後台表單那一欄讀同一份
        self.assertEqual(self.sheet.same_day_inspection_text.split('\n'), [
            BLOCK_HEADING_WITH_TEST, '1. 混凝土抗壓強度：不合格'])

    def test_other_day_project_and_no_sample_date_not_included(self):
        self._test_record(sample_date=self.today - timedelta(days=1))
        self._test_record(project=self.other_project)
        self.env[TEST_RECORD_MODEL].create({
            'project_id': self.project.id, 'standard_id': self.standard.id})   # 沒有抽樣日期
        self.assertEqual(self._sample(), [MANUAL])
        self.assertFalse(self.sheet.same_day_inspection_text)

    def test_inspection_first_then_test_and_shared_limit(self):
        limit = daily_log_c1.MAX_INSPECTION_LINES
        for _i in range(limit - 1):
            self._insp()
        for _i in range(3):
            self._test_record()
        total = limit - 1 + 3
        lines = self._sample()
        # 手填＋標題＋上限筆數＋「共 N 筆」
        self.assertEqual(len(lines), limit + 3)
        self.assertEqual(lines[1], BLOCK_HEADING_WITH_TEST)
        self.assertIn('模板組立', lines[2])                    # 自主檢查在前
        self.assertIn('混凝土抗壓強度', lines[2 + limit - 1])    # 第 5 筆是檢試驗的第一筆
        self.assertIn(str(total), lines[-1])

    def test_inspection_only_keeps_old_heading(self):
        self._insp()
        self.assertEqual(self._sample()[1], BLOCK_HEADING)

    def test_without_construction_test_installed(self):
        """模型不在 env（沒裝 construction_test）→ 只剩自主檢查，不報錯。"""
        self._test_record()
        self._insp()
        real_contains = Environment.__contains__
        with mock.patch.object(
                Environment, '__contains__',
                lambda env, name: False if name == TEST_RECORD_MODEL else real_contains(env, name)):
            lines = self._sample()
        self.assertEqual(lines[1], BLOCK_HEADING)
        self.assertEqual(len(lines), 3)
