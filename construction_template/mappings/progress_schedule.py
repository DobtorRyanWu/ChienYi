# -*- coding: utf-8 -*-
"""預定進度表 —— 佔位符對照表（專案層級）＋工作項目與長條的自動套印。

樣板的主體是「項次＋主要工作項目＋日數＋時間欄上的長條」。2026-08-05 起這一塊留白給人手填
（那時系統裡沒有工項的工期資料）；2026-12-02（甘特圖第五段，使用者：把甘特圖加進工程管理系統）改成自動帶：

* 主要工作項目＝契約工項的第一層大項，全部都列。預定起訖用「工項施工時程」那一份
  （construction_progress 的 project.get_task_schedule_data：自己填的，沒填就由子項彙總）。
  沒有預定日期的大項只寫項次與名稱，日數與長條留白。
* 日數與表頭的預定工期都用**工作天**（使用者 2026-12-02：「不是日曆天，是要以工作天計算」）：
  公司儀表板的 project._dash_count_workdays（工程的例假日＋政府辦公日曆）。算不出來（沒裝公司儀表板、
  缺某一年的政府辦公日曆）的格子留白，表頭維持樣板原本的「N 日曆天」，並由 WARNINGS 說原因。
* 時間欄：每一欄寫那一欄第一天的日期（月／日），上面寫年度（民國）。一欄代表幾天從 SCALE_STEPS 挑最小、
  又裝得下「契約開工～契約完工」的。時間軸從契約開工日起算（沒填就從最早的預定開始日）。
* 長條：把那一列的格子換成「同框線、有填色」的樣式，半格為單位（樣板一個時間欄是兩格合併）。
  顏色用明確的深灰（BAR_COLOR），不用原表的佈景主題黑色：瀏覽器的試算表預覽（dobtor_spreadsheet_editor 的
  xlsx_to_workbook）會略過主題色與純黑的填色，用原表的顏色預覽上看不到長條（使用者 2026-12-02 選定）。
* 另外兩個樣板原本就有的版面問題，套印時順手修（使用者 2026-12-02 同意，不改樣板檔）：
  表頭「預定工期」四個字被隔壁那格的數字擋住只剩一個字 → 數字往右挪到單位字的左邊那一格；
  九個項目位置的字型大小不一（原表手動調的）→ 項次、名稱、日數一律套第三個位置的格式。
* 整個工程沒有任何工項填預定日期：工作項目區照舊留白，WARNINGS 提示去哪裡填。

做法：build_context 把算好的資料放在 PLAN_KEY（樣板不會用到，是給 POSTPROCESS 的旁通資料，同 test_control 的 _merge）；
佔位符引擎填完表頭之後，POSTPROCESS 找標題格的位置（openpyxl 只讀、不寫死座標），再直接改工作表 XML 寫回
（utils/xlsx_fill、zip_patch）。**不用 openpyxl 存檔**：樣板裡有斜線圖形與印表機設定，存檔會丟掉（見 xlsx_fill.py 檔頭）。
樣板檔本身不改、不需要 migration：「日曆天」三個字是套印時才換成「工作天」。
"""

import html
import io
import logging
import os
import re
import tempfile
import zipfile
from datetime import date, timedelta

from odoo.exceptions import UserError

from ..utils import xlsx_fill, xlsx_placeholder, xlsx_wrap, zip_patch

_logger = logging.getLogger(__name__)

MODEL = 'project.project'
MODE = 'placeholder'

TEMPLATE_TYPE = 'progress_schedule'
PLAN_KEY = '_schedule'                  # context 裡給 POSTPROCESS 的旁通資料

# 樣板上用來定位的文字（比對前拿掉所有空白）
HEADER_NAME = '主要工作項目'
HEADER_DAYS = '日數'
HEADER_NO = '次'
DURATION_LABEL = '預定工期'
UNIT_CALENDAR = '日曆天'
UNIT_WORKDAY = '工作天'

TOP_LEVEL = 0                           # get_task_schedule_data 的 depth：第一層大項
DEFAULT_TIME_COLUMNS = 16               # 系統預設樣板的時間欄數（自訂樣板以實際找到的為準）
DEFAULT_UNITS_PER_COLUMN = 2            # 一個時間欄是幾格合併的（長條以一格為單位）
# 一個時間欄代表幾天：挑最小、又裝得下整個契約工期的
SCALE_STEPS = (10, 15, 20, 30, 45, 60, 90, 120, 180, 365)
SCALE_ROUND = 30                        # 工期長到上面都裝不下時，「工期÷欄數」進位到這個數的倍數
MIN_FILL_RATIO = 0.5                    # 預定期間蓋到一格的這個比例以上才塗；再短的項目也至少塗一格
ROC_YEAR_OFFSET = 1911                  # 民國年＝西元年 − 1911
CN_DIGITS = '零一二三四五六七八九'
TEN, HUNDRED, THOUSAND = 10, 100, 1000

WORKBOOK_ENTRY = 'xl/workbook.xml'
WORKBOOK_RELS_ENTRY = 'xl/_rels/workbook.xml.rels'
SHEET_TAG_RE = re.compile(r'<sheet\b([^>]*?)/?>')
REL_TAG_RE = re.compile(r'<Relationship\b([^>]*?)/?>')
ATTR_RE = re.compile(r'([\w:]+)="([^"]*)"')
PRINT_AREA_RE = re.compile(r'(<definedName\b[^>]*\bname="_xlnm\.Print_Area"[^>]*>)([^<]*)(</definedName>)')
LAST_ROW_RE = re.compile(r'\$(\d+)$')
COL_BREAKS_RE = re.compile(r'(<colBreaks\b[^>]*>)(.*?)(</colBreaks>)', re.DOTALL)
BREAK_MAX_RE = re.compile(r'(<brk\b[^>]*?\smax=")(\d+)(")')
MERGE_COUNT_RE = re.compile(r'<mergeCells count="\d+"')
FILLS_RE = re.compile(r'(<fills\b[^>]*>)(.*?)(</fills>)', re.DOTALL)
FILL_RE = re.compile(r'<fill\b[^>]*?/>|<fill\b[^>]*?>.*?</fill>', re.DOTALL)
FILL_ID_RE = re.compile(r'\sfillId="(\d+)"')
APPLY_FILL_RE = re.compile(r'\sapplyFill="[^"]*"')
SOLID_FILL_MARK = 'patternType="solid"'
NO_FILL_ID = 0                          # OOXML 規定第 0 個 fill 一定是「沒有填色」
# 長條的顏色：明確的深灰（ARGB）。印出來和黑色幾乎分不出來；不用純黑與主題色是為了讓瀏覽器預覽也畫得出來
BAR_COLOR = 'FF262626'
BAR_FILL = ('<fill><patternFill patternType="solid"><fgColor rgb="%s"/><bgColor indexed="64"/></patternFill></fill>'
            % BAR_COLOR)
BAR_FILL_MARK = 'rgb="%s"' % BAR_COLOR
REFERENCE_SLOT = 2                      # 項次、名稱、日數的格式一律照第三個項目位置（從 0 起算）

MSG_NO_DATES = ('這個工程還沒有工項填預定日期，預定進度表的工作項目與長條留白。'
                '到「工程管理 → 進度管理 → 工項施工時程」填好預定日期再匯出，就會自動帶入。')
MSG_NO_TABLE = '這份樣板找不到「主要工作項目」與「日數」標題格，工作項目與長條沒有自動帶入（只帶工程名稱與預定工期）。'
MSG_CLIPPED = '有 %d 個項目的預定日期超出表上的時間範圍（%s 起 %d 天），超出的部分沒有畫。'
MSG_WORKDAY = '工作天算不出來（%s）：算不出來的「日數」留白%s。'
MSG_WORKDAY_HEADER = '，表頭的預定工期維持日曆天'
NO_WORKDAY_RULE = '這個站沒有安裝公司儀表板，沒有工作天的算法'


# ── 資料 ──────────────────────────────────────────────────────────────

def _to_date(value):
    return date.fromisoformat(value) if value else None


def chinese_number(number):
    """1 → 一、12 → 十二、25 → 二十五、105 → 一百零五（項次用；一千以上直接寫數字）。"""
    if number < TEN:
        return CN_DIGITS[number]
    if number < TEN * 2:
        return '十' + (CN_DIGITS[number % TEN] if number % TEN else '')
    if number < HUNDRED:
        return CN_DIGITS[number // TEN] + '十' + (CN_DIGITS[number % TEN] if number % TEN else '')
    if number < THOUSAND:
        hundreds, rest = divmod(number, HUNDRED)
        text = CN_DIGITS[hundreds] + '百'
        if not rest:
            return text
        if rest < TEN:
            return text + '零' + CN_DIGITS[rest]
        return text + CN_DIGITS[rest // TEN] + '十' + (CN_DIGITS[rest % TEN] if rest % TEN else '')
    return str(number)


def pick_days_per_column(span_days, columns):
    """一個時間欄代表幾天：SCALE_STEPS 裡最小、又裝得下 span_days 的；都裝不下就「÷欄數」進位到 SCALE_ROUND 的倍數。"""
    for step in SCALE_STEPS:
        if step * columns >= span_days:
            return step
    per_column = -(-span_days // columns)
    return -(-per_column // SCALE_ROUND) * SCALE_ROUND


def year_label(first, last):
    """「114年度」或「114年度-115年度」（民國）。"""
    start_year, end_year = first.year - ROC_YEAR_OFFSET, last.year - ROC_YEAR_OFFSET
    return '%d年度' % start_year if start_year == end_year else '%d年度-%d年度' % (start_year, end_year)


def bar_cells(start, end, axis_start, days_per_column, columns, units):
    """一個項目的預定期間要塗哪幾格。回 (格子的序號清單, 有沒有超出時間範圍)。

    一格＝days_per_column ÷ units 天；第 k 格是從時間軸起點算的第 k×一格天數 天起。
    預定期間（含頭含尾）蓋到一格的 MIN_FILL_RATIO 以上才塗；都沒有但期間有落在時間軸裡，塗蓋到最多的那一格。
    """
    unit_days = days_per_column / units
    total = columns * units
    first = (start - axis_start).days
    after = (end - axis_start).days + 1
    picked, best, best_overlap = [], None, 0.0
    for index in range(total):
        overlap = min(after, (index + 1) * unit_days) - max(first, index * unit_days)
        if overlap >= unit_days * MIN_FILL_RATIO:
            picked.append(index)
        if overlap > best_overlap:
            best, best_overlap = index, overlap
    if not picked and best is not None:
        picked = [best]
    return picked, first < 0 or after > total * unit_days


def _workday_counter(project):
    """回一個函式 (起, 迄) → (工作天數或 None, 算不出來的原因)。"""
    count = getattr(project, '_dash_count_workdays', None)
    if count is None:
        return lambda first, last: (None, NO_WORKDAY_RULE)
    try:
        index = project._dash_calendar()
    except UserError as exc:            # 讀不到政府辦公日曆（AccessError 也是 UserError）
        reason = str(exc.args[0])
        return lambda first, last: (None, reason)

    def counter(first, last):
        try:
            return count(first, last, index), ''
        except UserError as exc:        # 期間裡有年度缺政府辦公日曆
            return None, str(exc.args[0])
    return counter


def collect(project):
    """這個工程要印在預定進度表上的原始資料（還沒有換成格子，和樣板有幾欄無關）。

    回傳 {'available', 'items': [{'name', 'start', 'end', 'days'}], 'has_dates', 'axis_start', 'axis_end',
          'duration', 'problems'}
      available＝有沒有「工項施工時程」可以讀（沒裝 construction_progress 就是 False，只帶表頭）；
      items＝第一層大項，照工項的順序；start／end 是預定起訖（date 或 None），days 是工作天數（算不出來是 None）；
      duration＝契約開工～完工的工作天數（算不出來、或契約日期沒填是 None）；problems＝工作天算不出來的原因（不重複）。
    """
    contract_start, contract_end = project.contract_start_date, project.contract_end_date
    getter = getattr(project, 'get_task_schedule_data', None)
    tasks = []
    if getter is not None:
        try:
            tasks = getter()['tasks']
        except UserError:               # 讀不到工項：當成沒有
            tasks = []
    items = [{'name': task['name'], 'start': _to_date(task['planned_start']), 'end': _to_date(task['planned_end']),
              'days': None} for task in tasks if task['depth'] == TOP_LEVEL]
    dated = [item for item in items if item['start'] and item['end']]
    axis_start = contract_start or (min(item['start'] for item in dated) if dated else None)
    axis_end = contract_end or (max(item['end'] for item in dated) if dated else None)
    counter = _workday_counter(project)
    problems = []

    def workdays(first, last):
        days, reason = counter(first, last)
        if reason and reason not in problems:
            problems.append(reason)
        return days

    duration = None
    if contract_start and contract_end and contract_start <= contract_end:
        duration = workdays(contract_start, contract_end)
    for item in dated:
        item['days'] = workdays(item['start'], item['end'])
    return {'available': getter is not None, 'items': items, 'has_dates': bool(dated),
            'axis_start': axis_start, 'axis_end': axis_end, 'duration': duration, 'problems': problems}


def layout(raw, columns=DEFAULT_TIME_COLUMNS, units=DEFAULT_UNITS_PER_COLUMN):
    """原始資料 → 表上要寫的東西（依樣板的時間欄數與一欄幾格）。

    回傳 {'days_per_column', 'headers': [每欄的起始日期「月/日」], 'year', 'items': [{'no', 'name', 'days', 'cells'}],
          'clipped': 超出時間範圍的項目數}
    整個工程沒有任何預定日期：items 是空的（工作項目區留白）。
    """
    empty = {'days_per_column': None, 'headers': [], 'year': '', 'items': [], 'clipped': 0}
    axis_start, axis_end = raw['axis_start'], raw['axis_end']
    if not raw['has_dates'] or not axis_start:
        return empty
    span_days = (axis_end - axis_start).days + 1 if axis_end and axis_end >= axis_start else 1
    step = pick_days_per_column(span_days, columns)
    headers = []
    for index in range(columns):
        day = axis_start + timedelta(days=index * step)
        headers.append('%d/%d' % (day.month, day.day))
    items, clipped = [], 0
    for position, item in enumerate(raw['items'], start=1):
        cells = []
        if item['start'] and item['end']:
            cells, outside = bar_cells(item['start'], item['end'], axis_start, step, columns, units)
            clipped += int(outside)
        items.append({'no': chinese_number(position), 'name': item['name'], 'days': item['days'], 'cells': cells})
    return {'days_per_column': step, 'headers': headers,
            'year': year_label(axis_start, axis_end if axis_end and axis_end >= axis_start else axis_start),
            'items': items, 'clipped': clipped}


def has_plan(project):
    """這個工程的預定進度表印得出工作項目嗎（有任何第一層大項有預定日期）。竣工打包用它判斷是不是空白表單。"""
    return collect(project)['has_dates']


def build_context(project):
    raw = collect(project)
    return {
        'project.name': project.name or '',
        # 算得出工作天就印工作天（單位字由 POSTPROCESS 換成「工作天」）；算不出來照舊印日曆天
        'plannedDuration': raw['duration'] if raw['duration'] is not None else (project.contract_duration or ''),
        PLAN_KEY: raw,
    }


def FILENAME(project):
    return '預定進度表_%s.xlsx' % (project.name or project.id)


# ── 找標題格（openpyxl 只讀）─────────────────────────────────────────────

def _plain(value):
    """儲存格文字拿掉所有空白（樣板的「預 定 進 度 表」這種字距空白不影響比對）。"""
    return re.sub(r'\s+', '', value) if isinstance(value, str) else ''


def _attrs(tag):
    return dict(ATTR_RE.findall(tag))


def _sheet_entries(data):
    """{工作表名稱: (zip 裡的檔名, 第幾張)}：workbook.xml 的 <sheet> 對到 workbook.xml.rels 的 Target。"""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        workbook = archive.read(WORKBOOK_ENTRY).decode('utf-8')
        rels = archive.read(WORKBOOK_RELS_ENTRY).decode('utf-8')
    targets = {}
    for tag in REL_TAG_RE.findall(rels):
        attrs = _attrs(tag)
        target = attrs.get('Target', '')
        targets[attrs.get('Id')] = target.lstrip('/') if target.startswith('/') else 'xl/' + target
    entries = {}
    for index, tag in enumerate(SHEET_TAG_RE.findall(workbook)):
        attrs = _attrs(tag)
        entries[html.unescape(attrs.get('name', ''))] = (targets.get(attrs.get('r:id')), index)
    return entries


def _find_table(sheet):
    """在一張工作表裡找工作項目表。找不到回 None。

    靠標題列上的「主要工作項目」「日數」兩格，加上合併儲存格推出其餘位置（不寫死座標）：
    時間欄＝標題列上、日數右邊的橫向合併格（每一個是一欄、裡面的每一格是長條的一個單位）；
    每個項目佔幾列＝標題列下一列、名稱欄那個直向合併格的高度；長條畫在其中最矮的那一列（都一樣高就取中間）。
    """
    from openpyxl.utils import get_column_letter

    name_cell = days_cell = no_cell = None
    for row in sheet.iter_rows():
        found = {_plain(cell.value): cell for cell in row if cell.value}
        if HEADER_NAME in found and HEADER_DAYS in found:
            name_cell, days_cell, no_cell = found[HEADER_NAME], found[HEADER_DAYS], found.get(HEADER_NO)
            break
    if name_cell is None:
        return None
    header_row = name_cell.row
    merges = list(sheet.merged_cells.ranges)
    time_columns = sorted((rng.min_col, rng.max_col) for rng in merges
                          if rng.min_row == rng.max_row == header_row and rng.min_col > days_cell.column)
    widths = {last - first + 1 for first, last in time_columns}
    if len(widths) != 1:
        return None                     # 沒有時間欄，或每欄的格數不一樣：不認得的版面
    first_row = header_row + 1
    by_top = {rng.min_row: rng for rng in merges
              if rng.min_col == name_cell.column and rng.max_row > rng.min_row}
    if first_row not in by_top:
        return None                     # 項目不是「直向合併的幾列」：不認得的版面
    height = by_top[first_row].max_row - first_row + 1
    slots = 0
    while True:
        rng = by_top.get(first_row + slots * height)
        if rng is None or rng.max_row - rng.min_row + 1 != height:
            break
        slots += 1
    heights = [sheet.row_dimensions[first_row + offset].height for offset in range(height)]
    shortest = min((value for value in heights if value is not None), default=None)
    bar_offset = heights.index(shortest) if shortest is not None and heights.count(shortest) == 1 else height // 2
    no_column = no_cell.column if no_cell is not None and no_cell.column < name_cell.column else name_cell.column - 1
    return {
        'header_row': header_row, 'first_row': first_row, 'height': height, 'slots': slots, 'bar_offset': bar_offset,
        'no_column': get_column_letter(no_column) if no_column >= 1 else None,
        'name_column': get_column_letter(name_cell.column),
        'days_column': get_column_letter(days_cell.column),
        'time_columns': [get_column_letter(first) for first, _last in time_columns],
        'units': widths.pop(),
        'unit_columns': [get_column_letter(column) for first, last in time_columns for column in range(first, last + 1)],
    }


def _find_duration(sheet):
    """表頭「預定工期 N 日曆天」那一列。找不到回 None。

    回傳 {'unit': 單位字那一格, 'number': 數字那一格或 None, 'target': 數字要搬去的格子或 None}。
    系統預設樣板把數字放在「預定工期」的隔壁格，四個字被擋住只剩一個；搬到單位字左邊那一格（原本是空的）就完整了。
    數字本來就在那一格、或那一格有東西：target 是 None（不搬）。
    """
    for row in sheet.iter_rows():
        texts = {_plain(cell.value): cell for cell in row if cell.value}
        if DURATION_LABEL not in texts or UNIT_CALENDAR not in texts:
            continue
        label, unit = texts[DURATION_LABEL], texts[UNIT_CALENDAR]
        between = [cell for cell in row if label.column < cell.column < unit.column]
        number = next((cell for cell in between if cell.value not in (None, '')), None)
        last = between[-1] if between else None
        movable = number is not None and last is not None and last.column > number.column and last.value in (None, '')
        return {'unit': unit.coordinate, 'number': number.coordinate if number is not None else None,
                'target': last.coordinate if movable else None}
    return None


def locate(data):
    """在一份 xlsx（bytes）裡找預定進度表的位置。

    回傳 {'sheet_entry', 'sheet_index', 'table': _find_table 的結果或 None, 'duration': _find_duration 的結果或 None}；
    檔案讀不了、或工作項目表與表頭的預定工期都找不到時回 None。
    """
    import openpyxl

    try:
        workbook = openpyxl.load_workbook(io.BytesIO(data))
        entries = _sheet_entries(data)
    except Exception:                   # noqa: BLE001  樣板壞掉不該讓匯出整個失敗：當成找不到
        _logger.exception('預定進度表：樣板讀不了，工作項目沒有自動帶入')
        return None
    fallback = None
    for sheet in workbook.worksheets:
        entry, index = entries.get(sheet.title, (None, None))
        if entry is None:
            continue
        table, duration = _find_table(sheet), _find_duration(sheet)
        found = {'sheet_entry': entry, 'sheet_index': index, 'table': table, 'duration': duration}
        if table:
            return found
        if duration and fallback is None:
            fallback = found
    return fallback


# ── 改工作表 XML ────────────────────────────────────────────────────────

def _row_xml(row, attrs, body):
    return '<row r="%d"%s/>' % (row, attrs) if body is None else '<row r="%d"%s>%s</row>' % (row, attrs, body)


def add_slots(sheet_xml, first, height, extra):
    """把最後一個項目那幾列（first～first+height−1）往下再複製 extra 份；後面的列、合併儲存格、表格範圍跟著下移。

    一趟由上而下重建（同 xlsx_placeholder.expand_and_fill 的做法：先插入再位移會把新列再移一次）。
    """
    last, delta = first + height - 1, extra * height
    out, position, template_rows = [], 0, []
    for match in xlsx_placeholder.ROW_RE.finditer(sheet_xml):
        out.append(sheet_xml[position:match.start()])
        row, attrs, body = int(match.group(1)), match.group(2), match.group(3)
        if row > last:
            moved = row + delta
            out.append(_row_xml(moved, attrs, body and xlsx_placeholder._renumber_cells(body, row, moved)))
        else:
            out.append(match.group(0))
            if row >= first:
                template_rows.append((row, attrs, body))
            if row == last:
                for copy in range(1, extra + 1):
                    for source, source_attrs, source_body in template_rows:
                        target = source + copy * height
                        out.append(_row_xml(target, source_attrs, source_body and xlsx_placeholder._renumber_cells(
                            source_body, source, target)))
        position = match.end()
    out.append(sheet_xml[position:])
    sheet_xml = ''.join(out)

    def merge(match):
        left, top, right, bottom = match.group(1), int(match.group(2)), match.group(3), int(match.group(4))
        if top >= first and bottom <= last:         # 最後一個項目裡的合併格：每一份複製各一個
            return ''.join('<mergeCell ref="%s%d:%s%d"/>' % (left, top + copy * height, right, bottom + copy * height)
                           for copy in range(extra + 1))
        if top > last:                              # 在下面的：整個下移
            return '<mergeCell ref="%s%d:%s%d"/>' % (left, top + delta, right, bottom + delta)
        if bottom > last:                           # 跨過去的：尾端拉長
            return '<mergeCell ref="%s%d:%s%d"/>' % (left, top, right, bottom + delta)
        return match.group(0)

    sheet_xml = xlsx_placeholder.MERGE_RE.sub(merge, sheet_xml)
    # count 必須等於實際數量，否則 Excel 判定檔案損毀
    sheet_xml = MERGE_COUNT_RE.sub(
        '<mergeCells count="%d"' % len(xlsx_placeholder.MERGE_RE.findall(sheet_xml)), sheet_xml)
    sheet_xml = xlsx_placeholder._shift_dimension(sheet_xml, delta)

    def breaks(match):
        # 直向分頁線的 min／max 是列的範圍（從 0 起算）：涵蓋到最後一個項目的，跟著拉長
        body = BREAK_MAX_RE.sub(
            lambda brk: '%s%d%s' % (brk.group(1), int(brk.group(2)) + (delta if int(brk.group(2)) >= last - 1 else 0),
                                    brk.group(3)), match.group(2))
        return match.group(1) + body + match.group(3)
    return COL_BREAKS_RE.sub(breaks, sheet_xml)


def extend_print_area(workbook_xml, sheet_index, last, delta):
    """列印範圍的最後一列如果蓋到工作項目表，跟著加的列往下延。"""
    marker = 'localSheetId="%d"' % sheet_index

    def area(match):
        if marker not in match.group(1):
            return match.group(0)
        text = LAST_ROW_RE.sub(
            lambda row: '$%d' % (int(row.group(1)) + (delta if int(row.group(1)) >= last else 0)), match.group(2))
        return match.group(1) + text + match.group(3)
    return PRINT_AREA_RE.sub(area, workbook_xml)


class StyleBook:
    """styles.xml 裡的儲存格樣式：找（沒有就補）「其他都一樣、只差填色」的那一個。

    長條＝把格子換成「同框線、填 BAR_COLOR」的樣式；清掉長條＝換成「同框線、沒有填色」的樣式。
    要用的填色或樣式不在樣式表裡就補在最後面（做法同 utils/xlsx_wrap.py 補自動換行的樣式）；
    既有的項目一個都不動、編號不變。沒有用到任何要補的東西時，styles.xml 一個字都不改。
    """

    def __init__(self, xml):
        self.xml = xml
        self.changed = False
        found = xlsx_wrap.CELL_XFS_RE.search(xml)
        self.xfs = xlsx_wrap.XF_RE.findall(found.group(2)) if found else []
        found = FILLS_RE.search(xml)
        self.fills = FILL_RE.findall(found.group(2)) if found else []
        self._cache = {}

    def _fill_id(self, xf):
        found = FILL_ID_RE.search(xf)
        return int(found.group(1)) if found else NO_FILL_ID

    def _is_solid(self, fill_id):
        return fill_id < len(self.fills) and SOLID_FILL_MARK in self.fills[fill_id]

    @staticmethod
    def _key(xf):
        """拿掉和填色有關的兩個屬性之後的樣子：一樣的就是「只差填色」。"""
        return APPLY_FILL_RE.sub('', FILL_ID_RE.sub(' fillId="*"', xf))

    def _bar_fill_id(self):
        """長條那個填色（BAR_COLOR 的實心填色）是第幾個；樣式表裡沒有就補。"""
        for index, fill in enumerate(self.fills):
            if SOLID_FILL_MARK in fill and BAR_FILL_MARK in fill:
                return index
        self.fills.append(BAR_FILL)
        self.changed = True
        return len(self.fills) - 1

    def variant(self, index, filled):
        """第 index 個樣式的「長條」（filled）或「沒填色」版本是第幾個；沒有就補在最後面。"""
        if (index, filled) in self._cache:
            return self._cache[index, filled]
        if index >= len(self.xfs):
            return index                    # 樣式表對不上：不動這一格
        key = self._key(self.xfs[index])
        bar_fill = self._bar_fill_id() if filled else None

        def fits(xf):
            fill_id = self._fill_id(xf)
            return fill_id == bar_fill if filled else not self._is_solid(fill_id)
        result = next((position for position, xf in enumerate(self.xfs) if self._key(xf) == key and fits(xf)), None)
        if result is None:
            fill_id = bar_fill if filled else NO_FILL_ID
            xf = APPLY_FILL_RE.sub('', self.xfs[index])
            xf = FILL_ID_RE.sub(' fillId="%d"' % fill_id, xf) if FILL_ID_RE.search(xf) else xf.replace(
                '<xf', '<xf fillId="%d"' % fill_id, 1)
            self.xfs.append(xf.replace('<xf', '<xf applyFill="1"', 1))
            self.changed = True
            result = len(self.xfs) - 1
        self._cache[index, filled] = result
        return result

    def render(self):
        """改過的 styles.xml（沒補過樣式就是原本那一份）。"""
        if not self.changed:
            return self.xml
        xml = xlsx_wrap.CELL_XFS_RE.sub(
            lambda found: xlsx_wrap.COUNT_RE.sub(' count="%d"' % len(self.xfs), found.group(1), count=1)
            + ''.join(self.xfs) + found.group(3), self.xml, count=1)
        return FILLS_RE.sub(
            lambda found: xlsx_wrap.COUNT_RE.sub(' count="%d"' % len(self.fills), found.group(1), count=1)
            + ''.join(self.fills) + found.group(3), xml, count=1)


def paint_bars(sheet_xml, styles, bar_rows, unit_columns):
    """把長條那幾列的格子換成有填色／沒填色的樣式。bar_rows＝{列號: 要塗的格子序號集合}（unit_columns 的序號）。

    一趟掃過所有列（不逐格在整份 XML 裡找：大項很多時一格找一次太慢）。沒列到的格子清成沒填色——
    系統預設樣板的第一個項目還留著原表的一小段長條。
    """
    unit_of = {column: index for index, column in enumerate(unit_columns)}

    def one_row(match):
        row, attrs, body = int(match.group(1)), match.group(2), match.group(3)
        wanted = bar_rows.get(row)
        if wanted is None or body is None:
            return match.group(0)

        def one_cell(cell):
            column, cell_attrs = cell.group(1), cell.group(3) or ''
            if column not in unit_of:
                return cell.group(0)
            current = xlsx_placeholder.STYLE_RE.search(cell_attrs)
            style = styles.variant(int(current.group(1)) if current else 0, unit_of[column] in wanted)
            new_attrs = (xlsx_placeholder.STYLE_RE.sub(' s="%d"' % style, cell_attrs, count=1) if current
                         else ' s="%d"%s' % (style, cell_attrs))
            inner = cell.group(4)
            if inner is None:
                return '<c r="%s%d"%s/>' % (column, row, new_attrs)
            return '<c r="%s%d"%s>%s</c>' % (column, row, new_attrs, inner)
        return _row_xml(row, attrs, xlsx_placeholder.CELL_RE.sub(one_cell, body))
    return xlsx_placeholder.ROW_RE.sub(one_row, sheet_xml)


def unify_slot_styles(sheet_xml, table, slots):
    """每個項目位置的項次、名稱、日數（項次欄到日數欄）一律套 REFERENCE_SLOT 那個位置的格式。

    系統預設樣板九個位置的字型大小不一（原表手動調的：前兩個大字、最後一個是另一種字型）。
    各位置的框線結構相同（上列有上框線、下列有下框線），所以直接換樣式不會動到表格的線。只換樣式、不動內容。
    """
    columns = set()
    first = xlsx_fill.col_to_index(table['no_column'] or table['name_column'])
    for index in range(first, xlsx_fill.col_to_index(table['days_column']) + 1):
        columns.add(_column_letter(index))
    height, start = table['height'], table['first_row']
    reference_top = start + min(REFERENCE_SLOT, table['slots'] - 1) * height
    reference = {}
    for match in xlsx_placeholder.ROW_RE.finditer(sheet_xml):
        row, body = int(match.group(1)), match.group(3)
        if reference_top <= row < reference_top + height and body:
            for cell in xlsx_placeholder.CELL_RE.finditer(body):
                style = xlsx_placeholder.STYLE_RE.search(cell.group(3) or '')
                if cell.group(1) in columns and style:
                    reference[row - reference_top, cell.group(1)] = style.group(1)

    def one_row(match):
        row, attrs, body = int(match.group(1)), match.group(2), match.group(3)
        if body is None or not start <= row < start + slots * height:
            return match.group(0)
        offset = (row - start) % height

        def one_cell(cell):
            wanted = reference.get((offset, cell.group(1)))
            cell_attrs = cell.group(3) or ''
            if wanted is None or not xlsx_placeholder.STYLE_RE.search(cell_attrs):
                return cell.group(0)
            new_attrs = xlsx_placeholder.STYLE_RE.sub(' s="%s"' % wanted, cell_attrs, count=1)
            inner = cell.group(4)
            if inner is None:
                return '<c r="%s%d"%s/>' % (cell.group(1), row, new_attrs)
            return '<c r="%s%d"%s>%s</c>' % (cell.group(1), row, new_attrs, inner)
        return _row_xml(row, attrs, xlsx_placeholder.CELL_RE.sub(one_cell, body))
    return xlsx_placeholder.ROW_RE.sub(one_row, sheet_xml)


def _column_letter(index):
    """1 → A、27 → AA（xlsx_fill.col_to_index 的反向）。"""
    letters = ''
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(ord('A') + rest) + letters
    return letters


def move_cell(sheet_xml, source, target):
    """把 source 格的內容連同它的格式搬到 target 格，source 改成 target 原本的格式、清空。

    兩格任何一個不在工作表 XML 裡、或 target 有內容，就不動。
    """
    def find(ref):
        return re.compile(xlsx_fill.CELL_RE_TMPL.format(ref=re.escape(ref)), re.DOTALL).search(sheet_xml)
    moving, landing = find(source), find(target)
    if not moving or not landing or (landing.group('body') or '').strip():
        return sheet_xml
    landing_style = xlsx_placeholder.STYLE_RE.search(landing.group('attrs') or '')
    emptied = '<c r="%s"%s/>' % (source, ' s="%s"' % landing_style.group(1) if landing_style else '')
    body = moving.group('body')
    moved = '<c r="%s"%s%s' % (target, moving.group('attrs') or '', '/>' if body is None else '>%s</c>' % body)
    # 由後面的那一格先換：前面那一格的位置才不會跑掉
    for match, new in sorted(((moving, emptied), (landing, moved)), key=lambda pair: -pair[0].start()):
        sheet_xml = sheet_xml[:match.start()] + new + sheet_xml[match.end():]
    return sheet_xml


def POSTPROCESS(filled, context):
    """佔位符引擎填完表頭之後：把工作項目、日數、時間欄標題寫上去，長條塗上去。

    找不到位置（自訂樣板的版面不認得）就原樣交回去——WARNINGS 會告訴使用者。
    """
    raw = context.get(PLAN_KEY)
    where = locate(filled) if raw else None
    if not where:
        return filled
    with zipfile.ZipFile(io.BytesIO(filled)) as archive:
        sheet_xml = archive.read(where['sheet_entry']).decode('utf-8')
        workbook_xml = archive.read(WORKBOOK_ENTRY).decode('utf-8')
        styles_xml = archive.read(xlsx_wrap.STYLES_ENTRY).decode('utf-8')
    original = (sheet_xml, workbook_xml, styles_xml)
    values = {}
    duration = where['duration']
    if duration:
        if raw['duration'] is not None:
            values[duration['unit']] = UNIT_WORKDAY
        if duration['target']:
            sheet_xml = move_cell(sheet_xml, duration['number'], duration['target'])
    table = where['table']
    if table:
        plan = layout(raw, len(table['time_columns']), table['units'])
        items = plan['items']
        extra = max(0, len(items) - table['slots'])
        if extra:
            last_slot = table['first_row'] + (table['slots'] - 1) * table['height']
            sheet_xml = add_slots(sheet_xml, last_slot, table['height'], extra)
            workbook_xml = extend_print_area(workbook_xml, where['sheet_index'], last_slot + table['height'] - 1,
                                             extra * table['height'])
        sheet_xml = unify_slot_styles(sheet_xml, table, table['slots'] + extra)
        bar_rows = {}
        for slot in range(table['slots'] + extra):
            top = table['first_row'] + slot * table['height']
            item = items[slot] if slot < len(items) else None
            bar_rows[top + table['bar_offset']] = set(item['cells']) if item else set()
            if not item:
                continue
            if table['no_column']:
                values['%s%d' % (table['no_column'], top)] = item['no']
            values['%s%d' % (table['name_column'], top)] = item['name']
            if item['days'] is not None:
                values['%s%d' % (table['days_column'], top)] = '%d\n%s' % (item['days'], UNIT_WORKDAY)
        for column, text in zip(table['time_columns'], plan['headers']):
            values['%s%d' % (column, table['header_row'])] = text
        if plan['year'] and table['header_row'] > 1:
            values['%s%d' % (table['days_column'], table['header_row'] - 1)] = plan['year']
        styles = StyleBook(styles_xml)
        sheet_xml = paint_bars(sheet_xml, styles, bar_rows, table['unit_columns'])
        styles_xml = styles.render()
    sheet_xml, missing = xlsx_fill.fill(sheet_xml, values)
    if missing:
        _logger.warning('預定進度表：有 %d 格填不進去（樣板裡沒有那一列）：%s', len(missing), '、'.join(missing[:10]))

    updates = {entry: new.encode('utf-8') for entry, new, old in zip(
        (where['sheet_entry'], WORKBOOK_ENTRY, xlsx_wrap.STYLES_ENTRY), (sheet_xml, workbook_xml, styles_xml), original)
        if new != old}
    if not updates:
        return filled
    with tempfile.TemporaryDirectory() as folder:
        source, target = os.path.join(folder, 'in.xlsx'), os.path.join(folder, 'out.xlsx')
        with open(source, 'wb') as handle:
            handle.write(filled)
        zip_patch.patch(source, target, updates)
        with open(target, 'rb') as handle:
            return handle.read()


# ── 提示 ──────────────────────────────────────────────────────────────

def _template_data(project):
    """這個工程匯出時會用的那一份樣板檔（bytes）；找不到回 None。"""
    model = getattr(project, '_export_template_model', None)
    Template = model() if callable(model) else project.env['document.template']
    template = Template.get_template_for_report(TEMPLATE_TYPE, project_id=project.id or None)[:1]
    return template.attachment_id.raw if template and template.attachment_id else None


def WARNINGS(project):
    """匯出時要讓使用者知道的事：沒有預定日期、樣板不認得、工作天算不出來、長條超出時間範圍。"""
    raw = collect(project)
    if not raw['available']:
        return []                       # 沒有工項施工時程可讀：和以前一樣只帶表頭，不提示
    messages = []
    data = _template_data(project)
    where = locate(data) if data else None
    table = where['table'] if where else None
    if not table:
        messages.append(MSG_NO_TABLE)
    if not raw['has_dates']:
        messages.append(MSG_NO_DATES)
    elif table:
        plan = layout(raw, len(table['time_columns']), table['units'])
        if plan['clipped']:
            messages.append(MSG_CLIPPED % (
                plan['clipped'], raw['axis_start'].strftime('%Y/%m/%d'),
                plan['days_per_column'] * len(table['time_columns'])))
    if raw['problems']:
        header = MSG_WORKDAY_HEADER if raw['duration'] is None else ''
        messages.append(MSG_WORKDAY % ('、'.join(raw['problems']), header))
    return messages
