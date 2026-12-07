# -*- coding: utf-8 -*-
"""公共工程施工日誌 第一聯（營造版）—— 佔位符對照表。

樣板本身內建 `${token}` 佔位符，來自舊 EAGLE 系統。token 名稱與 EAGLE
`dailyRecord` collection 的欄位一對一（2026-08-05 以 migrate_synology 的
BSON dump 實測比對，16 個 token 有 14 個直接命中欄位名）。

    token                   EAGLE 欄位            Odoo daily.log.sheet
    ─────────────────────────────────────────────────────────────────
    value1 核定工期          value1               total_approved_duration
    value2 累計工期          value2               cumulative_duration
    value3 剩餘工期          value3               remaining_duration
    value4 工期展延天數      value4               extension_duration
    expectProgress          expectProgress       daily_planned_progress
    exportProgress          exportProgress       actual_progress
    fillInAt                fillInAt             log_date
    fillInAtDay             （衍生）              log_date 的星期
    serialNo                serialNo             name
    constructionSample      constructionSample   sampling_test_record ＋ 當天已完成的自主檢查
                                                 （_sampling_record，2026-11-12）
    subConstructorHandle    subConstructorHandle subcontractor_notification
    important               important            important_matters
    other                   other                safety_other_matters
    manUsage / machineUsage manMachineUsage 拆分  man_machine_detail_ids
                                                 （record_type personnel/equipment）
"""

from odoo.addons.construction_quality.models.self_inspection_daily_summary import BLOCK_HEADING

from ..utils import progress
from ..utils.formatters import contractor_name, roc_date, selection_label

MODEL = 'daily.log.sheet'
MODE = 'placeholder'

WEEKDAYS = ['一', '二', '三', '四', '五', '六', '日']

SAMPLE_TOKEN = 'constructionSample'
# 第一聯的多行文字欄（對應 Text 欄位）：六、取樣試驗／分包通知／其他／八、重要事項紀錄
MULTILINE_TOKENS = (SAMPLE_TOKEN, 'subConstructorHandle', 'other', 'important')
# 匯出時「本日自主檢查」最多列幾筆：第一聯是整張縮成一頁（fitToPage），列越多整張字越小。
# 超過的只印總筆數（詳自主檢查表）；畫面上的清單不受這個上限。
MAX_INSPECTION_LINES = 5


def _sampling_record(record):
    """六、施工取樣試驗紀錄 ＝ 手填內容 ＋ 當天已完成的自主檢查（淞源 C1，2026-11-12）。

    自主檢查那段是套印當下現查的，不存進日誌：已鎖定的日誌也帶得出來，手填的字不會被改。
    當天沒有已完成的檢查 → 回傳值與以前完全相同。清單怎麼組見 construction_quality 的
    self.inspection.daily.summary（手機日誌頁、後台表單讀同一份）。
    """
    manual = record.sampling_test_record or ''
    block = record.env['self.inspection.daily.summary']._block_text(
        record.project_id, record.log_date, limit=MAX_INSPECTION_LINES)
    if not block:
        return manual
    return '%s\n%s' % (manual.rstrip(), block) if manual.strip() else block


def WRAP_TOKENS(context):
    """這一次套印要「自動換行＋撐高列」的 token（utils/xlsx_wrap.py）。

    取樣試驗欄、其他、分包通知、重要事項紀錄都是合併儲存格、樣板沒開自動換行（或列高固定）——
    多行字會印成一行、超出的被切掉。只有值真的有換行時才動那一格；單行或空白時不動，
    產出檔與加這個功能之前相同（營造版第一聯版面照 EAGLE，使用者 2026-11-05 裁示不要再調；
    整張仍是 fitToPage 一頁）。
    """
    return tuple(token for token in MULTILINE_TOKENS if '\n' in (context.get(token) or '').strip())


def _qty(value, unit=None):
    """數量：0 與空值都印空白，避免整張表都是 0"""
    if not value:
        return ''
    text = ('%g' % value) if isinstance(value, float) else str(value)
    return '%s %s' % (text, unit) if unit else text


def _contractor(project):
    """承攬廠商名稱（daily_log_c2 / progress_report 也 import 這支）。

    取值序見 utils.formatters.contractor_name：先純文字的 contractor_company_name，
    沒有才退回承包廠商公司的聯絡人。
    """
    return contractor_name(project)


def _work_items(record):
    """一、施工項目的列資料（一般式與預約式共用，見 build_context 的說明）"""
    return [{
        'description': line.item_name or line.custom_name or '',
        'unit': line.unit or '',
        'quantity': _qty(line.contract_qty),
        'doneQuantity': _qty(line.daily_qty),
        'totalQuantity': _qty(line.cumulative_qty),
        'note': line.issue_description or '',
    } for line in record.line_ids]


def _weather(record):
    """本日天氣：上午/下午合併成一格"""
    am = selection_label(record.weather_am, record, 'weather_am')
    pm = selection_label(record.weather_pm, record, 'weather_pm')
    if am and pm:
        return '上午 %s／下午 %s' % (am, pm)
    return am or pm or ''


CHECKED, UNCHECKED = '■', '□'


def _box(value, expected):
    """勾選框：資料等於 expected 印 ■，其餘（含沒填）印 □——沒填不能替現場勾答案"""
    return CHECKED if value == expected else UNCHECKED


def _safety_boxes(record):
    """第四項、第五項(一)的勾選。

    2026-10-24 以前樣板 A23「□有■無」、A27／A29「■有 □無」是寫死的字，A28 的
    ${value9-1/2/3} 對照表也沒供值——印出來永遠是同一個答案。監造版
    daily_log_1.py 早就接了同樣三個欄位，營造版漏了。
    """
    tech = record.has_technician_requirement
    edu = record.safety_pre_work_education
    labor = record.safety_labor_insurance_check
    ppe = record.safety_ppe_check
    return {
        'technicianYes': _box(tech, 'yes'),
        'technicianNo': _box(tech, 'no'),
        'eduYes': _box(edu, 'yes'),
        'eduNo': _box(edu, 'no'),
        # 新進勞工三選一：有／無／無新進勞工（樣板的 token 名沿用 EAGLE 的 value9-*）
        'value9-1': _box(labor, 'yes'),
        'value9-2': _box(labor, 'no'),
        'value9-3': _box(labor, 'no_new_worker'),
        'ppeYes': _box(ppe, 'yes'),
        'ppeNo': _box(ppe, 'no'),
    }


def build_context(record):
    project = record.project_id
    details = record.man_machine_detail_ids

    return {
        # 第四項、第五項(一)勾選
        **_safety_boxes(record),
        # 新北版樣板把天氣分成上午、下午兩格；系統預設樣板仍用合併的 weather
        'weatherAm': selection_label(record.weather_am, record, 'weather_am'),
        'weatherPm': selection_label(record.weather_pm, record, 'weather_pm'),

        # 表頭
        'project.contractor': _contractor(project),
        'project.name': project.name or '',
        # 契約編號：淞源版第一聯用（2026-12-07 m1126-22；系統預設與新北版樣板沒有這一格）
        'project.contractNo': project.contract_no or '',
        'project.beginAt': roc_date(project.contract_start_date),
        'project.finishAt': roc_date(project.contract_end_date),
        'serialNo': record.name or '',
        'weather': _weather(record),
        'fillInAt': roc_date(record.log_date),
        'fillInAtDay': WEEKDAYS[record.log_date.weekday()] if record.log_date else '',

        # 工期與進度
        'value1': _qty(record.total_approved_duration),
        'value2': _qty(record.cumulative_duration),
        'value3': _qty(record.remaining_duration),
        'value4': _qty(record.extension_duration),
        # 累計值（2026-10-25 以前印的是當日份額，見 utils/progress.py）
        'expectProgress': _qty(progress.rounded(
            progress.planned_cumulative_on(project, record.log_date))),
        'exportProgress': _qty(progress.rounded(
            progress.actual_cumulative_on(project, record.log_date, sheet=record))),

        # 文字區
        'other': record.safety_other_matters or '',
        SAMPLE_TOKEN: _sampling_record(record),
        'subConstructorHandle': record.subcontractor_notification or '',
        'important': record.important_matters or '',

        # 一、施工項目
        #
        # ⚠️ 集合名要給兩個。EAGLE 的第一聯有一般式與預約式兩份樣板，除了這一列
        # 的集合名之外**完全相同**（2026-08-06 逐格比對：45 個 token 中只有這 6 個
        # 不一樣，其餘 39 個含 specificConstructionItems / materialItems / manUsage /
        # machineUsage 全都一致）：
        #     一般式 default.xlsx             ${table:constructionItems.*}  取契約工項
        #     預約式 default_appointment.xlsx ${table:projectSheets.*}      取通報單工項
        # Odoo 這邊兩者都是 daily.log.sheet.line_ids，資料同源，所以兩個鍵指向同一份
        # 列資料——系統預設樣板放一般式版，專案若自行上傳預約式版也照樣填得進去。
        'constructionItems': _work_items(record),
        'projectSheets': _work_items(record),

        # 營造業專業工程特定施工項目（樣板 R13，比一般施工項目多一個 A 欄「項次」）
        #
        # 2026-08-25：施工日誌新增同名頁籤（daily.log.specific.item）後才有資料來源。
        # 在那之前這裡是硬寫 []，套印永遠只印一列空白 —— 樣板上的 7 個
        # ${table:specificConstructionItems.*} 全部取不到值。
        # 欄位對映與工地材料管理相同，只多一個樣板獨有的 no（項次，A13 單欄，
        # 模型沒有這個欄位，用列序號 1,2,3… 產生）。
        'specificConstructionItems': [{
            'no': idx,
            'description': item.name or '',
            'unit': item.unit or '',
            'quantity': _qty(item.contract_qty),
            'doneQuantity': _qty(item.daily_qty),
            'totalQuantity': _qty(item.cumulative_qty),
            'note': item.note or '',
        } for idx, item in enumerate(record.specific_item_ids, start=1)],

        # 二、工地材料管理
        'materialItems': [{
            'description': mat.name or '',
            'unit': mat.unit or '',
            'quantity': _qty(mat.contract_qty),
            'doneQuantity': _qty(mat.daily_qty),
            'totalQuantity': _qty(mat.cumulative_qty),
            'note': mat.note or '',
        } for mat in record.material_ids],

        # 三、工地人員（左半）與機具（右半）——同一列兩個集合，各自獨立索引
        'manUsage': [{
            'description': d.personnel_type_id.display_name or d.employee_name or '',
            'doneQuantity': _qty(d.quantity),
            'totalQuantity': _qty(d.hours),
        } for d in details.filtered(lambda d: d.record_type == 'personnel')],

        'machineUsage': [{
            'description': d.specific_equipment_name or d.man_machine_id.display_name or '',
            'doneQuantity': _qty(d.quantity),
            'totalQuantity': _qty(d.hours),
        } for d in details.filtered(lambda d: d.record_type == 'equipment')],
    }


def FILENAME(record):
    return '施工日誌第一聯_%s_%s.xlsx' % (record.project_id.name or '', record.log_date or '')
