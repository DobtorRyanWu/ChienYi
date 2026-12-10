# -*- coding: utf-8 -*-
"""施工自主檢查統計表（2026-12-10 淞源吳宗駿的書面需求第 3 項）

查核簡報「品質管制執行情形 (五) 施工自主檢查統計表」那張表加條形圖：
選工程與日期區間 → 每種檢查類型一列：編號、施工項目、檢查次數、合格次數、不合格次數、備註。

計數規則（2026-12-10 計畫裡寫明、使用者核可）：
- 有整體結果（合格／條件合格／不合格）的檢查才算一次；草稿也算——
  紙本檢查表常常只上傳掃描檔、選結果，不一定按「完成檢查」。
- 條件合格算進合格，備註註明次數。
- 只列有檢查紀錄的類型。
- 備註列出每次不合格的日期與改善完成日期（關聯缺失改善單的「實際改善日期」，
  有多張取最晚；任一張還沒填就寫「改善中」）。
"""

from odoo import Command, fields, models
from odoo.exceptions import UserError

RESULT_PASS = 'pass'
RESULT_CONDITIONAL = 'conditional_pass'
RESULT_FAIL = 'fail'
COUNTED_RESULTS = (RESULT_PASS, RESULT_CONDITIONAL, RESULT_FAIL)
SHORT_DATE = '%m/%d'          # 宗駿給的範例寫「07/04」
NOT_IMPROVED = '改善中'
NOTE_SEPARATOR = '；'
SEQUENCE_STEP = 10


class SelfInspectionStatWizard(models.TransientModel):
    _name = 'self.inspection.stat.wizard'
    _description = '施工自主檢查統計表'

    project_id = fields.Many2one(
        'project.project',
        string='工程',
        required=True,
        domain="[('project_type', '=', 'general')]")
    date_from = fields.Date(string='檢查日期起', help='留空＝從第一張開始')
    date_to = fields.Date(string='檢查日期迄', help='留空＝到最後一張')
    line_ids = fields.One2many(
        'self.inspection.stat.line', 'wizard_id', string='統計')

    # ------------------------------------------------------------------
    # 計算
    # ------------------------------------------------------------------
    def _check_period(self):
        self.ensure_one()
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise UserError('檢查日期「起」不能晚於「迄」。')

    def _inspection_domain(self):
        """要算進統計的自主檢查（走一般權限，看不到的工程自然算不到）"""
        self.ensure_one()
        domain = [('project_id', '=', self.project_id.id),
                  ('overall_result', 'in', COUNTED_RESULTS)]
        if self.date_from:
            domain.append(('inspection_date', '>=', self.date_from))
        if self.date_to:
            domain.append(('inspection_date', '<=', self.date_to))
        return domain

    @staticmethod
    def _improved_text(inspection):
        """這次不合格的改善完成日期；沒有缺失單或還有一張沒填實際改善日期 → 改善中"""
        improvements = inspection.defect_improvement_ids
        dates = improvements.mapped('improvement_date')
        if not improvements or not all(dates):
            return NOT_IMPROVED
        return max(dates).strftime(SHORT_DATE)

    def _note_for(self, inspections):
        notes = []
        conditional = len(inspections.filtered(
            lambda r: r.overall_result == RESULT_CONDITIONAL))
        if conditional:
            notes.append(f'含條件合格 {conditional} 次')
        for insp in inspections.filtered(lambda r: r.overall_result == RESULT_FAIL):
            notes.append(f'不合格日期：{insp.inspection_date.strftime(SHORT_DATE)}，'
                         f'改善完成日期：{self._improved_text(insp)}')
        return NOTE_SEPARATOR.join(notes)

    def _line_vals(self):
        self.ensure_one()
        inspections = self.env['general.self.inspection'].search(
            self._inspection_domain(), order='inspection_date, id')
        types = inspections.inspection_type_id.sorted(
            lambda t: (t.sequence, t.code or '', t.name or '', t.id))
        vals = []
        for index, itype in enumerate(types, start=1):
            group = inspections.filtered(lambda r, t=itype: r.inspection_type_id == t)
            fail = len(group.filtered(lambda r: r.overall_result == RESULT_FAIL))
            vals.append({
                'sequence': index * SEQUENCE_STEP,
                'code': itype.code or '',
                'inspection_type_id': itype.id,
                'name': itype.name,
                'inspection_count': len(group),
                'pass_count': len(group) - fail,   # 合格＋條件合格
                'fail_count': fail,
                'note': self._note_for(group),
            })
        return vals

    def _period_label(self):
        if not (self.date_from or self.date_to):
            return '全部期間'
        start = self.date_from.isoformat() if self.date_from else '開工'
        end = self.date_to.isoformat() if self.date_to else '至今'
        return f'{start}～{end}'

    # ------------------------------------------------------------------
    # 按鈕
    # ------------------------------------------------------------------
    def _generate_lines(self):
        """重新算一次（每按一次就照現在的資料重算）"""
        self.ensure_one()
        self._check_period()
        vals = self._line_vals()
        if not vals:
            raise UserError(
                f'「{self.project_id.display_name}」在{self._period_label()}'
                '沒有已有結果（合格／不合格）的自主檢查。\n'
                '紙本檢查表要選「紙本檢查結果」才會算進來。')
        self.line_ids = [Command.clear()] + [Command.create(v) for v in vals]

    def _lines_action(self, first_view):
        """統計表與條形圖是同一批列：清單可加總、可匯出；條形圖每種施工項目一根，
        預設看檢查次數、可切成合格／不合格次數（和表的算法一致，條件合格算合格）。"""
        views = {
            'list': self.env.ref('construction_general.view_self_inspection_stat_line_list').id,
            'graph': self.env.ref('construction_general.view_self_inspection_stat_line_graph').id,
        }
        order = [first_view] + [v for v in views if v != first_view]
        return {
            'type': 'ir.actions.act_window',
            'name': f'施工自主檢查統計表－{self.project_id.display_name}（{self._period_label()}）',
            'res_model': 'self.inspection.stat.line',
            'view_mode': ','.join(order),
            'views': [(views[v], v) for v in order],
            'domain': [('wizard_id', '=', self.id)],
            'target': 'current',
            'context': {'create': False, 'delete': False},
        }

    def action_show_table(self):
        self._generate_lines()
        return self._lines_action('list')

    def action_show_chart(self):
        self._generate_lines()
        return self._lines_action('graph')


class SelfInspectionStatLine(models.TransientModel):
    _name = 'self.inspection.stat.line'
    _description = '施工自主檢查統計表明細'
    _order = 'sequence, id'

    wizard_id = fields.Many2one(
        'self.inspection.stat.wizard', string='統計表', required=True, ondelete='cascade')
    sequence = fields.Integer(string='順序')
    code = fields.Char(string='編號')
    inspection_type_id = fields.Many2one('self.inspection.type', string='檢查類型')
    name = fields.Char(string='施工項目')
    inspection_count = fields.Integer(string='檢查次數')
    pass_count = fields.Integer(string='合格次數')
    fail_count = fields.Integer(string='不合格次數')
    note = fields.Char(string='備註')
