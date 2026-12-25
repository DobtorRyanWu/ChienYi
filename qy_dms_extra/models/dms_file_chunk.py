# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
"""大檔案：切段收下來，接好後直接放進 filestore，全程不把整個檔案讀進記憶體。

幾個站共用同一個容器，一個人傳 500 MB 不能把大家的記憶體吃光。
"""
import base64
import contextlib
import fcntl
import hashlib
import logging
import os
import re
import shutil
import time

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import config
from odoo.tools.mimetypes import guess_mimetype

from ..constants import (
    BYTES_PER_MB, DIGEST_SUFFIX, HASH_BLOCK_BYTES, LOG_PREFIX, MIME_HEAD_BYTES, UPLOAD_DIR, UPLOAD_IN_MEMORY_MAX_BYTES,
    UPLOAD_MIN_FREE_BYTES, UPLOAD_STALE_SECONDS, UPLOAD_TOKEN_REGEX,
)

_logger = logging.getLogger(__name__)


class SizedBinary(fields.Binary):
    """畫面只要顯示檔案大小時，直接拿附件記的大小。

    核心對計算出來的檔案欄位，是先把整個內容讀出來再量長度：開一次 500 MB 影片的檔案頁就要吃掉一倍半以上的記憶體。
    """

    def compute_value(self, records):
        rest = records
        if records.env.context.get('bin_size'):
            for record in records:
                size = record.content_file          # 這個欄位存成附件，帶 bin_size 時只會讀到大小
                if size:
                    records.env.cache.set(record, self, self.convert_to_cache(size, record), check_dirty=False)
                    rest -= record
        if rest:
            super().compute_value(rest)


def create_stored_attachment(record, field_name, store_fname, checksum, size, mimetype):
    """替附件型的檔案欄位建一筆附件，內容指向 filestore 裡已經有的檔案。"""
    env = record.env
    # sudo：欄位內容的附件一律由系統建立；呼叫的人要先驗過紀錄本身的權限
    Attachment = env['ir.attachment'].sudo()
    key = {'res_model': record._name, 'res_id': record.id, 'res_field': field_name}
    Attachment.search([(name, '=', value) for name, value in key.items()]).unlink()
    attachment = Attachment.create({'name': field_name, 'type': 'binary', 'mimetype': mimetype, **key})
    # 核心不讓 ORM 直接寫這幾個欄位（它要自己從內容算），內容已經在硬碟上，所以直接寫資料表
    attachment.flush_recordset()
    env.cr.execute(
        'UPDATE ir_attachment SET store_fname=%s, checksum=%s, file_size=%s, db_datas=NULL WHERE id=%s',
        (store_fname, checksum, size, attachment.id))
    attachment.invalidate_recordset()
    record.invalidate_recordset()


class DmsFile(models.Model):
    _inherit = 'dms.file'

    content = SizedBinary()
    qy_upload_token = fields.Char('上傳代號', copy=False, readonly=True, index='btree_not_null')

    # ------------------------------------------------------------------
    # 收
    # ------------------------------------------------------------------
    def _qy_upload_folder(self):
        folder = os.path.join(config['data_dir'], UPLOAD_DIR, self.env.cr.dbname)
        os.makedirs(folder, mode=0o700, exist_ok=True)
        return folder

    @api.model
    def _qy_part_path(self, token):
        """暫存檔的路徑：檔名帶使用者編號，拿到別人的代號也碰不到別人的檔案。"""
        if not re.fullmatch(UPLOAD_TOKEN_REGEX, token or ''):
            raise UserError(_('上傳代號不正確，請重新上傳。'))
        return os.path.join(self._qy_upload_folder(), f'{self.env.uid}-{token}.part')

    @api.model
    def _qy_check_upload_size(self, size):
        max_mb = self._get_binary_max_size()
        if size > max_mb * BYTES_PER_MB:
            raise UserError(_('檔案太大，上限是 %s MB。', max_mb))

    @api.model
    def _qy_append_chunk(self, token, offset, total, stream):
        """接上一段，回傳目前收到幾個位元組。

        位置對不上就不寫、只回目前的進度：網路斷掉時，瀏覽器不知道上一段到底有沒有收到，靠這個接著傳。
        """
        self._qy_check_upload_size(total)
        path = self._qy_part_path(token)
        if not offset and shutil.disk_usage(os.path.dirname(path)).free < total + UPLOAD_MIN_FREE_BYTES:
            _logger.error('%s: 硬碟空間不足，不收 %s 位元組的檔案', LOG_PREFIX, total)
            raise UserError(_('主機的硬碟空間不夠，請通知系統管理員。'))
        with open(path, 'ab') as part:
            fcntl.flock(part, fcntl.LOCK_EX)
            received = part.seek(0, os.SEEK_END)
            if received == offset:
                digest = hashlib.sha1()
                while block := stream.read(HASH_BLOCK_BYTES):
                    part.write(block)
                    digest.update(block)
                received = part.tell()
                if received > total:                # 送來的比說好的多：退回這一段之前
                    part.truncate(offset)
                    raise UserError(_('上傳的內容跟檔案大小對不上，請重新上傳。'))
                part.flush()
                with open(path + DIGEST_SUFFIX, 'a', encoding='ascii') as digests:
                    digests.write(f'{offset} {received} {digest.hexdigest()}\n')
        return received

    # ------------------------------------------------------------------
    # 建檔
    # ------------------------------------------------------------------
    @api.model
    def _qy_create_from_part(self, token, name, total, get_directory):
        """把收齊的檔案建成文件；還有另一個請求正在處理同一個檔案時回傳 None。

        大檔要算一陣子，中途斷線時瀏覽器會再送一次同一個代號：已經建好就回同一筆，不會多出一份。
        """
        path = self._qy_part_path(token)
        # sudo：代號加本人編號查自己剛傳的那一筆
        done = self.sudo().with_context(active_test=False).search(
            [('qy_upload_token', '=', token), ('create_uid', '=', self.env.uid)], limit=1)
        if done:
            return done.sudo(False)
        try:
            part = open(path, 'rb')
        except FileNotFoundError:
            raise UserError(_('檔案沒有傳完整，請重新上傳。')) from None
        try:
            fcntl.flock(part, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            part.close()
            return None
        # 鎖要握到交易結束，另一個請求才看得到結果
        self.env.cr.postcommit.add(part.close)
        self.env.cr.postrollback.add(part.close)
        if not os.path.exists(path):                # 等鎖的空檔，另一個請求剛好做完
            return None
        if os.path.getsize(path) != total:
            raise UserError(_('檔案沒有傳完整，請重新上傳。'))
        self._qy_check_upload_size(total)
        directory = get_directory()
        vals = {'name': self._qy_free_name(name, directory), 'directory_id': directory.id}
        # 單據附件的資料夾由文件模組自己建附件，只能走原本的方式
        linked = directory.sudo().storage_id.save_type == 'attachment'      # sudo：只讀儲存方式
        if total <= UPLOAD_IN_MEMORY_MAX_BYTES:
            record = self.create(dict(vals, content=base64.b64encode(part.read())))
        elif linked:
            raise UserError(_('單據附件的資料夾，單檔上限是 %s MB；更大的請放一般資料夾。',
                              UPLOAD_IN_MEMORY_MAX_BYTES // BYTES_PER_MB))
        else:
            record = self.create(dict(vals, content=base64.b64encode(b'')))
            record._qy_link_filestore(part, path, total)
        # sudo：只寫本模組自己的欄位
        record.sudo().write({'qy_upload_token': token})
        record.flush_recordset()
        # 交易確定成功才刪暫存檔；中途要重試的話還讀得到
        def remove_parts():
            for name in (path, path + DIGEST_SUFFIX):
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(name)
        self.env.cr.postcommit.add(remove_parts)
        return record

    def _qy_link_filestore(self, part, path, size):
        """把收好的檔案接進 filestore，當成這個檔案的內容（建立權限在 create 時已經驗過）。"""
        head = part.read(MIME_HEAD_BYTES)
        checksum = self._qy_part_checksum(part, path, size)
        # sudo：欄位內容的附件一律由系統建立，核心存二進位欄位時也是這樣
        Attachment = self.env['ir.attachment'].sudo()
        store_fname = f'{checksum[:2]}/{checksum}'
        target = Attachment._full_path(store_fname)
        if not os.path.exists(target):
            os.makedirs(os.path.dirname(target), exist_ok=True)
            Attachment._mark_for_gc(store_fname)    # 交易失敗的話，核心的清理排程會收掉
            try:
                os.link(path, target)
            except OSError:                         # 檔案系統不支援硬連結
                shutil.copyfile(path, target)
        elif os.path.getsize(target) != size:
            raise UserError(_('上傳失敗，請再試一次。'))
        self._qy_attach_stored(store_fname, checksum, size, guess_mimetype(head, default='application/octet-stream'))

    @api.model
    def _qy_part_checksum(self, part, path, size):
        """檔案的指紋（filestore 用它當檔名）：把收每一段時算好的指紋再合起來算一次。

        不重讀整個檔：2 GB 在硬碟忙的時候要兩分鐘，會超過 Odoo 單次請求的時限，處理到一半就被砍掉。
        紀錄對不上（例如寫到一半當機過）才退回老實重讀。
        """
        position, combined = 0, hashlib.sha1(b'qy-dms-chunks')
        try:
            with open(path + DIGEST_SUFFIX, encoding='ascii') as digests:
                for line in digests:
                    start, end, value = line.split()
                    if int(start) != position:
                        break
                    position = int(end)
                    combined.update(value.encode())
        except (OSError, ValueError):
            position = -1
        if position == size:
            return combined.hexdigest()
        _logger.info('%s: 分段紀錄對不上，重讀整個檔案算指紋', LOG_PREFIX)
        digest = hashlib.sha1()
        part.seek(0)
        while block := part.read(HASH_BLOCK_BYTES):
            digest.update(block)
        return digest.hexdigest()

    def _qy_attach_stored(self, store_fname, checksum, size, mimetype):
        """讓這個檔案的內容指向 filestore 裡已經有的檔案。"""
        self.ensure_one()
        create_stored_attachment(self, 'content_file', store_fname, checksum, size, mimetype)
        self.sudo().write({'size': size, 'checksum': checksum, 'mimetype': mimetype})
        self.invalidate_recordset()

    def _qy_stored_attachment(self):
        """大檔案存在 filestore 的那個附件；小檔案、存資料庫的回傳空的（照原本的方式處理就好）。"""
        self.ensure_one()
        if self.size <= UPLOAD_IN_MEMORY_MAX_BYTES:
            return self.env['ir.attachment']
        self.check_access('read')
        # sudo：讀取權剛驗過；欄位內容的附件一般使用者查不到
        return self.env['ir.attachment'].sudo().search([
            ('res_model', '=', self._name), ('res_id', '=', self.id), ('res_field', '=', 'content_file'),
            ('store_fname', '!=', False)], limit=1)

    # ------------------------------------------------------------------
    # 大檔案的複製、換版本：指向硬碟上同一份，不讀進記憶體，也不多占空間
    # ------------------------------------------------------------------
    def copy(self, default=None):
        result = self.browse()
        for record in self:
            stored = record._qy_stored_attachment()
            if stored and not {'content', 'content_file'} & set(default or {}):
                new = super(DmsFile, record).copy(dict(default or {}, content_file=False))
                new._qy_attach_stored(stored.store_fname, stored.checksum, stored.file_size, record.mimetype)
            else:
                new = super(DmsFile, record).copy(default)
            result += new
        return result

    def _qy_save_old_version(self):
        """把目前內容存成舊版本。"""
        self.ensure_one()
        stored = self._qy_stored_attachment()
        version = self.env['qy.dms.file.version'].create({
            'file_id': self.id, 'name': self.name, 'mimetype': self.mimetype, 'size': self.size,
            'content': base64.b64encode(b'') if stored else self.content or base64.b64encode(b''),
        })
        if stored:
            create_stored_attachment(
                version, 'content', stored.store_fname, stored.checksum, stored.file_size, self.mimetype)
        return version

    def action_migrate(self, should_logging=True):
        """「遷移」會把內容整個讀進來再寫進資料庫；大檔案留在 filestore，不搬。"""
        small = self.filtered(lambda f: f.size <= UPLOAD_IN_MEMORY_MAX_BYTES)
        return super(DmsFile, small).action_migrate(should_logging=should_logging)

    @api.autovacuum
    def _qy_gc_upload_parts(self):
        limit = time.time() - UPLOAD_STALE_SECONDS
        for entry in os.scandir(self._qy_upload_folder()):
            if entry.name.endswith(('.part', '.part' + DIGEST_SUFFIX)) and entry.stat().st_mtime < limit:
                os.unlink(entry.path)

    # ------------------------------------------------------------------
    # 現成模組只為了知道「有沒有內容」或副檔名，就把整個檔案讀進來；大檔案改名、搬移會卡住
    # ------------------------------------------------------------------
    @api.depends('content_binary', 'content_file')
    def _compute_save_type(self):
        for record in self:
            record.save_type = 'file' if record.with_context(bin_size=True).content_file else 'database'

    @api.depends('name', 'mimetype', 'content')
    def _compute_extension(self):
        named = self.filtered(lambda f: os.path.splitext(f.name or '')[1].strip('. '))
        for record in named:
            record.extension = os.path.splitext(record.name)[1][1:].strip().lower()
        super(DmsFile, self - named)._compute_extension()
