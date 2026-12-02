# -*- coding: utf-8 -*-

from markupsafe import Markup

from odoo import models, fields, api, Command
from odoo.exceptions import UserError, ValidationError
from datetime import timedelta

from odoo.addons.construction_supervision_base.models.supervision_project import (
    CONTRACT_AMOUNT_SYSTEM_WRITE,
)


class ContractChangeOrder(models.Model):
    """
    契約變更單

    設計說明 (v5.2): 參考 OCA project_version 設計模式
    - 追蹤金額、數量、工期變更
    - 支援新增、修改、刪除工項
    - 累計計算當前契約狀態

    狀態流程:
    draft -> submitted -> reviewing -> approved -> applied
                                   -> rejected
    """
    _name = 'contract.change.order'
    _description = '契約變更單'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'sequence, create_date desc'

    # === 基本資訊 ===
    name = fields.Char(
        string='變更編號',
        required=True,
        copy=False,
        readonly=True,
        default='/',
        tracking=True,
        help='系統自動編號')

    sequence = fields.Integer(
        string='序號',
        default=10,
        help='變更順序（Odoo 列表排序用，非「第幾次變更」）')

    change_no = fields.Integer(
        string='本專案第幾次變更',
        compute='_compute_change_no',
        store=True,
        help='此變更單在所屬工程中的變更次序（1-based，依建立先後）。'
             '「第N次契約變更」標示一律以此為準，不可用 sequence。')

    @api.depends('project_id', 'project_id.change_order_ids', 'create_date')
    def _compute_change_no(self):
        for order in self:
            if not order.project_id:
                order.change_no = 0
                continue
            siblings = order.project_id.change_order_ids.sorted(
                key=lambda o: (o.create_date or fields.Datetime.now(), o.id))
            try:
                order.change_no = list(siblings).index(order) + 1
            except ValueError:
                order.change_no = 0

    project_id = fields.Many2one(
        'project.project',
        string='工程案件',
        ondelete='cascade',
        tracking=True,
        domain="[('state', 'in', ['construction', 'completion', 'acceptance'])]",
        help='關聯的工程案件（透過「匯入工程案件」設定）')

    company_id = fields.Many2one(
        'res.company',
        string='公司',
        related='project_id.company_id',
        store=True,
        help='管理公司 (繼承自工程案件)')

    currency_id = fields.Many2one(
        'res.currency',
        string='幣別',
        related='project_id.currency_id',
        store=True)

    # === 變更資訊 ===
    change_reason = fields.Selection([
        ('design', '設計變更'),
        ('site_condition', '現場條件變更'),
        ('owner_request', '業主需求'),
        ('regulation', '法規要求'),
        ('price_adjustment', '物價調整'),
        ('other', '其他'),
    ], string='變更原因',
       required=True,
       default='design',
       tracking=True)

    change_reason_detail = fields.Text(
        string='變更說明',
        tracking=True,
        help='詳細說明變更原因與內容')

    other_reason_detail = fields.Char(
        string='其他原因說明',
        tracking=True,
        help='當變更原因選擇「其他」時，請說明具體原因')

    change_date = fields.Date(
        string='變更日期',
        default=fields.Date.context_today,
        tracking=True)

    # === 變更前契約金額（S4，18.0.2.9.0）===
    original_contract_amount = fields.Monetary(
        string='變更前契約金額',
        currency_field='currency_id',
        compute='_compute_amount_totals',
        store=True,
        help='套用前的契約金額。\n'
             '已套用的單＝工程原始契約金額＋排在它前面、已套用的變更單的本次變更金額合計；\n'
             '還沒套用的單＝工程現在的契約金額。')

    # === 本次變更金額（S3，18.0.2.9.0：只看這一張）===
    change_amount = fields.Monetary(
        string='本次變更金額',
        currency_field='currency_id',
        compute='_compute_change_amount',
        store=True,
        help='本次變更增減金額（正：增加，負：減少）。\n'
             '一般式＝頂層彙總明細（計入契約金額）的新金額－原金額（已含發包工程費調整）；'
             '沒有頂層明細時＝發包工程費調整金額。\n'
             '預約式＝發包工程費調整金額（工項照樣可以新增、改單價，但不算進契約金額）。')

    change_amount_rate = fields.Float(
        string='變更比率 (%)',
        compute='_compute_amount_totals',
        store=True,
        digits=(16, 4),
        help='本次變更金額 ÷ 變更前契約金額（小數，如 0.2567 = 25.67%）')

    # === 變更後契約金額 ===
    new_contract_amount = fields.Monetary(
        string='變更後契約金額',
        currency_field='currency_id',
        compute='_compute_amount_totals',
        store=True,
        help='變更前契約金額＋本次變更金額')

    # === 發包工程費調整（不經工項的契約金額增減）===
    # 對應變更設計詳細表上「壹 發包工程費」那一列的追加/追減欄。
    # 使用時機：工項完全不動（項數與數量都不變），只調整契約總額。
    # 預約式的契約金額是「上限金額」，工項只是議價單價表，這種變更是常態。
    lump_adjust_amount = fields.Monetary(
        string='發包工程費調整金額',
        currency_field='currency_id',
        tracking=True,
        help='工項不動、只調整契約總額時使用（正數追加、負數追減）。\n'
             '套用後累加至工程的「契約金額調整」，並反映在契約金額、估驗計價等下游。')

    lump_adjust_reason = fields.Char(
        string='調整說明',
        tracking=True,
        help='發包工程費調整的原因，例如「業主追加預算」「上限金額提高」')

    # === 採購法 50% 管制的豁免 ===
    # 實務上機關可能改依其他法源核准變更（實例：111年度北區預約維護第3次變更，
    # 依「不可預見之緊急事故」辦理颱風災後復原、不再引用 50%，並載明累計 808 萬）。
    # 這種情況下 50% 已經不是判準，系統必須讓得出去，但要留下是誰、為什麼放行。
    is_limit_exempt = fields.Boolean(
        string='啟用 50% 管制豁免',
        tracking=True,
        help='本次變更改依其他法源辦理，不受採購法第 22 條 50% 累計變更管制。\n'
             '核定後，本工程之後的契約變更一律沿用此豁免，不必逐張勾選。')

    exempt_reason = fields.Text(
        string='啟用豁免之緣由',
        tracking=True,
        help='勾選豁免時必填。例如：依採購法第22條第1項第3款「不可預見之緊急事故」'
             '辦理，軒蘭諾／梅花／尼莎颱風災後復原，累計 808 萬。')

    # === 變更明細 ===
    line_ids = fields.One2many(
        'contract.change.order.line',
        'change_order_id',
        string='變更明細',
        copy=True)

    line_count = fields.Integer(
        string='明細筆數',
        compute='_compute_line_count')

    # === 狀態 ===
    state = fields.Selection([
        ('draft', '草稿'),
        ('submitted', '已提送'),
        ('reviewing', '審查中'),
        ('approved', '已核定'),
        ('applied', '已套用'),
        ('rejected', '已駁回'),
    ], string='狀態',
       default='draft',
       tracking=True,
       index=True)

    # === 審核資訊 ===
    submitted_by_id = fields.Many2one(
        'res.users',
        string='提送人',
        readonly=True)

    submitted_date = fields.Datetime(
        string='提送時間',
        readonly=True)

    reviewed_by_id = fields.Many2one(
        'res.users',
        string='審核人',
        readonly=True)

    reviewed_date = fields.Datetime(
        string='審核時間',
        readonly=True)

    approved_by_id = fields.Many2one(
        'res.users',
        string='核定人',
        readonly=True)

    approved_date = fields.Datetime(
        string='核定時間',
        readonly=True)

    applied_by_id = fields.Many2one(
        'res.users',
        string='套用人',
        readonly=True)

    applied_date = fields.Datetime(
        string='套用時間',
        readonly=True)

    rejection_reason = fields.Text(
        string='駁回原因',
        readonly=True)

    # === 備註 ===
    notes = fields.Html(
        string='備註')

    # === 權限計算欄位 ===
    is_change_leader = fields.Boolean(
        compute='_compute_is_change_leader',
        string='是否為專案負責人')

    @api.depends('project_id.project_leader_id')
    def _compute_is_change_leader(self):
        is_admin = self.env.user.has_group(
            'construction_supervision_base.group_supervisor_admin')
        for rec in self:
            leader = rec.project_id.project_leader_id
            # 未設定負責人時不限制；管理者永遠有權限
            rec.is_change_leader = (
                is_admin or
                not leader or
                self.env.user == leader
            )

    # === 計算欄位 ===
    @api.depends('line_ids')
    def _compute_line_count(self):
        for order in self:
            order.line_count = len(order.line_ids)

    # === 金額（2026-12-02 規則 R4～R6，18.0.2.9.0）===
    # 本次變更金額只看這一張單（不讀工程的金額）；變更前／變更後由工程的原始契約金額接起來。
    # 分成兩個 compute：工程契約金額依賴本次變更金額，還沒套用的單的變更前又依賴工程契約金額，
    # 兩者放在同一個 compute 會變成互相依賴。
    @api.depends('line_ids.original_amount', 'line_ids.new_amount',
                 'line_ids.item_level', 'line_ids.exclude_from_contract_amount',
                 'lump_adjust_amount', 'project_id.project_type')
    def _compute_change_amount(self):
        for order in self:
            order.change_amount = order._own_change_amount()

    def _own_change_amount(self):
        """S3／R5：這一張單的本次變更金額。

        ・預約式：只算「發包工程費調整金額」（上限提高／降低）；工項照樣可以新增、改單價，不算進來。
        ・一般式：頂層彙總明細（計入契約金額）的新金額－原金額
          （本次發包工程費調整已由 _apply_lump_to_top_line 疊在「壹 發包工程費」那一列的新金額裡）；
          沒有頂層明細（只填調整金額、或還沒套用、只有葉項的單）＝發包工程費調整金額。
          跟 2.8.0 以前算出來的本次變更金額相同。
        """
        self.ensure_one()
        lump = self.lump_adjust_amount or 0.0
        if self.project_id.project_type == 'reservation':
            return lump
        top = self.line_ids.filtered(
            lambda l: l.item_level == 0 and not l.exclude_from_contract_amount)
        if top:
            return sum(top.mapped('new_amount')) - sum(top.mapped('original_amount'))
        return lump

    @api.depends('change_amount', 'state',
                 'project_id.contract_amount',
                 'project_id.original_contract_amount',
                 'project_id.change_order_ids.state',
                 'project_id.change_order_ids.change_amount',
                 'project_id.change_order_ids.change_no')
    def _compute_amount_totals(self):
        """S4：變更前＝套用前的契約金額、變更後＝變更前＋本次、比率＝本次÷變更前。

        ・已套用的單：變更前＝工程原始契約金額＋排在它前面（變更編號較小）、已套用的本次合計。
        ・還沒套用的單（草稿～已核定、已駁回）：變更前＝工程現在的契約金額
          （＝「如果現在套用，套用前就是這個數」）。
        2.8.0 以前從頂層彙總明細＋「之前的調整」算，手填過契約金額（訂約總價≠工項合計）的工程
        變更單跟工程的契約金額對不起來（112-09：變更單 13,959,737 → 14,059,737、工程 14,391,482）。
        """
        for order in self:
            before = order._contract_amount_before()
            change = order.change_amount or 0.0
            order.original_contract_amount = before
            order.new_contract_amount = before + change
            order.change_amount_rate = (change / before) if before else 0.0

    def _contract_amount_before(self):
        self.ensure_one()
        project = self.project_id
        if not project:
            return 0.0
        if self.state != 'applied':
            return project.contract_amount or 0.0
        me = self._sequence_key()
        prior = project.change_order_ids.filtered(
            lambda o: o.state == 'applied' and o._sequence_key() < me)
        return (project.original_contract_amount or 0.0) + sum(prior.mapped('change_amount'))

    def _sequence_key(self):
        """變更單的先後：跟「第幾次變更」（change_no）、變更編號同一個順序。
        change_no 照建立先後（同一天照建立先後），相同時再看 id。"""
        self.ensure_one()
        return (self.change_no or 0, self._origin.id or 0)

    def _top_summary_snapshot_if_missing(self):
        """套用前：這張單如果一列頂層明細都沒有，記下每一個頂層工項現在的金額（2.5.0）。

        「頂層明細」＝會算進契約金額的 item_level 0 列，不算本次新增的頂層項次
        （它的原金額是 0，代表不了既有工項的變更前金額）。
        有的話（例如用精靈做的單，精靈一定會帶頂層彙總列）回 None、什麼都不做。
        """
        self.ensure_one()
        if self.line_ids.filtered(
                lambda l: l.item_level == 0 and not l.exclude_from_contract_amount
                and l.change_type != 'add'):
            return None
        tops = self.project_id.task_ids.filtered(
            lambda t: t.active and not t.parent_id
            and not t.exclude_from_contract_amount
        ).sorted(lambda t: (t.sequence, t.id))
        return [(task, round(task.planned_amount or 0.0, 2)) for task in tops]

    def _add_missing_top_summary_lines(self, snapshot):
        """套用後：替套用前記下的每一個頂層工項補一列彙總明細（2.5.0）。

        原金額＝套用前的金額、新金額＝套用後的金額，第一列再加上本次的發包工程費調整
        —— 跟用精靈做出來的樣子一樣（精靈也是把調整疊在「壹 發包工程費」那一列）。

        為什麼要模組自己補：只調上限、工項不動的單由匯入工具建時，工具是先套用、
        套用後才補這一列，補的時候不含調整金額 → 變更後少了那筆錢
        （正式站 112-07-AEG 第 2 次變更 +3,500,000 顯示成 14,920,000 → 14,920,000）。
        匯入工具鎖住不改；它補之前會先查「這張單已經有彙總列嗎」，有就跳過，
        所以模組先補好，照現在的工具重匯就是對的。
        """
        self.ensure_one()
        if not snapshot:
            return
        lump = self.lump_adjust_amount or 0.0
        vals_list = []
        for i, (task, before) in enumerate(snapshot):
            after = round(task.planned_amount or 0.0, 2) + (lump if i == 0 else 0.0)
            vals_list.append({
                'change_order_id': self.id,
                'sequence': 0,
                'task_id': task.id,
                'item_no': task.item_no or '',
                'item_name': task.name or '',
                'unit': task.unit or '',
                # change_type 留空＝自動納入的彙總列（同精靈的 H5 列）
                'is_summary_line': True,
                'original_qty': 1.0,
                'original_unit_price': before,
                'new_qty': 1.0,
                'new_unit_price': after,
            })
        self.env['contract.change.order.line'].create(vals_list)

    def _apply_lump_to_top_line(self, delta):
        """把「發包工程費調整金額」的變化量疊到頂層彙總項那一列變更明細上。

        變更設計詳細表就是把追加/追減寫在「壹 發包工程費」那一列
        （原訂合價 → 變更後合價 → 追加），樣板日後也一律以變更明細為準，
        所以金額不能只存在抬頭欄位，必須落到明細裡。

        頂層彙總明細以 qty=1 / price=總額 儲存，故直接加在 new_unit_price 上。
        傳入的是「變化量」而非絕對值：如此不必額外記住「不含調整的變更後金額」，
        精靈重建明細與使用者事後改抬頭金額都能各自加一次、不重複。
        """
        self.ensure_one()
        if not delta:
            return
        top = self.line_ids.filtered(
            lambda l: l.is_summary_line and l.item_level == 0
            and not l.exclude_from_contract_amount).sorted('sequence')
        if not top:
            return
        line = top[0]
        line.new_unit_price = (line.new_unit_price or 0.0) + delta

    # === 採購法第 22 條：累計變更金額管制 ===
    CHANGE_LIMIT_RATE = 0.5   # 累計變更金額絕對值不得超過原契約金額的 50%

    cumulative_change_amount = fields.Monetary(
        string='累計變更金額(絕對值)',
        currency_field='currency_id',
        compute='_compute_change_limit',
        help='本工程歷次已核定/已套用變更單的變更金額**逐次取絕對值相加**，'
             '再加上本單。追加與追減不互相抵銷（採購法第 22 條）。')

    cumulative_change_rate = fields.Float(
        string='累計變更比率 (%)',
        digits=(16, 4),
        compute='_compute_change_limit',
        help='累計變更金額(絕對值) ÷ 原契約金額（小數，如 0.5 = 50%）')

    is_over_change_limit = fields.Boolean(
        string='超過 50% 管制',
        compute='_compute_change_limit')

    has_change_limit_base = fields.Boolean(
        string='已設定原契約金額',
        compute='_compute_change_limit',
        help='未設定原始契約金額時無法執行 50% 管制')

    @api.depends('change_amount', 'project_id',
                 'project_id.original_contract_amount',
                 'project_id.change_order_ids.state',
                 'project_id.change_order_ids.change_amount')
    def _compute_change_limit(self):
        for order in self:
            base = order.project_id.original_contract_amount or 0.0
            order.has_change_limit_base = bool(base)
            order.cumulative_change_amount = order._cumulative_change_amount()
            if base:
                order.cumulative_change_rate = order.cumulative_change_amount / base
                order.is_over_change_limit = (
                    order.cumulative_change_rate > order.CHANGE_LIMIT_RATE)
            else:
                order.cumulative_change_rate = 0.0
                order.is_over_change_limit = False

    # === 豁免狀態（本單自己勾的，或沿用先前已核定的）===
    limit_exempt_active = fields.Boolean(
        string='不受 50% 管制',
        compute='_compute_limit_exempt')

    limit_exempt_source_id = fields.Many2one(
        'contract.change.order',
        string='豁免來源變更單',
        compute='_compute_limit_exempt',
        help='讓本單免受 50% 管制的那一張變更單')

    limit_exempt_note = fields.Char(
        string='豁免說明',
        compute='_compute_limit_exempt')

    @api.depends('is_limit_exempt', 'project_id',
                 'project_id.change_order_ids.is_limit_exempt',
                 'project_id.change_order_ids.state',
                 'project_id.change_order_ids.change_no')
    def _compute_limit_exempt(self):
        for order in self:
            source = order._resolve_exempt_source()
            order.limit_exempt_source_id = source
            order.limit_exempt_active = bool(source)
            if not source:
                order.limit_exempt_note = False
            elif source == order:
                order.limit_exempt_note = (
                    '本次變更啟用豁免，不適用採購法 50% 累計變更管制')
            else:
                order.limit_exempt_note = (
                    '已依第 %s 次變更（%s）啟用之豁免辦理，'
                    '不適用採購法 50%% 累計變更管制'
                    % (source.change_no or '?', source.name))

    def _resolve_exempt_source(self):
        """回傳讓本單免受 50% 管制的那一張變更單（沒有就回空 recordset）。

        ・本單自己勾了 → 就是自己。
          （必須如此，否則「啟用豁免的那一張」會卡在自己的提送關——它還沒核定，
            按定義就享受不到豁免，永遠核定不了。）
        ・否則 → 本工程最早一張「已核定／已套用且勾了豁免」的變更單。
          只認已核定的，與 50% 累計的計入範圍一致；一張還沒人審過的草稿
          不應該就把全工程的管制拆掉。
        """
        self.ensure_one()
        if self.is_limit_exempt:
            return self
        if not self.project_id:
            return self.browse()
        approved = self.project_id.change_order_ids.filtered(
            lambda o: o.is_limit_exempt and o.state in ('approved', 'applied'))
        if not approved:
            return self.browse()
        return approved.sorted(key=lambda o: (o.change_no or 9999, o.id))[0]

    def _exempt_dependents(self, keep_self=False):
        """哪些已核定／已套用的變更單，會因為本單的豁免消失而變成超標。

        兩種情境的累計基數不一樣，不能共用同一個算式：

        ・keep_self=False（退回草稿／刪除）
          本單會離開累計 → 只算「其他」已核定／已套用的變更單。
        ・keep_self=True（取消豁免勾選）
          本單仍是已核定、金額照樣計入累計 → 要把自己也算進去，
          而且自己也會變成超標的那一張。

        回傳空 recordset 代表沒有人在依賴，可以放行。
        """
        self.ensure_one()
        if not self.is_limit_exempt or not self.project_id:
            return self.browse()
        base = self.project_id.original_contract_amount or 0.0
        if not base:
            return self.browse()

        others = self.project_id.change_order_ids.filtered(
            lambda o: o.id != self.id and o.state in ('approved', 'applied'))
        total = sum(abs(o.change_amount or 0.0) for o in others)
        self_counts = keep_self and self.state in ('approved', 'applied')
        if self_counts:
            total += abs(self.change_amount or 0.0)

        if total <= base * self.CHANGE_LIMIT_RATE:
            return self.browse()

        affected = others.filtered(lambda o: not o.is_limit_exempt)
        if self_counts:
            affected |= self
        return affected

    def _raise_if_exempt_depended_on(self, action_label, keep_self=False):
        """本單的豁免若一撤掉就會讓已核定的變更單違規，就不許動它。"""
        self.ensure_one()
        deps = self._exempt_dependents(keep_self=keep_self)
        if not deps:
            return
        listed = '\n'.join(
            '・第 %s 次變更\u3000%s（%s）'
            % (o.change_no or '?', o.name,
               format(o.change_amount or 0.0, '+,.0f'))
            for o in deps[:8])
        more = ('\n・…共 %d 張' % len(deps)) if len(deps) > 8 else ''
        raise UserError(
            '本變更單啟用的 50%% 管制豁免一旦%s，下列已核定的變更單'
            '將超過採購法 50%% 累計變更管制：\n\n%s%s\n\n'
            '請先處理這些變更單，或改由其中一張自行啟用豁免。'
            % (action_label, listed, more))


    def _cumulative_change_amount(self):
        """Σ|每次變更金額|：已核定/已套用的其他變更單 + 本單。

        逐次取絕對值再相加（不是先相加再取絕對值）—— 採購法第 22 條的算法是
        「第一次變更絕對值 40，第二次就只剩 10 可用」，追加與追減不互相抵銷。
        草稿與已駁回不計入。
        """
        self.ensure_one()
        if not self.project_id:
            return abs(self.change_amount or 0.0)
        others = self.project_id.change_order_ids.filtered(
            lambda o: o.id != self.id and o.state in ('approved', 'applied'))
        return (sum(abs(o.change_amount or 0.0) for o in others)
                + abs(self.change_amount or 0.0))

    def _check_cumulative_change_limit(self):
        """超過採購法 50% 上限一律擋下（提送、核定、套用三處各檢一次）。

        例外：本工程已啟用豁免（本單自己勾了，或先前已核定的變更單勾了）時放行。
        金額與比率照算照顯示 —— 變更設計詳細表仍要載明累計金額，
        只是不再拿 50% 來擋關。
        """
        self.ensure_one()
        if self.limit_exempt_active:
            return
        base = self.project_id.original_contract_amount or 0.0
        if not base:
            # 沒有基數無從管制；不擋，但表單上有警示文字
            return
        others = self.project_id.change_order_ids.filtered(
            lambda o: o.id != self.id and o.state in ('approved', 'applied'))
        prior = sum(abs(o.change_amount or 0.0) for o in others)
        current = abs(self.change_amount or 0.0)
        total = prior + current
        limit = base * self.CHANGE_LIMIT_RATE
        if total > limit:
            raise UserError(
                '超過採購法第 22 條的累計變更金額上限，無法繼續。\n\n'
                f'原契約金額：{base:,.0f}\n'
                f'可用上限（50%）：{limit:,.0f}\n'
                f'歷次已核定變更累計（絕對值）：{prior:,.0f}\n'
                f'本次變更金額（絕對值）：{current:,.0f}\n'
                f'合計：{total:,.0f}\n'
                f'超出：{total - limit:,.0f}\n\n'
                '請調整本次變更金額，或依規定另循程序辦理。')

    # === Onchange ===
    # 註：original_contract_amount（變更前）由 _compute_amount_totals 算（18.0.2.9.0：
    #     已套用＝工程原始契約金額＋前面已套用的本次合計；還沒套用＝工程現在的契約金額），不快照。

    # === 約束 ===
    @api.constrains('line_ids', 'lump_adjust_amount')
    def _check_line_ids(self):
        """檢查變更明細

        例外：只調整發包工程費（工項完全不動）的變更單本來就沒有明細，
        此時以 lump_adjust_amount 非 0 代替「至少一筆明細」的要求。
        """
        for order in self:
            if (order.state != 'draft'
                    and not order.line_ids
                    and not order.lump_adjust_amount):
                raise ValidationError(
                    '契約變更單必須至少包含一筆變更明細，'
                    '或填寫「發包工程費調整金額」！')

    @api.constrains('is_limit_exempt', 'exempt_reason')
    def _check_exempt_reason(self):
        """勾了豁免就必須說明理由 —— 這是拆掉一道法規管制，不能沒有紀錄。"""
        for order in self:
            if order.is_limit_exempt and not (order.exempt_reason or '').strip():
                raise ValidationError(
                    '勾選「啟用 50%% 管制豁免」時，必須填寫「啟用豁免之緣由」！\n'
                    '（例如：依採購法第22條第1項第3款「不可預見之緊急事故」辦理，'
                    '颱風災後復原）')

    # === 狀態動作 ===
    def action_submit(self):
        """提送審查"""
        self.ensure_one()
        if self.state != 'draft':
            raise UserError('只有草稿狀態可以提送！')
        if not self.project_id:
            raise UserError('請先透過「匯入工程案件」設定所屬工程！')
        if not self.line_ids and not self.lump_adjust_amount:
            raise UserError(
                '請先新增變更明細，或填寫「發包工程費調整金額」'
                '（工項不動、只調整契約總額時使用）！')

        # 註：original_contract_amount（變更前）由 _compute_amount_totals 算，無需快照。
        # 採購法第 22 條：累計變更金額絕對值超過原契約金額 50% 一律擋下
        self._check_cumulative_change_limit()

        self.write({
            'state': 'submitted',
            'submitted_by_id': self.env.uid,
            'submitted_date': fields.Datetime.now(),
        })

    def action_review(self):
        """開始審查"""
        self.ensure_one()
        if self.state != 'submitted':
            raise UserError('只有已提送狀態可以開始審查！')

        self.write({
            'state': 'reviewing',
            'reviewed_by_id': self.env.uid,
            'reviewed_date': fields.Datetime.now(),
        })

    def action_approve(self):
        """核定通過"""
        self.ensure_one()
        if self.state != 'reviewing':
            raise UserError('只有審查中狀態可以核定！')
        if not self.is_change_leader:
            raise UserError('只有專案負責人或系統管理者才能核定！')
        self._check_cumulative_change_limit()

        self.write({
            'state': 'approved',
            'approved_by_id': self.env.uid,
            'approved_date': fields.Datetime.now(),
        })

    def action_reject(self):
        """開啟駁回精靈"""
        self.ensure_one()
        if self.state not in ('submitted', 'reviewing'):
            raise UserError('只有已提送或審查中狀態可以駁回！')
        if not self.is_change_leader:
            raise UserError('只有專案負責人或系統管理者才能駁回！')

        return {
            'type': 'ir.actions.act_window',
            'name': '駁回變更單',
            'res_model': 'contract.change.reject.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_change_order_id': self.id,
            },
        }

    def action_do_reject(self, reason):
        """執行駁回"""
        self.ensure_one()
        self.write({
            'state': 'rejected',
            'rejection_reason': reason,
            'reviewed_by_id': self.env.uid,
            'reviewed_date': fields.Datetime.now(),
        })

    def action_apply(self):
        """套用變更"""
        self.ensure_one()
        if self.state != 'approved':
            raise UserError('只有已核定狀態可以套用變更！')
        if not self.is_change_leader:
            raise UserError('只有專案負責人或系統管理者才能套用變更！')
        self._check_cumulative_change_limit()

        # R3（18.0.2.9.0）：這是這個工程第一張要套用的單 → 記下套用前那一刻的契約金額，
        # 套用完再寫成原始契約金額（之後固定）。不能在套用前就寫：套用過程中工項會先變，
        # 那時工程還沒有「已套用」的單，base 會照 R3 讓原始契約金額跟著新的工項合計走。
        project = self.project_id
        first_apply = not project._has_applied_change_orders()
        amount_before_apply = (project.contract_amount or 0.0) if first_apply else None

        # 最後一道保險：把整包／比例項的「變更前金額」落到明細列自己身上，
        # 之後 _apply_changes_to_tasks 才可以放心改工項。
        self._freeze_lump_original_prices()

        # 2.5.0：沒有頂層明細的單（只調上限、或只有葉項），套用前先記下頂層工項金額
        top_snapshot = self._top_summary_snapshot_if_missing()

        # 套用變更至工項
        self._apply_changes_to_tasks()

        # 更新專案契約金額與工期
        self._update_project_contract()

        # 2.5.0：替它補上頂層彙總列（含本次調整），變更前／變更後才算得出來
        self._add_missing_top_summary_lines(top_snapshot)

        self.write({
            'state': 'applied',
            'applied_by_id': self.env.uid,
            'applied_date': fields.Datetime.now(),
        })

        if first_apply:
            # 現在工程已經有已套用的單 → 原始契約金額固定在套用前的契約金額；
            # 契約金額由 compute 照「原始＋歷次本次變更金額」接上（R4）。
            project.sudo().with_context(**{CONTRACT_AMOUNT_SYSTEM_WRITE: True}).write(
                {'original_contract_amount': amount_before_apply})

        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def action_reset_draft(self):
        """重設為草稿"""
        self.ensure_one()
        if self.state not in ('submitted', 'rejected'):
            raise UserError('只有已提送或已駁回狀態可以重設為草稿！')
        self._raise_if_exempt_depended_on('退回草稿')

        vals = {
            'state': 'draft',
            'submitted_by_id': False,
            'submitted_date': False,
            'reviewed_by_id': False,
            'reviewed_date': False,
            'rejection_reason': False,
        }
        if self.state == 'approved':
            vals.update({
                'approved_by_id': False,
                'approved_date': False,
            })
        self.write(vals)

    # === 套用變更邏輯 ===
    def _freeze_lump_original_prices(self):
        """套用前把整包／比例項的「變更前金額」寫進明細列的原數量×原單價。

        整包費用項與比例項的 task.unit_price 是 0（金額載體分別是 xml_amount
        與「比例 × 基數」），所以明細列的「原金額」沒有 qty × price 可算，
        只能鏡射 task.planned_amount —— 而套用變更就是去改 planned_amount，
        鏡子在套用那一刻失真：原金額變成新金額、「追加」顯示 0
        （磺港溪 111-22-AEF：自主品管費、稅什費兩列）。

        正常路徑（匯入、精靈）現在都會在建立明細時就寫好原單價，這裡只處理
        剩下的殘缺列（手動建立、或舊資料）：把當下算得出來的變更前金額
        以 qty=1 × 金額固定下來。必須在 _apply_changes_to_tasks 之前呼叫。
        """
        self.ensure_one()
        for line in self.line_ids:
            if not ((line.is_lump_sum_line or line.is_rate_line) and line.task_id):
                continue
            if line.original_qty and line.original_unit_price:
                continue        # 已經有真相載體
            amount = round(
                line.original_amount
                or line.task_id.planned_amount
                or line.task_id.xml_amount or 0.0, 2)
            line.write({'original_qty': 1.0, 'original_unit_price': amount})

    def _apply_changes_to_tasks(self):
        """套用變更至工項"""
        self.ensure_one()
        ProjectTask = self.env['project.task']

        # ── 新增(add)：拓樸建立（父先於子）──────────────────────────
        # 支援「本次新增的彙總群組」：子項以 parent_line_id 指向同變更的群組新增列，
        # 該群組此時尚非 task；故先建父群組、記入 line2task，子項再用它解析 parent_id。
        # （借鏡標單匯入 tender_import_wizard 的 task_map 階層建立法。）
        add_lines = self.line_ids.filtered(lambda l: l.change_type == 'add')
        line2task = {}
        pending = list(add_lines)
        guard = 0
        while pending:
            guard += 1
            if guard > 50:
                raise UserError('契約變更新增項父子關係解析超過上限，疑有循環參照。')
            progressed = False
            still = []
            for line in pending:
                if line.parent_line_id:
                    ptask = line2task.get(line.parent_line_id.id)
                    if not ptask:
                        still.append(line)          # 父群組尚未建立 → 下一輪
                        continue
                    parent_id = ptask.id
                elif line.parent_task_id:
                    parent_id = line.parent_task_id.id
                else:
                    parent_id = False               # 新增的頂層彙總群組
                line2task[line.id] = self._create_added_task(line, parent_id)
                progressed = True
            pending = still
            if pending and not progressed:
                raise UserError(
                    '契約變更新增項找不到父項（缺父或循環）：%s'
                    % '、'.join(l.item_name or '?' for l in pending))

        # ── 修改/歸零/刪除（與新增無相依，順序無關）─────────────────
        name_unit_notes = []          # 名稱、單位有改的工項（清單 CC-10），套用後記在討論區
        for line in self.line_ids:
            if line.change_type == 'modify' and line.task_id:
                # 凍結原始契約數量（僅第一次變更時）
                if not line.task_id.original_planned_qty:
                    line.task_id.original_planned_qty = line.task_id.planned_qty
                # 修改工項
                # 整包費用項（自主品管費等）的金額載體是 xml_amount 而非 unit_price。
                # 把整包金額寫進 unit_price 會讓該工項從 xml_amount 分支掉進
                # 「數量 × 單價」分支 —— 契約金額仍然正確，代價卻落在下游：
                # 之後新建的通報單明細抄到非 0 單價，手填金額閘門被關閉，
                # 手填的預估／實際金額被「數量 × 單價」靜靜蓋掉（111-09-AEG 實案）。
                task_vals = {
                    'planned_qty': line.new_qty,
                    'change_order_id': self.id,
                    'change_order_ids': [(4, self.id)],  # 新增到 Many2many
                }
                if line.task_id.is_lump_sum:
                    task_vals['xml_amount'] = line.new_amount
                elif line.task_id.tax_misc_rate:
                    # 比例項（稅什費等）：金額是「比例 × 基數」算出來的，
                    # 沒有單價可言。舊寫法把整包金額塞進 unit_price，契約金額
                    # 因為走比例分支所以還是對的，但那個假單價會被估驗明細抄走，
                    # 也讓變更設計詳細表印出「原單價 0、追加 = 全額」。
                    # 這裡什麼都不寫 —— 金額自然跟著基數重算。
                    pass
                else:
                    task_vals['unit_price'] = line.new_unit_price
                # 2026-11-22 回復原版（清單 CC-10，鈺鈞補列）：明細上改過的名稱、單位一併寫回工項——
                # 舊系統契約變更是整份工項換新版，名稱、單位跟著新版走。
                # 只在真的不同時才寫（前後空白不算）；空白不寫（工項的名稱、單位都是必填）。
                renamed = self._name_unit_changes(line)
                task_vals.update(renamed['vals'])
                if renamed['note']:
                    name_unit_notes.append(renamed['note'])
                line.task_id.write(task_vals)
                # 建立版本記錄
                next_version = max(line.task_id.version_ids.mapped('version') or [0]) + 1
                self.env['project.task.version'].create({
                    'task_id': line.task_id.id,
                    'version': next_version,
                    'planned_qty': line.new_qty,
                    'unit_price': line.new_unit_price,
                    'change_date': self.change_date or fields.Date.today(),
                    'change_reason': self.name,
                    'change_order_id': self.id,
                })
                
            elif line.change_type == 'zero_out' and line.task_id:
                # 歸零：工項保留、數量歸零（保留原單價供參考），並建立版本記錄
                if not line.task_id.original_planned_qty:
                    line.task_id.original_planned_qty = line.task_id.planned_qty
                zero_vals = {
                    'planned_qty': 0.0,
                    'change_order_id': self.id,
                    'change_order_ids': [(4, self.id)],
                }
                if line.task_id.is_lump_sum:
                    # 整包費用項的金額不看數量（走 xml_amount），只把 planned_qty
                    # 歸零等於什麼都沒做 —— 契約金額一毛都不會減，而且不報錯。
                    # 必須連 xml_amount 一起歸零，「歸零」才真的是歸零。
                    zero_vals['xml_amount'] = 0.0
                line.task_id.write(zero_vals)
                next_version = max(line.task_id.version_ids.mapped('version') or [0]) + 1
                self.env['project.task.version'].create({
                    'task_id': line.task_id.id,
                    'version': next_version,
                    'planned_qty': 0.0,
                    'unit_price': line.task_id.unit_price,  # 保留原單價
                    'change_date': self.change_date or fields.Date.today(),
                    'change_reason': self.name,
                    'change_order_id': self.id,
                })

            elif line.change_type == 'delete' and line.task_id:
                # 標記刪除 (不實際刪除，保留歷史)
                line.task_id.write({
                    'active': False,
                    'change_order_id': self.id,
                    'change_order_ids': [(4, self.id)],  # 新增到 Many2many
                })

        # ── 結構變更後，整個專案以樹狀 DFS 重編 sequence ──────────────
        # 新增/刪除會讓同父 max+10 的序號跨越下一彙總項區間造成亂序；
        # 重編後保證「父 < 子孫 < 下一兄弟」，徹底消除跨彙總項撞號。
        if self.project_id and self.project_id:
            ProjectTask._resequence_project_sequence(self.project_id.id)

        # 名稱、單位有改的工項記在變更單的討論區（工項上不留舊名稱，之後要查只能看這裡）
        if name_unit_notes:
            self.message_post(body=Markup('套用變更時一併更新了工項的名稱或單位：<br/>%s')
                              % Markup('<br/>').join(name_unit_notes))

    @staticmethod
    def _name_unit_changes(line):
        """「修改」明細上的名稱、單位跟工項現在的值不同時，回傳要寫回工項的值與一行說明。

        已建立的日誌、估驗、通報單明細的工項名稱是連結到工項的，寫回後會跟著顯示新名稱。"""
        task = line.task_id
        vals, parts = {}, []
        new_name, new_unit = (line.item_name or '').strip(), (line.unit or '').strip()
        if new_name and new_name != (task.name or '').strip():
            vals['name'] = new_name
            parts.append('名稱「%s」→「%s」' % (task.name or '', new_name))
        if new_unit and new_unit != (task.unit or '').strip():
            vals['unit'] = new_unit
            parts.append('單位「%s」→「%s」' % (task.unit or '', new_unit))
        note = ''
        if parts:
            note = '[%s] %s' % (task.display_item_no or task.item_no or '', '；'.join(parts))
        return {'vals': vals, 'note': note}

    def _create_added_task(self, line, parent_id):
        """建立一筆新增工項 task（parent_id 已由拓樸解析：既有彙總項或本次新建群組）。
        回傳建立的 project.task。item_level/planned_amount 由 compute 自動處理。"""
        self.ensure_one()
        ProjectTask = self.env['project.task']
        display_unit = ProjectTask._normalize_unit_display(line.unit)
        vals = {
            'project_id': self.project_id.id,
            'name': line.item_name,
            'item_no': line.item_no,
            'planned_qty': line.new_qty,
            'unit': display_unit,
            'unit_id': ProjectTask._resolve_uom_id(display_unit),
            'unit_price': line.new_unit_price,
            'change_order_id': self.id,
            'specification': line.specification or '',
            'ref_item_code': line.ref_item_code or '',
            'exclude_from_contract_amount': line.exclude_from_contract_amount,
        }
        # 變更新增的整包費用項：金額載體是 xml_amount，不帶就是四個分支全落空 →
        # 建出一個永遠 0 元的工項。is_lump_sum 由明細列的旗標帶過來
        # （新增列沒有 task_id，related 讀不到，故由 is_new_lump_sum 明寫）。
        if line.is_new_lump_sum:
            vals['is_lump_sum'] = True
            vals['xml_amount'] = line.new_amount
            vals['unit_price'] = 0.0
        if line.ref_item_code:
            product = self.env['product.product'].search(
                [('default_code', '=', line.ref_item_code)], limit=1)
            if product:
                vals['product_id'] = product.id
        # 排序：排在同父既有子項之後（避免新增項用預設 sequence 擠到最前造成亂序）
        if parent_id:
            vals['parent_id'] = parent_id
            parent = ProjectTask.browse(parent_id)
            siblings = parent.child_ids
            base_seq = max(siblings.mapped('sequence')) if siblings else (parent.sequence or 0)
            vals['sequence'] = base_seq + 10
        else:
            top = ProjectTask.search([('project_id', '=', vals['project_id']),
                                      ('parent_id', '=', False)])
            vals['sequence'] = (max(top.mapped('sequence')) if top else 0) + 10

        task = ProjectTask.create(vals)
        task.write({'change_order_ids': [(4, self.id)]})
        if task.version_ids:
            task.version_ids[0].write({
                'change_order_id': self.id,
                'change_date': self.change_date or fields.Date.today(),
                'change_reason': self.name,
            })
        return task

    def _update_project_contract(self):
        """契約變更套用時不修改 contract_end_date（預定契約完工日）。
        該欄位由進度表啟用（_do_activate）時寫回 adjusted_end_date，確保單一更新來源。
        contract_amount 由 compute 照「原始契約金額＋歷次已套用的本次變更金額」重算（R4）。

        「發包工程費調整金額」照舊累加到工程的 contract_amount_adjustment
        （18.0.2.9.0 起只當「歷次發包工程費調整合計」看，不進契約金額算式，S5）。
        欄位在 base 宣告為 readonly，故以 sudo() 寫入。
        """
        self.ensure_one()
        if not self.lump_adjust_amount or not self.project_id:
            return
        project = self.project_id.sudo()
        project.write({
            'contract_amount_adjustment': (
                (project.contract_amount_adjustment or 0.0)
                + self.lump_adjust_amount),
        })
        reason = (Markup('（%s）') % self.lump_adjust_reason
                  if self.lump_adjust_reason else '')
        project.message_post(body=Markup(
            '契約變更單 <b>%s</b> 套用發包工程費調整：%s%s'
        ) % (self.name, f'{self.lump_adjust_amount:+,.0f}', reason))

    # === CRUD 覆寫 ===
    def _generate_change_order_name(self):
        """產生變更編號：{工程編號}-CHG-{N:02d}"""
        self.ensure_one()
        if not self.project_id:
            return '/'
        # 計算此工程已有的變更單數量（排除自身）
        existing_count = self.search_count([
            ('project_id', '=', self.project_id.id),
            ('id', '!=', self.id),
        ])
        n = existing_count + 1
        return f"{self.project_id.code}-CHG-{n:02d}"

    # 同一工程同一時間只能有一張「還沒套用、也沒駁回」的變更單（照舊系統）
    OPEN_STATES = ('draft', 'submitted', 'reviewing', 'approved')

    def _check_single_open_order(self):
        for order in self:
            if not order.project_id or order.state not in self.OPEN_STATES:
                continue
            other = self.sudo().search([
                ('project_id', '=', order.project_id.id),
                ('state', 'in', self.OPEN_STATES),
                ('id', '!=', order.id),
            ], limit=1)
            if other:
                states = dict(self._fields['state'].selection)
                raise ValidationError(
                    f'工程「{order.project_id.display_name}」還有一張辦理中的變更單'
                    f'「{other.name}」（{states.get(other.state)}），一次只能辦一張。\n'
                    f'請先把它套用或駁回（不要的草稿可以刪掉），再建新的變更單。')

    @api.model_create_multi
    def create(self, vals_list):
        # 先建立記錄取得 id，再依工程編號產生變更編號
        records = super().create(vals_list)
        records._check_single_open_order()
        for record in records:
            if record.name == '/' and record.project_id:
                record.name = record._generate_change_order_name()
        return records

    def write(self, vals):
        # 抬頭的「發包工程費調整金額」改了，頂層彙總明細要跟著動同樣的量，
        # 否則明細與抬頭會對不起來（樣板抓明細就會少掉這筆調整）。
        # 取消豁免前先擋：已核定的後續變更可能正靠它才過得了 50% 管制
        if 'is_limit_exempt' in vals and not vals.get('is_limit_exempt'):
            for order in self:
                if order.is_limit_exempt:
                    order._raise_if_exempt_depended_on('取消豁免', keep_self=True)

        deltas = {}
        if 'lump_adjust_amount' in vals:
            new_lump = vals.get('lump_adjust_amount') or 0.0
            deltas = {r.id: new_lump - (r.lump_adjust_amount or 0.0) for r in self}

        result = super().write(vals)
        if 'project_id' in vals or 'state' in vals:
            # 改工程、或已駁回的單退回草稿，也不能讓同一工程同時有兩張辦理中的單
            self._check_single_open_order()

        for record in self:
            if deltas.get(record.id):
                record._apply_lump_to_top_line(deltas[record.id])
        # 當 project_id 首次設定時，自動產生變更編號
        if vals.get('project_id'):
            for record in self:
                if record.name == '/':
                    record.name = record._generate_change_order_name()
        return result

    def unlink(self):
        for order in self:
            if order.state not in ('draft', 'rejected'):
                raise UserError('只有草稿或已駁回的變更單可以刪除！')
            order._raise_if_exempt_depended_on('刪除')
        return super().unlink()

    def copy(self, default=None):
        default = dict(default or {})
        default.update({
            'name': '/',
            'state': 'draft',
            # 豁免是「那一次由機關以其他法源核准」的事實，不隨複製繼承
            'is_limit_exempt': False,
            'exempt_reason': False,
            'submitted_by_id': False,
            'submitted_date': False,
            'reviewed_by_id': False,
            'reviewed_date': False,
            'approved_by_id': False,
            'approved_date': False,
            'applied_by_id': False,
            'applied_date': False,
            'rejection_reason': False,
        })
        return super().copy(default)

    # === 匯入工程案件 ===
    def action_open_import_wizard(self):
        """開啟匯入工程案件精靈"""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': '匯入工程案件',
            'res_model': 'contract.change.wizard',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_change_order_id': self.id,
                'default_project_id': self.project_id.id if self.project_id else False,
            },
        }


    # === 檢視動作 ===
    def action_view_lines(self):
        """查看變更明細"""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': '變更明細',
            'res_model': 'contract.change.order.line',
            'view_mode': 'list,form',
            'domain': [('change_order_id', '=', self.id)],
            'context': {
                'default_change_order_id': self.id,
            },
        }


class ContractChangeRejectWizard(models.TransientModel):
    """駁回精靈"""
    _name = 'contract.change.reject.wizard'
    _description = '契約變更駁回精靈'

    change_order_id = fields.Many2one(
        'contract.change.order',
        string='變更單',
        required=True)

    rejection_reason = fields.Text(
        string='駁回原因',
        required=True)

    def action_confirm(self):
        """確認駁回"""
        self.ensure_one()
        self.change_order_id.action_do_reject(self.rejection_reason)
        return {'type': 'ir.actions.act_window_close'}
