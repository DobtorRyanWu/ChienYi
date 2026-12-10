# -*- coding: utf-8 -*-
"""紙本自主檢查表＋施工自主檢查統計表（2026-12-10 淞源吳宗駿）

宗駿原話：「現階段我覺得還是採人工填寫，掃描後上傳至系統(連同查驗照片一併)，系統的功能就是可以撈資料 統計資料」。
- 紙本檢查結果有填就以它為準（修前：沒有逐項勾選的單整體結果是空的，統計算不到）。
- 統計表：每種檢查類型一列，合格含條件合格、備註列不合格日期與改善完成日期。
"""

from datetime import date

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_general')
class TestPaperInspectionStat(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({
            'name': '紙本檢查統計測試', 'code': 'QA-PAPER',
            'project_type': 'general', 'company_id': cls.env.company.id})
        cls.other_project = cls.env['project.project'].create({
            'name': '紙本檢查統計測試（別的工程）', 'code': 'QA-PAPER-2',
            'project_type': 'general', 'company_id': cls.env.company.id})
        # 建缺失單要先有編號前綴（產品本來的規定，逐項建缺失單也一樣）
        for proj, suffix in ((cls.project, 'A'), (cls.other_project, 'B')):
            cls.env['defect.improvement.prefix.config'].create({
                'project_id': proj.id, 'supervision_prefix': 'QS' + suffix, 'contractor_prefix': 'QC' + suffix})
        Type = cls.env['self.inspection.type']
        cls.t_rebar = Type.create({'name': '鋼筋工程', 'code': 'E-01', 'sequence': 1})
        cls.t_form = Type.create({'name': '模板工程', 'code': 'E-02', 'sequence': 2})
        cls.t_unused = Type.create({'name': '測量放樣', 'code': 'E-03', 'sequence': 3})

    def _insp(self, itype, day, paper=None, project=None):
        vals = {'project_id': (project or self.project).id, 'inspection_type_id': itype.id,
                'sub_project_name': itype.name, 'inspection_date': day}
        if paper:
            vals['paper_result'] = paper
        insp = self.env['general.self.inspection'].create(vals)
        insp.checklist_ids.unlink()
        return insp

    def _item(self, insp, result):
        return self.env['general.self.inspection.item'].create(
            {'inspection_id': insp.id, 'check_item': '題目', 'check_result': result})

    def _paper_defect(self, insp, record_type='contractor', **write):
        """照畫面的流程：檢查單按「建立缺失改善」→ 精靈選監造／營造 → 確認"""
        action = insp.action_create_defect_improvement()
        wizard = self.env[action['res_model']].with_context(**action['context']).create({'record_type': record_type})
        res = wizard.action_confirm()
        defect = self.env['general.defect.improvement'].browse(res['res_id'])
        if write:
            defect.write(write)
        return defect

    def _wizard(self, **vals):
        return self.env['self.inspection.stat.wizard'].create(dict({'project_id': self.project.id}, **vals))

    def _lines(self, wizard):
        action = wizard.action_show_table()
        lines = self.env[action['res_model']].search(action['domain'])
        return {line.code: line for line in lines}, lines

    # ------------------------------------------------------------------
    # 紙本檢查結果
    # ------------------------------------------------------------------
    def test_paper_result_sets_overall_without_items(self):
        """修前會失敗：沒有逐項勾選的紙本單，整體結果是空的"""
        insp = self._insp(self.t_rebar, date(2026, 12, 1), paper='pass')
        self.assertEqual((insp.overall_result, insp.has_defect), ('pass', False))
        insp.paper_result = 'fail'
        self.assertEqual((insp.overall_result, insp.has_defect, insp.defect_count), ('fail', True, 0))

    def test_paper_result_overrides_items(self):
        insp = self._insp(self.t_rebar, date(2026, 12, 1))
        self._item(insp, 'pass')
        self.assertEqual(insp.overall_result, 'pass')
        insp.paper_result = 'fail'
        self.assertEqual(insp.overall_result, 'fail')
        insp.paper_result = False   # 清掉紙本結果 → 回到逐項勾選
        self.assertEqual((insp.overall_result, insp.has_defect), ('pass', False))

    def test_scan_files_classified_like_attachments(self):
        insp = self._insp(self.t_rebar, date(2026, 12, 1), paper='pass')
        att = self.env['ir.attachment'].create({'name': '手寫表.pdf', 'raw': b'%PDF-1.4 test'})
        insp.write({'scan_attachment_ids': [Command.link(att.id)]})
        self.assertEqual((att.res_model, att.res_id), ('general.self.inspection', insp.id))
        self.assertEqual(att.supervision_project_id, self.project)

    def test_paper_fail_creates_defect_via_wizard(self):
        """修前會失敗：紙本不合格、沒有逐項缺失時按「建立缺失改善」會跳「所有缺失項目皆已建立缺失改善單」"""
        insp = self._insp(self.t_rebar, date(2026, 12, 3), paper='fail')
        insp.inspection_location = 'P3 橋墩'
        action = insp.action_create_defect_improvement()
        self.assertEqual(action['res_model'], 'create.defect.improvement.wizard')
        defect = self._paper_defect(insp, record_type='contractor')
        self.assertEqual((defect.self_inspection_id, defect.source_type, defect.record_type),
                         (insp, 'self_inspection', 'contractor'))
        self.assertEqual((defect.found_date, defect.defect_location, defect.self_inspection_item_id.id),
                         (date(2026, 12, 3), 'P3 橋墩', False))
        self.assertIn('紙本自主檢查表不合格', defect.defect_description)
        self.assertEqual(insp.defect_improvement_count, 1)

    def test_item_defects_still_come_from_items(self):
        insp = self._insp(self.t_rebar, date(2026, 12, 3), paper='fail')
        item = self._item(insp, 'defect')
        defect = self._paper_defect(insp)
        self.assertEqual(defect.self_inspection_item_id, item)

    def test_paper_fail_second_click_opens_existing(self):
        """審查 12-10 重現（修前會失敗）：紙本不合格每按一次「建立缺失改善」就多一張"""
        insp = self._insp(self.t_rebar, date(2026, 12, 3), paper='fail')
        first = self._paper_defect(insp)
        again = insp.action_create_defect_improvement()
        self.assertEqual((again['res_model'], again.get('res_id')), ('general.defect.improvement', first.id))
        self.assertEqual(len(insp.defect_improvement_ids), 1)

    def test_paper_fail_wizard_opened_twice_creates_one(self):
        insp = self._insp(self.t_rebar, date(2026, 12, 3), paper='fail')
        action = insp.action_create_defect_improvement()
        Wizard = self.env[action['res_model']].with_context(**action['context'])
        w1, w2 = Wizard.create({'record_type': 'contractor'}), Wizard.create({'record_type': 'contractor'})
        w1.action_confirm()
        w2.action_confirm()
        self.assertEqual(len(insp.defect_improvement_ids), 1)

    def test_paper_fail_after_item_defects_converted_adds_none(self):
        insp = self._insp(self.t_rebar, date(2026, 12, 3), paper='fail')
        self._item(insp, 'defect')
        from_item = self._paper_defect(insp)
        again = insp.action_create_defect_improvement()
        self.assertEqual(again.get('res_id'), from_item.id)
        self.assertEqual(len(insp.defect_improvement_ids), 1)

    def test_passed_paper_has_nothing_to_create(self):
        insp = self._insp(self.t_rebar, date(2026, 12, 3), paper='pass')
        with self.assertRaises(UserError):
            insp.action_create_defect_improvement()

    # ------------------------------------------------------------------
    # 統計表
    # ------------------------------------------------------------------
    def test_stat_table_counts_and_notes(self):
        self._insp(self.t_rebar, date(2026, 12, 1), paper='pass')
        conditional = self._insp(self.t_rebar, date(2026, 12, 2))
        self._item(conditional, 'pass')
        self._item(conditional, False)            # 有一題沒勾 → 條件合格
        self.assertEqual(conditional.overall_result, 'conditional_pass')
        fixed = self._insp(self.t_form, date(2026, 7, 4), paper='fail')
        self._paper_defect(fixed, improvement_date=date(2026, 7, 6))
        self._insp(self.t_form, date(2026, 7, 10), paper='fail')     # 沒開缺失單 → 改善中
        self._insp(self.t_form, date(2026, 7, 11))                   # 草稿、沒結果 → 不算
        self._insp(self.t_rebar, date(2026, 12, 5), paper='fail', project=self.other_project)  # 別的工程
        by_code, lines = self._lines(self._wizard())
        self.assertEqual(lines.mapped('code'), ['E-01', 'E-02'])     # 沒有檢查的類型不列
        rebar, form = by_code['E-01'], by_code['E-02']
        self.assertEqual((rebar.name, rebar.inspection_count, rebar.pass_count, rebar.fail_count),
                         ('鋼筋工程', 2, 2, 0))
        self.assertEqual(rebar.note, '含條件合格 1 次')
        self.assertEqual((form.inspection_count, form.pass_count, form.fail_count), (2, 0, 2))
        self.assertEqual(form.note, '不合格日期：07/04，改善完成日期：07/06；不合格日期：07/10，改善完成日期：改善中')

    def test_stat_improvement_pending_when_any_defect_open(self):
        insp = self._insp(self.t_form, date(2026, 7, 4), paper='fail')
        self._paper_defect(insp, improvement_date=date(2026, 7, 6))
        self.env['general.defect.improvement'].create({              # 第二張（從缺失改善清單手動加）還沒改善
            'project_id': self.project.id, 'self_inspection_id': insp.id, 'source_type': 'self_inspection',
            'found_date': date(2026, 7, 4), 'defect_description': '第二處不合格'})
        by_code, _lines = self._lines(self._wizard())
        self.assertIn('改善完成日期：改善中', by_code['E-02'].note)

    def test_stat_date_range(self):
        self._insp(self.t_rebar, date(2026, 11, 30), paper='pass')
        self._insp(self.t_rebar, date(2026, 12, 1), paper='fail')
        self._insp(self.t_rebar, date(2026, 12, 31), paper='pass')
        self._insp(self.t_rebar, date(2027, 1, 1), paper='pass')
        by_code, _lines = self._lines(self._wizard(date_from=date(2026, 12, 1), date_to=date(2026, 12, 31)))
        line = by_code['E-01']
        self.assertEqual((line.inspection_count, line.pass_count, line.fail_count), (2, 1, 1))

    def test_stat_regenerate_replaces_lines(self):
        self._insp(self.t_rebar, date(2026, 12, 1), paper='pass')
        wizard = self._wizard()
        _by, first = self._lines(wizard)
        self._insp(self.t_rebar, date(2026, 12, 2), paper='pass')
        _by, second = self._lines(wizard)
        self.assertFalse(first.exists())
        self.assertEqual(second.inspection_count, 2)

    def test_stat_empty_and_bad_period_raise(self):
        with self.assertRaises(UserError):
            self._wizard().action_show_table()
        self._insp(self.t_rebar, date(2026, 12, 1), paper='pass')
        with self.assertRaises(UserError):
            self._wizard(date_from=date(2026, 12, 2), date_to=date(2026, 12, 1)).action_show_table()

    def test_stat_chart_uses_same_lines(self):
        self._insp(self.t_rebar, date(2026, 12, 1), paper='pass')
        self._insp(self.t_rebar, date(2026, 12, 2))                  # 沒結果
        self._insp(self.t_rebar, date(2027, 1, 1), paper='fail')     # 區間外
        wizard = self._wizard(date_to=date(2026, 12, 31))
        action = wizard.action_show_chart()
        self.assertEqual((action['res_model'], action['views'][0][1]), ('self.inspection.stat.line', 'graph'))
        lines = self.env[action['res_model']].search(action['domain'])
        self.assertEqual([(l.code, l.inspection_count, l.fail_count) for l in lines], [('E-01', 1, 0)])
        self.assertEqual(wizard.action_show_table()['views'][0][1], 'list')
