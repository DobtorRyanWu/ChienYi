# -*- coding: utf-8 -*-
"""模組版本對照（2026-12-10）：一個模組一列，線上程式（主機磁碟上）的版號｜各站庫裡的版號。

資料是正式站主機上的量測程式（tools/console_agent/nas/console_measure.py）量的，由 pull_health.py 跟站台健康
一起用 console.health.source.replace_health() 整批寫進來；所有帳號唯讀。

畫面「控台 › 模組版本對照」是一張伺服器端產生的表（console.health.source.module_matrix_html）：
站台有幾站是量測決定的（一站一欄），清單檢視做不出不固定的欄，所以用一張 HTML 表；不用前端程式。
紅格的規則（庫裡有裝、版號跟線上程式不一樣）與站台健康的「版本」燈相同：
tools/console_agent/pull_health.py 的 db_differs()；要改兩邊一起改。
"""
from markupsafe import Markup

from odoo import _, api, fields, models, release

from .console_health import TIME_FORMAT

SERIES_PREFIX = f'{release.major_version}.'      # 畫面上省略版號開頭的「18.0.」（每一格都一樣，佔寬度）
NOT_INSTALLED = '—'                              # 這一站沒裝這個模組
UNKNOWN = '？'                                    # 量不到磁碟上的版號
CELL_SAME = 'same'
CELL_DIFFERENT = 'different'
CELL_NONE = 'none'
MATRIX_ACTION_CONTEXT_KEY = 'console_matrix_title'   # 開「模組版本對照」時，抬頭顯示頁名而不是來源的名字


def short_version(version):
    """畫面上顯示的版號：去掉開頭的系列號（18.0.）。"""
    if version and version.startswith(SERIES_PREFIX):
        return version[len(SERIES_PREFIX):]
    return version


class ConsoleModuleVersion(models.Model):
    _name = 'console.module.version'
    _description = '控台模組版本對照'
    _order = 'name, id'

    source_id = fields.Many2one('console.health.source', string='來源', required=True, ondelete='cascade', index=True)
    name = fields.Char(string='模組', required=True, help='模組的技術名稱')
    disk_version = fields.Char(string='線上程式版號', help='正式站主機磁碟上那份程式的版號')
    # [[站名, 版號或 False（沒裝）], …]；順序＝量測時的站台順序，同一個來源每一列都相同
    installs = fields.Json(string='各站庫裡版號')

    _sql_constraints = [
        ('source_name_uniq', 'unique(source_id, name)', '同一個來源的模組不可重複'),
    ]

    def _console_matrix_row(self):
        """這個模組在對照表上的一列：每一格的版號，與它跟線上程式一不一樣。"""
        self.ensure_one()
        disk = self.disk_version
        cells = []
        for site, version in self.installs or []:
            if not version:
                state = CELL_NONE
            elif disk and version != disk:
                state = CELL_DIFFERENT
            else:
                state = CELL_SAME
            cells.append({'site': site, 'version': version or False, 'state': state})
        return {
            'name': self.name,
            'disk_version': disk or False,
            'db_differs': any(cell['state'] == CELL_DIFFERENT for cell in cells),
            'cells': cells,
        }


class ConsoleHealthSource(models.Model):
    _inherit = 'console.health.source'

    module_matrix_html = fields.Html(string='模組版本對照', compute='_compute_module_matrix_html', sanitize=False)

    @api.depends('name')
    @api.depends_context(MATRIX_ACTION_CONTEXT_KEY)
    def _compute_display_name(self):
        title = _('模組版本對照') if self.env.context.get(MATRIX_ACTION_CONTEXT_KEY) else False
        for source in self:
            source.display_name = title or source.name

    def _console_module_matrix(self):
        """對照表的內容：{'sites': [站名…], 'rows': [一列一個模組…], 'db_differs': 幾個}。

        有不一樣的模組排前面（先看得到），其餘照名稱。
        """
        self.ensure_one()
        rows = [module._console_matrix_row() for module in self.module_ids]
        rows.sort(key=lambda row: (not row['db_differs'], row['name']))
        return {
            'sites': [cell['site'] for cell in rows[0]['cells']] if rows else [],
            'rows': rows,
            'db_differs': sum(1 for row in rows if row['db_differs']),
        }

    @api.depends('module_ids', 'data_computed_at')
    def _compute_module_matrix_html(self):
        for source in self:
            source.module_matrix_html = source._console_module_matrix_html()

    def _console_module_matrix_html(self):
        """把對照表畫成 HTML。每一個值都經過 Markup 的 % 代入（自動跳脫），不直接拼字串。"""
        self.ensure_one()
        matrix = self._console_module_matrix()
        if not matrix['rows']:
            return Markup('<p class="o_console_matrix_empty text-muted">%s</p>') % _(
                '還沒有模組版本的資料。這一頁由正式站主機上的量測程式每天量一次（跟「站台健康」一起）。')
        when = _('從未成功')
        if self.data_computed_at:
            when = fields.Datetime.context_timestamp(self, self.data_computed_at).strftime(TIME_FORMAT)
        summary = Markup('<p class="o_console_matrix_summary">%s</p>') % _(
            '量測時間 %(when)s｜%(total)s 個模組｜庫裡版號跟線上程式不一樣 %(db)s 個',
            when=when, total=len(matrix['rows']), db=matrix['db_differs'])
        legend = Markup(
            '<p class="o_console_matrix_legend text-muted small">'
            '<span class="o_console_matrix_cell_bad px-1">%s</span> %s　'
            '<span class="px-1">%s</span> %s　%s</p>') % (
            _('紅'), _('這一站庫裡的版號跟線上程式不一樣（程式換了、庫沒升級）'),
            NOT_INSTALLED, _('這一站沒裝'),
            _('版號省略開頭的「%s」', SERIES_PREFIX))
        head = Markup('<th>%s</th><th>%s</th>') % (_('模組'), _('線上程式'))
        head += Markup('').join(Markup('<th>%s</th>') % site for site in matrix['sites'])
        body = Markup('')
        for row in matrix['rows']:
            cells = Markup('<td class="o_console_matrix_name">%s</td>') % row['name']
            cells += Markup('<td>%s</td>') % (short_version(row['disk_version']) or UNKNOWN)
            for cell in row['cells']:
                css = {CELL_DIFFERENT: 'o_console_matrix_cell_bad', CELL_NONE: 'o_console_matrix_cell_none'}.get(
                    cell['state'], '')
                cells += Markup('<td class="%s">%s</td>') % (css, short_version(cell['version']) or NOT_INSTALLED)
            body += Markup('<tr class="%s">%s</tr>') % ('o_console_matrix_row_diff' if row['db_differs'] else '', cells)
        table = Markup('<div class="o_console_matrix_wrap"><table class="table table-sm table-hover o_console_matrix">'
                       '<thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>') % (head, body)
        return summary + legend + table
