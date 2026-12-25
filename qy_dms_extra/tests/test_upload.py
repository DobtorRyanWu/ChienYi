# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).

"""直接上傳：不選資料夾、大小上限、同名、壞圖、權限、影音分段讀取。"""
import base64
import io
import os
import uuid
from unittest.mock import patch

from PIL import Image

from odoo import http
from odoo.exceptions import AccessError
from odoo.tests import HttpCase, tagged

from ..models import dms_file_chunk
from ..constants import INBOX_NAME, INTERNAL_MAX_MB_DEFAULT
from .common import MARK, QyDmsCommon


@tagged('post_install', '-at_install')
class TestUpload(QyDmsCommon, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_dms()
        cls.env['ir.config_parameter'].set_param('dms.binary_max_size', False)

    def _post(self, route, files=None, **data):
        response = self.url_open('/qy/dms/upload/' + route, files=files, data=dict(
            data, csrf_token=http.Request.csrf_token(self)))
        response.raise_for_status()
        return response.json()

    def _upload(self, name, content, directory='', login='_alice', chunk=20 * 1024 * 1024):
        self.authenticate(MARK + login, MARK + login)
        token = uuid.uuid4().hex
        offset = 0
        while True:
            result = self._post('chunk', {'ufile': ('blob', content[offset:offset + chunk])},
                                token=token, offset=offset, total=len(content))
            if 'error' in result:
                return result
            offset = result['received']
            if offset >= len(content):
                break
        return self._post('finish', token=token, total=len(content), name=name, directory_id=directory)

    def _uploaded(self, *args, **kwargs):
        result = self._upload(*args, **kwargs)
        self.assertNotIn('error', result)
        return self.env['dms.file'].browse(result['id'])

    @staticmethod
    def _png(size=(40, 20)):
        buffer = io.BytesIO()
        Image.new('RGB', size, 'red').save(buffer, 'PNG')
        return buffer.getvalue()

    def test_without_directory_goes_to_inbox(self):
        file = self._uploaded('會議照片.png', self._png())
        self.assertEqual(file.directory_id, self.env.company._qy_dms_get_inbox(create=False))
        self.assertEqual(file.directory_id.name, INBOX_NAME)
        self.assertEqual(file.name, '會議照片.png')
        self.assertEqual(file.save_type, 'file')
        self.assertTrue(file.image_128)
        self.assertEqual(file.create_uid, self.alice)
        # 公司內部其他人看得到、整理得了
        file.with_user(self.bob).read(['name'])
        file.with_user(self.bob).qy_rename('改過.png')

    def test_inbox_recreated_after_trash(self):
        inbox = self.env.company._qy_dms_get_inbox()
        self.assertEqual(self.env.company._qy_dms_get_inbox(), inbox)
        inbox.with_user(self.alice).action_qy_trash()
        self.assertNotEqual(self._uploaded('a.txt', b'a').directory_id, inbox)

    def test_uploader_cannot_change_inbox_access(self):
        group = self.env.company._qy_dms_get_inbox().qy_internal_group_id
        with self.assertRaises(AccessError):
            group.with_user(self.alice).write({'perm_write': False})

    def test_with_directory(self):
        self.assertEqual(self._uploaded('a.txt', b'a', self.d1.id).directory_id, self.d1)

    def test_no_permission(self):
        self.assertIn('error', self._upload('a.txt', b'a', self.d1.id, login='_carol'))
        self.assertIn('error', self._upload('a.txt', b'a', self.d1.id, login='_bob'))
        self.assertFalse(self.d1.file_ids)

    def test_same_name_gets_number(self):
        names = [self._uploaded('image.jpg', b'x%d' % i, self.d1.id).name for i in range(3)]
        self.assertEqual(names, ['image.jpg', 'image(1).jpg', 'image(2).jpg'])

    def test_size_limit(self):
        self.assertEqual(self.env['dms.file']._get_binary_max_size(), INTERNAL_MAX_MB_DEFAULT)
        self.env['ir.config_parameter'].set_param('dms.binary_max_size', '1')
        self.assertIn('1 MB', self._upload('big.bin', b'0' * (1024 * 1024 + 1))['error'])
        self._uploaded('ok.bin', b'0' * 1024 * 1024)

    def test_bad_and_huge_images_are_kept(self):
        broken = self._uploaded('壞掉.png', b'\x89PNG\r\n\x1a\n' + b'junk' * 50)
        self.assertFalse(broken.image_1920)
        # 超過 Odoo 五千萬像素限制的照片：照收，JPEG 還做得出縮圖
        buffer = io.BytesIO()
        Image.new('L', (9000, 6000)).save(buffer, 'JPEG')
        huge = self._uploaded('五千四百萬像素.jpg', buffer.getvalue())
        self.assertTrue(huge.image_128)

    def test_video_range(self):
        content = b'\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom' + bytes(range(256)) * 40
        file = self._uploaded('工地.影片.MP4', content)
        url = f'/web/content?model=dms.file&id={file.id}&field=content&filename_field=name'
        response = self.url_open(url, headers={'Range': 'bytes=100-199'})
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.content, content[100:200])
        self.assertEqual(response.headers['Content-Type'], 'video/mp4')
        # 看不到這個檔案的人也讀不到內容
        private = self._uploaded('b.mp4', content, self.d1.id)
        self.authenticate(MARK + '_bob', MARK + '_bob')
        url = f'/web/content?model=dms.file&id={private.id}&field=content'
        self.assertNotEqual(self.url_open(url).status_code, 200)

    def test_folder_and_url_without_parent(self):
        action = self.env['qy.dms.folder.quick'].with_user(self.alice).create({'name': MARK + ' 新的'}).action_confirm()
        directory = self.env['dms.directory'].browse(action['res_id'])
        self.assertTrue(directory.is_root_directory)
        self.assertTrue(directory.with_user(self.bob).permission_create)
        action = self.env['qy.dms.url.add'].with_user(self.alice).create(
            {'url': 'https://example.com/', 'directory_id': False}).action_confirm()
        self.assertEqual(self.env['dms.file'].browse(action['res_id']).directory_id, self.env.company._qy_dms_get_inbox(create=False))
        # 沒有文件權限的內部使用者不能借這個小視窗開資料夾
        plain = self.env['res.users'].create({'name': 'p', 'login': MARK + '_plain'})
        with self.assertRaises(AccessError):
            self.env['qy.dms.folder.quick'].with_user(plain).create({'name': 'x'}).action_confirm()

    def test_plain_content_still_base64(self):
        """直接寫 content（表單、程式）跟以前一樣。"""
        file = self._file(self.d1)
        self.assertEqual(base64.b64decode(file.content).decode(), 'QYDMSX 測試內容')

    def test_large_file_goes_straight_to_filestore(self):
        """大檔：接進 filestore、內容一致、可以分段讀；放進「存資料庫」的資料夾也一樣。"""
        content = b'\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom' + os.urandom(300_000)
        with patch.object(dms_file_chunk, 'UPLOAD_IN_MEMORY_MAX_BYTES', 1000):
            file = self._uploaded('大影片.mp4', content, self.d1.id, chunk=70_000)
        self.assertEqual((file.size, file.mimetype, file.extension, file.save_type),
                         (len(content), 'video/mp4', 'mp4', 'file'))
        self.assertEqual(base64.b64decode(file.content), content)
        attachment = self.env['ir.attachment'].search(
            [('res_model', '=', 'dms.file'), ('res_id', '=', file.id), ('res_field', '=', 'content_file')])
        self.assertEqual(attachment.store_fname, f'{attachment.checksum[:2]}/{attachment.checksum}')
        self.assertEqual(attachment.file_size, len(content))
        response = self.url_open(f'/web/content?model=dms.file&id={file.id}&field=content',
                                 headers={'Range': 'bytes=200000-200099'})
        self.assertEqual((response.status_code, response.content), (206, content[200000:200100]))
        file.with_user(self.alice).qy_rename('改名.mp4')
        file.with_user(self.alice).qy_move_to_directory(self.env.company._qy_dms_get_inbox().id)
        self.assertEqual(base64.b64decode(file.content), content)
        copy = file.with_user(self.alice).copy()
        self.assertEqual(base64.b64decode(copy.content), content)

    def test_large_file_without_permission(self):
        with patch.object(dms_file_chunk, 'UPLOAD_IN_MEMORY_MAX_BYTES', 10):
            self.assertIn('error', self._upload('a.bin', b'0' * 100, self.d1.id, login='_carol'))
        self.assertFalse(self.d1.file_ids)

    def test_chunk_resume_and_isolation(self):
        self.authenticate(MARK + '_alice', MARK + '_alice')
        token = uuid.uuid4().hex

        def chunk(offset, data, **kwargs):
            return self._post('chunk', {'ufile': ('blob', data)}, **{'token': token, 'offset': offset, 'total': 6, **kwargs})

        self.assertEqual(chunk(0, b'abc'), {'received': 3})
        self.assertEqual(chunk(0, b'abc'), {'received': 3})             # 重送同一段：不會接兩次
        self.assertIn('error', chunk(3, b'defg'))                       # 比說好的大
        self.assertIn('error', self._post('finish', token=token, total=6, name='a.txt'))     # 還沒傳完
        self.assertIn('error', chunk(0, b'x', token='../../etc/passwd'))
        # 別人拿到代號也接不到這個檔案
        self.authenticate(MARK + '_dave', MARK + '_dave')
        self.assertIn('error', self._post('finish', token=token, total=3, name='a.txt'))
        self.authenticate(MARK + '_alice', MARK + '_alice')
        self.assertEqual(chunk(3, b'def'), {'received': 6})
        result = self._post('finish', token=token, total=6, name='a.txt')
        self.assertEqual(base64.b64decode(self.env['dms.file'].browse(result['id']).content), b'abcdef')

    def test_stale_parts_are_removed(self):
        File = self.env['dms.file']
        old, new = File._qy_part_path('a' * 32), File._qy_part_path('b' * 32)
        for path in (old, new):
            with open(path, 'wb') as part:
                part.write(b'x')
        self.addCleanup(os.unlink, new)
        os.utime(old, (0, 0))
        File._qy_gc_upload_parts()
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))

    def test_opening_a_file_does_not_read_its_content(self):
        with patch.object(dms_file_chunk, 'UPLOAD_IN_MEMORY_MAX_BYTES', 1000):
            file = self._uploaded('a.mp4', os.urandom(5000))
        self.env.invalidate_all()
        with self._no_read():
            values = file.with_user(self.alice).with_context(bin_size=True).web_read(
                {'content': {}, 'name': {}, 'extension': {}, 'save_type': {}, 'migration': {}, 'image_1920': {}})
            file.with_user(self.alice).qy_rename('b.mp4')
            self.env.flush_all()
        self.assertEqual(values[0]['content'], b'4.88 Kb')

    def test_svg_from_normal_user(self):
        self._uploaded('圖.svg', b'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"></svg>')

    def _no_read(self):
        # 用一般函式，不用 Mock：Mock 什麼屬性都有，Odoo 刪資料時會把它誤認成刪除檢查而呼叫它
        def refuse(*args):
            raise AssertionError('讀了內容')
        return patch.object(self.env.registry['ir.attachment'], '_file_read', refuse)

    def test_large_copy_version_and_share_do_not_read_content(self):
        content = os.urandom(5000)
        with patch.object(dms_file_chunk, 'UPLOAD_IN_MEMORY_MAX_BYTES', 1000):
            file = self._uploaded('a.mp4', content, self.d1.id).with_user(self.alice)
            self.env.invalidate_all()
            with self._no_read():
                copy = file.copy()
                file.qy_upload_version('新.txt', base64.b64encode(b'new'))
                self.env.flush_all()
            token = copy.sudo()._portal_ensure_token()
            self.authenticate(None, None)
            with self._no_read():
                response = self.url_open(f'/my/dms/file/{copy.id}/download?access_token={token}')
                denied = self.url_open(f'/my/dms/file/{copy.id}/download?access_token=wrong')
        self.assertEqual(base64.b64decode(copy.content), content)
        self.assertEqual(base64.b64decode(file.content), b'new')
        self.assertEqual(base64.b64decode(file.qy_version_ids.content), content)
        self.assertEqual(response.content, content)
        self.assertIn('attachment', response.headers['Content-Disposition'])
        self.assertNotEqual(denied.content, content)

    def test_finish_twice_gives_the_same_file(self):
        self.authenticate(MARK + '_alice', MARK + '_alice')
        token = uuid.uuid4().hex
        self._post('chunk', {'ufile': ('blob', b'abc')}, token=token, offset=0, total=3)
        first = self._post('finish', token=token, total=3, name='a.txt')
        self.assertEqual(self._post('finish', token=token, total=3, name='a.txt'), first)

    def test_limit_never_exceeds_what_odoo_can_store(self):
        self.env['ir.config_parameter'].set_param('dms.binary_max_size', '99999')
        self.assertLess(self.env['dms.file']._get_binary_max_size() * 1024 * 1024, 2 ** 31)

    def test_checksum_from_chunks(self):
        """指紋跟內容走：內容一樣就一樣、改一個字就不同；分段紀錄缺了會退回重讀。"""
        File = self.env['dms.file'].with_user(self.alice)
        checksums = []
        for number, content in enumerate([b'aaabbb', b'aaabbb', b'aaabbc', b'aaabbb']):
            token = uuid.uuid4().hex
            for offset in (0, 3):
                File._qy_append_chunk(token, offset, 6, io.BytesIO(content[offset:offset + 3]))
            path = File._qy_part_path(token)
            if number == 3:
                os.unlink(path + '.sha1')
            with open(path, 'rb') as part:
                checksums.append(File._qy_part_checksum(part, path, 6))
            os.unlink(path)
            if number != 3:
                os.unlink(path + '.sha1')
        self.assertEqual(checksums[0], checksums[1])
        self.assertNotEqual(checksums[0], checksums[2])
        self.assertEqual(checksums[3], self.env['ir.attachment']._compute_checksum(b'aaabbb'))

    def test_same_folder_name_many_times(self):
        """每家公司各有一個「未分類」；丟掉再開、開同名的最上層資料夾，都不能撞到群組名稱不可重複的限制。"""
        companies = self.env.company + self.company2 + self.env['res.company'].create({'name': MARK + ' 公司三'})
        inboxes = [company._qy_dms_get_inbox() for company in companies]
        self.assertEqual(len({inbox.id for inbox in inboxes}), 3)
        for _round in range(3):
            self.env.company._qy_dms_get_inbox().with_user(self.alice).action_qy_trash()
            self._uploaded('a.txt', b'a')
        groups = [self.env.company._qy_dms_create_root(MARK + ' 同名').qy_internal_group_id.name
                  for _number in range(1)] + [companies[1]._qy_dms_create_root(MARK + ' 同名').qy_internal_group_id.name]
        self.assertEqual(len(set(groups)), 2)
