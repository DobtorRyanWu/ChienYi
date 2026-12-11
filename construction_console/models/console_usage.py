# -*- coding: utf-8 -*-
"""客戶使用度（小控台第 D 段）：每個租戶近 7 天有沒有在用。

資料來源：客戶站的 project.project.dash_console_usage()（只回數字，只算客戶自己的人；千溢的人不算），
NAS 的 pull_overview.py 拉完工程總覽後同一次登入再拿一次，寫進這裡的 replace_usage()。

規矩跟 replace_snapshot() 一樣：
* 只有「控台拉資料」帳號能呼叫 replace_usage／record_usage_failure（看 env.user，不因 sudo 跳過）；
* 整份檢查，有一項不對就整份不寫、記失敗原因、回 {'ok': False, 'reason'}，舊的數字保留；
* 狀態與數字欄位只由這兩個方法寫，所有帳號（含管理）手動改一律拒；
* 每天留一筆（console.tenant.usage.day，台灣日期；同一天重跑就蓋掉），畫「跟上週比」與近 4 週的折線用。
"""
from datetime import timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .console_tenant import (FAILURE_REASON_MAX, PULL_FAILED, PULL_NEVER, PULL_OK, PULL_STALE, PULL_STATE_SELECTION,
                             STALE_AFTER, _is_int)

USAGE_WINDOW_DAYS = 7                    # 看近幾天（客戶站、控台、拉資料程式三邊一致）
USAGE_COUNT_FIELDS = ('active_users', 'login_users', 'excluded_users', 'log_workdays', 'log_filled', 'photo_count')
USAGE_KEYS = frozenset(USAGE_COUNT_FIELDS) | {'computed_at', 'window_days'}
USAGE_STATUS_FIELDS = frozenset({'usage_computed_at', 'usage_success_at', 'usage_failure_at', 'usage_failure_reason',
                                 *USAGE_COUNT_FIELDS})
DAY_TIMEZONE = 'Asia/Taipei'
HISTORY_KEEP_DAYS = 120                  # 每天的紀錄留多久
TREND_DAYS = 28                          # 折線畫近幾天
COMPARE_DAYS = 7                         # 跟幾天前比（上週）
COMPARE_SLACK_DAYS = 3                   # 剛好 7 天前那天沒量到，往前找最多幾天
PERCENT = 100


def log_rate(workdays, filled):
    """日誌填寫率（整數百分比）；沒有工作天回 None（畫面寫「—」，不是 0%）。"""
    return round(filled * PERCENT / workdays) if workdays else None


class ConsoleTenant(models.Model):
    _inherit = 'console.tenant'

    usage_computed_at = fields.Datetime(string='使用度資料時間', readonly=True)
    usage_success_at = fields.Datetime(string='使用度上次成功', readonly=True)
    usage_failure_at = fields.Datetime(string='使用度上次失敗', readonly=True)
    usage_failure_reason = fields.Text(string='使用度失敗原因', readonly=True)
    usage_state = fields.Selection(PULL_STATE_SELECTION, string='使用度狀態', compute='_compute_usage_state')
    active_users = fields.Integer(string='有在用的人', readonly=True, aggregator=False,
                                  help='近 7 天登入過、或建過日誌／照片／自主檢查／缺失／留言的客戶帳號數（千溢的人不算）')
    login_users = fields.Integer(string='登入的人', readonly=True, aggregator=False, help='其中近 7 天有登入的')
    excluded_users = fields.Integer(string='不算的千溢帳號', readonly=True, aggregator=False,
                                    help='管理員、代操作員、控台讀取帳號（含封存）：這些人做的事都不算客戶在用')
    log_workdays = fields.Integer(string='日誌應填天數', readonly=True, aggregator=False,
                                  help='施工中工程在昨天往前 7 天裡的工作天（各工程加總）')
    log_filled = fields.Integer(string='日誌已填天數', readonly=True, aggregator=False)
    photo_count = fields.Integer(string='上傳照片', readonly=True, aggregator=False, help='近 7 天客戶上傳的照片張數')
    usage_day_ids = fields.One2many('console.tenant.usage.day', 'tenant_id', string='每天的使用度')

    @api.depends('usage_success_at', 'usage_failure_at', 'usage_failure_reason')
    def _compute_usage_state(self):
        now = fields.Datetime.now()
        for tenant in self:
            # 成功時會清掉失敗原因：同一秒內先失敗、後成功也算成功（時間只到秒，兩個時間會一樣）
            if tenant.usage_failure_reason and tenant.usage_failure_at and (
                    not tenant.usage_success_at or tenant.usage_failure_at >= tenant.usage_success_at):
                tenant.usage_state = PULL_FAILED
            elif not tenant.usage_success_at:
                tenant.usage_state = PULL_NEVER
            elif now - tenant.usage_success_at > STALE_AFTER:
                tenant.usage_state = PULL_STALE
            else:
                tenant.usage_state = PULL_OK

    @api.model
    def _console_check_status_vals(self, vals):
        super()._console_check_status_vals(vals)
        if not self.env.su and USAGE_STATUS_FIELDS & set(vals):
            raise AccessError(_('使用度只由拉資料程式寫入，不能手動改（%s）。',
                                ', '.join(sorted(USAGE_STATUS_FIELDS & set(vals)))))

    # ── 拉資料程式呼叫的兩個方法 ─────────────────────────────────────────
    def _console_mark_usage_failure(self, reason):
        self.ensure_one()
        self.sudo().write({
            'usage_failure_at': fields.Datetime.now(),
            'usage_failure_reason': (reason or _('（未提供原因）'))[:FAILURE_REASON_MAX],
        })

    def record_usage_failure(self, reason):
        """拉資料程式拿使用度失敗（客戶站還沒換版、缺日曆、它自己的檢查不過）時呼叫：只記失敗，數字不動。"""
        self.ensure_one()
        self._console_check_puller()
        if not isinstance(reason, str) or not reason:
            raise ValidationError(_('失敗原因必須是非空字串。'))
        self._console_mark_usage_failure(reason)
        return True

    @api.model
    def _console_usage_problem(self, usage):
        """整份檢查；回傳拒寫原因（字串），合格回 None。"""
        if not isinstance(usage, dict) or set(usage) != USAGE_KEYS:
            keys = sorted(usage) if isinstance(usage, dict) else type(usage).__name__
            return _('使用度的鍵不對：%s', keys)
        if usage['window_days'] != USAGE_WINDOW_DAYS:
            return _('使用度的天數是 %(got)r，應該是 %(want)s', got=usage['window_days'], want=USAGE_WINDOW_DAYS)
        try:
            if not (isinstance(usage['computed_at'], str) and fields.Datetime.to_datetime(usage['computed_at'])):
                return _('使用度的資料時間不是日期時間字串：%r', usage['computed_at'])
        except ValueError:
            return _('使用度的資料時間不是日期時間字串：%r', usage['computed_at'])
        bad = [key for key in USAGE_COUNT_FIELDS if not (_is_int(usage[key]) and usage[key] >= 0)]
        if bad:
            return _('使用度的數字不是 0 以上的整數：%s', ', '.join(bad))
        if usage['login_users'] > usage['active_users']:
            return _('登入的人（%(login)s）比有在用的人（%(active)s）多', login=usage['login_users'],
                     active=usage['active_users'])
        if usage['log_filled'] > usage['log_workdays']:
            return _('日誌已填天數（%(filled)s）比應填天數（%(days)s）多', filled=usage['log_filled'],
                     days=usage['log_workdays'])
        return None

    def replace_usage(self, usage):
        """寫這個租戶的使用度（一個交易）。回 {'ok': True} 或 {'ok': False, 'reason'}。"""
        self.ensure_one()
        self._console_check_puller()
        tenant = self.sudo()
        reason = self._console_usage_problem(usage)
        if reason:
            tenant._console_mark_usage_failure(reason)
            return {'ok': False, 'reason': reason}
        counts = {key: usage[key] for key in USAGE_COUNT_FIELDS}
        computed_at = fields.Datetime.to_datetime(usage['computed_at'])
        if not tenant.usage_computed_at or computed_at >= tenant.usage_computed_at:
            # 比現有的舊（補拉以前的某一天）：只留那一天的紀錄，「現在」的數字不往回蓋
            tenant.write(dict(counts, usage_computed_at=computed_at))
        tenant.write({'usage_success_at': fields.Datetime.now(), 'usage_failure_reason': False})
        Day = self.env['console.tenant.usage.day'].sudo()
        day = Day._console_day_of(usage['computed_at'])
        Day.search([('tenant_id', '=', tenant.id), ('day', '=', day)]).unlink()
        Day.create(dict(counts, tenant_id=tenant.id, day=day, computed_at=usage['computed_at']))
        Day.search([('tenant_id', '=', tenant.id), ('day', '<', day - timedelta(days=HISTORY_KEEP_DAYS))]).unlink()
        return {'ok': True}

    # ── 「客戶使用度」頁 ──────────────────────────────────────────────────
    @api.model
    def get_usage_board(self):
        """一站一列：近 7 天三個數、跟上週比、近 4 週每天的數字。照看的人自己的權限讀。"""
        tenants = self.search([])
        days = self.env['console.tenant.usage.day'].search([('tenant_id', 'in', tenants.ids)], order='day')
        by_tenant = {}
        for record in days:
            by_tenant.setdefault(record.tenant_id.id, []).append(record)
        state_labels = dict(self._fields['usage_state']._description_selection(self.env))
        return {'window_days': USAGE_WINDOW_DAYS, 'rows': [
            tenant._console_usage_row(by_tenant.get(tenant.id, []), state_labels) for tenant in tenants]}

    def _console_usage_row(self, history, state_labels):
        self.ensure_one()
        rate = log_rate(self.log_workdays, self.log_filled)
        row = {
            'id': self.id, 'name': self.name, 'db_name': self.db_name,
            'state': self.usage_state, 'state_label': state_labels.get(self.usage_state, ''),
            'failure_reason': (self.usage_failure_reason or '') if self.usage_state == PULL_FAILED else '',
            'computed_at': self._console_local_text(self.usage_computed_at),
            'has_data': bool(self.usage_success_at),
            'active_users': self.active_users, 'login_users': self.login_users,
            'excluded_users': self.excluded_users, 'log_workdays': self.log_workdays,
            'log_filled': self.log_filled, 'log_rate': rate, 'photo_count': self.photo_count,
            'previous': False, 'trend': [],
        }
        if not history:
            return row
        latest = history[-1]
        target = latest.day - timedelta(days=COMPARE_DAYS)
        previous = next((record for record in reversed(history)
                         if target - timedelta(days=COMPARE_SLACK_DAYS) <= record.day <= target), None)
        if previous:
            row['previous'] = {
                'day': fields.Date.to_string(previous.day),
                'active_users': previous.active_users,
                'log_rate': log_rate(previous.log_workdays, previous.log_filled),
                'photo_count': previous.photo_count,
            }
        first = latest.day - timedelta(days=TREND_DAYS - 1)
        row['trend'] = [{
            'day': fields.Date.to_string(record.day),
            'active_users': record.active_users,
            'log_rate': log_rate(record.log_workdays, record.log_filled),
            'photo_count': record.photo_count,
        } for record in history if record.day >= first]
        return row

    @api.model
    def _console_local_text(self, moment):
        if not moment:
            return ''
        local = pytz.utc.localize(moment).astimezone(pytz.timezone(DAY_TIMEZONE))
        return local.strftime('%m-%d %H:%M')


class ConsoleTenantUsageDay(models.Model):
    _name = 'console.tenant.usage.day'
    _description = '控台租戶每天的使用度'
    _order = 'tenant_id, day desc'

    tenant_id = fields.Many2one('console.tenant', string='租戶', required=True, ondelete='cascade', index=True)
    day = fields.Date(string='日期', required=True, help='台灣日期')
    computed_at = fields.Datetime(string='資料時間')
    active_users = fields.Integer(string='有在用的人', aggregator=False)
    login_users = fields.Integer(string='登入的人', aggregator=False)
    excluded_users = fields.Integer(string='不算的千溢帳號', aggregator=False)
    log_workdays = fields.Integer(string='日誌應填天數', aggregator=False)
    log_filled = fields.Integer(string='日誌已填天數', aggregator=False)
    photo_count = fields.Integer(string='上傳照片', aggregator=False)

    _sql_constraints = [
        ('tenant_day_uniq', 'unique(tenant_id, day)', '同一個租戶同一天只有一筆'),
    ]

    @api.model
    def _console_day_of(self, computed_at):
        moment = pytz.utc.localize(fields.Datetime.to_datetime(computed_at))
        return moment.astimezone(pytz.timezone(DAY_TIMEZONE)).date()
