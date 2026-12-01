# -*- coding: utf-8 -*-
"""前台時程圖的版面換算（甘特圖第四段，使用者 2026-12-01：把甘特圖加進工程管理系統）。

後台的時程圖是 OWL 元件，在瀏覽器裡把日期換成像素（construction_progress 的 timeline_utils.js）。
前台是伺服器產生的頁面，所以同一套規則在這裡用 Python 寫：把每條橫條的起訖換成佔整條時間軸的
百分比（left、width），模板直接寫進 style，不需要在手機上再算一次。

* 純函式、不碰資料庫：吃「分組 → 列 → 橫條／標記」（列的形狀同 project.project._cy_timeline_data 的 row），
  回傳模板要的東西。手機的單一工程時程頁與公司儀表板的多工程時程頁共用。
* 時間範圍：涵蓋所有橫條、標記與今天，前後各留 RANGE_PADDING_DAYS 天，再對齊到月初～月底。
  日期打錯年份（例 2206 年）時，最多只畫今天前後各 MAX_SPAN_YEARS 年，超出的那一段不畫
  （那一列的日期仍然用文字寫在名稱下面）。
* 刻度（週／月／季）只決定整條時間軸有多寬（一天幾個像素）與表頭的格子；橫條位置一律是百分比。
* 起訖都含當天：09-01～09-01 的橫條寬度是一天，不是零。只有一天的橫條在「季」刻度下不到兩個像素，
  最小寬度由樣式檔的 min-width 保證（portal_timeline.css）。
"""
import json
from datetime import date, timedelta

ZOOM_WEEK = 'week'
ZOOM_MONTH = 'month'
ZOOM_QUARTER = 'quarter'
DEFAULT_ZOOM = ZOOM_MONTH
# 刻度 →（按鈕上的字, 一天畫幾個像素）；數字與後台的 timeline_utils.js 相同
ZOOMS = {
    ZOOM_WEEK: ('週', 14.0),
    ZOOM_MONTH: ('月', 5.0),
    ZOOM_QUARTER: ('季', 1.8),
}
ZOOM_ORDER = (ZOOM_WEEK, ZOOM_MONTH, ZOOM_QUARTER)

RANGE_PADDING_DAYS = 14         # 時間範圍前後各多留幾天，橫條才不會貼到邊
MAX_SPAN_YEARS = 20             # 時間軸最多畫今天前後各幾年
MIN_CELL_LABEL_PX = 36          # 表頭格子比這個寬度窄就不寫字（不要讓字被裁掉一半）
DAYS_PER_WEEK = 7
MONTHS_PER_YEAR = 12
MONTHS_PER_QUARTER = 3
FULL = 100.0                    # 百分比的 100
PERCENT_DIGITS = 4              # 百分比留到小數第幾位（20 年的時間軸，一天約 0.0137%）
HALF_DAY = 0.5                  # 標記點與今日線畫在那一天的正中間
ONE_DAY = timedelta(days=1)


def normalize_zoom(value, default=DEFAULT_ZOOM):
    """網址參數 → 合法的刻度；不認得的一律用預設。"""
    return value if value in ZOOMS else default


def _month_start(day):
    return day.replace(day=1)


def _next_month_start(day):
    if day.month == MONTHS_PER_YEAR:
        return date(day.year + 1, 1, 1)
    return date(day.year, day.month + 1, 1)


def _week_start(day):
    """那一週的星期一。"""
    return day - timedelta(days=day.weekday())


def _to_date(value):
    """'2026-12-01' 或 date → date；沒有或格式不對回 None。"""
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


def _percent(days, total_days):
    return round(days * FULL / total_days, PERCENT_DIGITS)


def _style(left, width=None):
    text = 'left:%s%%' % left
    return text if width is None else '%s;width:%s%%' % (text, width)


def tip_text(tip):
    """提示內容寫成一句話（給 title 與螢幕報讀）：「契約工期，契約開工 2026/09/01，契約完工 2026/12/31」。"""
    if not tip:
        return ''
    parts = [tip.get('title') or ''] + ['%s %s' % (name, value) for name, value in tip.get('lines') or []]
    return '，'.join(part for part in parts if part)


def compute_range(rows, today):
    """整張圖的時間範圍 (第一天, 最後一天)：兩端都含、對齊月初與月底。"""
    floor = date(today.year - MAX_SPAN_YEARS, 1, 1)
    ceiling = date(today.year + MAX_SPAN_YEARS, MONTHS_PER_YEAR, 31)
    days = [today]
    for item in rows:
        for mark in item.get('bars') or []:
            days += [_to_date(mark.get('start')), _to_date(mark.get('end'))]
        for mark in item.get('markers') or []:
            days.append(_to_date(mark.get('date')))
    # 先夾在上下限以內再留白：9999 年那種日期直接加天數會溢位
    known = [min(max(day, floor), ceiling) for day in days if day]
    first = max(min(known) - timedelta(days=RANGE_PADDING_DAYS), floor)
    last = min(max(known) + timedelta(days=RANGE_PADDING_DAYS), ceiling)
    return _month_start(first), _next_month_start(last) - ONE_DAY


def _cell(label, first, after, start, after_end, total_days, px_per_day):
    """表頭的一格：first～after（不含 after），超出時間範圍的部分裁掉。"""
    left_day = max(first, start)
    days = (min(after, after_end) - left_day).days
    return {'label': label if days * px_per_day >= MIN_CELL_LABEL_PX else '',
            'left': _percent((left_day - start).days, total_days),
            'style': _style(_percent((left_day - start).days, total_days), _percent(days, total_days))}


def build_header(start, end, zoom):
    """表頭兩層的格子。週：上層「2026年11月」、下層每週一的日期；月：上層年、下層月；季：上層年、下層 Q1～Q4。"""
    px_per_day = ZOOMS[zoom][1]
    after_end = end + ONE_DAY
    total_days = (after_end - start).days

    def cell(label, first, after):
        return _cell(label, first, after, start, after_end, total_days, px_per_day)

    def months():
        day = start
        while day < after_end:
            yield day, _next_month_start(day)
            day = _next_month_start(day)

    top, bottom = [], []
    if zoom == ZOOM_WEEK:
        top = [cell('%d年%d月' % (first.year, first.month), first, after) for first, after in months()]
        day = _week_start(start)
        while day < after_end:
            shown = max(day, start)
            bottom.append(cell('%d/%d' % (shown.month, shown.day), day, day + timedelta(days=DAYS_PER_WEEK)))
            day += timedelta(days=DAYS_PER_WEEK)
        return {'top': top, 'bottom': bottom}
    for year in range(start.year, end.year + 1):
        top.append(cell(str(year), date(year, 1, 1), date(year + 1, 1, 1)))
    if zoom == ZOOM_MONTH:
        bottom = [cell('%d月' % first.month, first, after) for first, after in months()]
        return {'top': top, 'bottom': bottom}
    for year in range(start.year, end.year + 1):
        for quarter in range(MONTHS_PER_YEAR // MONTHS_PER_QUARTER):
            first = date(year, quarter * MONTHS_PER_QUARTER + 1, 1)
            after = _next_month_start(date(year, (quarter + 1) * MONTHS_PER_QUARTER, 1))
            if after > start and first < after_end:
                bottom.append(cell('Q%d' % (quarter + 1), first, after))
    return {'top': top, 'bottom': bottom}


def _place_bar(mark, start, end, total_days, tracks):
    first, last = _to_date(mark.get('start')), _to_date(mark.get('end'))
    if not first or not last or last < first or last < start or first > end:
        return None     # 日期不完整，或整條在時間範圍外
    first, last = max(first, start), min(last, end)
    left = _percent((first - start).days, total_days)
    width = _percent((last - first).days + 1, total_days)
    tip = mark.get('tip') or None
    return {'key': mark.get('key'), 'kind': mark.get('kind'), 'thin': bool(mark.get('thin')),
            'track': min(max(int(mark.get('track') or 0), 0), tracks - 1),
            'left': left, 'width': width, 'style': _style(left, width),
            'title': tip_text(tip), 'tip': json.dumps(tip, ensure_ascii=False) if tip else False}


def _place_marker(mark, start, end, total_days, tracks):
    day = _to_date(mark.get('date'))
    if not day or day < start or day > end:
        return None
    left = _percent((day - start).days + HALF_DAY, total_days)
    tip = mark.get('tip') or None
    return {'key': mark.get('key'), 'kind': mark.get('kind'),
            'track': min(max(int(mark.get('track') or 0), 0), tracks - 1),
            'left': left, 'style': _style(left),
            'title': tip_text(tip), 'tip': json.dumps(tip, ensure_ascii=False) if tip else False}


def _place_row(item, start, end, total_days):
    tracks = max(int(item.get('tracks') or 1), 1)
    bars = [_place_bar(mark, start, end, total_days, tracks) for mark in item.get('bars') or []]
    markers = [_place_marker(mark, start, end, total_days, tracks) for mark in item.get('markers') or []]
    return {'id': item.get('id'), 'label': item.get('label') or '', 'sublabel': item.get('sublabel') or '',
            'badge': item.get('badge') or None, 'url': item.get('url') or False, 'tracks': tracks,
            'bars': [mark for mark in bars if mark], 'markers': [mark for mark in markers if mark]}


def _focus_day(rows, today):
    """一開始把哪一天捲進畫面：平常是今天；所有橫條都在今天以前（早就完工的工程）就用最後一條的結束日。"""
    ends = []
    for item in rows:
        ends += [_to_date(mark.get('end')) for mark in item.get('bars') or []]
        ends += [_to_date(mark.get('date')) for mark in item.get('markers') or []]
    ends = [day for day in ends if day]
    return max(ends) if ends and max(ends) < today else today


def layout_chart(groups, today, zoom=DEFAULT_ZOOM):
    """分組的列 → 模板要畫的東西。

    groups：[{'key', 'label', 'rows': [列], …}]；列以外的鍵（狀態、筆數、說明文字）原樣帶回去。
    回傳：
      zoom、zooms（三個刻度：key、label）、width_px（整條時間軸的寬度）、range_start／range_end（ISO）、
      header（top、bottom 兩層格子：label、style）、gridlines（下層每一格左緣一條線：style、major）、
      today（今日線：left、style、label）、focus（一開始要捲進畫面的位置，百分比）、
      groups（列換成：id、label、sublabel、badge、url、tracks、bars、markers）、row_count。
      bar：key、kind、thin、track、left、width、style、title（一句話的說明）、tip（JSON 字串，點了以後顯示）。
      marker：key、kind、track、left（那一天的正中間）、style、title、tip。
    """
    zoom = normalize_zoom(zoom)
    px_per_day = ZOOMS[zoom][1]
    all_rows = [item for group in groups for item in group.get('rows') or []]
    start, end = compute_range(all_rows, today)
    total_days = (end - start).days + 1
    header = build_header(start, end, zoom)
    major = {cell['left'] for cell in header['top']}
    focus_day = min(max(_focus_day(all_rows, today), start), end)
    today_left = _percent((today - start).days + HALF_DAY, total_days)
    placed = [dict(group, rows=[_place_row(item, start, end, total_days) for item in group.get('rows') or []])
              for group in groups]
    return {
        'zoom': zoom,
        'zooms': [{'key': key, 'label': ZOOMS[key][0]} for key in ZOOM_ORDER],
        'width_px': int(round(total_days * px_per_day)),
        'range_start': start.isoformat(),
        'range_end': end.isoformat(),
        'header': header,
        'gridlines': [{'style': _style(cell['left']), 'major': cell['left'] in major} for cell in header['bottom']],
        'today': {'left': today_left, 'style': _style(today_left), 'label': today.strftime('%Y/%m/%d')},
        'focus': _percent((focus_day - start).days + 1, total_days),
        'groups': placed,
        'row_count': len(all_rows),
    }
