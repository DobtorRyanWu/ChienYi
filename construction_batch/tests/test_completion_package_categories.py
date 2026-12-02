# -*- coding: utf-8 -*-
"""竣工打包精靈 07 以後的類別（2.13.0，淞源 1126 清單 m1126-07）。

每一類各一個勾選：勾了 zip 裡有它的檔、沒勾沒有；模組沒裝略過不報錯；讀不到的類別與匯出失敗的項目
寫進「未收錄說明.txt」、其他照打。套印本身（template_render.render）在這裡換成假的，只驗「接得對不對」；
真樣板的產出另外在瀏覽器實看（見 shots/07）。
"""
import base64
import io
import zipfile
from datetime import date
from unittest.mock import patch

from freezegun import freeze_time

from odoo import models
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from ..wizard import completion_package_wizard as package_module
from ..wizard.completion_package_wizard import (
    FOLDER_ACCEPTANCE, FOLDER_CONTRACT_FORM, FOLDER_DEFECT, FOLDER_ESTIMATE_DETAIL, FOLDER_OFFICE, FOLDER_PROGRESS,
    FOLDER_RECORD_ATTACHMENT, FOLDER_REVIEW, FOLDER_SLIP, FOLDER_TEST, UNLISTED_NAME,
)

FROZEN_NOW = '2026-10-16 04:00:00'
DAY = date(2026, 10, 13)
# 只勾 07 以後的類別時要關掉的舊類別
OLD_FLAGS = ('include_daily_logs', 'include_estimates', 'include_control_tables', 'include_inspection_forms',
             'include_documents', 'include_photos')
# 勾選欄位 → 這一類在 zip 裡應該出現的資料夾（路徑開頭）
FLAG_FOLDERS = {
    'include_test_forms': FOLDER_TEST,
    'include_defect_records': FOLDER_DEFECT,
    'include_review_forms': FOLDER_REVIEW,
    'include_progress': FOLDER_PROGRESS,
    'include_acceptance': FOLDER_ACCEPTANCE,
    'include_slips': FOLDER_SLIP,
    'include_estimate_details': FOLDER_ESTIMATE_DETAIL,
    'include_contract_forms': FOLDER_CONTRACT_FORM,
    'include_record_attachments': FOLDER_RECORD_ATTACHMENT,
    'include_office_docs': FOLDER_OFFICE,
}


def fake_render(template, record):
    """假的套印：內容與檔名帶樣板類型與單據，方便斷言「用的是哪個樣板、哪筆單據」。"""
    return (('%s|%s' % (template.template_type, record.id)).encode(),
            '%s_%s.docx' % (template.template_type, record.id))


@tagged('post_install', '-at_install', 'construction_batch')
class TestCompletionPackageCategories(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.Wizard = env['completion.package.wizard']
        cls.project = env['project.project'].create({
            'name': '竣工打包類別測試', 'code': 'PKG-CAT', 'project_type': 'general', 'state': 'construction',
            'company_id': env.company.id, 'contract_start_date': DAY, 'contract_end_date': date(2026, 12, 31)})
        cls.empty_project = env['project.project'].create({
            'name': '竣工打包類別空工程', 'code': 'PKG-CAT-E', 'project_type': 'general', 'state': 'construction',
            'company_id': env.company.id, 'contract_start_date': DAY})
        standard = env['supervision.test.standard'].create({
            'name': 'PKG 標準', 'project_id': cls.project.id, 'material': 'PKG 混凝土'})
        cls.test_attachment = cls._attachment('PKG 檢驗報告.pdf', b'%PDF-test', 'supervision.test.record')
        cls.test_record = env['supervision.test.record'].create({
            'project_id': cls.project.id, 'standard_id': standard.id, 'in_site_date': DAY,
            'attachment_ids': [(4, cls.test_attachment.id)]})
        cls.review_attachment = cls._attachment('PKG 送審文件.pdf', b'%PDF-review', 'supervision.review.application')
        cls.review = env['supervision.review.application'].create({
            'name': 'PKG 送審', 'project_id': cls.project.id, 'review_date': DAY,
            'attachment_ids': [(4, cls.review_attachment.id)]})
        cls.report = env['general.progress.report'].create({
            'project_id': cls.project.id, 'report_date': DAY, 'period_start': DAY, 'period_end': DAY})
        preliminary = env['acceptance.preliminary'].create({'project_id': cls.project.id, 'acceptance_date': date(2026, 10, 1)})
        cls.acceptance = env['acceptance.final'].create({
            'project_id': cls.project.id, 'preliminary_acceptance_id': preliminary.id, 'acceptance_date': DAY})
        # 通報單只有預約式工程能建：另開一個預約式工程放它
        cls.reservation_project = env['project.project'].create({
            'name': '竣工打包類別預約式', 'code': 'PKG-CAT-R', 'project_type': 'reservation', 'state': 'construction',
            'company_id': env.company.id, 'contract_start_date': DAY})
        cls.slip = env['reservation.notification.slip'].create({
            'project_id': cls.reservation_project.id, 'survey_date': DAY})
        task = env['project.task'].create({
            'name': 'PKG 工項', 'project_id': cls.project.id, 'item_no': '1', 'unit': '式',
            'planned_qty': 10.0, 'unit_price': 100.0})
        cls.estimate = env['payment.estimate'].create({'project_id': cls.project.id, 'estimate_date': DAY})
        env['payment.estimate.line'].create({
            'estimate_id': cls.estimate.id, 'task_id': task.id, 'estimate_qty': 1.0, 'unit_price': 100.0})
        cls.estimate.sudo().write({'state': 'approved'})
        env['defect.improvement.prefix.config'].create({
            'project_id': cls.project.id, 'supervision_prefix': 'PK', 'contractor_prefix': 'PC'})
        env['general.defect.improvement'].create({
            'project_id': cls.project.id, 'defect_description': 'PKG 缺失', 'found_date': DAY})
        cls.has_office = 'construction.official.doc' in env
        if cls.has_office:
            doc = env['construction.official.doc'].create({
                'subject': 'PKG 公文', 'project_id': cls.project.id, 'doc_date': DAY, 'direction': 'incoming'})
            cls._attachment('PKG 來文.pdf', b'%PDF-office', 'construction.official.doc', doc.id)

    @classmethod
    def _attachment(cls, name, raw, res_model, res_id=0):
        return cls.env['ir.attachment'].create({'name': name, 'raw': raw, 'res_model': res_model, 'res_id': res_id})

    def _build(self, only=None, project=None, **vals):
        """only＝只勾這幾個 07 以後的欄位（舊類別全關）；None＝全部預設。"""
        if only is not None:
            vals = {**{flag: False for flag in OLD_FLAGS}, **{flag: flag in only for flag in FLAG_FOLDERS}, **vals}
        wizard = self.Wizard.create({'project_id': (project or self.project).id, **vals})
        with freeze_time(FROZEN_NOW), patch.object(package_module.template_render, 'render', side_effect=fake_render):
            wizard.action_build()
        return wizard

    @staticmethod
    def _zip(wizard):
        return zipfile.ZipFile(io.BytesIO(base64.b64decode(wizard.result_file)))

    def _names(self, wizard):
        return self._zip(wizard).namelist()

    # ── 勾了出現、沒勾不出現 ────────────────────────────────────────────
    def test_each_flag_adds_its_folder_only_when_checked(self):
        for flag, folder in FLAG_FOLDERS.items():
            if flag == 'include_office_docs' and not self.has_office:
                continue
            project = self.reservation_project if flag == 'include_slips' else self.project
            # 契約附表只有空白表頭、不算有資料：帶一個有資料的舊類別（估驗）才打得出來
            on = self._names(self._build(only=[flag], project=project, include_estimates=flag == 'include_contract_forms'))
            self.assertTrue([n for n in on if n.startswith(folder + '/')], '%s 勾了：%s 要有檔\n%s' % (flag, folder, on))
            others = [other for other in FLAG_FOLDERS.values() if other != folder]
            self.assertFalse([n for n in on if n.startswith(tuple(o + '/' for o in others))],
                             '%s 只勾它自己，別類不能出現\n%s' % (flag, on))
        # 全不勾 07 以後（舊類別留一個有資料的）：一個新資料夾都沒有
        wizard = self.Wizard.create({'project_id': self.project.id, **{flag: False for flag in FLAG_FOLDERS},
                                     **{flag: flag == 'include_estimates' for flag in OLD_FLAGS}})
        with freeze_time(FROZEN_NOW), patch.object(package_module.template_render, 'render', side_effect=fake_render):
            wizard.action_build()
        self.assertFalse([n for n in self._names(wizard) if n.startswith(tuple(f + '/' for f in FLAG_FOLDERS.values()))])

    def test_forms_use_the_existing_template_types_on_the_right_records(self):
        archive = self._zip(self._build(only=['include_test_forms', 'include_review_forms',
                                              'include_estimate_details', 'include_acceptance', 'include_progress']))

        slip_archive = self._zip(self._build(only=['include_slips'], project=self.reservation_project))
        content_slip = [slip_archive.read(n).decode() for n in slip_archive.namelist() if n.startswith(FOLDER_SLIP)]
        self.assertEqual(content_slip, ['notification_slip|%s' % self.slip.id])
        content = {name: archive.read(name).decode() for name in archive.namelist() if name.endswith('.docx')}
        expect = {
            '%s/附表11/' % FOLDER_TEST: 'material_inspection_record|%s' % self.test_record.id,
            '%s/材料試驗報告/' % FOLDER_TEST: 'material_test|%s' % self.test_record.id,
            '%s/' % FOLDER_REVIEW: 'material_review_record|%s' % self.review.id,
            '%s/估驗詳細表/' % FOLDER_ESTIMATE_DETAIL: 'invoice_detail|%s' % self.estimate.id,
            '%s/估驗照片/' % FOLDER_ESTIMATE_DETAIL: 'invoice_photo|%s' % self.estimate.id,
            '%s/' % FOLDER_ACCEPTANCE: 'acceptance_report|%s' % self.acceptance.id,
            '%s/' % FOLDER_PROGRESS: 'progress_report|%s' % self.report.id,
        }
        for prefix, body in expect.items():
            self.assertIn(body, [text for name, text in content.items() if name.startswith(prefix)], prefix)
        # 預定進度表接的是工程本身
        self.assertIn('progress_schedule|%s' % self.project.id, content.values())

    def test_contract_forms_and_schedule_are_blank_and_not_data(self):
        """契約附表八張＋預定進度表只有表頭：不算有資料——空工程仍然報「沒有資料」。"""
        names = self._names(self._build(only=['include_contract_forms'], include_estimates=True))
        self.assertEqual(len([n for n in names if n.startswith(FOLDER_CONTRACT_FORM + '/')]), 8)
        with freeze_time(FROZEN_NOW), patch.object(package_module.template_render, 'render', side_effect=fake_render):
            with self.assertRaises(UserError) as caught:
                self.Wizard.create({'project_id': self.empty_project.id}).action_build()
        self.assertIn('沒有任何可以打包的資料', str(caught.exception))

    def test_schedule_counts_as_data_once_a_work_item_has_planned_dates(self):
        """預定進度表 2026-12-02 起自動帶工作項目與長條：有工項填了預定日期就不再是空白表單。

        修前（一律 blank=True）：只勾「進度」、工程只有這張表時，就算填了預定日期也報「沒有任何可以打包的資料」。
        """
        Task = self.env['project.task']
        if not hasattr(Task, 'set_planned_dates'):
            self.skipTest('construction_progress 沒裝：沒有工項施工時程')
        project = self.env['project.project'].create({
            'name': '竣工打包預定進度', 'code': 'PKG-SCHED', 'project_type': 'general', 'state': 'construction',
            'company_id': self.env.company.id, 'contract_start_date': DAY, 'contract_end_date': date(2026, 12, 31)})
        task = Task.create({'name': 'PKG 假設工程', 'project_id': project.id, 'item_no': '1'})
        # 還沒有預定日期：這張表只有表頭，不算有資料
        with self.assertRaises(UserError) as caught:
            self._build(only=['include_progress'], project=project)
        self.assertIn('沒有任何可以打包的資料', str(caught.exception))
        task.set_planned_dates('2026-10-13', '2026-10-20')
        names = self._names(self._build(only=['include_progress'], project=project))
        self.assertEqual([name for name in names if name.startswith(FOLDER_PROGRESS + '/')],
                         ['%s/progress_schedule_%s.docx' % (FOLDER_PROGRESS, project.id)])

    def test_attachments_land_under_record_folders_with_content(self):
        wizard = self._build(only=['include_record_attachments'])
        archive = self._zip(wizard)
        paths = [n for n in archive.namelist() if n.startswith(FOLDER_RECORD_ATTACHMENT + '/')]
        by_name = {path.rsplit('/', 1)[-1]: path for path in paths}
        self.assertIn('/檢試驗/', by_name['PKG 檢驗報告.pdf'])
        self.assertIn('/送審/', by_name['PKG 送審文件.pdf'])
        self.assertEqual(archive.read(by_name['PKG 檢驗報告.pdf']), b'%PDF-test')
        self.assertEqual(archive.read(by_name['PKG 送審文件.pdf']), b'%PDF-review')

    def test_office_attachments_only_when_installed(self):
        if not self.has_office:
            self.skipTest('construction_office 沒裝')
        archive = self._zip(self._build(only=['include_office_docs']))
        files = [n for n in archive.namelist() if n.startswith(FOLDER_OFFICE + '/')]
        self.assertEqual(len(files), 1)
        self.assertIn('/收文/', files[0])
        self.assertEqual(archive.read(files[0]), b'%PDF-office')

    # ── 模組沒裝 ────────────────────────────────────────────────────────
    def test_missing_modules_are_skipped_without_error_and_explained(self):
        gone = {'acceptance', 'office', 'slip'}
        real = type(self.Wizard)._installed

        def installed(wizard, key):
            return False if key in gone else real(wizard, key)

        with patch.object(type(self.Wizard), '_installed', installed):
            wizard = self._build()
            self.assertEqual(set(wizard.unavailable_keys.split(',')), gone)
        names = self._names(wizard)
        self.assertFalse([n for n in names if n.startswith((FOLDER_ACCEPTANCE, FOLDER_SLIP, FOLDER_OFFICE))])
        self.assertTrue([n for n in names if n.startswith(FOLDER_TEST)], '其他類照打')
        text = self._zip(wizard).read(UNLISTED_NAME).decode()
        for label in ('驗收', '通報單', '公文附件'):
            self.assertIn('[%s]' % label, text)
        self.assertIn('沒有安裝', text)

    # ── 讀不到 ──────────────────────────────────────────────────────────
    def test_unreadable_category_is_named_in_the_unlisted_note(self):
        real = models.BaseModel.has_access

        def has_access(records, operation):
            if records._name == 'supervision.review.application':
                return False
            return real(records, operation)

        with patch.object(models.BaseModel, 'has_access', has_access):
            wizard = self._build()
        names = self._names(wizard)
        self.assertFalse([n for n in names if n.startswith(FOLDER_REVIEW)])
        self.assertTrue([n for n in names if n.startswith(FOLDER_TEST)])
        self.assertIn(UNLISTED_NAME, names)
        text = self._zip(wizard).read(UNLISTED_NAME).decode()
        self.assertIn('[送審]', text)
        self.assertIn('沒有讀取權限', text)
        # 清冊也列了這個說明檔
        self.assertIn(UNLISTED_NAME, [row[2] for row in self._manifest_rows(wizard)])

    def test_nothing_skipped_means_no_unlisted_file(self):
        wizard = self._build(only=['include_test_forms'])
        self.assertNotIn(UNLISTED_NAME, self._names(wizard))

    def test_records_hidden_by_rules_are_counted_not_silently_dropped(self):
        """範圍規則擋掉的單據：sudo 只數數量，說明寫「依你的權限讀不到 N 筆」。"""
        real = type(self.env['supervision.test.record']).search

        def search(records, domain, *args, **kwargs):
            return real(records, domain, *args, **kwargs).browse()   # 本人什麼都搜不到（search_count 照舊數得到）

        with patch.object(type(self.env['supervision.test.record']), 'search', search):
            wizard = self._build(include_estimates=True, include_photos=False)
        text = self._zip(wizard).read(UNLISTED_NAME).decode()
        self.assertIn('依你的權限讀不到', text)
        self.assertFalse([n for n in self._names(wizard) if n.startswith(FOLDER_TEST + '/')])

    @staticmethod
    def _manifest_rows(wizard):
        from openpyxl import load_workbook
        archive = TestCompletionPackageCategories._zip(wizard)
        sheet = load_workbook(io.BytesIO(archive.read(package_module.MANIFEST_NAME)))['清冊']
        return list(sheet.iter_rows(min_row=7, values_only=True))

    # ── 單一匯出失敗 ────────────────────────────────────────────────────
    def test_one_failing_export_does_not_fail_the_rest(self):
        def render(template, record):
            if template.template_type == 'material_test':
                raise UserError('PKG 模擬的材料試驗報告失敗')
            if template.template_type == 'material_review_record':
                raise AccessError('PKG 模擬的附表7 讀不到')
            return fake_render(template, record)

        wizard = self.Wizard.create({'project_id': self.project.id})
        with freeze_time(FROZEN_NOW), patch.object(package_module.template_render, 'render', side_effect=render):
            wizard.action_build()
        names = self._names(wizard)
        self.assertTrue([n for n in names if '附表11' in n], '同一筆的附表11 照打')
        self.assertFalse([n for n in names if n.startswith('%s/材料試驗報告/' % FOLDER_TEST)])
        self.assertFalse([n for n in names if n.startswith(FOLDER_REVIEW)])
        self.assertTrue([n for n in names if n.startswith(FOLDER_ACCEPTANCE)])
        text = self._zip(wizard).read(UNLISTED_NAME).decode()
        self.assertIn('產生失敗：PKG 模擬的材料試驗報告失敗', text)
        self.assertIn('讀不到：PKG 模擬的附表7 讀不到', text)
        self.assertEqual(wizard.state, 'done')

    def test_when_everything_fails_the_error_gives_the_reasons(self):
        wizard = self.Wizard.create({
            'project_id': self.reservation_project.id, **{flag: flag == 'include_slips' for flag in FLAG_FOLDERS},
            **{flag: False for flag in OLD_FLAGS}})
        with freeze_time(FROZEN_NOW), patch.object(
                package_module.template_render, 'render', side_effect=AccessError('PKG 通報單讀不到')):
            with self.assertRaises(UserError) as caught:
                wizard.action_build()
        self.assertIn('沒有任何可以打包的資料', str(caught.exception))
        self.assertIn('讀不到：PKG 通報單讀不到', str(caught.exception))

    def test_undated_records_are_kept_when_a_date_range_is_set(self):
        """選了日期區間，日期欄位沒填的單據照收（不能憑空判它在區間外而漏掉）；日期在區間外的才排除。"""
        standard = self.test_record.standard_id
        undated = self.env['supervision.test.record'].create({'project_id': self.project.id, 'standard_id': standard.id})
        outside = self.env['supervision.test.record'].create({
            'project_id': self.project.id, 'standard_id': standard.id, 'in_site_date': date(2026, 1, 1)})
        wizard = self._build(only=['include_test_forms'], date_from=date(2026, 10, 1), date_to=date(2026, 10, 31))
        contents = [self._zip(wizard).read(n).decode() for n in self._names(wizard) if n.startswith(FOLDER_TEST)]
        self.assertIn('material_test|%s' % self.test_record.id, contents)
        self.assertIn('material_test|%s' % undated.id, contents)
        self.assertNotIn('material_test|%s' % outside.id, contents)

    def test_file_names_tell_records_apart(self):
        names = [n for n in self._names(self._build(only=['include_review_forms'])) if n.startswith(FOLDER_REVIEW)]
        self.assertEqual(names, ['%s/附表7_PKG 送審.docx' % FOLDER_REVIEW])

    def test_form_limit_counts_the_new_forms(self):
        with patch.object(package_module, 'MAX_FORMS', 2), freeze_time(FROZEN_NOW):
            with self.assertRaises(UserError) as caught:
                self.Wizard.create({'project_id': self.project.id, **{flag: False for flag in OLD_FLAGS}}).action_build()
        self.assertIn('分批', str(caught.exception))
        self.assertIn('檢試驗 2 份', str(caught.exception))
