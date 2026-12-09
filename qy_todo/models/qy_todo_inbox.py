# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class QyTodoInbox(models.Model):
    """每人一筆的「個人待辦收件匣」：獨立待辦（不屬於任何文件）的載體。

    mail.activity 一定要掛在某筆記錄上（res_model_id 必填、res_id 有資料庫約束不可為 0，
    見核心 mail/models/mail_activity.py）。以前借用一筆私人任務當載體，副作用是
    「專案」與「待辦事項」裡多出一堆空殼任務；工程庫的任務還會被自動編工項編號。
    改成每人一筆收件匣，獨立待辦就不再碰任務。
    繼承 mail.thread：核心建立活動時會訂閱文件、發通知，載體要能接住。
    """
    _name = 'qy.todo.inbox'
    _description = '個人待辦收件匣'
    _inherit = ['mail.thread', 'mail.activity.mixin']

    name = fields.Char(string='名稱', compute='_compute_name', store=True)
    user_id = fields.Many2one('res.users', string='擁有者', required=True, index=True, ondelete='cascade')

    _sql_constraints = [
        ('user_uniq', 'unique(user_id)', '每位使用者只能有一個個人待辦收件匣。'),
    ]

    @api.depends('user_id.name')
    def _compute_name(self):
        for inbox in self:
            inbox.name = _('%s 的個人待辦', inbox.user_id.name or '')

    @api.model
    def _qy_get_for_user(self, user):
        """取得某位使用者的收件匣，沒有就建立；回傳時換回呼叫者的環境。

        建立用 sudo：收件匣是系統自動長出來的，替別人開待辦時對方的收件匣也許還不存在，
        不該因為呼叫者沒有建立權限而失敗。之後的讀寫仍照呼叫者本人的權限檢查。
        """
        inbox = self.sudo().search([('user_id', '=', user.id)], limit=1)
        if not inbox:
            inbox = self.sudo().with_context(mail_create_nolog=True, mail_create_nosubscribe=True).create(
                {'user_id': user.id})
        return self.browse(inbox.id)
