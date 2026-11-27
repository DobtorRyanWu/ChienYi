# -*- coding: utf-8 -*-
"""材料設備送審管制總表 —— docx 對照表（專案層級，分頁彙總）。

樣板語法：`+++FOR page IN pages+++ … +++FOR item IN $page+++ … +++END-FOR item+++`
——page 本身就是清單，用 paginate_plain。

token → supervision.review.application（欄位名幾乎是 camelCase→snake_case 直譯）：
    no / number / isTest / expectedReviewDate / isFactoryInspection / testUnit /
    hasSubcontractor / hasCatalog / hasRelatedTestReport / hasDemo / hasOthers /
    reviewDate / finalReviewResult / archiveNumber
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
# 使用者 2026-11-27 選「△」（那一欄很窄，放不下「條件式通過」五個字）。樣板上的說明只寫「是ˇ、否X」，
# △ 的意思要靠看表的人知道；要在樣板加說明得重新上傳樣板。
CONDITIONAL = '△'
RESULT_MARKS = {'pass': YES, 'conditional': CONDITIONAL, 'fail': NO}


def _result_mark(result):
    """合格 ˇ、條件式通過 △、不合格 X；還沒審（沒有值）留白——修前不是合格的一律印 X，連還沒審的也是。"""
    return RESULT_MARKS.get(result, '')


def _item(app, seq):
    """seq：列出順序（1 起）。送審單沒填編號時「項次」印流水號。

    2026-11-05 跑版檢查：原本沒編號時退回印「名稱」，長名稱塞進只有一字寬的
    「項次」欄，整列一字一行、撐得很高（真實資料 40 筆印成 12 頁）。
    """
    return {
        'no': app.no or str(seq),
        # 材料(設備)名稱——樣板的 ${item.name}，先前沒提供、該欄一直印空白
        'name': app.name or '',
        'number': app.number or '',
        'amount': app.review_materials_summary or '',
        'isTest': _flag(app.is_test),
        'expectedReviewDate': roc_date(app.expected_review_date),
        'isFactoryInspection': _flag(app.is_factory_inspection),
        'testUnit': app.test_unit or '',
        'hasSubcontractor': _mark(app.has_subcontractor),
        'hasCatalog': _mark(app.has_catalog),
        'hasRelatedTestReport': _mark(app.has_related_test_report),
        'hasDemo': _mark(app.has_demo),
        'hasOthers': _mark(app.has_others),
        'reviewDate': roc_date(app.review_date),
        'finalReviewDate': roc_date(app.final_review_date),
        'factoryInspectionDate': roc_date(app.factory_inspection_date),
        'doneDate': roc_date(app.done_date),
        # 原系統這欄是打勾不是文字（finalReviewResult ? 'ˇ' : 'X'，只有通過與否兩種）；
        # 我們的審查結果有三種，條件式通過另外印 △、還沒審留白（_result_mark）
        'finalReviewResult': _result_mark(app.final_review_result),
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
