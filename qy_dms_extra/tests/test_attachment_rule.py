# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
import base64

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged

from .common import MARK, QyDmsCommon

ATTACH_BYTES = 'QYDMSX 附件內容'.encode()


@tagged('post_install', '-at_install')
class TestAttachmentRule(QyDmsCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_dms()
        cls.Rule = cls.env['qy.dms.attachment.rule']
        cls.partner = cls.env['res.country'].search([], limit=1)   # 用沒有核心附件儲存規則的模型
        cls.tag = cls.env['dms.tag'].create({'name': MARK + ' 標籤'})
        cls.model_partner = cls.env['ir.model']._get('res.country')
        cls.Rule.search([('model_name', '=', 'res.country')]).write({'active': False})   # 不受示範規則影響
        cls.rule = cls.Rule.create({
            'model_id': cls.model_partner.id, 'directory_id': cls.d1.id, 'tag_ids': [(6, 0, cls.tag.ids)],
            'company_id': cls.env.company.id})

    def _attach(self, name=None, **extra):
        vals = {'name': name or MARK + ' 附件.txt', 'res_model': 'res.country', 'res_id': self.partner.id,
                'datas': base64.b64encode(ATTACH_BYTES), 'type': 'binary'}
        vals.update(extra)
        return self.env['ir.attachment'].create(vals)

    def _copies(self, attachment):
        return self.env['dms.file'].with_context(active_test=False).search(
            [('qy_source_attachment_id', '=', attachment.id)])

    def test_attachment_is_copied_with_tags(self):
        a = self._attach()
        f = self._copies(a)
        self.assertEqual(len(f), 1)
        self.assertEqual(f.directory_id, self.d1)
        self.assertEqual(f.tag_ids, self.tag)
        self.assertEqual(base64.b64decode(f.content), ATTACH_BYTES)
        self.assertEqual(f.name, a.name)

    def test_same_name_gets_suffix_and_no_duplicates(self):
        a1 = self._attach()
        a2 = self._attach()
        self.assertEqual(len(self._copies(a1)), 1)
        self.assertEqual(len(self._copies(a2)), 1)
        self.assertNotEqual(self._copies(a1).name, self._copies(a2).name)
        a1.write({'res_id': self.partner.id})              # 重寫不會再複製一份
        self.assertEqual(len(self._copies(a1)), 1)

    def test_deleting_copy_keeps_original_attachment(self):
        a = self._attach()
        f = self._copies(a)
        f.with_user(self.manager).unlink()                 # 一般使用者刪除 → 進垃圾桶
        self.assertTrue(a.exists())
        self.assertTrue(f.exists() and f.qy_trashed_date)
        f.with_user(self.manager).action_qy_purge()        # 永久刪除也不會動到單據上的原附件
        self.assertFalse(f.exists())
        self.assertTrue(a.exists())

    def test_field_attachments_and_other_models_skipped(self):
        a = self._attach(res_field='flag_image')
        self.assertFalse(self._copies(a))
        other = self.env['res.users'].browse(self.alice.id)
        b = self._attach(res_model='res.users', res_id=other.id)
        self.assertFalse(self._copies(b))
        c = self.env['ir.attachment'].create({'name': MARK + ' url', 'type': 'url', 'url': 'http://x.test',
                                              'res_model': 'res.country', 'res_id': self.partner.id})
        self.assertFalse(self._copies(c))
        d = self.env['ir.attachment'].create({'name': MARK + ' 無關聯.txt', 'datas': base64.b64encode(ATTACH_BYTES)})
        self.assertFalse(self._copies(d))

    def test_company_scope(self):
        a = self._attach(company_id=self.company2.id)
        self.assertFalse(self._copies(a), '規則只管自己公司的附件')
        b = self._attach(company_id=False)
        self.assertFalse(self._copies(b))

    def test_inactive_rule_does_nothing(self):
        self.rule.active = False
        a = self._attach()
        self.assertFalse(self._copies(a))

    def test_failure_does_not_break_upload(self):
        self.env['ir.config_parameter'].sudo().set_param('dms.forbidden_extensions', 'exe')
        a = self._attach(name=MARK + ' 壞.exe')
        self.assertTrue(a.exists(), '附件本身要成功')
        self.assertFalse(self._copies(a))

    def test_directory_in_trash_skipped_quietly(self):
        top = self._directory(MARK + ' 歸檔用', self.g_full, parent=self.d1)
        rule = self.Rule.create({'model_id': self.env['ir.model']._get('res.users').id, 'directory_id': top.id})
        top.with_user(self.alice).unlink()
        a = self._attach(res_model='res.users', res_id=self.alice.id)
        self.assertTrue(a.exists())
        self.assertFalse(self._copies(a))
        self.assertTrue(rule.exists())

    def test_only_manager_edits_rules(self):
        vals = {'model_id': self.env['ir.model']._get('res.users').id, 'directory_id': self.d1.id}
        with self.assertRaises(AccessError):
            self.Rule.with_user(self.alice).create(vals)
        with self.assertRaises(AccessError):
            self.rule.with_user(self.alice).write({'active': False})
        with self.assertRaises(AccessError):
            self.rule.with_user(self.alice).unlink()
        rule = self.Rule.with_user(self.manager).create(vals)
        self.assertTrue(rule.exists())

    def test_manager_cannot_point_rule_to_foreign_directory(self):
        """規則會用系統身分建檔，所以設定的人自己要有目的地資料夾的建檔權限。"""
        vals = {'model_id': self.env['ir.model']._get('res.users').id, 'directory_id': self.d2.id}
        with self.assertRaises(AccessError):
            self.Rule.with_user(self.manager).create(vals)
        with self.assertRaises(AccessError):
            self.rule.with_user(self.manager).write({'directory_id': self.d2.id})
        self.assertEqual(self.rule.directory_id, self.d1)

    def test_constraints(self):
        for model in ('dms.file', 'ir.attachment'):
            with self.assertRaises(ValidationError, msg=model):
                self.Rule.create({'model_id': self.env['ir.model']._get(model).id, 'directory_id': self.d1.id})
        with self.assertRaises(ValidationError):
            self.Rule.create({'model_id': self.model_partner.id, 'directory_id': self.d1.id,
                              'company_id': self.env.company.id})

    def test_rules_are_company_scoped_for_viewers(self):
        other = self.Rule.create({'model_id': self.env['ir.model']._get('res.users').id,
                                  'directory_id': self.d_c2.id, 'company_id': self.company2.id})
        self.assertNotIn(other, self.Rule.with_user(self.manager).search([]))
