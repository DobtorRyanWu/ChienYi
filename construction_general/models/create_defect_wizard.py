# -*- coding: utf-8 -*-

from odoo import models, fields, api, Command
from odoo.exceptions import UserError
from odoo.addons.construction_quality.models.general_self_inspection import PAPER_FAIL


class CreateDefectImprovementWizard(models.TransientModel):
    """
    建立缺失改善 Wizard

    設計說明：
    - 讓使用者在建立缺失改善前選擇記錄類型（監造 / 營造）
    - 由自主檢查的「建立缺失改善」按鈕觸發
    """
    _name = 'create.defect.improvement.wizard'
    _description = '建立缺失改善 - 選擇記錄類型'

    inspection_id = fields.Many2one(
        'general.self.inspection',
        string='自主檢查',
        required=True,
        ondelete='cascade')

    record_type = fields.Selection([
        ('supervision', '監造'),
        ('contractor', '營造'),
    ], string='記錄類型', required=True, default='supervision')

    item_ids = fields.Many2many(
        'general.self.inspection.item',
        relation='create_gen_defect_wiz_item_rel',
        column1='wizard_id', column2='item_id',
        string='缺失項目',
        help='要建立缺失改善的檢查項目；逐行建立時為單一項，整張批次時為全部未建立缺失項')

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        # 若未由 context 指定 item_ids（逐行建立），則自動帶入整張檢查的未建立缺失項
        if 'item_ids' in fields_list and not res.get('item_ids'):
            inspection_id = res.get('inspection_id') or self.env.context.get('default_inspection_id')
            if inspection_id:
                inspection = self.env['general.self.inspection'].browse(inspection_id)
                defect_items = inspection.checklist_ids.filtered(
                    lambda x: x.check_result == 'defect' and not x.defect_improvement_id)
                res['item_ids'] = [(6, 0, defect_items.ids)]
        return res

    def action_confirm(self):
        """確認並建立缺失改善單"""
        self.ensure_one()
        inspection = self.inspection_id

        # 只處理本 wizard 指定、仍為缺失且尚未建立改善的項目
        defect_items = self.item_ids.filtered(
            lambda x: x.check_result == 'defect' and not x.defect_improvement_id)

        if not defect_items and not self.item_ids and inspection.paper_result == PAPER_FAIL:
            # 紙本檢查表不合格（2026-12-10 淞源：手寫、掃描上傳，沒有逐項勾選）→ 依這張檢查建一張，
            # 打開給使用者補缺失內容；這張檢查已經有缺失單就打開既有的（精靈開兩次也不會多一張）
            if inspection.defect_improvement_ids:
                return self._open_improvements(inspection.defect_improvement_ids)
            return self._open_improvements(self._create_from_paper(inspection))

        if not defect_items:
            # 量測列（表尾「丈量___位置…□合格□不合格」）的不合格也算缺失，
            # 會讓 has_defect 為真；但缺失單要帶入「檢查項目名稱」當描述，
            # 量測列沒有項目名稱，故不從這裡建。訊息要說清楚，不要讓人以為壞掉。
            failed_measures = inspection.measure_line_ids.filtered(
                lambda m: m.result == 'fail')
            if failed_measures:
                raise UserError(
                    '這張檢查單的檢查項目沒有待建立的缺失，'
                    '但量測記錄有 %s 列不合格。\n'
                    '量測列沒有「檢查項目名稱」可以當缺失描述，'
                    '無法從這裡自動建立缺失改善單 —— 請直接到缺失改善新增一筆，'
                    '並於描述中註明是哪一列量測不合格。' % len(failed_measures))
            raise UserError('所有缺失項目皆已建立缺失改善單')

        created_improvements = self.env['general.defect.improvement']

        for item in defect_items:
            improvement = self.env['general.defect.improvement'].create({
                'project_id': inspection.project_id.id,
                'task_id': inspection.task_id.id if inspection.task_id else False,
                'source_type': 'self_inspection',
                'self_inspection_id': inspection.id,
                'self_inspection_item_id': item.id,
                'record_type': self.record_type,
                'check_type': 'construction',
                'defect_category': 'workmanship',
                'defect_location': inspection.inspection_location,
                'defect_description': f"[{item.check_item}] {item.actual_result or ''}",
                'discovery_user_id': inspection.inspector_id.id if inspection.inspector_id else self.env.uid,
                'found_date': inspection.inspection_date,
                # responsible_company_id 不再自動帶：自主檢查的承攬廠商已改為純文字
                # （一庫一公司下，原本的 res.company 永遠只能指向自己，沒有資訊量）
            })
            item.defect_improvement_id = improvement.id
            created_improvements |= improvement

        return self._open_improvements(created_improvements)

    def _create_from_paper(self, inspection):
        """紙本檢查表不合格：一張檢查建一張缺失單，描述先寫「[分項工程] 紙本自主檢查表不合格」"""
        return self.env['general.defect.improvement'].create({
            'project_id': inspection.project_id.id,
            'task_id': inspection.task_id.id if inspection.task_id else False,
            'source_type': 'self_inspection',
            'self_inspection_id': inspection.id,
            'record_type': self.record_type,
            'check_type': 'construction',
            'defect_category': 'workmanship',
            'defect_location': inspection.inspection_location,
            'defect_description': f'[{inspection.sub_project_name}] 紙本自主檢查表不合格',
            'discovery_user_id': inspection.inspector_id.id if inspection.inspector_id else self.env.uid,
            'found_date': inspection.inspection_date,
        })

    @staticmethod
    def _open_improvements(created_improvements):
        """返回建立的缺失改善單"""
        if len(created_improvements) == 1:
            return {
                'type': 'ir.actions.act_window',
                'name': '缺失改善',
                'res_model': 'general.defect.improvement',
                'view_mode': 'form',
                'res_id': created_improvements.id,
            }
        else:
            return {
                'type': 'ir.actions.act_window',
                'name': '已建立的缺失改善',
                'res_model': 'general.defect.improvement',
                'view_mode': 'list,form',
                'domain': [('id', 'in', created_improvements.ids)],
            }
