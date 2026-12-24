# -*- coding: utf-8 -*-
"""M4-a：InspectionRoutesMixin —— 從 portal.py 抽出的路由（plain mixin，由 ConstructionPortal 合併）。"""

import base64
import json
import logging
from datetime import date, datetime, timedelta

from odoo import http, _, fields
from odoo.http import request
from odoo.addons.portal.controllers.portal import pager as portal_pager
from odoo.addons.construction_quality.models.defect_constants import CATEGORY_TO_CHECK_TYPE
from odoo.addons.construction_quality.models.self_inspection_mark import (
    LAYOUT_MARKS, STANDARD, result_for_mark)
from odoo.exceptions import AccessError, MissingError, UserError, ValidationError
from odoo.osv.expression import AND
from odoo.addons.construction_supervision_base.utils.local_date import local_today
from werkzeug.exceptions import NotFound

# 這三支 mixin 都是從 portal.py 抽出來的，_logger 沒跟著搬過來——
# 而用到它的地方全在 except 區塊裡，於是「記錄錯誤」自己炸成 NameError，
# 把原始錯誤蓋掉並回 500。2026-09-10 補上。
_logger = logging.getLogger(__name__)

from .portal_utils import (
    GROUP_BOSS, GROUP_MANAGER, GROUP_FIELD, GROUP_OBSERVER, GROUP_OPERATOR,
    _photo_category_options, _photo_category_to_id, _post_photo_meta,
    _portal_save_photos,
    _defect_save_photos, _portal_delete_photo, _portal_photo_to_supervision,
    _portal_photo_captions,
    _portal_flash_url, _portal_flash_code, _portal_error_message,
    _haversine_km,
    SLIP_CHOICE_WHOLE_SITE, _reservation_slip_options, _parse_slip_choice,
)


# ─── 檢查時機（self.inspection.type.timing）───────────────────────────────────
# 18.0.5.0.0 起「檢查時機」由單選 Selection 改為複選，且選項掛在檢查類型底下
# （各家紙本表格的選項組與用字都不同）。前台三處共用以下 helper。

def _timing_map_json(inspection_types):
    """{檢查類型 id: [{id, name, code}, ...]} 的 JSON 字串，給新增表單的 JS 切換用。

    在 controller 就序列化：QWeb 的 render context 不保證有 json 模組。
    """
    return json.dumps({
        t.id: [{'id': tm.id, 'name': tm.name} for tm in t.timing_ids]
        for t in inspection_types
    })


def _measure_blocks_json(inspection_types):
    """{檢查類型 id: [{id, name, template, row_count, blanks}]} 的 JSON 字串。

    blanks 是句型切出來的文字段（N 個空格 → N+1 段），前端照它插輸入框。
    在 controller 就序列化：QWeb 的 render context 不保證有 json 模組。
    """
    from odoo.addons.construction_quality.models.self_inspection_measure import (
        split_template)
    return json.dumps({
        t.id: [{'id': b.id, 'name': b.name, 'template': b.template,
                'row_count': b.row_count, 'segments': split_template(b.template)}
               for b in t.measure_ids]
        for t in inspection_types
    })


def _posted_measure_lines(post, allowed_block_ids):
    """表單送回的量測列 → One2many 建立指令。

    欄位命名：measure_block_<i> / measure_result_<i> / measure_value_<i>_<j>

    🔴 整列全空就跳過（空列＝沒有記錄，紙本預印 4 列實填 2 列就只建 2 列）。
    🔴 值的個數一律照句型的空格數送滿，未填的送空字串 ——
       少送一個會讓模型的 _check_values_length 擋下來（那是刻意的：
       個數不符代表位置對錯了，而位置錯了畫面上看不出來）。
    """
    from odoo.addons.construction_quality.models.self_inspection_measure import (
        count_blanks)
    Block = request.env['self.inspection.type.measure'].sudo()
    commands = []
    idx = 0
    while True:
        raw_block = post.get('measure_block_%s' % idx)
        if raw_block is None:
            break
        try:
            block_id = int(raw_block)
        except (TypeError, ValueError):
            block_id = 0
        if not block_id or block_id not in allowed_block_ids:
            idx += 1
            continue
        block = Block.browse(block_id)
        blanks = count_blanks(block.template)
        values = [(post.get('measure_value_%s_%s' % (idx, j)) or '').strip()
                  for j in range(blanks)]
        result = post.get('measure_result_%s' % idx) or ''
        # 整列什麼都沒填 → 這一列在紙本上是空的，不建
        if not any(values) and not result:
            idx += 1
            continue
        # 🔴 有填值卻沒選合格／不合格 → 大聲擋，不要靜靜當成合格。
        #    這正是 check_result 預設 pass 製造過的「假性合格」形狀。
        if result not in ('pass', 'fail'):
            raise UserError(
                '量測記錄第 %s 列已經填了值，但沒有選「合格」或「不合格」。'
                '請選擇之後再送出。' % (idx + 1))
        commands.append((0, 0, {
            'block_id': block_id,
            'sequence': (idx + 1) * 10,
            'template': block.template,   # 建立當下的句型快照
            'values': values,
            'result': result,
        }))
        idx += 1
    return commands


def _posted_item_result(inspection, posted, default=False):
    """前台送出的單題結果 → 寫進檢查項目的值。

    標準樣式（合格／缺失／無此項目）送的是 check_result，沒送就是空白（2026-11-22 回復原版，清單 QI-15：
    原本沒送當成合格，沒檢查到的項目會被記成合格；舊系統預設空白）；
    其他樣式送的是勾選值 mark——不在這個樣式的選項裡、或沒勾，一律當沒勾，
    檢查結果由 construction_quality 的 self.inspection.item.mark.mixin 換算（紀錄型沒勾也算通過）。
    """
    layout = inspection.inspection_type_id.result_layout or STANDARD
    if layout == STANDARD:
        return {'check_result': posted or default}
    allowed = {value for value, _label in LAYOUT_MARKS.get(layout, [])}
    return {'mark': posted if posted in allowed else False}


def _posted_item_id(value):
    """表單送回的樣板項目 id → int；空白或非數字（竄改表單）回 None＝當成沒有那一題，不讓整個請求 ValueError（500）。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _apply_posted_checklist(inspection, post):
    """預約式建立：把 POST 的 checklist_result_N／checklist_actual_N 寫到對應的檢查項目。

    對應鍵是 checklist_item_id_N（樣板項目 id）→ 檢查項目的 type_item_id，與一般式同一個鍵。
    （原本依 checklist_ids 的位置對，前端依段落分群編號，兩邊順序不同時結果會寫到錯的題目。）
    """
    layout_free = inspection.inspection_type_id.result_layout not in (False, 'standard')
    idx = 0
    while True:
        item_id_str = post.get(f'checklist_item_id_{idx}')
        if item_id_str is None:
            break
        posted = post.get(f'checklist_result_{idx}')
        actual_result = post.get(f'checklist_actual_{idx}', '')
        item_id = _posted_item_id(item_id_str)
        if item_id and (posted or layout_free):
            item = inspection.sudo().checklist_ids.filtered(
                lambda l: l.type_item_id.id == item_id)
            if item:
                item.write(dict(_posted_item_result(inspection, posted), actual_result=actual_result))
        idx += 1


def _posted_timing_ids(post):
    """表單送回的勾選框 → Many2many 寫入指令。

    表單欄位名一律 inspection_timing_ids，值是 self.inspection.type.timing 的 id。
    完全沒勾＝這張表沒填檢查時機，就寫空的（不要偷偷塞預設值 —— 舊版
    default='during' 正是「沒填」被靜靜翻譯成「施工中檢查」的來源）。

    🔴 多選要從原始請求讀（網址參數＋表單，與 post 同範圍）：Odoo 18 的 get_http_params() 用
    `{**httprequest.form}` 合併參數，werkzeug MultiDict 用 ** 展開時同名欄位只留第一個值 →
    `**post` 裡永遠只有一個時機（2026-11-06 實測：勾「施工中＋施工完成」只存進施工中）。
    讀不到（直接呼叫、測試的 MockRequest）才退回 post。
    """
    raw = request.httprequest.values.getlist('inspection_timing_ids')
    if not isinstance(raw, list) or not raw:      # MockRequest 的 httprequest 是 Mock
        raw = post.get('inspection_timing_ids')
    if raw is None:
        values = []
    elif isinstance(raw, (list, tuple)):
        values = list(raw)
    else:
        values = [raw]
    ids = []
    for v in values:
        try:
            v = int(v)
        except (TypeError, ValueError):
            continue
        if v:
            ids.append(v)
    return [(6, 0, ids)]


def _default_timing_cmd(inspection_type):
    """批次匯入用：取該類型底下 code='during' 的那一筆當預設。

    匯入檔本身沒有檢查時機欄，沿用舊版 default='during' 的行為；
    該類型沒有這個 code（例如監造抽查類只有停留點／隨機）就留空不猜。
    """
    timing = inspection_type.timing_ids.filtered(
        lambda t: t.legacy_code == 'during')
    return [(6, 0, timing[:1].ids)]


class InspectionRoutesMixin:
    @http.route(['/construction/<int:project_id>/inspections/import'],
                type='http', auth='user', website=True, methods=['GET'])
    def portal_construction_inspections_import(self, project_id, **kw):
        """自主檢查批次匯入頁（GET）"""
        try:
            project = self._document_check_access('project.project', project_id)
        except (AccessError, MissingError):
            return request.redirect('/my')
        # P7：匯入檢查限現場人員以上，閱覽角色不可操作
        self._require_write(_('權限不足：閱覽角色不可匯入檢查'))

        values = {
            'project': project,
            'page_name': 'construction_inspections',
            'day_count': self._get_project_day_count(project),
            'nav_badges': self._get_nav_badges(project),
            'imported': int(kw.get('imported', 0) or 0),
            'skipped': int(kw.get('skipped', 0) or 0),
            'failed': int(kw.get('failed', 0) or 0),
            'failed_details': request.session.pop(
                'inspection_import_failed_details', []),
        }
        return request.render(
            'construction_portal.portal_construction_inspection_import', values)

    @http.route(['/construction/<int:project_id>/inspections/import'],
                type='http', auth='user', website=True,
                methods=['POST'], csrf=True)
    def portal_construction_inspections_import_submit(self, project_id, **post):
        """自主檢查批次匯入提交（POST multipart）"""
        try:
            project = self._document_check_access('project.project', project_id)
        except (AccessError, MissingError):
            return request.redirect('/my')
        # P7：匯入檢查限現場人員以上，閱覽角色不可操作
        self._require_write(_('權限不足：閱覽角色不可匯入檢查'))

        from ..utils.inspection_xlsm_parser import parse_inspection_summary_xlsm
        from ..utils.inspection_b_xlsm_parser import parse_inspection_b_xlsx

        files = request.httprequest.files.getlist('files')
        _logger.warning(
            '[INSP_IMPORT] POST entered, files count=%s, post keys=%s',
            len(files), list(post.keys()))

        env = request.env
        Insp = env['general.self.inspection'].sudo()
        InspType = env['self.inspection.type'].sudo()
        contractor = self._dash_is_contractor_or_console()   # 樣板主檔由監造方維護（不是讀取範圍的判斷）
        base_url = f'/construction/{project_id}/inspections/import'
        supervision_project_id = project.id

        imported = 0
        skipped = 0
        failed = 0
        failed_details = []
        type_cache = {}   # name -> record
        POC_LIMIT = 10000  # 全量匯入

        total_rows_processed = 0

        for upload in files:
            fname = upload.filename or 'unnamed.xlsx'
            rows = []
            try:
                raw = upload.read()
                # 先試 A 標格式（多 category sheet）
                rows = parse_inspection_summary_xlsm(raw, filename=fname)
                # 若 A 格式抽不到，試 B 標交叉表格格式
                if not rows:
                    rows = parse_inspection_b_xlsx(raw, filename=fname)
            except ValueError as e:
                failed += 1
                failed_details.append({'filename': fname, 'error': str(e)[:200]})
                continue
            except Exception as e:
                _logger.exception('[INSP_IMPORT] parse failed for %s', fname)
                failed += 1
                failed_details.append(
                    {'filename': fname, 'error': f'解析失敗：{e}'[:200]})
                continue

            for row in rows:
                if total_rows_processed >= POC_LIMIT:
                    break
                total_rows_processed += 1

                type_name = row['type_name']
                insp_date = row['inspection_date']
                location = row['location']
                note = row.get('note') or ''

                try:
                    # 1. find or create self.inspection.type
                    t = type_cache.get(type_name)
                    if not t:
                        t = InspType.search([
                            ('name', '=', type_name),
                            '|',
                            ('project_id', '=', supervision_project_id),
                            ('project_id', '=', False),
                        ], limit=1)
                        if not t:
                            # 找不到對應樣板一律不匯入、不自動補建（樣板是全庫／工程共用的主檔，
                            # 偷偷建出來的空樣板會污染樣板庫；營造方另見合約 §0b-12）：
                            # 這一列列出原因，由有權維護樣板的人補建後再匯入
                            failed += 1
                            if contractor:
                                hint = _('營造廠帳號匯入不會自動補建檢查類型（樣板），請監造方補建後再匯入')
                            else:
                                hint = _('匯入不會自動補建檢查類型（樣板），請先到樣板庫建立後再匯入')
                            failed_details.append({
                                'filename': fname,
                                'error': _('%(date)s 檢查類型「%(name)s」不存在。%(hint)s',
                                           date=insp_date, name=type_name, hint=hint),
                            })
                            continue
                        type_cache[type_name] = t

                    # 2. duplicate check（營造方只比對自家讀得到的檢查，合約 §3.6 表外通則）
                    existing = self._dash_search(Insp._name, [
                        ('project_id', '=', supervision_project_id),
                        ('inspection_date', '=', insp_date),
                        ('inspection_type_id', '=', t.id),
                        ('inspection_location', '=', location),
                    ], limit=1)
                    if existing:
                        skipped += 1
                        failed_details.append({
                            'filename': fname,
                            'error': (f'{insp_date} {type_name} @ {location} '
                                      f'已有紀錄 (id={existing.id})，跳過'),
                        })
                        continue

                    # 3. build checklist (fallback: default_item_ids or placeholder)
                    checklist_cmds = []
                    if t.default_item_ids:
                        for di in t.default_item_ids:
                            checklist_cmds.append((0, 0, {
                                'type_item_id': di.id,
                                'stage_id': di.stage_id.id or False,
                                'sequence': di.sequence or 10,
                                'check_item': di.name,
                                'design_standard': di.check_standard or '',
                                'check_result': 'pass',
                            }))
                    else:
                        checklist_cmds.append((0, 0, {
                            # 類型必有段落（新建時 default 帶三段、既有的由 migration 補），
                            # 取第一段當 placeholder 的落點
                            'stage_id': t.stage_ids[:1].id or False,
                            'sequence': 10,
                            'check_item': f'{type_name} - 施工中檢查',
                            'check_result': 'pass',
                            'note': '(自檢總表單批次匯入，無逐項明細資料)',
                        }))

                    # 4. create inspection
                    Insp.with_context(
                        tracking_disable=True,
                        mail_create_nolog=True,
                    ).create({
                        'project_id': supervision_project_id,
                        'inspection_type_id': t.id,
                        'sub_project_name': type_name,
                        'inspection_date': insp_date,
                        'inspection_location': location,
                        'inspection_timing_ids': _default_timing_cmd(t),
                        'note': note,
                        'checklist_ids': checklist_cmds,
                    })
                    imported += 1

                except Exception as e:
                    _logger.exception('[INSP_IMPORT] row create failed')
                    failed += 1
                    failed_details.append({
                        'filename': fname,
                        'error': (f'{insp_date} {type_name}: {e}')[:200],
                    })

            if total_rows_processed >= POC_LIMIT:
                break

        request.session['inspection_import_failed_details'] = failed_details
        return request.redirect(
            f'{base_url}?imported={imported}&skipped={skipped}&failed={failed}')

    @http.route(['/construction/<int:project_id>/inspections', '/construction/<int:project_id>/inspections/page/<int:page>'],
                type='http', auth='user', website=True)
    def portal_construction_inspections(self, project_id, page=1, **kw):
        """自主檢查列表"""
        try:
            project = self._document_check_access('project.project', project_id)
        except (AccessError, MissingError):
            return request.redirect('/my')

        # 預約式工程的自主檢查在 reservation.self.inspection（2026-11-22）：
        # 底部導覽、首頁都連到這裡，以前會列一般式的（預約式工程永遠是空的）、「新增」也開一般式表單
        if project.project_type == 'reservation':
            target = f'/construction/{project.id}/reservation-inspections'
            if str(kw.get('slip_id') or '').isdigit():
                target += f"?slip_id={int(kw['slip_id'])}"
            return request.redirect(target)

        Inspection = request.env['general.self.inspection']
        domain = [('project_id', '=', project.id)]

        inspection_count = Inspection.search_count(domain)
        pager = portal_pager(
            url=f'/construction/{project_id}/inspections',
            total=inspection_count,
            page=page,
            step=self._items_per_page,
        )

        inspections = Inspection.search(
            domain,
            order='inspection_date desc, create_date desc',
            limit=self._items_per_page,
            offset=pager['offset']
        )

        # 預約式通報單篩選 chips
        slip_filter = kw.get('slip_id')
        slip_list = []
        if project.project_type == 'reservation':
            try:
                slip_list = request.env['reservation.notification.slip'].search([
                    ('project_id', '=', project.id),
                    # 退單的通報單只在「底下還有檢查紀錄」時才列（才篩得到那些紀錄）
                    '|', ('state', '!=', 'cancelled'), ('self_inspection_ids', '!=', False),
                ], order='slip_no')
            except Exception:
                pass

        values = {
            'project': project,
            'inspections': inspections,
            'inspection_count': inspection_count,
            'page_name': 'construction_inspections',
            'pager': pager,
            'default_url': f'/construction/{project_id}/inspections',
            'slip_list': slip_list,
            'slip_filter': int(slip_filter) if slip_filter else 0,
            'day_count': self._get_project_day_count(project),
            'nav_badges': self._get_nav_badges(project),
        }

        return request.render('construction_portal.portal_construction_inspections', values)

    @http.route(['/construction/inspection-types'],
                type='http', auth='user', website=True)
    def portal_inspection_types(self, category=None, scope=None, search=None, **kw):
        """自主檢查樣板庫列表（分類 / 範圍篩選 + 關鍵字搜尋）"""
        InspType = request.env['self.inspection.type'].sudo()
        domain = self._accessible_type_domain()
        if category:
            domain = AND([domain, [('category', '=', category)]])
        if scope == 'global':
            domain = AND([domain, [('project_id', '=', False)]])
        elif scope == 'project':
            domain = AND([domain, [('project_id', '!=', False)]])
        if search:
            domain = AND([domain, ['|', ('name', 'ilike', search),
                                   ('code', 'ilike', search)]])
        types = InspType.search(domain)

        # 統計（不受目前篩選影響，給 chips 顯示總量）
        base = self._accessible_type_domain()
        values = {
            'types': types,
            'categories_map': dict(self._inspection_type_categories()),
            'count_global': InspType.search_count(
                AND([base, [('project_id', '=', False)]])),
            'count_project': InspType.search_count(
                AND([base, [('project_id', '!=', False)]])),
            'cur_category': category or '',
            'cur_scope': scope or '',
            'search': search or '',
            'page_name': 'inspection_types',
        }
        values.update(self._inspection_type_flags())
        return request.render('construction_portal.portal_inspection_type_list', values)

    @http.route(['/construction/inspection-types/new'],
                type='http', auth='user', website=True)
    def portal_inspection_type_new(self, **kw):
        """新增樣板表單（限管理者）"""
        self._require_manage_inspection_types()
        values = {
            'rec': False,
            'categories': self._inspection_type_categories(),
            # 尚未建檔，還沒有段落可選。儲存時類型會自動帶「施工前/中/後」三段，
            # 項目一律落到第一段，之後可到編輯頁調整。
            'stages': request.env['self.inspection.type.stage'].browse(),
            'page_name': 'inspection_types',
        }
        return request.render('construction_portal.portal_inspection_type_form', values)

    @http.route(['/construction/inspection-types/<int:type_id>/edit'],
                type='http', auth='user', website=True)
    def portal_inspection_type_edit(self, type_id, **kw):
        """編輯樣板表單（限管理者）"""
        self._require_manage_inspection_types()
        rec = self._get_visible_inspection_type(type_id)
        if not rec:
            return request.redirect('/construction/inspection-types')
        values = {
            'rec': rec,
            'categories': self._inspection_type_categories(),
            'stages': rec.stage_ids,
            'page_name': 'inspection_types',
        }
        return request.render('construction_portal.portal_inspection_type_form', values)

    @http.route(['/construction/inspection-types/save'],
                type='http', auth='user', website=True, methods=['POST'])
    def portal_inspection_type_save(self, **post):
        """新增 / 編輯儲存（含 items 增刪改、docx 上傳）。限管理者。"""
        self._require_manage_inspection_types()
        InspType = request.env['self.inspection.type'].sudo()
        type_id = int(post.get('type_id') or 0)
        # 新增與編輯共用這條路由（路由總表登記成「增或改」）：這裡再分一次（不受表管的帳號兩格的舊規則相同）
        if not request.env.user._phone_can('p.inspection_type', 'write' if type_id else 'create'):
            raise AccessError(_('權限不足：自主檢查樣板由監造／代操管理，前台帳號只能檢視與下載'))

        vals = {
            'name': (post.get('name') or '').strip(),
            'code': (post.get('code') or '').strip(),
            'category': post.get('category') or 'structure',
            'sequence': int(post.get('sequence') or 10),
            'description': post.get('description') or '',
        }
        if not vals['name']:
            return request.redirect('/construction/inspection-types/new?error=name')

        # docx 上傳（可選，未選則不動原檔）。只開放監造方後台人員：套印引擎 docxtpl 的 Jinja2 沒有沙箱，
        # 能上傳樣板＝能讓伺服器執行樣板裡的運算式，不能交給營造廠帳號。2026-11-10 起看 _is_backend_staff()
        # （原本看 share：營造廠主管、後台角色帳號是內部帳號，看 share 會放行）。
        # 回歸測試：tests/test_inspection_type_docx_upload.py、tests/test_role_account_gates.py
        upload = request.httprequest.files.get('template_file')
        if upload and upload.filename and not request.env.user._is_backend_staff():
            raise AccessError(_('前台帳號不可上傳樣板 docx，請由監造／代操上傳'))
        if upload and upload.filename:
            data = base64.b64encode(upload.read())
            vals['template_file'] = data
            vals['template_filename'] = upload.filename

        if type_id:
            rec = self._get_visible_inspection_type(type_id)
            if not rec:
                return request.redirect('/construction/inspection-types')
            rec.write(vals)
        else:
            rec = InspType.create(vals)
            # 新增頁沒有段落可選，所以不顯示項目編輯區；
            # 建檔後（此時已自動帶三個預設段落）轉到編輯頁設定項目
            return request.redirect(
                '/construction/inspection-types/%s/edit?message=created' % rec.id)

        self._save_inspection_type_items(rec, post)
        return request.redirect(
            '/construction/inspection-types/%s?message=saved' % rec.id)

    @http.route(['/construction/inspection-types/<int:type_id>/delete'],
                type='http', auth='user', website=True, methods=['POST'])
    def portal_inspection_type_delete(self, type_id, **post):
        """刪除樣板；被檢查記錄引用則改停用（archive）。限管理者。"""
        self._require_manage_inspection_types()
        rec = self._get_visible_inspection_type(type_id)
        if not rec:
            return request.redirect('/construction/inspection-types')
        if rec.inspection_count:
            # 有檢查記錄引用，FK 擋下硬刪 → 改停用，保留資料完整
            rec.write({'active': False})
            return request.redirect(
                '/construction/inspection-types?message=archived')
        rec.unlink()
        return request.redirect('/construction/inspection-types?message=deleted')

    @http.route(['/construction/inspection-types/<int:type_id>/toggle'],
                type='http', auth='user', website=True, methods=['POST'])
    def portal_inspection_type_toggle(self, type_id, **post):
        """切換啟用 / 停用。限管理者。"""
        self._require_manage_inspection_types()
        rec = self._get_visible_inspection_type(type_id)
        if not rec:
            return request.redirect('/construction/inspection-types')
        rec.write({'active': not rec.active})
        return request.redirect(
            '/construction/inspection-types/%s?message=toggled' % rec.id)

    @http.route(['/construction/inspection-types/<int:type_id>/template/download'],
                type='http', auth='user', website=True)
    def portal_inspection_type_download(self, type_id, **kw):
        """下載樣板 docx 原檔（全角色可下載）。"""
        from urllib.parse import quote
        rec = self._get_visible_inspection_type(type_id)
        if not rec or not rec.template_file:
            return request.redirect('/construction/inspection-types')
        content = base64.b64decode(rec.template_file)
        filename = rec.template_filename or ('%s.docx' % rec.name)
        return request.make_response(content, headers=[
            ('Content-Type',
             'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
            ('Content-Disposition',
             "attachment; filename*=UTF-8''%s" % quote(filename)),
        ])

    @http.route(['/construction/inspection-types/<int:type_id>'],
                type='http', auth='user', website=True)
    def portal_inspection_type_detail(self, type_id, **kw):
        """樣板詳情：類型資訊 + 分階段項目 + 檢查標準 + docx 下載。"""
        rec = self._get_visible_inspection_type(type_id)
        if not rec:
            return request.redirect('/construction/inspection-types')
        values = {
            'rec': rec,
            'categories_map': dict(self._inspection_type_categories()),
            'stage_groups': self._inspection_type_stage_groups(rec),
            'page_name': 'inspection_types',
        }
        values.update(self._inspection_type_flags())
        return request.render('construction_portal.portal_inspection_type_detail', values)

    @http.route(['/construction/<int:project_id>/inspection/new'],
                type='http', auth='user', website=True)
    def portal_construction_inspection_new(self, project_id, **kw):
        """新增自主檢查表單"""
        try:
            project = self._document_check_access('project.project', project_id)
        except (AccessError, MissingError):
            return request.redirect('/my')
        if project.project_type == 'reservation':   # 預約式走自己的表單（選通報單或全工區）
            return request.redirect(f'/construction/{project.id}/reservation-inspection/new')

        InspType = request.env['self.inspection.type'].sudo()
        # 只顯示全域樣板 + 當前專案專屬樣板（避免撈到別專案的設定）
        inspection_types = InspType.search(
            ['|', ('project_id', '=', False), ('project_id', '=', project.id)])

        # 檢查時機是逐檢查類型各一組（self.inspection.type.timing），
        # 使用者在同一頁選類型，故先把每個類型的那一組都送到前端，
        # 由 JS 在切換類型時換掉勾選框（與 checklist 同一條路徑）。
        timing_map_json = _timing_map_json(inspection_types)
        measure_map_json = _measure_blocks_json(inspection_types)

        photo_categories = _photo_category_options(request.env)

        values = {
            'project': project,
            'inspection_types': inspection_types,
            'timing_map_json': timing_map_json,
            'measure_map_json': measure_map_json,
            'photo_categories': photo_categories,
            'page_name': 'construction_inspection_new',
            'today': local_today().isoformat(),
            # 頂列的「開工第幾天」：這一頁以前漏了，頂列只剩「DAY」沒有數字（2026-12-24）
            'day_count': self._get_project_day_count(project),
        }

        return request.render('construction_portal.portal_construction_inspection_form', values)

    @http.route(['/construction/inspection/create'],
                type='http', auth='user', website=True, methods=['POST'])
    def portal_construction_inspection_create(self, **post):
        """建立自主檢查（含 checklist 項目提交）"""
        partner = request.env.user.partner_id
        project_id = int(post.get('project_id', 0))

        try:
            project = self._document_check_access('project.project', project_id)
        except (AccessError, MissingError):
            return request.redirect('/my')

        # H1：建立自主檢查限現場人員以上，閱覽角色不可寫入
        self._require_write(_('權限不足：閱覽角色不可建立自主檢查'))

        type_id = self._posted_visible_type_id(post)
        if type_id is None:               # 送了看不到的樣板（竄改的表單）：不建立
            return request.redirect(f'/construction/{project_id}/inspection/new?error=inspection_type')

        vals = {
            'project_id': project_id,
            'inspection_type_id': type_id,
            'inspection_date': post.get('inspection_date') or local_today().isoformat(),
            'inspection_location': post.get('inspection_location', ''),
            'inspection_timing_ids': _posted_timing_ids(post),
            'sub_project_name': post.get('sub_project_name', ''),
            'note': post.get('note', ''),
        }

        Inspection = request.env['general.self.inspection']
        inspection = Inspection.create_from_portal(vals, partner)

        # 處理上傳照片
        # 三個描述欄位走 _post_photo_meta()：本表單已改用共用片段
        # cy_photo_meta_fields（不帶前綴），helper 同時相容舊的 photo_ 前綴。
        meta = _post_photo_meta(post)
        meta.update({
            'source_model': 'inspection',
            'latitude': post.get('photo_latitude') or 0,
            'longitude': post.get('photo_longitude') or 0,
        })
        _portal_save_photos(
            request.env, inspection, project,
            request.httprequest.files.getlist('photos'),
            meta,
        )

        # 處理 checklist 項目結果（前台送出的 checklist_item_id 為「檢查類型預設項目 id」，
        # 對應建立時由 action_load_default_items 複製、並記錄 type_item_id 的檢查項目）
        idx = 0
        while True:
            item_id_str = post.get(f'checklist_item_id_{idx}')
            if item_id_str is None:
                break
            item_id = _posted_item_id(item_id_str)
            if item_id:
                actual_result = post.get(f'checklist_actual_{idx}', '')
                item = inspection.sudo().checklist_ids.filtered(
                    lambda l: l.type_item_id.id == item_id)
                if item:
                    item.write(dict(_posted_item_result(inspection, post.get(f'checklist_result_{idx}')),
                                    actual_result=actual_result))
            idx += 1

        # 量測列（表尾量測區）。allowed 限本檢查類型底下的區塊，
        # 擋掉被竄改的 block_id —— 模型層也有 _check_block_belongs_to_type，
        # 這裡先擋是為了給前台使用者一個乾淨的結果而不是驗證錯誤。
        allowed = set(inspection.inspection_type_id.measure_ids.ids)
        measure_cmds = _posted_measure_lines(post, allowed)
        if measure_cmds:
            inspection.sudo().write({'measure_line_ids': measure_cmds})

        return request.redirect(
            f'/construction/inspection/{inspection.id}?message=created'
        )

    @http.route(['/construction/inspection/get-items'],
                type='json', auth='user', methods=['POST'])
    def portal_construction_inspection_get_items(self, **post):
        """AJAX: 取得檢查類型的預設 checklist items"""
        type_id = int(post.get('type_id', 0))
        if not type_id:
            return {'items': [], 'stages': [], 'timings': [], 'measures': []}

        # 先確認使用者看得到這個樣板（全域樣板＋可存取工程的樣板，與樣板列表／詳情頁同一個判定），
        # 再以 sudo 讀項目。原本直接 sudo browse 任意 type_id，讀得到別的工程專屬樣板的項目與標準（11-06 抗辯 F9）。
        # 看不到與不存在回同一個空結果，不透露樣板存不存在。
        InspType = self._get_visible_inspection_type(type_id)
        if not InspType:
            return {'items': [], 'stages': [], 'timings': [], 'measures': []}

        items = []
        for item in InspType.default_item_ids:
            items.append({
                'id': item.id,
                'name': item.name,
                'standard': item.check_standard or '',
                'stage_id': item.stage_id.id or 0,
                'note': item.note or '',
            })

        # 依段落分群。迭代 stage_ids 而非 items 的出現順序，
        # 才會照段落自己的 sequence 排（原本是照項目出現順序，順序可能是錯的）。
        used = {i['stage_id'] for i in items}
        stages = [{'key': s.id, 'label': s.name}
                  for s in InspType.stage_ids if s.id in used]
        if 0 in used:
            stages.append({'key': 0, 'label': '未分段'})

        # 檢查時機（表頭那一列的勾選框，可複選）
        timings = [{'id': t.id, 'name': t.name} for t in InspType.timing_ids]

        # 量測區塊（表尾「丈量___位置…□合格□不合格」那一段）
        from odoo.addons.construction_quality.models.self_inspection_measure import (
            split_template)
        measures = [{'id': b.id, 'name': b.name, 'template': b.template,
                     'row_count': b.row_count,
                     'segments': split_template(b.template)}
                    for b in InspType.measure_ids]

        # 結果欄位（construction_quality/models/self_inspection_mark.py）：非標準樣式照表上的欄名畫按鈕，
        # 送出的是勾選值（mark），檢查結果由模型換算；result 給前台計數用
        layout = InspType.result_layout or STANDARD
        marks = [{'value': v, 'label': label, 'result': result_for_mark(layout, v) or ''}
                 for v, label in LAYOUT_MARKS.get(layout, [])]
        # 反向題（例：是否有民眾陳情）的換算相反：每題帶自己的按鈕，計數才對
        for item, row in zip(InspType.default_item_ids, items):
            if marks and item.reverse_question:
                row['marks'] = [dict(m, result=result_for_mark(layout, m['value'], True) or '') for m in marks]

        return {'items': items, 'stages': stages, 'timings': timings,
                'measures': measures, 'layout': layout, 'marks': marks}

    @http.route(['/construction/inspection/<int:inspection_id>'],
                type='http', auth='user', website=True)
    def portal_construction_inspection_detail(self, inspection_id, **kw):
        """自主檢查詳情"""
        try:
            inspection = self._document_check_access(
                'general.self.inspection', inspection_id,
                access_token=kw.get('access_token')
            )
        except (AccessError, MissingError):
            return request.redirect('/my')

        # 依查驗段落分群 checklist items
        stage_groups = self._inspection_stage_groups(inspection.checklist_ids)

        # overall_result Selection 選項
        result_selection = dict(
            request.env['general.self.inspection'].fields_get(
                ['overall_result']
            )['overall_result']['selection']
        )

        photo_categories = _photo_category_options(request.env)

        values = {
            'inspection': inspection,
            'project': inspection.project_id,
            'page_name': 'construction_inspection_detail',
            'stage_groups': stage_groups,
            'result_selection': result_selection,
            'day_count': self._get_project_day_count(inspection.project_id),
            'nav_badges': self._get_nav_badges(inspection.project_id),
            # 照片區塊
            # ⚠️ 送 ir.attachment 不是 supervision.photo（見 portal_daily_log.py
            # 同一處的說明）：共用區塊用 att.id 組圖片與刪除網址，
            # 送錯型別會縮圖 404、刪除靜默失效。
            'photos': inspection.photo_ids.attachment_id,
            'photo_to_supervision': _portal_photo_to_supervision(
                request.env, inspection.photo_ids.attachment_id),
            'photo_categories': photo_categories,
            'upload_url': f'/construction/inspection/{inspection.id}/photo/upload',
            'delete_url_tpl': f'/construction/inspection/{inspection.id}/photo/%s/delete',
            'is_locked': False,
            # 每張照片的說明（會印在檢查表照片頁）；只有自主檢查兩個詳情頁帶，共用照片區塊對其他頁不變
            'photo_captions': _portal_photo_captions(inspection.photo_ids),
            'pdf_available': self._inspection_pdf_available(inspection),
            # chatter
            'object': inspection,
            'disable_composer': False,
            'message_per_page': 10,
        }

        # 錯誤提示：只印對照表查到的固定訊息（網址參數原文不印）
        values['error_message'] = _portal_error_message(request.params.get('error'))
        return request.render('construction_portal.portal_construction_inspection_detail', values)

    @http.route(['/construction/<int:project_id>/reservation-inspections', '/construction/<int:project_id>/reservation-inspections/page/<int:page>'],
                type='http', auth='user', website=True)
    def portal_construction_reservation_inspections(self, project_id, page=1, **kw):
        """預約式自主檢查列表(掛在通報單下,但這裡彙總顯示)"""
        try:
            project = self._document_check_access('project.project', project_id)
        except (AccessError, MissingError):
            return request.redirect('/my')

        Inspection = request.env['reservation.self.inspection']
        domain = [('project_id', '=', project.id)]
        slip_filter = kw.get('slip_id')
        # 全工區篩選（2026-11-22）：跟通報單篩選二擇一
        whole_site_filter = kw.get('whole_site') == '1'
        if whole_site_filter:
            slip_filter = None
            domain.append(('is_whole_site', '=', True))
        elif slip_filter:
            try:
                domain.append(('slip_id', '=', int(slip_filter)))
            except ValueError:
                pass

        inspection_count = Inspection.search_count(domain)
        pager = portal_pager(
            url=f'/construction/{project_id}/reservation-inspections',
            total=inspection_count,
            page=page,
            step=self._items_per_page,
            url_args=({'whole_site': '1'} if whole_site_filter
                      else {'slip_id': slip_filter} if slip_filter else None),
        )

        inspections = Inspection.search(
            domain,
            order='inspection_date desc, id desc',
            limit=self._items_per_page,
            offset=pager['offset'],
        )

        # 提供通報單篩選 chips
        slip_list = request.env['reservation.notification.slip'].search([
            ('project_id', '=', project.id),
            # 退單的通報單只在「底下還有檢查紀錄」時才列（才篩得到那些紀錄）
            '|', ('state', '!=', 'cancelled'), ('self_inspection_ids', '!=', False),
        ], order='create_date desc', limit=20)

        values = {
            'project': project,
            'inspections': inspections,
            'pager': pager,
            'default_url': f'/construction/{project_id}/reservation-inspections',
            'slip_list': slip_list,
            'slip_filter': slip_filter,
            'whole_site_filter': whole_site_filter,
            'page_name': 'construction_reservation_inspections',
            'day_count': self._get_project_day_count(project),
            'nav_badges': self._get_nav_badges(project),
        }
        return request.render('construction_portal.portal_construction_reservation_inspections', values)

    @http.route(['/construction/<int:project_id>/reservation-inspection/new'],
                type='http', auth='user', website=True)
    def portal_construction_reservation_inspection_new(self, project_id, slip_id=None, **kw):
        """預約式檢查新增表單。

        2026-11-22：「所屬通報單」改成表單上的下拉（這個工程可以掛的通報單＋「全工區」二擇一）。
        從通報單詳情頁進來（帶 slip_id）就預選那一張；從自主檢查清單進來不帶。
        """
        try:
            project = self._document_check_access('project.project', project_id)
        except (AccessError, MissingError):
            return request.redirect('/my')
        if project.project_type != 'reservation':
            return request.redirect(f'/construction/{project.id}/inspection/new')

        Slip = request.env['reservation.notification.slip']
        slip = Slip
        if slip_id:
            slip = Slip.search([
                ('id', '=', int(slip_id) if str(slip_id).isdigit() else 0),
                ('project_id', '=', project.id),
            ], limit=1)
            if not slip:
                return request.redirect(f'/construction/{project_id}/slips')
            if slip.state == 'cancelled':
                return request.redirect(
                    f'/construction/{project_id}/slip/{slip.id}?error=slip_cancelled')

        InspType = request.env['self.inspection.type'].sudo()
        # 只顯示全域樣板 + 當前專案專屬樣板（避免撈到別專案的設定）
        inspection_types = InspType.search(
            ['|', ('project_id', '=', False), ('project_id', '=', project.id)])

        # 與一般式同構：逐檢查類型一組
        timing_map_json = _timing_map_json(inspection_types)
        measure_map_json = _measure_blocks_json(inspection_types)

        photo_categories = _photo_category_options(request.env)

        values = {
            'project': project,
            'slip': slip,
            'slip_options': _reservation_slip_options(
                request.env, project, 'reservation.self.inspection'),
            'slip_choice_whole_site': SLIP_CHOICE_WHOLE_SITE,
            'error_message': _portal_error_message(request.params.get('error')),
            'inspection_types': inspection_types,
            'timing_map_json': timing_map_json,
            'measure_map_json': measure_map_json,
            'photo_categories': photo_categories,
            'page_name': 'construction_reservation_inspection_new',
            'today': local_today().isoformat(),
            'day_count': self._get_project_day_count(project),
            'nav_badges': self._get_nav_badges(project),
        }
        return request.render('construction_portal.portal_construction_reservation_inspection_form', values)

    @http.route(['/construction/reservation-inspection/create'],
                type='http', auth='user', website=True, methods=['POST'], csrf=True)
    def portal_construction_reservation_inspection_create(self, **post):
        """建立預約式自主檢查（2026-11-22：所屬通報單或全工區，表單下拉 slip_choice 二擇一）"""
        try:
            project_id = int(post.get('project_id') or 0)
        except ValueError:
            project_id = 0
        try:
            project = self._document_check_access('project.project', project_id)
        except (AccessError, MissingError):
            return request.redirect('/my')
        if project.project_type != 'reservation':
            return request.redirect('/my')
        new_url = f'/construction/{project.id}/reservation-inspection/new'
        choice = _parse_slip_choice(request.env, project, post.get('slip_choice'),
                                    'reservation.self.inspection')
        if choice is None:
            # 沒選、選了別的工程的、退單或草稿的通報單（模型也會擋，但那會是 500）
            return request.redirect(f'{new_url}?error=slip_choice')
        slip, is_whole_site = choice

        # H1：建立預約式自主檢查限現場人員以上，閱覽角色不可寫入
        self._require_write(_('權限不足：閱覽角色不可建立自主檢查'))

        type_id = self._posted_visible_type_id(post)
        if type_id is None:               # 送了看不到的樣板（竄改的表單）：不建立
            return request.redirect(f'{new_url}?error=inspection_type')

        vals = {
            'project_id': project.id,
            'slip_id': slip.id or False,
            'is_whole_site': is_whole_site,
            'inspection_type_id': type_id,
            'sub_project_name': post.get('sub_project_name', ''),
            'inspection_date': post.get('inspection_date') or local_today().isoformat(),
            'inspection_location': post.get('inspection_location', ''),
            'inspection_timing_ids': _posted_timing_ids(post),
            'note': post.get('note', ''),
        }
        # 承攬廠商留空＝自動帶入工程的營造廠商。務必「有值才放進 vals」：
        # Odoo 判斷 computed 欄位有沒有被明給看的是 key 在不在、不是值真假，
        # 傳空字串一樣算明給，會把 compute 的自動帶入整個擋掉。
        contractor_name = (post.get('contractor_name') or '').strip()
        if contractor_name:
            vals['contractor_name'] = contractor_name
        # 協力廠商是純文字、沒有 compute 自動帶入，所以留空就是留空，直接寫。
        vals['subcontractor_name'] = (post.get('subcontractor_name') or '').strip()
        Inspection = request.env['reservation.self.inspection'].sudo()
        inspection = Inspection.create(vals)

        # 載入預設檢查項目(若 type 有 default_item_ids)
        try:
            inspection.action_load_default_items()
        except Exception:
            pass

        # 套用 POST 帶來的 checklist 結果（以 checklist_item_id_N＝樣板項目 id 對應，
        # 與一般式同一個鍵；不依位置，前端依段落分群編號、順序可能與 checklist_ids 不同）
        _apply_posted_checklist(inspection, post)

        # 處理上傳照片（同一般式，見上方說明）
        meta = _post_photo_meta(post)
        meta.update({
            'source_model': 'inspection',
            'latitude': post.get('photo_latitude') or 0,
            'longitude': post.get('photo_longitude') or 0,
        })
        _portal_save_photos(
            request.env, inspection, project,
            request.httprequest.files.getlist('photos'),
            meta,
        )

        # 量測列（表尾量測區）。與一般式同構。
        allowed = set(inspection.inspection_type_id.measure_ids.ids)
        measure_cmds = _posted_measure_lines(post, allowed)
        if measure_cmds:
            inspection.sudo().write({'measure_line_ids': measure_cmds})

        return request.redirect(
            f'/construction/reservation-inspection/{inspection.id}?message=created'
        )

    @http.route(['/construction/reservation-inspection/<int:inspection_id>'],
                type='http', auth='user', website=True)
    def portal_construction_reservation_inspection_detail(self, inspection_id, **kw):
        """預約式自主檢查詳情"""
        Inspection = request.env['reservation.self.inspection'].sudo()
        # 營造方只能看自家的檢查（合約 §3.6）：sudo 取出後只檢查工程不算數，要以本人身分再檢查這一筆
        inspection = self._dash_visible(Inspection.browse(inspection_id).exists())
        if not inspection:
            return request.redirect('/my')
        try:
            project = self._document_check_access(
                'project.project', inspection.project_id.id)
        except (AccessError, MissingError):
            return request.redirect('/my')

        # 依查驗段落分群
        stage_groups = self._inspection_stage_groups(inspection.checklist_ids)

        photo_categories = _photo_category_options(request.env)

        values = {
            'project': project,
            'slip': inspection.slip_id,
            'inspection': inspection,
            'stage_groups': stage_groups,
            'page_name': 'construction_reservation_inspection_detail',
            'day_count': self._get_project_day_count(project),
            'nav_badges': self._get_nav_badges(project),
            # 照片區塊
            # ⚠️ 送 ir.attachment 不是 supervision.photo（見 portal_daily_log.py
            # 同一處的說明）：共用區塊用 att.id 組圖片與刪除網址，
            # 送錯型別會縮圖 404、刪除靜默失效。
            'photos': inspection.photo_ids.attachment_id,
            'photo_to_supervision': _portal_photo_to_supervision(
                request.env, inspection.photo_ids.attachment_id),
            'photo_categories': photo_categories,
            'upload_url': f'/construction/reservation-inspection/{inspection.id}/photo/upload',
            'delete_url_tpl': f'/construction/reservation-inspection/{inspection.id}/photo/%s/delete',
            'is_locked': False,
            'photo_captions': _portal_photo_captions(inspection.photo_ids),
            'pdf_available': self._inspection_pdf_available(inspection),
        }
        values['error_message'] = _portal_error_message(request.params.get('error'))
        return request.render(
            'construction_portal.portal_construction_reservation_inspection_detail', values)

    # ------------------------------------------------------------------
    # 匯出檢查表（Word）
    # ------------------------------------------------------------------
    DOCX_MIMETYPE = ('application/vnd.openxmlformats-officedocument'
                     '.wordprocessingml.document')
    PDF_MIMETYPE = 'application/pdf'

    @staticmethod
    def _inspection_pdf_available(inspection):
        """這個站能不能出 PDF（construction_template 沒裝、或沒有 LibreOffice／標楷體就不能）。

        前台不硬依賴 construction_template（同 Word 匯出），所以用 getattr 軟判斷。
        """
        check = getattr(inspection, '_inspection_form_pdf_available', None)
        return bool(check and check())

    def _portal_export_inspection(self, model, inspection_id, back_url, as_pdf=False):
        """共用：套印並直接回傳 docx；as_pdf＝同一份轉成 PDF（手機直接列印，淞源 1126）。

        套印失敗（樣板與項目對不上）時 raise 的是 UserError，前台不能讓它
        變成 500 白頁——那樣使用者只知道「壞了」，不知道差在哪。改成帶著訊息
        轉回詳情頁，由模板顯示。PDF 轉檔失敗（這個站沒裝元件、逾時）也是 UserError，同樣處理。
        """
        from urllib.parse import quote
        try:
            inspection = self._document_check_access(
                model, inspection_id, access_token=request.params.get('access_token'))
        except (AccessError, MissingError):
            return request.redirect('/my')

        if as_pdf:
            try:
                content, filename = inspection._render_inspection_form_pdf()
            except UserError as exc:
                return request.redirect(
                    _portal_flash_url(back_url % inspection_id, exc))
            # inline：手機瀏覽器直接打開，就能用系統的列印／分享
            return request.make_response(content, headers=[
                ('Content-Type', self.PDF_MIMETYPE),
                ('Content-Disposition',
                 "inline; filename*=UTF-8''%s" % quote(filename or 'inspection.pdf')),
            ])

        try:
            action = inspection.action_export_inspection_form()
        except UserError as exc:
            return request.redirect(
                _portal_flash_url(back_url % inspection_id, exc))

        attachment = request.env['ir.attachment'].sudo().browse(
            int(action['url'].split('/web/content/')[1].split('?')[0]))
        return request.make_response(attachment.raw, headers=[
            ('Content-Type', self.DOCX_MIMETYPE),
            ('Content-Disposition',
             "attachment; filename*=UTF-8''%s" % quote(attachment.name or 'inspection.docx')),
        ])

    @http.route(['/construction/inspection/<int:inspection_id>/export'],
                type='http', auth='user', website=True)
    def portal_construction_inspection_export(self, inspection_id, **kw):
        """一般式：把這張檢查紀錄套進樣板並下載 Word"""
        return self._portal_export_inspection(
            'general.self.inspection', inspection_id,
            '/construction/inspection/%s')

    @http.route(['/construction/reservation-inspection/<int:inspection_id>/export'],
                type='http', auth='user', website=True)
    def portal_construction_reservation_inspection_export(self, inspection_id, **kw):
        """預約式：把這張檢查紀錄套進樣板並下載 Word"""
        return self._portal_export_inspection(
            'reservation.self.inspection', inspection_id,
            '/construction/reservation-inspection/%s')

    @http.route(['/construction/inspection/<int:inspection_id>/export/pdf'],
                type='http', auth='user', website=True)
    def portal_construction_inspection_export_pdf(self, inspection_id, **kw):
        """一般式：同一份檢查表轉成 PDF，瀏覽器直接打開（可列印）"""
        return self._portal_export_inspection(
            'general.self.inspection', inspection_id,
            '/construction/inspection/%s', as_pdf=True)

    @http.route(['/construction/reservation-inspection/<int:inspection_id>/export/pdf'],
                type='http', auth='user', website=True)
    def portal_construction_reservation_inspection_export_pdf(self, inspection_id, **kw):
        """預約式：同一份檢查表轉成 PDF，瀏覽器直接打開（可列印）"""
        return self._portal_export_inspection(
            'reservation.self.inspection', inspection_id,
            '/construction/reservation-inspection/%s', as_pdf=True)

    @http.route(['/construction/inspection/<int:inspection_id>/confirm'],
                type='http', auth='user', website=True, methods=['POST'])
    def portal_inspection_confirm(self, inspection_id, **post):
        """自主檢查：確認（inspected → confirmed）"""
        try:
            insp = self._document_check_access('general.self.inspection', inspection_id)
        except (AccessError, MissingError):
            return request.redirect('/my')
        return self._run_review_action(
            insp, 'action_confirm',
            f'/construction/inspection/{inspection_id}', f'/construction/inspection/{inspection_id}')

    @http.route(['/construction/inspection/<int:inspection_id>/close'],
                type='http', auth='user', website=True, methods=['POST'])
    def portal_inspection_close(self, inspection_id, **post):
        """自主檢查：結案（confirmed → closed）"""
        try:
            insp = self._document_check_access('general.self.inspection', inspection_id)
        except (AccessError, MissingError):
            return request.redirect('/my')
        # 自主檢查結案：在監造檢驗之後，歸監造方（合約 §3.6 寫入矩陣，hypothesis；確認不擋）
        return self._run_review_action(
            insp, 'action_close',
            f'/construction/inspection/{inspection_id}', f'/construction/inspection/{inspection_id}',
            supervision_only=True)

    @http.route(['/construction/inspection/<int:inspection_id>/inspect'],
                type='http', auth='user', website=True, methods=['POST'])
    def portal_inspection_inspect(self, inspection_id, **post):
        """自主檢查：完成檢查（draft → inspected）。有寫入權限的人都可執行（2026-11-20 拿掉「限建立者本人」）。"""
        try:
            insp = self._document_check_access('general.self.inspection', inspection_id)
        except (AccessError, MissingError):
            return request.redirect('/my')
        # 擋唯讀角色（合約 §3.6、§13-8）：定期閱覽者與營造廠主管（後台唯讀）不能改狀態
        self._require_write(_('權限不足：閱覽角色不可完成檢查'))
        try:
            insp.action_inspect()
        except (AccessError, UserError, ValidationError) as e:
            return request.redirect(_portal_flash_url(
                f'/construction/inspection/{inspection_id}', e))
        return request.redirect(
            f'/construction/inspection/{inspection_id}?msg=inspected')
