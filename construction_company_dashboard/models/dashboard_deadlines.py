# -*- coding: utf-8 -*-
"""公司儀表板總覽頁的三個區塊：期限待辦、近期行事曆、每月估驗（淞源 2026-11-10 會議 C5、C7）。

會議記錄第七節 C5：主管儀表板缺「契約期限待辦清單」和「每月請款追蹤」。
老闆：待辦要依期限排序，先試試看感覺；快到期還沒安排就在主管的控台亮燈。

* get_dash_deadline_items()：期限待辦清單與各燈號件數。清單本身由 construction_portal 的
  project.project._cy_deadline_data() 產生（手機首頁與每日提醒讀同一份），這裡只加上
  「帳號整個被預設拒絕」的處理；燈號的兩個天數讀目前公司的設定（res.company._cy_deadline_days）。
* get_dash_monthly_estimates()：最近幾個月每月的估驗期數與金額（不含草稿，與卡片「本月估驗」同一個定義）。
  資料來源用估驗（payment.estimate）：dev 上請款單（payment.claim）是 0 筆、估驗 107 筆，現場實際在用的是估驗。
* get_dash_week_calendar()：今天起 7 天內的行事曆待辦事項（含還沒完成的過期事項）。行事曆在選裝模組
  construction_office；沒裝就回 installed=False，前端整塊不顯示。清單由那邊的 _office_upcoming() 產生
  （手機行事曆頁的「7 天內」是同一個條件）。
* get_dash_todo_news()：「待辦與重要訊息」（總覽第一頁、單一工程頁共用；淞源 2026-11-26 會議記錄 2.11：公司負責人
  要看「這個案子還有什麼待辦的事項」「有公文進來、有比較重要的訊息」；小缺失「他們自己會改善」「很占位置」）。
  待辦＝期限待辦扣掉缺失改善；重要訊息＝近期行事曆（送件期限已經在待辦，不重複列）＋最近收到的公文。
  三部分各自回狀態：其中一塊讀不到，另外兩塊照常。
* 都以看的人自己的權限算（不 sudo）；讀不到 → status=no_access，不補算、不顯示 0（合約 §1-8）。
* 四支方法要列在 models/method_gate.py 的 DASHBOARD_METHODS。
"""
import logging
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError

from odoo.addons.construction_supervision_base.utils.local_date import local_today

from .project_dashboard import (
    BLOCKED_MESSAGES, ESTIMATE_AMOUNT_FIELD, ESTIMATE_EXCLUDED_STATES, STATUS_ERROR, STATUS_MESSAGES,
    STATUS_NO_ACCESS, STATUS_OK, _month_bounds,
)

_logger = logging.getLogger(__name__)

ESTIMATE_MODEL = 'payment.estimate'
CALENDAR_MODEL = 'construction.calendar.event'      # construction_office（選裝）
DEADLINE_LIST_LIMIT = 30            # 總覽頁的期限待辦最多列幾筆（件數另外給全部）
MONTHLY_ESTIMATE_MONTHS = 12        # 每月估驗看最近幾個月（含本月）
MONTH_KEY_FORMAT = '%Y-%m'
OFFICIAL_DOC_MODEL = 'construction.official.doc'    # construction_office（選裝）
# 「待辦與重要訊息」不列的期限來源（construction_portal 的 DEADLINE_SOURCES key）：缺失改善。
# 淞源 2026-11-26：那是現場的人要看的，公司負責人不在這裡看；逾期缺失的件數另有大數字
TODO_EXCLUDED_SOURCES = ('defect_general', 'defect_reservation')
TODO_LIST_LIMIT = 8                 # 待辦最多列幾筆（件數另外給全部）
NEWS_EVENT_LIMIT = 6                # 重要訊息：近期行事曆最多列幾件
NEWS_DOC_LIMIT = 6                  # 重要訊息：最近收文最多列幾件
CALENDAR_DEADLINE_TYPE = 'deadline'  # 行事曆的「送件期限」已列在待辦，重要訊息不重複列


class ProjectProjectDashDeadlines(models.Model):
    _inherit = 'project.project'

    @api.model
    def get_dash_deadline_items(self):
        """期限待辦（看得到的全部工程）。

        回傳 {'status', 'message', 'today', 'items', 'counts', 'denied', 'site_days', 'manager_days'}；
        items／counts 的格式見 construction_portal 的 _cy_deadline_data。
        """
        result = {'status': STATUS_OK, 'message': False, 'today': local_today().isoformat(), 'items': [],
                  'counts': None, 'denied': [], 'site_days': None, 'manager_days': None}
        blocked = self._dash_blocked_reason()
        if blocked:
            result.update(status=STATUS_NO_ACCESS, message=BLOCKED_MESSAGES[blocked])
            return result
        try:
            # 燈號的兩個天數讀目前公司的設定（公司表單「工程監造」頁；淞源 C8）
            site_days, manager_days = self.env.company._cy_deadline_days()
            result.update(self._cy_deadline_data(limit=DEADLINE_LIST_LIMIT, site_days=site_days,
                                                 manager_days=manager_days))
        except AccessError:
            result.update(status=STATUS_NO_ACCESS, message=STATUS_MESSAGES[STATUS_NO_ACCESS])
        except Exception:
            _logger.exception('公司儀表板期限待辦計算失敗')
            result.update(status=STATUS_ERROR, message=STATUS_MESSAGES[STATUS_ERROR])
        return result

    @api.model
    def get_dash_week_calendar(self):
        """近期行事曆（看得到的事項）。

        回傳 {'status', 'message', 'installed', 'today', 'days', 'count', 'items'}；
        items 的格式見 construction_office 的 construction.calendar.event._office_upcoming。
        """
        result = {'status': STATUS_OK, 'message': False, 'installed': CALENDAR_MODEL in self.env,
                  'today': local_today().isoformat(), 'days': None, 'count': None, 'items': []}
        if not result['installed']:
            return result
        blocked = self._dash_blocked_reason()
        if blocked:
            result.update(status=STATUS_NO_ACCESS, message=BLOCKED_MESSAGES[blocked])
            return result
        try:
            Event = self.env[CALENDAR_MODEL]
            Event.check_access('read')
            result.update(Event._office_upcoming())
        except AccessError:
            result.update(status=STATUS_NO_ACCESS, message=STATUS_MESSAGES[STATUS_NO_ACCESS])
        except Exception:
            _logger.exception('公司儀表板近期行事曆讀取失敗')
            result.update(status=STATUS_ERROR, message=STATUS_MESSAGES[STATUS_ERROR])
        return result

    # ── 待辦與重要訊息（淞源 2026-11-26 記錄 2.11）───────────────────────────
    @api.model
    def get_dash_todo_news(self, project_id=False):
        """待辦與重要訊息。project_id 有給＝只看那個工程（單一工程頁）；沒給＝看得到的全部（總覽第一頁）。

        回傳 {'status', 'message', 'today', 'project_id', 'todo', 'events', 'docs'}；後三個各自帶 'status'／'message'：
        * todo：同 _cy_deadline_data 的 items／counts／denied／site_days／manager_days，但不含缺失改善；
        * events：同 _office_upcoming（不含送件期限），多一個 'installed'；
        * docs：同 _office_recent_incoming，多一個 'installed'。
        工程讀不到（別家的工程、不存在）→ 整個回 no_access，三部分都是 None（不拿空清單冒充「沒有待辦」）。
        """
        result = {'status': STATUS_OK, 'message': False, 'today': local_today().isoformat(),
                  'project_id': False, 'todo': None, 'events': None, 'docs': None}
        blocked = self._dash_blocked_reason()
        if blocked:
            result.update(status=STATUS_NO_ACCESS, message=BLOCKED_MESSAGES[blocked])
            return result
        project = self.browse()
        if project_id:
            try:
                project = self.browse(int(project_id)).exists()
                if not project:
                    raise AccessError(STATUS_MESSAGES[STATUS_NO_ACCESS])
                project.check_access('read')
            except AccessError:
                result.update(status=STATUS_NO_ACCESS, message=STATUS_MESSAGES[STATUS_NO_ACCESS])
                return result
            except (TypeError, ValueError):
                result.update(status=STATUS_ERROR, message=STATUS_MESSAGES[STATUS_ERROR])
                return result
            result['project_id'] = project.id
        result['todo'] = self._dash_todo_news_part('待辦', lambda: self._dash_todo_part(project))
        result['events'] = self._dash_todo_news_part('行事曆', lambda: self._dash_news_events_part(project))
        result['docs'] = self._dash_todo_news_part('最近收文', lambda: self._dash_news_docs_part(project))
        return result

    @api.model
    def _dash_todo_news_part(self, name, compute):
        """算其中一塊；讀不到與出錯分開報（合約 §1-8），不影響另外兩塊。"""
        try:
            # savepoint：這一塊的 SQL 錯誤不能弄壞整個交易，另外兩塊還要照常讀
            with self.env.cr.savepoint():
                return dict(compute(), status=STATUS_OK, message=False)
        except AccessError:
            return {'status': STATUS_NO_ACCESS, 'message': STATUS_MESSAGES[STATUS_NO_ACCESS]}
        except Exception:
            _logger.exception('公司儀表板「待辦與重要訊息」的%s讀取失敗', name)
            return {'status': STATUS_ERROR, 'message': STATUS_MESSAGES[STATUS_ERROR]}

    @api.model
    def _dash_todo_part(self, project):
        """期限待辦扣掉缺失改善；project 是空的＝看得到的全部（含沒掛工程的）。"""
        site_days, manager_days = self.env.company._cy_deadline_days()
        return self._cy_deadline_data(
            projects=project or None, limit=TODO_LIST_LIMIT, site_days=site_days, manager_days=manager_days,
            exclude_sources=TODO_EXCLUDED_SOURCES)

    @api.model
    def _dash_news_project_domain(self, project):
        return [('project_id', '=', project.id)] if project else []

    @api.model
    def _dash_news_events_part(self, project):
        """近期行事曆（會議、會勘、其他）；送件期限已列在待辦，不重複列。沒裝行事曆模組 → installed=False。"""
        if CALENDAR_MODEL not in self.env:
            return {'installed': False, 'days': None, 'count': 0, 'items': []}
        Event = self.env[CALENDAR_MODEL]
        Event.check_access('read')
        extra = [('event_type', '!=', CALENDAR_DEADLINE_TYPE)] + self._dash_news_project_domain(project)
        return dict(Event._office_upcoming(limit=NEWS_EVENT_LIMIT, extra_domain=extra), installed=True)

    @api.model
    def _dash_news_docs_part(self, project):
        """最近收到的公文。沒裝公文模組 → installed=False。"""
        if OFFICIAL_DOC_MODEL not in self.env:
            return {'installed': False, 'days': None, 'count': 0, 'items': []}
        Doc = self.env[OFFICIAL_DOC_MODEL]
        Doc.check_access('read')
        return dict(Doc._office_recent_incoming(
            limit=NEWS_DOC_LIMIT, extra_domain=self._dash_news_project_domain(project)), installed=True)

    @api.model
    def _dash_recent_months(self, today, count):
        """最近 count 個月的 1 日（由舊到新，最後一個是本月）。"""
        months = [today.replace(day=1)]
        while len(months) < count:
            months.append((months[-1] - timedelta(days=1)).replace(day=1))
        return list(reversed(months))

    @api.model
    def get_dash_monthly_estimates(self):
        """最近 MONTHLY_ESTIMATE_MONTHS 個月每月的估驗（不含草稿）：期數與金額。

        回傳 {'status', 'message', 'months': [{'month': 'YYYY-MM', 'count', 'amount'}], 'total_count',
              'total_amount', 'max_amount'（畫橫條用）, 'date_from', 'date_to'}
        """
        today = local_today()
        months = self._dash_recent_months(today, MONTHLY_ESTIMATE_MONTHS)
        # 本月算到月底（估驗日期可以先填這個月稍後的日子）：這樣最後一列和卡片「本月估驗」是同一個數字
        _month_start, month_end = _month_bounds(today)
        result = {'status': STATUS_OK, 'message': False, 'months': [], 'total_count': None, 'total_amount': None,
                  'max_amount': None, 'date_from': fields.Date.to_string(months[0]),
                  'date_to': fields.Date.to_string(month_end)}
        blocked = self._dash_blocked_reason()
        if blocked:
            result.update(status=STATUS_NO_ACCESS, message=BLOCKED_MESSAGES[blocked])
            return result
        try:
            if not self._dash_group_readable('estimate'):
                raise AccessError(STATUS_MESSAGES[STATUS_NO_ACCESS])
            Estimate = self.env[ESTIMATE_MODEL].with_context(active_test=False)
            Estimate.check_access('read')
            domain = self.browse()._dash_scope(ESTIMATE_MODEL) + [
                ('estimate_date', '>=', months[0]), ('estimate_date', '<=', month_end),
                ('state', 'not in', ESTIMATE_EXCLUDED_STATES)]
            groups = Estimate._read_group(domain, ['estimate_date:month'], ['__count', f'{ESTIMATE_AMOUNT_FIELD}:sum'])
            by_month = {fields.Date.to_date(month): (count, amount or 0.0) for month, count, amount in groups if month}
            rows = [{'month': month.strftime(MONTH_KEY_FORMAT),
                     'count': by_month.get(month, (0, 0.0))[0],
                     'amount': by_month.get(month, (0, 0.0))[1]} for month in months]
            result.update(months=rows,
                          total_count=sum(row['count'] for row in rows),
                          total_amount=sum(row['amount'] for row in rows),
                          max_amount=max(row['amount'] for row in rows))
        except AccessError:
            result.update(status=STATUS_NO_ACCESS, message=STATUS_MESSAGES[STATUS_NO_ACCESS])
        except Exception:
            _logger.exception('公司儀表板每月估驗計算失敗')
            result.update(status=STATUS_ERROR, message=STATUS_MESSAGES[STATUS_ERROR])
        return result
