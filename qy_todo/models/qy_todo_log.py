# -*- coding: utf-8 -*-
from odoo import _, fields, models

from .week_utils import PLAN_SLOTS  # noqa: F401  （給其他檔案從這裡取用時保持單一來源）

IMPORTANCE = [('normal', '一般'), ('important', '重要')]
URGENCY = [('flexible', '彈性'), ('standard', '標準'), ('urgent', '緊急')]
LOG_STATES = [('done', '已完成'), ('cancelled', '已取消')]

# 排程紀錄的種類：計畫日期怎麼變的
SCHEDULE_FIRST = 'schedule'         # 從「等待排程」排進某一天
SCHEDULE_MOVE = 'move'              # 拖到別天或直接改日期
SCHEDULE_POSTPONE = 'postpone'      # 按「延期」（會累計延期次數）
SCHEDULE_UNSCHEDULE = 'unschedule'  # 退回「等待排程」
SCHEDULE_KINDS = [
    (SCHEDULE_FIRST, '排入'),
    (SCHEDULE_MOVE, '改排'),
    (SCHEDULE_POSTPONE, '延期'),
    (SCHEDULE_UNSCHEDULE, '退回等待'),
]


class QyTodoLog(models.Model):
    """待辦的完成／取消紀錄。

    mail.activity 完成後，活動類型沒勾「保留已完成」的會被核心直接刪掉；
    週報與歷史不能靠活動本身，所以在完成的當下另外記一筆。
    """
    _name = 'qy.todo.log'
    _description = '待辦完成紀錄'
    _order = 'done_date desc, id desc'

    name = fields.Char(string='摘要', required=True)
    user_id = fields.Many2one('res.users', string='負責人', required=True, index=True, ondelete='cascade')
    state = fields.Selection(LOG_STATES, string='結果', required=True, default='done', index=True)
    done_date = fields.Date(string='完成日期', required=True, default=fields.Date.context_today, index=True)
    plan_date = fields.Date(string='計畫日期', index=True)
    date_deadline = fields.Date(string='截止日期')
    estimated_hours = fields.Float(string='預估工時')
    actual_hours = fields.Float(string='實際工時')
    postpone_count = fields.Integer(string='延期次數')
    importance = fields.Selection(IMPORTANCE, string='重要性')
    urgency = fields.Selection(URGENCY, string='緊急程度')
    activity_type_id = fields.Many2one('mail.activity.type', string='類型', ondelete='set null')
    res_model = fields.Char(string='來源模型', index=True)
    res_id = fields.Many2oneReference(string='來源編號', model_field='res_model', index=True)
    res_name = fields.Char(string='來源文件')
    project_id = fields.Many2one('project.project', string='專案', ondelete='set null')
    feedback = fields.Text(string='說明', help='完成時寫的說明，或取消的原因。')

    def action_open_document(self):
        """開啟來源文件；來源已被刪除就明講，不要丟出看不懂的錯誤"""
        self.ensure_one()
        if not self.res_model or not self.res_id or self.res_model not in self.env:
            return self._notify_missing_document()
        record = self.env[self.res_model].browse(self.res_id).exists()
        if not record:
            return self._notify_missing_document()
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.res_model,
            'res_id': self.res_id,
            'views': [(False, 'form')],
            'target': 'current',
        }

    def _notify_missing_document(self):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'type': 'warning', 'message': _('來源文件已經不存在。'), 'sticky': False},
        }


class QyTodoPostponeLog(models.Model):
    """待辦的排程紀錄：計畫日期每變一次記一筆（排入、改排、延期、退回等待）。

    模型名稱沿用最早只記延期時的 qy.todo.postpone.log，避免改名要搬表；
    舊資料在加上 kind 欄位時會帶預設值「延期」，正好符合它們的來歷。
    """
    _name = 'qy.todo.postpone.log'
    _description = '待辦排程紀錄'
    _order = 'id desc'

    activity_id = fields.Many2one('mail.activity', string='待辦', ondelete='set null', index=True)
    name = fields.Char(string='摘要', required=True)
    kind = fields.Selection(SCHEDULE_KINDS, string='種類', required=True, default=SCHEDULE_POSTPONE, index=True)
    user_id = fields.Many2one('res.users', string='操作的人', required=True, default=lambda self: self.env.user,
                              ondelete='cascade', index=True)
    from_date = fields.Date(string='原計畫日期')
    to_date = fields.Date(string='新計畫日期')
    reason = fields.Char(string='原因')
