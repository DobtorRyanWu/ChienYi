# -*- coding: utf-8 -*-
from datetime import datetime, time, timedelta

import pytz

from odoo import _, api, fields, models

from .week_utils import DAYS_PER_WEEK, slot_of, to_date, week_start_of

ATTENDEE_DECLINED = 'declined'
MEETING_TIME_FORMAT = '%H:%M'
DEFAULT_TIMEZONE = 'UTC'
# 先多撈前後各一天再用當地日期精算：整天的會議在資料庫裡存的是 UTC 的 08:00～18:00，
# 直接拿「當地一週」換算成的 UTC 範圍去比，在離 UTC 很遠的時區會漏掉頭尾那一天
SEARCH_MARGIN = timedelta(days=1)
ONE_DAY = timedelta(days=1)
# 同一天裡的排序鍵：都比任何 'HH:MM' 小，整天的又比跨日延續的小
ORDER_ALLDAY = ''
ORDER_CONTINUED = ' '


class CalendarEvent(models.Model):
    _inherit = 'calendar.event'

    @api.model
    def _qy_todo_timezone(self):
        """畫面的時區：瀏覽器帶來的 → 使用者設定的 → UTC"""
        name = self.env.context.get('tz') or self.env.user.tz or DEFAULT_TIMEZONE
        try:
            return pytz.timezone(name)
        except pytz.UnknownTimeZoneError:
            return pytz.timezone(DEFAULT_TIMEZONE)

    def _qy_todo_local_days(self, timezone):
        """這場會議佔了當地的哪幾天、開始時間怎麼顯示。回傳 (第一天, 最後一天, 開始時間字串或 False)"""
        self.ensure_one()
        if self.allday:
            return self.start_date, self.stop_date, False
        local_start = pytz.utc.localize(self.start).astimezone(timezone)
        local_stop = pytz.utc.localize(self.stop).astimezone(timezone)
        last_day = local_stop.date()
        if local_stop.time() == time.min and last_day > local_start.date():
            last_day -= ONE_DAY     # 剛好在午夜結束，不算佔到隔天
        return local_start.date(), last_day, local_start.strftime(MEETING_TIME_FORMAT)

    @api.model
    def qy_todo_week_meetings(self, week_start=False):
        """某一週裡「我要參加、沒有婉拒」的會議，依週看板的欄位（星期幾）分組。

        跨日與整天的會議，佔到的每一天各列一次；時間用使用者的時區顯示。
        回傳 {欄位值: [{'id', 'name', 'time', 'allday'}]}，每一天整天的排前面，其餘依開始時間。
        """
        partner = self.env.user.partner_id
        monday = week_start_of(to_date(week_start) or fields.Date.context_today(self))
        week_days = [monday + timedelta(days=offset) for offset in range(DAYS_PER_WEEK)]
        sunday = week_days[-1]
        timezone = self._qy_todo_timezone()

        def to_utc(day):
            return timezone.localize(datetime.combine(day, time.min)).astimezone(pytz.utc).replace(tzinfo=None)

        events = self.search([
            ('partner_ids', 'in', partner.ids),
            ('start', '<', to_utc(sunday + ONE_DAY) + SEARCH_MARGIN),
            ('stop', '>', to_utc(monday) - SEARCH_MARGIN),
        ], order='start, id')

        by_slot = {}
        for event in events:
            attendee = event.attendee_ids.filtered(lambda a: a.partner_id == partner)[:1]
            if attendee.state == ATTENDEE_DECLINED:
                continue
            first_day, last_day, start_time = event._qy_todo_local_days(timezone)
            for day in week_days:
                if not first_day <= day <= last_day:
                    continue
                if event.allday:
                    label = _('整天')
                elif day == first_day:
                    label = start_time
                else:
                    label = _('續')
                # 排序鍵：整天的最前面，跨日延續的其次，其餘依開始時間
                if event.allday:
                    order = ORDER_ALLDAY
                elif day == first_day:
                    order = start_time
                else:
                    order = ORDER_CONTINUED
                by_slot.setdefault(slot_of(day), []).append((order, {
                    'id': event.id,
                    'name': event.name,
                    'time': label,
                    'allday': event.allday,
                }))
        return {
            slot: [meeting for _order, meeting in sorted(entries, key=lambda entry: entry[0])]
            for slot, entries in by_slot.items()
        }
