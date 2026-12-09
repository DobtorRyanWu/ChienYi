# -*- coding: utf-8 -*-
"""行事曆與待辦：行事曆起訖日、週看板上的會議、原生日曆上的待辦、選單（1.9.0 起兩個入口）。"""
from datetime import date, datetime, timedelta

from lxml import etree

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase
from odoo.tools.safe_eval import safe_eval

from ..models.week_utils import (
    DAY_CONTEXT_KEY, MONTH_START_CONTEXT_KEY, PLAN_SLOTS, SLOT_WAITING, WEEK_START_CONTEXT_KEY, week_start_of,
)

# 測試用的固定日期：2026-11-16 是週一
MONDAY = date(2026, 11, 16)
TUESDAY = MONDAY + timedelta(days=1)
WEDNESDAY = MONDAY + timedelta(days=2)
THURSDAY = MONDAY + timedelta(days=3)
FRIDAY = MONDAY + timedelta(days=4)
SUNDAY = MONDAY + timedelta(days=6)
NEXT_MONDAY = MONDAY + timedelta(days=7)
PREVIOUS_FRIDAY = MONDAY - timedelta(days=3)
TAIPEI = 'Asia/Taipei'      # UTC+8
SLOT_TUESDAY, SLOT_WEDNESDAY, SLOT_THURSDAY = '2_tue', '3_wed', '4_thu'
# 月看板：2026 年 12 月 1 號是週二，共 5 週；2026 年 11 月 1 號是週日，共 6 週
DECEMBER = date(2026, 12, 1)
NOVEMBER = date(2026, 11, 1)
WEEK_1, WEEK_2, WEEK_3, WEEK_4, WEEK_5, WEEK_6 = '1_w1', '2_w2', '3_w3', '4_w4', '5_w5', '6_w6'
OVERDUE_DAYS = 3
# 右側清單最多列幾筆逾期（models/mail_activity.py 的 OVERDUE_PANEL_LIMIT）；測試建比它多的
OVERDUE_SHOWN = 3
OVERDUE_MANY = 7
# 緊急程度看板的欄順序：最急的排最左（models/mail_activity.py 的 URGENCY_BOARD_ORDER）
URGENCY_COLUMNS = ['urgent', 'standard', 'flexible']
# 主選單的兩個入口（views/menus.xml）；1.2.0～1.8.0 是一個入口，名稱是 OLD_SINGLE_APP_NAME
CALENDAR_ROOT = 'qy_todo.menu_qy_calendar_root'
TODO_ROOT = 'qy_todo.menu_qy_todo_root'
CALENDAR_APP_NAME = '行事曆'
TODO_APP_NAME = '待辦事項'
OLD_SINGLE_APP_NAME = '待辦與行事曆'
USER_LANG = 'zh_TW'     # 使用者實際看到的語言：選單名稱要用它讀，才抓得到殘留的舊翻譯


@tagged('post_install', '-at_install', 'qy_todo')
class TestQyWorkspace(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_a = new_test_user(
            cls.env, login='qy_ws_a', groups='base.group_user,project.group_project_user', tz=TAIPEI)
        cls.user_b = new_test_user(
            cls.env, login='qy_ws_b', groups='base.group_user,project.group_project_user', tz=TAIPEI)
        cls.manager = new_test_user(
            cls.env, login='qy_ws_manager',
            groups='base.group_user,project.group_project_user,qy_todo.group_qy_todo_manager', tz=TAIPEI)
        cls.Activity = cls.env['mail.activity']
        cls.Event = cls.env['calendar.event']
        cls.Menu = cls.env['ir.ui.menu']

    def _todo(self, user=None, **extra):
        user = user or self.user_a
        vals = {'summary': '回覆報價', 'user_id': user.id, 'date_deadline': WEDNESDAY}
        vals.update(extra)
        return self.Activity.with_user(user)._qy_todo_create_standalone(vals)

    def _meeting(self, name, start, stop, users, **extra):
        vals = {
            'name': name, 'start': start, 'stop': stop,
            'partner_ids': [(6, 0, users.mapped('partner_id').ids)],
        }
        vals.update(extra)
        return self.Event.create(vals)

    def _week_meetings(self, user=None, week=MONDAY):
        user = user or self.user_a
        return self.Event.with_user(user).qy_todo_week_meetings(fields.Date.to_string(week))

    # ------------------------------------------------------------------
    # 畫在行事曆上的起訖日
    # ------------------------------------------------------------------
    def test_cal_range_without_plan_date_uses_deadline(self):
        activity = self._todo(date_deadline=WEDNESDAY)
        self.assertEqual((activity.qy_cal_start, activity.qy_cal_stop), (WEDNESDAY, WEDNESDAY))

    def test_cal_range_spans_plan_date_to_deadline(self):
        activity = self._todo(qy_plan_date=MONDAY, date_deadline=THURSDAY)
        self.assertEqual((activity.qy_cal_start, activity.qy_cal_stop), (MONDAY, THURSDAY))

    def test_cal_range_plan_after_deadline_is_single_day(self):
        """排在截止日之後才做：迄日不能早於起日，不然行事曆畫不出來"""
        activity = self._todo(qy_plan_date=FRIDAY, date_deadline=TUESDAY)
        self.assertEqual((activity.qy_cal_start, activity.qy_cal_stop), (FRIDAY, FRIDAY))

    def test_cal_range_follows_plan_date_changes(self):
        activity = self._todo(date_deadline=THURSDAY)
        activity.qy_plan_date = TUESDAY
        self.assertEqual((activity.qy_cal_start, activity.qy_cal_stop), (TUESDAY, THURSDAY))
        activity.qy_plan_date = False
        self.assertEqual((activity.qy_cal_start, activity.qy_cal_stop), (THURSDAY, THURSDAY))

    # ------------------------------------------------------------------
    # 週看板上的會議
    # ------------------------------------------------------------------
    def test_week_meetings_use_user_timezone(self):
        """UTC 週一 23:30 的會議，在台北是週二 07:30：要列在週二那一欄"""
        meeting = self._meeting(
            '跨時區週會', datetime(2026, 11, 16, 23, 30), datetime(2026, 11, 17, 0, 30), self.user_a)
        by_slot = self._week_meetings()
        self.assertEqual(list(by_slot), [SLOT_TUESDAY])
        self.assertEqual(by_slot[SLOT_TUESDAY], [
            {'id': meeting.id, 'name': '跨時區週會', 'time': '07:30', 'allday': False}])

    def test_week_meetings_allday_spanning_two_days(self):
        meeting = self._meeting(
            '兩天研習', datetime(2026, 11, 18, 8, 0), datetime(2026, 11, 19, 18, 0), self.user_a, allday=True)
        by_slot = self._week_meetings()
        self.assertEqual(sorted(by_slot), [SLOT_WEDNESDAY, SLOT_THURSDAY])
        for slot in (SLOT_WEDNESDAY, SLOT_THURSDAY):
            self.assertEqual([m['id'] for m in by_slot[slot]], [meeting.id])
            self.assertTrue(by_slot[slot][0]['allday'])

    def test_week_meetings_order_allday_first_then_by_time(self):
        late = self._meeting('下午會議', datetime(2026, 11, 18, 7, 0), datetime(2026, 11, 18, 8, 0), self.user_a)
        early = self._meeting('早上會議', datetime(2026, 11, 18, 1, 0), datetime(2026, 11, 18, 2, 0), self.user_a)
        allday = self._meeting(
            '整天活動', datetime(2026, 11, 18, 8, 0), datetime(2026, 11, 18, 18, 0), self.user_a, allday=True)
        by_slot = self._week_meetings()
        self.assertEqual([m['id'] for m in by_slot[SLOT_WEDNESDAY]], [allday.id, early.id, late.id])
        self.assertEqual([m['time'] for m in by_slot[SLOT_WEDNESDAY]][1:], ['09:00', '15:00'])

    def test_week_meetings_skip_declined_and_not_invited(self):
        declined = self._meeting(
            '我婉拒的會', datetime(2026, 11, 18, 2, 0), datetime(2026, 11, 18, 3, 0), self.user_a | self.user_b)
        declined.attendee_ids.filtered(lambda a: a.partner_id == self.user_a.partner_id).state = 'declined'
        self._meeting('沒邀我的會', datetime(2026, 11, 18, 4, 0), datetime(2026, 11, 18, 5, 0), self.user_b)
        self.assertEqual(self._week_meetings(self.user_a), {})
        # 同一場會，沒婉拒的人照樣看得到
        self.assertEqual(len(self._week_meetings(self.user_b)[SLOT_WEDNESDAY]), 2)

    def test_week_meetings_only_within_that_week(self):
        self._meeting('上週五', datetime(2026, 11, 13, 2, 0), datetime(2026, 11, 13, 3, 0), self.user_a)
        self._meeting('下週一', datetime(2026, 11, 23, 2, 0), datetime(2026, 11, 23, 3, 0), self.user_a)
        # 台北的週日 23:00 還在這一週（UTC 是週日 15:00）
        last = self._meeting('週日晚上', datetime(2026, 11, 22, 15, 0), datetime(2026, 11, 22, 15, 30), self.user_a)
        by_slot = self._week_meetings()
        self.assertEqual(list(by_slot), ['7_sun'])
        self.assertEqual(by_slot['7_sun'][0]['id'], last.id)

    def test_week_info_includes_meetings(self):
        """週看板前端只呼叫 qy_todo_week_info，會議要跟著一起回來"""
        meeting = self._meeting(
            '專案週會', datetime(2026, 11, 17, 2, 0), datetime(2026, 11, 17, 3, 0), self.user_a)
        info = self.Activity.with_user(self.user_a).qy_todo_week_info(fields.Date.to_string(MONDAY))
        self.assertEqual([m['id'] for m in info['meetings'][SLOT_TUESDAY]], [meeting.id])
        self.assertNotIn(SLOT_WAITING, info['meetings'])

    # ------------------------------------------------------------------
    # 原生日曆上的待辦
    # ------------------------------------------------------------------
    def _calendar_item_ids(self, user, start=MONDAY, stop=SUNDAY):
        items = self.Activity.with_user(user).qy_todo_calendar_items(
            fields.Date.to_string(start), fields.Date.to_string(stop))
        return [item['id'] for item in items]

    def test_calendar_items_only_own_and_overlapping(self):
        mine = self._todo(qy_plan_date=TUESDAY, date_deadline=THURSDAY)
        spanning = self._todo(qy_plan_date=PREVIOUS_FRIDAY, date_deadline=NEXT_MONDAY)    # 橫跨整週
        self._todo(qy_plan_date=PREVIOUS_FRIDAY, date_deadline=PREVIOUS_FRIDAY)           # 上週就結束
        self._todo(date_deadline=NEXT_MONDAY)                                              # 下週才開始
        self._todo(user=self.user_b, qy_plan_date=TUESDAY, date_deadline=THURSDAY)         # 別人的
        self.assertEqual(self._calendar_item_ids(self.user_a), [spanning.id, mine.id])

    def test_calendar_items_fields(self):
        activity = self._todo(summary='送審文件', qy_plan_date=TUESDAY, date_deadline=THURSDAY, qy_urgency='urgent')
        item = self.Activity.with_user(self.user_a).qy_todo_calendar_items(
            fields.Date.to_string(MONDAY), fields.Date.to_string(SUNDAY))[0]
        self.assertEqual(item, {
            'id': activity.id, 'title': '送審文件',
            'start': fields.Date.to_string(TUESDAY), 'stop': fields.Date.to_string(THURSDAY),
            'deadline': fields.Date.to_string(THURSDAY), 'urgency': 'urgent', 'state': activity.state,
            # 1.7.0 多回「時間」：這筆沒填，所以是 False（有填的情形在 test_calendar_hub.py）
            'time': False,
        })

    def test_calendar_items_skip_done(self):
        activity = self._todo(qy_plan_date=TUESDAY, date_deadline=THURSDAY)
        activity.action_done()
        self.assertEqual(self._calendar_item_ids(self.user_a), [])

    def test_calendar_items_reject_bad_range(self):
        with self.assertRaises(UserError):
            self.Activity.with_user(self.user_a).qy_todo_calendar_items('不是日期', fields.Date.to_string(SUNDAY))
        with self.assertRaises(UserError):
            self.Activity.with_user(self.user_a).qy_todo_calendar_items(
                fields.Date.to_string(SUNDAY), fields.Date.to_string(MONDAY))

    # ------------------------------------------------------------------
    # 選單：原生兩個圖示收起來，換成我們的兩個入口「行事曆」「待辦事項」
    # ------------------------------------------------------------------
    def _child_menus(self, user, root_xmlid=TODO_ROOT):
        """這個使用者在某個入口底下第一層看得到的選單（預設看「待辦事項」）"""
        root = self.env.ref(root_xmlid)
        return self.Menu.with_user(user).search([('parent_id', '=', root.id)])

    def _apps(self, user):
        """主選單實際送給瀏覽器的那一份：這個使用者看得到的入口，照畫面上的順序"""
        menus = self.Menu.with_user(user).with_context(lang=USER_LANG).load_menus(False)
        return [menus[app_id] for app_id in menus['root']['children']]

    def test_native_app_icons_are_hidden(self):
        roots = self.Menu.with_user(self.user_a).get_user_roots()
        self.assertIn(self.env.ref(CALENDAR_ROOT), roots)
        self.assertIn(self.env.ref(TODO_ROOT), roots)
        self.assertNotIn(self.env.ref('calendar.mail_menu_calendar'), roots)
        self.assertNotIn(self.env.ref('project_todo.menu_todo_todos'), roots)
        # 主選單實際送給瀏覽器的那一份也一樣
        app_ids = self.Menu.with_user(self.user_a).load_menus(False)['root']['children']
        self.assertIn(self.env.ref(CALENDAR_ROOT).id, app_ids)
        self.assertIn(self.env.ref(TODO_ROOT).id, app_ids)
        self.assertNotIn(self.env.ref('calendar.mail_menu_calendar').id, app_ids)
        self.assertNotIn(self.env.ref('project_todo.menu_todo_todos').id, app_ids)

    def test_two_entries_calendar_then_todo(self):
        """1.9.0（使用者 12-04：把行事曆跟待辦拆開）：主選單是「行事曆」「待辦事項」兩個圖示，
        行事曆排前面、兩個相鄰；舊的一個入口「待辦與行事曆」不再出現"""
        apps = self._apps(self.user_a)
        names = [app['name'] for app in apps]
        # 用名稱數：原生的「日曆」「待辦事項」兩個圖示有收起來才會各只有一個
        self.assertEqual(names.count(CALENDAR_APP_NAME), 1, names)
        self.assertEqual(names.count(TODO_APP_NAME), 1, names)
        self.assertNotIn(OLD_SINGLE_APP_NAME, names)
        calendar_at = names.index(CALENDAR_APP_NAME)
        self.assertEqual(names[calendar_at + 1], TODO_APP_NAME, names)
        self.assertEqual(apps[calendar_at]['id'], self.env.ref(CALENDAR_ROOT).id)
        self.assertEqual(apps[calendar_at + 1]['id'], self.env.ref(TODO_ROOT).id)
        # 兩個都要有自己的圖示（沒有圖的入口在圖示牆上是一塊空白）
        for xmlid in (CALENDAR_ROOT, TODO_ROOT):
            root = self.env.ref(xmlid)
            self.assertTrue(root.web_icon, xmlid)
            self.assertTrue(root.web_icon_data, xmlid)
        self.assertNotEqual(self.env.ref(CALENDAR_ROOT).web_icon, self.env.ref(TODO_ROOT).web_icon)

    def test_native_screens_are_rehomed(self):
        """圖示收掉後，日曆的畫面要從新入口點得到；
        1.4.0 起「我的一週」「我的一月」「個人便條」都沒有選單（使用者 12-01 說太累贅）；
        1.4.3 加回一頁「待辦事項」清單（使用者 12-02：待辦要有自己一頁）"""
        calendar_actions = self._child_menus(self.user_a, CALENDAR_ROOT).mapped('action')
        todo_actions = self._child_menus(self.user_a).mapped('action')
        actions = calendar_actions + todo_actions
        self.assertIn(self.env.ref('calendar.action_calendar_event'), actions)
        self.assertNotIn(self.env.ref('project_todo.project_task_preload_action_todo'), actions)
        self.assertNotIn(self.env.ref('qy_todo.action_qy_todo_my_board'), actions)
        self.assertNotIn(self.env.ref('qy_todo.action_qy_todo_my_month'), actions)
        for xmlid in ('qy_todo.menu_qy_todo_my_board', 'qy_todo.menu_qy_todo_my_month', 'qy_todo.menu_qy_todo_notes'):
            self.assertFalse(self.env.ref(xmlid, raise_if_not_found=False), xmlid)
        # 留下來的四頁一頁都沒少，只是分到兩個入口（1.9.0）：
        # 「行事曆」底下是行事曆；「待辦事項」底下是待辦事項、我的週報、完成紀錄
        self.assertCountEqual(calendar_actions, [self.env.ref('calendar.action_calendar_event')])
        self.assertCountEqual(todo_actions, [
            self.env.ref('qy_todo.action_qy_todo_mine'),
            self.env.ref('qy_todo.action_qy_weekly_report_mine'),
            self.env.ref('qy_todo.action_qy_todo_log'),
        ])

    def test_todo_page_lists_only_own_todos(self):
        """「待辦事項」那一頁只列自己的待辦（別人的不會混進來）"""
        own = self._todo(summary='自己的')
        others = self._todo(user=self.user_b, summary='別人的')
        action = self.env.ref('qy_todo.action_qy_todo_mine')
        listed = self.Activity.with_user(self.user_a).search(
            safe_eval(action.domain, {'uid': self.user_a.id}))
        self.assertIn(own, listed)
        self.assertNotIn(others, listed)
        self.assertEqual(set(listed.mapped('user_id').ids), {self.user_a.id})

    # ------------------------------------------------------------------
    # 1.5.0：「待辦事項」右上角切清單／看板／日曆，看板兩種
    # ------------------------------------------------------------------
    def _views_by_mode(self, action):
        """動作上每一種畫面掛的是哪一張"""
        return {line.view_mode: line.view_id for line in action.view_ids}

    def _arch_root(self, view, view_type):
        """瀏覽器實際拿到的那一份畫面定義（繼承都套完之後）的根節點"""
        arch = self.Activity.with_user(self.user_a).get_view(view.id, view_type)['arch']
        return etree.fromstring(arch)

    def test_todo_page_switches_list_kanban_calendar(self):
        """「待辦事項」右上角要能切清單／看板／日曆（使用者 12-02：切換的地方都不見了）。
        一個動作只有一種畫面時 Odoo 不畫切換鈕；1.4.3 只掛了清單，所以沒有。進來先開清單"""
        action = self.env.ref('qy_todo.action_qy_todo_mine')
        self.assertEqual(action.view_mode, 'list,kanban,calendar,form')
        # 瀏覽器照這個順序畫切換鈕，第一個就是進來先開的畫面
        self.assertEqual([view_type for _view_id, view_type in action.views], ['list', 'kanban', 'calendar', 'form'])
        views = self._views_by_mode(action)
        self.assertEqual(views['list'], self.env.ref('qy_todo.view_qy_todo_activity_list_mine'))
        self.assertEqual(views['kanban'], self.env.ref('qy_todo.view_qy_todo_activity_kanban_urgency'))
        self.assertEqual(views['calendar'], self.env.ref('qy_todo.view_qy_todo_activity_calendar'))
        # 看板：依緊急程度分欄、套緊急程度看板的前端；欄頭不放進度條（沒有進度條時欄頭自己顯示筆數）
        kanban = self._arch_root(views['kanban'], 'kanban')
        self.assertEqual(kanban.get('default_group_by'), 'qy_urgency')
        self.assertEqual(kanban.get('js_class'), 'qy_todo_urgency_board')
        self.assertIsNone(kanban.find('progressbar'))
        # 卡片跟週看板共用：完成、延期兩顆按鈕都在
        buttons = {button.get('name') for button in kanban.iter('button')}
        self.assertLessEqual({'action_qy_done_wizard', 'action_qy_postpone_wizard'}, buttons)

    def test_todo_board_actions_match_todo_page(self):
        """看板上方「天｜週｜月」開的三個動作：只有看板不同，其餘跟「待辦事項」一樣，而且都沒有選單。
        天／週／月指看的範圍（使用者 12-02 選的）：週＝原本的週看板、月＝原本的月看板"""
        mine = self.env.ref('qy_todo.action_qy_todo_mine')
        mine_views = self._views_by_mode(mine)
        own = self._todo(summary='自己的')
        others = self._todo(user=self.user_b, summary='別人的')
        boards = {
            'qy_todo.action_qy_todo_mine_day': ('qy_todo.view_qy_todo_activity_kanban_day', 'qy_todo_day_board'),
            'qy_todo.action_qy_todo_mine_week': ('qy_todo.view_qy_todo_activity_kanban', 'qy_todo_week_board'),
            'qy_todo.action_qy_todo_mine_month': ('qy_todo.view_qy_todo_activity_kanban_month', 'qy_todo_month_board'),
        }
        for xmlid, (kanban_xmlid, js_class) in boards.items():
            with self.subTest(action=xmlid):
                action = self.env.ref(xmlid)
                self.assertEqual(action.name, mine.name)
                self.assertEqual(action.domain, mine.domain)
                self.assertEqual(action.search_view_id, mine.search_view_id)
                self.assertEqual([view_type for _view_id, view_type in action.views],
                                 [view_type for _view_id, view_type in mine.views])
                views = self._views_by_mode(action)
                self.assertEqual(views['kanban'], self.env.ref(kanban_xmlid))
                for view_type in ('list', 'calendar', 'form'):
                    self.assertEqual(views[view_type], mine_views[view_type], view_type)
                self.assertEqual(self._arch_root(views['kanban'], 'kanban').get('js_class'), js_class)
                self.assertFalse(self.Menu.search([('action', '=', f'ir.actions.act_window,{action.id}')]))
                # 範圍：只列自己的
                listed = self.Activity.with_user(self.user_a).search(
                    safe_eval(action.domain, {'uid': self.user_a.id}))
                self.assertIn(own, listed)
                self.assertNotIn(others, listed)

    def _day(self, day):
        """天看板的前端帶給伺服器的 context：那一天，加上那一天所在那一週的週一"""
        return self.Activity.with_user(self.user_a).with_context(**{
            DAY_CONTEXT_KEY: fields.Date.to_string(day),
            WEEK_START_CONTEXT_KEY: fields.Date.to_string(week_start_of(day)),
        })

    def _plan_slot_columns(self, Activity, domain):
        groups = Activity.web_read_group(domain, ['qy_plan_slot'], ['qy_plan_slot'])['groups']
        return [group['qy_plan_slot'] for group in groups]

    def test_day_board_columns_only_waiting_and_that_day(self):
        """天看板只有「等待排程」和那一天兩欄（沒有卡片的也要有欄，卡片才拖得進去）；
        週看板沒帶「那一天」，照舊等待排程＋週一到週日八欄"""
        domain = [('user_id', '=', self.user_a.id)]
        self.assertEqual(self._plan_slot_columns(self._day(WEDNESDAY), domain), [SLOT_WAITING, SLOT_WEDNESDAY])
        self.assertEqual(self._plan_slot_columns(self._day(THURSDAY), domain), [SLOT_WAITING, SLOT_THURSDAY])
        week = self.Activity.with_user(self.user_a).with_context(
            **{WEEK_START_CONTEXT_KEY: fields.Date.to_string(MONDAY)})
        self.assertEqual(self._plan_slot_columns(week, domain), [slot for slot, _label in PLAN_SLOTS])
        # 那一天帶了看不懂的值：當成沒帶（八欄），不要整頁壞掉
        broken = self.Activity.with_user(self.user_a).with_context(**{DAY_CONTEXT_KEY: 'not-a-date'})
        self.assertEqual(self._plan_slot_columns(broken, domain), [slot for slot, _label in PLAN_SLOTS])

    def test_day_board_drag_schedules_on_that_day(self):
        """天看板把卡片從「等待排程」拖到那一天＝排到那一天；拖回去＝退回等待排程"""
        todo = self._todo(summary='拖到週四')
        self.assertFalse(todo.qy_plan_date)
        self._day(THURSDAY).browse(todo.id).write({'qy_plan_slot': SLOT_THURSDAY})
        self.assertEqual(todo.qy_plan_date, THURSDAY)
        self._day(THURSDAY).browse(todo.id).write({'qy_plan_slot': SLOT_WAITING})
        self.assertFalse(todo.qy_plan_date)

    def test_urgency_board_columns_always_three_urgent_first(self):
        """緊急程度看板：三欄固定都在（沒有卡片的欄也要有，卡片才拖得進去），最急的排最左"""
        todo = self._todo(summary='只有一筆標準的')
        self.assertEqual(todo.qy_urgency, 'standard')
        domain = [('user_id', '=', self.user_a.id)]
        groups = self.Activity.with_user(self.user_a).web_read_group(
            domain, ['qy_urgency'], ['qy_urgency'])['groups']
        self.assertEqual([group['qy_urgency'] for group in groups], URGENCY_COLUMNS)
        counts = {group['qy_urgency']: group['qy_urgency_count'] for group in groups}
        self.assertEqual(counts, {'urgent': 0, 'standard': 1, 'flexible': 0})
        # 拖到別欄＝改緊急程度（看板只寫這一個欄位）
        todo.with_user(self.user_a).write({'qy_urgency': 'urgent'})
        groups = self.Activity.with_user(self.user_a).web_read_group(
            domain, ['qy_urgency'], ['qy_urgency'])['groups']
        counts = {group['qy_urgency']: group['qy_urgency_count'] for group in groups}
        self.assertEqual(counts, {'urgent': 1, 'standard': 0, 'flexible': 0})

    def test_todo_calendar_cannot_delete(self):
        """待辦日曆點開的小視窗不能有「刪除」：直接刪會繞過「取消要寫原因」。
        1.5.0 起這張日曆掛在「待辦事項」，所有人都點得到（之前只有管理者的待辦總覽在用）"""
        calendar = self.env.ref('qy_todo.view_qy_todo_activity_calendar')
        for xmlid in ('qy_todo.action_qy_todo_mine', 'qy_todo.action_qy_todo_mine_day',
                      'qy_todo.action_qy_todo_mine_week', 'qy_todo.action_qy_todo_mine_month',
                      'qy_todo.action_qy_todo_all'):
            self.assertEqual(self._views_by_mode(self.env.ref(xmlid))['calendar'], calendar, xmlid)
        root = self._arch_root(calendar, 'calendar')
        self.assertEqual(root.get('delete'), '0')
        # 日／週／月／年都能切：沒有用 scales 限制，預設先開月
        self.assertIsNone(root.get('scales'))
        self.assertEqual(root.get('mode'), 'month')

    def test_each_app_opens_its_own_page(self):
        """點「行事曆」圖示開的是行事曆、點「待辦事項」圖示開的是待辦事項（各自排第一個的子選單）"""
        calendar_root = self.env.ref(CALENDAR_ROOT)
        todo_root = self.env.ref(TODO_ROOT)
        self.assertEqual(self._child_menus(self.user_a, CALENDAR_ROOT)[:1], self.env.ref('qy_todo.menu_qy_todo_calendar'))
        self.assertEqual(self._child_menus(self.user_a)[:1], self.env.ref('qy_todo.menu_qy_todo_mine'))
        # 瀏覽器拿到的那一份：圖示要開的畫面
        web_menus = self.Menu.with_user(self.user_a).load_web_menus(False)
        self.assertEqual(web_menus[calendar_root.id]['actionID'], self.env.ref('calendar.action_calendar_event').id)
        self.assertEqual(web_menus[todo_root.id]['actionID'], self.env.ref('qy_todo.action_qy_todo_mine').id)

    def test_manage_and_config_menus_need_rights(self):
        """「管理」跟著待辦事項、「設定」（會議類型、提醒）跟著行事曆；看得到的人跟拆入口前一樣"""
        manage = self.env.ref('qy_todo.menu_qy_todo_manage')
        config = self.env.ref('qy_todo.menu_qy_todo_config')
        self.assertEqual(manage.parent_id, self.env.ref(TODO_ROOT))
        self.assertEqual(config.parent_id, self.env.ref(CALENDAR_ROOT))
        self.assertNotIn(manage, self._child_menus(self.user_a))
        self.assertNotIn(config, self._child_menus(self.user_a, CALENDAR_ROOT))
        self.assertIn(manage, self._child_menus(self.manager))
        self.assertNotIn(config, self._child_menus(self.manager, CALENDAR_ROOT))
        admin = self.env.ref('base.user_admin')
        self.assertIn(config, self._child_menus(admin, CALENDAR_ROOT))

    def test_my_board_has_no_calendar_view(self):
        """個人的行事曆只留「行事曆」選單那一張；待辦總覽（管理）保留待辦行事曆"""
        my_board = self.env.ref('qy_todo.action_qy_todo_my_board')
        self.assertEqual(my_board.view_mode, 'kanban,list,form')
        self.assertEqual(my_board.view_ids.mapped('view_mode'), ['kanban', 'list', 'form'])
        self.assertIn('calendar', self.env.ref('qy_todo.action_qy_todo_all').view_mode.split(','))

    # ------------------------------------------------------------------
    # 原生日曆右側欄的清單：逾期的不限日期範圍
    # ------------------------------------------------------------------
    def test_calendar_data_lists_overdue_outside_range(self):
        today = fields.Date.context_today(self.Activity.with_user(self.user_a))
        overdue = self._todo(date_deadline=today - timedelta(days=OVERDUE_DAYS))
        self._todo(user=self.user_b, date_deadline=today - timedelta(days=OVERDUE_DAYS))     # 別人逾期的不列
        upcoming = self._todo(date_deadline=today + timedelta(days=OVERDUE_DAYS))
        range_start = today + timedelta(days=1)
        data = self.Activity.with_user(self.user_a).qy_todo_calendar_data(
            fields.Date.to_string(range_start), fields.Date.to_string(range_start + timedelta(days=6)))
        self.assertEqual([item['id'] for item in data['overdue']], [overdue.id])
        self.assertEqual(data['overdue'][0]['state'], 'overdue')
        self.assertEqual(data['overdue_count'], 1)
        self.assertEqual([item['id'] for item in data['items']], [upcoming.id])

    def test_calendar_data_caps_overdue(self):
        """逾期太多時清單只列最近的 3 筆，另給總數與完整清單（8069 的 admin 有 2,112 筆逾期，本週的被擠到最底下）"""
        Activity = self.Activity.with_user(self.user_a)
        today = fields.Date.context_today(Activity)
        # 第 1～7 天前到期，最近的在前
        overdue = [self._todo(date_deadline=today - timedelta(days=days)) for days in range(1, OVERDUE_MANY + 1)]
        others = self._todo(user=self.user_b, date_deadline=today - timedelta(days=1))     # 別人的不算
        data = Activity.qy_todo_calendar_data(
            fields.Date.to_string(today), fields.Date.to_string(today + timedelta(days=6)))
        self.assertEqual([item['id'] for item in data['overdue']], [todo.id for todo in overdue[:OVERDUE_SHOWN]])
        self.assertEqual(data['overdue_count'], OVERDUE_MANY)
        # 「還有 N 筆更早的逾期」開的清單：自己的全部逾期，不多不少
        action = Activity.qy_todo_overdue_action()
        self.assertEqual(action['res_model'], 'mail.activity')
        listed = Activity.search(action['domain'])
        self.assertEqual(set(listed.ids), {todo.id for todo in overdue})
        self.assertNotIn(others, listed)

    # ------------------------------------------------------------------
    # 月看板：一個月的每一週一欄
    # ------------------------------------------------------------------
    def _month(self, user=None, month=DECEMBER):
        return self.Activity.with_user(user or self.user_a).with_context(
            **{MONTH_START_CONTEXT_KEY: fields.Date.to_string(month)})

    def test_month_slot_follows_plan_date(self):
        cases = [
            (date(2026, 12, 1), WEEK_1), (date(2026, 12, 6), WEEK_1), (date(2026, 12, 7), WEEK_2),
            (date(2026, 12, 31), WEEK_5), (date(2026, 11, 1), WEEK_1), (date(2026, 11, 2), WEEK_2),
            (date(2026, 11, 30), WEEK_6),
        ]
        activity = self._todo(date_deadline=date(2026, 12, 31))
        self.assertEqual(activity.qy_month_slot, SLOT_WAITING)
        for plan_date, slot in cases:
            activity.qy_plan_date = plan_date
            self.assertEqual(activity.qy_month_slot, slot, plan_date)

    def test_month_drag_keeps_weekday(self):
        """12/3（週四）拖到第 3 週 → 12/17（那一週的週四）"""
        activity = self._todo(qy_plan_date=date(2026, 12, 3), date_deadline=date(2026, 12, 31))
        self._month().browse(activity.id).write({'qy_month_slot': WEEK_3})
        self.assertEqual(activity.qy_plan_date, date(2026, 12, 17))
        self.assertEqual(activity.qy_month_slot, WEEK_3)
        self.assertEqual(activity.qy_plan_slot, SLOT_THURSDAY)

    def test_month_drag_clamps_inside_month(self):
        """12/7（週一）拖到第 1 週：那一週的週一是 11/30，不在 12 月，靠回 12/1"""
        activity = self._todo(qy_plan_date=date(2026, 12, 7), date_deadline=date(2026, 12, 31))
        self._month().browse(activity.id).write({'qy_month_slot': WEEK_1})
        self.assertEqual(activity.qy_plan_date, date(2026, 12, 1))
        # 12/13（週日）拖到第 5 週：那一週的週日是 1/3，靠回 12/31
        other = self._todo(qy_plan_date=date(2026, 12, 13), date_deadline=date(2026, 12, 31))
        self._month().browse(other.id).write({'qy_month_slot': WEEK_5})
        self.assertEqual(other.qy_plan_date, date(2026, 12, 31))

    def test_month_drag_from_waiting_and_back(self):
        activity = self._todo(date_deadline=date(2026, 12, 31))
        self._month().browse(activity.id).write({'qy_month_slot': WEEK_2})
        self.assertEqual(activity.qy_plan_date, date(2026, 12, 7))     # 沒排過：那一週的第一天
        self._month().browse(activity.id).write({'qy_month_slot': SLOT_WAITING})
        self.assertFalse(activity.qy_plan_date)
        self.assertEqual(activity.qy_plan_slot, SLOT_WAITING)

    def test_month_drag_writes_schedule_log(self):
        """在月看板拖卡片也要留排程紀錄（跟週看板一樣）"""
        activity = self._todo(date_deadline=date(2026, 12, 31))
        self._month().browse(activity.id).write({'qy_month_slot': WEEK_2})
        self._month().browse(activity.id).write({'qy_month_slot': WEEK_4})
        self.assertEqual(activity.qy_postpone_log_ids.sorted('id').mapped('kind'), ['schedule', 'move'])
        self.assertEqual(activity.qy_postpone_log_ids.sorted('id')[-1].to_date, date(2026, 12, 21))

    def test_month_drag_same_slot_keeps_date(self):
        activity = self._todo(qy_plan_date=date(2026, 12, 9), date_deadline=date(2026, 12, 31))
        self._month().browse(activity.id).write({'qy_month_slot': WEEK_2})
        self.assertEqual(activity.qy_plan_date, date(2026, 12, 9))
        self.assertFalse(activity.qy_postpone_log_ids)

    def test_month_columns_match_displayed_month(self):
        """12 月只有 5 週：不出現第 6 欄；11 月有 6 週：6 欄都在。沒有卡片的週也要有欄"""
        self._todo(qy_plan_date=date(2026, 12, 9), date_deadline=date(2026, 12, 31))
        domain = [('user_id', '=', self.user_a.id)]

        def columns(month):
            groups = self._month(month=month).web_read_group(domain, ['qy_month_slot'], ['qy_month_slot'])['groups']
            return [group['qy_month_slot'] for group in groups]

        self.assertEqual(columns(DECEMBER), [SLOT_WAITING, WEEK_1, WEEK_2, WEEK_3, WEEK_4, WEEK_5])
        self.assertEqual(columns(NOVEMBER), [SLOT_WAITING, WEEK_1, WEEK_2, WEEK_3, WEEK_4, WEEK_5, WEEK_6])

    def test_month_info_weeks_and_carry_over(self):
        old = self._todo(qy_plan_date=date(2026, 11, 20), date_deadline=date(2026, 12, 31))
        self._todo(user=self.user_b, qy_plan_date=date(2026, 11, 20), date_deadline=date(2026, 12, 31))
        Activity = self.Activity.with_user(self.user_a)
        info = Activity.qy_todo_month_info(fields.Date.to_string(date(2026, 12, 15)))
        self.assertEqual((info['month_start'], info['month_end']), ('2026-12-01', '2026-12-31'))
        self.assertEqual(info['carry_count'], 1)
        self.assertEqual(list(info['weeks']), [WEEK_1, WEEK_2, WEEK_3, WEEK_4, WEEK_5])
        self.assertEqual(info['weeks'][WEEK_1], {'start': '2026-12-01', 'end': '2026-12-06'})
        self.assertEqual(info['weeks'][WEEK_5], {'start': '2026-12-28', 'end': '2026-12-31'})
        # 放回等待排程：只動自己的，並留一筆排程紀錄
        self.assertEqual(Activity.qy_todo_month_carry_over(fields.Date.to_string(DECEMBER)), 1)
        self.assertFalse(old.qy_plan_date)
        self.assertEqual(old.qy_postpone_log_ids.kind, 'unschedule')
        self.assertEqual(Activity.qy_todo_month_info(fields.Date.to_string(DECEMBER))['carry_count'], 0)

    def test_month_board_action_kept_without_menu(self):
        """1.4.0 拿掉選單，但月看板的動作與畫面先留著（之後確定不要再刪程式）"""
        action = self.env.ref('qy_todo.action_qy_todo_my_month')
        self.assertNotIn(action, self._child_menus(self.user_a).mapped('action'))
        kanban = action.view_ids.filtered(lambda v: v.view_mode == 'kanban').view_id
        arch = self.Activity.get_view(kanban.id, 'kanban')['arch']
        self.assertIn('default_group_by="qy_month_slot"', arch)
        self.assertIn('js_class="qy_todo_month_board"', arch)


    # ------------------------------------------------------------------
    # 1.4.0：原生待辦事項（個人便條）併進待辦
    # ------------------------------------------------------------------
    def _native_todo(self, name, users, **extra):
        vals = {'name': name, 'user_ids': [(6, 0, users.ids)]}
        vals.update(extra)
        return self.env['project.task'].create(vals)

    def _my_todos(self, user, summary):
        return self.Activity.search([('user_id', '=', user.id), ('summary', '=', summary)])

    def test_import_native_todos(self):
        starred = self._native_todo(
            '買文具', self.user_a, description='<p>帶樣品去</p>', priority='1',
            date_deadline=datetime(2026, 12, 4, 17, 0))       # UTC 12/4 17:00＝台北 12/5 凌晨
        shared = self._native_todo('整理倉庫', self.user_a | self.user_b)
        done = self._native_todo('已經做完的', self.user_a, state='1_done')
        retired = new_test_user(self.env, login='qy_ws_retired', groups='base.group_user')
        orphan = self._native_todo('只有停用的人', retired)
        retired.active = False
        # 建原生任務本身就會發「指派給你」的通知；從這裡開始數，只看搬家有沒有再發
        Notification = self.env["mail.notification"]
        partners = (self.user_a | self.user_b).partner_id
        notified_before = Notification.search_count([('res_partner_id', 'in', partners.ids)])

        self.Activity._qy_todo_import_native_todos()

        todo = self._my_todos(self.user_a, '買文具')
        self.assertEqual(len(todo), 1)
        self.assertEqual(todo.res_model, 'qy.todo.inbox')
        self.assertIn('帶樣品去', str(todo.note))
        self.assertEqual(todo.date_deadline, date(2026, 12, 5), '截止日要換成負責人時區的日期')
        self.assertEqual(todo.qy_importance, 'important', '打星號的標成重要')
        # 沒有截止日的排今天；多位負責人各一筆
        today = fields.Date.context_today(self.Activity)
        self.assertEqual(self._my_todos(self.user_a, '整理倉庫').date_deadline, today)
        self.assertEqual(len(self._my_todos(self.user_b, '整理倉庫')), 1)
        # 搬完的封存（不刪）；做完的、只有停用負責人的不動
        self.assertFalse(starred.active)
        self.assertFalse(shared.active)
        self.assertTrue(starred.exists() and shared.exists())
        self.assertTrue(done.active)
        self.assertFalse(self._my_todos(self.user_a, '已經做完的'))
        self.assertTrue(orphan.active)
        # 搬家不發「有人指派工作給你」的通知
        self.assertEqual(Notification.search_count([('res_partner_id', 'in', partners.ids)]), notified_before)
        # 重跑不會重複建
        self.assertEqual(self.Activity._qy_todo_import_native_todos(), (0, 0, 0))
        self.assertEqual(len(self._my_todos(self.user_a, '買文具')), 1)

    def test_import_native_todos_keeps_reminders(self):
        """任務上的提醒（活動）要一起搬：核心封存任務時會把上面的提醒刪掉（1.4.0 在 odoo18_dev 少了 2 筆）"""
        due = date(2026, 12, 18)
        # ① 原生「新增待辦事項」：同時建任務和一筆同標題的提醒 → 那筆提醒就是這個待辦，搬過去、不另建
        self.env['mail.activity.todo.create'].with_user(self.user_a).create(
            {'summary': '寄報價單', 'date_deadline': due}).create_todo_activity()
        mirror = self._my_todos(self.user_a, '寄報價單')
        mirror_task = self.env['project.task'].search([('name', '=', '寄報價單'), ('user_ids', 'in', self.user_a.ids)])
        self.assertEqual((len(mirror), len(mirror_task)), (1, 1))
        mirror_task.write({'priority': '1', 'description': '<p>附上型錄</p>'})
        # ② 任務沒填截止日、日期只寫在提醒上；③ 提醒給的是別人（不是任務負責人）
        report = self._native_todo('季報', self.user_a)
        own = report.activity_schedule(summary='先收各部門數字', date_deadline=date(2026, 12, 20), user_id=self.user_a.id)
        other = report.activity_schedule(summary='幫忙核對', date_deadline=date(2026, 12, 21), user_id=self.user_b.id)
        # ④ 沒寫標題的提醒：也當成這個待辦本身
        untitled_task = self._native_todo('對帳', self.user_b)
        untitled = untitled_task.activity_schedule(date_deadline=date(2026, 12, 22), user_id=self.user_b.id)

        self.Activity._qy_todo_import_native_todos()

        # ① 還是同一筆，掛到收件匣；日期不變，星號與任務內容補上
        self.assertTrue(mirror.exists(), '提醒不能被封存任務刪掉')
        self.assertEqual(self._my_todos(self.user_a, '寄報價單'), mirror, '不能多建一筆同標題的')
        self.assertEqual((mirror.res_model, mirror.date_deadline), ('qy.todo.inbox', due))
        self.assertEqual(mirror.qy_importance, 'important')
        self.assertIn('附上型錄', str(mirror.note))
        # ② 提醒原樣搬（日期不會變成今天）；任務本身照樣建一筆待辦
        self.assertTrue(own.exists(), '提醒不能被封存任務刪掉')
        self.assertEqual((own.res_model, own.summary, own.date_deadline),
                         ('qy.todo.inbox', '先收各部門數字', date(2026, 12, 20)))
        self.assertEqual(len(self._my_todos(self.user_a, '季報')), 1)
        # ③ 掛到提醒負責人自己的收件匣
        self.assertTrue(other.exists(), '提醒不能被封存任務刪掉')
        self.assertEqual(other.res_model, 'qy.todo.inbox')
        self.assertEqual(self.env['qy.todo.inbox'].sudo().browse(other.res_id).user_id, self.user_b)
        self.assertEqual(other.date_deadline, date(2026, 12, 21))
        # ④ 補上任務標題，不另建
        self.assertTrue(untitled.exists(), '提醒不能被封存任務刪掉')
        self.assertEqual(untitled.summary, '對帳')
        self.assertEqual(self._my_todos(self.user_b, '對帳'), untitled)
        # 任務照樣封存；重跑不會重複搬
        self.assertFalse(mirror_task.active or report.active or untitled_task.active)
        self.assertEqual(self.Activity._qy_todo_import_native_todos(), (0, 0, 0))
