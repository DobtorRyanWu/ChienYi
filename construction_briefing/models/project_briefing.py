# -*- coding: utf-8 -*-
"""查核簡報要填進底版的資料。

數字一律用現成的算法，這裡只整理成底版要的「代號 → 字」「表 → 列」「圖 → 類別與數值」：

* 工期：construction_company_dashboard 的 ``_dash_workday_values``（與儀表板「第幾／共幾工作天」同一份）
* 進度：同模組的 ``_dash_progress_on``（與儀表板、進度報告同一份）
* 材料設備送審管制表：construction_template 的 ``mappings/review_control``（與印出來的管制總表同一份）
* 缺失依類別：同儀表板統計圖表的條件（``_dash_chart_domain``＋``_dash_chart_counts``，一般式＋預約式合併），
  只是分組從「狀態」換成「缺失類別」。類別收成查核簡報慣用的三類：職安／環境／施工。

都以按按鈕的人的權限讀（不 sudo）。權限開關表上「查」被關掉的功能：跟匯出、印報表同一條規則，有一項不能看就整份不出
（_briefing_check_sources），不出「少一章」的簡報。
"""
from odoo import _, api, models
from odoo.exceptions import AccessError

from odoo.addons.construction_company_dashboard.models.project_dashboard import (
    DEFECT_MODELS, WORKDAY_ERROR, WORKDAY_NO_CALENDAR, WORKDAY_NO_DATES,
)
from odoo.addons.construction_supervision_base.models import access_features as af
from odoo.addons.construction_template.mappings import review_control
from odoo.addons.construction_template.utils.formatters import contractor_name, roc_date_cn

# 誰能產出查核簡報：系統管理員（工程管理者帶這個群組）、代操作員、公司員工。
# 2026-12-21 使用者核可開給代操作員與公司員工——兩個一起開：公司儀表板鎖住「公司員工與代操作員的模型存取權、選單完全相同」
# （test_company_staff.test_same_business_access_as_operator）。底版的上傳、修改、刪除照舊只給系統管理員
# （底版要先整理成帶代號的版本才能用；開放別人上傳以前，pptx_fill 的大小檢查要先補上故意寫假大小的檔）。
SYSTEM_GROUP = 'base.group_system'
OPERATOR_GROUP = 'construction_supervision_base.group_operator'
COMPANY_STAFF_GROUP = 'construction_supervision_base.group_company_staff'
BRIEFING_STAFF_GROUPS = (OPERATOR_GROUP, COMPANY_STAFF_GROUP)
# 簡報要讀的業務資料（進度表、施工日誌、送審管制、兩種缺失單）：這些模型所屬的功能在權限開關表上「查」被關掉的人不能產出。
# 施工日誌：簡報沒有直接列日誌，但累計實際進度是日誌加總出來的（construction_progress 的 progress_calc，內部以 sudo 讀）；
# 簡報是帶得走的檔，所以從嚴——日誌不能看的人不出檔（2026-12-21 審查，有重現）
BRIEFING_SOURCE_MODELS = ('progress.schedule', 'daily.log.sheet', 'supervision.review.application') + tuple(DEFECT_MODELS)
SWITCH_MODEL = 'construction.access.switch'
ROC_YEAR_OFFSET = 1911
PERCENT_DIGITS = 1                       # 與儀表板畫面相同：一位小數
WORKDAY_BAD_STATES = (WORKDAY_NO_CALENDAR, WORKDAY_NO_DATES, WORKDAY_ERROR)
NO_SCHEDULE_TEXT = '未建進度表'
EVEN_TEXT = '持平'
DEFECT_DATE_FIELD = 'found_date'         # 與儀表板「缺失改善狀態」同一個日期欄位
DEFECT_STATE_CLOSED = 'closed'
# 查核簡報的缺失三類。缺失類別（defect_category）是 safety／environment 的各自一類，其餘（材料、施工品質、尺寸、文件、其他）都算施工；
# 沒填類別的另外算一類、有才列出來（不硬塞進施工）
DEFECT_GROUP_SAFETY = 'safety'
DEFECT_GROUP_ENVIRONMENT = 'environment'
DEFECT_GROUP_CONSTRUCTION = 'construction'
DEFECT_GROUP_UNSET = 'unset'
DEFECT_GROUP_LABELS = (
    (DEFECT_GROUP_SAFETY, '職安'),
    (DEFECT_GROUP_ENVIRONMENT, '環境'),
    (DEFECT_GROUP_CONSTRUCTION, '施工'),
)
DEFECT_UNSET_LABEL = '未分類'
CHART_SERIES_LABEL = '件數'
REVIEW_APPROVED_RESULTS = ('pass', 'conditional')
TABLE_REVIEW = 'review'
CHART_DEFECT_CATEGORY = 'defect_category'

# 底版可以寫的代號（代號, 說明）。上傳底版時拿來核對：底版寫了不在這裡的代號，先提醒、產出時不出檔
BRIEFING_TOKENS = (
    ('project.name', '工程名稱'),
    ('project.code', '工程代號'),
    ('project.contractNo', '契約編號'),
    ('project.authority', '業主／主辦機關'),
    ('project.supervision', '監造單位'),
    ('project.contractor', '施工廠商'),
    ('project.location', '工程地點'),
    ('project.contractAmount', '契約金額（元，千分位）'),
    ('project.startDate', '開工日期（實際開工日，沒有就契約開工日；113年9月23日這種寫法）'),
    ('project.endDate', '契約完工日期'),
    ('briefing.date', '資料截止日（115年12月21日這種寫法）'),
    ('briefing.dateDot', '資料截止日（115.12.21 這種寫法）'),
    ('workday.text', '工期一句話：第幾／共幾工作天，剩幾工作天'),
    ('workday.elapsed', '已過工作天'),
    ('workday.total', '總工作天'),
    ('workday.remaining', '剩餘工作天'),
    ('progress.text', '進度一句話：預定 x%　實際 y%　落後 z%'),
    ('progress.planned', '累計預定進度（%）'),
    ('progress.actual', '累計實際進度（%）'),
    ('progress.gap', '進度差：落後 x%／超前 x%／持平'),
    ('review.total', '材料設備送審：應送項數（全部申請）'),
    ('review.submitted', '材料設備送審：已送項數（有送審日期）'),
    ('review.approved', '材料設備送審：核定項數（審查結果合格或條件式通過）'),
    ('defect.total', '缺失件數（發現日期在截止日以前）'),
    ('defect.closed', '缺失已結案件數'),
    ('defect.open', '缺失未結案件數'),
    ('defect.safety', '職安類缺失件數'),
    ('defect.environment', '環境類缺失件數'),
    ('defect.construction', '施工類缺失件數'),
    ('page.no', '第幾張（表格放不下自動加頁時）'),
    ('page.total', '共幾張'),
)
# 表格每一列可以寫的欄位：{{row.欄位}}。材料設備送審管制表沿用印出來那份的欄位
BRIEFING_TABLES = {
    TABLE_REVIEW: ('材料設備送審管制表', (
        ('no', '項次'), ('name', '材料(設備)名稱'), ('number', '契約詳細表項次'), ('amount', '契約數量'),
        ('isTest', '是否取樣試驗'), ('expectedReviewDate', '預定送審日期'), ('reviewDate', '實際送審日期'),
        ('finalReviewDate', '審查日期'), ('finalReviewResult', '審查結果'), ('testUnit', '試驗單位'),
        ('doneDate', '完成日期'), ('archiveNumber', '歸檔編號'), ('note', '備註'),
    )),
}
BRIEFING_CHARTS = {
    CHART_DEFECT_CATEGORY: '缺失依類別（職安／環境／施工）件數',
}


def roc_date_dot(value):
    """115.12.21（查核簡報內文慣用；年不補零、月日補零）。"""
    if not value:
        return ''
    return '%s.%02d.%02d' % (value.year - ROC_YEAR_OFFSET, value.month, value.day)


def percent_text(value):
    return '%.*f' % (PERCENT_DIGITS, value or 0.0)


class ProjectProjectBriefing(models.Model):
    _inherit = 'project.project'

    # ── 入口 ────────────────────────────────────────────────────────────
    @api.model
    def _briefing_check_user(self):
        """誰能產出查核簡報（按鈕與存取權只認群組，這裡是伺服器端再擋一次）。

        代操作員、公司員工還要「不是受限帳號」（res.users._is_company_staff，全系統同一份判斷）：同時被設成
        營造廠主管、後台角色帳號的帳號照受限帳號算，叫不到。
        """
        user = self.env.user
        if user.has_group(SYSTEM_GROUP):
            return
        if user._is_company_staff() and any(user.has_group(group) for group in BRIEFING_STAFF_GROUPS):
            return
        raise AccessError(_('產出查核簡報只開放給工程管理者、代操作員與公司員工。'))

    @api.model
    def _briefing_check_sources(self):
        """簡報要讀的資料，按按鈕的人有一項不能看就不出檔。

        權限開關表的「查」不在讀取層擋（construction_supervision_base 的 access_gate：關掉＝選單消失、不能直接開、不能匯出、
        不能印報表；別的畫面順帶讀到的不擋），所以這裡要自己問表——產出簡報跟匯出、印報表是同一類事。
        不問的話，「查」被關掉的人照樣把那個功能的資料產進簡報帶走（2026-12-21 開給代操作員與公司員工時的測試抓到）。
        """
        Switch = self.env[SWITCH_MODEL]
        features = Switch._model_features()
        for model in BRIEFING_SOURCE_MODELS:
            self.env[model].check_access('read')
            feature = features.get(model)
            if feature and not self.env.su and Switch._user_denied(feature, af.OP_READ):
                raise Switch._deny_error(feature, af.OP_READ, model)

    def action_open_briefing_wizard(self):
        self.ensure_one()
        self._briefing_check_user()
        return {
            'type': 'ir.actions.act_window',
            'name': _('產出查核簡報'),
            'res_model': 'construction.briefing.export.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_project_id': self.id},
        }

    # ── 資料 ────────────────────────────────────────────────────────────
    def _briefing_data(self, cutoff):
        """這個工程到 cutoff（含）為止的簡報資料：{'values': {...}, 'tables': {...}, 'charts': {...}}。"""
        self.ensure_one()
        self._briefing_check_user()
        self.check_access('read')
        self._briefing_check_sources()
        values = {}
        values.update(self._briefing_project_values(cutoff))
        values.update(self._briefing_workday_values(cutoff))
        values.update(self._briefing_progress_values(cutoff))
        review_rows, review_values = self._briefing_review(cutoff)
        values.update(review_values)
        chart, defect_values = self._briefing_defects(cutoff)
        values.update(defect_values)
        return {
            'values': values,
            'tables': {TABLE_REVIEW: review_rows},
            'charts': {CHART_DEFECT_CATEGORY: chart},
        }

    def _briefing_project_values(self, cutoff):
        return {
            'project.name': self.name or '',
            'project.code': self.code or '',
            'project.contractNo': self.contract_no or '',
            'project.authority': self.authority_name or '',
            'project.supervision': self.management_company_name or '',
            'project.contractor': contractor_name(self),
            'project.location': self.location or '',
            'project.contractAmount': '{:,.0f}'.format(self.contract_amount or 0.0),
            'project.startDate': roc_date_cn(self.actual_start_date or self.contract_start_date),
            'project.endDate': roc_date_cn(self.contract_end_date),
            'briefing.date': roc_date_cn(cutoff),
            'briefing.dateDot': roc_date_dot(cutoff),
        }

    def _briefing_workday_values(self, cutoff):
        """工期：與儀表板同一支 _dash_workday_values，只是「今天」換成資料截止日。"""
        index = self.env['construction.official.calendar']._dash_calendar_index()
        data = self._dash_workday_values(cutoff, index)
        elapsed, total = data['dash_workday_elapsed'], data['dash_workday_total']
        remaining, note = data['dash_workday_remaining'], data['dash_workday_note'] or ''
        if data['dash_workday_state'] in WORKDAY_BAD_STATES:
            # 缺日曆、缺日期：不寫數字，只寫原因（與儀表板相同）
            return {'workday.text': note or '工作天無法計算', 'workday.elapsed': '', 'workday.total': '', 'workday.remaining': ''}
        finished = bool(self.actual_end_date and self.actual_end_date <= cutoff)
        tail = ''
        if finished:
            tail = '，%s完工' % roc_date_cn(self.actual_end_date)
        elif elapsed <= total:
            tail = '，剩 %s 工作天' % remaining
        text = '第 %s／%s 工作天%s%s' % (elapsed, total, tail, '（%s）' % note if note else '')
        return {'workday.text': text, 'workday.elapsed': str(elapsed), 'workday.total': str(total),
                'workday.remaining': str(remaining)}

    def _briefing_progress_values(self, cutoff):
        """進度：與儀表板同一支 _dash_progress_on（沒有啟用過的進度表時回 None）。"""
        _data, progress = self._dash_progress_on(cutoff)
        if progress is None:
            return {'progress.text': NO_SCHEDULE_TEXT, 'progress.planned': '', 'progress.actual': '', 'progress.gap': NO_SCHEDULE_TEXT}
        variance = progress['variance']
        if variance < 0:
            gap = '落後 %s%%' % percent_text(-variance)
        elif variance > 0:
            gap = '超前 %s%%' % percent_text(variance)
        else:
            gap = EVEN_TEXT
        planned, actual = percent_text(progress['planned']), percent_text(progress['actual'])
        return {
            'progress.text': '預定 %s%%　實際 %s%%　%s' % (planned, actual, gap),
            'progress.planned': planned,
            'progress.actual': actual,
            'progress.gap': gap,
        }

    def _briefing_review(self, cutoff):
        """材料設備送審管制表：列的內容用印管制總表的那一支（review_control._item），順序也相同。

        已送、核定只算日期在截止日以前的；應送是全部申請（管制表本來就把還沒送的一起列出來）。
        """
        applications = self.env['supervision.review.application'].search(
            [('project_id', '=', self.id)], order='expected_review_date, id')
        rows = [review_control._item(application, sequence) for sequence, application in enumerate(applications, 1)]
        submitted = applications.filtered(lambda a: a.review_date and a.review_date <= cutoff)
        approved = applications.filtered(
            lambda a: a.final_review_result in REVIEW_APPROVED_RESULTS
            and (not a.final_review_date or a.final_review_date <= cutoff))
        return rows, {
            'review.total': str(len(applications)),
            'review.submitted': str(len(submitted)),
            'review.approved': str(len(approved)),
        }

    def _briefing_defects(self, cutoff):
        """缺失依類別（一般式＋預約式合併；條件同儀表板統計圖表，日期用發現日期、到截止日為止）。"""
        Project = self.env['project.project']
        groups = {key: 0 for key, _label in DEFECT_GROUP_LABELS}
        groups[DEFECT_GROUP_UNSET] = 0
        closed = 0
        for model in DEFECT_MODELS:
            # 沒填發現日期的也算（儀表板選「全部期間」時也算它們）；有填的只算到截止日
            domain = Project._dash_chart_domain(model, self, True, None, None, None) + [
                '|', (DEFECT_DATE_FIELD, '<=', cutoff), (DEFECT_DATE_FIELD, '=', False)]
            for category, count in Project._dash_chart_counts(model, domain, 'defect_category').items():
                if category in (DEFECT_GROUP_SAFETY, DEFECT_GROUP_ENVIRONMENT):
                    groups[category] += count
                elif category:
                    groups[DEFECT_GROUP_CONSTRUCTION] += count
                else:
                    groups[DEFECT_GROUP_UNSET] += count
            closed += Project._dash_chart_counts(model, domain, 'state').get(DEFECT_STATE_CLOSED, 0)
        total = sum(groups.values())
        categories = [label for _key, label in DEFECT_GROUP_LABELS]
        counts = [groups[key] for key, _label in DEFECT_GROUP_LABELS]
        if groups[DEFECT_GROUP_UNSET]:
            categories.append(DEFECT_UNSET_LABEL)
            counts.append(groups[DEFECT_GROUP_UNSET])
        chart = {'categories': categories, 'series': [(CHART_SERIES_LABEL, counts)]}
        return chart, {
            'defect.total': str(total),
            'defect.closed': str(closed),
            'defect.open': str(total - closed),
            'defect.safety': str(groups[DEFECT_GROUP_SAFETY]),
            'defect.environment': str(groups[DEFECT_GROUP_ENVIRONMENT]),
            'defect.construction': str(groups[DEFECT_GROUP_CONSTRUCTION]),
        }
