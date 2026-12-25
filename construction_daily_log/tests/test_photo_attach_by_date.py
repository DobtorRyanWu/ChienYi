# -*- coding: utf-8 -*-
"""照片依拍攝日期掛到施工日誌（m1223-04，做法使用者 2026-12-24 同意）。

修前：照片有「施工日誌」欄位，但只有在日誌上直接上傳才會填；刪日誌會連照片一起刪。
"""
from datetime import date

from odoo.exceptions import AccessError, UserError
from odoo.tests import Form
from odoo.tests.common import TransactionCase, new_test_user, tagged

from odoo.addons.construction_daily_log.models.daily_log_sheet import DAILY_LOG_IMPORT_ALLOW_SAME_DAY

DAY_ONE = date(2026, 3, 2)       # 當天一張日誌
DAY_SUMMARY = date(2026, 3, 3)   # 兩張日誌，只有一張寫工作摘要
DAY_UNCLEAR = date(2026, 3, 4)   # 兩張日誌，都沒寫
DAY_BOTH = date(2026, 3, 5)      # 兩張日誌，都有寫
DAY_NO_LOG = date(2026, 3, 6)    # 沒有日誌


@tagged('post_install', '-at_install', 'construction_daily_log')
class TestPhotoAttachByDate(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls._project('照片掛日誌', 'PH-LOG')
        # 填表人乙掛在別家公司：匯入的舊日誌就是這樣，代操帳號讀不到這個員工
        cls.other_company = cls.env['res.company'].create({'name': '照片掛日誌－別家公司'})
        cls.emp_a, cls.emp_b = cls.env['hr.employee'].create([
            {'name': '填表人甲', 'company_id': cls.env.company.id},
            {'name': '填表人乙', 'company_id': cls.other_company.id}])
        cls.log_one = cls._log(DAY_ONE)
        cls.log_written = cls._log(DAY_SUMMARY, work_summary='綁紮鋼筋')
        cls._log(DAY_SUMMARY, employee_id=cls.emp_b.id, work_summary='  ')
        cls._log(DAY_UNCLEAR)
        cls._log(DAY_UNCLEAR, employee_id=cls.emp_b.id)
        cls._log(DAY_BOTH, work_summary='甲寫的')
        cls._log(DAY_BOTH, employee_id=cls.emp_b.id, work_summary='乙寫的')

    @classmethod
    def _project(cls, name, code):
        return cls.env['project.project'].create({
            'name': name, 'code': code, 'project_type': 'reservation',
            'state': 'construction', 'company_id': cls.env.company.id})

    @classmethod
    def _log(cls, day, **vals):
        return cls.env['daily.log.sheet'].with_context(**{DAILY_LOG_IMPORT_ALLOW_SAME_DAY: True}).create(dict({
            'supervision_project_id': cls.project.id, 'company_id': cls.env.company.id,
            'employee_id': cls.emp_a.id, 'log_date': day}, **vals)).with_context({})

    def _photo(self, day, **vals):
        Photo = self.env['supervision.photo']
        att = self.env['ir.attachment'].create({'name': 'p.jpg', 'raw': b'x', 'mimetype': 'image/jpeg'})
        photo = Photo.create(dict({
            'project_id': self.project.id, 'attachment_id': att.id,
            'shot_at': Photo._shot_at_from_local_date(day)}, **vals))
        self.assertEqual(photo.shot_date, day)
        return photo

    def _wizard(self, project=None):
        return self.env['daily.log.photo.attach.wizard'].create({'project_id': (project or self.project).id})

    # ------------------------------------------------------------------ 掛上
    def test_one_log_that_day(self):
        photo = self._photo(DAY_ONE)
        wizard = self._wizard()
        self.assertEqual(wizard.project_id, self.project)
        self.assertEqual((wizard.attach_photo_count, wizard.attach_log_count), (1, 1))
        self.assertFalse(photo.daily_log_id, '只是打開看張數，還不能掛')
        wizard.action_attach()
        self.assertEqual(photo.daily_log_id, self.log_one)
        self.assertIn(photo, self.log_one.photo_ids)

    def test_several_logs_uses_the_only_one_with_summary(self):
        photo = self._photo(DAY_SUMMARY)
        self._wizard().action_attach()
        self.assertEqual(photo.daily_log_id, self.log_written, '只有空白的摘要不算有寫')

    def test_unclear_days_are_listed_not_guessed(self):
        unclear, both, no_log = self._photo(DAY_UNCLEAR), self._photo(DAY_BOTH), self._photo(DAY_NO_LOG)
        ok = self._photo(DAY_ONE)
        wizard = self._wizard()
        self.assertEqual(wizard.skipped_photo_count, 3)
        html = str(wizard.skipped_html)
        for text in (str(DAY_UNCLEAR), str(DAY_BOTH), str(DAY_NO_LOG), '填表人甲、填表人乙', '當天沒有日誌'):
            self.assertIn(text, html)
        self.assertNotIn(str(DAY_ONE), html)
        wizard.action_attach()
        self.assertTrue(ok.daily_log_id)
        self.assertFalse((unclear | both | no_log).daily_log_id, '分不出來的不能自己猜')

    def test_unclear_days_use_the_chosen_filler(self):
        """人選了填表人：看不出來的日子掛到他那張；有唯一一張寫摘要的日子照舊、不受影響。"""
        unclear, both = self._photo(DAY_UNCLEAR), self._photo(DAY_BOTH)
        summary, no_log = self._photo(DAY_SUMMARY), self._photo(DAY_NO_LOG)
        wizard = self._wizard()
        self.assertEqual(sorted(wizard.filler_ids.mapped('name')), ['填表人乙', '填表人甲'])
        wizard.fallback_filler_id = wizard.filler_ids.filtered(lambda f: f.name == '填表人乙')
        self.assertEqual((wizard.attach_photo_count, wizard.skipped_photo_count), (3, 1))
        wizard.action_attach()
        for photo in (unclear, both):
            self.assertEqual(photo.daily_log_id.employee_id, self.emp_b)
            self.assertEqual(photo.daily_log_id.log_date, photo.shot_date)
        self.assertEqual(summary.daily_log_id, self.log_written)
        self.assertFalse(no_log.daily_log_id)

    def test_photo_left_by_a_deleted_log_can_be_attached_again(self):
        """日誌上直接上傳的照片（來源＝施工日誌）：日誌刪掉、重建同一天的之後掛得回去。
        修前只找來源空白或「其他」的，這種照片掛不回去，也不在掛不上的清單裡。"""
        photo = self._photo(DAY_NO_LOG, source_model='daily_log', daily_log_id=self._log(DAY_NO_LOG).id)
        attached = self._photo(DAY_ONE, source_model='daily_log', daily_log_id=self.log_one.id)
        photo.daily_log_id.unlink()
        self.assertFalse(photo.daily_log_id, '前提：刪日誌，照片留著')
        self.assertEqual(self._wizard().skipped_photo_count, 1, '當天還沒有日誌：要列在掛不上的清單')
        again = self._log(DAY_NO_LOG)
        wizard = self._wizard()
        self.assertEqual((wizard.attach_photo_count, wizard.skipped_photo_count), (1, 0), '已經掛著的那張不算')
        wizard.action_attach()
        self.assertEqual((photo.daily_log_id, attached.daily_log_id), (again, self.log_one))
        self.assertFalse(attached.daily_log_by_date, '本來就掛著的不能被標成這裡掛的')

    def test_names_in_the_list_are_escaped(self):
        self.emp_a.name = '<script>x</script>'
        self._photo(DAY_UNCLEAR)
        html = str(self._wizard().skipped_html)
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)

    def test_document_photos_stay(self):
        """有單據的照片（自主檢查、缺失、檢試驗、告示牌…）不動。"""
        docs = self.env['supervision.photo']
        for source in ('inspection', 'defect', 'test', 'estimate', 'notification'):
            docs |= self._photo(DAY_ONE, source_model=source)
        docs |= self._photo(DAY_ONE, signboard_project_id=self.project.id, source_model='other')
        free = self._photo(DAY_ONE) | self._photo(DAY_ONE, source_model='other')
        self._wizard().action_attach()
        self.assertFalse(docs.daily_log_id)
        self.assertEqual(free.daily_log_id, self.log_one)

    def test_other_project_is_untouched(self):
        other = self._project('別的工程', 'PH-OTH')
        photo = self._photo(DAY_ONE, project_id=other.id)
        self._photo(DAY_ONE)
        self._wizard().action_attach()
        self.assertFalse(photo.daily_log_id)
        with self.assertRaises(UserError):
            self._wizard(other).action_attach()

    # ------------------------------------------------------------------ 重複按、整批取消
    def test_again_only_adds_new_ones(self):
        first = self._photo(DAY_ONE)
        self._wizard().action_attach()
        second = self._photo(DAY_ONE)
        wizard = self._wizard()
        self.assertEqual((wizard.attach_photo_count, wizard.attached_photo_count), (1, 1))
        wizard.action_attach()
        self.assertEqual((first | second).daily_log_id, self.log_one)

    def test_detach_keeps_photos_and_uploads_on_the_log(self):
        by_date = self._photo(DAY_ONE)
        uploaded = self._photo(DAY_ONE, daily_log_id=self.log_one.id)
        self._wizard().action_attach()
        self._wizard().action_detach()
        self.assertTrue(by_date.exists())
        self.assertFalse(by_date.daily_log_id)
        self.assertEqual(uploaded.daily_log_id, self.log_one, '在日誌上直接上傳的不能被取消')
        with self.assertRaises(UserError):
            self._wizard().action_detach()

    def test_detach_skips_photos_moved_by_hand(self):
        photo = self._photo(DAY_ONE)
        self._wizard().action_attach()
        photo.daily_log_id = self.log_written
        self.assertFalse(photo.daily_log_by_date, '人改掛到別張日誌，就不算依日期掛的')
        with self.assertRaises(UserError):
            self._wizard().action_detach()
        self.assertEqual(photo.daily_log_id, self.log_written)

    # ------------------------------------------------------------------ 好幾家營造廠共用的工程
    def test_shared_project_never_changes_whose_photo_it_is(self):
        """照片掛上日誌後會跟著日誌的營造廠走：只能掛同一家的，掛上、整批取消之後都還是原本那一家的照片。"""
        if 'contractor_company_id' not in self.env['supervision.photo']._fields:
            self.skipTest('沒裝 construction_company_dashboard')
        a, b = self.env['res.company'].create([
            {'name': '照片掛日誌－營造甲', 'company_type': 'contractor'}, {'name': '照片掛日誌－營造乙', 'company_type': 'contractor'}])
        shared = self._project('共用工程', 'PH-SHARE')
        shared.contractor_company_ids = a | b

        def log(day, contractor, **vals):
            made = self._log(day, supervision_project_id=shared.id, contractor_company_id=contractor.id, **vals)
            self.assertEqual(made.contractor_company_id, contractor, '前提')
            return made

        def photo(day, contractor):
            made = self._photo(day, project_id=shared.id, contractor_company_id=contractor.id)
            self.assertEqual(made.contractor_company_id, contractor, '前提')
            return made
        nobody = self.env['res.company']
        log_a, log_b = log(DAY_ONE, a, work_summary='甲寫的'), log(DAY_ONE, b)
        log(DAY_SUMMARY, a)
        log_blank = log(DAY_UNCLEAR, nobody)
        expected = {
            photo(DAY_ONE, a): log_a,
            photo(DAY_ONE, b): log_b,                       # 不能因為甲那張有寫摘要就掛過去
            photo(DAY_ONE, nobody): log_a.browse(),
            photo(DAY_SUMMARY, b): log_a.browse(),          # 當天只有甲的
            photo(DAY_SUMMARY, nobody): log_a.browse(),
            photo(DAY_UNCLEAR, a): log_a.browse(),          # 掛到沒歸屬的日誌會把甲洗掉
            photo(DAY_UNCLEAR, nobody): log_blank,
        }
        owners = {item: item.contractor_company_id for item in expected}
        wizard = self._wizard(shared)
        self.assertEqual((wizard.attach_photo_count, wizard.skipped_photo_count), (3, 4))
        for text in ('照片是「照片掛日誌－營造乙」的，當天沒有這家營造廠的日誌', '還沒標是哪一家的'):
            self.assertIn(text, str(wizard.skipped_html))
        wizard.action_attach()
        self.env.flush_all()
        self.env.invalidate_all()
        for item, target in expected.items():
            self.assertEqual((item.daily_log_id, item.contractor_company_id), (target, owners[item]))
        self._wizard(shared).action_detach()
        self.env.flush_all()
        self.env.invalidate_all()
        for item, owner in owners.items():
            self.assertEqual((bool(item.daily_log_id), item.contractor_company_id), (False, owner))

    # ------------------------------------------------------------------ 刪日誌、權限、按鈕
    def test_deleting_the_log_keeps_photos(self):
        by_date = self._photo(DAY_ONE)
        uploaded = self._photo(DAY_ONE, daily_log_id=self.log_one.id)
        self._wizard().action_attach()
        self.env.flush_all()
        self.log_one.unlink()
        self.env.invalidate_all()
        for photo in (by_date, uploaded):
            self.assertTrue(photo.exists(), '刪日誌不能連照片一起刪')
            self.assertTrue(photo.attachment_id.exists())
            self.assertFalse(photo.daily_log_id)
            self.assertFalse(photo.daily_log_by_date, '不能留下「依日期掛上」的記號')

    def test_plain_internal_user_cannot_use_it(self):
        self._photo(DAY_ONE)
        user = new_test_user(self.env, login='photo_attach_plain', groups='base.group_user')
        with self.assertRaises(AccessError):
            self.project.with_user(user).action_open_photo_attach_wizard()

    def _operator(self):
        return new_test_user(self.env, login='photo_attach_operator',
                             groups='base.group_user,construction_supervision_base.group_operator')

    def test_operator_can_attach_and_detach(self):
        """用代操帳號真的按一次（不是系統帳號），權限要夠。"""
        photo, unclear = self._photo(DAY_ONE), self._photo(DAY_UNCLEAR)
        operator = self._operator()
        self.env.flush_all()
        self.env.invalidate_all()
        with self.assertRaises(AccessError):
            self.env['hr.employee.public'].with_user(operator).browse(self.emp_b.id).read(['name'])
        action = self.project.with_user(operator).action_open_photo_attach_wizard()
        wizard = self.env[action['res_model']].with_user(operator).browse(action['res_id'])
        self.env.invalidate_all()
        with Form(wizard) as form:      # 照畫面的讀法打開、選填表人、存檔
            self.assertEqual(form.attach_photo_count, 1)
            form.fallback_filler_id = wizard.filler_ids.filtered(lambda f: f.name == '填表人乙')
            self.assertEqual(form.attach_photo_count, 2)
        wizard.action_attach()
        self.assertEqual(photo.daily_log_id, self.log_one)
        self.assertEqual(unclear.sudo().daily_log_id.employee_id, self.emp_b)
        wizard.action_detach()
        self.assertFalse((photo | unclear).daily_log_id)

    def test_button_on_the_project_form_only_for_staff(self):
        view = self.env.ref('construction_supervision_base.view_supervision_project_form')
        plain = new_test_user(self.env, login='photo_attach_plain_view', groups='base.group_user')

        def has_button(user):
            arch = self.env['project.project'].with_user(user).get_view(view.id, 'form')['arch']
            return 'name="action_open_photo_attach_wizard"' in arch

        self.assertTrue(has_button(self._operator()))
        self.assertFalse(has_button(plain))
