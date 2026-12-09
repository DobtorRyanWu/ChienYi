# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .week_utils import LAST_DAY_OFFSET, to_date, week_start_of

PERCENT = 100.0

KIND_PLAN = 'plan'
KIND_EXTRA = 'extra'
STATUS_OPEN = 'open'
STATUS_DONE = 'done'
STATUS_CANCELLED = 'cancelled'


class QyWeeklyReport(models.Model):
    _name = 'qy.weekly.report'
    _description = '週報'
    _inherit = ['mail.thread']
    _order = 'week_start desc, id desc'

    name = fields.Char(string='名稱', compute='_compute_name', store=True)
    user_id = fields.Many2one('res.users', string='使用者', required=True, index=True, ondelete='cascade',
                              default=lambda self: self.env.user)
    week_start = fields.Date(string='週一', required=True, index=True,
                             default=lambda self: week_start_of(fields.Date.context_today(self)))
    week_end = fields.Date(string='週日', compute='_compute_week_end', store=True)
    state = fields.Selection([('draft', '草稿'), ('confirmed', '已確認')], string='狀態', default='draft',
                             required=True, tracking=True)
    line_ids = fields.One2many('qy.weekly.report.line', 'report_id', string='明細')
    plan_line_ids = fields.One2many('qy.weekly.report.line', 'report_id', string='本週計畫',
                                    domain=[('kind', '=', KIND_PLAN)])
    extra_line_ids = fields.One2many('qy.weekly.report.line', 'report_id', string='計畫外完成',
                                     domain=[('kind', '=', KIND_EXTRA)])
    planned_count = fields.Integer(string='計畫項數', compute='_compute_stats', store=True)
    done_count = fields.Integer(string='計畫內完成', compute='_compute_stats', store=True)
    extra_count = fields.Integer(string='計畫外完成項數', compute='_compute_stats', store=True)
    planned_hours = fields.Float(string='計畫工時', compute='_compute_stats', store=True)
    actual_hours = fields.Float(string='實際工時', compute='_compute_stats', store=True)
    completion_rate = fields.Float(string='完成率（%）', compute='_compute_stats', store=True)
    self_evaluation = fields.Html(string='自我評估')
    generated_at = fields.Datetime(string='整理時間', readonly=True, copy=False)

    _sql_constraints = [
        ('user_week_uniq', 'unique(user_id, week_start)', '同一個人同一週只能有一份週報。'),
    ]

    @api.depends('user_id', 'week_start')
    def _compute_name(self):
        for report in self:
            if not report.week_start:
                report.name = _('週報')
                continue
            iso_year, iso_week, _weekday = report.week_start.isocalendar()
            report.name = _('%(year)s 第 %(week)s 週　%(user)s', year=iso_year, week=iso_week,
                            user=report.user_id.name or '')

    @api.depends('week_start')
    def _compute_week_end(self):
        for report in self:
            report.week_end = report.week_start + timedelta(days=LAST_DAY_OFFSET) if report.week_start else False

    @api.depends('line_ids.kind', 'line_ids.status', 'line_ids.estimated_hours', 'line_ids.actual_hours')
    def _compute_stats(self):
        for report in self:
            plan = report.line_ids.filtered(lambda line: line.kind == KIND_PLAN)
            done = plan.filtered(lambda line: line.status == STATUS_DONE)
            report.planned_count = len(plan)
            report.done_count = len(done)
            report.extra_count = len(report.line_ids) - len(plan)
            report.planned_hours = sum(plan.mapped('estimated_hours'))
            report.actual_hours = sum(report.line_ids.mapped('actual_hours'))
            report.completion_rate = len(done) / len(plan) * PERCENT if plan else 0.0

    # 不管傳進來是星期幾，一律收成那一週的週一
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            day = to_date(vals.get('week_start'))
            if day:
                vals['week_start'] = week_start_of(day)
        return super().create(vals_list)

    def write(self, vals):
        day = to_date(vals.get('week_start'))
        if day:
            vals = dict(vals, week_start=week_start_of(day))
        return super().write(vals)

    # ------------------------------------------------------------------
    def _line_vals_from_activity(self, activity):
        return {
            'kind': KIND_PLAN, 'status': STATUS_OPEN,
            'name': activity.summary or activity.activity_type_id.name or _('待辦'),
            'plan_date': activity.qy_plan_date, 'done_date': False,
            'estimated_hours': activity.qy_estimated_hours, 'actual_hours': activity.qy_actual_hours,
            'postpone_count': activity.qy_postpone_count, 'source': activity.qy_doc_label,
        }

    def _line_vals_from_log(self, log, planned):
        return {
            'kind': KIND_PLAN if planned else KIND_EXTRA, 'status': log.state,
            'name': log.name, 'plan_date': log.plan_date, 'done_date': log.done_date,
            'estimated_hours': log.estimated_hours, 'actual_hours': log.actual_hours,
            'postpone_count': log.postpone_count, 'source': log.res_name, 'feedback': log.feedback,
        }

    def action_generate(self):
        """重新整理這一週：
        本週計畫＝計畫日期落在這一週的待辦（還沒做的＋已完成或取消的）；
        計畫外完成＝這一週完成、但計畫日期不在這一週的。
        """
        Activity = self.env['mail.activity'].sudo()
        Log = self.env['qy.todo.log'].sudo()
        for report in self:
            if report.state != 'draft':
                raise UserError(_('已確認的週報不能重新整理，請先退回草稿。'))
            start, end = report.week_start, report.week_end
            lines = []
            open_activities = Activity.search([
                ('user_id', '=', report.user_id.id), ('qy_plan_date', '>=', start), ('qy_plan_date', '<=', end)])
            lines += [report._line_vals_from_activity(activity) for activity in open_activities]
            logs = Log.search([
                ('user_id', '=', report.user_id.id),
                '|',
                '&', ('plan_date', '>=', start), ('plan_date', '<=', end),
                '&', ('done_date', '>=', start), ('done_date', '<=', end),
            ])
            for log in logs:
                planned = bool(log.plan_date and start <= log.plan_date <= end)
                lines.append(report._line_vals_from_log(log, planned))
            report.write({
                'line_ids': [fields.Command.clear()] + [fields.Command.create(vals) for vals in lines],
                'generated_at': fields.Datetime.now(),
            })
        return True

    def action_confirm(self):
        self.write({'state': 'confirmed'})

    def action_reset_draft(self):
        self.write({'state': 'draft'})

    @api.model
    def action_open_for_week(self, week_start=False):
        """週看板的「整理週報」：找出（或建立）自己那一週的週報，草稿就順手重新整理，然後打開"""
        start = week_start_of(to_date(week_start) or fields.Date.context_today(self))
        report = self.search([('user_id', '=', self.env.uid), ('week_start', '=', start)], limit=1)
        if not report:
            report = self.create({'user_id': self.env.uid, 'week_start': start})
        if report.state == 'draft':
            report.action_generate()
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': report.id,
            'views': [(False, 'form')],
            'target': 'current',
        }


class QyWeeklyReportLine(models.Model):
    _name = 'qy.weekly.report.line'
    _description = '週報明細'
    _order = 'kind desc, plan_date, id'

    report_id = fields.Many2one('qy.weekly.report', string='週報', required=True, ondelete='cascade', index=True)
    kind = fields.Selection([(KIND_PLAN, '本週計畫'), (KIND_EXTRA, '計畫外完成')], string='類別', required=True,
                            default=KIND_PLAN)
    status = fields.Selection([(STATUS_OPEN, '未完成'), (STATUS_DONE, '已完成'), (STATUS_CANCELLED, '已取消')],
                              string='狀態', required=True, default=STATUS_OPEN)
    name = fields.Char(string='摘要', required=True)
    plan_date = fields.Date(string='計畫日期')
    done_date = fields.Date(string='完成日期')
    estimated_hours = fields.Float(string='預估工時')
    actual_hours = fields.Float(string='實際工時')
    postpone_count = fields.Integer(string='延期次數')
    source = fields.Char(string='來源')
    feedback = fields.Text(string='完成說明')
