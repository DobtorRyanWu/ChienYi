# -*- coding: utf-8 -*-
import re
import logging
from odoo import models, fields, api, Command
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


class ContractChangeWizardLine(models.TransientModel):
    """契約變更精靈明細"""
    _name = 'contract.change.wizard.line'
    _description = '契約變更精靈明細'
    _order = 'sequence, id'
    _rec_name = 'item_name'   # 供 parent_line_id 等 M2O 以工項名稱顯示/搜尋

    wizard_id = fields.Many2one(
        'contract.change.wizard',
        required=True,
        ondelete='cascade')

    sequence = fields.Integer(
        string='序號',
        default=10)

    # === 工項關聯 ===
    task_id = fields.Many2one(
        'project.task',
        string='原工項',
        help='修改/刪除時選擇既有工項')

    # 🔴 domain 一定要含 project_id：原本只有 `[('is_summary_item','=',True)]`，
    #    會列出**資料庫裡所有工程**的彙總項（含 Odoo demo 的 Training / Meeting），
    #    選到別案的工項就把本變更掛到別的工程的工項樹上。
    parent_task_id = fields.Many2one(
        'project.task',
        string='父工項(原契約已有的彙總項)',
        domain="[('supervision_project_id', '=', project_id),"
               " ('is_summary_item', '=', True), ('active', '=', True)]",
        help='新增時選擇父工項（限本工程的既有彙總項）')

    parent_task_path = fields.Char(
        string='父工項路徑',
        related='parent_task_id.full_item_path',
        readonly=True)

    is_new_group = fields.Boolean(
        string='新增彙總群組',
        help='勾選表示本列是「新增的彙總群組（容器）」，本身無數量單價，'
             '供其他新增子項以此為父。')

    # 預備單價項目：預約式議價新增的單價項目（數量 1、單價議價），
    # 進得了契約工項表、通報單與估驗都選得到，但不推高契約金額。
    exclude_from_contract_amount = fields.Boolean(
        string='預備單價項目（不計入契約金額）',
        help='勾選後本工項不計入父彙總項加總，也不計入工程的契約金額；\n'
             '但仍是正式契約工項，通報單與估驗計價皆可選用。')

    parent_line_id = fields.Many2one(
        'contract.change.wizard.line',
        string='父工項(本次新增)',
        domain="[('wizard_id', '=', wizard_id), ('change_type', '=', 'add'), ('is_new_group', '=', True), ('id', '!=', id)]",
        ondelete='cascade',
        help='當父項是「本次變更新增的彙總群組」（尚未存在 task）時，'
             '指向同一精靈內已勾選「新增彙總群組」的列。')

    # 父項類型：取代原本的 parent_ref（fields.Reference）——
    # Reference 沒有 domain（見 contract_change_order_line.py 的說明），
    # 而且它的 selection 只能列「模型」，塞不進「無父項」這種語意值。
    parent_kind = fields.Selection([
        ('existing', '原契約已有的彙總項'),
        ('new_group', '本次變更新增的彙總項'),
        ('top_level', '無父項（頂層項次）'),
    ], string='父項類型',
        compute='_compute_parent_kind',
        inverse='_inverse_parent_kind',
        store=True, readonly=False,
        help='原契約已有的彙總項：掛在既有工項樹底下。\n'
             '本次變更新增的彙總項：掛在本次變更新建的群組底下。\n'
             '無父項（頂層項次）：與「壹 發包工程費」同層，'
             '**會直接計入契約金額**（除非同時勾「不計入契約金額」）。')

    @api.depends('parent_task_id', 'parent_line_id')
    def _compute_parent_kind(self):
        """有父項時由父項欄位推導；兩者皆空時**不覆寫**使用者選的 top_level。"""
        for line in self:
            if line.parent_line_id:
                line.parent_kind = 'new_group'
            elif line.parent_task_id:
                line.parent_kind = 'existing'
            elif line.parent_kind != 'top_level':
                line.parent_kind = False

    def _inverse_parent_kind(self):
        """選了「無父項」就把兩個父項欄清掉；換類型時清掉不相干的那一個。"""
        for line in self:
            if line.parent_kind == 'top_level':
                line.parent_task_id = False
                line.parent_line_id = False
            elif line.parent_kind == 'existing':
                line.parent_line_id = False
            elif line.parent_kind == 'new_group':
                line.parent_task_id = False

    project_id = fields.Many2one(
        'project.project',
        string='所屬工程',
        related='wizard_id.project_id',
        readonly=True)

    # === 工項資訊 ===
    item_no = fields.Char(
        string='工項編號')

    item_name = fields.Char(
        string='工項名稱')

    ref_item_code = fields.Char(
        string='參考工項代碼')

    display_item_name = fields.Char(
        string='工項名稱',
        compute='_compute_display_item_name',
        store=False)

    # === 變更類型 ===
    change_type = fields.Selection([
        ('add', '新增'),
        ('modify', '修改'),
        ('zero_out', '歸零'),
        ('delete', '刪除'),
    ], string='變更類型')

    is_summary_item = fields.Boolean(
        string='彙總項目',
        compute='_compute_is_summary_item',
        store=False,
        help='是否為彙總項目（有子工項）；彙總項不可直接修改，由子項自動累加')

    @api.depends('task_id', 'task_id.child_ids')
    def _compute_is_summary_item(self):
        for line in self:
            line.is_summary_item = bool(line.task_id and line.task_id.child_ids)

    is_tax_misc_item = fields.Boolean(
        string='稅什費工項',
        compute='_compute_is_tax_misc_item',
        store=False,
        help='是否為稅什費工項；金額由比例自動計算，不使用 qty × price')

    @api.depends('task_id', 'task_id.tax_misc_rate')
    def _compute_is_tax_misc_item(self):
        for line in self:
            line.is_tax_misc_item = bool(line.task_id and line.task_id.tax_misc_rate)

    is_lump_sum_item = fields.Boolean(
        string='整包費用項',
        compute='_compute_is_lump_sum_item',
        store=False,
        help='整包費用項：金額直接填「新金額」，不經數量 × 單價')

    @api.depends('task_id', 'task_id.is_lump_sum')
    def _compute_is_lump_sum_item(self):
        for line in self:
            line.is_lump_sum_item = bool(line.task_id and line.task_id.is_lump_sum)

    # change_type='add' 的列沒有 task_id，上面那個 compute 讀不到，故另設可勾欄位
    is_new_lump_sum = fields.Boolean(
        string='新增為整包費用項',
        default=False,
        help='本次新增的工項是整包費用項（單位「式」、只有整包金額、沒有單價）。\n'
             '勾選後改填「新金額」，建立出來的工項會帶「整包費用項」旗標。')

    is_lump_amount_item = fields.Boolean(
        string='以整包金額計',
        compute='_compute_is_lump_amount_item',
        store=False,
        help='本列金額直接填寫，不經「數量 × 單價」')

    @api.depends('is_lump_sum_item', 'is_new_lump_sum', 'change_type')
    def _compute_is_lump_amount_item(self):
        for line in self:
            if line.change_type == 'add':
                line.is_lump_amount_item = line.is_new_lump_sum
            else:
                line.is_lump_amount_item = line.is_lump_sum_item


    # === 數量單價 ===
    unit = fields.Char(string='單位')

    original_qty = fields.Float(
        string='原數量',
        digits=(16, 4),
        compute='_compute_original_values',
        store=True)

    original_unit_price = fields.Float(
        string='原單價',
        digits=(16, 2),
        compute='_compute_original_values',
        store=True)

    original_amount = fields.Float(
        string='原金額',
        digits=(16, 2),
        compute='_compute_amounts',
        store=True)

    new_qty = fields.Float(
        string='新數量',
        digits=(16, 4))

    new_unit_price = fields.Float(
        string='新單價',
        digits=(16, 2))

    # 整包費用項沒有單價，金額變化沒辦法用「數量 × 單價」表達 —— 開放直接填。
    # compute + store + readonly=False：一旦被明確寫入就不再重算
    # （與 payment_estimate.estimate_amount 同一套慣例）。
    new_amount = fields.Float(
        string='新金額',
        digits=(16, 2),
        compute='_compute_amounts',
        store=True, readonly=False)

    change_amount = fields.Float(
        string='金額增減',
        digits=(16, 2),
        compute='_compute_amounts',
        store=True)

    currency_id = fields.Many2one(
        'res.currency',
        related='wizard_id.currency_id',
        readonly=True)

    # === 計算方法 ===
    @api.depends('change_type', 'task_id', 'task_id.name', 'item_name')
    def _compute_display_item_name(self):
        """工項名稱：有 task_id 則從 task 取，否則用 item_name（新增行）"""
        for line in self:
            if line.task_id:
                line.display_item_name = line.task_id.name
            else:
                line.display_item_name = line.item_name or ''

    @api.depends('task_id', 'task_id.planned_qty', 'task_id.unit_price')
    def _compute_original_values(self):
        """從 task_id 自動帶入原數量與原單價，避免 form 儲存時 readonly 欄位被清空"""
        for line in self:
            if line.task_id:
                line.original_qty = line.task_id.planned_qty
                line.original_unit_price = line.task_id.unit_price
            else:
                line.original_qty = 0.0
                line.original_unit_price = 0.0

    @api.depends('original_qty', 'original_unit_price',
                 'new_qty', 'new_unit_price', 'change_type',
                 'task_id', 'task_id.planned_amount', 'task_id.child_ids',
                 'task_id.is_lump_sum',
                 'wizard_id.wizard_line_ids.new_qty',
                 'wizard_id.wizard_line_ids.new_unit_price',
                 'wizard_id.wizard_line_ids.change_type',
                 'wizard_id.wizard_line_ids.task_id',
                 'wizard_id.wizard_line_ids.parent_task_id',
                 'wizard_id.wizard_line_ids.parent_line_id',
                 'wizard_id.wizard_line_ids.exclude_from_contract_amount',
                 'is_new_lump_sum',
                 'task_id.exclude_from_contract_amount')
    def _compute_amounts(self):
        """計算金額
        原金額：有 task_id 者一律取 task.planned_amount
        新金額：
          - 分類項（task.child_ids 非空）：遞迴加總直接子節點 + 直屬新增工項
            （每層只彙總下一層，避免越層重複計算）
          - 葉節點：依 change_type 用 new_qty × new_unit_price 計算
        """
        # 建立每個 wizard 的查詢字典，避免重複遍歷 wizard_line_ids
        wizard_cache = {}  # wizard_id -> (lines_by_task_id, add_lines_by_parent)

        def get_wizard_data(wizard):
            wid = wizard.id
            if wid not in wizard_cache:
                lines_by_task_id = {}
                add_lines_by_parent = {}        # parent_task_id.id -> [add wl]（父為既有 task）
                add_lines_by_parent_line = {}   # parent_line_id.id -> [add wl]（父為本次新群組列）
                for wl in wizard.wizard_line_ids:
                    if wl.task_id:
                        lines_by_task_id[wl.task_id.id] = wl
                    if wl.change_type == 'add' and wl.parent_task_id:
                        add_lines_by_parent.setdefault(wl.parent_task_id.id, []).append(wl)
                    if wl.change_type == 'add' and wl.parent_line_id:
                        add_lines_by_parent_line.setdefault(wl.parent_line_id.id, []).append(wl)
                wizard_cache[wid] = (lines_by_task_id, add_lines_by_parent, add_lines_by_parent_line)
            return wizard_cache[wid]

        def compute_add_line_amount(add_wl, albp_line):
            """新增列金額：若為群組（有子新增列）→遞迴加總子項；否則 qty×price。
            預備單價項目（exclude_from_contract_amount）不計入父項，回 0。"""
            if add_wl.exclude_from_contract_amount:
                return 0.0
            children = albp_line.get(add_wl.id, [])
            if children:
                return sum(compute_add_line_amount(c, albp_line) for c in children)
            return (add_wl.new_qty or 0.0) * (add_wl.new_unit_price or 0.0)

        def compute_task_amount(task, lines_by_task_id, albp, albp_line):
            """遞迴計算 task 的變更後金額（直接子節點加總，避免越層彙總）。
            排除規則與 project_task._compute_planned_amount 一致：
            預備單價項目不計入父彙總項，也不計入稅什費的分母。"""
            if task.exclude_from_contract_amount:
                return 0.0
            if task.child_ids:
                # 分類項：加總直接子節點
                total = sum(
                    compute_task_amount(c, lines_by_task_id, albp, albp_line)
                    for c in task.child_ids)
                # 加上直屬此分類的新增工項（含「新增彙總群組」→遞迴其子項）
                for add_wl in albp.get(task.id, []):
                    total += compute_add_line_amount(add_wl, albp_line)
                return total
            elif task.tax_misc_rate and task.parent_id:
                # 稅什費：比例 × 同層前置項目加總
                rate = task.tax_misc_rate / 100.0
                siblings = task.parent_id.child_ids.sorted('sequence')
                preceding_sum = sum(
                    compute_task_amount(s, lines_by_task_id, albp, albp_line)
                    for s in siblings
                    if s.sequence < task.sequence
                )
                return round(preceding_sum * rate, 2)
            elif task.is_lump_sum:
                # 整包費用項：金額直接由手填的「新金額」提供，不經數量 × 單價。
                # 未設變更類型（本次不動這一項）→ 沿用原契約金額。
                wl = lines_by_task_id.get(task.id)
                if wl and wl.change_type == 'modify':
                    return round(wl.new_amount or 0.0, 2)
                elif wl and wl.change_type in ('zero_out', 'delete'):
                    return 0.0
                return task.planned_amount or 0.0
            else:
                # 一般葉節點：依 wizard line 的 change_type 計算
                wl = lines_by_task_id.get(task.id)
                if wl:
                    if wl.change_type in ('modify', 'add'):
                        return (wl.new_qty or 0.0) * (wl.new_unit_price or 0.0)
                    elif wl.change_type in ('zero_out', 'delete'):
                        return 0.0
                    # 未變更：沿用原始金額
                    return task.planned_amount or 0.0
                return task.planned_amount or 0.0

        for line in self:
            # --- 原金額：統一從 task.planned_amount 取得 ---
            if line.task_id:
                line.original_amount = line.task_id.planned_amount
            else:
                # 新增工項（change_type='add'，無 task_id）
                line.original_amount = 0.0

            # --- 新金額 ---
            if line.task_id and line.task_id.child_ids:
                # 分類項：遞迴加總（直接子節點 + 直屬新增工項）
                lines_by_task_id, albp, albp_line = get_wizard_data(line.wizard_id)
                new_total = compute_task_amount(line.task_id, lines_by_task_id, albp, albp_line)
                _logger.info('[_compute_amounts] %s new_amount=%.2f', line.task_id.name, new_total)
                line.new_amount = new_total
                line.change_amount = new_total - line.original_amount
            elif line.task_id and line.task_id.tax_misc_rate:
                # 稅什費：比例 × 同層前置項目加總（非 qty × price）
                lines_by_task_id, albp, albp_line = get_wizard_data(line.wizard_id)
                new_total = compute_task_amount(line.task_id, lines_by_task_id, albp, albp_line)
                line.new_amount = new_total
                line.change_amount = new_total - line.original_amount
            else:
                # 葉節點或新增工項：依 change_type 計算
                if line.change_type in ('delete', 'zero_out'):
                    line.new_amount = 0.0
                    line.change_amount = -line.original_amount
                elif line.change_type == 'add':
                    # 新增群組（被子新增列以 parent_line_id 指向）→ 金額=子項加總
                    _, _, albp_line = get_wizard_data(line.wizard_id)
                    children = albp_line.get(line.id, [])
                    if children:
                        line.new_amount = sum(
                            compute_add_line_amount(c, albp_line) for c in children)
                    elif line.is_new_lump_sum:
                        # 新增的整包費用項：金額直接手填，不經數量 × 單價
                        line.new_amount = line.new_amount or 0.0
                    else:
                        line.new_amount = (line.new_qty or 0.0) * (line.new_unit_price or 0.0)
                    line.change_amount = line.new_amount
                elif line.change_type == 'modify':
                    if line.task_id and (line.task_id.is_lump_sum
                                         or line.task_id.tax_misc_rate):
                        # 整包費用項：手填值，不覆寫（欄位是 readonly=False 的
                        # store compute，讀回來的是資料庫現值）
                        line.new_amount = line.new_amount or 0.0
                    else:
                        line.new_amount = (line.new_qty or 0.0) * (line.new_unit_price or 0.0)
                    line.change_amount = line.new_amount - line.original_amount
                else:
                    # 未設變更類型：新金額 = 原金額，變更金額為 0
                    line.new_amount = line.original_amount
                    line.change_amount = 0.0

    # === Onchange ===
    @api.onchange('task_id')
    def _onchange_task_id(self):
        """選擇原工項時，自動填入資訊"""
        if self.task_id:
            # 使用 display_item_no（葉節點編號），避免存入完整路徑如 "1.1.7"
            self.item_no = self.task_id.display_item_no or self.task_id.item_no
            self.item_name = self.task_id.name
            self.unit = self.task_id.unit
            # original_qty / original_unit_price 由 _compute_original_values 自動計算

            if self.change_type == 'modify':
                self.new_qty = self.task_id.planned_qty
                self.new_unit_price = self.task_id.unit_price

    @api.onchange('change_type')
    def _onchange_change_type(self):
        """變更類型改變時的處理"""
        if self.change_type == 'add':
            self.task_id = False
            # original_qty / original_unit_price 由 _compute_original_values 自動設為 0
        elif self.change_type == 'modify' and self.task_id:
            self.new_qty = self.original_qty
            self.new_unit_price = self.original_unit_price
            if self.task_id.is_lump_sum:
                # 整包費用項沒有單價，預設帶 0 會讓新金額變 0、金額增減顯示成
                # -全額。預設帶原本的整包金額，使用者只要改成變更後的數字。
                self.new_unit_price = 0.0
                self.new_amount = round(self.task_id.planned_amount or 0.0, 2)
        elif self.change_type in ('delete', 'zero_out'):
            self.new_qty = 0.0
            self.new_unit_price = 0.0
        elif not self.change_type:
            self.new_qty = 0.0
            self.new_unit_price = 0.0

    @api.onchange('parent_task_id')
    def _onchange_parent_task_id(self):
        """選擇父工項時自動填入單位並產生工項編號"""
        if self.change_type == 'add':
            if self.parent_task_id and self.parent_task_id.unit:
                self.unit = self.parent_task_id.unit
            self.item_no = self._generate_next_item_no()

    @api.onchange('parent_line_id')
    def _onchange_parent_line_id(self):
        """選擇「本次新增群組」為父時，依群組層級重算工項編號（修正選後編號未更新）。"""
        if self.change_type == 'add' and self.parent_line_id:
            self.item_no = self._generate_next_item_no()

    def _generate_next_item_no(self):
        """產生下一個工項編號（資料驅動：呼叫 project.task._gen_item_no，依該專案現有
        同層編號格式骨架產生，不寫死層級格式）。支援父為既有彙總項或本次新增群組。"""
        if not self.wizard_id.project_id:
            return ''
        Task = self.env['project.task']
        sid = self.wizard_id.project_id.id

        if self.parent_line_id:
            # 父為「本次新增的群組」（尚非 task）：層級 = 群組層級 + 1
            grp = self.parent_line_id
            grp_level = (grp.parent_task_id.item_level + 1) if grp.parent_task_id else 0
            target_level = grp_level + 1
            sibs = self.wizard_id.wizard_line_ids.filtered(
                lambda l: l.change_type == 'add'
                and l.parent_line_id.id == grp.id
                and l.item_no and l.id != self._origin.id)
            sibling_nos = list(sibs.mapped('item_no'))
            parent_item_no = grp.item_no or ''
        else:
            pt = self.parent_task_id
            target_level = (pt.item_level + 1) if pt else 0
            pid = pt.id if pt else False
            existing = Task.search([
                ('supervision_project_id', '=', sid),
                ('parent_id', '=', pid), ('active', '=', True)])
            wiz_sibs = self.wizard_id.wizard_line_ids.filtered(
                lambda l: l.change_type == 'add'
                and (l.parent_task_id.id or False) == pid
                and l.item_no and l.id != self._origin.id)
            sibling_nos = list(existing.mapped('display_item_no')) + list(wiz_sibs.mapped('item_no'))
            parent_item_no = (pt.item_no or '') if pt else ''

        level_nos = Task.search([
            ('supervision_project_id', '=', sid),
            ('item_level', '=', target_level), ('active', '=', True)]).mapped('display_item_no')
        return Task._gen_item_no(sibling_nos, list(level_nos), parent_item_no)

    def _parse_item_no(self, item_no):
        if not item_no:
            return 0
        # 若含點號（如 "1.1.7"）取末段，避免解析錯誤
        if '.' in item_no:
            item_no = item_no.split('.')[-1]
        upper = {'壹': 1, '貳': 2, '參': 3, '肆': 4, '伍': 5,
                 '陸': 6, '柒': 7, '捌': 8, '玖': 9, '拾': 10}
        lower = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5,
                 '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}
        if item_no in upper:
            return upper[item_no]
        if item_no in lower:
            return lower[item_no]
        if '拾' in item_no or '十' in item_no:
            parts = item_no.replace('拾', '|').replace('十', '|').split('|')
            if len(parts) == 2:
                t, o = parts
                tens = upper.get(t, lower.get(t, 1 if not t else 0))
                ones = upper.get(o, lower.get(o, 0))
                return tens * 10 + ones
        m = re.search(r'\d+', item_no)
        return int(m.group()) if m else 0

    def _number_to_label(self, num, level):
        # 與 contract_change_order_line._number_to_chinese 保持一致（0-indexed）
        if level == 0:
            u = ['', '壹', '貳', '參', '肆', '伍', '陸', '柒', '捌', '玖', '拾']
            if num <= 10:
                return u[num]
            t, o = num // 10, num % 10
            return u[min(t, 10)] + '拾' + (u[o] if o else '')
        elif level == 1:
            l = ['', '一', '二', '三', '四', '五', '六', '七', '八', '九', '十']
            if num <= 10:
                return l[num]
            t, o = num // 10, num % 10
            return l[min(t, 10)] + '十' + (l[o] if o else '')
        else:
            return str(num)

    @api.constrains('change_type', 'item_no', 'parent_task_id', 'parent_line_id')
    def _check_item_no_unique(self):
        """新增工項時檢查工項編號不可重複（判重範圍＝同一父項；父項以
        parent_task_id「與」parent_line_id 共同界定，故不同新群組下可各自 1、2…）"""
        for line in self:
            if line.change_type != 'add' or not line.item_no:
                continue
            pid = line.parent_task_id.id if line.parent_task_id else False
            plid = line.parent_line_id.id if line.parent_line_id else False
            # 父為「本次新增群組」(parent_line_id)時，該群組尚非 task，不與既有 task 比對
            if not plid:
                dup_task = self.env['project.task'].search([
                    ('supervision_project_id', '=', line.wizard_id.project_id.id),
                    ('parent_id', '=', pid),
                    ('item_no', '=', line.item_no),
                    ('active', '=', True),
                ], limit=1)
                if dup_task:
                    raise ValidationError(
                        f'工項編號 [{line.item_no}] 在父工項下已存在（{dup_task.name}），請修改工項編號！')
            dup_line = line.wizard_id.wizard_line_ids.filtered(
                lambda l: l.id != line.id
                and l.change_type == 'add'
                and l.item_no == line.item_no
                and (l.parent_task_id.id or False) == pid
                and (l.parent_line_id.id or False) == plid
            )
            if dup_line:
                raise ValidationError(
                    f'工項編號 [{line.item_no}] 在本次新增清單中已存在，請修改工項編號！')

    # === 建立時自動定位到正確位置 ===
    @api.model
    def create(self, vals):
        record = super().create(vals)
        if record.change_type == 'add' and record.wizard_id:
            record._position_after_parent()
            record.wizard_id._resequence_wizard_lines()
        return record

    def _position_after_parent(self):
        """將新增工項放到父工項子樹的最後一行之後"""
        wizard = self.wizard_id
        parent = self.parent_task_id

        siblings = wizard.wizard_line_ids.filtered(
            lambda l: l.id != self.id
        ).sorted(lambda l: (l.sequence, l.id))

        last_seq = 0
        if parent:
            # 先找父工項自身的 sequence 作為下界
            for line in siblings:
                if line.task_id and line.task_id.id == parent.id:
                    last_seq = line.sequence
                    break
            # 再找所有屬於 parent 子樹的 lines
            for line in siblings:
                if self._is_in_subtree(line, parent):
                    last_seq = max(last_seq, line.sequence)
        else:
            # 頂層新工項放到所有 lines 最後
            last_seq = max((l.sequence for l in siblings), default=0)

        self.sequence = last_seq + 5

    def _is_in_subtree(self, line, parent_task):
        """判斷 wizard line 是否屬於 parent_task 的子孫"""
        if line.task_id:
            t = line.task_id
            while t.parent_id:
                if t.parent_id.id == parent_task.id:
                    return True
                t = t.parent_id
            return False
        elif line.change_type == 'add' and line.parent_task_id:
            p = line.parent_task_id
            while p:
                if p.id == parent_task.id:
                    return True
                p = p.parent_id
        return False


class ContractChangeWizard(models.TransientModel):
    """契約變更精靈 - 匯入工程案件並管理變更明細"""
    _name = 'contract.change.wizard'
    _description = '匯入工程案件精靈'

    @api.depends()
    def _compute_display_name(self):
        """精靈沒有名稱欄位，麵包屑改顯示模型描述（含尚未存檔的 NewId）"""
        for rec in self:
            rec.display_name = rec._description

    change_order_id = fields.Many2one(
        'contract.change.order',
        string='契約變更單',
        readonly=True)

    project_id = fields.Many2one(
        'project.project',
        string='所屬工程',
        domain="[('state', 'in', ['construction', 'completion', 'acceptance'])]",
        help='選擇要匯入的工程案件')

    wizard_line_ids = fields.One2many(
        'contract.change.wizard.line',
        'wizard_id',
        string='工項列表')

    # 「比例項設定」頁籤：直接掛 project.task，不另做一份 wizard line。
    # 比例（tax_misc_rate）與比例基數（rate_base_task_ids）本來就是工項自己的
    # 計算組態，不是某一次變更的量價 —— 檔案匯入精靈也是直接寫 task.tax_misc_rate
    # （contract_change_file_import_wizard:1562），行為一致。
    #
    # ⚠️ 刻意用 project.task 而不是再開一個 contract.change.wizard.line 的
    # One2many：同一批 wizard line 同時掛在兩個 x2many 欄位上，在其中一邊編輯時
    # 另一邊的快取會不同步。掛不同 model 就沒有這個問題。
    rate_task_ids = fields.Many2many(
        'project.task',
        'contract_change_wizard_rate_task_rel', 'wizard_id', 'task_id',
        string='比例項工項',
        help='以「比例 × 基數」計算金額的工項，以及整包費用項')

    # === 單價調整比例 ===
    adjust_rate = fields.Float(
        string='單價調整比例 (%)',
        default=100.0,
        help='統一調整所有工項的單價。\n'
             '計算方式：新單價 = 原單價 × 比例%\n'
             '範例：輸入 80 表示原單價打八折，輸入 120 表示加價兩成')

    # === 稅什費設定 ===
    tax_misc_rate = fields.Float(
        string='稅什費比例 (%)',
        digits=(12, 8),
        help='稅什費的計算比例（%）。\n'
             '計算公式：稅什費金額 = 同層前置分類複價新合計 × 比例%\n'
             '此值由匯入 XLSX 時自動帶入。')

    # === 發包工程費調整（案例一：工項完全不動、只調整契約總額）===
    lump_adjust_amount = fields.Monetary(
        string='發包工程費調整金額',
        currency_field='currency_id',
        help='工項不動、只調整契約總額時填此欄（正數追加、負數追減）。\n'
             '對應變更設計詳細表「壹 發包工程費」那一列的追加/追減。\n'
             '只填此欄、完全不動工項也可以按「確認並儲存變更明細」。')

    lump_adjust_reason = fields.Char(
        string='調整說明',
        help='例如「業主追加預算」「上限金額由 12,580,000 提高為 16,580,000」')

    # === 統計欄位 ===
    modify_count = fields.Integer(
        string='修改項數',
        compute='_compute_statistics')

    zero_out_count = fields.Integer(
        string='歸零項數',
        compute='_compute_statistics')

    delete_count = fields.Integer(
        string='刪除項數',
        compute='_compute_statistics')

    add_count = fields.Integer(
        string='新增項數',
        compute='_compute_statistics')

    total_change_amount = fields.Float(
        string='總變更金額',
        digits=(16, 2),
        compute='_compute_statistics')

    currency_id = fields.Many2one(
        'res.currency',
        related='change_order_id.currency_id',
        readonly=True)

    reconciliation_report = fields.Text(
        string='金額核對報告', readonly=True)
    show_reconciliation_report = fields.Boolean(
        string='顯示核對報告', default=False)

    # === 新增頂層項次的確認 ===
    # 新增一個「與壹 發包工程費同層」的工項會直接墊高契約金額（契約金額 ＝ Σ 頂層工項）。
    # 這是整個系統裡最有後果的一個數字，所以要使用者明確按一下確認 ——
    # 但**只在真的會改變金額時問**（有勾「不計入契約金額」就無害，不打擾）。
    top_level_add_info = fields.Text(
        string='新增頂層項次的影響',
        compute='_compute_top_level_add_info')
    has_top_level_add = fields.Boolean(
        compute='_compute_top_level_add_info')
    confirm_top_level = fields.Boolean(
        string='我確認：要新增上列頂層項次，並讓它計入契約金額')

    @api.depends('wizard_line_ids.parent_kind', 'wizard_line_ids.change_type',
                 'wizard_line_ids.new_amount',
                 'wizard_line_ids.exclude_from_contract_amount',
                 'project_id', 'project_id.project_type')
    def _compute_top_level_add_info(self):
        for wiz in self:
            lines = wiz.wizard_line_ids.filtered(
                lambda l: l.change_type == 'add'
                and l.parent_kind == 'top_level'
                and not l.exclude_from_contract_amount)
            if not lines:
                wiz.has_top_level_add = False
                wiz.top_level_add_info = False
                continue
            rows = '\n'.join(
                '・%s %s：%s'
                % (l.item_no or '', l.item_name or '', '{:,.2f}'.format(l.new_amount or 0.0))
                for l in lines)
            if wiz.project_id.project_type == 'reservation':
                # R5（18.0.2.9.0）：預約式的本次變更金額只算「發包工程費調整金額」，
                # 新增的工項不影響契約金額 → 不用確認，只說明。
                wiz.has_top_level_add = False
                wiz.top_level_add_info = (
                    '{rows}\n\n預約式工項不影響契約金額：上列頂層項次照樣新增，'
                    '但契約金額只隨「發包工程費調整金額」變動。'.format(rows=rows))
                continue
            wiz.has_top_level_add = True
            # 一般式：還沒套用的變更單，變更前＝工程現在的契約金額（R4、S4）
            before = wiz.project_id.contract_amount or 0.0
            delta = sum(l.new_amount or 0.0 for l in lines)
            # 泛泛地問「確定嗎」沒有意義，把後果寫成數字才有。
            # ⚠️ `%` 格式化不支援 `%+,.2f`（千分位是 str.format 的語法），
            # 全部走 str.format 才不會在 compute 裡炸掉。
            wiz.top_level_add_info = (
                '{rows}\n\n契約金額將由 {before:,.2f} 變成 {after:,.2f}（{delta:+,.2f}）。'
                .format(rows=rows, before=before, after=before + delta, delta=delta))

    # === 計算統計 ===
    @api.depends('wizard_line_ids.change_type',
                 'wizard_line_ids.change_amount')
    def _compute_statistics(self):
        """計算統計資訊"""
        for wizard in self:
            lines_with_change = wizard.wizard_line_ids.filtered('change_type')
            wizard.modify_count = len(
                lines_with_change.filtered(lambda l: l.change_type == 'modify'))
            wizard.zero_out_count = len(
                lines_with_change.filtered(lambda l: l.change_type == 'zero_out'))
            wizard.delete_count = len(
                lines_with_change.filtered(lambda l: l.change_type == 'delete'))
            wizard.add_count = len(
                lines_with_change.filtered(lambda l: l.change_type == 'add'))
            wizard.total_change_amount = sum(
                lines_with_change.mapped('change_amount'))

    def action_close_reconciliation(self):
        self.show_reconciliation_report = False

    def action_open_reconciliation(self):
        self.show_reconciliation_report = True

    # === 核心：選擇工程後自動載入工項 ===
    @api.onchange('project_id')
    def _onchange_project_id(self):
        """選擇工程後，自動載入所有契約工項"""
        if not self.project_id:
            self.wizard_line_ids = [Command.clear()]
            self.rate_task_ids = [Command.clear()]
            return

        # 搜尋該工程的所有工項
        tasks = self.env['project.task'].search([
            ('supervision_project_id', '=', self.project_id.id),
            ('active', '=', True),
        ], order='sequence, item_no')

        lines = [Command.clear()]
        seq = 10
        for task in tasks:
            lines.append(Command.create({
                'sequence': seq,
                'task_id': task.id,
                'parent_task_id': task.parent_id.id if task.parent_id else False,
                'item_no': task.display_item_no or task.item_no,
                'item_name': task.name,
                'unit': task.unit or '',
                # original_qty / original_unit_price 由 _compute_original_values 自動帶入
                'new_qty': task.planned_qty or 0.0,
                'new_unit_price': task.unit_price or 0.0,
                # 整包費用項：金額不經數量 × 單價，預先帶原契約金額當基礎值
                'new_amount': (round(task.planned_amount or 0.0, 2)
                               if task.is_lump_sum else 0.0),
                'exclude_from_contract_amount': task.exclude_from_contract_amount,
            }))
            seq += 10
        self.wizard_line_ids = lines

        # 重設調整比例
        self.adjust_rate = 100.0

        # 「比例項設定」頁籤：金額不是由「數量 × 單價」決定的葉節點 ——
        # 有計算比例者（稅什費、自主品管費…）與整包費用項。彙總項不列入。
        self.rate_task_ids = [Command.set(tasks.filtered(
            lambda t: not t.child_ids and (t.tax_misc_rate or t.is_lump_sum)
        ).ids)]

        # 帶入稅什費比例（從工項的 tax_misc_rate 欄位讀取）
        tax_task = tasks.filtered(lambda t: '稅什費' in (t.name or ''))
        self.tax_misc_rate = tax_task[0].tax_misc_rate if tax_task else 0.0

        # 帶入變更單上已填的發包工程費調整（重開精靈時不遺失）
        if self.change_order_id:
            self.lump_adjust_amount = self.change_order_id.lump_adjust_amount
            self.lump_adjust_reason = self.change_order_id.lump_adjust_reason

    # === 套用比例調整 ===
    def action_apply_rate(self):
        """一次調整所有工項：新單價 = 原單價 × (比例 / 100)"""
        self.ensure_one()
        if self.adjust_rate <= 0:
            raise UserError('調整比例必須大於 0！')

        rate = self.adjust_rate / 100  # 例如 80 → 0.8
        for line in self.wizard_line_ids:
            if line.task_id:  # 只調整既有工項（非新增）
                line.change_type = 'modify'
                line.new_unit_price = line.original_unit_price * rate

        return False

    # === 從檔案匯入變更 ===
    def action_open_file_import_wizard(self):
        """開啟契約變更檔案匯入精靈（XLSX / XML）"""
        self.ensure_one()
        if not self.project_id:
            raise UserError('請先選擇工程案件後再使用檔案匯入功能')
        return {
            'type': 'ir.actions.act_window',
            'name': '從檔案匯入契約變更',
            'res_model': 'contract.change.file.import.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_wizard_id': self.id,
            },
        }

    # === 新增工項行（開啟 wizard.line form dialog） ===
    def action_add_new_line(self):
        """開啟新增工項對話框"""
        self.ensure_one()
        if not self.project_id:
            raise UserError('請先選擇所屬工程！')
        max_seq = max(self.wizard_line_ids.mapped('sequence') or [0])
        return {
            'type': 'ir.actions.act_window',
            'name': '新增工項',
            'res_model': 'contract.change.wizard.line',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_wizard_id': self.id,
                'default_change_type': 'add',
                'default_sequence': max_seq + 10,
            },
        }

    # === 取消返回 ===
    def action_cancel(self):
        """取消並返回變更單"""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'contract.change.order',
            'res_id': self.change_order_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

    # === 確認儲存 ===
    def action_confirm(self):
        """確認並生成變更明細"""
        self.ensure_one()

        if not self.project_id:
            raise UserError('請先選擇所屬工程！')

        # 🔴 新增頂層項次且會計入契約金額 → 必須明確確認。
        # 權威放在這裡（Python），view 的勾選框只是 UX ——
        # 這個方法 RPC 也叫得到，只把檢查寫在畫面上等於沒寫。
        if self.has_top_level_add and not self.confirm_top_level:
            raise UserError(
                '本次變更要新增「頂層項次」（與「壹 發包工程費」同層），'
                '而且沒有勾「不計入契約金額」：\n\n%s\n\n'
                '若這是正確的，請勾選「我確認：要新增上列頂層項次，並讓它計入契約金額」後再送出。\n'
                '若這其實是來源檔表尾的「總計／總價／合計」列，'
                '請改把它勾成「不計入契約金額」，或直接刪掉那一列。'
                % (self.top_level_add_info or ''))

        # 有 change_type 的明細行（葉節點、新增工項）
        explicit_lines = self.wizard_line_ids.filtered('change_type')
        # 彙總項與稅什費自動納入：
        #   - 金額有實質變化者（不論層級）→ 反映本次變更；
        #   - H5：所有「頂層」彙總/稅什費項（item_level==0）即使未變更也必須納入，
        #     否則 _compute_amount_totals 以 Σ 頂層項計算的「變更前/後契約金額」會漏掉
        #     未變更群組的基底金額而短計。未變更的「子層」彙總項仍略過（不灌列）。
        auto_lines = self.wizard_line_ids.filtered(
            lambda l: not l.change_type
            and l.task_id
            and (l.is_summary_item or l.is_tax_misc_item)
            and (abs(l.change_amount) > 0.01 or l.task_id.item_level == 0)
        )
        lines_to_save = explicit_lines | auto_lines
        # 「純案例一」：工項完全不動、只調整發包工程費 → 沒有任何明細也要放行
        if not lines_to_save and not self.lump_adjust_amount:
            raise UserError(
                '沒有需要儲存的變更項目！\n'
                '若本次變更不動工項、只調整契約總額，'
                '請填寫上方的「發包工程費調整金額」。')

        # 1. 寫入 project_id 與契約資訊到變更單
        vals = {
            'project_id': self.project_id.id,
            'lump_adjust_amount': self.lump_adjust_amount,
            'lump_adjust_reason': self.lump_adjust_reason or False,
        }
        # 18.0.2.9.0：拿掉寫變更單 original_contract_amount 的那一段（那是計算欄位、寫不進去）。
        self.change_order_id.write(vals)

        # 2. 刪除原有的所有變更明細
        self.change_order_id.line_ids.unlink()

        # 3. 創建變更明細（拓樸順序：父群組先於子項，子項才能回填 parent_line_id）
        wl2ol = {}                       # wizard_line.id -> 已建 order.line
        pending = list(lines_to_save)
        guard = 0
        while pending:
            guard += 1
            if guard > 50:
                raise UserError('變更明細父子關係解析超過上限，疑有循環參照。')
            progressed = False
            still = []
            for line in pending:
                if line.change_type == 'add' and line.parent_line_id:
                    pol = wl2ol.get(line.parent_line_id.id)
                    if not pol:
                        still.append(line)      # 父群組明細尚未建立 → 下一輪
                        continue
                    ol = self._create_change_order_line(line, parent_order_line=pol)
                else:
                    ol = self._create_change_order_line(line)
                if ol:
                    wl2ol[line.id] = ol
                progressed = True
            pending = still
            if pending and not progressed:
                raise UserError(
                    '變更明細新增項找不到父群組（缺父或循環）：%s'
                    % '、'.join(l.item_name or '?' for l in pending))

        # 4. 把發包工程費調整金額疊到頂層彙總明細（發包工程費那一列）
        #    明細是剛剛重建的、還不含調整，所以這裡加一次正好。
        self.change_order_id._apply_lump_to_top_line(self.lump_adjust_amount)

        # 5. 跳轉回變更單表單
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'contract.change.order',
            'res_id': self.change_order_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def _create_change_order_line(self, wizard_line, parent_order_line=None):
        """根據 wizard line 創建變更明細記錄，回傳建立的 order.line。
        parent_order_line：父為「本次新增群組」時，已建立的父 order.line（用於 parent_line_id）。"""
        vals = {
            'change_order_id': self.change_order_id.id,
            'sequence': wizard_line.sequence,
            'change_type': wizard_line.change_type,
        }

        if not wizard_line.change_type and wizard_line.task_id:
            # 彙總項或稅什費（無 change_type）：以 qty=1, price=合計金額 記錄
            # 不設 change_type（留空，與精靈一致）
            task = wizard_line.task_id
            is_tax = wizard_line.is_tax_misc_item
            is_sum = wizard_line.is_summary_item

            # 稅什費：優先使用 xml_amount（XML 直接讀入的正確值）
            # 避免 planned_amount 因 XML 的 <Quantity>=0 而為 0 的問題
            if is_tax:
                original_total = round(task.xml_amount or task.planned_amount or 0.0, 2)
            else:
                original_total = round(task.planned_amount or 0.0, 2)

            vals.update({
                'task_id': task.id,
                'item_no': task.item_no or '',
                'item_name': task.name or '',
                'unit': task.unit or '',
                'parent_task_id': (wizard_line.parent_task_id.id
                                   if wizard_line.parent_task_id else False),
                'original_qty': 1.0,
                'original_unit_price': original_total,
                'new_qty': 1.0,
                'new_unit_price': round(wizard_line.new_amount or 0.0, 2),
                'is_summary_line': is_sum,
                'is_tax_misc_line': is_tax,
            })
            return self.env['contract.change.order.line'].create(vals)

        elif wizard_line.change_type == 'add':
            # 新增工項：從 wizard 取用戶手動輸入的值（單位先標準化，明細顯示一致）
            vals.update({
                'item_no': wizard_line.item_no,
                'item_name': wizard_line.item_name,
                'ref_item_code': wizard_line.ref_item_code or '',
                'unit': self.env['project.task']._normalize_unit_display(wizard_line.unit),
                'parent_task_id': wizard_line.parent_task_id.id if wizard_line.parent_task_id else False,
                'new_qty': wizard_line.new_qty,
                'new_unit_price': wizard_line.new_unit_price,
                'original_qty': 0.0,
                'original_unit_price': 0.0,
                'is_new_group': wizard_line.is_new_group,
                'exclude_from_contract_amount':
                    wizard_line.exclude_from_contract_amount,
                # 「無父項（頂層項次）」的裁決要帶到正式明細上 ——
                # order line 的約束就是靠它才放行（見 _check_add_fields）。
                # 有父項時 order line 的 create() 會自己補正確的值。
                'parent_kind': wizard_line.parent_kind or False,
            })
            if wizard_line.is_new_lump_sum:
                # 新增的整包費用項：金額走 new_amount，單價留 0；
                # _create_added_task 會據此建出帶 is_lump_sum 的工項
                vals.update({
                    'is_new_lump_sum': True,
                    'new_unit_price': 0.0,
                    'new_amount': round(wizard_line.new_amount or 0.0, 2),
                })
            # 父為「本次新增群組」：指向已建立的父 order.line（parent_line_id）
            if parent_order_line is not None:
                vals['parent_line_id'] = parent_order_line.id
        else:
            # 修改/刪除：直接從 task_id 讀取，不依賴 wizard 欄位（可能因 readonly 被清空）
            task = wizard_line.task_id
            vals.update({
                'task_id': task.id,
                'item_no': task.item_no or '',
                'item_name': task.name or '',
                'unit': task.unit or '',
                'parent_task_id': wizard_line.parent_task_id.id if wizard_line.parent_task_id else False,
                'original_qty': task.planned_qty or 0.0,
                'original_unit_price': task.unit_price or 0.0,
            })
            if task.is_lump_sum or task.tax_misc_rate:
                # 整包項／比例項的 unit_price 是 0（金額載體是 xml_amount 或
                # 「比例 × 基數」）。留 0 的話，明細列的「原金額」就只剩
                # 鏡射 task.planned_amount 一條路 —— 而套用變更正是去改
                # planned_amount，鏡子當場失真（原金額 = 新金額、追加 0）。
                # 比照上方彙總／稅什費列的慣例：qty=1 × 變更前契約金額。
                vals.update({
                    'original_qty': 1.0,
                    'original_unit_price': round(
                        task.planned_amount or task.xml_amount or 0.0, 2),
                })

            if wizard_line.change_type == 'modify':
                vals.update({
                    'new_qty': wizard_line.new_qty,
                    'new_unit_price': wizard_line.new_unit_price,
                })
                if task.is_lump_sum or task.tax_misc_rate:
                    # 整包費用項與比例項：金額載體是 new_amount，單價留 0。
                    # 整包項套用時寫回 task.xml_amount；比例項則什麼都不寫，
                    # 金額自然跟著基數重算（見 _apply_changes_to_tasks）。
                    vals.update({
                        'new_unit_price': 0.0,
                        'new_amount': round(wizard_line.new_amount or 0.0, 2),
                    })
            elif wizard_line.change_type in ('delete', 'zero_out'):
                vals.update({
                    'new_qty': 0.0,
                    'new_unit_price': 0.0,
                })

        ol = self.env['contract.change.order.line'].create(vals)

        # H4：不在草稿確認階段封存 project.task（原本 delete 型別在此就 active=False，
        # 繞過 提送→審查→核定→套用，且駁回不復原）。封存改由變更單 action_apply →
        # _apply_changes_to_tasks() 於「核定後套用」時執行（見 contract_change_order.py
        # 的 change_type=='delete' 分支），確保只有核定的變更才生效。
        return ol

    def _resequence_wizard_lines(self):
        """重排所有工項序號（10, 20, 30…），避免新增後序號衝突"""
        lines = self.wizard_line_ids.sorted(lambda l: (l.sequence, l.id))
        for idx, line in enumerate(lines):
            line.sequence = (idx + 1) * 10
