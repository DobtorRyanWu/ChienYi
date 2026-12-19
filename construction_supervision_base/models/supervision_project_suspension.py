# -*- coding: utf-8 -*-
"""工程停工紀錄（一次停工一列，可多次停工）。2026-12-20，照通報單停工紀錄
（construction_notification_slip.reservation.notification.slip.suspension）同一套寫法。

停工天數＝復工日 − 停工日（不含復工當天）。停工中就被終止的那一段，復工日留空、
天數算到終止日期（那一段沒有復工，但停工確實結束在終止那天）。

為什麼獨立一張表而不是在工程上放「累計停工天數」：天數由日期算出來才能驗算，
事後更正某一次的日期會自動重算；手動累加的天數改錯了系統無從發現。
"""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class SupervisionProjectSuspension(models.Model):
    _name = 'supervision.project.suspension'
    _description = '工程停工紀錄'
    _order = 'suspend_date, id'

    project_id = fields.Many2one(
        'project.project', string='工程案件',
        required=True, ondelete='cascade', index=True)

    suspend_date = fields.Date(string='停工日', required=True)

    resume_date = fields.Date(
        string='復工日',
        help='空白＝仍在停工中（或停工中就被終止）')

    reason = fields.Text(string='停工原因', required=True)

    note = fields.Char(string='備註')

    days = fields.Integer(
        string='停工天數',
        compute='_compute_days', store=True,
        help='復工日 − 停工日；停工中就被終止的算到終止日期；仍在停工中為 0（復工後才計入）')

    @api.depends('suspend_date', 'resume_date', 'project_id.state', 'project_id.termination_date')
    def _compute_days(self):
        for rec in self:
            end = rec.resume_date
            if not end and rec.project_id.state == 'terminated':
                end = rec.project_id.termination_date
            if rec.suspend_date and end:
                rec.days = max(0, (end - rec.suspend_date).days)
            else:
                rec.days = 0

    @api.constrains('suspend_date', 'resume_date', 'project_id')
    def _check_dates(self):
        for rec in self:
            project = rec.project_id
            if rec.resume_date and rec.resume_date < rec.suspend_date:
                raise ValidationError(
                    f'復工日（{rec.resume_date}）不可早於停工日（{rec.suspend_date}）')
            if project.actual_start_date and rec.suspend_date < project.actual_start_date:
                raise ValidationError(
                    f'停工日（{rec.suspend_date}）不可早於實際開工日（{project.actual_start_date}）')
            # 依停工日排序後，每一段都要在前一段復工之後才開始
            periods = project.suspension_ids.sorted(lambda s: (s.suspend_date, s.id))
            for prev, nxt in zip(periods, periods[1:]):
                if not prev.resume_date or nxt.suspend_date < prev.resume_date:
                    raise ValidationError(
                        f'{project.display_name}：停工期間重疊（{prev.suspend_date}～'
                        f'{prev.resume_date or "未復工"} 與 {nxt.suspend_date} 起）')
            project._check_suspension_consistency()

    def unlink(self):
        projects = self.mapped('project_id')
        if any(p.state == 'suspended' for p in projects):
            if self.filtered(lambda s: not s.resume_date and s.project_id.state == 'suspended'):
                raise UserError('停工中的工程不能刪除未復工的那一筆停工紀錄，請用「復工」')
        return super().unlink()
