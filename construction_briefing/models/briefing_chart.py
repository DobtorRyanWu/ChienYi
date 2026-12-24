# -*- coding: utf-8 -*-
"""查核簡報加放的統計圖：在公司儀表板「統計圖表」頁看到要用的圖，按「放進查核簡報」記下來，產出簡報時多一張。

1223 會議老闆：「你這些東西如果又可以直接拖進查核簡報的話，那其實就會很棒」。
只記「哪個工程、哪一種圖、哪段期間」，不存數字：產出那一刻用按的人自己的權限重算（跟畫面同一支 get_dash_chart_data），
所以加進來以後資料再變，簡報上的還是最新的。一個工程一份清單，同公司能產出簡報的人共用。

權限：這張表對代操作員與公司員工只開讀取（security/ir.model.access.csv），新增、拿掉只有 add_from_dashboard 與
action_remove 兩個入口，兩個都先問「能不能產出查核簡報」（project.project._briefing_check_user）再用 sudo 寫。
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.construction_company_dashboard.models.dashboard_charts import CHART_CATALOG

# 一定要是 list：寫成 tuple 時 Odoo 不會登記選項，畫面上那一欄是空白（12-24 實看抓到）
CHART_TYPE_LABELS = [('bar', '柱狀圖'), ('pie', '圓餅圖'), ('radar', '雷達圖')]
# 一份簡報最多加放幾張：每一張都要重算一次資料、多一張投影片
MAX_CHARTS_PER_PROJECT = 12
# 施工進度表（使用者 2026-12-24：「放進查核簡報」「只放那個工程的」）：不是統計圖表頁的資料集，只有簡報這邊有。
# 一律畫橫條、只有這個工程自己的工期與進度，算到資料截止日
SCHEDULE_DATASET = 'schedule'
BRIEFING_CATALOG = CHART_CATALOG + (
    {'key': SCHEDULE_DATASET, 'label': '施工進度表', 'unit': '%', 'chart_types': ('bar',), 'date_label': False},)
BRIEFING_BY_KEY = {entry['key']: entry for entry in BRIEFING_CATALOG}
SCHEDULE_PERIOD_LABEL = '到資料截止日'
ALL_PERIOD_LABEL = '全部期間'
OPEN_START_LABEL = '最早'
OPEN_END_LABEL = '最新'


class ConstructionBriefingChart(models.Model):
    _name = 'construction.briefing.chart'
    _description = '查核簡報加放的統計圖'
    _order = 'project_id, sequence, id'

    project_id = fields.Many2one('project.project', string='工程', required=True, index=True, ondelete='cascade')
    sequence = fields.Integer(string='順序', default=10)
    dataset = fields.Selection([(entry['key'], entry['label']) for entry in BRIEFING_CATALOG], string='統計圖', required=True)
    chart_type = fields.Selection(CHART_TYPE_LABELS, string='圖型', required=True)
    date_from = fields.Date(string='開始日')
    date_to = fields.Date(string='結束日')
    period_label = fields.Char(string='期間', compute='_compute_period_label')

    @api.depends('dataset', 'date_from', 'date_to')
    def _compute_period_label(self):
        for chart in self:
            chart.period_label = self._period_text(chart.dataset, chart.date_from, chart.date_to)

    @api.model
    def _period_text(self, dataset, start, end):
        if dataset == SCHEDULE_DATASET:
            return SCHEDULE_PERIOD_LABEL
        if not BRIEFING_BY_KEY.get(dataset, {}).get('date_label'):
            return _('今日')
        if not start and not end:
            return ALL_PERIOD_LABEL
        return '%s ～ %s' % (start or OPEN_START_LABEL, end or OPEN_END_LABEL)

    @api.depends('dataset', 'chart_type', 'date_from', 'date_to')
    def _compute_display_name(self):
        types = dict(CHART_TYPE_LABELS)
        for chart in self:
            label = BRIEFING_BY_KEY.get(chart.dataset, {}).get('label') or ''
            if chart.dataset == SCHEDULE_DATASET:       # 只有一種畫法，不用寫圖型
                chart.display_name = '%s（%s）' % (label, chart.period_label)
                continue
            chart.display_name = '%s・%s（%s）' % (label, types.get(chart.chart_type, ''), chart.period_label)

    @api.constrains('dataset', 'chart_type', 'date_from', 'date_to')
    def _check_chart(self):
        for chart in self:
            if chart.chart_type not in BRIEFING_BY_KEY[chart.dataset]['chart_types']:
                raise ValidationError(_('「%s」不能畫成這種圖。') % BRIEFING_BY_KEY[chart.dataset]['label'])
            if chart.date_from and chart.date_to and chart.date_from > chart.date_to:
                raise ValidationError(_('期間的開始日不能晚於結束日。'))

    @api.model
    def add_from_dashboard(self, project_id, dataset, chart_type, date_from=False, date_to=False):
        """統計圖表頁按「放進查核簡報」。同一張已經在清單裡就不重複加。

        回 {'added': 有沒有新加, 'count': 這個工程現在有幾張, 'name': 這張圖的名稱, 'project': 工程名稱}。
        """
        project = self.env['project.project'].browse(project_id).exists()
        if not project:
            raise UserError(_('請先在上面選一個工程。'))
        project._briefing_check_user()
        project.check_access('read')
        if dataset not in BRIEFING_BY_KEY:
            raise UserError(_('不認得的統計圖：%s') % dataset)
        start, end = project._dash_chart_period(date_from, date_to)
        if not BRIEFING_BY_KEY[dataset]['date_label']:
            start = end = None                      # 這種圖只有今天的數字，不看期間
        existing = self.search([('project_id', '=', project.id)])
        same = existing.filtered(lambda chart: (chart.dataset, chart.chart_type, chart.date_from or None, chart.date_to or None)
                                 == (dataset, chart_type, start, end))[:1]
        if not same and len(existing) >= MAX_CHARTS_PER_PROJECT:
            raise UserError(_('這個工程已經加放 %s 張統計圖了，請先在「產出查核簡報」視窗拿掉不要的。') % MAX_CHARTS_PER_PROJECT)
        chart = same or self.sudo().create({
            'project_id': project.id, 'dataset': dataset, 'chart_type': chart_type, 'date_from': start, 'date_to': end,
            'sequence': max(existing.mapped('sequence'), default=0) + 10})
        chart = self.browse(chart.id)               # 名稱用按的人自己的權限讀
        return {'added': not same, 'count': len(existing | chart), 'name': chart.display_name, 'project': project.name}

    def action_remove(self):
        """產出視窗清單上的「拿掉」：從這個工程的清單刪掉（只是記下來的選擇，不影響統計資料）。"""
        self.check_access('read')                   # 讀得到的才拿得掉（別家公司的工程在這裡就擋下）
        self.project_id._briefing_check_user()
        self.sudo().unlink()
        return True
