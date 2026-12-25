# -*- coding: utf-8 -*-
from datetime import datetime, timedelta

import pytz
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_round, is_html_empty

from .qy_todo_log import (
    IMPORTANCE, SCHEDULE_FIRST, SCHEDULE_MOVE, SCHEDULE_POSTPONE, SCHEDULE_UNSCHEDULE, URGENCY,
)
from .week_utils import (
    DAY_CONTEXT_KEY, LAST_DAY_OFFSET, MONTH_SLOTS, MONTH_START_CONTEXT_KEY, PLAN_SLOTS, SLOT_WAITING,
    WEEK_START_CONTEXT_KEY,
    date_of_month_slot, date_of_slot, month_end_of, month_slot_of, month_start_of, month_weeks,
    slot_of, to_date, week_start_of,
)

# 看板卡片的排序：緊急程度優先，其次重要性
URGENCY_SCORE = {'flexible': 0, 'standard': 10, 'urgent': 20}
IMPORTANCE_SCORE = {'normal': 0, 'important': 5}
# 緊急程度看板的欄順序：最急的排最左（欄位選項本身的順序是彈性→標準→緊急）
URGENCY_BOARD_ORDER = [value for value, _label in reversed(URGENCY)]

LOG_DONE = 'done'
LOG_CANCELLED = 'cancelled'

INBOX_MODEL = 'qy.todo.inbox'

# 原生待辦事項（沒有專案的私人任務）：已經結束、不用搬的狀態；打星號＝priority 這個值
NATIVE_TODO_CLOSED_STATES = ('1_done', '1_canceled')
NATIVE_TODO_STARRED = '1'

# context：呼叫端指定這次改計畫日期算哪一種排程紀錄、原因是什麼（不給就依日期前後自動判斷）
SCHEDULE_KIND_CONTEXT_KEY = 'qy_schedule_kind'
SCHEDULE_REASON_CONTEXT_KEY = 'qy_schedule_reason'
# 外層 write 已經在記排程紀錄；「排在哪一天」的 inverse 會再寫一次計畫日期，那一次不要重複記
SCHEDULE_LOGGING_CONTEXT_KEY = 'qy_schedule_logging'
# 寫到這幾個欄位，計畫日期就可能變（後兩個是週看板、月看板拖卡片時寫的欄位）
SCHEDULE_FIELDS = ('qy_plan_date', 'qy_plan_slot', 'qy_month_slot')

# 每日預估工時的負荷門檻：一天的工作時數（行事曆沒設時用 8）；超過它乘上這個倍數算「排太滿」
DEFAULT_DAILY_HOURS = 8.0
DAILY_OVERLOAD_FACTOR = 1.125

# 原生日曆右側清單最多列幾筆逾期：再多會把畫面這段期間的待辦擠到看不見
# （8069 的 admin 有 2,112 筆逾期，本週的 14 筆要往下捲十幾萬 px；使用者 12-01 選這個做法）。
# 原本 5 筆：後台大字（20px）的筆電 1280×720 上清單框只有 40vh，本期只露出小標，使用者 12-02 選改 3 筆
OVERDUE_PANEL_LIMIT = 3

# 待辦的「時間」（可不填）：選項每 15 分鐘一格，值就是 'HH:MM'
DUE_TIME_STEP_MINUTES = 15
DUE_TIME_FORMAT = '%H:%M'
DUE_TIME_OPTIONS = [
    ('%02d:%02d' % (hour, minute), '%02d:%02d' % (hour, minute))
    for hour in range(24) for minute in range(0, 60, DUE_TIME_STEP_MINUTES)
]
DEFAULT_TIMEZONE = 'UTC'
# 到時間的通知：排程每 5 分鐘看一次（data/cron.xml）。到期超過這麼久還沒發的就不補發，
# 只記成已處理（例如排程停過、或補填了一個早就過去的時間），免得一次跳出一堆過期的提示
NOTIFY_STALE_AFTER = timedelta(hours=1)
# 改到這幾個欄位，通知就要重新算（之前發過的不算數）
NOTIFY_RESET_FIELDS = ('date_deadline', 'qy_due_time', 'qy_notify', 'user_id')
NOTIFY_BUS_TYPE = 'simple_notification'
ODOOBOT_PARTNER_XMLID = 'base.partner_root'

# ---- 到期狀況與逾期罰款（1.10.0；1209 會議老闆：「即將逾期的比逾期的重要」「以金額來排序」）----
# 到期狀況：清單照它分區。值開頭的數字就是分區由上到下的順序（即將逾期排最上面）
DUE_SOON = '1_soon'
DUE_OVERDUE = '2_overdue'
DUE_LATER = '3_later'
DUE_BUCKETS = [(DUE_SOON, '即將逾期'), (DUE_OVERDUE, '已逾期'), (DUE_LATER, '之後')]
# 今天起幾天內到期算「即將逾期」（今天到期也算；使用者 12-20 選 7 天）
DUE_SOON_DAYS = 7
# 違約金計算方式：不計違約金／每日定額（法規或契約寫死一天多少，手填）。
# 有公式可以自動算的由別的模組用 selection_add 加（依契約價金比率見 qy_todo_office）
# 畫面上的字用契約的說法（1.10.3；1223 會議老闆：字眼「弄的專業一點」，使用者 12-24：「改專業」）；
# 1.10.1 改成口語（怎麼罰、一天罰多少、已經被罰）的那一版作廢
PENALTY_NONE = 'none'
PENALTY_FIXED = 'fixed'
PENALTY_BASIS = [(PENALTY_NONE, '不計違約金'), (PENALTY_FIXED, '每日定額')]
# 罰款金額算到元（不留小數）：存進資料庫與拿來比對都用同一個位數，排程才不會每次都覺得「有變」
PENALTY_DIGITS = 0
PENALTY_FIELD_DIGITS = (16, PENALTY_DIGITS)
# 排程重算到期狀況時多看一天：排程用 UTC 的今天找候選，負責人的時區可能已經是明天
DUE_REFRESH_TZ_BUFFER_DAYS = 1


def due_state(deadline, today):
    """截止日對今天 → (到期狀況, 逾期天數)。沒有截止日當成「之後」。

    今天到期還沒逾期（還有救），算即將逾期；DUE_SOON_DAYS 天內到期的也是。
    """
    if not deadline:
        return DUE_LATER, 0
    if deadline < today:
        return DUE_OVERDUE, (today - deadline).days
    if (deadline - today).days <= DUE_SOON_DAYS:
        return DUE_SOON, 0
    return DUE_LATER, 0


# _qy_due_state_vals 算出來的欄位
DUE_STATE_FIELDS = ('qy_due_bucket', 'qy_overdue_days', 'qy_penalty_total', 'qy_penalty_at_stake')


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    qy_plan_date = fields.Date(
        string='計畫日期', index=True, copy=False,
        help='打算哪一天做。跟截止日期不同：截止日期是最晚什麼時候要完成。')
    qy_plan_slot = fields.Selection(
        PLAN_SLOTS, string='排在哪一天', compute='_compute_qy_plan_slot', inverse='_inverse_qy_plan_slot',
        store=True, readonly=False, index=True, group_expand='_qy_expand_plan_slots',
        help='週看板、天看板的欄位。由計畫日期算出來；在看板上拖到別欄時，會換算回那一週的日期。')
    qy_month_slot = fields.Selection(
        MONTH_SLOTS, string='排在第幾週', compute='_compute_qy_month_slot', inverse='_inverse_qy_month_slot',
        store=True, readonly=False, index=True, group_expand='_qy_expand_month_slots',
        help='月看板的欄位。由計畫日期算出來；在月看板上拖到別欄時，會換算回那個月那一週的日期。')
    qy_estimated_hours = fields.Float(string='預估工時')
    qy_actual_hours = fields.Float(string='實際工時', copy=False)
    qy_importance = fields.Selection(IMPORTANCE, string='重要性', default='normal', required=True)
    qy_urgency = fields.Selection(
        URGENCY, string='緊急程度', default='standard', required=True, group_expand='_qy_expand_urgency')
    qy_sort_score = fields.Integer(string='排序分數', compute='_compute_qy_sort_score', store=True)
    qy_postpone_count = fields.Integer(string='延期次數', readonly=True, copy=False)
    qy_postpone_log_ids = fields.One2many('qy.todo.postpone.log', 'activity_id', string='排程紀錄')
    qy_project_id = fields.Many2one(
        'project.project', string='專案', compute='_compute_qy_project', store=True, readonly=False, index=True)
    qy_task_id = fields.Many2one(
        'project.task', string='任務', compute='_compute_qy_project', store=True, readonly=False)
    qy_doc_label = fields.Char(string='來源', compute='_compute_qy_doc_label')
    qy_is_standalone = fields.Boolean(string='獨立待辦', compute='_compute_qy_doc_label')
    # 畫在行事曆上的起訖日（待辦行事曆、原生日曆上的待辦都用這兩個欄位）
    qy_cal_start = fields.Date(
        string='行事曆起日', compute='_compute_qy_cal_range', store=True, index=True,
        help='計畫日期；還沒排計畫日期就用截止日期。')
    qy_cal_stop = fields.Date(
        string='行事曆迄日', compute='_compute_qy_cal_range', store=True,
        help='截止日期；截止日期比起日早（排在截止之後才做）就跟起日同一天。')
    # 時間與到時間通知（1.7.0：使用者 12-03 選「提醒併進待辦」——有填時間的待辦就是提醒）
    qy_due_time = fields.Selection(
        DUE_TIME_OPTIONS, string='時間', copy=False,
        help='截止日期當天的幾點（可不填）。有填的話，行事曆會把這筆排在那個時段。')
    qy_notify = fields.Boolean(
        string='到時間通知', default=True,
        help='有填時間才有作用：到了那個時間，通知負責人（畫面右上跳提示，同時進收件匣）。')
    qy_due_datetime = fields.Datetime(
        string='到期時間', compute='_compute_qy_due_datetime', store=True, index=True,
        help='截止日期＋時間換算成的時間點（依負責人的時區）；沒填時間就是空的。排程用它判斷該不該通知。')
    qy_notified_at = fields.Datetime(string='通知發出時間', readonly=True, copy=False)
    # 到期狀況與逾期罰款（1.10.0）。這三個欄位跟「今天」有關：截止日、每日罰款一改就重算，
    # 日期過了由排程每小時重算一次（data/cron.xml → _qy_todo_refresh_due_state）
    qy_due_bucket = fields.Selection(
        DUE_BUCKETS, string='到期狀況', compute='_compute_qy_due_state', store=True, index=True,
        help='即將逾期：今天起 7 天內到期（今天到期也算）。已逾期：過了截止日。之後：7 天以後才到期。')
    # 天數加總沒有意義：清單分區那一列不要出現一個總和
    qy_overdue_days = fields.Integer(
        string='逾期天數', compute='_compute_qy_due_state', store=True, aggregator=None)
    qy_penalty_basis = fields.Selection(
        PENALTY_BASIS, string='違約金計算方式', default=PENALTY_NONE, required=True,
        help='這件事逾期時，違約金怎麼計算。\n'
             '每日定額：法規或契約明定每日金額，自行填入。')
    qy_penalty_daily = fields.Float(
        string='每日違約金', digits=PENALTY_FIELD_DIGITS, compute='_compute_qy_penalty_daily', store=True,
        readonly=False,
        help='逾期每日計罰的違約金（元）。清單在同一區裡把金額高的排前面。')
    qy_penalty_note = fields.Char(string='依據條款', help='法規或契約的條款，例如：契約第 17 條第 1 款（可不填）。')
    qy_penalty_total = fields.Float(
        string='累計違約金', digits=PENALTY_FIELD_DIGITS, compute='_compute_qy_due_state', store=True,
        help='已逾期的：逾期天數 × 每日違約金，累計到今天（元）；契約訂有上限的，算到上限為止。')
    # 1.10.2（使用者 12-21：「還可以挽救的…也要列出即將被罰多少」「即將逾期的要『逾期就罰』」）：
    # 還有救的那一區要直接看到「一過期每日計罰多少」；已逾期與之後的是 0
    qy_penalty_at_stake = fields.Float(
        string='逾期每日計罰', digits=PENALTY_FIELD_DIGITS, compute='_compute_qy_due_state', store=True,
        help='即將逾期的（今天起 7 天內到期）：過了截止日，每日計罰的違約金（元）。已逾期與之後的是 0。')

    # ------------------------------------------------------------------
    # 計算欄位
    # ------------------------------------------------------------------
    @api.depends('qy_plan_date')
    def _compute_qy_plan_slot(self):
        for activity in self:
            activity.qy_plan_slot = slot_of(activity.qy_plan_date)

    def _inverse_qy_plan_slot(self):
        """看板把卡片拖到別欄時只會寫 qy_plan_slot，這裡換算成實際日期。

        是哪一週：前端把畫面上那一週的週一放在 context；沒有的話用原本計畫日期那一週，再沒有就用本週。
        """
        context_week = to_date(self.env.context.get(WEEK_START_CONTEXT_KEY))
        today = fields.Date.context_today(self)
        for activity in self:
            slot = activity.qy_plan_slot or SLOT_WAITING
            if slot == slot_of(activity.qy_plan_date):
                continue    # 日期本來就落在這一欄（同時寫日期與欄位時，不要互相蓋掉）
            base_day = context_week or activity.qy_plan_date or today
            activity.qy_plan_date = date_of_slot(slot, week_start_of(base_day))

    @api.depends('qy_plan_date')
    def _compute_qy_month_slot(self):
        for activity in self:
            activity.qy_month_slot = month_slot_of(activity.qy_plan_date)

    def _inverse_qy_month_slot(self):
        """月看板把卡片拖到別欄時只會寫 qy_month_slot，這裡換算成實際日期。

        是哪個月：前端把畫面上那個月的 1 號放在 context；沒有的話用原本計畫日期那個月，再沒有就用本月。
        排到那一週的哪一天：維持原本的星期幾；原本沒排日期就排那一週（在月內）的第一天。
        """
        context_month = to_date(self.env.context.get(MONTH_START_CONTEXT_KEY))
        today = fields.Date.context_today(self)
        for activity in self:
            slot = activity.qy_month_slot or SLOT_WAITING
            if slot == month_slot_of(activity.qy_plan_date):
                continue    # 日期本來就落在這一欄（同時寫日期與欄位時，不要互相蓋掉）
            base_day = context_month or activity.qy_plan_date or today
            weekday = activity.qy_plan_date.weekday() if activity.qy_plan_date else None
            activity.qy_plan_date = date_of_month_slot(slot, base_day, weekday)

    @api.model
    def _qy_expand_month_slots(self, values, domain):
        """月看板要顯示哪些欄：等待排程＋畫面上那個月實際有的那幾週（4～6 週），沒有的週不出現"""
        month_day = to_date(self.env.context.get(MONTH_START_CONTEXT_KEY)) or fields.Date.context_today(self)
        return [SLOT_WAITING] + [slot for slot, _first_day, _last_day in month_weeks(month_day)]

    @api.model
    def _qy_expand_plan_slots(self, values, domain):
        """週看板要顯示哪些欄：等待排程＋週一到週日（沒有卡片的也要有欄）。

        天看板只看一天：前端把那一天放在 context，欄只留「等待排程」和那一天。
        """
        day = to_date(self.env.context.get(DAY_CONTEXT_KEY))
        if day:
            return [SLOT_WAITING, slot_of(day)]
        return [slot for slot, _label in PLAN_SLOTS]

    @api.model
    def _qy_expand_urgency(self, values, domain):
        """依緊急程度分欄時三欄都要在（沒有卡片的欄也能把卡片拖進去），最急的排最左"""
        return list(URGENCY_BOARD_ORDER)

    @api.depends('qy_plan_date', 'date_deadline')
    def _compute_qy_cal_range(self):
        for activity in self:
            start = activity.qy_plan_date or activity.date_deadline
            stop = activity.date_deadline or start
            activity.qy_cal_start = start
            activity.qy_cal_stop = max(start, stop) if start and stop else start

    def _qy_todo_user_timezone(self):
        """負責人的時區：帳號設定的 → 畫面帶來的 → 操作的人的 → UTC"""
        self.ensure_one()
        name = self.user_id.tz or self.env.context.get('tz') or self.env.user.tz or DEFAULT_TIMEZONE
        try:
            return pytz.timezone(name)
        except pytz.UnknownTimeZoneError:
            return pytz.timezone(DEFAULT_TIMEZONE)

    @api.depends('date_deadline', 'qy_due_time', 'user_id', 'user_id.tz')
    def _compute_qy_due_datetime(self):
        for activity in self:
            if not activity.date_deadline or not activity.qy_due_time:
                activity.qy_due_datetime = False
                continue
            local_time = datetime.strptime(activity.qy_due_time, DUE_TIME_FORMAT).time()
            local = activity._qy_todo_user_timezone().localize(datetime.combine(activity.date_deadline, local_time))
            activity.qy_due_datetime = local.astimezone(pytz.utc).replace(tzinfo=None)

    @api.depends('qy_urgency', 'qy_importance')
    def _compute_qy_sort_score(self):
        for activity in self:
            activity.qy_sort_score = (URGENCY_SCORE.get(activity.qy_urgency, 0)
                                      + IMPORTANCE_SCORE.get(activity.qy_importance, 0))

    def _qy_todo_is_frozen(self):
        """已完成（封存）的待辦：到期狀況與違約金停在完成那時的數字，工程的契約條款之後再改也不重算。
        還沒算過的（直接建成已完成的）要先算一次。"""
        self.ensure_one()
        return not self.active and bool(self.qy_due_bucket)

    @api.depends('qy_penalty_basis', 'active')
    def _compute_qy_penalty_daily(self):
        """不計違約金 → 0；每日定額 → 留著使用者填的金額。有公式的由加它的模組覆寫這裡算"""
        for activity in self:
            if activity.qy_penalty_basis == PENALTY_NONE:
                activity.qy_penalty_daily = 0.0
            else:
                activity.qy_penalty_daily = activity.qy_penalty_daily

    def _qy_todo_today(self):
        """負責人那邊的今天。

        不用 context_today：排程跑的時候沒有時區，台灣 0～8 點會被當成前一天，
        今天剛逾期的就會晚 8 小時才換區。
        """
        self.ensure_one()
        return datetime.now(self._qy_todo_user_timezone()).date()

    def _qy_penalty_cap(self):
        """累計違約金的上限（元）；0＝沒有上限。依契約價金比率的上限見 qy_todo_office"""
        self.ensure_one()
        return 0.0

    def _qy_due_state_vals(self):
        """這筆待辦現在的到期狀況、逾期天數、累計違約金、逾期每日計罰"""
        self.ensure_one()
        bucket, overdue_days = due_state(self.date_deadline, self._qy_todo_today())
        total = overdue_days * self.qy_penalty_daily
        cap = self._qy_penalty_cap()
        if cap:
            total = min(total, cap)
        at_stake = self.qy_penalty_daily if bucket == DUE_SOON else 0.0
        return {
            'qy_due_bucket': bucket,
            'qy_overdue_days': overdue_days,
            'qy_penalty_total': float_round(total, precision_digits=PENALTY_DIGITS),
            'qy_penalty_at_stake': float_round(at_stake, precision_digits=PENALTY_DIGITS),
        }

    @api.depends('date_deadline', 'qy_penalty_daily', 'user_id', 'user_id.tz', 'active')
    def _compute_qy_due_state(self):
        for activity in self:
            if activity._qy_todo_is_frozen():
                activity.update({name: activity[name] for name in DUE_STATE_FIELDS})
            else:
                activity.update(activity._qy_due_state_vals())

    @api.model
    def _qy_todo_refresh_due_state(self):
        """日期過了之後重算到期狀況、逾期天數、累計違約金、逾期每日計罰（排程每小時叫一次）。回傳改了幾筆。

        名稱用底線開頭：只給排程叫。只看有可能變的（快到期的、已經不在「之後」那一區的），
        而且只寫真的有變的：大多數待辦一天最多變一次，其他時候這裡什麼都不寫。
        """
        horizon = fields.Date.today() + timedelta(days=DUE_SOON_DAYS + DUE_REFRESH_TZ_BUFFER_DAYS)
        candidates = self.search([
            '|', ('date_deadline', '<=', horizon), ('qy_due_bucket', '!=', DUE_LATER),
        ])
        changed = 0
        for activity in candidates:
            vals = activity._qy_due_state_vals()
            if any(activity[name] != value for name, value in vals.items()):
                activity.write(vals)
                changed += 1
        return changed

    @api.depends('res_model', 'res_id')
    def _compute_qy_project(self):
        """來源是任務或專案時自動帶出專案；其他來源保留使用者手填的值"""
        Task = self.env['project.task'].sudo()
        Project = self.env['project.project'].sudo()
        for activity in self:
            project, task = activity.qy_project_id, activity.qy_task_id
            if activity.res_model == 'project.task' and activity.res_id:
                record = Task.browse(activity.res_id).exists()
                project = record.project_id
                task = record if record.project_id else Task    # 私人任務不算專案任務
            elif activity.res_model == 'project.project' and activity.res_id:
                project = Project.browse(activity.res_id).exists()
                task = Task
            activity.qy_project_id = project
            activity.qy_task_id = task

    @api.depends('res_model', 'res_id', 'res_name')
    def _compute_qy_doc_label(self):
        IrModel = self.env['ir.model']
        for activity in self:
            standalone = activity.res_model == INBOX_MODEL
            activity.qy_is_standalone = standalone
            if standalone:
                activity.qy_doc_label = _('獨立待辦')
                continue
            model_label = IrModel._get(activity.res_model).name if activity.res_model else ''
            activity.qy_doc_label = ' / '.join(part for part in (model_label, activity.res_name) if part)

    # ------------------------------------------------------------------
    # 建立獨立待辦
    # ------------------------------------------------------------------
    @api.model
    def _qy_todo_type(self):
        todo_type = self.env.ref('qy_todo.mail_activity_type_qy_todo', raise_if_not_found=False)
        return todo_type or self._default_activity_type_for_model(INBOX_MODEL)

    @api.model
    def _qy_todo_create_standalone(self, vals):
        """建立一筆不屬於任何文件的待辦（只給 Python 端呼叫：回傳記錄集，畫面入口是「新增待辦」精靈）。

        mail.activity 一定要掛在某筆記錄上（res_id 有資料庫層的約束），所以掛在負責人的個人收件匣上。
        替別人開待辦時，收件匣是「對方的」，自己沒有權限寫，所以那種情況用 sudo 建活動。
        """
        summary = (vals.get('summary') or '').strip()
        if not summary:
            raise UserError(_('請填寫待辦的摘要。'))
        user = self.env['res.users'].browse(vals.get('user_id') or self.env.uid).exists()
        if not user:
            raise UserError(_('找不到負責人。'))
        today = fields.Date.context_today(self)
        plan_date = to_date(vals.get('qy_plan_date')) or False
        deadline = to_date(vals.get('date_deadline')) or plan_date or today
        for_other = user != self.env.user
        # 掛上去的專案要操作的人自己讀得到（替別人開待辦時下面是用 sudo 建的，這裡先用本人的身分查）
        self.env['project.project'].browse(vals.get('qy_project_id') or []).check_access('read')
        inbox = self.env[INBOX_MODEL]._qy_get_for_user(user)
        Activity = self.sudo() if for_other else self
        create_vals = {
            'res_model_id': self.env['ir.model']._get_id(INBOX_MODEL),
            'res_id': inbox.id,
            'activity_type_id': self._qy_todo_type().id,
            'summary': summary,
            'note': vals.get('note') or False,
            'user_id': user.id,
            'date_deadline': deadline,
            'qy_plan_date': plan_date,
            'qy_estimated_hours': vals.get('qy_estimated_hours') or 0.0,
            'qy_importance': vals.get('qy_importance') or 'normal',
            'qy_urgency': vals.get('qy_urgency') or 'standard',
            'qy_due_time': vals.get('qy_due_time') or False,
            'qy_notify': vals.get('qy_notify', True),
            'qy_project_id': vals.get('qy_project_id') or False,
            'qy_penalty_basis': vals.get('qy_penalty_basis') or PENALTY_NONE,
            'qy_penalty_note': vals.get('qy_penalty_note') or False,
        }
        if create_vals['qy_penalty_basis'] == PENALTY_FIXED:
            # 只有定額才收手填的金額；其他依據不帶這一欄，讓系統自己算（帶了就不會算）
            create_vals['qy_penalty_daily'] = vals.get('qy_penalty_daily') or 0.0
        activity = Activity.create(create_vals)
        return activity.sudo(False)

    # ------------------------------------------------------------------
    # 原生待辦事項併進待辦（1.4.0 拿掉「個人便條」選單）
    # ------------------------------------------------------------------
    @api.model
    def _qy_todo_import_native_todos(self):
        """把原生「待辦事項」（沒有專案、沒有上層的私人任務）裡還沒做完的，搬成獨立待辦。

        每位還在用的內部負責人各建一筆：標題、內容照搬；原生的截止日有就用（換成負責人時區的日期），
        沒有就排今天；打星號的標成「重要」。搬完把原本的任務封存（不刪，要找得回來）。

        任務上的提醒（活動）一起搬：改掛到提醒負責人自己的收件匣，標題、日期、類型都不變。
        核心封存記錄時會把上面的提醒刪掉，不先搬走就沒了（1.4.0 在 odoo18_dev 因此少了 2 筆）。
        原生「新增待辦事項」會同時建任務和一筆同標題的提醒，那筆提醒就是這個待辦本身：
        搬過去後補上星號與任務內容，不再替那位負責人另建一筆。沒寫標題的提醒也照這樣處理。

        負責人和提醒的負責人都已停用或都是外部帳號的任務不動：建了也沒有人看得到。
        封存過的不會再被找到，所以重跑不會重複建。
        回傳 (搬了幾個任務, 新建幾筆待辦, 搬了幾筆提醒)。
        """
        Task = self.env['project.task'].sudo()
        tasks = Task.search([
            ('project_id', '=', False),
            ('parent_id', '=', False),
            ('state', 'not in', list(NATIVE_TODO_CLOSED_STATES)),
        ], order='id')
        moved = Task
        created = moved_reminders = 0
        # 搬家不是「有人指派新工作給你」：不發指派通知（核心 create 看這個 context 決定要不要通知）
        Activity = self.sudo().with_context(mail_activity_quick_update=True)
        reminders = Activity.search([('res_model', '=', 'project.task'), ('res_id', 'in', tasks.ids)], order='id')
        Inbox = self.env[INBOX_MODEL]
        inbox_model_id = self.env['ir.model']._get_id(INBOX_MODEL)

        def in_use(user):
            return user.active and not user.share

        for task in tasks:
            task_reminders = reminders.filtered(lambda reminder: reminder.res_id == task.id)
            users = task.user_ids.filtered(in_use)
            if not users and not task_reminders.user_id.filtered(in_use):
                continue
            title = task.name or _('待辦事項 #%s', task.id)
            covered = self.env['res.users']     # 已經有一筆提醒代表這個待辦的人，不另建
            for reminder in task_reminders:
                vals = {'res_model_id': inbox_model_id, 'res_id': Inbox._qy_get_for_user(reminder.user_id).id}
                if not reminder.summary or reminder.summary == title:
                    vals['summary'] = title
                    if task.priority == NATIVE_TODO_STARRED:
                        vals['qy_importance'] = 'important'
                    if is_html_empty(reminder.note) and not is_html_empty(task.description):
                        vals['note'] = task.description
                    covered |= reminder.user_id
                reminder.write(vals)
                moved_reminders += 1
            for user in users - covered:
                deadline = False
                if task.date_deadline:
                    deadline = fields.Datetime.context_timestamp(
                        task.with_context(tz=user.tz or 'UTC'), task.date_deadline).date()
                Activity._qy_todo_create_standalone({
                    'summary': title,
                    'note': task.description or False,
                    'user_id': user.id,
                    'date_deadline': deadline,
                    'qy_importance': 'important' if task.priority == NATIVE_TODO_STARRED else 'normal',
                })
                created += 1
            moved |= task
        moved.with_context(tracking_disable=True).write({'active': False})
        return len(moved), created, moved_reminders

    # ------------------------------------------------------------------
    # 完成、取消：先留紀錄（活動本身之後可能被核心刪掉）
    # ------------------------------------------------------------------
    def _qy_todo_log_vals(self, state, feedback=False):
        self.ensure_one()
        return {
            'name': self.summary or self.activity_type_id.name or _('待辦'),
            'user_id': self.user_id.id,
            'state': state,
            'done_date': fields.Date.context_today(self),
            'plan_date': self.qy_plan_date,
            'date_deadline': self.date_deadline,
            'estimated_hours': self.qy_estimated_hours,
            'actual_hours': self.qy_actual_hours,
            'postpone_count': self.qy_postpone_count,
            'importance': self.qy_importance,
            'urgency': self.qy_urgency,
            'activity_type_id': self.activity_type_id.id,
            'res_model': self.res_model,
            'res_id': self.res_id,
            'res_name': self.res_name,
            'project_id': self.qy_project_id.id,
            'feedback': feedback or False,
        }

    def _action_done(self, feedback=False, attachment_ids=None):
        self.env['qy.todo.log'].sudo().create([a._qy_todo_log_vals(LOG_DONE, feedback) for a in self])
        return super()._action_done(feedback=feedback, attachment_ids=attachment_ids)

    def qy_todo_cancel(self, reason):
        """取消待辦：一定要寫原因；留一筆「已取消」的紀錄（原因記在說明）再刪除"""
        reason = (reason or '').strip()
        if not reason:
            raise UserError(_('請寫取消的原因。'))
        self.check_access('unlink')
        self.env['qy.todo.log'].sudo().create([a._qy_todo_log_vals(LOG_CANCELLED, reason) for a in self])
        self.unlink()
        return True

    # ------------------------------------------------------------------
    # 延期
    # ------------------------------------------------------------------
    def qy_todo_postpone(self, new_date, reason=False, move_deadline=False):
        new_date = to_date(new_date)
        if not new_date:
            raise UserError(_('請選擇要延到哪一天。'))
        today = fields.Date.context_today(self)
        for activity in self:
            origin = activity.qy_plan_date or today
            if new_date <= origin:
                raise UserError(_('延期的日期要比原本的計畫日期（%s）晚。', fields.Date.to_string(origin)))
        for activity in self:
            vals = {'qy_plan_date': new_date, 'qy_postpone_count': activity.qy_postpone_count + 1}
            if move_deadline and activity.date_deadline and activity.date_deadline < new_date:
                vals['date_deadline'] = new_date
            # 排程紀錄由 write() 統一寫，這裡只指定種類與原因
            activity.with_context(**{SCHEDULE_KIND_CONTEXT_KEY: SCHEDULE_POSTPONE,
                                     SCHEDULE_REASON_CONTEXT_KEY: reason or False}).write(vals)
        return True

    # ------------------------------------------------------------------
    # 排程紀錄：計畫日期每變一次記一筆
    # ------------------------------------------------------------------
    @api.model
    def _qy_schedule_kind(self, old_date, new_date):
        """依日期前後判斷種類：沒日期→有日期是排入、有→沒有是退回等待、其餘是改排"""
        if not old_date:
            return SCHEDULE_FIRST
        if not new_date:
            return SCHEDULE_UNSCHEDULE
        return SCHEDULE_MOVE

    def write(self, vals):
        if 'qy_notified_at' not in vals and any(name in vals for name in NOTIFY_RESET_FIELDS):
            # 日期、時間、負責人或通知開關改了：之前發過的通知不算數，到新的時間要再通知一次
            vals = dict(vals, qy_notified_at=False)
        if self.env.context.get(SCHEDULE_LOGGING_CONTEXT_KEY) or not any(name in vals for name in SCHEDULE_FIELDS):
            return super().write(vals)
        before = {activity.id: activity.qy_plan_date for activity in self}
        result = super(MailActivity, self.with_context(**{SCHEDULE_LOGGING_CONTEXT_KEY: True})).write(vals)
        forced_kind = self.env.context.get(SCHEDULE_KIND_CONTEXT_KEY)
        reason = self.env.context.get(SCHEDULE_REASON_CONTEXT_KEY) or False
        log_vals = []
        for activity in self:
            old_date, new_date = before.get(activity.id), activity.qy_plan_date
            if old_date == new_date:
                continue
            log_vals.append({
                'activity_id': activity.id,
                'name': activity.summary or activity.activity_type_id.name or _('待辦'),
                'kind': forced_kind or self._qy_schedule_kind(old_date, new_date),
                'user_id': self.env.uid,
                'from_date': old_date,
                'to_date': new_date,
                'reason': reason,
            })
        if log_vals:
            self.env['qy.todo.postpone.log'].sudo().create(log_vals)
        return result

    # ------------------------------------------------------------------
    # 看板上的按鈕
    # ------------------------------------------------------------------
    def _qy_todo_wizard_action(self, res_model, name):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': name,
            'res_model': res_model,
            'view_mode': 'form',
            'target': 'new',
            'context': dict(self.env.context, default_activity_id=self.id),
        }

    def action_qy_done_wizard(self):
        return self._qy_todo_wizard_action('qy.todo.done.wizard', _('完成待辦'))

    def action_qy_postpone_wizard(self):
        return self._qy_todo_wizard_action('qy.todo.postpone.wizard', _('延期'))

    def action_qy_cancel_wizard(self):
        return self._qy_todo_wizard_action('qy.todo.cancel.wizard', _('取消待辦'))

    # ------------------------------------------------------------------
    # 給週看板前端呼叫
    # ------------------------------------------------------------------
    @api.model
    def _qy_todo_week_bounds(self, week_start=False):
        start = week_start_of(to_date(week_start) or fields.Date.context_today(self))
        return start, start + timedelta(days=LAST_DAY_OFFSET)

    @api.model
    def qy_todo_week_info(self, week_start=False):
        """畫面上那一週的資訊：更早的週還有幾項排了沒做、這一週有沒有週報"""
        start, end = self._qy_todo_week_bounds(week_start)
        today = fields.Date.context_today(self)
        carry_count = self.search_count([('user_id', '=', self.env.uid), ('qy_plan_date', '<', start)])
        report = self.env['qy.weekly.report'].search(
            [('user_id', '=', self.env.uid), ('week_start', '=', start)], limit=1)
        daily_hours = self._qy_todo_daily_hours()
        return {
            'week_start': fields.Date.to_string(start),
            'week_end': fields.Date.to_string(end),
            'is_current': start == week_start_of(today),
            'carry_count': carry_count,
            'report_id': report.id,
            'daily_hours': daily_hours,
            'daily_overload_hours': daily_hours * DAILY_OVERLOAD_FACTOR,
            # 這一週我要參加的會議，依欄位（星期幾）分組，欄頭會列出來
            'meetings': self.env['calendar.event'].qy_todo_week_meetings(start),
        }

    @api.model
    def _qy_todo_daily_hours(self):
        """一天的工作時數：本人員工資料的工作時間 → 公司的工作時間 → 預設 8 小時"""
        employee = self.env['hr.employee'].sudo().search(
            [('user_id', '=', self.env.uid), ('company_id', '=', self.env.company.id)], limit=1)
        calendar = employee.resource_calendar_id or self.env.company.resource_calendar_id
        return (calendar.hours_per_day if calendar else 0.0) or DEFAULT_DAILY_HOURS

    @api.model
    def qy_todo_carry_over(self, week_start=False):
        """更早的週排了卻沒做完的待辦，拉回「等待排程」，它們就會出現在現在看的這一週"""
        start, _end = self._qy_todo_week_bounds(week_start)
        return self._qy_todo_carry_over_before(start, _('之前的週沒做完，放回等待排程'))

    @api.model
    def _qy_todo_carry_over_before(self, day, reason):
        """自己排在 day 之前卻還沒做完的待辦，拉回「等待排程」；回傳筆數"""
        stale = self.search([('user_id', '=', self.env.uid), ('qy_plan_date', '<', day)])
        stale.with_context(**{SCHEDULE_REASON_CONTEXT_KEY: reason}).write({'qy_plan_date': False})
        return len(stale)

    # ------------------------------------------------------------------
    # 給月看板前端呼叫
    # ------------------------------------------------------------------
    @api.model
    def qy_todo_month_info(self, month_start=False):
        """畫面上那個月的資訊：每一週（欄）在月內的起訖日、更早的月份還有幾項排了沒做"""
        today = fields.Date.context_today(self)
        first = month_start_of(to_date(month_start) or today)
        return {
            'month_start': fields.Date.to_string(first),
            'month_end': fields.Date.to_string(month_end_of(first)),
            'is_current': first == month_start_of(today),
            'carry_count': self.search_count([('user_id', '=', self.env.uid), ('qy_plan_date', '<', first)]),
            'weeks': {
                slot: {'start': fields.Date.to_string(first_day), 'end': fields.Date.to_string(last_day)}
                for slot, first_day, last_day in month_weeks(first)
            },
        }

    @api.model
    def qy_todo_month_carry_over(self, month_start=False):
        """更早的月份排了卻沒做完的待辦，拉回「等待排程」，它們就會出現在現在看的這個月"""
        first = month_start_of(to_date(month_start) or fields.Date.context_today(self))
        return self._qy_todo_carry_over_before(first, _('之前的月份沒做完，放回等待排程'))

    # ------------------------------------------------------------------
    # 給原生日曆畫面呼叫：把自己的待辦畫在日曆上
    # ------------------------------------------------------------------
    @api.model
    def qy_todo_calendar_items(self, date_from, date_to):
        """自己還沒完成、且行事曆起訖日與 date_from～date_to 重疊的待辦"""
        range_start, range_stop = to_date(date_from), to_date(date_to)
        if not range_start or not range_stop or range_stop < range_start:
            raise UserError(_('日期範圍不正確。'))
        activities = self.search([
            ('user_id', '=', self.env.uid),
            ('qy_cal_start', '<=', range_stop),
            ('qy_cal_stop', '>=', range_start),
        ], order='qy_cal_start, id')
        return [activity._qy_todo_calendar_item() for activity in activities]

    def _qy_todo_calendar_item(self):
        self.ensure_one()
        return {
            'id': self.id,
            'title': self.summary or self.activity_type_id.name or _('待辦'),
            'start': fields.Date.to_string(self.qy_cal_start),
            'stop': fields.Date.to_string(self.qy_cal_stop),
            'deadline': fields.Date.to_string(self.date_deadline),
            # 'HH:MM' 或 False；有時間的，日曆把它排在截止日那一天的這個時段
            'time': self.qy_due_time or False,
            'urgency': self.qy_urgency,
            'state': self.state,
        }

    @api.model
    def _qy_todo_overdue_domain(self):
        """自己已經過了截止日的待辦（不限日期範圍）"""
        today = fields.Date.to_string(fields.Date.context_today(self))
        return [('user_id', '=', self.env.uid), ('date_deadline', '<', today)]

    @api.model
    def qy_todo_calendar_data(self, date_from, date_to):
        """原生日曆畫面一次要的待辦資料。

        items：與 date_from～date_to 重疊的（畫在格子裡，也列在右側清單的「這段期間」）
        overdue：逾期的，只給最近的 OVERDUE_PANEL_LIMIT 筆（最近逾期的在前；右側清單排最前面）
        overdue_count：逾期一共幾筆（清單的筆數與「還有 N 筆更早的逾期」用它）
        """
        domain = self._qy_todo_overdue_domain()
        overdue = self.search(domain, order='date_deadline desc, id desc', limit=OVERDUE_PANEL_LIMIT)
        return {
            'items': self.qy_todo_calendar_items(date_from, date_to),
            'overdue': [activity._qy_todo_calendar_item() for activity in overdue],
            'overdue_count': self.search_count(domain),
        }

    # ------------------------------------------------------------------
    # 到時間通知（排程 data/cron.xml 每 5 分鐘叫一次）
    # ------------------------------------------------------------------
    @api.model
    def _qy_todo_send_due_notifications(self):
        """通知「有填時間、有勾通知、時間到了、還沒通知過」的待辦的負責人。回傳這次發了幾則。

        名稱用底線開頭：只給排程叫，不是給畫面叫的公開方法。
        做完的待辦不會被找到（完成時活動會被封存或刪除）。
        """
        now = fields.Datetime.now()
        due = self.search([
            ('qy_notify', '=', True),
            ('qy_due_datetime', '!=', False),
            ('qy_due_datetime', '<=', now),
            ('qy_notified_at', '=', False),
        ])
        fresh = due.filtered(lambda activity: activity.qy_due_datetime >= now - NOTIFY_STALE_AFTER)
        for activity in fresh:
            activity._qy_todo_notify_due()
        # 太久以前到期的不補發，但一樣記成處理過，下次不用再撈
        due.write({'qy_notified_at': now})
        return len(fresh)

    def _qy_todo_notify_due(self):
        """發一則到時間的通知給負責人：畫面右上跳提示（要開著 Odoo 才看得到）＋進收件匣"""
        self.ensure_one()
        partner = self.user_id.partner_id
        if not partner:
            return
        title = self.summary or self.activity_type_id.name or _('待辦')
        text = _('%(time)s　%(title)s', time=self.qy_due_time, title=title)
        partner._bus_send(NOTIFY_BUS_TYPE, {
            'title': _('待辦到時間了'),
            'message': text,
            'sticky': True,
            'type': 'warning',
        })
        self.env['mail.thread'].sudo().message_notify(
            partner_ids=partner.ids,
            author_id=self.env.ref(ODOOBOT_PARTNER_XMLID).id,
            subject=_('待辦到時間了：%s', title),
            body=Markup('<p>%s</p>') % text,
        )

    @api.model
    def qy_todo_overdue_action(self):
        """右側清單「還有 N 筆更早的逾期」點下去：自己全部的逾期待辦"""
        return {
            'type': 'ir.actions.act_window',
            'name': _('逾期的待辦'),
            'res_model': 'mail.activity',
            'views': [(self.env.ref('qy_todo.view_qy_todo_activity_list').id, 'list'),
                      (self.env.ref('qy_todo.view_qy_todo_activity_form').id, 'form')],
            'search_view_id': [self.env.ref('qy_todo.view_qy_todo_activity_search').id, 'search'],
            'domain': self._qy_todo_overdue_domain(),
            'context': {'create': False},
            'target': 'current',
        }
