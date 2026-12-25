# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
from odoo.addons.dms.controllers.portal import CustomerPortal
from odoo.http import request, route


class QyDmsPortal(CustomerPortal):

    @route()
    def portal_my_dms_file_download(self, dms_file_id, access_token=None, **kw):
        """分享連結下載大檔：直接從硬碟送。現成模組是整個讀進記憶體，而這個網址不用登入就打得到。"""
        record = self._dms_check_access('dms.file', dms_file_id, access_token)
        if record and record._qy_stored_attachment():
            return request.env['ir.binary']._get_stream_from(record, 'content').get_response(
                as_attachment=True)
        return super().portal_my_dms_file_download(dms_file_id, access_token=access_token, **kw)
