# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).

"""「未分類」收件資料夾：上傳時沒選資料夾，檔案就放這裡。每家公司一個，公司內部的人都看得到、都能整理。"""
from odoo import SUPERUSER_ID, api, fields, models
from odoo.tools.misc import clean_context

from ..constants import ACCESS_EDIT, INBOX_NAME, INBOX_STORAGE_NAME


class DmsDirectory(models.Model):
    _inherit = 'dms.directory'

    # 記在資料夾上，不在 res.company 加欄位：公司資料每一頁都會讀，換版時新程式先上、資料庫後升，
    # 中間那幾分鐘公司多一個還不存在的欄位，整個站都打不開
    qy_is_inbox = fields.Boolean('收件資料夾', copy=False, readonly=True, index='btree_not_null',
                                 help='上傳時沒選資料夾，檔案就放這裡。')


class ResCompany(models.Model):
    _inherit = 'res.company'

    def _qy_dms_storage(self):
        """自動建立的最上層資料夾用的儲存區（每家公司一個，存在 filestore）。"""
        self.ensure_one()
        # 用系統身分：一般使用者沒有建立儲存區的權限；內容固定，不吃使用者輸入
        Storage = self.env['dms.storage'].with_user(SUPERUSER_ID)
        domain = [('name', '=', INBOX_STORAGE_NAME), ('company_id', '=', self.id),
                  ('save_type', '=', 'file'), ('is_hidden', '=', False)]
        return Storage.search(domain, limit=1) or Storage.create(
            {'name': INBOX_STORAGE_NAME, 'company_id': self.id, 'save_type': 'file'})

    def _qy_dms_create_root(self, name, **extra):
        """建立一個公司內部都能用的最上層資料夾。

        用系統身分建立，存取群組的擁有者才會是系統；否則核心「自己建的群組自己能改」的規則，
        會讓第一個上傳的人可以改掉全公司的權限。
        """
        self.ensure_one()
        directory = self.env['dms.directory'].with_user(SUPERUSER_ID).with_context(clean_context(self.env.context)).create({
            'name': name, 'is_root_directory': True, 'storage_id': self._qy_dms_storage().id,
            'qy_internal_access': ACCESS_EDIT, **extra,
        })
        # 文件模組用 SQL 直接查存取群組；不先寫進資料庫，接著放檔案的人會被當成沒有權限
        self.env.flush_all()
        return directory

    def _qy_dms_get_inbox(self, create=True):
        """回傳收件資料夾；被刪掉、丟進垃圾桶或封存了就重建一個。"""
        self.ensure_one()
        # sudo：看不到這個資料夾的人也要找得到它，放不放得進去由建檔時的權限決定
        inbox = self.env['dms.directory'].sudo().with_context(active_test=True).search(
            [('qy_is_inbox', '=', True), ('company_id', '=', self.id)], order='id', limit=1)
        if not inbox and create:
            # 兩個人同時第一次上傳：碰一下公司這一筆，後到的會遇到序列化衝突，Odoo 自動重試時就看得到前一個人建的
            self.env.cr.execute('UPDATE res_company SET write_date = write_date WHERE id = %s', (self.id,))
            inbox = self._qy_dms_create_root(INBOX_NAME, qy_is_inbox=True)
        return self.env['dms.directory'].browse(inbox.id)


class DmsFile(models.Model):
    _inherit = 'dms.file'

    directory_id = fields.Many2one(default=lambda self: self._qy_default_directory_id())

    @api.model
    def _qy_default_directory_id(self):
        return self.env.company._qy_dms_get_inbox(create=False).id
