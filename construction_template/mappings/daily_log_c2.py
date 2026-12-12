# -*- coding: utf-8 -*-
"""公共工程施工日誌 第二聯 完成工程詳細表（營造版）—— 佔位符對照表。

規格取自 EAGLE 原系統 `models/dailyRecord.js / generateDailyPayItemFile()`
（2026-08-06 由 TKU source map 還原）：

    const totalPageNo = Math.floor(data.payItems.length / 30) + 1
    for (currentPageNo = 1..totalPageNo) {
      copySheet(`第${n}頁`, `第${n+1}頁`)
      payItems = 本頁 30 筆（最後一頁取剩下的）
      while (payItems.length < 30) payItems.push({ description: ' ' })
      substitute(currentPageNo, {
        totalPercent: 最後一頁 ? exportProgress/100 : undefined,
        donePercent:  最後一頁 ? progress/100      : undefined,
        totalPageNo: `第${totalPageNo}頁`, currentPageNo: `第${n}頁`, payItems })
    }

三個先前做錯的地方（已修正）：
  ① 沒有分頁 → 現在每頁 30 列、不足補空白列
  ② 頁碼給整數 → 原系統是**字串**「第N頁」
  ③ 百分比直接給格式化數字且每頁都給 → 原系統是**除以 100**
     （儲存格本身是百分比格式）且**只在最後一頁**給值
"""

from ..utils import progress
from ..utils.formatters import roc_date, roc_date_cn

from .daily_log_c1 import _contractor, _qty

MODEL = 'daily.log.sheet'
MODE = 'placeholder'

ROWS_PER_PAGE = 30

PAGINATE = {
    'source': 'payItems',
    'page_size': ROWS_PER_PAGE,
    # 不足補空白列：原系統補 {description: ' '}，一個空白字元讓儲存格保有框線
    'pad': {'description': ' '},
    # 這兩個只在最後一頁給值（其餘頁留白）
    'last_page_only': ('donePercent', 'totalPercent'),
}


def _percent(value):
    """儲存格是百分比格式，所以要給 0~1 的小數而不是 0~100"""
    return (value or 0) / 100.0


def _amount_text(value):
    """大項的金額：千分位兩位小數，0 印「-」（淞源第二聯 Excel 的會計格式長這樣）。

    給文字而不是數字：同一欄的細項是數量，樣板那一欄的數字格式是給數量用的（八里是三位小數）。
    """
    value = round(value or 0)
    return '{:,.2f}'.format(value) if value else '-'


def _contract_qty_on(task, day):
    """日誌當天有效的契約數量——與 daily.log.line._compute_contract_qty 同一條規則。

    這一天沒有填這個工項時沒有 line 可以讀，只好照同一條規則自己算。
    """
    versions = task.version_ids
    changes = versions.filtered(
        lambda v: v.version > 1 and v.change_date and day and v.change_date <= day)
    if changes:
        return max(changes, key=lambda v: v.version).planned_qty
    v1 = versions.filtered(lambda v: v.version == 1)
    original = task.original_planned_qty if 'original_planned_qty' in task._fields else 0.0
    return v1[0].planned_qty if v1 else (original or task.planned_qty)


def contract_items(record):
    """全部契約工項（照工項階層順序），給「每天一頁、列出全部工項」的第二聯用。

    淞源的第二聯（Excel 月報）就是這個樣子：大項列（壹、一…）印本日／累計「完成金額」，
    細項列印本日／累計「完成數量」，沒填的細項本日留白、累計印 0。
    系統預設的第二聯只列當天有填的工項（payItems），不引用這個集合，印出來不變。

    - 本日＝這張日誌的本日完成數量；累計＝到這一天（含）所有日誌的本日數量加總
      （與 daily.log.line.cumulative_qty 同一個算法，沒填的工項也算得出來）。
    - 大項金額＝底下各細項（數量 × 單價）加總，四捨五入到元（他們的 Excel 用 ROUND(…, 0)）。
    - 最上層沒有子項的那一列（標單的「參 總價(總計)」）不列：他們的表上是藏起來的合計列。
    """
    project = record.project_id
    day = record.log_date
    Task = record.env['project.task']
    tasks = Task.search([('project_id', '=', project.id), ('active', '=', True)])
    if not tasks:
        return []
    children = {}
    for task in tasks:
        if task.parent_id in tasks:
            children.setdefault(task.parent_id.id, []).append(task)
    leaves = tasks.filtered(lambda t: t.id not in children)

    today = {}
    for line in record.line_ids.filtered(lambda ln: ln.work_item_id):
        today[line.work_item_id.id] = today.get(line.work_item_id.id, 0.0) + (line.daily_qty or 0.0)
    total = {}
    if day and leaves:
        Line = record.env['daily.log.line']
        groups = Line._read_group([('work_item_id', 'in', leaves.ids), ('date', '<=', day)],
                                  ['work_item_id'], ['daily_qty:sum'])
        total = {task.id: qty or 0.0 for task, qty in groups}

    amounts = {}

    def _sum_amount(task):
        """回傳 (本日金額, 累計金額)，順便記下來"""
        if task.id in amounts:
            return amounts[task.id]
        if task.id in children:
            pairs = [_sum_amount(child) for child in children[task.id]]
            value = (sum(p[0] for p in pairs), sum(p[1] for p in pairs))
        else:
            price = task.unit_price or 0.0
            value = (today.get(task.id, 0.0) * price, total.get(task.id, 0.0) * price)
        amounts[task.id] = value
        return value

    rows = []
    for task in tasks:
        is_group = task.id in children
        if not is_group and not task.parent_id:
            continue
        no = task.display_item_no if 'display_item_no' in task._fields else task.item_no
        if is_group:
            day_amount, total_amount = _sum_amount(task)
            rows.append({'no': no or '', 'name': task.name or '', 'unit': '', 'contractQty': '',
                         'day': _amount_text(day_amount), 'total': _amount_text(total_amount)})
        else:
            rows.append({'no': no or '', 'name': task.name or '', 'unit': task.unit or '',
                         'contractQty': _contract_qty_on(task, day) or '',
                         'day': today.get(task.id) or '', 'total': total.get(task.id, 0.0)})
    return rows


def build_context(record):
    project = record.project_id
    return {
        'project.name': project.name or '',
        'project.contractor': _contractor(project),
        'fillInAt': roc_date(record.log_date),
        # 「115年11月1日」：淞源第二聯的填報日期是這個寫法（系統預設樣板不引用）
        'fillInAtCn': roc_date_cn(record.log_date),
        'contractItems': contract_items(record),
        # currentPageNo / totalPageNo 由引擎依實際頁數填入「第N頁」
        'donePercent': _percent(record.daily_actual_progress),
        # 累計：與第一聯同一條規則（utils/progress.py）；2026-10-28 以前讀 actual_progress，換版後新日誌印 0%（r1 審查 S3／F1）
        'totalPercent': _percent(progress.rounded(progress.actual_cumulative_on(record.project_id, record.log_date, sheet=record))),
        'payItems': [{
            'fullItemNo': line.item_no or '',
            'description': line.item_name or line.custom_name or '',
            'unit': line.unit or '',
            'quantity': _qty(line.contract_qty),
            'doneQuantity': _qty(line.daily_qty),
            'totalQuantity': _qty(line.cumulative_qty),
            'note': line.issue_description or '',
        } for line in record.line_ids],
    }


def FILENAME(record):
    return '施工日誌第二聯_%s_%s.xlsx' % (record.project_id.name or '', record.log_date or '')
