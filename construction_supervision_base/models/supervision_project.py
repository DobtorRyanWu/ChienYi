# -*- coding: utf-8 -*-

from odoo import models, fields, api, Command
from odoo.exceptions import UserError, ValidationError
from datetime import timedelta, datetime

# 系統路徑寫契約日期時帶這個 context（進度表啟用寫回展延後的完工日），開工後的契約日期鎖放行。
# 只給程式用，畫面與前台都不會帶。
CONTRACT_DATES_SYSTEM_WRITE = 'contract_dates_system_write'
CONTRACT_DATE_FIELDS = ('contract_start_date', 'contract_end_date')

# 契約金額規則（2026-12-02 使用者定案 R1～R7，18.0.6.15.0）：
# ・還沒有套用過契約變更單：契約金額手動填寫優先、沒手填＝契約工項合計；原始契約金額一律＝契約金額。
# ・套用第一張變更單時，原始契約金額記下套用前那一刻的契約金額，之後固定。
# ・有已套用的變更單之後：契約金額＝原始契約金額＋歷次已套用變更單的本次變更金額
#   （construction_contract_change 覆寫 compute），契約金額不能再手改（要改走變更單）。
# 系統路徑（套用變更單記原始契約金額、migration、逐案資料修正）帶這個 context 放行；畫面與前台都不會帶。
CONTRACT_AMOUNT_SYSTEM_WRITE = 'contract_amount_system_write'
CONTRACT_AMOUNT_LOCKED_MSG = (
    '這個工程已經有套用過的契約變更單，契約金額＝原始契約金額＋歷次變更的本次變更金額，'
    '不能直接修改。要改契約金額，請建立契約變更單。')


class SupervisionProject(models.Model):
    """
    工程案件主檔

    設計特點：
    - 委派繼承 project.project，自動繼承分析帳戶
    - 支援一般式與預約式兩種工程類型
    - 多公司架構：管理公司(設計監造) + 承包廠商
    """
    # 古典擴充：工程案件＝原生 project.project（無 _name、無委派 FK）。
    # mail.thread / mail.activity.mixin 由原生 project.project 提供，無需重複繼承。
    _inherit = 'project.project'
    _description = '工程案件主檔'
    _order = 'code desc, id desc'
    # Odoo 18 name search：以 code 或 name 命中（取代已移除的 _name_search）
    _rec_names_search = ['code', 'name']

    # === 基本資料 ===
    code = fields.Char(
        string='工程編號', required=True, copy=False, index=True,
        default=lambda self: self.env['ir.sequence'].next_by_code('supervision.project') or '/')

    # === 工程類型 ===
    project_type = fields.Selection([
        ('general', '一般式'),
        ('reservation', '預約式'),
    ], string='工程類型', required=True, default='general', tracking=True,
       help='一般式: 單一工程案件管理; 預約式: 多通報單工程管理')

    # === 年份 ===
    @api.model
    def _get_year_selection(self):
        """生成民國年選項列表 (當前年份±15年)"""
        current_minguo = datetime.now().year - 1911
        return [(str(y), f'民國 {y} 年') 
                for y in range(current_minguo - 15, current_minguo + 16)]

    year = fields.Selection(
        selection=_get_year_selection,
        string='年份',
        default=lambda self: str(datetime.now().year - 1911),
        required=True,
        index=True,
        tracking=True,
        help='工程案件所屬民國年度')

    # === 多公司架構 ===
    company_id = fields.Many2one(
        'res.company', string='管理公司（系統）', required=True,
        default=lambda self: self.env.company,
        domain="[('company_type', '=', 'supervision')]",
        tracking=True,
        help='負責管理此專案的設計監造單位（多公司存取控制用）')

    management_company_name = fields.Char(
        string='管理公司',
        tracking=True,
        help='負責管理此專案的設計監造單位名稱（自由輸入）')

    contractor_company_ids = fields.Many2many(
        'res.company', 'supervision_project_contractor_rel',
        'project_id', 'company_id',
        string='承包廠商',
        domain="[('company_type', '=', 'contractor')]",
        help='參與此專案的施工廠商公司')

    # === 專案參與成員（逐帳號可見性） ===
    member_ids = fields.One2many(
        'supervision.project.member', 'project_id',
        string='參與成員',
        help='指派可存取本專案的前台帳號；前台可見性據此過濾（老闆角色除外）')

    member_user_ids = fields.Many2many(
        'res.users',
        compute='_compute_member_user_ids', store=True,
        string='參與成員帳號',
        help='參與成員對應的帳號，供前台 record rule domain 使用')

    @api.depends('member_ids', 'member_ids.user_id')
    def _compute_member_user_ids(self):
        """彙整參與成員帳號，供 ir.rule domain 過濾（沿用 contractor_partner_ids 的 stored-compute 模式）"""
        for project in self:
            project.member_user_ids = project.member_ids.mapped('user_id')

    # === 業主資訊 ===
    # 決定：業主/承辦人維持文字（不改聯絡人關聯）
    authority_name = fields.Char(string='業主/主辦機關', tracking=True)

    authority_contact_name = fields.Char(string='機關承辦人')

    # === 契約資訊 ===
    contract_no = fields.Char(string='契約編號', tracking=True)

    # 決標到訂約這兩個時點，管制表表頭要印（見 construction_review 的計畫書管制表）。
    # 開工／預定完工不在這裡重複定義，用既有的 actual_start_date / contract_end_date。
    award_date = fields.Date(string='得標日期', tracking=True)
    contract_sign_date = fields.Date(string='訂約日期', tracking=True)

    # 比照 management_company_name（管理公司自由輸入）：管制表表頭要的是一行字，
    # 不見得每個營造廠都會在系統裡開公司記錄。
    contractor_company_name = fields.Char(
        string='營造廠商',
        tracking=True,
        help='純文字，管制表表頭列印用；系統內的承包廠商公司記錄請用 contractor_company_ids')

    tender_xml_data = fields.Binary(
        string='原始標單 XML',
        attachment=True,
        help='標單匯入時自動儲存，供後續契約變更 XLSX 匯入使用')
    tender_xml_filename = fields.Char(string='原始標單 XML 檔名')

    contract_amount = fields.Monetary(
        string='契約金額',
        currency_field='currency_id',
        compute='_compute_contract_amount',
        inverse='_inverse_contract_amount',
        store=True,
        tracking=True,
        help='還沒有套用過契約變更單：由契約工項合計自動帶入，也可以手動輸入'
             '（一開始請填訂約總價）。\n'
             '手動輸入的金額和工項合計不一樣時，系統會記成「手動輸入」，之後不再跟著工項變動；\n'
             '取消勾選「契約金額手動輸入」就改回工項合計。\n'
             '套用過契約變更單之後：契約金額＝原始契約金額＋歷次變更的本次變更金額，'
             '不能再直接修改（要改請建立契約變更單）。')

    # 2026-11-20 回復原版（1118 會議，清單 PJ-10）：舊系統的發包金額是獨立欄位、隨時可改。
    # 新系統的契約金額由工項加總，原本「有工項就不能手改、開工後不能手填」；改成可以手改，
    # 用這個旗標記住「現在的金額是人填的」，compute 看到旗標就不再覆蓋。
    contract_amount_manual = fields.Boolean(
        string='契約金額手動輸入',
        tracking=True,
        copy=False,
        help='勾選時，契約金額以手動輸入的為準，不跟著契約工項合計變動。\n'
             '取消勾選，契約金額改回契約工項合計。\n'
             '套用過契約變更單之後這個勾選不再有作用（契約金額改由變更單決定），也不能再改。')

    currency_id = fields.Many2one(
        'res.currency', string='幣別',
        default=lambda self: self.env.company.currency_id)

    # 原始契約金額（R3，18.0.6.15.0）：不另外填。
    # 還沒有套用過契約變更單時一律＝契約金額（compute／inverse／onchange 都同步，寫入也會改回來）；
    # 套用第一張變更單時由 contract.change.order.action_apply 記下套用前那一刻的契約金額，之後固定。
    # 照舊是一般欄位（不是計算欄位）：「套用第一張時固定」要存一個值，改成計算欄位重算時會被蓋掉。
    # 定義於 base，與 original_contract_end_date / original_duration 並列；contract_change 寫入固定值。
    original_contract_amount = fields.Monetary(
        string='原始契約金額',
        currency_field='currency_id',
        tracking=True,
        help='還沒有套用過契約變更單時＝契約金額；套用第一張契約變更單時，'
             '記下套用前的契約金額，之後固定（累計變更金額、50% 管制的分母）。')

    # 歷次發包工程費調整合計（S5，18.0.6.15.0 起不再進任何算式）。
    # 由契約變更單套用時（contract.change.order.action_apply）累加 lump_adjust_amount，只供查看；
    # 有已套用變更單之後的契約金額由 construction_contract_change 照「原始＋歷次本次變更金額」算。
    contract_amount_adjustment = fields.Monetary(
        string='歷次發包工程費調整合計',
        currency_field='currency_id',
        readonly=True,
        tracking=True,
        help='歷次已套用契約變更單「發包工程費調整金額」的合計，只供查看。\n'
             '契約金額不再用它算（有已套用變更單之後＝原始契約金額＋歷次本次變更金額）。\n'
             '由契約變更單套用時自動累加，請勿手動修改。')

    contract_start_date = fields.Date(string='契約開工日', tracking=True)
    contract_end_date = fields.Date(
        string='預定契約完工日',
        tracking=True,
        help='最新調整後完工日，隨進度表啟用自動更新',
    )
    # 第一次啟用進度表時記下（construction_progress 的 _do_activate 寫）。
    # 使用中那一版還能退回草稿，退回後光看進度表狀態看不出啟用過，所以另記一欄。
    progress_ever_activated = fields.Boolean(
        string='進度表啟用過',
        readonly=True,
        copy=False,
        help='第一次啟用進度表時由系統記下。開始施工後，啟用過的工程不能再手動改'
             '契約開工日與預定契約完工日（預定完工日只能經由進度表展延改變）。',
    )
    original_contract_end_date = fields.Date(
        string='原始契約完工日',
        tracking=True,
        readonly=True,
        help='初始契約完工日，作為進度表展延計算基準',
    )

    contract_duration = fields.Integer(
        string='契約工期(日)',
        compute='_compute_contract_duration', store=True)

    @api.depends('contract_start_date', 'contract_end_date')
    def _compute_contract_duration(self):
        for project in self:
            if project.contract_start_date and project.contract_end_date:
                delta = project.contract_end_date - project.contract_start_date
                project.contract_duration = delta.days + 1
            else:
                project.contract_duration = 0

    # 原始核定工期：開工時凍結，不隨展延變動（由 action_construct 設定）
    original_duration = fields.Integer(
        string='原始核定工期(日)',
        default=0,
        tracking=True,
        help='初始核定工期（開工時自動凍結），作為進度表展延計算基準',
    )

    # === 工期展延 ===
    extension_duration = fields.Integer(
        string='累計核准展延工期(日)',
        default=0,
        tracking=True,
        help='由進度表啟用時自動累計，請勿手動修改',
    )

    total_approved_duration = fields.Integer(
        string='總核定工期(日)',
        compute='_compute_total_approved_duration',
        store=True,
        help='原始核定工期 + 核准展延工期',
    )

    @api.depends('original_duration', 'contract_duration', 'extension_duration')
    def _compute_total_approved_duration(self):
        """總核定工期 = 原始核定工期 + 累計核准展延。

        ⚠️ 基數必須用 original_duration（開工時凍結），**不能用 contract_duration**。

        contract_duration 是 contract_end_date − contract_start_date + 1
        （見 _compute_contract_duration），而 contract_end_date 會被進度表啟用
        （progress.schedule 的 _do_activate）推到展延後的日期 —— 也就是說
        **contract_duration 本身已經含了展延**。再加 extension_duration 就是加兩次。

        實例（P11001，2026-08-01 實測）：
            原始工期 150（開工 2021-07-17 → 原始完工 2021-12-13）
            進度表 v3 +16、v4 −2 → 累計展延 14
            正確：150 + 14 = 164（與進度表 v4 的 total_duration 一致）
            舊算法：contract_duration(164，已含展延) + 14 = 178  ✗
        178 這個數字曾被記錄在匯入手冊裡當成「資料填法錯誤」的案例，
        但實測資料填法正確時仍然算出 178 —— 根因一直是這裡。

        `or contract_duration` 是給「尚未開工」的專案用的：original_duration
        由 action_construct 在開工時才凍結，之前是 0，此時退回用當前工期
        （那時也還沒有展延，兩者相等）。
        """
        for project in self:
            base = project.original_duration or project.contract_duration or 0
            project.total_approved_duration = base + (project.extension_duration or 0)

    def _contract_top_tasks(self):
        """計入契約金額的頂層工項（啟用中、沒有上層、不是預備單價項目）。"""
        self.ensure_one()
        return self.task_ids.filtered(
            lambda t: t.active and not t.parent_id
            and not t.exclude_from_contract_amount)

    def _contract_amount_from_tasks(self):
        """照工項算出來的契約金額：頂層工項合計（還沒有套用過契約變更單時用）。

        沒有可加總的工項時回傳 None（沒有東西可算，契約金額只能是手填的）。
        18.0.6.15.0 起不再加「發包工程費調整」（S5）：調整只在套用變更單時才會累加，
        而有已套用變更單之後的契約金額改由 construction_contract_change 照
        「原始契約金額＋歷次本次變更金額」算，這裡用不到它。
        """
        self.ensure_one()
        top_tasks = self._contract_top_tasks()
        if top_tasks:
            return sum(t.planned_amount for t in top_tasks)
        return None

    def _has_applied_change_orders(self):
        """這個工程有沒有已套用的契約變更單（R4：有的話契約金額由變更單決定、不能手改）。

        base 不認得變更單，一律回 False；construction_contract_change 覆寫。
        """
        self.ensure_one()
        return False

    def _sync_original_contract_amount(self):
        """R3：還沒有套用過契約變更單時，原始契約金額一律＝契約金額。

        有已套用變更單的工程不動（原始契約金額在套用第一張時固定）。
        只在數字真的不同時才寫（避免每次重算都留一筆修改紀錄、也避免寫入時又觸發一次重算）。
        """
        for project in self:
            if project._has_applied_change_orders():
                continue
            target = project.contract_amount or 0.0
            if project._contract_amount_differs(project.original_contract_amount, target):
                project.with_context(**{CONTRACT_AMOUNT_SYSTEM_WRITE: True}).original_contract_amount = target

    def _contract_amount_differs(self, amount, other):
        """兩個金額在幣別的最小單位下是否不同。"""
        self.ensure_one()
        currency = self.currency_id or self.env.company.currency_id
        return currency.compare_amounts(amount or 0.0, other or 0.0) != 0

    @api.depends('task_ids.planned_amount', 'task_ids.active', 'task_ids.parent_id',
                 'task_ids.exclude_from_contract_amount', 'contract_amount_manual')
    def _compute_contract_amount(self):
        """還沒有套用過契約變更單時的契約金額：手動輸入優先，沒手填＝頂層工項合計（R2）。

        只加總頂層工項（parent_id=False）；頂層工項的 planned_amount 已遞迴包含所有子孫，
        若加總所有層級的 task 則會重複計算彙總項。
        exclude_from_contract_amount（預備單價項目）：數量單價照留、可被通報單與估驗
        選用，但不計入契約金額（預約式議價新增的單價項目不該推高契約總額）。

        兩種情況保留現值：
        ・contract_amount_manual（手動輸入）：使用者填的金額為準，工項再怎麼變都不覆蓋。
        ・沒有工項：沒有東西可算，保留手填的值。
        算完之後原始契約金額跟著同步（R3）。

        有已套用變更單的工程由 construction_contract_change 覆寫：
        ＝原始契約金額＋歷次已套用變更單的本次變更金額（R4），不走這裡。
        """
        for project in self:
            if not project.contract_amount_manual:
                amount = project._contract_amount_from_tasks()
                if amount is not None:
                    project.contract_amount = amount
            project._sync_original_contract_amount()

    def _inverse_contract_amount(self):
        """手動輸入契約金額：還沒有套用過契約變更單時，任何狀態、有沒有工項都可以改（清單 PJ-10）。

        填的金額和工項算出來的不一樣 → 記成手動輸入，compute 之後不再覆蓋；
        填的剛好等於工項合計 → 不算手動（前台存檔會把沒改的金額原樣送回來，不能因此被記成手動）。
        沒有工項時不記旗標：之後匯入工項，照舊改由工項合計帶入。
        原始契約金額跟著同步（R3）。
        有已套用變更單之後不能改（write() 先擋，R4）；原樣送回來的值放行，這裡不碰旗標
        （契約金額由變更單決定，手動輸入的旗標已經沒有作用）。
        """
        for project in self:
            if project._has_applied_change_orders():
                continue
            amount = project._contract_amount_from_tasks()
            if amount is not None:
                project.contract_amount_manual = project._contract_amount_differs(
                    project.contract_amount, amount)
            project._sync_original_contract_amount()

    @api.onchange('contract_amount')
    def _onchange_contract_amount_manual_flag(self):
        """表單上一改金額就把「手動輸入」勾起來，讓使用者存檔前就看得到。存檔時以 inverse 為準。"""
        for project in self:
            amount = project._contract_amount_from_tasks()
            if amount is not None:
                project.contract_amount_manual = project._contract_amount_differs(
                    project.contract_amount, amount)
            if not project._has_applied_change_orders():
                project.original_contract_amount = project.contract_amount or 0.0

    @api.onchange('contract_amount_manual')
    def _onchange_contract_amount_manual_off(self):
        """取消勾選「手動輸入」：表單上的金額立刻改回工項合計（原始契約金額跟著）。"""
        for project in self:
            if project.contract_amount_manual:
                continue
            amount = project._contract_amount_from_tasks()
            if amount is not None:
                project.contract_amount = amount
            if not project._has_applied_change_orders():
                project.original_contract_amount = project.contract_amount or 0.0

    def _check_contract_amount_editable(self, vals):
        """R4：有已套用的契約變更單之後，契約金額與「手動輸入」都不能直接改（寫入端才是權威）。

        只擋「真的會變」的寫入：表單、前台存檔把沒改的值原樣送回來不算。
        系統路徑帶 CONTRACT_AMOUNT_SYSTEM_WRITE 放行。
        """
        if self.env.context.get(CONTRACT_AMOUNT_SYSTEM_WRITE):
            return
        if 'contract_amount' not in vals and 'contract_amount_manual' not in vals:
            return
        for project in self:
            if not project._has_applied_change_orders():
                continue
            changed = False
            if 'contract_amount' in vals and project._contract_amount_differs(
                    vals.get('contract_amount') or 0.0, project.contract_amount):
                changed = True
            if ('contract_amount_manual' in vals
                    and bool(vals.get('contract_amount_manual')) != bool(project.contract_amount_manual)):
                changed = True
            if changed:
                raise UserError('%s\n（工程：%s）' % (CONTRACT_AMOUNT_LOCKED_MSG, project.display_name))

    # === 實際日期 ===
    actual_start_date = fields.Date(string='實際開工日', tracking=True)
    actual_end_date = fields.Date(string='實際完工日', tracking=True)

    actual_duration = fields.Integer(
        string='實際工期(日)',
        compute='_compute_actual_duration', store=True)

    @api.depends('actual_start_date', 'actual_end_date')
    def _compute_actual_duration(self):
        for project in self:
            if project.actual_start_date and project.actual_end_date:
                delta = project.actual_end_date - project.actual_start_date
                project.actual_duration = delta.days + 1
            else:
                project.actual_duration = 0

    # === 人員資訊 ===
    supervision_engineer_id = fields.Many2one(
        'res.users', string='監造工程師',
        domain="[('company_id', '=', company_id)]",
        tracking=True)

    site_manager_id = fields.Many2one(
        'res.users', string='工地主任',
        help='施工廠商指派的工地主任')

    project_leader_id = fields.Many2one(
        'res.users', string='專案負責人',
        tracking=True,
        help='負責審核及核定此工程案件契約變更單的人員')

    # === 活動指派設定 ===
    activity_default_user_id = fields.Many2one(
        'res.users', string='預設活動負責人',
        help='未指定專屬負責人時，活動預設指派給此人')
    activity_test_user_id = fields.Many2one(
        'res.users', string='檢試驗負責人',
        help='檢試驗相關活動的負責人')
    activity_inspection_user_id = fields.Many2one(
        'res.users', string='自主檢查負責人',
        help='自主檢查相關活動的負責人')

    def _get_activity_user(self, activity_category='default'):
        """
        取得活動指派對象

        優先順序：專屬負責人 > 預設負責人 > 監造工程師 > 專案負責人
        :param activity_category: 'test', 'inspection', 'default'
        """
        self.ensure_one()
        if activity_category == 'test' and self.activity_test_user_id:
            return self.activity_test_user_id
        if activity_category == 'inspection' and self.activity_inspection_user_id:
            return self.activity_inspection_user_id
        if self.activity_default_user_id:
            return self.activity_default_user_id
        if self.supervision_engineer_id:
            return self.supervision_engineer_id
        return self.user_id or self.env.user

    # === 工程位置 ===
    location = fields.Char(string='工程地點')
    location_detail = fields.Text(string='詳細位置說明')
    latitude = fields.Float(string='緯度', digits=(10, 7))
    longitude = fields.Float(string='經度', digits=(10, 7))

    @api.constrains('latitude', 'longitude')
    def _check_project_coordinates(self):
        """工程案件座標範圍檢查。

        原本完全沒有這道關卡（supervision.photo 有、專案沒有），使用者實際填過
        經緯度顛倒的值（緯度 121.51，超過 90 根本不是合法緯度）而系統照收。

        影響不只是後台地圖以專案為中心時會飛到錯的位置：工程告示牌照片會
        **繼承**這組座標（construction_photo/models/supervision_project.py 的
        _get_photo_fallback_geo），一筆錯值會擴散到每一張告示牌照片。

        0.0 視為未填直接放行 —— 這兩個欄位是純 Float 無預設值，系統裡大量
        專案本來就是 0，把 0 當非法會擋掉正常操作。寫法與
        construction_photo/models/supervision_photo.py 的 _check_gps_coordinates 一致。
        """
        for project in self:
            if project.latitude and not -90 <= project.latitude <= 90:
                raise ValidationError('緯度必須在 -90 到 90 之間！')
            if project.longitude and not -180 <= project.longitude <= 180:
                raise ValidationError('經度必須在 -180 到 180 之間！')

    # === 狀態管理 ===
    state = fields.Selection([
        ('draft', '未開始'),
        ('construction', '施工中'),
        ('completion', '已竣工'),
        ('acceptance', '驗收中'),
        ('closed', '已結案'),
        ('suspended', '停工'),
        ('terminated', '終止'),
        ('correction', '更正中'),
    ], string='狀態', default='draft', tracking=True, index=True)

    # 停工／復工／終止的紀錄（2026-12-20）：停工可多次，一次一列；終止只有一次，記在工程上。
    # 按鈕開精靈問日期；日期事後都可以在表單上改（停工紀錄頁籤、終止日期欄）。
    suspension_ids = fields.One2many(
        'supervision.project.suspension', 'project_id', string='停工紀錄')
    termination_date = fields.Date(
        string='終止日期', tracking=True, copy=False,
        help='按「終止」時填的日期；之後可以在這裡改')

    pre_correction_state = fields.Char(
        string='更正前狀態', readonly=True, copy=False,
        help='提出更正前的原始狀態，完成更正後自動回復')
    correction_submitted_date = fields.Datetime(
        string='提出更正時間', readonly=True, copy=False)

    # === 初始化設定指標 ===
    INIT_STATUS_SELECTION = [
        ('pending', '待設定'),
        ('done', '已完成'),
        ('not_required', '不適用'),
    ]

    init_equipment_status = fields.Selection(
        INIT_STATUS_SELECTION, string='人機管理', default='pending')
    init_inspection_status = fields.Selection(
        INIT_STATUS_SELECTION, string='自主檢查', default='pending')
    init_test_status = fields.Selection(
        INIT_STATUS_SELECTION, string='檢試驗設定', default='pending')
    init_template_status = fields.Selection(
        INIT_STATUS_SELECTION, string='樣板', default='pending')
    init_schedule_status = fields.Selection(
        INIT_STATUS_SELECTION, string='進度表', default='pending')
    init_prefix_status = fields.Selection(
        INIT_STATUS_SELECTION, string='編號前綴設定', default='pending')

    # === 初始化循序確認 ===
    INIT_STEP_ORDER = ['equipment', 'inspection', 'prefix', 'test', 'template', 'schedule']

    init_current_step = fields.Selection([
        ('equipment', '人機管理'),
        ('inspection', '自主檢查'),
        ('prefix', '編號前綴設定'),
        ('test', '檢試驗'),
        ('template', '樣板'),
        ('schedule', '進度表'),
        ('done', '全部完成'),
    ], compute='_compute_init_current_step', string='當前初始化步驟')

    all_init_done = fields.Boolean(
        compute='_compute_init_current_step', string='初始化全部完成')

    # === 初始化數量統計 ===
    init_equipment_count = fields.Integer(
        compute='_compute_init_counts', string='人機項目數')
    init_inspection_count = fields.Integer(
        compute='_compute_init_counts', string='自主檢查類型數')
    init_test_count = fields.Integer(
        compute='_compute_init_counts', string='檢試驗項目數')
    init_template_count = fields.Integer(
        compute='_compute_init_counts', string='樣板數')
    init_prefix_count = fields.Integer(
        compute='_compute_init_counts', string='編號前綴數')

    @api.depends('init_equipment_status', 'init_inspection_status', 'init_prefix_status',
                 'init_test_status', 'init_template_status', 'init_schedule_status')
    def _compute_init_current_step(self):
        for rec in self:
            current = 'done'
            for step in self.INIT_STEP_ORDER:
                if getattr(rec, f'init_{step}_status') == 'pending':
                    current = step
                    break
            rec.init_current_step = current
            rec.all_init_done = (current == 'done')

    def _compute_init_counts(self):
        """安全計算各初始化功能的記錄數量（模組未安裝、或看的人沒有那個模型的讀取權時回傳 0）

        2026-11-26：後台唯讀的角色帳號（老闆、主管的電腦帳號）沒有人員機具設定、編號前綴設定的讀取權，
        原本一打開工程表單就 AccessError——這幾個數字只是「初始設定」區塊的提示，讀不到就當 0。
        """
        def safe_count(model_name, domain):
            if model_name in self.env and self.env[model_name].has_access('read'):
                return self.env[model_name].search_count(domain)
            return 0

        for rec in self:
            pid = rec.id
            rec.init_equipment_count = safe_count(
                'personnel.type', [])
            rec.init_inspection_count = safe_count(
                'self.inspection.type', [('project_id', '=', pid)])
            rec.init_test_count = safe_count(
                'supervision.test.standard', [('project_id', '=', pid)])
            rec.init_template_count = safe_count(
                'document.template', [('project_id', '=', pid)])
            rec.init_prefix_count = safe_count(
                'defect.improvement.prefix.config', [('project_id', '=', pid)])

    # === 初始化設定動作 ===
    def _init_set_status(self, field_name, value):
        """通用：設定初始化狀態"""
        self.ensure_one()
        self[field_name] = value

    def _init_goto(self, model_name, display_name, project_field='project_id'):
        """通用：跳轉到功能 list view"""
        self.ensure_one()
        # 檢查目標模組是否已安裝
        if model_name not in self.env:
            raise UserError(
                f'「{display_name}」功能模組尚未安裝，請先安裝對應模組。'
            )
        action = {
            'type': 'ir.actions.act_window',
            'name': display_name,
            'res_model': model_name,
            'view_mode': 'list,form',
        }
        if project_field:
            action['domain'] = [(project_field, '=', self.id)]
            action['context'] = {f'default_{project_field}': self.id}
        return action

    # 人機管理（全域設定，不按 project 過濾）
    def action_init_goto_equipment(self):
        return self._init_goto('personnel.type', '人員機具設定', project_field=None)

    def action_init_done_equipment(self):
        self._init_set_status('init_equipment_status', 'done')

    def action_init_skip_equipment(self):
        self._init_set_status('init_equipment_status', 'not_required')

    # 自主檢查
    def action_init_goto_inspection(self):
        return self._init_goto('self.inspection.type', '自主檢查設定')

    def action_init_done_inspection(self):
        self._init_set_status('init_inspection_status', 'done')

    def action_init_skip_inspection(self):
        self._init_set_status('init_inspection_status', 'not_required')

    # 檢試驗設定
    def action_init_goto_test(self):
        return self._init_goto('supervision.test.standard', '檢試驗設定')

    def action_init_done_test(self):
        self._init_set_status('init_test_status', 'done')

    def action_init_skip_test(self):
        self._init_set_status('init_test_status', 'not_required')

    # 樣板
    def action_init_goto_template(self):
        return self._init_goto('document.template', '樣板管理', project_field=None)

    def action_init_done_template(self):
        self._init_set_status('init_template_status', 'done')

    def action_init_skip_template(self):
        self._init_set_status('init_template_status', 'not_required')

    # 編號前綴設定
    def action_init_goto_prefix(self):
        return self._init_goto('defect.improvement.prefix.config', '編號前綴設定')

    def action_init_done_prefix(self):
        self._init_set_status('init_prefix_status', 'done')

    def action_init_skip_prefix(self):
        self._init_set_status('init_prefix_status', 'not_required')

    # 進度表
    def action_init_goto_schedule(self):
        return self._init_goto('progress.schedule', '進度表')

    def action_init_done_schedule(self):
        self._init_set_status('init_schedule_status', 'done')

    def action_init_skip_schedule(self):
        self._init_set_status('init_schedule_status', 'not_required')

    # 回上一步
    def action_init_go_back(self):
        """回到上一步確認"""
        self.ensure_one()
        order = self.INIT_STEP_ORDER
        # 找到當前步驟的索引
        current_idx = len(order)  # 預設：全部完成
        for i, step in enumerate(order):
            if getattr(self, f'init_{step}_status') == 'pending':
                current_idx = i
                break
        if current_idx <= 0:
            raise UserError('已經是第一步了')
        prev_step = order[current_idx - 1]
        self._init_set_status(f'init_{prev_step}_status', 'pending')

    # === 預算與成本 ===
    budget_amount = fields.Monetary(
        string='預算金額', currency_field='currency_id')

    actual_cost = fields.Monetary(
        string='實際成本', currency_field='currency_id',
        compute='_compute_actual_cost', store=True)

    budget_usage_rate = fields.Float(
        string='預算使用率 (%)',
        compute='_compute_budget_usage_rate', store=True)

    @api.depends('task_ids.actual_amount', 'task_ids.active', 'task_ids.parent_id',
                 'task_ids.exclude_from_contract_amount')
    def _compute_actual_cost(self):
        """只加總頂層工項（跟契約金額同一套 _contract_top_tasks）。

        頂層工項的 actual_amount 已遞迴包含所有子孫；18.0.6.21.0 以前把每一層都加，
        有幾層就重複算幾次（淡五號 19,906,700 變成 57,424,211）。
        """
        for project in self:
            project.actual_cost = sum(project._contract_top_tasks().mapped('actual_amount'))

    @api.depends('budget_amount', 'actual_cost')
    def _compute_budget_usage_rate(self):
        for project in self:
            if project.budget_amount:
                project.budget_usage_rate = (project.actual_cost / project.budget_amount) * 100
            else:
                project.budget_usage_rate = 0.0

    # === 關聯欄位 ===
    document_ids = fields.One2many(
        'supervision.document', 'project_id', string='相關文件')

    document_count = fields.Integer(
        string='文件數', compute='_compute_document_count')

    @api.depends('document_ids')
    def _compute_document_count(self):
        for project in self:
            project.document_count = len(project.document_ids)

    # === 工程檔案資料夾 ===
    folder_ids = fields.One2many(
        'supervision.folder', 'project_id', string='工程資料夾')

    folder_count = fields.Integer(
        string='資料夾數', compute='_compute_folder_count')

    @api.depends('folder_ids')
    def _compute_folder_count(self):
        for project in self:
            project.folder_count = len(project.folder_ids)

    # === 工項統計 ===
    task_count = fields.Integer(
        string='工項數', compute='_compute_task_statistics')

    assigned_task_count = fields.Integer(
        string='已分配工項', compute='_compute_task_statistics')

    completed_task_count = fields.Integer(
        string='已完成工項', compute='_compute_task_statistics')

    @api.depends('task_ids', 'task_ids.assigned_company_id', 'task_ids.assignment_state')
    def _compute_task_statistics(self):
        for project in self:
            tasks = project.task_ids
            project.task_count = len(tasks)
            project.assigned_task_count = len(tasks.filtered(lambda t: t.assigned_company_id))
            project.completed_task_count = len(tasks.filtered(
                lambda t: t.assignment_state in ('completed', 'accepted')))

    # === 備註 ===
    notes = fields.Html(string='備註說明')

    # === SQL 約束 ===
    _sql_constraints = [
        ('code_unique', 'UNIQUE(code)', '工程編號必須唯一！'),
        # 2026-11-22 加回（使用者決定，清單 PJ-12）：11-20 曾照 1118 會議拿掉；舊系統 130 個工程裡只有 2 個
        # 完工日早於開工日（1 個測試、1 個打錯），留著當防呆。兩個日期有一個沒填就不比。
        ('contract_dates_check',
         'CHECK(contract_end_date >= contract_start_date)',
         '契約完工日必須晚於或等於開工日！'),
    ]

    # === 開工後（而且進度表啟用過）契約日期不能手動改 ===
    def _contract_date_changes(self, vals):
        """回傳這次寫入真的會改到契約日期的工程（值沒變的不算，重跑匯入時常見）"""
        keys = [k for k in CONTRACT_DATE_FIELDS if k in vals]
        if not keys:
            return self.browse()
        changed = self.browse()
        for project in self:
            for k in keys:
                if fields.Date.to_date(vals[k]) != project[k]:
                    changed |= project
                    break
        return changed

    def _check_contract_dates_editable(self, vals):
        """開始施工後、進度表啟用過的工程：契約開工日與預定契約完工日不能手動改。

        後台表單、提出更正（state=correction）、前台工程資訊都走 write()，在這裡一起擋；
        沒有解開的方法（跟舊系統一樣），開工後才發現日期錯只能由系統管理者在資料庫處理。
        進度表啟用時寫回展延後的完工日是正規路徑，帶 CONTRACT_DATES_SYSTEM_WRITE 放行。
        """
        if self.env.context.get(CONTRACT_DATES_SYSTEM_WRITE):
            return
        locked = self._contract_date_changes(vals).filtered(
            lambda p: p.state != 'draft' and p.progress_ever_activated)
        if locked:
            raise UserError(
                '以下工程已開始施工且進度表啟用過，契約開工日與預定契約完工日不能再手動修改：\n'
                + '\n'.join('- %s' % (p.display_name,) for p in locked)
                + '\n預定契約完工日只能經由進度表展延（建立新版本、填核准展延工期後啟用）改變。'
            )

    def write(self, vals):
        if any(k in vals for k in CONTRACT_DATE_FIELDS):
            self._check_contract_dates_editable(vals)
        self._check_contract_amount_editable(vals)
        result = super().write(vals)
        # R3：原始契約金額不另外填。還沒有套用過變更單的工程，有人直接寫了原始契約金額
        # （舊版匯入工具、別的程式）→ 改回＝契約金額。系統路徑（記下套用前金額、migration）不改。
        if ('original_contract_amount' in vals
                and not self.env.context.get(CONTRACT_AMOUNT_SYSTEM_WRITE)):
            self._sync_original_contract_amount()
        return result

    # === 狀態動作 ===
    def action_approve(self):
        """開始施工"""
        for project in self:
            if project.state != 'draft':
                raise UserError('只有未開始狀態可以開始施工')
            # 2026-11-20 回復原版（1118 會議）：拿掉「要先有契約開工日」「六項初始化不可未完成」兩個前置條件。
            # 舊系統開工只是切換狀態、沒有前置條件；初始化精靈留著當引導，不再擋開工。
            # 沒有契約工項不能開始施工（開工＝契約定案，前台日誌、通報單明細的「未開始不能用」以此為前提）
            if not self.env['project.task'].with_context(active_test=False).search_count(
                    [('project_id', '=', project.id)], limit=1):
                raise ValidationError('這個工程還沒有任何契約工項，請先匯入或建立契約工項再開始施工')

            # 凍結原始完工日、工期。
            # 原始契約金額不在開工時凍結（18.0.6.15.0，R3）：還沒有套用過變更單時它一律＝契約金額，
            # 到套用第一張契約變更單時才固定（contract.change.order.action_apply）。
            if not project.original_contract_end_date and project.contract_end_date:
                project.original_contract_end_date = project.contract_end_date
            if not project.original_duration and project.contract_duration:
                project.original_duration = project.contract_duration

            project.state = 'construction'
            if not project.actual_start_date:
                project.actual_start_date = fields.Date.today()

    def action_complete(self):
        """竣工"""
        for project in self:
            if project.state != 'construction':
                raise UserError('只有施工中狀態可以竣工')
            project.state = 'completion'
            if not project.actual_end_date:
                project.actual_end_date = fields.Date.today()

    def action_accept(self):
        """進入驗收"""
        for project in self:
            if project.state != 'completion':
                raise UserError('只有已竣工狀態可以進入驗收')
            project.state = 'acceptance'

    def action_close(self):
        """結案"""
        for project in self:
            if project.state != 'acceptance':
                raise UserError('只有驗收中狀態可以結案')
            project.state = 'closed'

    # --- 停工／復工／終止（2026-12-20 起留紀錄）---
    # 按鈕開精靈問日期；真正的動作是下面帶參數的方法（不帶日期＝今天，RPC 照舊叫得動）。
    def _open_state_wizard(self, mode, title):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': title,
            'res_model': 'supervision.project.state.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_project_id': self.id, 'default_mode': mode},
        }

    def action_open_suspend_wizard(self):
        return self._open_state_wizard('suspend', '停工')

    def action_open_resume_wizard(self):
        return self._open_state_wizard('resume', '復工')

    def action_open_terminate_wizard(self):
        return self._open_state_wizard('terminate', '終止')

    def action_suspend(self, suspend_date=None, reason=None):
        """停工：新增一筆未復工的停工紀錄。"""
        reason = (reason or '').strip()
        for project in self:
            if project.state not in ('construction', 'completion'):
                raise UserError('只有施工中或已竣工狀態可以停工')
            if not reason:
                raise UserError('請填寫停工原因')
            day = fields.Date.to_date(suspend_date) or fields.Date.context_today(project)
            # 狀態與紀錄同一次 write：分兩次寫，中間那一刻會被一致性約束擋下
            project.write({
                'state': 'suspended',
                'suspension_ids': [Command.create({'suspend_date': day, 'reason': reason})],
            })
        return True

    def action_resume(self, resume_date=None):
        """復工：補上未復工那一筆的復工日。"""
        for project in self:
            if project.state != 'suspended':
                raise UserError('只有停工狀態可以復工')
            open_line = project.suspension_ids.filtered(lambda s: not s.resume_date)
            if not open_line:
                raise UserError('找不到未復工的停工紀錄。請先在「停工紀錄」頁籤補上這次停工的停工日與原因，再按復工。')
            day = fields.Date.to_date(resume_date) or fields.Date.context_today(project)
            project.write({
                'state': 'construction',
                'suspension_ids': [Command.update(open_line.id, {'resume_date': day})],
            })
        return True

    def action_terminate(self, termination_date=None):
        """終止：記下終止日期。停工中被終止的，那一筆停工紀錄復工日留空、天數算到終止日期。"""
        for project in self:
            if project.state in ('closed', 'terminated'):
                raise UserError('已結案或已終止的專案無法再次終止')
            day = fields.Date.to_date(termination_date) or fields.Date.context_today(project)
            project.write({'state': 'terminated', 'termination_date': day})
        return True

    @api.constrains('state', 'termination_date', 'suspension_ids', 'actual_start_date')
    def _check_suspension_state(self):
        for project in self:
            project._check_suspension_consistency()

    def _check_suspension_consistency(self):
        """停工紀錄、終止日期要跟狀態對得上。

        * 未復工的紀錄最多一筆，而且只有停工（或停工中被終止）的工程可以有。
        * 終止日期只有已終止的工程能填；停工紀錄的日期都不能晚於終止日期。
        刻意不在這裡要求「停工一定有未復工紀錄」「終止一定有終止日期」：同事的測試夾具與舊資料會直接寫
        state（不走按鈕），硬擋會讓它們全部建不起來。按鈕一定會帶出紀錄；表單上終止日期在已終止時必填；
        停工狀態沒有紀錄的（舊資料）按復工會請人先補登。
        停工紀錄本身被修改時（復工日清空等）也會呼叫這裡。
        """
        self.ensure_one()
        open_lines = self.suspension_ids.filtered(lambda s: not s.resume_date)
        if len(open_lines) > 1:
            raise ValidationError(
                f'{self.display_name}：同時有 {len(open_lines)} 筆未填復工日的停工紀錄，最多只能有一筆')
        if open_lines and self.state not in ('suspended', 'terminated'):
            raise ValidationError(
                f'{self.display_name}：有未填復工日的停工紀錄（停工日 {open_lines.suspend_date}），'
                '但工程不是停工狀態。請填上復工日。')
        if self.state == 'terminated' and self.termination_date:
            late = self.suspension_ids.filtered(
                lambda s: s.suspend_date > self.termination_date
                or (s.resume_date and s.resume_date > self.termination_date))
            if late:
                raise ValidationError(
                    f'{self.display_name}：停工紀錄（停工日 {late[0].suspend_date}）晚於終止日期 '
                    f'{self.termination_date}')
            if self.actual_start_date and self.termination_date < self.actual_start_date:
                raise ValidationError(
                    f'終止日期（{self.termination_date}）不可早於實際開工日（{self.actual_start_date}）')
        elif self.termination_date:
            raise ValidationError(f'{self.display_name}：還沒終止的工程不能填終止日期')

    # === 檢視動作 ===
    def action_view_documents(self):
        """查看文件"""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': '應交文件管制表',
            'res_model': 'supervision.document',
            'view_mode': 'list,form',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
        }

    def action_view_folders(self):
        """查看本工程的檔案資料夾"""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': '工程資料夾',
            'res_model': 'supervision.folder',
            'view_mode': 'list,form',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
        }

    def action_create_standard_folders(self):
        """「建立標準資料夾」按鈕：補建缺的，並回報結果。

        開案時已經自動建過一次（見 create()），這顆按鈕留給兩種補救情境：
        - 自動建立之前就存在的舊案件
        - 文件分類樹之後新增了節點，回頭把缺的補上
        可重複按，已存在的略過。
        """
        self.ensure_one()
        created = self._create_standard_folders()
        if created:
            message = '已建立 %s 個資料夾，本工程目前共 %s 個。' % (
                created,
                self.env['supervision.folder'].search_count([('project_id', '=', self.id)]))
        else:
            message = '標準資料夾都已存在，沒有需要新增的。'
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': '完成',
                'message': message,
                'type': 'success',
                'sticky': False,
                # 重新載入，讓「資料夾」smart button 的數字立刻更新。
                # next 不經 clean_action，所以只能放不需要 views 的動作；
                # client action reload 沒有這個問題（act_window 就必須自帶 views）。
                'next': {'type': 'ir.actions.client', 'tag': 'reload'},
            },
        }

    def _create_standard_folders(self):
        """依文件分類樹產生標準資料夾（已存在的略過），回傳新建幾個。

        標準資料夾範本不另存一份清單，直接拿 supervision.document.category
        整棵樹來生成：維護分類樹＝維護範本，只有一個維護點。

        兩種節點：
        - 分類節點：資料夾填 source_category_id 指回來源分類，
          丟進去的檔案自動帶上該分類
        - extra_folder_names 產生的附加子資料夾：不是文件種類（例如通報單
          底下的「通報單掃描」），**不填** source_category_id，
          由 _inherited_category() 沿樹往上繼承上層分類

        可重複執行：已存在的同名資料夾略過，只補缺的。
        """
        self.ensure_one()
        Category = self.env['supervision.document.category']
        Folder = self.env['supervision.folder']
        created = 0

        def walk(categories, parent_folder):
            nonlocal created
            for category in categories.sorted(lambda c: (c.sequence, c.name)):
                if not category.create_folder or not category.active:
                    continue
                folder = Folder.search([
                    ('project_id', '=', self.id),
                    ('parent_id', '=', parent_folder.id or False),
                    ('name', '=', category.name),
                ], limit=1)
                if not folder:
                    folder = Folder.create({
                        'name': category.name,
                        'project_id': self.id,
                        'parent_id': parent_folder.id or False,
                        'source_category_id': category.id,
                        'sequence': category.sequence,
                    })
                    created += 1
                elif not folder.source_category_id:
                    # 使用者先手建了同名資料夾：補上分類對應，不重複建一個
                    folder.source_category_id = category.id

                for raw_name in (category.extra_folder_names or '').split(','):
                    extra_name = raw_name.strip()
                    if not extra_name:
                        continue
                    if not Folder.search([
                        ('project_id', '=', self.id),
                        ('parent_id', '=', folder.id),
                        ('name', '=', extra_name),
                    ], limit=1):
                        Folder.create({
                            'name': extra_name,
                            'project_id': self.id,
                            'parent_id': folder.id,
                        })
                        created += 1

                walk(category.child_ids, folder)

        walk(Category.search([('parent_id', '=', False)]), Folder.browse())
        return created

    def action_view_tasks(self):
        """查看工項（含匯入的工項）"""
        self.ensure_one()
        
        tree_view_id = self.env.ref('construction_supervision_base.view_task_tree_project_specific').id
        
        return {
            'type': 'ir.actions.act_window',
            'name': f'{self.name} - 契約工項',
            'res_model': 'project.task',
            'view_mode': 'list,form',
            'views': [(tree_view_id, 'list'), (False, 'form')],
            'domain': [('project_id', '=', self.id)],
            'context': {
                'default_project_id': self.id,
            },
        }

    def action_import_tender(self):
        """開啟契約標單匯入精靈"""
        self.ensure_one()
        
        return {
            'type': 'ir.actions.act_window',
            'name': '匯入契約標單',
            'res_model': 'tender.import.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_project_id': self.id,
            },
        }

    def action_resequence_tasks(self):
        """一鍵重新整理工項排序：以樹狀 DFS 重編整個專案的 sequence。
        用於修復歷史契約變更造成的跨彙總項排序錯亂。"""
        self.ensure_one()
        if not self.task_ids:
            raise UserError('此工程尚未建立契約工項，無法整理排序。')
        self.env['project.task']._resequence_project_sequence(self.id)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': '工項排序已整理',
                'message': '已依階層重新整理工項顯示順序。',
                'type': 'success',
                'sticky': False,
            },
        }

    # === CRUD 覆寫 ===
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('code', '/') == '/':
                vals['code'] = self.env['ir.sequence'].next_by_code('supervision.project') or '/'
        projects = super().create(vals_list)

        # 開案就把標準資料夾建好：不能指望有人記得去按按鈕。
        # 沒有資料夾的話，前台上傳（不提供建立資料夾）會沒有目標可選，
        # 各業務單據的附件也只能一路長出零散的資料夾。
        # 實測建 46 個約 420 ms，屬於一次性成本。
        # 大量匯入／測試要跳過時傳 context skip_standard_folders=True。
        if not self.env.context.get('skip_standard_folders'):
            for project in projects:
                project._create_standard_folders()

        return projects

    def unlink(self):
        for project in self:
            if project.state != 'draft':
                raise UserError(
                    f'工程案件「{project.name}」已開始施工，無法刪除。\n'
                    '如需修正資料，請使用「提出更正」功能；如需停用，請使用「封存」功能。'
                )
        # project.task.project_id 在 Odoo 18 是 computed field，DB 層為 SET NULL，
        # 必須在刪除工程案件（project.project）前明確刪除所有契約工項
        tasks = self.env['project.task'].with_context(active_test=False).search([
            ('project_id', 'in', self.ids)
        ])
        if tasks:
            # 整個工程要刪：同工程的單據對這些工項的引用（檢試驗項目的關聯契約工項等）不算阻擋
            tasks.with_context(unlinking_project_ids=self.ids).unlink()
        return super().unlink()

    def action_submit_correction(self):
        self.ensure_one()
        if self.state not in ('construction', 'completion', 'acceptance'):
            raise UserError('只有施工中、已竣工、驗收中的專案可以提出更正')
        self.write({
            'pre_correction_state': self.state,
            'correction_submitted_date': fields.Datetime.now(),
            'state': 'correction',
        })

    def action_complete_correction(self):
        self.ensure_one()
        if self.state != 'correction':
            return
        self.write({
            'state': self.pre_correction_state or 'construction',
            'pre_correction_state': False,
            'correction_submitted_date': False,
        })

    def _auto_complete_correction(self):
        """Cron：超過1天的更正中專案自動回復原狀態"""
        deadline = fields.Datetime.now() - timedelta(days=1)
        overdue = self.search([
            ('state', '=', 'correction'),
            ('correction_submitted_date', '<=', deadline),
        ])
        for project in overdue:
            project.action_complete_correction()

    @api.depends('code', 'name')
    def _compute_display_name(self):
        # 顯示為 [code] name（Odoo 18 以 _compute_display_name 取代已移除的 name_get）
        for project in self:
            if project.code:
                project.display_name = f'[{project.code}] {project.name or ""}'.rstrip()
            else:
                project.display_name = project.name or ''
