# -*- coding: utf-8 -*-
"""排定事項的提醒：施工排程、會議、會勘，前一天先發站內通知（1223 會議，待辦 m1223-11）。

老闆〔01:27〕：希望系統有預警，照他們排的時間先跳出來，讓我們提早準備。
這幾種是「那一天要做、要到場」，不是「那一天以前要交」，所以不放進期限待辦（project_deadline.DEADLINE_SOURCES），
也不分現場／主管兩階段：排定日的前幾天（公司設定 schedule_remind_days，預設 1）提醒一次。

* 會議、會勘（行事曆，construction_office 選裝）→ 通知權責人。已完成、取消的不提醒；當天已經結束的不提醒。
* 施工排程（一週一張）→ 通知那個工程的現場人員；有要自主檢查的項目時，再加按「確認」時收到提醒的同一位負責人。
  週起始日前提醒一次，內文列出那一週排了哪些工項、哪些要自主檢查。沒有明細的空排程不提醒；
  草稿照樣提醒（手機首頁的「本週目標」也不分草稿），但內文註明還沒確認。
* 前一天沒提醒到（當天才排、排程停過）→ 當天早上補一次；過了就不補。
* 同一筆、同一天只提醒一次；改到別天算新的一輪。
* 其餘規則與期限提醒相同、共用同一份程式與同一張紀錄表（deadline_reminder.py）：只發站內通知不寄 email、
  只通知自己讀得到那一筆的人、收件人讀不到的工程不寫名稱。

獨立一個排程（不掛在期限提醒那一個裡）：這裡出錯時，期限提醒照常發。
"""
import logging
from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models

from odoo.addons.construction_supervision_base.models.res_users import PORTAL_LEVEL_FIELD
from odoo.addons.construction_supervision_base.utils.local_date import local_today, to_local_date

from .deadline_reminder import MEMBER_MODEL, STAGE_SCHEDULE

_logger = logging.getLogger(__name__)

EVENT_MODEL = 'construction.calendar.event'         # construction_office（選裝）
WEEKLY_MODEL = 'construction.weekly.schedule'
CLOSED_PROJECT_STATES = ('draft', 'closed', 'terminated')       # 還沒開始、結案、終止的工程，施工排程不提醒（會議、會勘照常）
SCHEDULE_SOURCES = (
    {'model': EVENT_MODEL, 'project_field': 'project_id', 'date_field': 'start',
     'open_domain': [('event_type', 'in', ('meeting', 'site_visit')), ('state', '=', 'planned')]},
    {'model': WEEKLY_MODEL, 'project_field': 'supervision_project_id', 'date_field': 'week_start',
     'open_domain': [('line_ids', '!=', False), ('supervision_project_id.state', 'not in', CLOSED_PROJECT_STATES)]},
)
WEEKLY_ITEM_LIMIT = 5       # 內文最多列幾個工項名稱（件數另外寫全部）
WEEKDAY_LABELS = ('一', '二', '三', '四', '五', '六', '日')


class ConstructionScheduleReminder(models.Model):
    _inherit = 'construction.deadline.reminder'

    @api.model
    def _schedule_company(self, source, record):
        """提前幾天看哪家公司的設定：會議、會勘看事項自己的公司（營造廠在監造公司的工程上建的，照營造廠的設定）。"""
        if record._name == EVENT_MODEL:
            return record.company_id
        return self._reminder_company(source, record)

    # ── 通知誰 ────────────────────────────────────────────────────────────
    @api.model
    def _schedule_recipients(self, record):
        """這一筆排定事項要通知的帳號（已濾掉停用與讀不到的人）。"""
        if record._name == WEEKLY_MODEL:
            project = record.supervision_project_id
            members = self.env[MEMBER_MODEL].search([('project_id', '=', project.id)]).user_id
            users = members.filtered(lambda u: u._portal_role_level() == PORTAL_LEVEL_FIELD)
            if record.line_ids.filtered('need_inspection'):
                owner = project._get_activity_user('inspection')
                # 四個負責人都沒填時，它會退回執行排程的人：那個人跟這個工程無關，不通知
                users |= owner & (project.activity_inspection_user_id | project.activity_default_user_id
                                  | project.supervision_engineer_id | project.user_id)
        else:
            users = record.responsible_user_id
        return users.filtered(lambda u: u.active and self._reminder_can_read(u, record))

    # ── 通知內容 ──────────────────────────────────────────────────────────
    @api.model
    def _schedule_day_label(self, day, days_left):
        """「明天 11/06（五）」：相對說法讓人一眼看懂，日期避免隔天才看到通知時誤會。"""
        relative = {0: '今天', 1: '明天'}.get(days_left, '%s 天後' % days_left)
        return '%s %s（%s）' % (relative, day.strftime('%m/%d'), WEEKDAY_LABELS[day.weekday()])

    @api.model
    def _schedule_item_names(self, lines):
        names = [name for name in lines.mapped('task_name') if name]
        text = '、'.join(names[:WEEKLY_ITEM_LIMIT])
        return text + (' 等' if len(names) > WEEKLY_ITEM_LIMIT else '')

    @api.model
    def _schedule_body(self, project, record, day, days_left, users):
        where = Markup('（%s）') % self._reminder_project_label(project, users) if project else Markup('')
        day_label = self._schedule_day_label(day, days_left)
        if record._name == WEEKLY_MODEL:
            # 工項名稱：前台帳號沒有 project.task 的讀權，但讀得到這張排程就看得到名稱（同手機首頁「本週目標」）
            lines = record.line_ids
            body = Markup('施工排程「<b>%s</b>」%s<b>%s</b>開始，排了 %s 項：%s。') % (
                record.week_display, where, day_label, len(lines), self._schedule_item_names(lines))
            to_inspect = lines.filtered('need_inspection')
            if to_inspect:
                body += Markup('其中 %s 項要做自主檢查：%s。') % (
                    len(to_inspect), self._schedule_item_names(to_inspect))
            if record.state == 'draft':
                body += Markup('這張排程還是草稿，還沒確認。')
        else:
            type_label = dict(record._fields['event_type'].selection)[record.event_type]
            body = Markup('%s「<b>%s</b>」%s排在<b>%s</b>，%s') % (
                type_label, record.name, where, day_label, record._office_local_when()[1])
            body += Markup('，地點：%s。') % record.location if record.location else Markup('。')
        return body + Markup('請提早準備。')

    # ── 排程 ──────────────────────────────────────────────────────────────
    @api.model
    def _schedule_is_over(self, record):
        """當天才跑到、但會議已經開完的（整天的事項沒有結束時間可看，一律算還沒結束）。"""
        return record._name == EVENT_MODEL and not record.allday and record.stop <= fields.Datetime.now()

    @api.model
    def _cron_send_schedule_reminders(self):
        """每天跑一次。回傳這次發了幾則（測試與手動執行看結果用）。"""
        self = self.sudo()
        Project = self.env['project.project']
        today = local_today()
        companies = self.env['res.company'].with_context(active_test=False).search([])
        horizon = today + timedelta(days=max(companies.mapped('schedule_remind_days') or [0]) + 1)
        sent = 0
        for source in SCHEDULE_SOURCES:
            if source['model'] not in self.env:
                continue
            Model = self.env[source['model']]
            date_field = source['date_field']
            field = Model._fields[date_field]
            domain = Project._cy_deadline_source_domain(source, Project.browse(), False) + [
                (date_field, '>=', Project._cy_deadline_bound(field, today)),
                (date_field, '<', Project._cy_deadline_bound(field, horizon)),
            ]
            for record in Model.search(domain, order=f'{date_field}, id'):
                try:
                    with self.env.cr.savepoint():       # 一筆出錯只跳過那一筆，其他的照常發
                        sent += self._schedule_remind_one(source, record, today)
                except Exception:
                    _logger.exception('排定事項提醒：%s 沒有發成', record)
        _logger.info('排定事項提醒：%s 則', sent)
        return sent

    @api.model
    def _schedule_remind_one(self, source, record, today):
        """提醒一筆；回傳這次有沒有發。"""
        value = record[source['date_field']]
        day = to_local_date(value) if record._fields[source['date_field']].type == 'datetime' else value
        days_left = (day - today).days
        if days_left > self._schedule_company(source, record).schedule_remind_days or self._schedule_is_over(record):
            return False
        if self.search_count([('res_model', '=', record._name), ('res_id', '=', record.id),
                              ('stage', '=', STAGE_SCHEDULE), ('deadline', '=', day)]):
            return False
        users = self._schedule_recipients(record)
        if not users:
            return False        # 沒有人可通知就不記：之後加了成員還來得及提醒
        title = record.week_display if record._name == WEEKLY_MODEL else record.name
        message = self._reminder_send(
            record, title, self._schedule_body(record[source['project_field']], record, day, days_left, users), users)
        self.create({
            'res_model': record._name, 'res_id': record.id, 'stage': STAGE_SCHEDULE, 'deadline': day,
            'notified_on': today, 'partner_ids': [(6, 0, users.partner_id.ids)], 'message_id': message.id})
        return True
