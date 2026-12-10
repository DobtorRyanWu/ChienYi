# -*- coding: utf-8 -*-
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""spreadsheet.abstract 擴充：取出／複製「現在的內容」。

OCA 的一份試算表，現在的內容＝``spreadsheet_raw``（上次存檔的底稿）＋
``spreadsheet.oca.revision``（存檔之後、還沒併回底稿的協作操作，存檔時會被清掉）。
只複製底稿會漏掉正在編輯中的內容，所以複製與快照都要兩者一起帶。
"""
import base64
import json

from odoo import models

# OCA send_spreadsheet_message 的訊息種類 → 要對試算表檢查的權限（與 spreadsheet_oca/models/spreadsheet_abstract.py 一致）
SPREADSHEET_MESSAGE_ACCESS = {
    'REVISION_UNDONE': 'write', 'REMOTE_REVISION': 'write', 'REVISION_REDONE': 'write', 'SNAPSHOT': 'write',
    'CLIENT_JOINED': 'read', 'CLIENT_LEFT': 'read', 'CLIENT_MOVED': 'read',
}


class SpreadsheetAbstract(models.AbstractModel):
    _inherit = 'spreadsheet.abstract'

    # 協作操作列的存取原則（權限開關表段 3b，2026-12-10，審查筆記 PARTNER_APP_spreadsheet.md 變更 A）：
    # spreadsheet.oca.revision 的內容＝整份試算表，OCA 對它「所有內部帳號全開、沒有記錄規則」，也沒有公司欄位，
    # 別家公司的受限帳號（rule_scope 白名單不放這張表）不可以直接讀寫。所以所有碰操作列的路徑都改成
    # 「先對試算表本身 check_access（讀或寫），通過了才用 sudo 讀寫操作列」，而且只動這一份試算表的列。
    # 一般帳號本來就讀寫得到操作列：這裡只是把同樣的讀寫換成 sudo，範圍（這一份）與前置檢查不變，行為不變。
    # 不可以倒過來「先 sudo 再讓 OCA 檢查」：sudo 下 check_access 永遠通過。

    def _workspace_pending_revisions(self):
        """本記錄還沒併回底稿的協作操作列（依建立順序）。

        不用 spreadsheet_revision_ids：它的反向欄位是整數 res_id（不是 Many2one），
        同一個交易裡新增操作列後 ORM 不會更新它的快取，會讀到舊的空值。
        先對本記錄檢查讀取權，再 sudo 搜尋操作列（受限帳號讀不到操作列表，不 sudo 會靜默讀成空，
        內容就缺了未合併的操作）；呼叫端若已用 sudo 的記錄呼叫（呼叫端先檢查過寫入權），這裡的檢查自然略過。
        """
        self.ensure_one()
        self.check_access('read')
        return self.env['spreadsheet.oca.revision'].sudo().search(
            [('model', '=', self._name), ('res_id', '=', self.id)], order='id',
        )

    def get_spreadsheet_data(self):
        """編輯器開檔：OCA 以呼叫者身分讀操作列，受限帳號會靜默讀成空（開在舊底稿上、存檔會蓋掉未合併操作）。
        super 先以呼叫者身分讀名稱與底稿（沒有讀取權會丟 AccessError），這裡再補一次 check_access('read')，
        通過後才以 sudo 重讀這一份的操作列。模式（唯讀／可編輯）仍是 super 以呼叫者身分算出的。"""
        data = super().get_spreadsheet_data()
        self.check_access('read')
        data['revisions'] = [
            dict(
                json.loads(revision.commands),
                nextRevisionId=revision.next_revision_id,
                serverRevisionId=revision.server_revision_id,
            )
            for revision in self.env['spreadsheet.oca.revision'].sudo().search(
                [('model', '=', self._name), ('res_id', '=', self.id)])  # 預設排序同 One2many；不走欄位快取（上面已被呼叫者身分讀成空）
        ]
        return data

    def send_spreadsheet_message(self, message, access_token=None):
        """編輯器每個操作都送這支：OCA 檢查權限後以呼叫者身分建操作列，受限帳號會被操作列表擋下。
        這裡照 OCA 的對應表先檢查（送操作／快照要寫入權、游標類要讀取權），通過了才用 sudo 呼叫 OCA 原本的實作
        （建這一份的操作列＋bus 廣播）。沒檢查過的訊息種類原樣交給 OCA（它不會建任何東西、回 False）。
        sudo 不改 uid，操作列的建立者仍是本人。"""
        self.ensure_one()
        operation = SPREADSHEET_MESSAGE_ACCESS.get(message["type"])
        if operation is None:
            return super().send_spreadsheet_message(message, access_token=access_token)
        self._check_access_spreadsheet(operation)
        return super(SpreadsheetAbstract, self.sudo()).send_spreadsheet_message(message, access_token=access_token)

    def write(self, vals):
        """存檔（寫 spreadsheet_raw）：OCA 在寫入前以呼叫者身分清掉未合併的操作列，受限帳號讀不到所以清不掉，
        舊操作列會留著，下一個讀得到的人開檔會重播一次、內容壞掉。super 已確認寫入權並完成寫入，
        之後再以 sudo 清這一批的操作列（一般帳號 OCA 已清過，這裡找不到東西，等於沒做事）。"""
        result = super().write(vals)
        if 'spreadsheet_raw' in vals and not self.env.su:
            self._workspace_revisions_of_self().unlink()
        return result

    def _workspace_revisions_of_self(self):
        """這批記錄所有的協作操作列（sudo：呼叫端已先過刪除權限，且前台帳號讀不到操作列）。"""
        return self.env['spreadsheet.oca.revision'].sudo().search(
            [('model', '=', self._name), ('res_id', 'in', self.ids)],
        )

    def _workspace_binary_from_raw(self, raw):
        """底稿 dict → spreadsheet_binary_data 的值（編碼方式同 OCA 的 _inverse_spreadsheet_raw）。

        建立記錄時直接給 binary、不給 spreadsheet_raw：後者是反向欄位，ORM 會在建立後補一次 write，
        只有「建立」權、沒有「寫入」權的人（一般使用者對模板）會在那一步被擋。
        """
        return base64.encodebytes(json.dumps(raw or {}).encode('utf-8'))

    def _workspace_content_snapshot(self):
        """回傳 (底稿 dict, 未合併操作 list)。

        操作的格式與 ``get_spreadsheet_data()['revisions']`` 相同（OCA
        spreadsheet_abstract.py 的組法），可以直接餵給 o-spreadsheet 的 Model 重播。
        不直接呼叫 get_spreadsheet_data()：它還會算權限模式、幣別、語系，這裡用不到。
        """
        self.ensure_one()
        revisions = [
            dict(
                json.loads(revision.commands),
                nextRevisionId=revision.next_revision_id,
                serverRevisionId=revision.server_revision_id,
            )
            for revision in self._workspace_pending_revisions()
        ]
        return self.spreadsheet_raw or {}, revisions

    def _workspace_copy_revisions_to(self, target):
        """把本記錄未合併的操作列複製到 target（另一筆 spreadsheet.abstract 記錄）。

        只給「target 是呼叫端在同一個方法裡剛建立的記錄」時用（從模板建立、另存為模板）：
        操作列以 sudo 建立，因為一般使用者對自己剛另存出來的模板只有建立權、沒有寫入權，
        不 sudo 會被操作列守衛（spreadsheet_oca_revision.py）擋下。來源的操作列仍以呼叫者身分讀。
        """
        self.ensure_one()
        target.ensure_one()
        vals_list = [{
            'model': target._name,
            'res_id': target.id,
            'type': revision.type,
            'client_id': revision.client_id,
            'server_revision_id': revision.server_revision_id,
            'next_revision_id': revision.next_revision_id,
            'commands': revision.commands,
        } for revision in self._workspace_pending_revisions()]
        if vals_list:
            self.env['spreadsheet.oca.revision'].sudo().create(vals_list)
