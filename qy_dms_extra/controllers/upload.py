# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
"""內部使用者上傳檔案：切段送、全部送完再建檔；沒帶資料夾就放進收件資料夾。"""
import logging
import os
import unicodedata

import psycopg2

from odoo import http
from odoo.exceptions import AccessError, UserError
from odoo.http import request

from ..constants import LOG_PREFIX

_logger = logging.getLogger(__name__)


class QyDmsUpload(http.Controller):

    @http.route('/qy/dms/upload/chunk', type='http', auth='user', methods=['POST'], readonly=False)
    def upload_chunk(self, token='', offset='0', total='0', ufile=None, **kwargs):
        def receive():
            File = request.env['dms.file']
            File.check_access('create')
            if ufile is None or not hasattr(ufile, 'stream'):
                raise UserError(request.env._('請選擇要上傳的檔案。'))
            return {'received': File._qy_append_chunk(token, int(offset), int(total), ufile.stream)}
        return self._answer(receive)

    @http.route('/qy/dms/upload/finish', type='http', auth='user', methods=['POST'], readonly=False)
    def upload_finish(self, token='', name='', total='0', directory_id='', **kwargs):
        def finish():
            env = request.env
            File = env['dms.file']
            File.check_access('create')             # 不能新增檔案的人，不該觸發建立收件資料夾
            # Mac 送來的中文、注音檔名是拆開的寫法，合起來才搜得到、也才比得出同名
            filename = unicodedata.normalize('NFC', os.path.basename(name)) or env._('未命名')

            def get_directory():
                if directory_id.isdigit():
                    return env['dms.directory'].browse(int(directory_id))
                return env.company._qy_dms_get_inbox()

            record = File._qy_create_from_part(token, filename, int(total), get_directory)
            if record is None:
                return {'pending': True}            # 前一次送出的還在處理，過一會再來問
            return {'id': record.id, 'name': record.name, 'directory': record.sudo().directory_id.name}
        return self._answer(finish)

    def _answer(self, method):
        """執行並回 JSON；使用者看得懂的錯誤原樣回，其他的只記 log。"""
        env = request.env
        try:
            with env.cr.savepoint():
                result = method()
        except psycopg2.OperationalError:
            raise                                   # 交給 Odoo 重試（同時上傳的序列化衝突）
        except AccessError:
            result = {'error': env._('你沒有在這個資料夾上傳檔案的權限。')}
        except UserError as error:
            result = {'error': error.args[0]}
        except Exception:  # noqa: BLE001 - 回給使用者固定訊息，細節留在 log
            _logger.exception('%s: 上傳失敗', LOG_PREFIX)
            result = {'error': env._('上傳失敗，請再試一次；一直失敗請通知系統管理員。')}
        return request.make_json_response(result)
