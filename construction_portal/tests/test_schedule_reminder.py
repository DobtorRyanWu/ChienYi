# -*- coding: utf-8 -*-
"""排定事項提醒的每日排程（models/schedule_reminder.py；1223 會議 m1223-11）。

老闆：希望系統照他們排的時間先跳出來，讓我們提早準備。這裡鎖住：
① 會議、會勘的前一天通知權責人一次；送件期限、其他、已完成、取消的不在這裡提醒。
② 施工排程開始的前一天通知該工程的現場人員與自主檢查負責人，內文列出排了什麼、哪些要自主檢查。
③ 前一天沒提醒到的當天補一次；已經開完的不補；改到別天算新的一輪。
④ 天數讀公司設定。  ⑤ 只有站內通知；讀不到那一筆的人不通知、讀不到的工程不寫名稱。
"""
from datetime import date, datetime
from unittest.mock import patch

from freezegun import freeze_time

from odoo.addons.website.tools import MockRequest
from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from ..controllers.portal import ConstructionPortal
from ..models.res_company import MAX_REMIND_DAYS, SCHEDULE_DAYS_PARAM
from ..models.schedule_reminder import EVENT_MODEL, WEEKLY_ITEM_LIMIT, WEEKLY_MODEL

BOSS = 'construction_supervision_base.group_portal_subscriber'
LEADER = 'construction_supervision_base.group_portal_leader'
FIELD = 'construction_supervision_base.group_portal_user'
VIEWER = 'construction_supervision_base.group_portal_viewer'
OPERATOR = 'construction_supervision_base.group_operator'
THURSDAY_NOON = '2026-11-05 04:00:00'       # UTC；台灣 2026-11-05（四）12:00
FRIDAY = date(2026, 11, 6)
SUNDAY_NOON = '2026-11-08 04:00:00'         # 台灣 2026-11-08（日）
MONDAY = date(2026, 11, 9)
REMINDER_MODEL = 'construction.deadline.reminder'


@tagged('post_install', '-at_install', 'construction_portal')
class TestScheduleReminder(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.Reminder = env[REMINDER_MODEL]
        cls.company = env.company
        cls.company.write({'schedule_remind_days': 1})
        cls.project = env['project.project'].create({
            'name': 'SCH 工程一', 'code': 'SCH-P1', 'project_type': 'general', 'state': 'construction',
            'company_id': cls.company.id})
        cls.field = cls._user('sch_field', FIELD)
        cls.field2 = cls._user('sch_field2', FIELD)
        cls.leader = cls._user('sch_leader', LEADER)
        cls.boss = cls._user('sch_boss', BOSS)
        cls.viewer = cls._user('sch_viewer', VIEWER)
        cls.outsider = cls._user('sch_outsider', FIELD, member=False)
        cls.inspector = cls._user('sch_inspector', OPERATOR, member=False)
        cls.project.activity_inspection_user_id = cls.inspector
        cls.everyone = (cls.field | cls.field2 | cls.leader | cls.boss | cls.viewer | cls.outsider | cls.inspector)

    @classmethod
    def _user(cls, login, group, member=True):
        user = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login, 'groups_id': [(6, 0, [cls.env.ref(group).id])],
            'company_id': cls.company.id, 'company_ids': [(6, 0, cls.company.ids)], 'is_supervision_org': True})
        if member:
            cls.env['supervision.project.member'].create({'project_id': cls.project.id, 'user_id': user.id})
        return user

    def _event(self, start, event_type='meeting', **extra):
        if EVENT_MODEL not in self.env:
            self.skipTest('沒裝 construction_office')
        return self.env[EVENT_MODEL].create({
            'name': 'SCH 事項', 'event_type': event_type, 'company_id': self.company.id,
            'project_id': self.project.id, 'start': start, 'responsible_user_id': self.field.id, **extra})

    def _weekly(self, names, week_start=MONDAY, inspect=(), state='confirmed'):
        schedule = self.env[WEEKLY_MODEL].create({
            'supervision_project_id': self.project.id, 'week_start': week_start, 'state': state})
        for name in names:
            task = self.env['project.task'].create({'name': name, 'project_id': self.project.id})
            if name in inspect:
                self.env['self.inspection.type'].create({'name': 'SCH 樣板 %s' % name, 'task_ids': [(6, 0, task.ids)]})
            self.env['construction.weekly.schedule.line'].create({
                'schedule_id': schedule.id, 'task_id': task.id, 'need_inspection': name in inspect})
        return schedule

    def _run(self):
        return self.Reminder._cron_send_schedule_reminders()

    def _rows(self, record):
        return self.Reminder.search([('res_model', '=', record._name), ('res_id', '=', record.id)], order='id')

    def _notified(self, record):
        """這一筆至今通知過誰：[(排定日, 帳號 login 排序後)]，依發出順序。"""
        return [(row.deadline, sorted(self.everyone.filtered(
            lambda u: u.partner_id in row.partner_ids).mapped('login'))) for row in self._rows(record)]

    def _body(self, record):
        return str(self._rows(record)[-1:].message_id.body)

    # ── ① 會議、會勘 ────────────────────────────────────────────────────
    def test_meeting_and_site_visit_remind_responsible_the_day_before_once(self):
        with freeze_time(THURSDAY_NOON):
            meeting = self._event(datetime(2026, 11, 6, 6, 30))                       # 明天 14:30
            visit = self._event(datetime(2026, 11, 6, 1, 0), 'site_visit', name='SCH 會勘', location='B1 陰井')
            late_night = self._event(datetime(2026, 11, 5, 16, 30))                   # 台灣 11-06 00:30：也是明天
            too_early = self._event(datetime(2026, 11, 6, 16, 30))                    # 台灣 11-07 00:30：後天
            self._run()
            for event in (meeting, visit, late_night):
                self.assertEqual(self._notified(event), [(FRIDAY, ['sch_field'])], event.name)
            self.assertEqual(self._notified(too_early), [], '後天的還不提醒')
            for text in ('會議「<b>SCH 事項</b>」', 'SCH 工程一', '明天 11/06（五）', '14:30–15:30', '請提早準備'):
                self.assertIn(text, self._body(meeting))
            for text in ('會勘「<b>SCH 會勘</b>」', '地點：B1 陰井'):
                self.assertIn(text, self._body(visit))
            self.assertEqual(self._rows(meeting).stage, 'schedule')
            self._run()
            self.assertEqual(len(self._rows(meeting)), 1, '同一天再跑一次不重複')
        with freeze_time('2026-11-05 23:30:00'):        # 台灣 11-06 07:30，隔天早上的排程
            self._run()
            self.assertEqual(len(self._rows(meeting)), 1, '前一天提醒過，當天不再提醒')
            self.assertEqual(len(self._rows(too_early)), 1, '輪到後天那一筆')

    @freeze_time(THURSDAY_NOON)
    def test_other_types_and_closed_events_are_not_reminded(self):
        start = datetime(2026, 11, 6, 6, 0)
        for extra in ({'event_type': 'deadline'}, {'event_type': 'other'}, {'state': 'done'}, {'state': 'cancelled'},
                      {'active': False}):
            event = self._event(start, **extra)
            self._run()
            self.assertEqual(self._notified(event), [], extra)

    # ── ② 施工排程 ──────────────────────────────────────────────────────
    @freeze_time(SUNDAY_NOON)
    def test_weekly_schedule_reminds_site_and_inspection_owner(self):
        schedule = self._weekly(['SCH 陰井鋼筋', 'SCH 陰井灌漿'], inspect=('SCH 陰井鋼筋',))
        self.assertEqual(self._run(), 1)
        self.assertEqual(self._notified(schedule), [(MONDAY, ['sch_field', 'sch_field2', 'sch_inspector'])],
                         '現場人員與自主檢查負責人；主管、老闆、閱覽者、非成員不收')
        body = self._body(schedule)
        for text in (schedule.week_display, 'SCH 工程一', '明天 11/09（一）', '排了 2 項：SCH 陰井鋼筋、SCH 陰井灌漿。',
                     '其中 1 項要做自主檢查：SCH 陰井鋼筋。', '請提早準備'):
            self.assertIn(text, body)
        self.assertNotIn('草稿', body)

    @freeze_time(SUNDAY_NOON)
    def test_inspection_owner_only_when_something_needs_inspection(self):
        schedule = self._weekly(['SCH 不用檢查'])
        self._run()
        self.assertEqual(self._notified(schedule), [(MONDAY, ['sch_field', 'sch_field2'])])

    @freeze_time(SUNDAY_NOON)
    def test_whoever_runs_it_is_not_the_inspection_owner(self):
        """負責人都沒填：不能退回通知手動執行排程的人。"""
        self.project.write({'activity_inspection_user_id': False, 'activity_default_user_id': False,
                            'supervision_engineer_id': False, 'user_id': False})
        schedule = self._weekly(['SCH 要檢查'], inspect=('SCH 要檢查',))
        self.Reminder.with_user(self.boss).sudo()._cron_send_schedule_reminders()
        self.assertEqual(self._notified(schedule), [(MONDAY, ['sch_field', 'sch_field2'])])

    @freeze_time(SUNDAY_NOON)
    def test_project_not_running_gets_no_weekly_reminder(self):
        schedule = self._weekly(['SCH 停了'], inspect=('SCH 停了',))
        for state in ('draft', 'closed', 'terminated'):
            self.project.state = state
            self._run()
            self.assertFalse(self._rows(schedule), state)
        self.project.state = 'construction'
        self._run()
        self.assertTrue(self._rows(schedule))

    @freeze_time(SUNDAY_NOON)
    def test_draft_is_marked_long_list_is_cut_and_empty_is_skipped(self):
        draft = self._weekly(['SCH 第%s項' % n for n in range(WEEKLY_ITEM_LIMIT + 2)], state='draft')
        other = self.project.copy({'name': 'SCH 工程二', 'code': 'SCH-P2'})
        empty = self.env[WEEKLY_MODEL].create({'supervision_project_id': other.id, 'week_start': MONDAY})
        self._run()
        body = self._body(draft)
        self.assertIn('排了 %s 項' % (WEEKLY_ITEM_LIMIT + 2), body)
        self.assertIn('SCH 第%s項 等' % (WEEKLY_ITEM_LIMIT - 1), body)
        self.assertNotIn('SCH 第%s項' % WEEKLY_ITEM_LIMIT, body)
        self.assertIn('還是草稿，還沒確認', body)
        self.assertNotIn('自主檢查', body, '沒有勾自主檢查就不提')
        self.assertFalse(self._rows(empty), '沒有明細的空排程不提醒')

    @freeze_time(THURSDAY_NOON)
    def test_week_already_started_is_not_reminded(self):
        started = self._weekly(['SCH 已開始'], week_start=date(2026, 11, 2))
        self._run()
        self.assertFalse(self._rows(started))

    # ── ③ 補提醒、改日期 ────────────────────────────────────────────────
    @freeze_time(THURSDAY_NOON)
    def test_same_day_is_caught_up_unless_already_over(self):
        afternoon = self._event(datetime(2026, 11, 5, 6, 0))                          # 今天 14:00，還沒開
        over = self._event(datetime(2026, 11, 5, 1, 0))                               # 今天 09:00–10:00，開完了
        allday = self._event(datetime(2026, 11, 4, 16, 0), allday=True)               # 今天整天
        self._run()
        self.assertIn('今天 11/05（四）', self._body(afternoon))
        self.assertFalse(self._rows(over), '已經開完的不提醒')
        self.assertIn('整天', self._body(allday))

    def test_moved_to_another_day_starts_a_new_round(self):
        with freeze_time(THURSDAY_NOON):
            event = self._event(datetime(2026, 11, 6, 6, 0))
            self._run()
            event.write({'start': datetime(2026, 11, 9, 6, 0), 'stop': datetime(2026, 11, 9, 7, 0)})
            self._run()
            self.assertEqual(len(self._rows(event)), 1, '改到下週一：今天還不提醒')
        with freeze_time(SUNDAY_NOON):
            self._run()
            self.assertEqual([day for day, _users in self._notified(event)], [FRIDAY, MONDAY])

    # ── ④ 公司設定 ──────────────────────────────────────────────────────
    def test_days_come_from_company_setting(self):
        self.company.write({'schedule_remind_days': 3})
        with freeze_time('2026-11-05 23:30:00'):        # 台灣 11-06（五）07:30
            schedule = self._weekly(['SCH 週五就提醒'])
            self._run()
            self.assertIn('3 天後 11/09（一）', self._body(schedule))
        self.company.write({'schedule_remind_days': 0})
        with freeze_time(THURSDAY_NOON):
            tomorrow = self._event(datetime(2026, 11, 6, 6, 0))
            self._run()
            self.assertFalse(self._rows(tomorrow), '設 0：當天早上才提醒')
        other = self.env['res.company'].create({'name': 'SCH 沒設過的公司'})
        self.assertEqual((self.company.schedule_remind_days, other.schedule_remind_days), (0, 1), '每家公司各自的；沒設過是 1 天')
        self.assertFalse(self.env['res.company']._fields['schedule_remind_days'].store, '公司表不能加欄位（換版時整站會打不開）')
        self.env['ir.config_parameter'].sudo().set_param(SCHEDULE_DAYS_PARAM % other.id, '亂填')
        other.invalidate_recordset(['schedule_remind_days'])
        self.assertEqual(other.schedule_remind_days, 1, '系統參數被改成不是數字：當作沒設過')
        self.env['ir.config_parameter'].sudo().set_param(SCHEDULE_DAYS_PARAM % other.id, '99999999999')
        other.invalidate_recordset(['schedule_remind_days'])
        self.assertEqual(other.schedule_remind_days, MAX_REMIND_DAYS, '直接改系統參數超過上限：當作上限，排程不會算到爆')
        self._run()
        for days in (-1, MAX_REMIND_DAYS + 1):
            with self.assertRaises(ValidationError, msg=days), self.cr.savepoint():
                self.company.write({'schedule_remind_days': days})

    @freeze_time(THURSDAY_NOON)
    def test_event_uses_its_own_company_days(self):
        """營造廠在監造公司的工程上建的會議：提前幾天照營造廠（事項自己的公司）的設定，不是工程的公司。"""
        contractor = self.env['res.company'].create({'name': 'SCH 營造廠'})
        contractor.write({'schedule_remind_days': 3})
        self.field.write({'company_ids': [(4, contractor.id)]})
        start = datetime(2026, 11, 8, 6, 0)         # 3 天後
        own = self._event(start, company_id=contractor.id)
        ours = self._event(start)
        self._run()
        self.assertEqual(self._notified(own), [(date(2026, 11, 8), ['sch_field'])])
        self.assertEqual(self._notified(ours), [], '監造公司自己的會議照監造公司的 1 天')

    @freeze_time(THURSDAY_NOON)
    def test_manual_run_ignores_the_admins_selected_companies(self):
        other = self.env['res.company'].create({'name': 'SCH 管理員勾的公司'})
        event = self._event(datetime(2026, 11, 6, 6, 0))
        self.Reminder.with_context(allowed_company_ids=other.ids)._cron_send_schedule_reminders()
        self.assertEqual(self._notified(event), [(FRIDAY, ['sch_field'])])

    @freeze_time(THURSDAY_NOON)
    def test_one_broken_record_does_not_stop_the_others(self):
        broken, fine = self._event(datetime(2026, 11, 6, 1, 0)), self._event(datetime(2026, 11, 6, 6, 0))
        model = type(self.Reminder)
        original = model._schedule_recipients

        def recipients(reminder, record):
            if record == broken:
                raise ValueError('SCH 壞掉的一筆')
            return original(reminder, record)
        with patch.object(model, '_schedule_recipients', recipients), \
                self.assertLogs('odoo.addons.construction_portal.models.schedule_reminder', 'ERROR') as logs:
            self._run()
        self.assertEqual(len(logs.output), 1)
        self.assertEqual((self._notified(broken), self._notified(fine)), ([], [(FRIDAY, ['sch_field'])]))
        self._run()
        self.assertEqual(len(self._rows(broken)), 1, '修好之後再跑會補上')

    # ── ⑤ 只發站內、權限 ────────────────────────────────────────────────
    @freeze_time(THURSDAY_NOON)
    def test_inbox_only_and_phone_notification_links(self):
        before = self.env['mail.mail'].sudo().search_count([])
        event = self._event(datetime(2026, 11, 6, 6, 0))
        self.company.write({'schedule_remind_days': 4})
        schedule = self._weekly(['SCH 連結'])
        self._run()
        self.assertEqual(self.env['mail.mail'].sudo().search_count([]), before, '不能產生外寄郵件')
        self.assertEqual(set(self._rows(schedule).message_id.notification_ids.mapped('notification_type')), {'inbox'})
        self.env.flush_all()
        self.env.invalidate_all()
        with MockRequest(self.env(user=self.field)):
            items = ConstructionPortal()._get_portal_notifications(limit=50)
        urls = {(item['msg'].model, item['msg'].res_id): item['url'] for item in items}
        self.assertEqual(urls.get((EVENT_MODEL, event.id)), '/construction/calendar')
        self.assertEqual(urls.get((WEEKLY_MODEL, schedule.id)), '/construction/%s?schedule=%s#cy-week' % (self.project.id, schedule.id))

    @freeze_time(THURSDAY_NOON)
    def test_unreadable_record_or_project_is_not_leaked(self):
        hidden = self._event(datetime(2026, 11, 6, 6, 0), responsible_user_id=self.outsider.id)
        self._run()
        self.assertEqual(self._notified(hidden), [(FRIDAY, ['sch_outsider'])])
        self.assertNotIn('SCH 工程一', self._body(hidden), '權責人讀不到這個工程，內文不寫工程名稱')
        self.assertIn('某工程', self._body(hidden))
        # 自主檢查負責人讀不到這張排程（別家公司的帳號）：不通知他，現場人員照常
        other_company = self.env['res.company'].create({'name': 'SCH 別家公司'})
        self.inspector.write({'company_ids': [(6, 0, other_company.ids)], 'company_id': other_company.id})
        self.company.write({'schedule_remind_days': 4})
        schedule = self._weekly(['SCH 權限'], inspect=('SCH 權限',))
        self._run()
        self.assertEqual(self._notified(schedule), [(MONDAY, ['sch_field', 'sch_field2'])])

    def test_cron_is_installed_and_calls_the_reminder(self):
        cron = self.env.ref('construction_portal.cron_schedule_reminder')
        self.assertTrue(cron.active)
        self.assertEqual((cron.interval_number, cron.interval_type), (1, 'days'))
        with freeze_time(THURSDAY_NOON):
            event = self._event(datetime(2026, 11, 6, 6, 0))
            cron.ir_actions_server_id.run()
            self.assertEqual(self._notified(event), [(FRIDAY, ['sch_field'])])
