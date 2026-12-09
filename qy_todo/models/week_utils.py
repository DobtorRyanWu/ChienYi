# -*- coding: utf-8 -*-
"""週看板共用的日期換算：一週從週一開始，欄位值的字首數字讓欄的順序固定。"""
from datetime import date, timedelta

from odoo import fields

DAYS_PER_WEEK = 7
LAST_DAY_OFFSET = DAYS_PER_WEEK - 1

SLOT_WAITING = '0_waiting'
# 順序對應 date.weekday()：0＝週一 … 6＝週日
WEEKDAY_SLOTS = ['1_mon', '2_tue', '3_wed', '4_thu', '5_fri', '6_sat', '7_sun']
PLAN_SLOTS = [
    (SLOT_WAITING, '等待排程'),
    ('1_mon', '週一'),
    ('2_tue', '週二'),
    ('3_wed', '週三'),
    ('4_thu', '週四'),
    ('5_fri', '週五'),
    ('6_sat', '週六'),
    ('7_sun', '週日'),
]

# 前端選到哪一週，會把那一週的週一放在 context 這個鍵
WEEK_START_CONTEXT_KEY = 'qy_week_start'
# 天看板（只看一天）會再把那一天放在 context 這個鍵：欄只留「等待排程」和那一天
DAY_CONTEXT_KEY = 'qy_day'


def week_start_of(day):
    """day 所在那一週的週一"""
    return day - timedelta(days=day.weekday())


def week_end_of(day):
    """day 所在那一週的週日"""
    return week_start_of(day) + timedelta(days=LAST_DAY_OFFSET)


def to_date(value):
    """接受 date 或 'YYYY-MM-DD'；格式不對回 None（讓呼叫端決定怎麼退回預設）"""
    if isinstance(value, date):
        return value
    if not value or not isinstance(value, str):
        return None
    try:
        return fields.Date.to_date(value)
    except ValueError:
        return None


def slot_of(day):
    """日期落在看板的哪一欄；沒有日期就是「等待排程」"""
    return WEEKDAY_SLOTS[day.weekday()] if day else SLOT_WAITING


def date_of_slot(slot, week_start):
    """某一週的某一欄是哪一天；「等待排程」回 False"""
    if slot not in WEEKDAY_SLOTS:
        return False
    return week_start + timedelta(days=WEEKDAY_SLOTS.index(slot))


# ----------------------------------------------------------------------
# 月看板：一個月的每一週一欄。一週一樣從週一開始；月初、月底不滿一週的也各算一週，所以一個月有 4～6 週
# ----------------------------------------------------------------------
MONTH_WEEK_SLOTS = ['1_w1', '2_w2', '3_w3', '4_w4', '5_w5', '6_w6']
MONTH_SLOTS = [
    (SLOT_WAITING, '等待排程'),
    ('1_w1', '第 1 週'),
    ('2_w2', '第 2 週'),
    ('3_w3', '第 3 週'),
    ('4_w4', '第 4 週'),
    ('5_w5', '第 5 週'),
    ('6_w6', '第 6 週'),
]

# 前端選到哪個月，會把那個月的 1 號放在 context 這個鍵
MONTH_START_CONTEXT_KEY = 'qy_month_start'
FIRST_DAY_OF_MONTH = 1
# 任何一個月的 28 號再加 4 天，一定落在下個月
DAYS_TO_REACH_NEXT_MONTH = 4
LAST_SAFE_DAY_OF_MONTH = 28


def month_start_of(day):
    """day 所在那個月的 1 號"""
    return day.replace(day=FIRST_DAY_OF_MONTH)


def month_end_of(day):
    """day 所在那個月的最後一天"""
    next_month = day.replace(day=LAST_SAFE_DAY_OF_MONTH) + timedelta(days=DAYS_TO_REACH_NEXT_MONTH)
    return month_start_of(next_month) - timedelta(days=1)


def month_week_index(day):
    """day 是它那個月的第幾週（1 起算）"""
    days_before_first_monday_row = month_start_of(day).weekday()
    return (day.day + days_before_first_monday_row - 1) // DAYS_PER_WEEK + 1


def month_slot_of(day):
    """日期落在月看板的哪一欄；沒有日期就是「等待排程」"""
    return MONTH_WEEK_SLOTS[month_week_index(day) - 1] if day else SLOT_WAITING


def month_weeks(day):
    """day 所在那個月的每一週，在月內的起訖日：[(欄位值, 第一天, 最後一天)]"""
    last = month_end_of(day)
    weeks = []
    cursor = month_start_of(day)
    while cursor <= last:
        week_last = min(week_end_of(cursor), last)
        weeks.append((month_slot_of(cursor), cursor, week_last))
        cursor = week_last + timedelta(days=1)
    return weeks


def date_of_month_slot(slot, month_day, weekday=None):
    """某個月的某一週是哪一天；「等待排程」回 False。

    weekday（0＝週一）是卡片原本排在星期幾：盡量維持同一個星期幾，那天落在月外（月初、月底不滿一週）
    就靠回那一週在月內的頭或尾。沒有原本的日期就取那一週在月內的第一天。
    那個月沒有這一週（例如只有 5 週卻要第 6 週）就取最後一週。
    """
    if slot not in MONTH_WEEK_SLOTS:
        return False
    weeks = month_weeks(month_day)
    _slot, first_day, last_day = weeks[min(MONTH_WEEK_SLOTS.index(slot), len(weeks) - 1)]
    if weekday is None:
        return first_day
    same_weekday = week_start_of(first_day) + timedelta(days=weekday)
    return min(max(same_weekday, first_day), last_day)
