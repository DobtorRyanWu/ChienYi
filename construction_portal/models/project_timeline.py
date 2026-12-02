# -*- coding: utf-8 -*-
"""單一工程的時程彙整（甘特圖第二段，使用者 2026-12-01：把甘特圖加進工程管理系統）。

一個工程裡「有起訖、有期限」的東西散在好幾張表。這裡把它們排成同一張時程圖的資料，
公司儀表板的單一工程頁（後台）與手機前台的工程時程頁都讀這一份，不各算各的。

* 泳道見 TIMELINE_LANES：工期、進度表、通報單、缺失改善、送審、檢試驗、驗收與保固、行事曆。
  模型以「在不在」判斷（選裝模組沒裝，那條泳道就不出現）。
* 以呼叫者自己的權限讀（不 sudo）：整個模型讀不到的泳道標 no_access；一條泳道出錯標 error，不影響其他泳道。
* 驗收與保固只給監造方（非受限帳號）：受限帳號（營造方、控台讀取、後台角色帳號）那條泳道不出現。
* 「今天」＝台灣日期；Datetime 欄位（行事曆）以台灣時間換成日期。逾期每次現算，不讀各模型儲存的逾期旗標。
* 每條泳道最多列 LANE_ROW_LIMIT 列（還沒辦完的優先、期限近的優先），total 是全部筆數。
* 回傳的列與橫條就是畫面要的形狀（後台的 TimelineChart 與前台的 QWeb 都直接畫）：
    row：{'id', 'label', 'sublabel', 'badge': {'text', 'tone'}｜None, 'tracks', 'bars': [...], 'markers': [...]}
    bar：{'key', 'start', 'end', 'kind', 'track', 'tip': {'title', 'lines': [[名稱, 值], …]}}（start、end 含當天，ISO 日期）
    marker：{'key', 'date', 'kind', 'track', 'tip'}
  顏色（kind）只是輔助：每一列的狀態與日期一定同時寫在 sublabel／badge 裡。
* 方法都以底線開頭：只給伺服器端程式呼叫。
"""
import logging
from datetime import date, timedelta

from odoo import models
from odoo.exceptions import AccessError

from odoo.addons.construction_supervision_base.utils.local_date import local_today, to_local_date

from .project_deadline import SOURCE_BY_MODEL

_logger = logging.getLogger(__name__)

LANE_ROW_LIMIT = 20             # 一條泳道最多列幾列
STATUS_OK = 'ok'
STATUS_NO_ACCESS = 'no_access'
STATUS_ERROR = 'error'
STATUS_MESSAGES = {STATUS_NO_ACCESS: '無權限查看', STATUS_ERROR: '讀取失敗'}

# 橫條與標記的種類（顏色在前端的樣式檔）
KIND_PLANNED = 'planned'        # 預定、期限以前的那一段
KIND_EXTENSION = 'extension'    # 展延
KIND_ACTUAL = 'actual'          # 實際
KIND_GOOD = 'good'              # 完成、超前或正常
KIND_CRITICAL = 'critical'      # 逾期、落後
KIND_NEUTRAL = 'neutral'        # 停工、保固、還沒開始
TONE_GOOD = 'good'
TONE_WARNING = 'warning'
TONE_CRITICAL = 'critical'
TONE_NEUTRAL = 'neutral'
TRACK_PLANNED = 0
TRACK_ACTUAL = 1

PROJECT_TYPE_RESERVATION = 'reservation'
# 已經不在施工的工程狀態：沒填實際完工日時，實際那一條不畫到今天
PROJECT_FINISHED_STATES = ('completion', 'acceptance', 'closed', 'terminated')
SLIP_MODEL = 'reservation.notification.slip'
SLIP_SUSPENSION_MODEL = 'reservation.notification.slip.suspension'
SLIP_CANCELLED = 'cancelled'
SLIP_RUNNING_STATES = ('in_progress', 'suspended')
DEFECT_MODELS = ('general.defect.improvement', 'reservation.defect.improvement')
DEFECT_DONE_STATES = ('improved', 'verified', 'closed')     # 與 project_deadline.DEADLINE_SOURCES 的條件相同
REVIEW_MODEL = 'supervision.review.application'
REVIEW_OPEN_STATE = 'draft'     # 材料送審「還沒辦完」＝狀態還是編輯中（與 project_deadline.DEADLINE_SOURCES 的條件相同）
PLAN_CONTROL_MODEL = 'supervision.plan.control'
TEST_MODEL = 'supervision.test.record'
PRELIMINARY_MODEL = 'acceptance.preliminary'
FINAL_MODEL = 'acceptance.final'
# 驗收單還沒真的驗（草稿、已排定、已取消）：驗收日期欄位預設是今天，這幾種狀態下不能當成「已驗收」畫出來
ACCEPTANCE_NOT_HELD_STATES = ('draft', 'scheduled', 'cancelled')
ACCEPTANCE_CANCELLED = 'cancelled'
CALENDAR_MODEL = 'construction.calendar.event'
CALENDAR_CANCELLED = 'cancelled'
CALENDAR_DONE = 'done'
PROGRESS_LINE_MODEL = 'progress.schedule.line'
PROGRESS_KIND = {'delayed': KIND_CRITICAL, 'ahead': KIND_GOOD, 'on_track': KIND_GOOD, 'future': KIND_NEUTRAL}
PROGRESS_TONE = {'delayed': TONE_CRITICAL, 'ahead': TONE_GOOD, 'on_track': TONE_GOOD}

# 泳道：key、標題、用到的模型（都沒安裝就不出現；空的＝只用工程本身）、產生列的方法、
# reservation_only＝只有預約式工程有、staff_only＝受限帳號不出現、empty＝沒有資料時寫什麼
TIMELINE_LANES = (
    {'key': 'duration', 'label': '工期', 'models': (), 'builder': '_cy_tl_duration', 'empty': '未設定契約工期'},
    {'key': 'progress', 'label': '進度表', 'models': (PROGRESS_LINE_MODEL,), 'builder': '_cy_tl_progress',
     'empty': '未建進度表'},
    {'key': 'slips', 'label': '通報單', 'models': (SLIP_MODEL,), 'builder': '_cy_tl_slips',
     'reservation_only': True, 'empty': '沒有通報單'},
    {'key': 'defects', 'label': '缺失改善', 'models': DEFECT_MODELS, 'builder': '_cy_tl_defects', 'empty': '沒有缺失'},
    {'key': 'reviews', 'label': '送審', 'models': (REVIEW_MODEL, PLAN_CONTROL_MODEL), 'builder': '_cy_tl_reviews',
     'empty': '沒有送審資料'},
    {'key': 'tests', 'label': '檢試驗（材料進場）', 'models': (TEST_MODEL,), 'builder': '_cy_tl_tests',
     'empty': '沒有填進場日期的檢試驗'},
    {'key': 'acceptance', 'label': '驗收與保固', 'models': (PRELIMINARY_MODEL, FINAL_MODEL),
     'builder': '_cy_tl_acceptance', 'staff_only': True, 'empty': '沒有驗收資料'},
    {'key': 'calendar', 'label': '行事曆', 'models': (CALENDAR_MODEL,), 'builder': '_cy_tl_calendar',
     'empty': '沒有行事曆事項'},
)


def fmt(day):
    """日期在畫面上的寫法：2026/12/01；沒有就回空字串。"""
    return day.strftime('%Y/%m/%d') if day else ''


def iso(day):
    return day.isoformat()


def to_date(text):
    """'2026-12-01' → date（進度表資料回的是 ISO 字串）。"""
    return date.fromisoformat(text)


def slash(text):
    """'2026-12-01' → '2026/12/01'"""
    return text.replace('-', '/')


def days_inclusive(start, end):
    return (end - start).days + 1


def bar(key, start, end, kind, title, lines, track=TRACK_PLANNED):
    return {'key': key, 'start': iso(start), 'end': iso(end), 'kind': kind, 'track': track,
            'tip': {'title': title, 'lines': lines}}


def marker(key, day, kind, title, lines, track=TRACK_PLANNED):
    return {'key': key, 'date': iso(day), 'kind': kind, 'track': track, 'tip': {'title': title, 'lines': lines}}


def row(row_id, label, sublabel='', badge=None, tracks=1, bars=None, markers=None):
    return {'id': row_id, 'label': label or '', 'sublabel': sublabel, 'badge': badge, 'tracks': tracks,
            'bars': bars or [], 'markers': markers or []}


def due_row(row_id, label, due, done, today, due_label, done_label, start=None, start_label='', closed=False):
    """「某一天以前要辦完」的一列（缺失、送審、材料進場共用）。

    * 有起日（start）：起日～期限畫一條「預定」；沒有起日：期限那天畫一個標記。
    * 辦完了（done）：辦完那天畫一個「完成」標記；比期限晚，期限隔天～辦完那天畫紅色（逾期的那一段）。
    * 還沒辦完、期限已過：期限隔天～今天畫紅色。
    * closed＝單據的狀態已經是辦完了，但沒填辦完的日期：算已完成（不畫完成標記、也不算逾期）。
    * 沒有期限也沒有辦完日的不該傳進來（呼叫端先濾掉）。
    sublabel 與 badge 把同樣的事用文字寫出來。
    """
    bars, markers, parts = [], [], []
    lines = []
    if start:
        lines.append([start_label, fmt(start)])
    if due:
        lines.append([due_label, fmt(due)])
        parts.append('%s %s' % (due_label, fmt(due)))
    if done:
        lines.append([done_label, fmt(done)])
        parts.append('%s %s' % (done_label, fmt(done)))
    badge = None
    if due and start and start <= due:
        bars.append(bar('window', start, due, KIND_PLANNED, label, lines))
    elif due:
        markers.append(marker('due', due, KIND_PLANNED, label, lines))
    if done:
        markers.append(marker('done', done, KIND_GOOD, label, lines))
        late = (done - due).days if due else 0
        if late > 0:
            bars.append(bar('late', due + timedelta(days=1), done, KIND_CRITICAL, label,
                            lines + [['逾期', '%d 天' % late]]))
            badge = {'text': '逾期 %d 天完成' % late, 'tone': TONE_WARNING}
        else:
            badge = {'text': '已完成', 'tone': TONE_GOOD}
    elif closed:
        badge = {'text': '已完成', 'tone': TONE_GOOD}
    elif due:
        left = (due - today).days
        if left < 0:
            bars.append(bar('late', due + timedelta(days=1), today, KIND_CRITICAL, label,
                            lines + [['逾期', '%d 天' % -left]]))
            badge = {'text': '逾期 %d 天' % -left, 'tone': TONE_CRITICAL}
        else:
            badge = {'text': '今天到期' if left == 0 else '還有 %d 天' % left, 'tone': TONE_NEUTRAL}
    return row(row_id, label, '｜'.join(parts), badge, 1, bars, markers)


class ProjectProject(models.Model):
    _inherit = 'project.project'

    def _cy_timeline_data(self):
        """這個工程的時程圖資料。

        回傳 {'today', 'project': {'id', 'name'}, 'lanes': [...]}
        lane：{'key', 'label', 'status': 'ok'｜'no_access'｜'error', 'message', 'rows', 'total', 'more', 'empty'}
          rows 最多 LANE_ROW_LIMIT 列；total＝全部筆數；more＝沒列出來的筆數；empty＝沒有資料時畫面寫的那句話。
        呼叫端要先確認看的人讀得到這個工程（check_access）。
        """
        self.ensure_one()
        today = local_today()
        restricted = self.env.user._dash_is_restricted()
        lanes = []
        for spec in TIMELINE_LANES:
            if spec.get('staff_only') and restricted:
                continue
            if spec.get('reservation_only') and self.project_type != PROJECT_TYPE_RESERVATION:
                continue
            installed = [name for name in spec['models'] if name in self.env]
            if spec['models'] and not installed:
                continue        # 選裝模組沒裝：這條泳道不出現
            lane = {'key': spec['key'], 'label': spec['label'], 'status': STATUS_OK, 'message': False,
                    'rows': [], 'total': 0, 'more': 0, 'empty': spec['empty']}
            readable = [name for name in installed if self.env[name].has_access('read')]
            if installed and not readable:
                lane.update(status=STATUS_NO_ACCESS, message=STATUS_MESSAGES[STATUS_NO_ACCESS])
            else:
                lane.update(self._cy_tl_build_lane(spec, today, readable))
            lanes.append(lane)
        return {'today': iso(today), 'project': {'id': self.id, 'name': self.name or ''}, 'lanes': lanes}

    def _cy_tl_build_lane(self, spec, today, readable):
        """算一條泳道；讀不到與出錯分開報，不影響其他泳道。"""
        try:
            # savepoint：這一條的 SQL 錯誤不能弄壞整個交易，其他泳道還要照常讀
            with self.env.cr.savepoint():
                rows, total = getattr(self, spec['builder'])(today, readable)
            return {'rows': rows, 'total': total, 'more': max(0, total - len(rows))}
        except AccessError:
            return {'status': STATUS_NO_ACCESS, 'message': STATUS_MESSAGES[STATUS_NO_ACCESS]}
        except Exception:
            _logger.exception('工程時程的「%s」泳道讀取失敗（工程 %s）', spec['label'], self.id)
            return {'status': STATUS_ERROR, 'message': STATUS_MESSAGES[STATUS_ERROR]}

    def _cy_tl_state_label(self, record):
        """單據狀態的中文（照模型的選項，不在這裡另寫一份）。"""
        selection = dict(record._fields['state']._description_selection(self.env))
        return selection.get(record.state) or record.state or ''

    def _cy_tl_pick(self, Model, base, open_domain, due_field, done_field):
        """挑要列的單據：還沒辦完的先（期限由早到晚，逾期最久的在最前面），不夠再補最近辦完的。回 (單據, 全部筆數)。"""
        total = Model.search_count(base)
        records = Model.search(base + open_domain, order='%s, id' % due_field, limit=LANE_ROW_LIMIT)
        if len(records) < LANE_ROW_LIMIT:
            records |= Model.search(base + [('id', 'not in', records.ids)],
                                    order='%s desc nulls last, id desc' % done_field,
                                    limit=LANE_ROW_LIMIT - len(records))
        return records, total

    # ── 工期 ────────────────────────────────────────────────────────────
    def _cy_tl_duration(self, today, readable):
        start, end, original = self.contract_start_date, self.contract_end_date, self.original_contract_end_date
        rows = []
        if start and end and start <= end:
            extended = bool(original and start <= original < end)
            lines = [['契約開工', fmt(start)], ['契約完工', fmt(end)], ['工期', '%d 天' % days_inclusive(start, end)]]
            bars = [bar('contract', start, original if extended else end, KIND_PLANNED, '契約工期', lines)]
            sub = '%s～%s（%d 天）' % (fmt(start), fmt(end), days_inclusive(start, end))
            if extended:
                extension_days = (end - original).days
                bars.append(bar('extension', original + timedelta(days=1), end, KIND_EXTENSION, '展延', [
                    ['原契約完工', fmt(original)], ['展延後完工', fmt(end)], ['展延', '%d 天' % extension_days]]))
                sub += '｜展延 %d 天' % extension_days
            rows.append(row('duration-contract', '契約工期', sub, None, 1, bars))
        actual_start, actual_end = self.actual_start_date, self.actual_end_date
        if actual_start:
            running = not actual_end and self.state not in PROJECT_FINISHED_STATES
            # 沒有實際完工日：還在施工的畫到今天；已經不在施工的只畫開工那一天（資料沒填，不替它猜）
            shown_end = actual_end or (today if running and today >= actual_start else actual_start)
            end_text = fmt(actual_end) if actual_end else ('施工中（畫到今天）' if running else '未填')
            rows.append(row(
                'duration-actual', '實際開工～完工', '%s～%s' % (fmt(actual_start), fmt(actual_end)), None, 1,
                [bar('actual', actual_start, shown_end, KIND_ACTUAL, '實際開工～完工',
                     [['實際開工', fmt(actual_start)], ['實際完工', end_text]])]))
        return rows, len(rows)

    # ── 進度表 ──────────────────────────────────────────────────────────
    def _cy_tl_progress(self, today, readable):
        """使用中那一版進度表的每個區間排成一列（數字來自 construction_progress 的 get_progress_bar_data，和進度曲線同一份）。"""
        data = self.get_progress_bar_data()
        if not data['lines']:
            return [], 0
        bars = []
        for line in data['lines']:
            lines = [['期間', '%s～%s' % (slash(line['date_start']), slash(line['date_end']))],
                     ['這一段預定', '%.2f%%' % line['planned']], ['期末累計預定', '%.2f%%' % line['cum_planned']]]
            if line['cum_actual'] is not None:
                lines += [['累計實際（到 %s）' % slash(line['as_of']), '%.2f%%' % line['cum_actual']],
                          ['進度差', '%+.2f%%（%s）' % (line['variance'], line['status_label'])]]
            else:
                lines.append(['狀態', line['status_label']])
            bars.append({'key': 'line-%d' % line['id'], 'start': line['date_start'], 'end': line['date_end'],
                         'kind': PROGRESS_KIND.get(line['status'], KIND_NEUTRAL), 'track': TRACK_PLANNED,
                         'tip': {'title': '進度表區間', 'lines': lines}})
        # 名稱下面那一行寫「現在」的數字：今天所在的區間；今天不在任何區間裡就用最後一個已經開始的區間
        started = [line for line in data['lines'] if line['cum_actual'] is not None]
        current = next((line for line in started if line['current']), started[-1] if started else None)
        sub, badge = '', None
        if current:
            sub = '累計預定 %.2f%%｜累計實際 %.2f%%｜進度差 %+.2f%%' % (
                current['cum_planned_as_of'], current['cum_actual'], current['variance'])
            badge = {'text': current['status_label'], 'tone': PROGRESS_TONE.get(current['status'], TONE_NEUTRAL)}
        markers = [marker('change-%s' % day, to_date(day), KIND_EXTENSION, '契約變更（新版進度表生效）',
                          [['日期', slash(day)]]) for day in data['change_days']]
        label = '進度表（第 %s 版，%d 個區間）' % (data['schedule']['version'], len(data['lines']))
        return [row('progress-schedule', label, sub, badge, 1, bars, markers)], 1

    # ── 通報單（預約式）──────────────────────────────────────────────────
    def _cy_tl_slips(self, today, readable):
        Slip = self.env[SLIP_MODEL]
        base = [('project_id', '=', self.id), ('state', '!=', SLIP_CANCELLED)]
        total = Slip.search_count(base)
        slips = Slip.search(base, order='planned_start_date desc, id desc', limit=LANE_ROW_LIMIT)
        suspensions = {}
        if SLIP_SUSPENSION_MODEL in self.env and self.env[SLIP_SUSPENSION_MODEL].has_access('read'):
            for record in self.env[SLIP_SUSPENSION_MODEL].search([('slip_id', 'in', slips.ids)], order='suspend_date, id'):
                suspensions.setdefault(record.slip_id.id, []).append(record)
        rows = []
        for slip in slips:
            bars, parts = [], []
            p_start, p_end, adjusted = slip.planned_start_date, slip.planned_end_date, slip.adjusted_planned_end_date
            last = adjusted or p_end
            if p_start and last and p_start <= last:
                lines = [['預定開工', fmt(p_start)], ['預定完工', fmt(last)]]
                stretched = bool(p_end and adjusted and p_start <= p_end < adjusted)
                bars.append(bar('planned', p_start, p_end if stretched else last, KIND_PLANNED, '預定', lines))
                if stretched:
                    bars.append(bar('adjusted', p_end + timedelta(days=1), adjusted, KIND_EXTENSION, '停工與工期檢討後延後', [
                        ['原預定完工', fmt(p_end)], ['調整後預定完工', fmt(adjusted)], ['延後', '%d 天' % (adjusted - p_end).days]]))
                parts.append('預定 %s～%s' % (fmt(p_start), fmt(last)))
            a_start, a_end = slip.actual_start_date, slip.actual_end_date
            if a_start:
                running = not a_end and slip.state in SLIP_RUNNING_STATES
                shown_end = a_end or (today if running and today >= a_start else a_start)
                end_text = fmt(a_end) if a_end else ('施工中（畫到今天）' if running else '未填')
                bars.append(bar('actual', a_start, shown_end, KIND_ACTUAL, '實際',
                                [['實際開工', fmt(a_start)], ['實際完工', end_text]], TRACK_ACTUAL))
                parts.append('實際 %s～%s' % (fmt(a_start), fmt(a_end)))
            for pause in suspensions.get(slip.id, []):
                resumed = pause.resume_date
                shown_end = resumed or max(today, pause.suspend_date)
                if shown_end >= pause.suspend_date:
                    bars.append(bar('pause-%d' % pause.id, pause.suspend_date, shown_end, KIND_NEUTRAL, '停工', [
                        ['停工日', fmt(pause.suspend_date)], ['復工日', fmt(resumed) if resumed else '還沒復工（畫到今天）']],
                        TRACK_ACTUAL))
            rows.append(row('slip-%d' % slip.id, slip.display_name, '｜'.join(parts),
                            {'text': self._cy_tl_state_label(slip), 'tone': TONE_NEUTRAL}, 2, bars))
        return rows, total

    # ── 缺失改善 ────────────────────────────────────────────────────────
    def _cy_tl_defects(self, today, readable):
        rows, total = [], 0
        for name in readable:
            Model = self.env[name]
            base = [('project_id', '=', self.id), ('deadline', '!=', False)]
            records, count = self._cy_tl_pick(
                Model, base, [('state', 'not in', DEFECT_DONE_STATES)], 'deadline', 'improvement_date')
            total += count
            for record in records:
                closed = record.state in DEFECT_DONE_STATES
                done = record.improvement_date if closed else False
                title = self._cy_deadline_title(SOURCE_BY_MODEL[name], record)
                rows.append(due_row('defect-%s-%d' % (name, record.id), title, record.deadline, done, today,
                                    '改善期限', '改善完成', record.notification_date or record.found_date, '通知改善',
                                    closed=closed))
        return self._cy_tl_cut(rows), total

    # ── 送審 ────────────────────────────────────────────────────────────
    def _cy_tl_reviews(self, today, readable):
        rows, total = [], 0
        if REVIEW_MODEL in readable:
            records, count = self._cy_tl_pick(
                self.env[REVIEW_MODEL], [('project_id', '=', self.id), ('expected_review_date', '!=', False)],
                [('review_date', '=', False), ('state', '=', REVIEW_OPEN_STATE)], 'expected_review_date', 'review_date')
            total += count
            for record in records:
                rows.append(due_row('review-%d' % record.id, '材料送審：%s' % (record.name or record.display_name),
                                    record.expected_review_date, record.review_date, today, '送審預定', '送審實際',
                                    closed=record.state != REVIEW_OPEN_STATE))
        if PLAN_CONTROL_MODEL in readable:
            records, count = self._cy_tl_pick(
                self.env[PLAN_CONTROL_MODEL], [('project_id', '=', self.id), ('deadline_date', '!=', False)],
                [('first_submit_date', '=', False)], 'deadline_date', 'first_submit_date')
            total += count
            for record in records:
                item = due_row('plan-%d' % record.id, '計畫書：%s' % (record.name or record.display_name),
                               record.deadline_date, record.first_submit_date, today, '限定提送', '第一次送審')
                for field_name, text in (('second_submit_date', '第二次送審'), ('supervisor_review_date', '監造審查'),
                                         ('authority_approve_date', '機關核定')):
                    if record[field_name]:
                        item['markers'].append(marker(field_name, record[field_name], KIND_NEUTRAL, text,
                                                      [[text, fmt(record[field_name])]]))
                        item['sublabel'] += '｜%s %s' % (text, fmt(record[field_name]))
                rows.append(item)
        return self._cy_tl_cut(rows), total

    # ── 檢試驗（材料進場）────────────────────────────────────────────────
    def _cy_tl_tests(self, today, readable):
        Model = self.env[TEST_MODEL]
        records, total = self._cy_tl_pick(
            Model, [('project_id', '=', self.id), ('expected_in_site_date', '!=', False)],
            [('in_site_date', '=', False)], 'expected_in_site_date', 'in_site_date')
        rows = [due_row('test-%d' % record.id, record.name or record.display_name, record.expected_in_site_date,
                        record.in_site_date, today, '預定進場', '實際進場') for record in records]
        return self._cy_tl_cut(rows), total

    # ── 驗收與保固（只給監造方）────────────────────────────────────────────
    def _cy_tl_acceptance(self, today, readable):
        rows, total = [], 0
        for name, text in ((PRELIMINARY_MODEL, '初驗'), (FINAL_MODEL, '正驗')):
            if name not in readable:
                continue
            Model = self.env[name]
            base = [('project_id', '=', self.id), ('state', '!=', ACCEPTANCE_CANCELLED)]
            total += Model.search_count(base)
            for record in Model.search(base, order='acceptance_date desc, id desc', limit=LANE_ROW_LIMIT):
                held = record.state not in ACCEPTANCE_NOT_HELD_STATES
                bars, markers, parts = [], [], []
                if record.scheduled_date:
                    markers.append(marker('scheduled', record.scheduled_date, KIND_PLANNED, '預定%s' % text,
                                          [['預定%s日' % text, fmt(record.scheduled_date)]]))
                    parts.append('預定 %s' % fmt(record.scheduled_date))
                if held and record.acceptance_date:
                    markers.append(marker('held', record.acceptance_date, KIND_GOOD, text,
                                          [['%s日期' % text, fmt(record.acceptance_date)]]))
                    parts.append('%s %s' % (text, fmt(record.acceptance_date)))
                if name == FINAL_MODEL and record.warranty_start_date and record.warranty_end_date \
                        and record.warranty_start_date <= record.warranty_end_date:
                    bars.append(bar('warranty', record.warranty_start_date, record.warranty_end_date, KIND_NEUTRAL, '保固', [
                        ['保固起始', fmt(record.warranty_start_date)], ['保固截止', fmt(record.warranty_end_date)]]))
                    parts.append('保固 %s～%s' % (fmt(record.warranty_start_date), fmt(record.warranty_end_date)))
                rows.append(row('%s-%d' % (name, record.id), '%s：%s' % (text, record.name or record.display_name),
                                '｜'.join(parts), {'text': self._cy_tl_state_label(record), 'tone': TONE_NEUTRAL},
                                1, bars, markers))
        return rows[:LANE_ROW_LIMIT], total

    # ── 行事曆 ──────────────────────────────────────────────────────────
    def _cy_tl_calendar(self, today, readable):
        Event = self.env[CALENDAR_MODEL]
        base = [('project_id', '=', self.id), ('state', '!=', CALENDAR_CANCELLED)]
        total = Event.search_count(base)
        types = dict(Event._fields['event_type']._description_selection(self.env))
        rows = []
        for event in Event.search(base, order='start desc, id desc', limit=LANE_ROW_LIMIT):
            # 資料庫存的是 UTC：換成台灣日期再畫，不然傍晚以後的事項會畫在前一天
            first = to_local_date(event.start)
            last = to_local_date(event.stop) if event.stop else first
            last = max(first, last)
            kind = KIND_GOOD if event.state == CALENDAR_DONE else KIND_PLANNED
            span = fmt(first) if first == last else '%s～%s' % (fmt(first), fmt(last))
            lines = [['類型', types.get(event.event_type) or ''], ['日期', span]]
            rows.append(row('event-%d' % event.id, event.name, span,
                            {'text': types.get(event.event_type) or '', 'tone': TONE_NEUTRAL}, 1,
                            [bar('event', first, last, kind, event.name, lines)]))
        return rows, total

    @staticmethod
    def _cy_tl_cut(rows):
        """多個模型合成一條泳道時再挑一次：還沒辦完、逾期的排前面，總共不超過上限。"""
        order = {TONE_CRITICAL: 0, TONE_NEUTRAL: 1, TONE_WARNING: 2, TONE_GOOD: 3}
        ranked = sorted(rows, key=lambda item: order.get((item['badge'] or {}).get('tone'), 1))
        return ranked[:LANE_ROW_LIMIT]
