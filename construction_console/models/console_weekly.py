# -*- coding: utf-8 -*-
"""每週摘要（小控台第 D 段）：一張 A4 給老闆看＋每週一 08:30 Discord 一則短的。

同一份資料（get_weekly_data）出三種樣子：
* 控台裡的「每週摘要」頁＝QWeb 報表（網頁）；報表頁的「列印」印成同一份模板的 A4 PDF；
* weekly_digest_text()：NAS 的 console_pull.sh weekly 叫它，拿標題與內文交給 notify.sh 發 Discord。

一週＝昨天往前 7 個台灣日曆天（週一早上叫＝上週一到週日）。資料全部來自每天留下的紀錄：
站台的紅黃燈（console.site.day）、換版（同一張表的模組版號，前後兩天比）、客戶使用度（console.tenant.usage.day）。
"""
from collections import defaultdict
from datetime import timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .console_health import (LEVEL_DANGER, LEVEL_WARNING, MEASURE_SOURCE_CODE, MB_PER_GB, PULLER_GROUP_XMLID,
                             SITE_KIND_HOST, SITE_KIND_TEMPLATE)
from .console_site_day import _module_changes, _size_delta_text
from .console_usage import COMPARE_DAYS, COMPARE_SLACK_DAYS, log_rate

WEEK_DAYS = 7
DAY_TIMEZONE = 'Asia/Taipei'
DIGEST_TEXT_MAX = 1900                   # 跟 tools/console_agent/pull_health.py 的 DIGEST_TEXT_MAX 相同
DIGEST_CUT_NOTE = '…（其餘看整頁）'
WEEKLY_ACTION_XMLID = 'construction_console.action_console_weekly'
WEEKLY_REPORT_XMLID = 'construction_console.report_console_weekly'


def _short_day(day):
    return day.strftime('%m/%d')


def _size_text(mb):
    return f'{mb / MB_PER_GB:.1f} GB' if mb >= MB_PER_GB else f'{mb} MB'


class ConsoleHealthSource(models.Model):
    _inherit = 'console.health.source'

    @api.model
    def _console_week(self, end=None):
        """(第一天, 最後一天)：預設最後一天＝台灣的昨天。"""
        if end is None:
            now = pytz.utc.localize(fields.Datetime.now()).astimezone(pytz.timezone(DAY_TIMEZONE))
            end = now.date() - timedelta(days=1)
        return end - timedelta(days=WEEK_DAYS - 1), end

    def get_weekly_data(self, end=None):
        """這個來源一週的摘要（照看的人自己的權限讀）。end＝最後一天（date；預設台灣的昨天）。"""
        self.ensure_one()
        start, end = self._console_week(end)
        Day = self.env['console.site.day']
        records = Day.search_read([('source_id', '=', self.id), ('day', '<=', end),
                                   ('day', '>=', start - timedelta(days=WEEK_DAYS))],
                                  ['day', 'name', 'db_name', 'kind', 'sequence', 'levels', 'modules', 'db_size_mb'],
                                  order='day, sequence, id')
        in_week = [record for record in records if record['day'] >= start]
        sites, host = {}, None
        last_modules = {}
        for record in records:
            name = record['name']
            before = last_modules.get(name)
            last_modules[name] = record['modules'] or {}
            if record['day'] < start:
                continue
            if record['kind'] == SITE_KIND_HOST:
                host = host or {'first_mb': record['db_size_mb'], 'deploy_days': 0}
                host['last_mb'] = record['db_size_mb']
                if before is not None and _module_changes(before, record['modules'] or {}, both_only=True):
                    host['deploy_days'] += 1
                continue
            row = sites.setdefault(name, {
                'name': name, 'db_name': record['db_name'], 'kind': record['kind'], 'sequence': record['sequence'],
                'template': record['kind'] == SITE_KIND_TEMPLATE,
                'measured_days': 0, 'red_days': 0, 'yellow_days': 0, 'change_days': 0, 'usage': False})
            row['sequence'] = record['sequence']
            row['measured_days'] += 1
            levels = set((record['levels'] or {}).values())
            if LEVEL_DANGER in levels:
                row['red_days'] += 1
            elif LEVEL_WARNING in levels:
                row['yellow_days'] += 1
            if before is not None and _module_changes(before, record['modules'] or {}):
                row['change_days'] += 1
        rows = sorted(sites.values(), key=lambda row: (row['sequence'], row['name']))
        usage = self._console_weekly_usage(end)
        tenant_dbs = set(self.env['console.tenant'].search([]).mapped('db_name'))
        for row in rows:
            row['usage'] = usage.get(row['db_name'], False)
            row['tenant'] = row['db_name'] in tenant_dbs     # 「租戶」頁沒登錄的站（例如控台自己 qy）本來就不拉
        host_row = False
        if host and host['last_mb']:
            host_row = {'total_text': _size_text(host['last_mb']),
                        'growth_text': _size_delta_text(host['last_mb'] - host['first_mb'])
                        if host['first_mb'] else '',
                        'deploy_days': host['deploy_days']}
        return {
            'start': fields.Date.to_string(start), 'end': fields.Date.to_string(end),
            'start_text': _short_day(start), 'end_text': _short_day(end),
            'days': WEEK_DAYS, 'measured': bool(in_week),
            'sites': rows, 'host': host_row,
            'usage_missing': [row['name'] for row in rows if row['tenant'] and not row['usage']],
        }

    @api.model
    def _console_weekly_usage(self, end):
        """{庫名: 使用度}：一週最後一天（往前最多幾天）那筆，和再往前 7 天那筆。"""
        records = self.env['console.tenant.usage.day'].search_read(
            [('day', '<=', end), ('day', '>=', end - timedelta(days=COMPARE_DAYS + 2 * COMPARE_SLACK_DAYS))],
            ['tenant_id', 'day', 'active_users', 'login_users', 'log_workdays', 'log_filled', 'photo_count'],
            order='day')
        tenants = self.env['console.tenant'].search_read([], ['db_name', 'name'])
        db_of = {tenant['id']: tenant['db_name'] for tenant in tenants}
        by_db = defaultdict(list)
        for record in records:
            by_db[db_of.get(record['tenant_id'][0])].append(record)
        result = {}
        for db, history in by_db.items():
            now = next((r for r in reversed(history) if r['day'] >= end - timedelta(days=COMPARE_SLACK_DAYS)), None)
            if not now:
                continue
            target = now['day'] - timedelta(days=COMPARE_DAYS)
            before = next((r for r in reversed(history)
                           if target - timedelta(days=COMPARE_SLACK_DAYS) <= r['day'] <= target), None)
            result[db] = {
                'day': fields.Date.to_string(now['day']),
                'active_users': now['active_users'], 'login_users': now['login_users'],
                'log_rate': log_rate(now['log_workdays'], now['log_filled']),
                'photo_count': now['photo_count'],
                'previous': {
                    'active_users': before['active_users'],
                    'log_rate': log_rate(before['log_workdays'], before['log_filled']),
                    'photo_count': before['photo_count'],
                } if before else False,
            }
        return result

    # ── Discord 那一則 ───────────────────────────────────────────────────
    def weekly_digest_text(self):
        """給 NAS 的 console_pull.sh weekly：{'ok': True, 'title', 'text'}（內文 ≤ DIGEST_TEXT_MAX 字）。

        只有「控台拉資料」帳號能叫（看 env.user，不因 sudo 跳過）。
        """
        self.ensure_one()
        if not self.env.user.has_group(PULLER_GROUP_XMLID):
            raise AccessError(_('只有「控台拉資料」帳號可以拿每週摘要。'))
        data = self.sudo().get_weekly_data()
        title = _('小控台每週摘要 %(start)s～%(end)s', start=data['start_text'], end=data['end_text'])
        return {'ok': True, 'title': title, 'text': self._console_digest_text(data)}

    @api.model
    def _console_digest_text(self, data):
        if not data['measured']:
            lines = [_('這一週沒有任何一天的量測紀錄（每天 18:30 的排程可能沒在跑）。')]
        else:
            lines = [_('站台（%s 天裡幾天有紅燈／黃燈）', data['days'])]
            for row in data['sites']:
                line = _('%(name)s：紅 %(red)s、黃 %(yellow)s', name=row['name'], red=row['red_days'],
                         yellow=row['yellow_days'])
                if row['change_days']:
                    line += _('；換版 %s 天', row['change_days'])
                if row['measured_days'] < data['days']:
                    line += _('（只量到 %s 天）', row['measured_days'])
                lines.append(line)
            usage_rows = [row for row in data['sites'] if row['usage']]
            if usage_rows:
                lines += ['', _('客戶使用度（近 7 天；括號是上週）')]
                for row in usage_rows:
                    lines.append(self._console_usage_line(row['name'], row['usage']))
            if data['usage_missing']:
                lines.append(_('沒量到使用度：%s', '、'.join(data['usage_missing'])))
            if data['host']:
                host = data['host']
                line = _('主機：資料庫合計 %s', host['total_text'])
                if host['growth_text']:
                    line += _('，這週 %s', host['growth_text'])
                if host['deploy_days']:
                    line += _('；線上程式換了 %s 天', host['deploy_days'])
                lines += ['', line]
        base = self.env['ir.config_parameter'].sudo().get_param('web.base.url', '').rstrip('/')
        link = _('整頁：%(base)s/odoo/action-%(action)s', base=base, action=WEEKLY_ACTION_XMLID)
        return self._console_fit(lines, link)

    @api.model
    def _console_usage_line(self, name, usage):
        previous = usage['previous'] or {}

        def paren(key, suffix=''):
            if key not in previous:
                return ''
            value = previous[key]
            return '（%s）' % ('—' if value is None else f'{value}{suffix}')
        rate = '—' if usage['log_rate'] is None else f"{usage['log_rate']}%"
        return _('%(name)s：有在用 %(users)s 人%(p_users)s、日誌 %(rate)s%(p_rate)s、照片 %(photos)s 張%(p_photos)s',
                 name=name, users=usage['active_users'], p_users=paren('active_users'),
                 rate=rate, p_rate=paren('log_rate', '%'),
                 photos=usage['photo_count'], p_photos=paren('photo_count'))

    @staticmethod
    def _console_fit(lines, link):
        """內文不超過 DIGEST_TEXT_MAX：放不下的行從後面拿掉，最後加「其餘看整頁」；連結一定留著。"""
        text = '\n'.join(lines + ['', link])
        if len(text) <= DIGEST_TEXT_MAX:
            return text
        kept = list(lines)
        while kept and len('\n'.join(kept + [DIGEST_CUT_NOTE, '', link])) > DIGEST_TEXT_MAX:
            kept.pop()
        return '\n'.join(kept + [DIGEST_CUT_NOTE, '', link])

    # ── 控台裡的那一頁 ───────────────────────────────────────────────────
    @api.model
    def action_open_weekly(self):
        """選單「每週摘要」：打開量測來源的每週摘要報表（網頁；報表頁的列印＝A4 PDF）。"""
        source = self.search([('code', '=', MEASURE_SOURCE_CODE)], limit=1)
        if not source:
            raise UserError(_('還沒有量測來源，沒有每週摘要可看。'))
        # config=False：不跳「設定文件排版樣式」精靈（這份報表用最簡單的版型，不吃公司的抬頭設定）
        return self.env.ref(WEEKLY_REPORT_XMLID).report_action(source, config=False)


class ReportConsoleWeekly(models.AbstractModel):
    _name = 'report.construction_console.report_console_weekly_document'
    _description = '小控台每週摘要報表'

    @api.model
    def _get_report_values(self, docids, data=None):
        sources = self.env['console.health.source'].browse(docids)
        sources.check_access('read')
        return {
            'doc_ids': docids, 'doc_model': 'console.health.source', 'docs': sources,
            'weekly': {source.id: source.get_weekly_data() for source in sources},
            'generated_at': pytz.utc.localize(fields.Datetime.now()).astimezone(
                pytz.timezone(DAY_TIMEZONE)).strftime('%Y-%m-%d %H:%M'),
        }
