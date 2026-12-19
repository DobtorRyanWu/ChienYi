# -*- coding: utf-8 -*-

from odoo import api, fields, models


class SupervisionProjectStateWizard(models.TransientModel):
    """工程停工／復工／終止共用一個精靈（一張暫存表，不是三張；2026-12-20）。

    精靈只負責收日期與原因；真正的狀態轉換在工程的 action_suspend／action_resume／action_terminate。
    """
    _name = 'supervision.project.state.wizard'
    _description = '工程停工／復工／終止'

    project_id = fields.Many2one('project.project', string='工程案件', required=True)
    mode = fields.Selection([
        ('suspend', '停工'),
        ('resume', '復工'),
        ('terminate', '終止'),
    ], required=True)

    suspend_date = fields.Date(string='停工日', default=fields.Date.context_today)
    suspend_reason = fields.Text(string='停工原因')
    open_suspend_date = fields.Date(string='本次停工日', compute='_compute_open_suspension')
    open_suspend_reason = fields.Text(string='本次停工原因', compute='_compute_open_suspension')
    resume_date = fields.Date(string='復工日', default=fields.Date.context_today)
    termination_date = fields.Date(string='終止日期', default=fields.Date.context_today)

    @api.depends('project_id')
    def _compute_open_suspension(self):
        for wiz in self:
            line = wiz.project_id.suspension_ids.filtered(lambda s: not s.resume_date)[:1]
            wiz.open_suspend_date = line.suspend_date
            wiz.open_suspend_reason = line.reason

    def action_confirm(self):
        self.ensure_one()
        project = self.project_id
        if self.mode == 'suspend':
            project.action_suspend(self.suspend_date, self.suspend_reason)
        elif self.mode == 'resume':
            project.action_resume(self.resume_date)
        else:
            project.action_terminate(self.termination_date)
        return {'type': 'ir.actions.act_window_close'}
