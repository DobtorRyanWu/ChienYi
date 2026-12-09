# -*- coding: utf-8 -*-
from datetime import date, timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase

from ..models.week_utils import SLOT_WAITING, WEEK_START_CONTEXT_KEY, week_start_of

# 測試用的固定日期：2026-11-16 是週一
MONDAY = date(2026, 11, 16)
WEDNESDAY = MONDAY + timedelta(days=2)
NEXT_MONDAY = MONDAY + timedelta(days=7)
TWO_HOURS = 2.0
HALF_PERCENT = 50.0


@tagged('post_install', '-at_install', 'qy_todo')
class TestQyTodo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # user_a 有工時表權限、user_b 沒有（用來驗「沒權限時說明原因」）
        cls.user_a = new_test_user(
            cls.env, login='qy_todo_a',
            groups='base.group_user,project.group_project_user,hr_timesheet.group_hr_timesheet_user')
        cls.user_b = new_test_user(cls.env, login='qy_todo_b', groups='base.group_user,project.group_project_user')
        cls.Activity = cls.env['mail.activity']
        cls.Log = cls.env['qy.todo.log']
        cls.todo_type = cls.env.ref('qy_todo.mail_activity_type_qy_todo')
        cls.partner = cls.env['res.partner'].create({'name': '測試客戶'})
        cls.model_partner_id = cls.env['ir.model']._get_id('res.partner')

    def _standalone(self, user=None, **extra):
        user = user or self.user_a
        vals = {'summary': '回覆報價', 'user_id': user.id, 'date_deadline': WEDNESDAY}
        vals.update(extra)
        return self.Activity.with_user(user)._qy_todo_create_standalone(vals)

    def _partner_activity(self, user=None, **extra):
        """掛在客戶上的一般活動；活動類型沒有勾 keep_done，完成後核心會把它刪掉"""
        user = user or self.user_a
        plain_type = self.env['mail.activity.type'].create({'name': '不保留的類型', 'keep_done': False})
        vals = {
            'res_model_id': self.model_partner_id, 'res_id': self.partner.id, 'activity_type_id': plain_type.id,
            'summary': '打電話', 'user_id': user.id, 'date_deadline': WEDNESDAY,
        }
        vals.update(extra)
        return self.Activity.create(vals)

    # ------------------------------------------------------------------
    # 獨立待辦
    # ------------------------------------------------------------------
    def test_standalone_uses_personal_inbox(self):
        """獨立待辦掛在負責人的個人收件匣上，不再建任務"""
        Task = self.env['project.task'].with_context(active_test=False)
        tasks_before = Task.search_count([])
        activity = self._standalone()
        second = self._standalone(summary='第二件')
        self.assertEqual(activity.res_model, 'qy.todo.inbox')
        self.assertTrue(activity.res_id, '活動一定要掛在一筆記錄上')
        inbox = self.env['qy.todo.inbox'].browse(activity.res_id)
        self.assertEqual(inbox.user_id, self.user_a)
        self.assertEqual(second.res_id, inbox.id, '同一個人只有一個收件匣')
        self.assertEqual(Task.search_count([]), tasks_before, '不可以再長出載體任務')
        self.assertEqual(activity.activity_type_id, self.todo_type)
        self.assertTrue(activity.qy_is_standalone)
        self.assertEqual(activity.qy_doc_label, '獨立待辦')
        self.assertFalse(activity.qy_project_id)

    def test_standalone_requires_summary(self):
        with self.assertRaises(UserError):
            self.Activity.with_user(self.user_a)._qy_todo_create_standalone({'summary': '   '})

    def test_standalone_for_other_user(self):
        """替別人開待辦：掛在對方的收件匣，對方看得到、能完成；收件匣別人讀不到"""
        activity = self.Activity.with_user(self.user_a)._qy_todo_create_standalone(
            {'summary': '請幫忙看合約', 'user_id': self.user_b.id})
        self.assertEqual(activity.user_id, self.user_b)
        inbox = self.env['qy.todo.inbox'].browse(activity.res_id)
        self.assertEqual(inbox.user_id, self.user_b)
        mine = self.Activity.with_user(self.user_b).search([('id', '=', activity.id)])
        self.assertEqual(len(mine), 1)
        self.assertFalse(self.env['qy.todo.inbox'].with_user(self.user_a).search([('id', '=', inbox.id)]),
                         '別人的收件匣讀不到')
        mine.action_feedback(feedback='看完了')
        self.assertFalse(activity.active)

    # ------------------------------------------------------------------
    # 週看板的欄位換算
    # ------------------------------------------------------------------
    def test_slot_follows_plan_date(self):
        activity = self._standalone()
        self.assertEqual(activity.qy_plan_slot, SLOT_WAITING)
        activity.qy_plan_date = WEDNESDAY
        self.assertEqual(activity.qy_plan_slot, '3_wed')

    def test_drag_to_column_uses_week_in_context(self):
        """看板拖卡片只寫 qy_plan_slot；日期要換算成畫面上那一週"""
        activity = self._standalone()
        activity.with_context(**{WEEK_START_CONTEXT_KEY: fields.Date.to_string(NEXT_MONDAY)}).write(
            {'qy_plan_slot': '5_fri'})
        self.assertEqual(activity.qy_plan_date, NEXT_MONDAY + timedelta(days=4))
        self.assertEqual(activity.qy_plan_slot, '5_fri')

    def test_drag_without_context_keeps_same_week(self):
        activity = self._standalone(qy_plan_date=WEDNESDAY)
        activity.write({'qy_plan_slot': '1_mon'})
        self.assertEqual(activity.qy_plan_date, MONDAY)

    def test_drag_to_waiting_clears_date(self):
        activity = self._standalone(qy_plan_date=WEDNESDAY)
        activity.write({'qy_plan_slot': SLOT_WAITING})
        self.assertFalse(activity.qy_plan_date)

    def test_writing_date_and_matching_slot_keeps_date(self):
        """同時寫日期與對得上的欄位時，日期不能被 context 的週蓋掉"""
        activity = self._standalone()
        activity.with_context(**{WEEK_START_CONTEXT_KEY: fields.Date.to_string(NEXT_MONDAY)}).write(
            {'qy_plan_date': WEDNESDAY, 'qy_plan_slot': '3_wed'})
        self.assertEqual(activity.qy_plan_date, WEDNESDAY)

    def test_bad_week_context_falls_back(self):
        activity = self._standalone(qy_plan_date=WEDNESDAY)
        activity.with_context(**{WEEK_START_CONTEXT_KEY: 'not-a-date'}).write({'qy_plan_slot': '2_tue'})
        self.assertEqual(activity.qy_plan_date, MONDAY + timedelta(days=1))

    def test_sort_score_orders_urgent_first(self):
        normal = self._standalone()
        urgent = self._standalone(qy_urgency='urgent')
        important = self._standalone(qy_importance='important')
        self.assertGreater(urgent.qy_sort_score, important.qy_sort_score)
        self.assertGreater(important.qy_sort_score, normal.qy_sort_score)

    # ------------------------------------------------------------------
    # 完成、取消
    # ------------------------------------------------------------------
    def test_done_keeps_log_and_archives_todo_type(self):
        activity = self._standalone(qy_plan_date=WEDNESDAY, qy_estimated_hours=TWO_HOURS)
        activity.with_user(self.user_a).action_feedback(feedback='做完了')
        self.assertTrue(activity.exists(), '待辦類型有勾保留，完成後是封存不是刪除')
        self.assertFalse(activity.active)
        log = self.Log.search([('user_id', '=', self.user_a.id), ('name', '=', '回覆報價')])
        self.assertEqual(len(log), 1)
        self.assertEqual(log.state, 'done')
        self.assertEqual(log.plan_date, WEDNESDAY)
        self.assertEqual(log.estimated_hours, TWO_HOURS)
        self.assertEqual(log.feedback, '做完了')
        self.assertEqual(log.res_model, 'qy.todo.inbox')

    def test_done_on_non_kept_type_still_logged(self):
        """活動類型沒勾保留時核心會刪掉活動；完成紀錄仍然要在"""
        activity = self._partner_activity()
        activity_id = activity.id
        activity.with_user(self.user_a).action_feedback(feedback=False)
        self.assertFalse(self.Activity.with_context(active_test=False).search([('id', '=', activity_id)]))
        log = self.Log.search([('user_id', '=', self.user_a.id), ('name', '=', '打電話')])
        self.assertEqual(len(log), 1)
        self.assertEqual((log.res_model, log.res_id), ('res.partner', self.partner.id))

    def test_cancel_requires_reason_and_logs_it(self):
        activity = self._standalone()
        for blank in (False, '', '   '):
            with self.assertRaises(UserError):
                activity.with_user(self.user_a).qy_todo_cancel(blank)
        self.assertTrue(activity.exists(), '沒寫原因不能取消')
        wizard = self.env['qy.todo.cancel.wizard'].with_user(self.user_a).create(
            {'activity_id': activity.id, 'reason': '客戶改由對方處理'})
        wizard.action_cancel()
        self.assertFalse(activity.exists())
        log = self.Log.search([('user_id', '=', self.user_a.id)])
        self.assertEqual(log.mapped('state'), ['cancelled'])
        self.assertEqual(log.feedback, '客戶改由對方處理')

    def test_cancel_needs_rights_on_the_todo(self):
        """不是自己的待辦（也沒有來源文件的權限）不能取消"""
        activity = self._standalone(user=self.user_b)
        with self.assertRaises(AccessError):
            activity.with_user(self.user_a).qy_todo_cancel('不想做')
        self.assertTrue(activity.exists())

    def test_log_is_private_to_owner(self):
        self._standalone().with_user(self.user_a).action_feedback()
        self.assertEqual(self.Log.with_user(self.user_a).search_count([]), 1)
        self.assertEqual(self.Log.with_user(self.user_b).search_count([]), 0, '別人看不到我的完成紀錄')
        with self.assertRaises(AccessError):
            self.Log.with_user(self.user_a).create({'name': '偽造', 'user_id': self.user_a.id})

    # ------------------------------------------------------------------
    # 延期
    # ------------------------------------------------------------------
    def test_postpone_counts_and_logs(self):
        activity = self._standalone(qy_plan_date=MONDAY)
        activity.with_user(self.user_a).qy_todo_postpone(WEDNESDAY, reason='客戶改期')
        self.assertEqual(activity.qy_plan_date, WEDNESDAY)
        self.assertEqual(activity.qy_postpone_count, 1)
        history = activity.qy_postpone_log_ids
        self.assertEqual(len(history), 1)
        self.assertEqual((history.kind, history.from_date, history.to_date, history.reason),
                         ('postpone', MONDAY, WEDNESDAY, '客戶改期'))

    # ------------------------------------------------------------------
    # 排程紀錄
    # ------------------------------------------------------------------
    def test_schedule_log_kinds(self):
        """排入、改排（拖到別天）、退回等待各記一筆；拖欄位不能因為 inverse 重複記"""
        activity = self._standalone()
        activity.write({'qy_plan_date': MONDAY})
        activity.with_context(**{WEEK_START_CONTEXT_KEY: fields.Date.to_string(MONDAY)}).write(
            {'qy_plan_slot': '3_wed'})
        activity.write({'qy_plan_slot': SLOT_WAITING})
        history = activity.qy_postpone_log_ids.sorted('id')
        self.assertEqual(history.mapped('kind'), ['schedule', 'move', 'unschedule'])
        self.assertEqual([(h.from_date, h.to_date) for h in history],
                         [(False, MONDAY), (MONDAY, WEDNESDAY), (WEDNESDAY, False)])
        self.assertEqual(activity.qy_postpone_count, 0, '只有按「延期」才算延期次數')

    def test_schedule_log_skips_unchanged_date(self):
        activity = self._standalone(qy_plan_date=WEDNESDAY)
        activity.write({'qy_plan_date': WEDNESDAY, 'qy_estimated_hours': TWO_HOURS})
        activity.write({'qy_plan_slot': '3_wed'})
        self.assertFalse(activity.qy_postpone_log_ids)

    def test_carry_over_logs_unschedule_with_reason(self):
        old = self._standalone(qy_plan_date=MONDAY)
        moved = self.Activity.with_user(self.user_a).qy_todo_carry_over(fields.Date.to_string(NEXT_MONDAY))
        self.assertEqual(moved, 1)
        self.assertFalse(old.qy_plan_date)
        log = old.qy_postpone_log_ids
        self.assertEqual(log.kind, 'unschedule')
        self.assertTrue(log.reason)

    # ------------------------------------------------------------------
    # 每日負荷門檻
    # ------------------------------------------------------------------
    def test_week_info_daily_load_thresholds(self):
        info = self.Activity.with_user(self.user_a).qy_todo_week_info(fields.Date.to_string(MONDAY))
        calendar = self.env.company.resource_calendar_id
        expected = (calendar.hours_per_day if calendar else 0.0) or 8.0
        self.assertAlmostEqual(info['daily_hours'], expected)
        self.assertAlmostEqual(info['daily_overload_hours'], expected * 1.125)

    def test_postpone_rejects_earlier_date(self):
        activity = self._standalone(qy_plan_date=WEDNESDAY)
        with self.assertRaises(UserError):
            activity.qy_todo_postpone(MONDAY)
        self.assertEqual(activity.qy_postpone_count, 0)

    def test_postpone_can_move_deadline(self):
        activity = self._standalone(qy_plan_date=MONDAY, date_deadline=MONDAY)
        activity.qy_todo_postpone(WEDNESDAY, move_deadline=True)
        self.assertEqual(activity.date_deadline, WEDNESDAY)
        other = self._standalone(qy_plan_date=MONDAY, date_deadline=MONDAY)
        other.qy_todo_postpone(WEDNESDAY, move_deadline=False)
        self.assertEqual(other.date_deadline, MONDAY)

    # ------------------------------------------------------------------
    # 完成精靈與工時
    # ------------------------------------------------------------------
    def _user_employees(self, user):
        return self.env['hr.employee'].with_context(active_test=False).search(
            [('user_id', '=', user.id), ('company_id', '=', self.env.company.id)])

    def _ensure_employee(self, user, name):
        """有些資料庫建使用者時會自動建員工（例如工程庫），已經有就沿用，不要重複建"""
        return self._user_employees(user)[:1] or self.env['hr.employee'].create({'name': name, 'user_id': user.id})

    def _timesheet_project(self):
        project = self.env['project.project'].create({'name': '測試專案', 'allow_timesheets': True})
        task = self.env['project.task'].create({'name': '測試任務', 'project_id': project.id})
        self._ensure_employee(self.user_a, 'A 員工')
        return project, task

    def test_done_wizard_logs_timesheet_when_project(self):
        project, task = self._timesheet_project()
        activity = self.Activity.create({
            'res_model_id': self.env['ir.model']._get_id('project.task'), 'res_id': task.id,
            'summary': '寫規格', 'user_id': self.user_a.id, 'date_deadline': WEDNESDAY,
            'qy_estimated_hours': TWO_HOURS,
        })
        self.assertEqual(activity.qy_project_id, project, '來源是任務時要自動帶出專案')
        self.assertEqual(activity.qy_task_id, task)
        wizard = self.env['qy.todo.done.wizard'].with_user(self.user_a).with_context(
            default_activity_id=activity.id).create({})
        self.assertEqual(wizard.hours, TWO_HOURS)
        self.assertEqual(wizard.project_id, project)
        self.assertTrue(wizard.can_log_timesheet)
        wizard.action_done()
        lines = self.env['account.analytic.line'].search([('task_id', '=', task.id)])
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines.unit_amount, TWO_HOURS)
        self.assertEqual(lines.employee_id.user_id, self.user_a)
        log = self.Log.search([('name', '=', '寫規格')])
        self.assertEqual(log.actual_hours, TWO_HOURS)
        self.assertEqual(log.project_id, project)

    def test_done_wizard_without_project_only_records_hours(self):
        activity = self._standalone(qy_estimated_hours=TWO_HOURS)
        before = self.env['account.analytic.line'].search_count([])
        wizard = self.env['qy.todo.done.wizard'].with_user(self.user_a).with_context(
            default_activity_id=activity.id).create({'hours': 1.5})
        self.assertFalse(wizard.can_log_timesheet)
        wizard.action_done()
        self.assertEqual(self.env['account.analytic.line'].search_count([]), before)
        self.assertEqual(self.Log.search([('user_id', '=', self.user_a.id)]).actual_hours, 1.5)

    def test_done_wizard_without_employee_explains(self):
        self._user_employees(self.user_b).write({'user_id': False})    # 自動建的員工資料先拿掉
        project = self.env['project.project'].create({'name': '沒員工的專案', 'allow_timesheets': True})
        activity = self.Activity.create({
            'res_model_id': self.env['ir.model']._get_id('project.project'), 'res_id': project.id,
            'summary': '看進度', 'user_id': self.user_b.id, 'date_deadline': WEDNESDAY,
        })
        wizard = self.env['qy.todo.done.wizard'].with_user(self.user_b).with_context(
            default_activity_id=activity.id).create({})
        self.assertFalse(wizard.can_log_timesheet)
        self.assertTrue(wizard.timesheet_note, '不能登記工時要說明原因')

    def test_done_wizard_without_timesheet_right_explains(self):
        """有員工資料但沒有工時表權限：不能報錯，要說明原因並只記實際工時"""
        if self.env['account.analytic.line'].with_user(self.user_b).has_access('create'):
            self.skipTest('這個資料庫的一般使用者本來就能登工時（其他模組給的），沒有「沒權限」的情況可驗')
        project = self.env['project.project'].create({'name': '有工時表的專案', 'allow_timesheets': True})
        self._ensure_employee(self.user_b, 'B 員工')
        activity = self.Activity.create({
            'res_model_id': self.env['ir.model']._get_id('project.project'), 'res_id': project.id,
            'summary': '對帳', 'user_id': self.user_b.id, 'date_deadline': WEDNESDAY,
        })
        before = self.env['account.analytic.line'].search_count([])
        wizard = self.env['qy.todo.done.wizard'].with_user(self.user_b).with_context(
            default_activity_id=activity.id).create({'hours': TWO_HOURS})
        self.assertFalse(wizard.can_log_timesheet)
        self.assertIn('權限', wizard.timesheet_note)
        wizard.action_done()
        self.assertEqual(self.env['account.analytic.line'].search_count([]), before)
        self.assertEqual(self.Log.search([('name', '=', '對帳')]).actual_hours, TWO_HOURS)

    def test_done_wizard_rejects_negative_hours(self):
        activity = self._standalone()
        wizard = self.env['qy.todo.done.wizard'].with_user(self.user_a).with_context(
            default_activity_id=activity.id).create({'hours': -1})
        with self.assertRaises(UserError):
            wizard.action_done()

    # ------------------------------------------------------------------
    # 週看板的伺服器方法
    # ------------------------------------------------------------------
    def test_week_info_and_carry_over(self):
        stale = self._standalone(qy_plan_date=MONDAY - timedelta(days=3))
        current = self._standalone(qy_plan_date=WEDNESDAY)
        Activity = self.Activity.with_user(self.user_a)
        info = Activity.qy_todo_week_info(fields.Date.to_string(WEDNESDAY))
        self.assertEqual(info['week_start'], fields.Date.to_string(MONDAY))
        self.assertEqual(info['week_end'], fields.Date.to_string(MONDAY + timedelta(days=6)))
        self.assertEqual(info['carry_count'], 1)
        moved = Activity.qy_todo_carry_over(fields.Date.to_string(MONDAY))
        self.assertEqual(moved, 1)
        self.assertFalse(stale.qy_plan_date)
        self.assertEqual(stale.qy_plan_slot, SLOT_WAITING)
        self.assertEqual(current.qy_plan_date, WEDNESDAY, '這一週的不能被動到')
        self.assertEqual(Activity.qy_todo_week_info(fields.Date.to_string(MONDAY))['carry_count'], 0)

    def test_carry_over_only_touches_own(self):
        other = self._standalone(user=self.user_b, qy_plan_date=MONDAY - timedelta(days=3))
        self.Activity.with_user(self.user_a).qy_todo_carry_over(fields.Date.to_string(MONDAY))
        self.assertTrue(other.qy_plan_date, '不能動到別人的待辦')

    # ------------------------------------------------------------------
    # 週報
    # ------------------------------------------------------------------
    def test_weekly_report_snapshot(self):
        planned_done = self._standalone(qy_plan_date=MONDAY, qy_estimated_hours=TWO_HOURS, summary='計畫內完成')
        self._standalone(qy_plan_date=WEDNESDAY, qy_estimated_hours=TWO_HOURS, summary='計畫內未完成')
        unplanned = self._standalone(summary='臨時插入')
        self._standalone(qy_plan_date=NEXT_MONDAY, summary='下週的')
        # 完成日期直接指定在那一週（不依賴今天是哪一天）
        self.Log.sudo().create(planned_done._qy_todo_log_vals('done') | {'done_date': WEDNESDAY, 'actual_hours': 1.0})
        planned_done.unlink()
        self.Log.sudo().create(unplanned._qy_todo_log_vals('done') | {'done_date': WEDNESDAY, 'actual_hours': 0.5})
        unplanned.unlink()

        Report = self.env['qy.weekly.report'].with_user(self.user_a)
        action = Report.action_open_for_week(fields.Date.to_string(WEDNESDAY))
        report = Report.browse(action['res_id'])
        self.assertEqual(report.week_start, MONDAY, '不管傳星期幾都收成週一')
        self.assertEqual(report.planned_count, 2)
        self.assertEqual(report.done_count, 1)
        self.assertEqual(report.extra_count, 1)
        self.assertEqual(report.planned_hours, TWO_HOURS * 2)
        self.assertEqual(report.actual_hours, 1.5)
        self.assertEqual(report.completion_rate, HALF_PERCENT)
        self.assertEqual(set(report.plan_line_ids.mapped('name')), {'計畫內完成', '計畫內未完成'})
        self.assertEqual(report.extra_line_ids.mapped('name'), ['臨時插入'])

        # 再開一次同一週：不重複建立、重新整理後筆數不變
        again = Report.action_open_for_week(fields.Date.to_string(MONDAY))
        self.assertEqual(again['res_id'], report.id)
        self.assertEqual(len(report.line_ids), 3)

    def test_weekly_report_confirmed_is_frozen(self):
        Report = self.env['qy.weekly.report'].with_user(self.user_a)
        report = Report.create({'week_start': WEDNESDAY})
        self.assertEqual(report.week_start, week_start_of(WEDNESDAY))
        report.action_confirm()
        with self.assertRaises(UserError):
            report.action_generate()
        report.action_reset_draft()
        report.action_generate()

    def test_weekly_report_private(self):
        self.env['qy.weekly.report'].with_user(self.user_a).create({'week_start': MONDAY})
        self.assertEqual(self.env['qy.weekly.report'].with_user(self.user_b).search_count([]), 0)
