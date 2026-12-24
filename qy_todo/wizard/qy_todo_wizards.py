# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.mail_activity import DUE_TIME_OPTIONS, PENALTY_FIELD_DIGITS, PENALTY_NONE
from ..models.qy_todo_log import IMPORTANCE, URGENCY
from ..models.week_utils import WEEK_START_CONTEXT_KEY, to_date, week_start_of

DEFAULT_POSTPONE_DAYS = 1


class QyTodoCreateWizard(models.TransientModel):
    _name = 'qy.todo.create.wizard'
    _description = '新增待辦'

    summary = fields.Char(string='要做什麼', required=True)
    user_id = fields.Many2one('res.users', string='負責人', required=True, default=lambda self: self.env.user,
                              domain=[('share', '=', False)])
    plan_date = fields.Date(string='計畫日期', default=lambda self: self._default_plan_date(),
                            help='打算哪一天做；留空就先放在「等待排程」。')
    date_deadline = fields.Date(string='截止日期', required=True, default=fields.Date.context_today)
    due_time = fields.Selection(DUE_TIME_OPTIONS, string='時間',
                                help='截止日期當天的幾點（可不填）。有填的話，行事曆會把這筆排在那個時段。')
    notify = fields.Boolean(string='到時間通知', default=True,
                            help='到了那個時間，通知負責人（畫面右上跳提示，同時進收件匣）。')
    estimated_hours = fields.Float(string='預估工時')
    importance = fields.Selection(IMPORTANCE, string='重要性', default='normal', required=True)
    urgency = fields.Selection(URGENCY, string='緊急程度', default='standard', required=True)
    project_id = fields.Many2one('project.project', string='專案')
    # 逾期違約金（1.10.0）：選項與金額的位數跟待辦本身同一份（別的模組加的依據這裡也選得到）
    penalty_basis = fields.Selection(
        selection=lambda self: self.env['mail.activity']._fields['qy_penalty_basis']._description_selection(self.env),
        string='違約金計算方式', default=PENALTY_NONE, required=True,
        help='這件事逾期時，違約金怎麼計算。每日定額：法規或契約明定每日金額，自行填入。')
    penalty_daily = fields.Float(string='每日違約金', digits=PENALTY_FIELD_DIGITS,
                                 help='逾期每日計罰的違約金（元）。選「每日定額」才要填。')
    penalty_note = fields.Char(string='依據條款', help='法規或契約的條款（可不填）。')
    note = fields.Html(string='說明')

    @api.model
    def _default_plan_date(self):
        """在看板上看的是本週 → 預設今天；看的是別週 → 預設那一週的週一"""
        today = fields.Date.context_today(self)
        viewing = to_date(self.env.context.get(WEEK_START_CONTEXT_KEY))
        if viewing and week_start_of(viewing) != week_start_of(today):
            return week_start_of(viewing)
        return today

    @api.onchange('plan_date')
    def _onchange_plan_date(self):
        if self.plan_date and (not self.date_deadline or self.date_deadline < self.plan_date):
            self.date_deadline = self.plan_date

    def action_create(self):
        self.ensure_one()
        self.env['mail.activity']._qy_todo_create_standalone({
            'summary': self.summary,
            'user_id': self.user_id.id,
            'qy_plan_date': self.plan_date,
            'date_deadline': self.date_deadline,
            'qy_estimated_hours': self.estimated_hours,
            'qy_importance': self.importance,
            'qy_urgency': self.urgency,
            'qy_due_time': self.due_time,
            'qy_notify': self.notify,
            'note': self.note,
            'qy_project_id': self.project_id.id,
            'qy_penalty_basis': self.penalty_basis,
            'qy_penalty_daily': self.penalty_daily,
            'qy_penalty_note': self.penalty_note,
        })
        return {'type': 'ir.actions.act_window_close'}


class QyTodoDoneWizard(models.TransientModel):
    _name = 'qy.todo.done.wizard'
    _description = '完成待辦'

    activity_id = fields.Many2one('mail.activity', string='待辦', required=True, ondelete='cascade')
    summary = fields.Char(related='activity_id.summary', string='摘要')
    feedback = fields.Text(string='完成說明')
    hours = fields.Float(string='實際工時')
    project_id = fields.Many2one('project.project', string='專案', domain=[('allow_timesheets', '=', True)])
    task_id = fields.Many2one('project.task', string='任務', domain="[('project_id', '=', project_id)]")
    log_timesheet = fields.Boolean(string='登記到工時表', default=True)
    can_log_timesheet = fields.Boolean(compute='_compute_timesheet_status')
    timesheet_note = fields.Char(compute='_compute_timesheet_status')

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        activity = self.env['mail.activity'].browse(values.get('activity_id')).exists()
        if activity:
            values.setdefault('hours', activity.qy_actual_hours or activity.qy_estimated_hours)
            if activity.qy_project_id.allow_timesheets:
                values.setdefault('project_id', activity.qy_project_id.id)
                values.setdefault('task_id', activity.qy_task_id.id)
        return values

    def _timesheet_employee(self):
        """工時記在「按下完成的這個人」名下；沒有員工資料就不能登記"""
        self.ensure_one()
        company = self.project_id.company_id or self.env.company
        return self.env['hr.employee'].sudo().search(
            [('user_id', '=', self.env.uid), ('company_id', '=', company.id)], limit=1)

    @api.depends('project_id')
    def _compute_timesheet_status(self):
        for wizard in self:
            note = False
            if not wizard.project_id:
                can_log = False
            elif not wizard.project_id.allow_timesheets:
                can_log, note = False, _('這個專案沒有開啟工時表，只會記下實際工時。')
            elif not self.env['account.analytic.line'].has_access('create'):
                can_log, note = False, _('你沒有登記工時表的權限，只會記下實際工時。')
            elif not wizard._timesheet_employee():
                can_log, note = False, _('你在這家公司沒有員工資料，無法登記工時表，只會記下實際工時。')
            else:
                can_log = True
            wizard.can_log_timesheet = can_log
            wizard.timesheet_note = note

    @api.onchange('project_id')
    def _onchange_project_id(self):
        if self.task_id and self.task_id.project_id != self.project_id:
            self.task_id = False

    def action_done(self):
        self.ensure_one()
        if self.hours < 0:
            raise UserError(_('實際工時不能是負數。'))
        activity = self.activity_id
        # 先寫實際工時，完成紀錄才帶得到
        activity.write({'qy_actual_hours': self.hours})
        if self.log_timesheet and self.can_log_timesheet and self.hours > 0:
            self.env['account.analytic.line'].create({
                'name': activity.summary or activity.activity_type_id.name or '/',
                'project_id': self.project_id.id,
                'task_id': self.task_id.id or False,
                'employee_id': self._timesheet_employee().id,
                'unit_amount': self.hours,
                'date': fields.Date.context_today(self),
            })
        activity.action_feedback(feedback=self.feedback)
        return {'type': 'ir.actions.act_window_close'}


class QyTodoPostponeWizard(models.TransientModel):
    _name = 'qy.todo.postpone.wizard'
    _description = '延期'

    activity_id = fields.Many2one('mail.activity', string='待辦', required=True, ondelete='cascade')
    summary = fields.Char(related='activity_id.summary', string='摘要')
    current_plan_date = fields.Date(related='activity_id.qy_plan_date', string='原計畫日期')
    date_deadline = fields.Date(related='activity_id.date_deadline', string='截止日期')
    new_date = fields.Date(string='延到', required=True)
    reason = fields.Char(string='原因')
    move_deadline = fields.Boolean(string='截止日期比新日期早時，一起往後延')

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        activity = self.env['mail.activity'].browse(values.get('activity_id')).exists()
        base = (activity.qy_plan_date if activity else False) or fields.Date.context_today(self)
        values.setdefault('new_date', base + timedelta(days=DEFAULT_POSTPONE_DAYS))
        return values

    def action_postpone(self):
        self.ensure_one()
        self.activity_id.qy_todo_postpone(self.new_date, self.reason, self.move_deadline)
        return {'type': 'ir.actions.act_window_close'}


class QyTodoCancelWizard(models.TransientModel):
    _name = 'qy.todo.cancel.wizard'
    _description = '取消待辦'

    activity_id = fields.Many2one('mail.activity', string='待辦', required=True, ondelete='cascade')
    summary = fields.Char(related='activity_id.summary', string='摘要')
    reason = fields.Text(string='取消原因', required=True)

    def action_cancel(self):
        self.ensure_one()
        self.activity_id.qy_todo_cancel(self.reason)
        return {'type': 'ir.actions.act_window_close'}
