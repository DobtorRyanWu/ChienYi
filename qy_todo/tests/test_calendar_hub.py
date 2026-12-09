# -*- coding: utf-8 -*-
from datetime import date, datetime
from unittest.mock import patch

from freezegun import freeze_time

from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase

from ..models.ir_ui_view import ACTIVITIES_VIEW_TYPE, CALENDAR_ACTION_NAME, CALENDAR_ACTION_XMLID
from ..models.mail_activity import NOTIFY_BUS_TYPE

# 測試用的固定日期與時間：負責人在台北（UTC+8），15:00 換成資料庫存的 UTC 是 07:00
TAIPEI = 'Asia/Taipei'
DUE_DAY = date(2026, 12, 10)
DUE_TIME = '15:00'
DUE_UTC = datetime(2026, 12, 10, 7, 0)
LATER_TIME = '15:30'
# 排程跑的時刻（UTC）：到期前、剛到期、改時間後、過期很久
BEFORE_DUE = '2026-12-10 06:55:00'
JUST_DUE = '2026-12-10 07:03:00'
AFTER_LATER_TIME = '2026-12-10 07:33:00'
LONG_AFTER_DUE = '2026-12-10 09:30:00'


@tagged('post_install', '-at_install', 'qy_todo')
class TestQyCalendarHub(TransactionCase):
    """1.7.0：待辦的時間與到時間通知、「活動」檢視、原生日曆動作改名"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, login='qy_hub_a', groups='base.group_user', tz=TAIPEI)
        cls.Activity = cls.env['mail.activity']
        cls.Action = cls.env['ir.actions.act_window']

    def _timed_todo(self, **extra):
        vals = {'summary': '打給王先生', 'user_id': self.user.id, 'date_deadline': DUE_DAY,
                'qy_due_time': DUE_TIME, 'qy_notify': True}
        vals.update(extra)
        return self.Activity.with_user(self.user)._qy_todo_create_standalone(vals)

    def _run_cron(self, now):
        """在指定時刻跑一次通知排程；回傳（發了幾則, 跳提示被叫了幾次, 收件匣多了幾則）"""
        Message = self.env['mail.message']
        domain = [('partner_ids', 'in', self.user.partner_id.ids), ('message_type', '=', 'user_notification')]
        before = Message.search_count(domain)
        partner_class = type(self.env['res.partner'])
        with freeze_time(now), patch.object(partner_class, '_bus_send', autospec=True) as bus_send:
            sent = self.Activity._qy_todo_send_due_notifications()
        popups = [call for call in bus_send.call_args_list if call.args[1] == NOTIFY_BUS_TYPE]
        return sent, len(popups), Message.search_count(domain) - before

    # ------------------------------------------------------------------
    # 時間
    # ------------------------------------------------------------------
    def test_due_datetime_uses_assignee_timezone(self):
        """截止日＋時間依負責人的時區換成時間點；沒填時間就是空的"""
        todo = self._timed_todo()
        self.assertEqual(todo.qy_due_datetime, DUE_UTC)
        todo.qy_due_time = False
        self.assertFalse(todo.qy_due_datetime)

    def test_calendar_item_carries_time(self):
        """日曆要的資料裡帶著時間（畫面用它把待辦排在那個時段）；沒填時間是 False"""
        self.assertEqual(self._timed_todo()._qy_todo_calendar_item()['time'], DUE_TIME)
        self.assertIs(self._timed_todo(qy_due_time=False)._qy_todo_calendar_item()['time'], False)

    def test_create_wizard_passes_time(self):
        """新增待辦視窗填的時間與通知開關會寫到待辦上"""
        wizard = self.env['qy.todo.create.wizard'].with_user(self.user).create({
            'summary': '回電', 'date_deadline': DUE_DAY, 'due_time': DUE_TIME, 'notify': False,
        })
        wizard.action_create()
        todo = self.Activity.search([('user_id', '=', self.user.id), ('summary', '=', '回電')])
        self.assertEqual(len(todo), 1)
        self.assertEqual(todo.qy_due_time, DUE_TIME)
        self.assertFalse(todo.qy_notify)

    # ------------------------------------------------------------------
    # 到時間通知
    # ------------------------------------------------------------------
    def test_notifies_once_when_due(self):
        """時間還沒到不通知；到了通知一次（跳提示＋收件匣各一則）；再跑不會重發"""
        todo = self._timed_todo()
        self.assertEqual(self._run_cron(BEFORE_DUE), (0, 0, 0))
        self.assertFalse(todo.qy_notified_at)
        self.assertEqual(self._run_cron(JUST_DUE), (1, 1, 1))
        self.assertTrue(todo.qy_notified_at)
        self.assertEqual(self._run_cron(JUST_DUE), (0, 0, 0))

    def test_changing_time_notifies_again(self):
        """通知過之後改了時間：到新的時間要再通知一次"""
        todo = self._timed_todo()
        self._run_cron(JUST_DUE)
        todo.qy_due_time = LATER_TIME
        self.assertFalse(todo.qy_notified_at)
        self.assertEqual(self._run_cron(JUST_DUE), (0, 0, 0))
        self.assertEqual(self._run_cron(AFTER_LATER_TIME), (1, 1, 1))

    def test_notify_switched_off(self):
        """沒勾「到時間通知」的不發"""
        todo = self._timed_todo(qy_notify=False)
        self.assertEqual(self._run_cron(JUST_DUE), (0, 0, 0))
        self.assertFalse(todo.qy_notified_at)

    def test_no_time_no_notification(self):
        """沒填時間的待辦不發（就算有勾通知）"""
        self._timed_todo(qy_due_time=False)
        self.assertEqual(self._run_cron(LONG_AFTER_DUE), (0, 0, 0))

    def test_stale_is_marked_but_not_sent(self):
        """到期很久才被排程看到（例如排程停過）：不補發，但記成處理過，下次不再撈"""
        todo = self._timed_todo()
        self.assertEqual(self._run_cron(LONG_AFTER_DUE), (0, 0, 0))
        self.assertTrue(todo.qy_notified_at)

    def test_done_todo_is_not_notified(self):
        """時間到之前就做完的待辦不通知"""
        todo = self._timed_todo()
        todo.with_user(self.user).action_feedback(feedback='完成')
        self.assertEqual(self._run_cron(JUST_DUE), (0, 0, 0))

    # ------------------------------------------------------------------
    # 「活動」檢視與原生日曆的動作
    # ------------------------------------------------------------------
    def test_activities_view_type_is_registered(self):
        """切換鈕認得「活動」這種檢視，會議這個模型拿得到它的畫面定義"""
        info = self.env['ir.ui.view'].get_view_info()
        self.assertIn(ACTIVITIES_VIEW_TYPE, info)
        self.assertTrue(info[ACTIVITIES_VIEW_TYPE]['multi_record'])
        views = self.env['calendar.event'].with_user(self.user).get_views([(False, ACTIVITIES_VIEW_TYPE)])
        self.assertIn('<%s' % ACTIVITIES_VIEW_TYPE, views['views'][ACTIVITIES_VIEW_TYPE]['arch'])

    def test_calendar_action_renamed_and_has_activities(self):
        """原生日曆的動作：每一種已安裝的語言都叫「行事曆」，切換鈕有「活動」而且排在表單前面"""
        action = self.env.ref(CALENDAR_ACTION_XMLID)
        for lang_code, _lang_name in self.env['res.lang'].get_installed():
            self.assertEqual(action.with_context(lang=lang_code).name, CALENDAR_ACTION_NAME, lang_code)
        modes = action.view_mode.split(',')
        self.assertIn(ACTIVITIES_VIEW_TYPE, modes)
        self.assertLess(modes.index(ACTIVITIES_VIEW_TYPE), modes.index('form'))

    def test_add_and_remove_activities_view(self):
        """加「活動」檢視：排在表單前、重複加不會變兩個；拿掉後回到原樣"""
        action = self.Action.create({'name': '測試日曆', 'res_model': 'res.partner', 'view_mode': 'calendar,list,form'})
        action._qy_todo_add_activities_view()
        self.assertEqual(action.view_mode, 'calendar,list,%s,form' % ACTIVITIES_VIEW_TYPE)
        action._qy_todo_add_activities_view()
        self.assertEqual(action.view_mode, 'calendar,list,%s,form' % ACTIVITIES_VIEW_TYPE)
        action._qy_todo_remove_activities_view()
        self.assertEqual(action.view_mode, 'calendar,list,form')

    def test_restore_on_uninstall(self):
        """解除安裝時的還原：所有動作拿掉「活動」檢視，原生日曆的動作不再叫「行事曆」"""
        self.Action._qy_todo_restore_calendar_actions()
        self.assertFalse(self.Action.search_count([('view_mode', 'like', ACTIVITIES_VIEW_TYPE)]))
        action = self.env.ref(CALENDAR_ACTION_XMLID)
        self.assertNotEqual(action.with_context(lang='en_US').name, CALENDAR_ACTION_NAME)
