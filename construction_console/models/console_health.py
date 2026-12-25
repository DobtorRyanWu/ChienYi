# -*- coding: utf-8 -*-
"""站台健康（2026-12-10）：每個客戶站一列，一顆總燈＋九顆小燈（網頁、版本、資料、金鑰、工程、備份、憑證、排程、錯誤），
最前面一張「主機」卡（磁碟、資料庫）。

資料全部由正式站主機自己量：NAS 上的量測程式（tools/console_agent/nas/console_measure.py）每天量一次，
拉資料程式（tools/console_agent/pull_health.py）把量測結果、控台庫裡的租戶與工程總覽整理成每站的燈與明細，
用 replace_health() 整批寫進來。**燈號（紅黃綠灰）由拉資料程式判**，本模組只負責把關、存、顯示——
之後多量什麼，多半只改主機上的工具，不必換這個模組的版本。

* console.health.source：一個量測來源（code＝measure）。記資料時間、上次成功、上次失敗與原因。
* console.site：一站一列（站名、庫名、種類：正式站／範本庫／主機、庫大小）；燈與總燈由 console.site.light 算出來顯示。
  每種站該有哪幾類燈見 KIND_CATEGORIES（正式站與範本庫九類、主機兩類）。
* console.site.light：一站一類一筆（燈號、徽章上的字、說明）。
* console.site.finding：點小燈看到的明細（哪一站、哪一類、對象、訊息）。
* console.module.version（console_module_version.py）：模組版本對照（一個模組一列：線上程式｜各站庫裡）。

這幾張表所有帳號唯讀（ACL 只給讀）。寫入只有兩個方法，規矩與 console.tenant.replace_snapshot() 相同：
* replace_health(payload)：只有「控台拉資料」帳號能呼叫；先整批檢查（鍵、型別、筆數、互相對得上、
  每站該有的燈齊全），全部合格才在同一個交易裡刪舊建新；任何一項不合格 → 舊資料不動、記失敗原因、
  回 {'ok': False, 'reason'}。
* record_pull_failure(reason)：拉資料程式在量測那一端失敗時呼叫，只記失敗。
"""
from urllib.parse import urlsplit

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .console_tenant import (
    FAILURE_REASON_MAX, PULL_FAILED, PULL_NEVER, PULL_OK, PULL_STALE, PULL_STATE_SELECTION, PULLER_GROUP_XMLID,
    REPORT_LIMIT, STALE_AFTER, _is_int, _value_ok,
)

# ── 燈的類別（順序＝畫面上的順序）。tools/console_agent/pull_health.py 的 CATEGORIES／HOST_CATEGORIES 要相同 ──
CATEGORY_WEB = 'web'            # 網頁：登入頁有沒有回應
CATEGORY_VERSION = 'version'    # 版本：庫裡的版號跟線上程式一不一樣
CATEGORY_DATA = 'data'          # 資料：工程數字有沒有拉到
CATEGORY_KEY = 'key'            # 金鑰：拉資料用的金鑰還剩幾天
CATEGORY_PROJECT = 'project'    # 工程：沒寫日誌、逾期缺失、檢驗待補
CATEGORY_BACKUP = 'backup'      # 備份：最近一份備份是多久以前
CATEGORY_CERT = 'cert'          # 憑證：網址的 TLS 憑證還剩幾天
CATEGORY_CRON = 'cron'          # 排程：有沒有該跑沒跑的排程
CATEGORY_ERROR = 'error'        # 錯誤：昨天 odoo.log 的錯誤、近 24 小時的寄信失敗
CATEGORY_DISK = 'disk'          # （主機）磁碟：最滿的那個掛載點
CATEGORY_DATABASE = 'database'  # （主機）資料庫：各庫合計多大
CATEGORY_SELECTION = [
    (CATEGORY_WEB, '網頁'),
    (CATEGORY_VERSION, '版本'),
    (CATEGORY_DATA, '資料'),
    (CATEGORY_KEY, '金鑰'),
    (CATEGORY_PROJECT, '工程'),
    (CATEGORY_BACKUP, '備份'),
    (CATEGORY_CERT, '憑證'),
    (CATEGORY_CRON, '排程'),
    (CATEGORY_ERROR, '錯誤'),
    (CATEGORY_DISK, '磁碟'),
    (CATEGORY_DATABASE, '資料庫'),
]
CATEGORIES = tuple(code for code, _label in CATEGORY_SELECTION)
SITE_CATEGORIES = (CATEGORY_WEB, CATEGORY_VERSION, CATEGORY_DATA, CATEGORY_KEY, CATEGORY_PROJECT, CATEGORY_BACKUP,
                   CATEGORY_CERT, CATEGORY_CRON, CATEGORY_ERROR)
HOST_CATEGORIES = (CATEGORY_DISK, CATEGORY_DATABASE)
CATEGORY_SEQUENCE = {code: index for index, code in enumerate(CATEGORIES)}

LEVEL_OK = 'ok'
LEVEL_WARNING = 'warning'
LEVEL_DANGER = 'danger'
LEVEL_MUTED = 'muted'           # 灰：沒量、不適用、或資料過時（不算問題，也不算正常）
LEVEL_SELECTION = [
    (LEVEL_OK, '正常'),
    (LEVEL_WARNING, '注意'),
    (LEVEL_DANGER, '異常'),
    (LEVEL_MUTED, '未量'),
]
LEVELS = frozenset(dict(LEVEL_SELECTION))
LEVEL_RANK = {LEVEL_MUTED: 0, LEVEL_OK: 1, LEVEL_WARNING: 2, LEVEL_DANGER: 3}   # 總燈取最嚴重的那一顆

SITE_KIND_SITE = 'site'         # 正式站
SITE_KIND_TEMPLATE = 'template'  # 開新站用的範本庫（只比版號）
SITE_KIND_HOST = 'host'         # 正式站主機本身（磁碟、資料庫合計）：一張卡，不是一個庫
SITE_KIND_SELECTION = [(SITE_KIND_SITE, '正式站'), (SITE_KIND_TEMPLATE, '範本庫'), (SITE_KIND_HOST, '主機')]
# 每種站該有哪幾類燈（缺一類、多一類都拒寫）
KIND_CATEGORIES = {
    SITE_KIND_SITE: SITE_CATEGORIES,
    SITE_KIND_TEMPLATE: SITE_CATEGORIES,
    SITE_KIND_HOST: HOST_CATEGORIES,
}
HOST_MAX = 1                    # 主機卡最多一張（只有一台正式站主機）
MB_PER_GB = 1024

TEXT_MAX = 2000                              # 一則訊息最多幾個字（拉資料程式要先截短；超過就拒寫）
NAME_MAX = 200                               # 站名、徽章文字、對象這類短字串最多幾個字
TIME_FORMAT = '%m-%d %H:%M'                  # 畫面上的時間格式（看的人的時區）
REASON_PREVIEW = 80                          # 站台上的失敗原因只顯示前幾個字（全文在「量測狀態」）
SEPARATOR = '｜'
MEASURE_SOURCE_CODE = 'measure'             # 模組自己建的那個量測來源（data/console_health_data.xml）
BOARD_LINE_MAX = 120                        # 站台健康頁上一行說明、一筆明細最多顯示幾個字（全文點進去看）
FINDING_JOIN = '：'                          # 第一筆明細：「對象：訊息第一行」

PAYLOAD_KEYS = frozenset({'computed_at', 'sites', 'lights', 'findings', 'modules',
                          'site_count', 'light_count', 'finding_count', 'module_count'})
# 型別代號沿用 console_tenant._value_ok；另加 datetime、installs（見 _health_value_ok）
# db_size_mb：庫的大小（MB；主機卡是 False）。用 MB 不用 byte：XML-RPC 的整數只到 2^31，幾 GB 的庫會超過
SITE_SCHEMA = {'name': 'str', 'db_name': 'str', 'kind': 'str', 'sequence': 'int', 'db_size_mb': 'int_or_false'}
LIGHT_SCHEMA = {'site': 'str', 'category': 'str', 'level': 'str', 'value': 'str', 'note': 'str_or_false'}
FINDING_SCHEMA = {'site': 'str', 'category': 'str', 'title': 'str', 'message': 'str_or_false'}
MODULE_SCHEMA = {
    'name': 'str',                    # 模組的技術名稱
    'disk_version': 'str_or_false',   # 線上程式（主機磁碟上）的版號
    'installs': 'installs',           # 各站庫裡的版號：[{'site': 站名, 'version': 版號或 False（沒裝）}, …]
}
INSTALL_SCHEMA = {'site': 'str', 'version': 'str_or_false'}


def _health_value_ok(kind, value):
    """一個值合不合型別。字串另外檢查長度上限與 NUL 字元（資料庫收不下）。"""
    if kind == 'datetime':
        try:
            return isinstance(value, str) and bool(fields.Datetime.to_datetime(value))
        except ValueError:
            return False
    if kind == 'installs':
        return isinstance(value, list) and all(
            isinstance(row, dict) and set(row) == set(INSTALL_SCHEMA)
            and all(_health_value_ok(sub, row[key]) for key, sub in INSTALL_SCHEMA.items()) for row in value)
    if isinstance(value, str) and (len(value) > TEXT_MAX or '\x00' in value):
        return False
    return _value_ok(kind, value)


def _listed(values):
    return '、'.join(str(value) for value in values[:REPORT_LIMIT])


def _first_line(text):
    """多行文字只留第一行（截到 BOARD_LINE_MAX 字）；沒有就是空字串。"""
    lines = (text or '').strip().splitlines()
    return lines[0][:BOARD_LINE_MAX] if lines else ''


class ConsoleHealthSource(models.Model):
    _name = 'console.health.source'
    _description = '控台量測來源'
    _order = 'sequence, id'

    name = fields.Char(string='來源', required=True)
    code = fields.Char(string='代碼', required=True, index=True,
                       help='拉資料程式用它找到要寫的那一筆（例：measure）')
    sequence = fields.Integer(string='排序', default=10)
    site_ids = fields.One2many('console.site', 'source_id', string='站台')
    module_ids = fields.One2many('console.module.version', 'source_id', string='模組版本')
    site_count = fields.Integer(string='站數', compute='_compute_site_count')
    data_computed_at = fields.Datetime(string='量測時間', readonly=True, help='目前這份燈號是什麼時候量的')
    last_success_at = fields.Datetime(string='上次成功', readonly=True)
    last_failure_at = fields.Datetime(string='上次失敗', readonly=True)
    last_failure_reason = fields.Text(string='上次失敗原因', readonly=True)
    pull_state = fields.Selection(PULL_STATE_SELECTION, string='量測狀態', compute='_compute_pull_state')

    _sql_constraints = [
        ('code_uniq', 'unique(code)', '來源代碼不可重複'),
    ]

    def _compute_site_count(self):
        counts = dict(self.env['console.site']._read_group([('source_id', 'in', self.ids)], ['source_id'], ['__count']))
        for source in self:
            source.site_count = counts.get(source, 0)

    @api.depends('last_success_at', 'last_failure_at')
    def _compute_pull_state(self):
        now = fields.Datetime.now()
        for source in self:
            if source.last_failure_at and (not source.last_success_at
                                           or source.last_failure_at >= source.last_success_at):
                source.pull_state = PULL_FAILED
            elif not source.last_success_at:
                source.pull_state = PULL_NEVER
            elif now - source.last_success_at > STALE_AFTER:
                source.pull_state = PULL_STALE
            else:
                source.pull_state = PULL_OK

    def _console_state_note(self, state):
        """量測過時、或上次量測失敗時要寫在畫面上的提醒（其他狀態沒有提醒）。"""
        self.ensure_one()
        if state == PULL_STALE:
            when = fields.Datetime.context_timestamp(self, self.data_computed_at).strftime(TIME_FORMAT) \
                if self.data_computed_at else _('（不明）')
            return _('量測過時：%s 之後就沒有新的量測，燈號不可當真', when)
        if state == PULL_FAILED:
            reason = (self.last_failure_reason or '').strip().splitlines()
            preview = reason[0][:REASON_PREVIEW] if reason else _('（未提供原因）')
            return _('上次量測失敗，顯示的是舊資料：%s', preview)
        return False

    # ── 拉資料程式呼叫的兩個方法 ─────────────────────────────────────────
    def _console_check_health_puller(self):
        """呼叫者（env.user，不因 sudo 跳過）必須是「控台拉資料」帳號。"""
        if not self.env.user.has_group(PULLER_GROUP_XMLID):
            raise AccessError(_('只有「控台拉資料」帳號可以寫入站台健康。'))

    def _console_mark_failure(self, reason):
        self.ensure_one()
        self.sudo().write({
            'last_failure_at': fields.Datetime.now(),
            'last_failure_reason': (reason or _('（未提供原因）'))[:FAILURE_REASON_MAX],
        })

    def record_pull_failure(self, reason):
        """拉資料程式在量測那一端失敗（量測檔沒產生、太舊、格式不對、讀不到租戶）時呼叫：只記失敗，舊資料不動。"""
        self.ensure_one()
        self._console_check_health_puller()
        if not isinstance(reason, str) or not reason:
            raise ValidationError(_('失敗原因必須是非空字串。'))
        self._console_mark_failure(reason)
        return True

    # ── 整批檢查 ─────────────────────────────────────────────────────────
    def _console_rows_problem(self, rows, schema, label):
        """一批列的格式問題（字串）；都沒問題回 None。"""
        problems = []
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                problems.append(_('第 %s 列不是物件', index + 1))
                continue
            missing = sorted(set(schema) - set(row))
            extra = sorted(set(row) - set(schema))
            if missing or extra:
                problems.append(_('第 %(no)s 列鍵不符（缺 %(missing)s；多 %(extra)s）', no=index + 1,
                                  missing=', '.join(missing) or '無', extra=', '.join(extra) or '無'))
                continue
            bad = [key for key, kind in schema.items() if not _health_value_ok(kind, row[key])]
            if bad:
                problems.append(_('第 %(no)s 列型別不符：%(keys)s', no=index + 1, keys=', '.join(bad[:REPORT_LIMIT])))
        if problems:
            return _('%(label)s格式不符（%(count)s 列），拒寫：%(sample)s', label=label, count=len(problems),
                     sample='；'.join(problems[:REPORT_LIMIT]))
        return None

    def _console_health_problem(self, payload):
        """整批檢查；回傳拒寫原因（字串），全部合格回 None。"""
        if not isinstance(payload, dict) or set(payload) != PAYLOAD_KEYS:
            keys = sorted(payload) if isinstance(payload, dict) else type(payload).__name__
            return _('資料的鍵不符（收到 %(got)s；要 %(want)s）', got=keys, want=sorted(PAYLOAD_KEYS))
        sites, lights, findings, modules = (payload['sites'], payload['lights'], payload['findings'],
                                            payload['modules'])
        if not all(isinstance(rows, list) for rows in (sites, lights, findings, modules)):
            return _('sites／lights／findings／modules 必須都是清單')
        if not _health_value_ok('datetime', payload['computed_at']):
            return _('量測時間（computed_at）不是日期時間字串：%r', payload['computed_at'])
        # 上游說有幾筆，就要有幾筆
        for rows, key, label in ((sites, 'site_count', _('站台')), (lights, 'light_count', _('燈號')),
                                 (findings, 'finding_count', _('明細')), (modules, 'module_count', _('模組'))):
            declared = payload[key]
            if not _is_int(declared) or declared < 0:
                return _('%(label)s筆數（%(key)s）不是非負整數：%(value)r', label=label, key=key, value=declared)
            if len(rows) != declared:
                return _('筆數不符：量測回報%(label)s %(total)s 筆，送來 %(got)s 筆；拒寫，保留舊資料（控台伺服器檢查）',
                         label=label, total=declared, got=len(rows))
        if not sites:
            return _('站台是 0 站：拒寫，保留舊資料（控台伺服器檢查）。量測不可能一站都沒有。')
        old_modules = len(self.sudo().module_ids)
        if old_modules and not modules:
            return _('模組數從 %s 變成 0：拒寫，保留舊資料（控台伺服器檢查）。量測不可能一個模組都沒有。', old_modules)
        for rows, schema, label in ((sites, SITE_SCHEMA, _('站台')), (lights, LIGHT_SCHEMA, _('燈號')),
                                    (findings, FINDING_SCHEMA, _('明細')), (modules, MODULE_SCHEMA, _('模組'))):
            problem = self._console_rows_problem(rows, schema, label)
            if problem:
                return problem
        return (self._console_sites_problem(sites) or self._console_lights_problem(sites, lights)
                or self._console_findings_problem(sites, findings) or self._console_modules_problem(sites, modules))

    def _console_sites_problem(self, sites):
        names = [site['name'] for site in sites]
        if len(set(names)) != len(names) or len({site['db_name'] for site in sites}) != len(sites):
            return _('站名或庫名重複，拒寫')
        long_names = [site['name'] for site in sites
                      if len(site['name']) > NAME_MAX or len(site['db_name']) > NAME_MAX]
        if long_names:
            return _('站名或庫名太長（超過 %(max)s 字），拒寫：%(names)s', max=NAME_MAX, names=_listed(long_names))
        kinds = dict(SITE_KIND_SELECTION)
        odd = [site['name'] for site in sites if site['kind'] not in kinds]
        if odd:
            return _('站台的種類不認得（只收 %(kinds)s），拒寫：%(names)s', kinds=', '.join(kinds), names=_listed(odd))
        hosts = [site['name'] for site in sites if site['kind'] == SITE_KIND_HOST]
        if len(hosts) > HOST_MAX:
            return _('主機卡最多 %(max)s 張，送來 %(count)s 張，拒寫：%(names)s', max=HOST_MAX, count=len(hosts),
                     names=_listed(hosts))
        if len(hosts) == len(sites):
            return _('只有主機卡、一個庫都沒有：拒寫，保留舊資料（控台伺服器檢查）。')
        negative = [site['name'] for site in sites if site['db_size_mb'] is not False and site['db_size_mb'] < 0]
        if negative:
            return _('庫大小是負的，拒寫：%s', _listed(negative))
        return None

    def _console_lights_problem(self, sites, lights):
        """每一站該有的燈（KIND_CATEGORIES）各一顆、不多不少、燈號是認得的值；回傳拒寫原因或 None。"""
        kinds = {site['name']: site['kind'] for site in sites}
        strays = sorted({light['site'] for light in lights if light['site'] not in kinds})
        if strays:
            return _('燈號指到不存在的站，拒寫：%s', _listed(strays))
        odd = sorted({light['category'] for light in lights if light['category'] not in CATEGORY_SEQUENCE})
        if odd:
            return _('燈號的類別不認得（只收 %(want)s），拒寫：%(got)s', want=', '.join(CATEGORIES), got=_listed(odd))
        wrong = self._console_wrong_kind(kinds, lights)
        if wrong:
            return _('燈號的類別跟站的種類不合（主機只有磁碟、資料庫；站台沒有這兩類），拒寫：%s', _listed(wrong))
        odd = sorted({light['level'] for light in lights if light['level'] not in LEVELS})
        if odd:
            return _('燈號的值不認得（只收 %(want)s），拒寫：%(got)s', want=', '.join(sorted(LEVELS)), got=_listed(odd))
        long_values = [f"{light['site']}／{light['category']}" for light in lights if len(light['value']) > NAME_MAX]
        if long_values:
            return _('燈號上的字太長（超過 %(max)s 字），拒寫：%(which)s', max=NAME_MAX, which=_listed(long_values))
        pairs = [(light['site'], light['category']) for light in lights]
        doubled = sorted({f'{site}／{category}' for site, category in pairs if pairs.count((site, category)) > 1})
        if doubled:
            return _('同一站同一類的燈出現多次，拒寫：%s', _listed(doubled))
        got = set(pairs)
        labels = dict(CATEGORY_SELECTION)
        missing = [f'{name} 少了{labels[category]}' for name, kind in kinds.items() for category in KIND_CATEGORIES[kind]
                   if (name, category) not in got]
        if missing:
            return _('每一站該有的燈要齊全，拒寫：%s', _listed(missing))
        return None

    @api.model
    def _console_wrong_kind(self, kinds, rows):
        """類別不是這種站該有的那幾列（站名／類別）。站名與類別都已確認認得。"""
        return sorted({f"{row['site']}／{row['category']}" for row in rows
                       if row['category'] not in KIND_CATEGORIES[kinds[row['site']]]})

    def _console_findings_problem(self, sites, findings):
        kinds = {site['name']: site['kind'] for site in sites}
        strays = sorted({finding['site'] for finding in findings if finding['site'] not in kinds})
        if strays:
            return _('明細指到不存在的站，拒寫：%s', _listed(strays))
        odd = sorted({finding['category'] for finding in findings if finding['category'] not in CATEGORY_SEQUENCE})
        if odd:
            return _('明細的類別不認得，拒寫：%s', _listed(odd))
        wrong = self._console_wrong_kind(kinds, findings)
        if wrong:
            return _('明細的類別跟站的種類不合，拒寫：%s', _listed(wrong))
        long_titles = [finding['title'][:NAME_MAX] for finding in findings if len(finding['title']) > NAME_MAX]
        if long_titles:
            return _('明細的對象太長（超過 %(max)s 字），拒寫：%(titles)s', max=NAME_MAX, titles=_listed(long_titles))
        return None

    def _console_modules_problem(self, sites, modules):
        """模組版本對照那幾列互相對不對得上；回傳拒寫原因或 None。格式已經由 MODULE_SCHEMA 查過。
        對照表一庫一欄：主機卡不是庫，不在欄裡。"""
        names = [site['name'] for site in sites if site['kind'] != SITE_KIND_HOST]
        module_names = [row['name'] for row in modules]
        if len(set(module_names)) != len(module_names):
            return _('同一個模組出現多次（name 重複），拒寫')
        too_long = [row['name'][:NAME_MAX] for row in modules
                    if any(isinstance(text, str) and len(text) > NAME_MAX
                           for text in (row['name'], row['disk_version'],
                                        *(value for cell in row['installs'] for value in cell.values())))]
        if too_long:
            return _('模組的名稱或版號太長（超過 %(max)s 字），拒寫：%(names)s', max=NAME_MAX, names=_listed(too_long))
        # 對照表一站一欄：每一列的站台要跟站台清單一樣、順序也一樣
        ragged = [row['name'] for row in modules if [cell['site'] for cell in row['installs']] != names]
        if ragged:
            return _('模組版本每一列的站台要跟站台清單相同（主機卡除外；順序也要相同），這幾列不一樣，拒寫：%s',
                     _listed(ragged))
        return None

    def replace_health(self, payload):
        """整批替換這個來源的站台、燈號、明細與模組版本（一個交易）。回 {'ok': True, 筆數…} 或 {'ok': False, 'reason'}。

        同一個交易裡也寫當天的每日紀錄（console.site.day；同一天重跑就蓋掉），回傳的 new_red 是今天新變紅的格子
        （第 C 段，18.0.1.4.0 起；拉資料程式拿它發 Discord）。
        """
        self.ensure_one()
        self._console_check_health_puller()
        source = self.sudo()
        reason = source._console_health_problem(payload)
        if reason:
            source._console_mark_failure(reason)
            return {'ok': False, 'reason': reason}
        source.site_ids.unlink()             # 燈號與明細跟著站台一起刪（cascade）
        source.module_ids.unlink()
        env = self.env
        sites = env['console.site'].sudo().create([
            dict({key: site[key] for key in SITE_SCHEMA}, source_id=source.id) for site in payload['sites']])
        site_by_name = {site.name: site.id for site in sites}
        lights = env['console.site.light'].sudo().create([{
            'site_id': site_by_name[light['site']],
            'category': light['category'],
            'level': light['level'],
            'value': light['value'],
            'note': light['note'],
        } for light in payload['lights']])
        findings = env['console.site.finding'].sudo().create([{
            'site_id': site_by_name[finding['site']],
            'category': finding['category'],
            'title': finding['title'],
            'message': finding['message'],
        } for finding in payload['findings']])
        modules = env['console.module.version'].sudo().create([{
            'source_id': source.id,
            'name': row['name'],
            'disk_version': row['disk_version'],
            'installs': [[cell['site'], cell['version']] for cell in row['installs']],
        } for row in payload['modules']])
        new_red = env['console.site.day']._console_record_day(source, payload)
        source.write({'data_computed_at': payload['computed_at'], 'last_success_at': fields.Datetime.now()})
        return {'ok': True, 'sites': len(sites), 'lights': len(lights), 'findings': len(findings),
                'modules': len(modules), 'new_red': new_red}


class ConsoleSite(models.Model):
    _name = 'console.site'
    _description = '控台站台健康'
    _order = 'sequence, id'

    source_id = fields.Many2one('console.health.source', string='來源', required=True, ondelete='cascade', index=True)
    name = fields.Char(string='站名', required=True, help='jt、th…；範本庫顯示 golden')
    db_name = fields.Char(string='庫名', required=True)
    kind = fields.Selection(SITE_KIND_SELECTION, string='種類', required=True, default=SITE_KIND_SITE)
    sequence = fields.Integer(string='排序', default=10)
    db_size_mb = fields.Integer(string='庫大小（MB）', help='量測那時這個庫在資料庫裡佔多大（不含附件檔案區）；主機卡沒有')
    db_size_text = fields.Char(string='庫大小', compute='_compute_db_size_text')
    light_ids = fields.One2many('console.site.light', 'site_id', string='燈號')
    finding_ids = fields.One2many('console.site.finding', 'site_id', string='明細')
    tenant_id = fields.Many2one('console.tenant', string='租戶', compute='_compute_tenant',
                                help='控台「租戶」裡庫名相同的那一筆（拉工程數字用）')
    data_computed_at = fields.Datetime(related='source_id.data_computed_at', string='量測時間')
    # 畫面上顯示的：每類一顆燈＋總燈（這種站沒有的類別是灰、沒有字）。量測過時（太久沒有新的）全部變灰，字還在
    is_stale = fields.Boolean(string='量測過時', compute='_compute_lights')
    note = fields.Char(string='提醒', compute='_compute_lights', help='量測過時、或上次量測失敗（顯示的是舊資料）時寫在這裡')
    overall_level = fields.Selection(LEVEL_SELECTION, string='總燈', compute='_compute_lights')
    overall_value = fields.Char(string='總燈的字', compute='_compute_lights')
    web_level = fields.Selection(LEVEL_SELECTION, string='網頁燈號', compute='_compute_lights')
    web_value = fields.Char(string='網頁', compute='_compute_lights')
    version_level = fields.Selection(LEVEL_SELECTION, string='版本燈號', compute='_compute_lights')
    version_value = fields.Char(string='版本', compute='_compute_lights')
    data_level = fields.Selection(LEVEL_SELECTION, string='資料燈號', compute='_compute_lights')
    data_value = fields.Char(string='資料', compute='_compute_lights')
    key_level = fields.Selection(LEVEL_SELECTION, string='金鑰燈號', compute='_compute_lights')
    key_value = fields.Char(string='金鑰', compute='_compute_lights')
    project_level = fields.Selection(LEVEL_SELECTION, string='工程燈號', compute='_compute_lights')
    project_value = fields.Char(string='工程', compute='_compute_lights')
    backup_level = fields.Selection(LEVEL_SELECTION, string='備份燈號', compute='_compute_lights')
    backup_value = fields.Char(string='備份', compute='_compute_lights')
    cert_level = fields.Selection(LEVEL_SELECTION, string='憑證燈號', compute='_compute_lights')
    cert_value = fields.Char(string='憑證', compute='_compute_lights')
    cron_level = fields.Selection(LEVEL_SELECTION, string='排程燈號', compute='_compute_lights')
    cron_value = fields.Char(string='排程', compute='_compute_lights')
    error_level = fields.Selection(LEVEL_SELECTION, string='錯誤燈號', compute='_compute_lights')
    error_value = fields.Char(string='錯誤', compute='_compute_lights')
    disk_level = fields.Selection(LEVEL_SELECTION, string='磁碟燈號', compute='_compute_lights')
    disk_value = fields.Char(string='磁碟', compute='_compute_lights')
    database_level = fields.Selection(LEVEL_SELECTION, string='資料庫燈號', compute='_compute_lights')
    database_value = fields.Char(string='資料庫', compute='_compute_lights')

    @api.depends('db_name')
    def _compute_tenant(self):
        names = [name for name in self.mapped('db_name') if name]
        Tenant = self.env['console.tenant']
        tenants = {tenant.db_name: tenant for tenant in Tenant.search([('db_name', 'in', names)])} if names else {}
        for site in self:
            site.tenant_id = tenants.get(site.db_name) or Tenant

    @api.depends('db_size_mb', 'kind')
    def _compute_db_size_text(self):
        for site in self:
            size = site.db_size_mb
            if site.kind == SITE_KIND_HOST or not size:
                site.db_size_text = False
            elif size >= MB_PER_GB:
                site.db_size_text = _('庫 %s GB', f'{size / MB_PER_GB:.1f}')
            else:
                site.db_size_text = _('庫 %s MB', size)

    @api.depends('kind', 'light_ids.level', 'light_ids.value', 'source_id.last_success_at',
                 'source_id.last_failure_at', 'source_id.data_computed_at')
    def _compute_lights(self):
        labels = dict(LEVEL_SELECTION)
        for site in self:
            state = site.source_id.pull_state
            stale = state in (PULL_STALE, PULL_NEVER)
            site.is_stale = stale
            site.note = site._console_source_note(state)
            by_category = {light.category: light for light in site.light_ids}
            own = KIND_CATEGORIES.get(site.kind, SITE_CATEGORIES)
            levels = []
            for category in CATEGORIES:
                if category not in own:          # 這種站沒有這一類（例：主機沒有網頁、站台沒有磁碟）
                    site[f'{category}_level'] = LEVEL_MUTED
                    site[f'{category}_value'] = False
                    continue
                light = by_category.get(category)
                level = light.level if light and light.level in LEVELS else LEVEL_MUTED
                levels.append(level)
                site[f'{category}_level'] = LEVEL_MUTED if stale else level
                site[f'{category}_value'] = light.value if light else labels[LEVEL_MUTED]
            site.overall_level, site.overall_value = self._console_overall(levels, stale)

    @api.model
    def _console_overall(self, levels, stale):
        """總燈：這張卡的燈裡最嚴重的那一顆（灰的不算）；字寫出幾顆紅、幾顆黃。"""
        if stale:
            return LEVEL_MUTED, _('過時')
        worst = max(levels, key=lambda level: LEVEL_RANK[level], default=LEVEL_MUTED)
        if worst == LEVEL_MUTED:
            return LEVEL_MUTED, _('未量')
        if worst == LEVEL_OK:
            return LEVEL_OK, _('正常')
        parts = [_('%(label)s %(count)s', label=label, count=levels.count(level))
                 for level, label in ((LEVEL_DANGER, _('異常')), (LEVEL_WARNING, _('注意'))) if level in levels]
        return worst, SEPARATOR.join(parts)

    def _console_source_note(self, state):
        self.ensure_one()
        return self.source_id._console_state_note(state)

    # ── 站台健康頁（檢查表／待處理／站卡三種長相共用的資料） ─────────────────
    @api.model
    def get_board(self, source_code=MEASURE_SOURCE_CODE):
        """整頁要的資料一次給：主機、各站每一格（燈號、字、說明、明細筆數與第一筆）、幾站紅幾站黃、提醒。

        照呼叫的人自己的權限讀（沒有控台權限的人在讀來源時就被擋）；燈號直接用計算欄位，
        所以「過時整列變灰」等規則跟清單、表單完全一樣。
        """
        source = self.env['console.health.source'].search([('code', '=', source_code)], limit=1)
        state = source.pull_state if source else PULL_NEVER
        labels = dict(CATEGORY_SELECTION)
        board = {
            'computed_at': fields.Datetime.context_timestamp(source, source.data_computed_at).strftime(TIME_FORMAT)
            if source.data_computed_at else False,
            'state': state,
            'stale': state in (PULL_STALE, PULL_NEVER),
            'note': source._console_state_note(state) if source else False,
            'host': False,
            'sites': [],
            'counts': dict.fromkeys((LEVEL_DANGER, LEVEL_WARNING, LEVEL_OK, LEVEL_MUTED), 0),
            'categories': [{'code': code, 'label': labels[code]} for code in SITE_CATEGORIES],
        }
        for site in self.search([('source_id', '=', source.id)]) if source else self.browse():
            row = site._console_board_row(labels)
            if site.kind == SITE_KIND_HOST:
                board['host'] = board['host'] or row
                continue
            board['sites'].append(row)
            board['counts'][row['overall_level']] += 1
        # 時間感（第 C 段）：每格連續亮幾天、每站近 7 天／主機近 30 天庫長多少、觀察期走到哪
        rows = ([board['host']] if board['host'] else []) + board['sites']
        self.env['console.site.day']._console_board_history(source, rows)
        return board

    def _console_board_row(self, labels):
        self.ensure_one()
        lights = {light.category: light for light in self.light_ids}
        findings = {}
        for finding in self.finding_ids:                # 已照類別、對象排好
            findings.setdefault(finding.category, []).append(finding)
        cells = []
        for category in KIND_CATEGORIES.get(self.kind, SITE_CATEGORIES):
            rows = findings.get(category, [])
            first = ''
            if rows:
                message = _first_line(rows[0].message)
                first = FINDING_JOIN.join(part for part in (rows[0].title, message) if part)[:BOARD_LINE_MAX]
            cells.append({
                'category': category,
                'label': labels[category],
                'level': self[f'{category}_level'],
                'value': self[f'{category}_value'] or '',
                'note': _first_line(lights[category].note) if category in lights else '',
                'finding_count': len(rows),
                'first_finding': first,
            })
        levels = [cell['level'] for cell in cells]
        if self.kind == SITE_KIND_TEMPLATE:
            subtitle = dict(SITE_KIND_SELECTION)[SITE_KIND_TEMPLATE]
        else:
            url = (self.tenant_id.url or '').strip()
            subtitle = (urlsplit(url).hostname or url) if url else ''
        return {
            'id': self.id,
            'name': self.name,
            'kind': self.kind,
            'db_name': self.db_name,
            'subtitle': subtitle,
            'db_size_text': self.db_size_text or '',
            'overall_level': self.overall_level,
            'overall_value': self.overall_value,
            'danger_count': levels.count(LEVEL_DANGER),
            'warning_count': levels.count(LEVEL_WARNING),
            'lights': cells,
            'stale': self.is_stale,
        }

    # ── 點小燈：開那一站那一類的明細 ─────────────────────────────────────
    def _console_open_light(self, category):
        self.ensure_one()
        title = _('%(site)s：%(light)s', site=self.name, light=dict(CATEGORY_SELECTION)[category])
        if not self.finding_ids.filtered(lambda finding: finding.category == category):
            light = self.light_ids.filtered(lambda row: row.category == category)[:1]
            text = SEPARATOR.join(part for part in (light.value, light.note) if part) or _('還沒有量到')
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {'type': 'info', 'title': title, 'message': _('%s（沒有要列的明細）', text)},
            }
        action = self.env['ir.actions.act_window']._for_xml_id('construction_console.action_console_site_finding')
        action['name'] = action['display_name'] = title      # 麵包屑顯示的是 display_name
        action['domain'] = [('site_id', '=', self.id), ('category', '=', category)]
        action['context'] = {}
        return action

    def action_open_web(self):
        return self._console_open_light(CATEGORY_WEB)

    def action_open_version(self):
        return self._console_open_light(CATEGORY_VERSION)

    def action_open_data(self):
        return self._console_open_light(CATEGORY_DATA)

    def action_open_key(self):
        return self._console_open_light(CATEGORY_KEY)

    def action_open_project(self):
        return self._console_open_light(CATEGORY_PROJECT)

    def action_open_backup(self):
        return self._console_open_light(CATEGORY_BACKUP)

    def action_open_cert(self):
        return self._console_open_light(CATEGORY_CERT)

    def action_open_cron(self):
        return self._console_open_light(CATEGORY_CRON)

    def action_open_error(self):
        return self._console_open_light(CATEGORY_ERROR)

    def action_open_disk(self):
        return self._console_open_light(CATEGORY_DISK)

    def action_open_database(self):
        return self._console_open_light(CATEGORY_DATABASE)


class ConsoleSiteLight(models.Model):
    _name = 'console.site.light'
    _description = '控台站台燈號'
    _order = 'site_id, category_sequence, id'
    _rec_name = 'category'

    site_id = fields.Many2one('console.site', string='站台', required=True, ondelete='cascade', index=True)
    category = fields.Selection(CATEGORY_SELECTION, string='類別', required=True)
    category_sequence = fields.Integer(string='類別排序', compute='_compute_category_sequence', store=True)
    level = fields.Selection(LEVEL_SELECTION, string='燈號', required=True)
    value = fields.Char(string='徽章上的字')
    note = fields.Text(string='說明')

    _sql_constraints = [
        ('site_category_uniq', 'unique(site_id, category)', '同一站同一類只有一顆燈'),
    ]

    @api.depends('category')
    def _compute_category_sequence(self):
        for light in self:
            light.category_sequence = CATEGORY_SEQUENCE.get(light.category, len(CATEGORIES))


class ConsoleSiteFinding(models.Model):
    _name = 'console.site.finding'
    _description = '控台站台明細'
    _order = 'site_id, category_sequence, title, id'
    _rec_name = 'title'

    site_id = fields.Many2one('console.site', string='站台', required=True, ondelete='cascade', index=True)
    category = fields.Selection(CATEGORY_SELECTION, string='類別', required=True)
    category_sequence = fields.Integer(string='類別排序', compute='_compute_category_sequence', store=True)
    title = fields.Char(string='對象', required=True)
    message = fields.Text(string='訊息')
    data_computed_at = fields.Datetime(related='site_id.source_id.data_computed_at', string='量測時間')

    @api.depends('category')
    def _compute_category_sequence(self):
        for finding in self:
            finding.category_sequence = CATEGORY_SEQUENCE.get(finding.category, len(CATEGORIES))
