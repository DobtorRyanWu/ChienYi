# -*- coding: utf-8 -*-
"""站台健康的每日紀錄（第 C 段，2026-12-11）：每站每天一筆，畫面上的時間感都從這裡算。

replace_health 寫完當天的燈號時一併寫這裡（同一天重跑就蓋掉），不另外量、量測檔格式不變：
- 新紅燈：今天紅、上一個有量到的那天不是紅（第一天、或這一站之前沒有紀錄的不算；同一天稍早已經算過的不再算）。
  回給拉資料程式，由 NAS 發 Discord（tools/console_agent/pull_health.py 的 NEW_RED_KEYS 與這裡的鍵相同）。
- 第 N 天：一格連續幾個日曆天有狀況（黃或紅）；中間有一天沒量到就斷。
- 觀察期（2026-12-25）：紅燈消失不等於好了，連續 WATCH_DAYS 天都量到、都沒有紅燈才結束觀察；中間有紅或沒量到就重算。
- 庫長多快：每站近 SITE_GROWTH_DAYS 天、主機（各庫合計）近 HOST_GROWTH_DAYS 天。
- 換版紀錄：跟同一站上一個有量到的那天比模組版號（使用者 12-11 定「先每天量」：一天只看得到一次，沒有 commit 編號）。
  「落後」＝庫裡的版號跟線上程式不一樣（與「版本」燈、「模組版本對照」的紅格同一條規則）。

所有帳號唯讀；只有 replace_health（拉資料群組，sudo）寫。
"""
from collections import defaultdict
from datetime import timedelta

import pytz

from markupsafe import Markup

from odoo import _, api, fields, models

from .console_health import (
    CATEGORY_SELECTION, KIND_CATEGORIES, LEVEL_DANGER, LEVEL_MUTED, LEVEL_WARNING, MB_PER_GB, MEASURE_SOURCE_CODE,
    SITE_KIND_HOST, SITE_KIND_SELECTION,
)
from .console_module_version import short_version

DAY_TIMEZONE = 'Asia/Taipei'      # 一天＝台灣的日曆天：正式站、看的人都在台灣，排程 18:30（台灣時間）量
LIT_LEVELS = (LEVEL_WARNING, LEVEL_DANGER)    # 「有狀況」：第 N 天算的是這兩種連續幾天
WATCH_DAYS = 3                    # 連續幾天沒有紅燈才結束觀察
SITE_GROWTH_DAYS = 7              # 站名旁的庫大小：近幾天長多少
HOST_GROWTH_DAYS = 30             # 主機的資料庫合計：近幾天長多少
HISTORY_DAYS = 60                 # 換版紀錄列近幾天的事
BEHIND_LIST_MAX = 8               # 「落後」最多列幾個模組名稱（其餘寫「等 N 個」）
DATE_FORMAT = '%Y-%m-%d'
WEEKDAYS = ('一', '二', '三', '四', '五', '六', '日')
CHANGE_UP, CHANGE_DOWN, CHANGE_INSTALL, CHANGE_REMOVE = 'up', 'down', 'install', 'remove'
CHANNEL_XMLID = 'construction_console.channel_console'
BOARD_URL = '/odoo/action-construction_console.action_console_site_board'
NEW_RED_TITLE = '小控台新紅燈'     # 跟 NAS 發 Discord 的標題相同（nas/console_pull.sh 的 SUBJECT_NEW_RED）


def _version_key(version):
    """版號照數字比（1.10 比 1.9 新）；不是數字的段算 0。"""
    return tuple(int(part) if part.isdigit() else 0 for part in (version or '').split('.'))


def _module_changes(before, after, both_only=False):
    """兩天的 {模組: 版號} 比一比 → 變了的那幾個（照名稱排）。both_only：只列兩天都有的（線上程式用）。"""
    changes = []
    for name in sorted(set(before) | set(after)):
        old, new = before.get(name) or False, after.get(name) or False
        if old == new or (both_only and not (old and new)):
            continue
        if not old:
            kind = CHANGE_INSTALL
        elif not new:
            kind = CHANGE_REMOVE
        else:
            kind = CHANGE_UP if _version_key(new) > _version_key(old) else CHANGE_DOWN
        changes.append({'name': name, 'old': short_version(old) or '', 'new': short_version(new) or '', 'kind': kind})
    return changes


def _size_delta_text(mb):
    if not mb:
        return '±0 MB'
    sign = '+' if mb > 0 else '−'
    size = abs(mb)
    return f'{sign}{size / MB_PER_GB:.1f} GB' if size >= MB_PER_GB else f'{sign}{size} MB'


class ConsoleSiteDay(models.Model):
    _name = 'console.site.day'
    _description = '控台站台每日紀錄'
    _order = 'day desc, sequence, id'

    source_id = fields.Many2one('console.health.source', string='來源', required=True, ondelete='cascade', index=True)
    day = fields.Date(string='日期', required=True, index=True, help='量測那天（台灣的日曆天）')
    name = fields.Char(string='站名', required=True)
    db_name = fields.Char(string='庫名', required=True)
    kind = fields.Selection(SITE_KIND_SELECTION, string='種類', required=True)
    sequence = fields.Integer(string='排序', default=10)
    db_size_mb = fields.Integer(string='庫大小（MB）', help='那天這個庫多大；主機＝各庫合計（含只算大小的庫）；0＝沒量到')
    levels = fields.Json(string='燈號', help='{類別: 燈號}')
    modules = fields.Json(string='模組版號', help='站：{模組: 庫裡的版號}（只列裝著的）；主機：{模組: 線上程式的版號}')
    behind = fields.Json(string='落後的模組', help='庫裡的版號跟線上程式不一樣的模組名稱（主機沒有）')

    _sql_constraints = [
        ('source_day_name_uniq', 'unique(source_id, day, name)', '同一來源同一天同一站只有一筆'),
    ]

    # ── 寫（replace_health 呼叫；payload 已檢查過） ─────────────────────────
    @api.model
    def _console_day_of(self, computed_at):
        moment = pytz.utc.localize(fields.Datetime.to_datetime(computed_at))
        return moment.astimezone(pytz.timezone(DAY_TIMEZONE)).date()

    @api.model
    def _console_record_day(self, source, payload):
        """寫這一天每站一筆（同一天已有就蓋掉）；回傳今天新變紅的格子 [{'site','category','label','value'}…]。"""
        Day = self.sudo()
        day = self._console_day_of(payload['computed_at'])
        mine = [('source_id', '=', source.id)]
        levels, values = defaultdict(dict), {}
        for light in payload['lights']:
            levels[light['site']][light['category']] = light['level']
            values[(light['site'], light['category'])] = light['value']
        latest = Day.search(mine, order='day desc', limit=1).day
        earlier = Day.search(mine + [('day', '<', day)], order='day desc', limit=1).day
        previous = {row.name: row.levels or {} for row in Day.search(mine + [('day', '=', earlier)])} if earlier else {}
        today = Day.search(mine + [('day', '=', day)])
        already = {row.name: row.levels or {} for row in today}
        new_red = []
        if not latest or day >= latest:          # 補寫比最新一天還舊的資料：不通知過去的事
            labels = dict(CATEGORY_SELECTION)
            for site in payload['sites']:
                name = site['name']
                if name not in previous:         # 第一天、或這一站之前沒有紀錄：沒有可比的
                    continue
                for category in KIND_CATEGORIES[site['kind']]:
                    if (levels[name].get(category) == LEVEL_DANGER
                            and previous[name].get(category) != LEVEL_DANGER
                            and already.get(name, {}).get(category) != LEVEL_DANGER):
                        new_red.append({'site': name, 'category': category, 'label': labels[category],
                                        'value': values[(name, category)]})
        disk = {row['name']: row['disk_version'] for row in payload['modules']}
        installed = defaultdict(dict)
        for row in payload['modules']:
            for cell in row['installs']:
                if cell['version']:
                    installed[cell['site']][row['name']] = cell['version']
        today.unlink()
        rows = []
        for site in payload['sites']:
            name, host = site['name'], site['kind'] == SITE_KIND_HOST
            mods = disk if host else installed.get(name, {})
            rows.append({
                'source_id': source.id, 'day': day, 'name': name, 'db_name': site['db_name'], 'kind': site['kind'],
                'sequence': site['sequence'], 'db_size_mb': site['db_size_mb'] or 0,
                'levels': levels.get(name, {}), 'modules': mods,
                'behind': [] if host else sorted(mod for mod, version in mods.items()
                                                 if disk.get(mod) and version != disk[mod]),
            })
        Day.create(rows)
        if new_red:
            self._console_post_new_red(new_red)
        return new_red

    @api.model
    def _console_post_new_red(self, new_red):
        """站內「小控台」頻道說一聲（OdooBot 發；一行一格，跟 Discord 那則同樣的字）。頻道被刪了就不發。"""
        channel = self.env.ref(CHANNEL_XMLID, raise_if_not_found=False)
        if not channel:
            return
        items = Markup().join(Markup('<li>%s</li>') % f"{row['site']}：{row['label']} {row['value']}" for row in new_red)
        body = Markup('<p><b>%s</b>（%s）</p><ul>%s</ul><p><a href="%s">到站台健康看</a></p>') % (
            NEW_RED_TITLE, _('今天新變紅 %s 格', len(new_red)), items, BOARD_URL)
        channel.sudo().message_post(body=body, author_id=self.env.ref('base.partner_root').id,
                                    message_type='comment', subtype_xmlid='mail.mt_comment')

    # ── 站台健康頁：第 N 天、庫長多快 ─────────────────────────────────────
    @api.model
    def _console_board_history(self, source, rows):
        """在 get_board 的每一列補上 growth_text、每一格補上 streak_days（照呼叫的人自己的權限讀）。"""
        records = self.search_read([('source_id', '=', source.id)], ['day', 'name', 'levels', 'db_size_mb']) \
            if source else []
        by_site = defaultdict(dict)
        for record in records:
            by_site[record['name']][record['day']] = record
        latest = max((record['day'] for record in records), default=None)
        for row in rows:
            history = by_site.get(row['name'], {})
            now = history.get(latest)
            for cell in row['lights']:
                cell['streak_days'] = self._console_streak(history, latest, cell['category']) \
                    if now and cell['level'] in LIT_LEVELS else 0
            window = HOST_GROWTH_DAYS if row['kind'] == SITE_KIND_HOST else SITE_GROWTH_DAYS
            row['growth_text'] = self._console_growth_text(history, latest, window) if now else ''
            fresh = now and row['kind'] != SITE_KIND_HOST and not row['stale']
            row['phase'], row['phase_text'] = self._console_phase(history, latest) if fresh else ('', '')

    @api.model
    def _console_phase(self, history, latest):
        """這一站在哪個階段：(代號, 畫面上的字)。整天都沒量到（全灰）的不算好日子。"""
        count, day = 0, latest
        while day in history:
            levels = set((history[day]['levels'] or {}).values())
            if LEVEL_DANGER in levels or not levels - {LEVEL_MUTED}:
                break
            count += 1
            day -= timedelta(days=1)
        if count >= WATCH_DAYS:
            return 'stable', _('%s 天沒紅燈', count)
        if count:
            return 'watch', _('觀察 %(count)s／%(total)s 天', count=count, total=WATCH_DAYS)
        if LEVEL_DANGER in (history[latest]['levels'] or {}).values():
            return 'todo', _('待處理')
        return '', ''

    @api.model
    def _console_streak(self, history, latest, category):
        count, day = 0, latest
        while day in history and (history[day]['levels'] or {}).get(category) in LIT_LEVELS:
            count += 1
            day -= timedelta(days=1)
        return count

    @api.model
    def _console_growth_text(self, history, latest, window):
        size = history[latest]['db_size_mb']
        bases = [day for day, record in history.items()
                 if latest - timedelta(days=window) <= day < latest and record['db_size_mb'] > 0]
        if size <= 0 or not bases:
            return ''
        base = min(bases)
        return _('近 %(days)s 天 %(delta)s', days=(latest - base).days,
                 delta=_size_delta_text(size - history[base]['db_size_mb']))

    # ── 換版紀錄頁 ───────────────────────────────────────────────────────
    @api.model
    def _console_day_label(self, day):
        return _('%(date)s（%(weekday)s）', date=day.strftime('%m-%d'), weekday=WEEKDAYS[day.weekday()])

    @api.model
    def get_version_history(self, source_code=MEASURE_SOURCE_CODE):
        """換版紀錄：每站現在落後幾個模組、從哪天開始；近 HISTORY_DAYS 天每天哪一站換了哪些模組、線上程式換了哪些。

        照呼叫的人自己的權限讀（沒有控台權限的人讀來源時就被擋）。
        """
        source = self.env['console.health.source'].search([('code', '=', source_code)], limit=1)
        result = {'first_day': False, 'latest_day': False, 'days': HISTORY_DAYS, 'sites': [], 'events': []}
        if not source:
            return result
        mine = [('source_id', '=', source.id)]
        # 「從哪天開始落後」要往前看全部（只讀小欄位）；版號只讀近 HISTORY_DAYS 天（再多一天當比較的起點）
        slim = self.search_read(mine, ['day', 'name', 'kind', 'sequence', 'behind'], order='day, sequence, id')
        if not slim:
            return result
        first, latest = slim[0]['day'], slim[-1]['day']
        result.update(first_day=first.strftime(DATE_FORMAT), latest_day=latest.strftime(DATE_FORMAT))
        by_site = defaultdict(dict)
        for record in slim:
            by_site[record['name']][record['day']] = record
        for record in slim:
            if record['day'] != latest or record['kind'] == SITE_KIND_HOST:
                continue
            result['sites'].append(self._console_behind_row(record, by_site[record['name']]))
        start = latest - timedelta(days=HISTORY_DAYS)
        full = self.search_read(mine + [('day', '>=', start - timedelta(days=HISTORY_DAYS))],
                                ['day', 'name', 'kind', 'modules'], order='day, sequence, id')
        result['events'] = self._console_events(full, start)
        return result

    @api.model
    def _console_behind_row(self, record, history):
        behind = record['behind'] or []
        since, before_records, days = '', False, 0
        if behind:
            day, earliest = record['day'], min(history)
            while day - timedelta(days=1) in history and history[day - timedelta(days=1)]['behind']:
                day -= timedelta(days=1)
            since, before_records = day.strftime(DATE_FORMAT), day == earliest
            days = (record['day'] - day).days + 1
        return {
            'name': record['name'],
            'kind': record['kind'],
            'behind_count': len(behind),
            'behind_modules': behind[:BEHIND_LIST_MAX],
            'behind_more': max(0, len(behind) - BEHIND_LIST_MAX),
            'since': since,
            'since_before_records': before_records,
            'behind_days': days,
        }

    @api.model
    def _console_events(self, records, start):
        """跟同一站上一個有量到的那天比；只列有變化的日子，新的在前。

        同一天換的東西一模一樣的站併成一塊（照站台順序）；跟線上程式換的完全一樣的標 same_as_deploy，
        畫面上只寫「當天跟上」不再重列模組——換版工具通常一次升好每一站，不併的話同一串模組會重複五、六次。
        """
        last = {}
        events = {}
        for record in records:
            name, day = record['name'], record['day']
            before = last.get(name)
            last[name] = record
            if before is None or day < start:
                continue
            host = record['kind'] == SITE_KIND_HOST
            changes = _module_changes(before['modules'] or {}, record['modules'] or {}, both_only=host)
            if not changes:
                continue
            event = events.setdefault(day, {'day': day.strftime(DATE_FORMAT), 'label': self._console_day_label(day),
                                            'deploy': [], 'sites': []})
            if host:
                event['deploy'] = changes
                continue
            block = next((block for block in event['sites'] if block['changes'] == changes), None)
            if block:
                block['sites'].append(name)
            else:
                event['sites'].append({'sites': [name], 'changes': changes, 'same_as_deploy': False})
        for event in events.values():
            for block in event['sites']:
                block['same_as_deploy'] = bool(event['deploy']) and block['changes'] == event['deploy']
        return [events[day] for day in sorted(events, reverse=True)]
