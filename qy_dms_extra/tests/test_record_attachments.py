# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
"""單據附件自動出現在「文件」：只有真的附件算，大頭貼這種存在欄位裡的不算；沒有檔案的資料夾不列在左邊"""
import base64
import importlib.util
import io

from PIL import Image

from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged

from .common import CONTENT, MARK

MODEL = 'res.country.state'      # 用一種示範資料不會連到「文件」的資料來測


@tagged('post_install', '-at_install')
class TestRecordAttachments(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        model = cls.env['ir.model']._get(MODEL)
        cls.storage = cls.env['dms.storage'].create({'name': MARK + ' 附件', 'save_type': 'attachment', 'model_ids': [(6, 0, model.ids)]})
        cls.group = cls.env['dms.access.group'].create({'name': MARK + ' 附件', 'explicit_user_ids': [(6, 0, cls.env.user.ids)]})
        cls.root = cls.env['dms.directory'].create({
            'name': MARK + ' 各單據', 'is_root_directory': True, 'storage_id': cls.storage.id, 'model_id': model.id, 'res_model': MODEL,
            'group_ids': [(6, 0, cls.group.ids)]})
        cls.env.registry.clear_cache()       # 哪些資料會連到「文件」有快取
        cls.addClassCleanup(cls.env.registry.clear_cache)
        cls.first, cls.second = cls.env[MODEL].search([], limit=2)

    def _attach(self, record, name, **extra):
        return self.env['ir.attachment'].create({'name': name, 'datas': CONTENT, 'res_model': MODEL, 'res_id': record.id, **extra})

    def _files(self, attachments):
        return self.env['dms.file'].with_context(active_test=False).search([('attachment_id', 'in', attachments.ids)])

    def _folders(self):
        values = self.env['dms.file'].search_panel_select_range('directory_id', enable_counters=True)['values']
        return {value['id'] for value in values}

    def test_only_real_attachments(self):
        stream = io.BytesIO()
        Image.new('RGB', (8, 8), 'red').save(stream, 'PNG')
        picture = self._attach(self.first, 'image_1920', res_field='image_1920', datas=base64.b64encode(stream.getvalue()))
        self.assertFalse(self._files(picture), '欄位裡的圖不是附件')
        self.assertTrue(self._files(self._attach(self.first, '合約.txt')))

    def test_empty_record_folder_is_not_listed(self):
        attachment = self._attach(self.first, '合約.txt')
        folder = self._files(attachment).directory_id
        self.assertEqual(folder.res_id, self.first.id)
        empty = self.env['dms.directory'].create({
            'name': MARK + ' 空的', 'parent_id': self.root.id, 'res_model': MODEL, 'res_id': self.second.id, 'model_id': folder.model_id.id})
        listed = self._folders()
        self.assertIn(folder.id, listed)
        self.assertIn(self.root.id, listed, '上一層也要在')
        self.assertNotIn(empty.id, listed)
        self._attach(self.second, '圖說.txt')
        self.assertIn(empty.id, self._folders(), '放了檔案就出現')

    def test_folders_made_by_people_are_always_listed(self):
        folder = self.env['dms.directory'].create({
            'name': MARK + ' 自己開的', 'is_root_directory': True, 'storage_id': self.env['dms.storage'].create({'name': MARK, 'save_type': 'database'}).id,
            'group_ids': [(6, 0, self.group.ids)]})
        self.assertIn(folder.id, self._folders())

    def test_old_pictures_are_put_away_not_deleted(self):
        attachment = self._attach(self.first, 'image_1920')
        file = self._files(attachment)
        normal = self._files(self._attach(self.first, '合約.txt'))
        self.env.flush_all()
        self.env.cr.execute("UPDATE ir_attachment SET res_field = 'image_1920' WHERE id = %s", (attachment.id,))
        spec = importlib.util.spec_from_file_location('migration', get_module_path('qy_dms_extra') + '/migrations/18.0.1.3.0/post-migration.py')
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        migration.migrate(self.env.cr, '18.0.1.2.0')
        self.env.invalidate_all()
        self.assertEqual((file.active, normal.active), (False, True))
        self.assertTrue(attachment.exists())
