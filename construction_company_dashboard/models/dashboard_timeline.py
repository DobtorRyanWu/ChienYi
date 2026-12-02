# -*- coding: utf-8 -*-
"""單一工程頁的「時程」卡片（甘特圖第二段，使用者 2026-12-01：把甘特圖加進工程管理系統）。

資料彙整在 construction_portal 的 project.project._cy_timeline_data（後台這一頁與手機前台共用一份）；
這裡只做後台的入口：帳號被預設拒絕就不算、工程讀不到就回無權限，其餘照看的人的權限讀（不 sudo）。
"""
import logging

from odoo import api, models
from odoo.exceptions import AccessError

from odoo.addons.construction_supervision_base.utils.local_date import local_today

from .project_dashboard import BLOCKED_MESSAGES, STATUS_ERROR, STATUS_MESSAGES, STATUS_NO_ACCESS, STATUS_OK

_logger = logging.getLogger(__name__)


class ProjectProjectDashTimeline(models.Model):
    _inherit = 'project.project'

    @api.model
    def get_dash_project_timeline(self, project_id):
        """單一工程的時程圖資料。

        回傳 {'status', 'message', 'today', 'project', 'lanes'}；project、lanes 的格式見 _cy_timeline_data。
        工程讀不到（別家的工程、不存在）→ status no_access、lanes 是 None（不拿空清單冒充「沒有時程」）。
        """
        result = {'status': STATUS_OK, 'message': False, 'today': local_today().isoformat(),
                  'project': None, 'lanes': None}
        blocked = self._dash_blocked_reason()
        if blocked:
            result.update(status=STATUS_NO_ACCESS, message=BLOCKED_MESSAGES[blocked])
            return result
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
        try:
            result.update(project._cy_timeline_data())
        except Exception:
            _logger.exception('公司儀表板單一工程頁的時程讀取失敗（工程 %s）', project.id)
            result.update(status=STATUS_ERROR, message=STATUS_MESSAGES[STATUS_ERROR])
        return result
