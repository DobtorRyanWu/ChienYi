# -*- coding: utf-8 -*-
"""後台月曆（淞源 2026-11-26 要求、使用者 11-28 定案：「月曆事項依燈號上色；右側欄最上面放待辦表」）。

* 月曆上每件事項的顏色（lamp_color）跟手機行事曆頁、公司儀表板同一套燈號：
  紅＝逾期還沒完成、黃＝今天、綠＝之後；已完成、取消的不亮燈（灰色）。
* 右側欄的「期限待辦」表（get_deadline_panel）：件數有上限、超過的給「還有 N 件」，
  以看的人自己的權限讀（讀不到的來源列在 denied、別家公司的事項看不到）。
"""
from datetime import datetime

from freezegun import freeze_time

from odoo.tests import tagged

from odoo.addons.construction_office.models import calendar_event as cal

from .common import OfficeCase

EVENT_MODEL = 'construction.calendar.event'
FROZEN_NOW = '2026-11-05 04:00:00'       # UTC；台灣 2026-11-05（四）12:00
PANEL_TEST_LIMIT = 2


def utc(*args):
    return datetime(*args)


@tagged('post_install', '-at_install', 'construction_office')
class TestCalendarPanel(OfficeCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Event = cls.env[EVENT_MODEL]

    def _event(self, name, start, company=None, **vals):
        values = {'name': 'PNL %s' % name, 'company_id': (company or self.co_s).id, 'project_id': self.p1.id,
                  'start': start, 'responsible_user_id': self.staff.id}
        values.update(vals)
        return self.Event.create(values)

    # ── 月曆顏色 ────────────────────────────────────────────────────────
    @freeze_time(FROZEN_NOW)
    def test_lamp_color_follows_lamp_level(self):
        overdue = self._event('逾期', utc(2026, 11, 3, 1, 0))
        today = self._event('今天', utc(2026, 11, 5, 1, 0))
        later = self._event('之後', utc(2026, 11, 9, 1, 0))
        self.assertEqual(overdue.lamp_color, cal.LAMP_COLORS[cal.LAMP_OVERDUE])
        self.assertEqual(today.lamp_color, cal.LAMP_COLORS[cal.LAMP_TODAY])
        self.assertEqual(later.lamp_color, cal.LAMP_COLORS[cal.LAMP_LATER])
        # 三種顏色互不相同（燈號分得出來）
        self.assertEqual(len({overdue.lamp_color, today.lamp_color, later.lamp_color}), 3)

    @freeze_time(FROZEN_NOW)
    def test_done_and_cancelled_are_not_lit(self):
        done = self._event('逾期但已完成', utc(2026, 11, 3, 1, 0), state=cal.STATE_DONE)
        cancelled = self._event('今天但取消', utc(2026, 11, 5, 1, 0), state=cal.STATE_CANCELLED)
        self.assertEqual(done.lamp_color, cal.DONE_COLOR)
        self.assertEqual(cancelled.lamp_color, cal.DONE_COLOR)
        self.assertNotIn(done.lamp_color, cal.LAMP_COLORS.values())

    @freeze_time('2026-11-04 16:30:00')      # 台灣 11-05 00:30：UTC 日期還在 11-04
    def test_lamp_color_uses_taiwan_date(self):
        # UTC 11-04 17:00＝台灣 11-05 01:00：今天（黃），不是 UTC 日期的昨天（紅）
        event = self._event('台灣今天', utc(2026, 11, 4, 17, 0))
        self.assertEqual(event.lamp_color, cal.LAMP_COLORS[cal.LAMP_TODAY])

    # ── 側欄待辦表 ──────────────────────────────────────────────────────
    @freeze_time(FROZEN_NOW)
    def test_panel_lists_deadline_events_with_open_target(self):
        due = self._event('送件', utc(2026, 11, 4, 1, 0), event_type=cal.EVENT_TYPE_DEADLINE)
        self._event('開會不是期限', utc(2026, 11, 4, 1, 0))      # 會議不在期限待辦裡
        data = self.Event.with_user(self.staff).get_deadline_panel()
        mine = [item for item in data['items'] if item['model'] == EVENT_MODEL and item['res_id'] == due.id]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]['level'], 'overdue')
        self.assertEqual(mine[0]['project_name'], self.p1.name)
        self.assertEqual(mine[0]['deadline'], '2026-11-04')
        self.assertNotIn('PNL 開會不是期限', [item['title'] for item in data['items']])

    @freeze_time(FROZEN_NOW)
    def test_panel_limit_and_more_count(self):
        self.Event.search([('event_type', '=', cal.EVENT_TYPE_DEADLINE)]).write({'active': False})
        for index in range(PANEL_TEST_LIMIT + 3):
            self._event('多件%d' % index, utc(2026, 11, 6 + index, 1, 0), event_type=cal.EVENT_TYPE_DEADLINE)
        data = self.Event.with_user(self.staff).get_deadline_panel(limit=PANEL_TEST_LIMIT)
        self.assertEqual(len(data['items']), PANEL_TEST_LIMIT)
        self.assertEqual(data['more'], 3)
        self.assertEqual(data['total'], PANEL_TEST_LIMIT + 3)

    @freeze_time(FROZEN_NOW)
    def test_panel_hides_other_company_and_denied_sources_do_not_raise(self):
        other = self._event('別家公司的送件', utc(2026, 11, 4, 1, 0), company=self.co_b,
                            event_type=cal.EVENT_TYPE_DEADLINE, project_id=False)
        data = self.Event.with_user(self.a_field).get_deadline_panel()      # 營造 A 現場人員
        self.assertNotIn(other.id, [item['res_id'] for item in data['items'] if item['model'] == EVENT_MODEL])
        self.assertIsInstance(data['denied'], list)       # 讀不到的來源只列名稱、不出錯
