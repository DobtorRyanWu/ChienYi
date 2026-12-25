# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
from odoo import models

from ..constants import TRASH_MODELS


class IrBinary(models.AbstractModel):
    _inherit = 'ir.binary'

    def _record_to_stream(self, record, field_name):
        """垃圾桶裡的檔案／資料夾：就算是憑分享連結拿到的，送出內容前改用真正的使用者再驗一次讀取權。

        為什麼擋在這裡：比對分享連結的地方不只一處。現成文件模組走 check_access_token（那一處已經擋了）；
        站上若另外裝了「編輯器插入文件」的模組，它自己比對連結、不經過 check_access_token。
        /web/content、/web/image 不管走哪一處，最後都從這裡把內容送出去。
        """
        # record.env.su：連結比對通過後，紀錄是換成系統身分交過來的
        if record._name in TRASH_MODELS and record.env.su and record.filtered('qy_trashed_date'):
            # with_env：換回呼叫端的身分（登入的人；沒登入就是訪客）。本來就讀得到的人照樣開得了。
            # active_test=False：垃圾桶裡的紀錄是停用的，現成模組的權限檢查用搜尋來判斷，
            # 不帶這個就連有權限的人也一律被判成讀不到
            record.with_env(self.env).with_context(active_test=False).check_access('read')
        if record._name == 'dms.file' and field_name == 'content':
            # 存在 filestore 的檔案直接從硬碟送：影片拖時間軸時瀏覽器會一段一段要，
            # 走計算欄位的話，每要一段都得把整個檔案讀進記憶體再編碼一次。讀取權在呼叫這裡之前已經驗過
            stored = self.env['ir.attachment'].sudo().search([
                ('res_model', '=', 'dms.file'), ('res_id', '=', record.id), ('res_field', '=', 'content_file')], limit=1)
            if stored:
                return super()._record_to_stream(record, 'content_file')
        return super()._record_to_stream(record, field_name)
