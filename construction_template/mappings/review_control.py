# -*- coding: utf-8 -*-
"""材料設備送審管制總表 —— docx 對照表（專案層級，分頁彙總）。

樣板語法：`+++FOR page IN pages+++ … +++FOR item IN $page+++ … +++END-FOR item+++`
——page 本身就是清單，用 paginate_plain。

token 的意思照 EAGLE 原系統（樣板就是原系統的；欄位定義見原系統前端 views/PC/ReviewApplications.vue）：
    no＝項次（流水號）、number＝契約詳細表項次、amount＝契約數量、others＝送審資料「其他」打勾。
    Odoo 欄位名跟原系統不同：原系統的 number（契約詳細表項次）遷移後存在 `no`，契約數量是 `number`
    （tools/migrate_synology/transform_extra.py）。2026-11-28 前三欄錯位：項次印契約詳細表項次、
    契約詳細表項次印契約數量、契約數量印送審資料摘要，「其他」永遠空白。
"""

from ..utils import docx_render, record_filter
from ..utils.formatters import contractor_name, roc_date

MODEL = 'project.project'
MODE = 'docx'

# 批次下載中心可用 context 限定期間；本表以「送審預定日」為準（與既有 order 一致）
DATE_FIELD = 'expected_review_date'
DATE_LABEL = '送審預定日期'


def WARNINGS(project):
    """日期空白的送審記錄一律列入，但要讓人知道有哪幾筆"""
    return record_filter.project_warning(
        project, source_model(project), DATE_FIELD, DATE_LABEL)

# 每頁 10 筆——取自 EAGLE 原系統 models/reviewApplication.js（data.splice(0,10)）
ROWS_PER_PAGE = 10
YES, NO = 'ˇ', 'X'      # 樣板自己印的慣例：「（是ˇ、否X）」


def source_model(project):
    """資料來源模型——批次下載中心用它算「符合條件的記錄數」"""
    return 'supervision.review.application'


def _flag(value):
    return YES if value else NO


def _mark(value):
    """勾選欄：只在成立時打勾，不成立留白（不是 X）"""
    return YES if value else ''


# 審查結果欄（final_review_result）怎麼印。淞源 2026-11-26：條件式通過不要印成叉。
# 使用者 2026-11-28 定「印文字」：樣板這一欄沒有任何說明，符號（11-27 的 △）要靠看表的人猜；
# 印文字不用圖例、查核看得懂，也不用各站重傳樣板。欄寬約 1.5 公分，「條件通過」四個字可能折成兩行。
RESULT_TEXTS = {'pass': '合格', 'conditional': '條件通過', 'fail': '不合格'}


def _result_text(result):
    """合格／條件通過／不合格；還沒審（沒有值）留白。"""
    return RESULT_TEXTS.get(result, '')


def _qty(value):
    """契約數量：0 或沒填留白；小數最多四位、去掉尾巴的 0（不用 %g，大數字會變成科學記號）。"""
    if not value:
        return ''
    return ('%.4f' % value).rstrip('0').rstrip('.')


def _item(app, seq):
    """seq：列出順序（1 起）——「項次」一律印流水號（原系統也是流水號）。

    2026-11-05 跑版檢查：原本「項次」印名稱，長名稱塞進只有一字寬的欄，整列一字一行、撐得很高。
    """
    return {
        'no': str(seq),
        # 材料(設備)名稱——樣板的 ${item.name}，先前沒提供、該欄一直印空白
        'name': app.name or '',
        'number': app.no or '',                  # 契約詳細表項次
        'amount': _qty(app.number),              # 契約數量
        'isTest': _flag(app.is_test),
        'expectedReviewDate': roc_date(app.expected_review_date),
        'isFactoryInspection': _flag(app.is_factory_inspection),
        'testUnit': app.test_unit or '',
        'hasSubcontractor': _mark(app.has_subcontractor),
        'hasCatalog': _mark(app.has_catalog),
        'hasRelatedTestReport': _mark(app.has_related_test_report),
        'hasDemo': _mark(app.has_demo),
        'hasOthers': _mark(app.has_others),
        'others': _mark(app.has_others),        # 樣板「其他」那一格用的是 $item.others
        'reviewDate': roc_date(app.review_date),
        'finalReviewDate': roc_date(app.final_review_date),
        'factoryInspectionDate': roc_date(app.factory_inspection_date),
        'doneDate': roc_date(app.done_date),
        # 原系統這欄是打勾（finalReviewResult ? 'ˇ' : 'X'，只有通過與否兩種）；我們的審查結果有三種，
        # 2026-11-28 起印文字（_result_text），還沒審留白
        'finalReviewResult': _result_text(app.final_review_result),
        'reviewMaterials': app.review_materials_summary or '',
        'archiveNumber': app.archive_number or '',
        'note': app.archive_note or '',
    }


def build_context(project):
    apps = project.env['supervision.review.application'].search(
        [('project_id', '=', project.id)]
        + record_filter.date_domain(project.env, DATE_FIELD),
        order='expected_review_date, id')
    pages = docx_render.paginate_plain(
        [_item(a, seq) for seq, a in enumerate(apps, 1)], ROWS_PER_PAGE)
    return {
        'projectName': project.name or '',
        'projectConstructionNo': project.contract_no or '',
        'supervision': project.management_company_name or '',
        'contractor': contractor_name(project),
        'totalPage': len(pages),
        'pages': pages,
    }


def FILENAME(project):
    return '材料設備送審管制總表_%s.docx' % (project.name or project.id)
