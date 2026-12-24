# -*- coding: utf-8 -*-
"""前台公司儀表板 /construction/dashboard（合約 §7）。

* 卡片清單＝前台「可見工程」條件 _get_portal_projects_domain（已含營造方範圍），再依狀態篩選、分頁；
  卡片讀 project.project 的 dash_ 欄位（線 B，§5.2），公司合計用 get_dash_company_kpis()（與後台同一個方法）。
  畫面層只做格式化與挑文字，不重算任何指標（§1-4），也不提權補算（§1-5）。
* 缺資料、沒權限、出錯一律顯示原因（「無權限查看」「讀取失敗」「缺 YYYY 年政府辦公日曆」「未建進度表」），
  不用 0 或空白冒充（§1-8）。
* 這支 controller 是獨立類別（不繼承 ConstructionPortal），避免同名方法污染整個前台。
* /construction/dashboard/timeline（甘特圖第四段，使用者 2026-12-01）：同一批可見工程排成時程橫條，
  每個工程一列——契約工期（展延另色）、實際進度細線、實際開工～完工；內容與後台「工程時程」頁相同
  （那一頁在瀏覽器裡整理，static/src/dashboard_page/timeline.js 的 shapeTimelineRow；這裡是同一套規則的伺服器版）。
* 2026-12-24 跟後台「施工進度表」一樣有兩種看法（使用者：「好做成百分比」）：百分比（預設）每個工程都用同一把
  0～100% 的尺，工期、進度上下直接比，不用左右滑；日期＝原本照日期畫的那一張（?view=date）。數字是同一組 dash_ 欄位。
"""
import logging
from datetime import timedelta

from odoo import http
from odoo.http import request

from odoo.addons.construction_portal.models.project_timeline import (
    KIND_ACTUAL, KIND_EXTENSION, KIND_PLANNED, PROJECT_FINISHED_STATES, TONE_CRITICAL, TONE_GOOD, TONE_NEUTRAL,
    TONE_WARNING, TRACK_ACTUAL, bar, days_inclusive, fmt, row,
)
from odoo.addons.construction_portal.utils.timeline_layout import ZOOM_QUARTER, layout_chart, normalize_zoom
from odoo.addons.construction_supervision_base.utils.local_date import local_today

from ..models.project_dashboard import (
    BLOCKED_MESSAGES, KEY_SEPARATOR, KPI_AMOUNT_KEYS, LOG_ERROR, LOG_FILLED, LOG_MISSING, LOG_NO_ACCESS,
    LOG_NO_CALENDAR, LOG_NOT_REQUIRED, PROJECT_STATE_CONSTRUCTION, PUNCTUAL_LATE_SENT, PUNCTUAL_LATE_UNSENT,
    PUNCTUAL_NOT_DUE, PUNCTUAL_ON_TIME, STATUS_ERROR, STATUS_MESSAGES, STATUS_NO_ACCESS,
    STATUS_NOT_APPLICABLE, STATUS_OK, WORKDAY_ERROR, WORKDAY_NO_CALENDAR, WORKDAY_NO_DATES,
)

_logger = logging.getLogger(__name__)

# 一頁幾張卡片：每張卡片都要算一次指標（監造方 165 張全讀約 7.7 秒，線 B 回報 §6），手機上也不適合一次拉太長
CARDS_PER_PAGE = 12
# 狀態篩選
FILTER_CONSTRUCTION = 'construction'
FILTER_ALL = 'all'
DEFAULT_FILTER = FILTER_CONSTRUCTION

TEXT_NO_ACCESS = STATUS_MESSAGES[STATUS_NO_ACCESS]      # 無權限查看
TEXT_ERROR = STATUS_MESSAGES[STATUS_ERROR]              # 讀取失敗
TEXT_NO_SCHEDULE = '未建進度表'
TEXT_NO_ESTIMATE = '尚無估驗'
# 今日日誌：狀態 → (文字, 色調)；色調對應 CSS 的 .cy-dash-tone-*
LOG_TEXTS = {
    LOG_FILLED: ('已填', 'ok'),
    LOG_MISSING: ('今日未填', 'bad'),
    LOG_NOT_REQUIRED: ('今日免填', 'muted'),
    LOG_NO_CALENDAR: ('缺政府辦公日曆', 'warn'),
    LOG_NO_ACCESS: (TEXT_NO_ACCESS, 'warn'),
    LOG_ERROR: (TEXT_ERROR, 'warn'),
}
# 估驗準時燈號：狀態 → (文字, 色調)
PUNCTUAL_TEXTS = {
    PUNCTUAL_ON_TIME: ('準時', 'ok'),
    PUNCTUAL_LATE_SENT: ('逾期送', 'warn'),
    PUNCTUAL_LATE_UNSENT: ('逾期未送', 'bad'),
    PUNCTUAL_NOT_DUE: ('未到期', 'muted'),
}
TONE_OK, TONE_BAD, TONE_WARN, TONE_MUTED, TONE_NORMAL = 'ok', 'bad', 'warn', 'muted', 'normal'

# ── 多工程時程（/construction/dashboard/timeline）────────────────────────
TIMELINE_ROWS_PER_PAGE = 24         # 一頁幾個工程；與後台「工程時程」頁相同（每一列都要算一次進度指標）
# 開工日新的排前面，沒填開工日的排最後（與後台「工程時程」頁相同）
TIMELINE_ORDER = 'contract_start_date desc nulls last, id desc'
TIMELINE_DEFAULT_ZOOM = ZOOM_QUARTER    # 多個工程一起看，預設用最寬的刻度（與後台相同）
KIND_PROGRESS = 'progress'          # 疊在契約工期橫條上的細線：實際進度做到契約工期的幾成
FULL_PROGRESS = 100.0
ROUND_HALF_UP = 0.5
TEXT_NO_CONTRACT_DATES = '未設定契約工期'
TEXT_NO_CONTRACT_AMOUNT = '未填契約金額'
# 兩種看法（跟後台施工進度表相同，預設百分比）
VIEW_RATIO, VIEW_DATE = 'ratio', 'date'
TIMELINE_VIEWS = ((VIEW_RATIO, '百分比'), (VIEW_DATE, '日期'))
RATIO_TICKS = (0, 25, 50, 75, 100)
RATIO_LEGEND = (
    {'kind': 'contract', 'label': '契約工期（整條＝100%）'},
    {'kind': 'extension', 'label': '展延'},
    {'kind': 'elapsed', 'label': '已過工期（工作天）'},
    {'kind': 'planned', 'label': '累計預定進度'},
    {'kind': 'actual', 'label': '累計實際進度（細線）', 'thin': True},
    {'kind': 'estimate', 'label': '已估驗（占契約金額）', 'dot': True},
)
# 狀態標籤的色點（文字一定寫出狀態名稱，色點只是輔助）
TIMELINE_STATE_TONE = {'closed': TONE_GOOD, 'suspended': TONE_WARNING, 'terminated': TONE_CRITICAL}
TIMELINE_LEGEND = (
    {'kind': KIND_PLANNED, 'label': '契約工期'},
    {'kind': KIND_EXTENSION, 'label': '展延'},
    {'kind': KIND_PROGRESS, 'label': '實際進度（細線：做到契約工期的幾成）', 'thin': True},
    {'kind': KIND_ACTUAL, 'label': '實際開工～完工（未完工畫到今天）'},
)


def _split_keys(value):
    return set(filter(None, (value or '').split(KEY_SEPARATOR)))


def _money(amount, symbol):
    return f'{symbol}{amount:,.0f}'


class ConstructionDashboard(http.Controller):

    # ── 路由 ────────────────────────────────────────────────────────────
    @http.route('/construction/dashboard', type='http', auth='user', website=True)
    def construction_dashboard(self, state=None, page=1, **kw):
        env = request.env
        Project = env['project.project']
        state = state if state in (FILTER_CONSTRUCTION, FILTER_ALL) else DEFAULT_FILTER
        domain = list(Project._get_portal_projects_domain(env.user.partner_id))
        if state == FILTER_CONSTRUCTION:
            domain.append(('state', '=', PROJECT_STATE_CONSTRUCTION))
        total = Project.search_count(domain)
        pages = max((total + CARDS_PER_PAGE - 1) // CARDS_PER_PAGE, 1)
        try:
            page = min(max(int(page), 1), pages)
        except (TypeError, ValueError):
            page = 1
        projects = Project.search(domain, order='name, id', limit=CARDS_PER_PAGE,
                                  offset=(page - 1) * CARDS_PER_PAGE)
        kpis = Project.get_dash_company_kpis()
        company_symbol = env.company.currency_id.symbol or ''
        state_labels = dict(Project._fields['state'].selection)
        values = {
            'page_name': 'construction_dashboard',
            'blocked_message': kpis['blocked_message'],
            'kpi_items': self._kpi_items(kpis, company_symbol),
            'computed_at': kpis['today'],
            'cards': [self._card(project, state_labels) for project in projects],
            'state_filter': state,
            'total': total,
            'page': page,
            'pages': pages,
        }
        return request.render('construction_company_dashboard.portal_company_dashboard', values)

    @http.route('/construction/dashboard/timeline', type='http', auth='user', website=True)
    def construction_dashboard_timeline(self, state=None, page=1, zoom=None, view=None, **kw):
        """施工進度表（多工程，唯讀）：工程範圍、狀態篩選與上面的卡片頁相同，每個工程一列。view＝百分比（預設）或日期。"""
        env = request.env
        Project = env['project.project']
        state = state if state in (FILTER_CONSTRUCTION, FILTER_ALL) else DEFAULT_FILTER
        zoom = normalize_zoom(zoom, TIMELINE_DEFAULT_ZOOM)
        view = view if view in (VIEW_RATIO, VIEW_DATE) else VIEW_RATIO
        domain = list(Project._get_portal_projects_domain(env.user.partner_id))
        if state == FILTER_CONSTRUCTION:
            domain.append(('state', '=', PROJECT_STATE_CONSTRUCTION))
        total = Project.search_count(domain)
        pages = max((total + TIMELINE_ROWS_PER_PAGE - 1) // TIMELINE_ROWS_PER_PAGE, 1)
        try:
            page = min(max(int(page), 1), pages)
        except (TypeError, ValueError):
            page = 1
        projects = Project.search(domain, order=TIMELINE_ORDER, limit=TIMELINE_ROWS_PER_PAGE,
                                  offset=(page - 1) * TIMELINE_ROWS_PER_PAGE)
        today = local_today()
        state_labels = dict(Project._fields['state'].selection)
        ratio_rows, rows = [], []
        if view == VIEW_RATIO:
            ratio_rows = [self._ratio_row(project, state_labels, today) for project in projects]
        else:
            rows = [self._timeline_row(project, state_labels, today) for project in projects]
        # 換頁、換篩選、換看法時一路帶著的參數；百分比看法沒有刻度
        keep = f'view={view}' + (f'&zoom={zoom}' if view == VIEW_DATE else '')
        values = {
            'page_name': 'construction_dashboard_timeline',
            'blocked_message': BLOCKED_MESSAGES.get(Project._dash_blocked_reason(), False),
            'chart': layout_chart([{'key': 'projects', 'label': '', 'rows': rows}], today, zoom),
            'legend': TIMELINE_LEGEND,
            'zoom_url': f'/construction/dashboard/timeline?state={state}&page={page}&view={VIEW_DATE}&zoom=',
            'view': view,
            'views': [{'key': key, 'label': label, 'url': f'/construction/dashboard/timeline?state={state}&page={page}&view={key}'}
                      for key, label in TIMELINE_VIEWS],
            'keep': keep,
            'ratio_rows': ratio_rows,
            'ratio_ticks': RATIO_TICKS,
            'ratio_legend': RATIO_LEGEND,
            'row_count': len(ratio_rows) or len(rows),
            'state_filter': state,
            'total': total,
            'page': page,
            'pages': pages,
        }
        return request.render('construction_company_dashboard.portal_company_dashboard_timeline', values)

    # ── 百分比看法的一列 ──────────────────────────────────────────────────
    @staticmethod
    def _ratio_row(project, state_labels, today):
        """一個工程 → 兩條 0～100% 的尺（工期、進度）。規則同後台 timeline.js 的 shapeTimelineRow 的 ratio：

        * 工期＝已過工作天 ÷ 總工作天；缺日曆、缺日期、讀取失敗時不畫，寫原因。
        * 展延從「起算日到原契約完工日」占全長的比例開始；起算日＝實際開工日，沒填就契約開工日（跟已過工期同一天）。
        * 進度＝累計預定／實際；已估驗＝累計估驗占契約金額。讀不到的寫原因，不用 0% 冒充。
        畫在尺上的位置壓在 0～100，超過的照畫到底，真正的數字寫在下面的文字。
        """
        denied, errors = _split_keys(project.dash_denied_keys), _split_keys(project.dash_error_keys)

        def on_scale(value):
            return round(min(max(value or 0.0, 0.0), FULL_PROGRESS), 2)

        start, end, original = project.contract_start_date, project.contract_end_date, project.original_contract_end_date
        work_start = project.actual_start_date or start
        finished_on = project.actual_end_date if project.actual_end_date and project.actual_end_date <= today else False

        # 工期
        bad = project.dash_workday_state in (WORKDAY_ERROR, WORKDAY_NO_CALENDAR, WORKDAY_NO_DATES)
        elapsed, total = project.dash_workday_elapsed or 0, project.dash_workday_total or 0
        usable = not bad and total > 0
        note = project.dash_workday_note or ''
        if bad:
            duration_text = TEXT_ERROR if project.dash_workday_state == WORKDAY_ERROR else (note or TEXT_ERROR)
        else:
            tail = ''
            if finished_on:
                tail = f'，{fmt(finished_on)} 完工'
            elif elapsed <= total:
                tail = f'，剩 {project.dash_workday_remaining or 0} 工作天'
            duration_text = f'第 {elapsed}／{total} 工作天{tail}' + (f'（{note}）' if note else '')
        if usable:
            duration_text = f'已過 {elapsed / total * FULL_PROGRESS:.1f}%　{duration_text}'
        extension_from = None
        if start and end and original and start <= original < end:
            extension_from = 0.0 if original < work_start else on_scale(
                days_inclusive(work_start, original) / days_inclusive(work_start, end) * FULL_PROGRESS)

        # 進度
        if 'progress' in denied:
            reason = TEXT_NO_ACCESS
        elif 'progress' in errors:
            reason = TEXT_ERROR
        else:
            reason = '' if project.dash_has_schedule else TEXT_NO_SCHEDULE
        planned, actual, variance = (project.dash_progress_planned, project.dash_progress_actual, project.dash_progress_variance)
        gap = f'落後 {-variance:.1f}%' if variance < 0 else (f'超前 {variance:.1f}%' if variance > 0 else '')
        texts = [reason] if reason else [f'預定 {planned:.1f}%', f'實際 {actual:.1f}%', gap]
        # 已估驗：看不到估驗的帳號整段不寫；讀取失敗、沒填契約金額各寫一句
        estimate = None
        if 'estimate' in errors:
            texts.append(f'已估驗{TEXT_ERROR}')
        elif 'estimate' not in denied:
            if (project.contract_amount or 0) > 0:
                estimate = on_scale(project.dash_estimate_cum_percent)
                texts.append(f'已估驗 {project.dash_estimate_cum_percent or 0.0:.1f}%')
            else:
                texts.append(f'已估驗：{TEXT_NO_CONTRACT_AMOUNT}')
        return {
            'id': f'project-{project.id}', 'label': project.name or '', 'url': f'/construction/{project.id}/timeline',
            'badge': {'text': state_labels.get(project.state, project.state) or '',
                      'tone': TIMELINE_STATE_TONE.get(project.state, TONE_NEUTRAL)},
            'start_label': fmt(work_start) if work_start else '', 'end_label': fmt(end) if end else '',
            'duration': {'ok': usable, 'elapsed': on_scale(elapsed / total * FULL_PROGRESS) if usable else 0.0,
                         'extension_from': extension_from, 'text': duration_text},
            'progress': {'ok': not reason, 'planned': on_scale(planned), 'actual': on_scale(actual), 'estimate': estimate,
                         'text': '　'.join(filter(None, texts))},
        }

    # ── 多工程時程的一列 ──────────────────────────────────────────────────
    @staticmethod
    def _timeline_row(project, state_labels, today):
        """一個工程 → 時程圖的一列（形狀同 construction_portal 的 _cy_timeline_data 的 row，多一個 url）。

        * 契約工期一條（有展延就拆成原契約＋展延兩段），上面疊一條細線：從契約開工畫到「契約工期 × 累計實際進度」那一天。
        * 有填實際開工日：下面多一條實際開工～完工（還在施工的畫到今天；已經不在施工又沒填完工日的只畫開工那一天）。
        * 進度讀不到、出錯、沒有進度表：寫原因，不畫細線、不用 0 冒充。
        每條橫條代表的日期與數字都同時寫在名稱下面那一行（顏色只是輔助）。
        """
        denied = _split_keys(project.dash_denied_keys)
        errors = _split_keys(project.dash_error_keys)
        if 'progress' in denied:
            note = TEXT_NO_ACCESS
        elif 'progress' in errors:
            note = TEXT_ERROR
        elif not project.dash_has_schedule:
            note = TEXT_NO_SCHEDULE
        else:
            note = ''
        planned, actual, variance = (project.dash_progress_planned, project.dash_progress_actual,
                                     project.dash_progress_variance)
        gap = f'落後 {-variance:.1f}%' if variance < 0 else (f'超前 {variance:.1f}%' if variance > 0 else '')
        progress_text = note or '　'.join(filter(None, [f'預定 {planned:.1f}%', f'實際 {actual:.1f}%', gap]))
        progress_lines = [['進度', note]] if note else (
            [['累計預定進度', f'{planned:.1f}%'], ['累計實際進度', f'{actual:.1f}%']] + ([['進度差', gap]] if gap else []))

        start, end, original = project.contract_start_date, project.contract_end_date, project.original_contract_end_date
        bars, parts, tracks = [], [], 1
        if start and end and start <= end:
            total_days = days_inclusive(start, end)
            extended = bool(original and start <= original < end)
            bars.append(bar('contract', start, original if extended else end, KIND_PLANNED, '契約工期', [
                ['契約開工', fmt(start)], ['契約完工', fmt(end)], ['工期', f'{total_days} 天']] + progress_lines))
            parts.append(f'契約 {fmt(start)}～{fmt(end)}')
            if extended:
                extension_days = (end - original).days
                bars.append(bar('extension', original + timedelta(days=1), end, KIND_EXTENSION, '展延', [
                    ['原契約完工', fmt(original)], ['展延後完工', fmt(end)], ['展延', f'{extension_days} 天']]))
                parts.append(f'展延 {extension_days} 天')
            # 四捨五入（不用 round()：它遇到 .5 取偶數，會和後台瀏覽器裡的 Math.round 差一天）
            done_days = int(total_days * min(max(actual, 0.0), FULL_PROGRESS) / FULL_PROGRESS + ROUND_HALF_UP)
            if not note and done_days > 0:
                thin = bar('progress', start, start + timedelta(days=done_days - 1), KIND_PROGRESS, '實際進度', progress_lines)
                bars.append(dict(thin, thin=True))
        else:
            parts.append(TEXT_NO_CONTRACT_DATES)
        parts.append(progress_text)

        actual_start, actual_end = project.actual_start_date, project.actual_end_date
        if actual_start:
            tracks = 2
            running = not actual_end and project.state not in PROJECT_FINISHED_STATES
            shown_end = actual_end or (today if running and today >= actual_start else actual_start)
            end_text = fmt(actual_end) if actual_end else ('施工中（畫到今天）' if running else '未填')
            bars.append(bar('actual', actual_start, shown_end, KIND_ACTUAL, '實際開工～完工',
                            [['實際開工', fmt(actual_start)], ['實際完工', end_text]], TRACK_ACTUAL))
            parts.append(f'實際 {fmt(actual_start)}～{fmt(actual_end)}')

        item = row(f'project-{project.id}', project.name, '｜'.join(parts),
                   {'text': state_labels.get(project.state, project.state) or '',
                    'tone': TIMELINE_STATE_TONE.get(project.state, TONE_NEUTRAL)}, tracks, bars)
        item['url'] = f'/construction/{project.id}/timeline'
        return item

    # ── 公司合計 ────────────────────────────────────────────────────────
    @staticmethod
    def _kpi_items(kpis, symbol):
        """get_dash_company_kpis() 的結果 → 畫面用清單；不適用的指標不顯示，其餘一定有文字。"""
        items = []
        for key, entry in kpis['kpis'].items():
            status = entry['status']
            if status == STATUS_NOT_APPLICABLE:
                continue
            item = {'key': key, 'label': entry['label'], 'ok': status == STATUS_OK, 'value': None,
                    'sub': None, 'message': None}
            if status == STATUS_OK:
                if key in KPI_AMOUNT_KEYS:
                    item.update(value=_money(entry['amount'], symbol), sub=f"{entry['count']} 期")
                else:
                    item['value'] = f"{entry['count']:,}"
            else:
                # 無權限／缺日曆／讀取失敗：顯示 get_dash_company_kpis 給的原因，不是 0
                item['message'] = entry['message'] or STATUS_MESSAGES.get(status, TEXT_ERROR)
            items.append(item)
        return items

    # ── 單張卡片 ────────────────────────────────────────────────────────
    def _card(self, project, state_labels):
        denied = _split_keys(project.dash_denied_keys)
        errors = _split_keys(project.dash_error_keys)
        symbol = project.currency_id.symbol or ''
        return {
            'id': project.id,
            'name': project.name,
            'code': project.code,
            'state': project.state,
            'state_label': state_labels.get(project.state, project.state),
            'workday': self._workday(project),
            'log': self._log(project, denied, errors),
            'defect': self._counts(project, 'defect', denied, errors),
            'headcount': self._headcount(project, denied, errors),
            'estimate': self._estimate(project, denied, errors, symbol),
            'progress': self._progress(project, denied, errors),
        }

    @staticmethod
    def _workday(project):
        state = project.dash_workday_state
        if state == WORKDAY_ERROR:
            return {'text': TEXT_ERROR, 'tone': TONE_WARN, 'note': None}
        if state in (WORKDAY_NO_CALENDAR, WORKDAY_NO_DATES):
            return {'text': project.dash_workday_note or TEXT_ERROR, 'tone': TONE_WARN, 'note': None}
        return {'text': f'第 {project.dash_workday_elapsed} / {project.dash_workday_total} 工作天',
                'tone': TONE_NORMAL, 'note': project.dash_workday_note}

    @staticmethod
    def _log(project, denied, errors):
        # 欄位本身已把「無權限／讀取失敗」寫成 Selection 值；群組旗標再保險一次
        if 'log' in denied:
            text, tone = LOG_TEXTS[LOG_NO_ACCESS]
        elif 'log' in errors:
            text, tone = LOG_TEXTS[LOG_ERROR]
        else:
            text, tone = LOG_TEXTS.get(project.dash_log_today, (TEXT_ERROR, TONE_WARN))
        return {'text': text, 'tone': tone}

    @staticmethod
    def _counts(project, group, denied, errors):
        if group in denied:
            return {'text': TEXT_NO_ACCESS, 'ok': False}
        if group in errors:
            return {'text': TEXT_ERROR, 'ok': False}
        return {'ok': True, 'count': project.dash_open_defect_count,
                'overdue': project.dash_overdue_defect_count}

    @staticmethod
    def _headcount(project, denied, errors):
        """今日出工：有日誌顯示「N 人」；沒填顯示日誌狀態文字（今日未填等）。"""
        log = ConstructionDashboard._log(project, denied, errors)
        if project.dash_log_today != LOG_FILLED or 'log' in denied or 'log' in errors:
            return {'ok': True, 'text': log['text'], 'tone': log['tone']}
        if 'headcount' in denied:
            return {'ok': False, 'text': TEXT_NO_ACCESS, 'tone': TONE_WARN}
        if 'headcount' in errors:
            return {'ok': False, 'text': TEXT_ERROR, 'tone': TONE_WARN}
        return {'ok': True, 'text': f'{project.dash_today_headcount:g} 人', 'tone': TONE_NORMAL}

    @staticmethod
    def _estimate(project, denied, errors, symbol):
        if 'estimate' in denied:
            return {'ok': False, 'text': TEXT_NO_ACCESS}
        if 'estimate' in errors:
            return {'ok': False, 'text': TEXT_ERROR}
        latest = project.dash_latest_estimate_id
        if not latest:
            return {'ok': False, 'text': TEXT_NO_ESTIMATE}
        lamp = PUNCTUAL_TEXTS.get(project.dash_estimate_punctual)
        return {'ok': True, 'latest': f'第 {latest.estimate_no} 期', 'lamp': lamp,
                'cum': _money(project.dash_estimate_cum_amount, symbol),
                'month': _money(project.dash_estimate_month_amount, symbol)}

    @staticmethod
    def _progress(project, denied, errors):
        if 'progress' in denied:
            return {'ok': False, 'text': TEXT_NO_ACCESS}
        if 'progress' in errors:
            return {'ok': False, 'text': TEXT_ERROR}
        if not project.dash_has_schedule:
            return {'ok': False, 'text': TEXT_NO_SCHEDULE}
        variance = project.dash_progress_variance
        return {'ok': True, 'planned': f'{project.dash_progress_planned:.1f}%',
                'actual': f'{project.dash_progress_actual:.1f}%',
                'variance': f'{variance:+.1f}%', 'behind': variance < 0,
                'svg': project.dash_progress_svg}
