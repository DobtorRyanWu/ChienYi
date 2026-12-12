# -*- coding: utf-8 -*-
"""文件範本清單與設定頁（2026-12-12，使用者：範本清單「全部都要但可以切換，主要要看 B 縮圖卡片牆」、設定頁 C）。

* 縮圖（thumbnail）：第一頁大概的樣子，給卡片牆用。範本內容或紙張一改就標成「要重畫」，
  由排程在背景畫（不拖慢存檔與升級）；畫不出來就留空，卡片顯示分類圖示。
  畫圖用 wkhtmltoimage：禁讀本機檔、禁跑 JavaScript、所有網路請求都導到不存在的代理（不會替範本內容去抓任何網址），
  內容先過既有的 doc.sanitizer，再把非 data: 的圖片來源拿掉。
* 設定頁的「看起來的樣子」（content_preview_html）：變數 {{ subject }}、《工程名稱》顯示成藍字〔會議名稱〕，
  唯讀；要改內容展開下面原本的編輯框（照舊是變數原文）。
* scope_label：全站共用／公司名，給清單、卡片、設定頁頂端那句話。

不動範本內容本身，也不動產生文件、PDF、Word 的任何程式。
"""
import base64
import logging
import re
import subprocess
import tempfile

from lxml import etree
from lxml import html as lxml_html

from odoo import api, fields, models, modules

_logger = logging.getLogger(__name__)

# 紙張（直式，mm）→ 縮圖用的頁面像素（96 dpi）
PAGE_SIZES_MM = {
    'A4': (210.0, 297.0),
    'A3': (297.0, 420.0),
    'A5': (148.0, 210.0),
    'letter': (215.9, 279.4),
    'legal': (215.9, 355.6),
}
PX_PER_MM = 96 / 25.4
# 縮圖的頁邊距（px）：和新文件預設邊距一樣（96 px＝2.54 公分）
THUMBNAIL_PAGE_MARGIN_PX = 96
THUMBNAIL_MAX_SIZE = (420, 600)
THUMBNAIL_JPEG_QUALITY = 85
# 每次排程最多畫幾份（每份約 1 秒），其餘留給下一次
THUMBNAIL_BATCH_SIZE = 20
THUMBNAIL_TIMEOUT_SECONDS = 60
# 所有網路請求導到這個不存在的代理（discard 埠），等於不連網
THUMBNAIL_BLACKHOLE_PROXY = 'http://127.0.0.1:9'

# 範本裡的變數：{{ 變數 }}（Jinja）與《中文 token》
TOKEN_RE = re.compile(r'\{\{\s*(?P<var>[^{}]+?)\s*\}\}|《(?P<cn>[^《》]{1,40})》')
CJK_RE = re.compile(r'[㐀-鿿]')
CSS_URL_RE = re.compile(r'url\(\s*([\'"]?)(?!data:)[^)]*\)', re.IGNORECASE)
TOKEN_CLASS = 'o_doc_tpl_token'
# 改了這些欄位，縮圖就要重畫
THUMBNAIL_SOURCE_FIELDS = ('content_html', 'page_format')


def _strip_remote_sources(html_text):
    """縮圖用：只留 data: 圖片，其餘來源（http、相對路徑、file:）一律拿掉，CSS 的 url() 也是。"""
    if not html_text:
        return ''
    root = lxml_html.fragment_fromstring(html_text, create_parent='div')
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        for attr in ('src', 'srcset', 'href', 'background', 'poster', 'data'):
            value = el.get(attr)
            if value is not None and not value.strip().lower().startswith('data:'):
                del el.attrib[attr]
        style = el.get('style')
        if style and 'url(' in style.lower():
            el.set('style', CSS_URL_RE.sub('none', style))
    return lxml_html.tostring(root, encoding='unicode')


class DocTemplateLayout(models.Model):
    _inherit = 'doc.template'

    thumbnail = fields.Image(
        string='縮圖',
        max_width=THUMBNAIL_MAX_SIZE[0],
        max_height=THUMBNAIL_MAX_SIZE[1],
        attachment=True,
        copy=False,
        help='第一頁大概的樣子（範本內容改了會自動重畫）',
    )
    thumbnail_stale = fields.Boolean(
        string='縮圖要重畫',
        default=True,
        copy=False,
        help='範本內容或紙張改過、縮圖還沒重畫',
    )
    scope_label = fields.Char(string='所屬', compute='_compute_scope_label')
    content_preview_html = fields.Html(
        string='看起來的樣子',
        compute='_compute_content_preview_html',
        sanitize=False,  # 已在 compute 裡用 doc.sanitizer 清過
        help='變數顯示成藍字〔中文名稱〕；要改內容請展開下面的「改內容」',
    )

    # ─── 所屬 ─────────────────────────────────────────────────

    @api.depends('company_id')
    def _compute_scope_label(self):
        for rec in self:
            rec.scope_label = rec.company_id.name if rec.company_id else '全站共用'

    # ─── 〔中文〕顯示 ─────────────────────────────────────────

    def _token_label_resolver(self):
        """回傳 var → 顯示名稱 的函式：先找別名對映裡同一個運算式的中文 key，再找適用模型的欄位名稱，都沒有就顯示原文。"""
        self.ensure_one()
        aliases = self.field_aliases if isinstance(self.field_aliases, dict) else {}
        expr_to_cn = {}
        for key, expr in aliases.items():
            if isinstance(key, str) and CJK_RE.search(key) and isinstance(expr, str):
                expr_to_cn.setdefault(expr.strip(), key.strip('《》 '))
        model = None
        if self.model_id and self.model_id.model in self.env:
            model = self.env[self.model_id.model]

        def resolve(var):
            name = var.strip()
            expr = aliases.get(name)
            if isinstance(expr, str) and expr.strip() in expr_to_cn:
                return expr_to_cn[expr.strip()]
            field_name = name[len('object.'):] if name.startswith('object.') else name
            if model is not None and field_name in model._fields:
                return model._fields[field_name].string
            return name

        return resolve

    @staticmethod
    def _tokens_to_display(html_text, resolve):
        """把文字裡的變數換成 <span class="o_doc_tpl_token">〔名稱〕</span>；屬性、script／style 裡的不動。"""
        if not html_text:
            return ''
        root = lxml_html.fragment_fromstring(html_text, create_parent='div')

        def split(text):
            pieces, pos = [], 0
            for match in TOKEN_RE.finditer(text):
                label = resolve(match.group('var')) if match.group('var') else match.group('cn')
                pieces.append((text[pos:match.start()], label))
                pos = match.end()
            return pieces, text[pos:]

        def make_span(label, tail):
            span = etree.Element('span')
            span.set('class', TOKEN_CLASS)
            span.text = f'〔{label}〕'
            span.tail = tail
            return span

        for el in list(root.iter()):
            if not isinstance(el.tag, str) or el.tag in ('script', 'style'):
                continue
            if el.text and TOKEN_RE.search(el.text):
                pieces, rest = split(el.text)
                el.text = pieces[0][0]
                spans = []
                for index, (_before, label) in enumerate(pieces):
                    following = pieces[index + 1][0] if index + 1 < len(pieces) else rest
                    spans.append(make_span(label, following))
                for offset, span in enumerate(spans):
                    el.insert(offset, span)
            parent = el.getparent()
            if el is not root and parent is not None and el.tail and TOKEN_RE.search(el.tail):
                pieces, rest = split(el.tail)
                el.tail = pieces[0][0]
                position = parent.index(el) + 1
                for index, (_before, label) in enumerate(pieces):
                    following = pieces[index + 1][0] if index + 1 < len(pieces) else rest
                    parent.insert(position + index, make_span(label, following))
        return lxml_html.tostring(root, encoding='unicode')

    @api.depends('content_html', 'field_aliases', 'model_id')
    def _compute_content_preview_html(self):
        sanitizer = self.env['doc.sanitizer']
        for rec in self:
            if not rec.content_html:
                rec.content_preview_html = False
                continue
            try:
                shown = self._tokens_to_display(rec.content_html, rec._token_label_resolver())
            except Exception:  # noqa: BLE001 — 解析不了就顯示原文（仍會消毒）
                _logger.warning('範本 %s 的〔中文〕顯示轉換失敗，改顯示原文', rec.id, exc_info=True)
                shown = rec.content_html
            rec.content_preview_html = sanitizer.sanitize_html(shown)

    # ─── 縮圖 ─────────────────────────────────────────────────

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._trigger_thumbnail_cron()
        return records

    def write(self, vals):
        if any(name in vals for name in THUMBNAIL_SOURCE_FIELDS) and 'thumbnail_stale' not in vals:
            vals = dict(vals, thumbnail_stale=True)
            res = super().write(vals)
            self._trigger_thumbnail_cron()
            return res
        return super().write(vals)

    def _trigger_thumbnail_cron(self):
        cron = self.env.ref('dobtor_doc_editor.cron_doc_template_thumbnails', raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()

    def _thumbnail_page_px(self):
        self.ensure_one()
        width_mm, height_mm = PAGE_SIZES_MM.get(self.page_format or 'A4', PAGE_SIZES_MM['A4'])
        return round(width_mm * PX_PER_MM), round(height_mm * PX_PER_MM)

    def _thumbnail_html(self):
        """縮圖用的整頁 HTML：和匯出 PDF 同一套頁面樣式（doc.document._build_full_html），再加頁寬與邊距。"""
        self.ensure_one()
        body = self._tokens_to_display(self.content_html or '', self._token_label_resolver())
        body = self.env['doc.sanitizer'].sanitize_html(body) or ''
        body = _strip_remote_sources(body)
        width_px, _height_px = self._thumbnail_page_px()
        page = self.env['doc.document'].new({'page_format': self.page_format or 'A4'})
        full_html = page._build_full_html(rendered_body=body or '<p></p>')
        extra = (
            '<style>'
            f'html,body{{background:#fff;}}'
            f'body{{width:{width_px}px;padding:{THUMBNAIL_PAGE_MARGIN_PX}px;box-sizing:border-box;}}'
            f'.{TOKEN_CLASS}{{color:#1565c0;}}'
            '</style>'
        )
        return full_html.replace('</head>', extra + '</head>', 1)

    def _run_thumbnail_wkhtmltoimage(self, html_text, width, height):
        """畫一張 JPEG；測試中與失敗時回 None。禁讀本機檔、禁 JavaScript、不連網。"""
        if modules.module.current_test:
            return None
        from odoo.addons.base.models.ir_actions_report import _get_wkhtmltoimage_bin
        with tempfile.NamedTemporaryFile(suffix='.html', prefix='doc_tpl_thumb.') as src, \
                tempfile.NamedTemporaryFile(suffix='.jpg', prefix='doc_tpl_thumb.') as out:
            src.write(html_text.encode())
            src.flush()
            command = [
                _get_wkhtmltoimage_bin(),
                '--disable-local-file-access', '--disable-javascript', '--quiet',
                '--proxy', THUMBNAIL_BLACKHOLE_PROXY,
                '--width', str(width), '--height', str(height),
                '--format', 'jpg', '--quality', str(THUMBNAIL_JPEG_QUALITY),
                src.name, out.name,
            ]
            try:
                done = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                      check=False, timeout=THUMBNAIL_TIMEOUT_SECONDS)
            except (OSError, subprocess.TimeoutExpired):
                _logger.warning('範本縮圖：wkhtmltoimage 執行失敗', exc_info=True)
                return None
            if done.returncode:
                _logger.warning('範本縮圖：wkhtmltoimage 回 %s：%s',
                                done.returncode, done.stderr[-500:].decode(errors='replace'))
                return None
            return out.read() or None

    def _refresh_thumbnail(self):
        """重畫這幾份的縮圖；畫不出來就清空（卡片顯示分類圖示），不再重試到下一次內容修改。"""
        for rec in self:
            image = None
            try:
                width, height = rec._thumbnail_page_px()
                image = rec._run_thumbnail_wkhtmltoimage(rec._thumbnail_html(), width, height)
            except Exception:  # noqa: BLE001 — 單份失敗不影響其他份
                _logger.warning('範本 %s 縮圖產生失敗', rec.id, exc_info=True)
            # 畫縮圖不算「修改範本」：清單上的「修改」日期維持原本的值
            stamp = (rec.write_date, rec.write_uid.id)
            rec.write({
                'thumbnail': base64.b64encode(image) if image else False,
                'thumbnail_stale': False,
            })
            rec.flush_recordset()
            self.env.cr.execute(
                'UPDATE doc_template SET write_date = %s, write_uid = %s WHERE id = %s',
                (stamp[0], stamp[1], rec.id))
            rec.invalidate_recordset(['write_date', 'write_uid'])

    @api.model
    def _cron_refresh_thumbnails(self, batch_size=THUMBNAIL_BATCH_SIZE):
        """排程：把「要重畫」的範本分批畫好（連封存的也畫，免得取消封存後沒有圖）。"""
        stale = self.sudo().with_context(active_test=False).search(
            [('thumbnail_stale', '=', True)], limit=batch_size, order='id')
        stale._refresh_thumbnail()
        remaining = self.sudo().with_context(active_test=False).search_count(
            [('thumbnail_stale', '=', True)])
        if remaining:
            self._trigger_thumbnail_cron()
        return len(stale)
