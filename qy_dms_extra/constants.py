# Copyright 2026 QYTech
# License LGPL-3.0 or later (http://www.gnu.org/licenses/lgpl.html).
"""文件補強模組用到的具名常數。"""

# --- 垃圾桶 ---
PARAM_TRASH_DAYS = 'qy_dms_extra.trash_days'      # 系統參數：垃圾桶保留天數
TRASH_DEFAULT_DAYS = 30                           # 預設保留天數
TRASH_MIN_DAYS = 1                                # 至少 1 天，避免設成 0 或負數把垃圾桶變成立即清除
TRASH_MAX_DAYS = 3650                             # 上限 10 年，擋掉誤填的極大值
TRASH_FIELDS = ('qy_trashed_date', 'qy_trashed_by_id', 'qy_trash_batch')   # 只有流程可以寫的欄位
TRASH_MODELS = ('dms.file', 'dms.directory')      # 有垃圾桶的模型
TRASH_LIST_ACTIONS = {                            # 丟垃圾桶／永久刪除之後要回到的垃圾桶清單
    'dms.file': 'qy_dms_extra.qy_dms_file_trash_action',
    'dms.directory': 'qy_dms_extra.qy_dms_directory_trash_action',
}

# --- 請求文件 ---
REQUEST_STATE_PENDING = 'pending'
REQUEST_STATE_DONE = 'done'
REQUEST_STATE_CANCEL = 'cancel'
REQUEST_STATES = [
    (REQUEST_STATE_PENDING, '等待上傳'),
    (REQUEST_STATE_DONE, '已上傳'),
    (REQUEST_STATE_CANCEL, '已取消'),
]
REQUEST_PROTECTED_FIELDS = (
    'state', 'file_id', 'file_name', 'done_date', 'requester_id',
    'access_token', 'token_expiry', 'upload_attempts',      # 對外上傳連結的狀態：只有流程可以寫
)
ACTIVITY_TYPE_XMLID = 'mail.mail_activity_data_todo'

# --- 附件自動歸檔 ---
# 這些模型的附件不納入自動歸檔（避免文件模組自己的附件再被複製、造成無限循環）
ATTACHMENT_RULE_FORBIDDEN_PREFIXES = ('dms.', 'ir.', 'qy.dms.')
LOG_PREFIX = 'qy_dms_extra'

# --- 對外部聯絡人請求文件（公開上傳連結）---
EXTERNAL_TOKEN_BYTES = 32                          # secrets.token_urlsafe(32) 產生 43 個字元
EXTERNAL_TOKEN_LENGTH = 43
EXTERNAL_TOKEN_REGEX = r'[A-Za-z0-9_-]{%d}' % EXTERNAL_TOKEN_LENGTH   # 先驗字元集與長度，再查資料庫
EXTERNAL_LINK_DAYS = 14                            # 連結產生後有效天數
EXTERNAL_MAX_FAILED_UPLOADS = 10                   # 同一個連結被拒絕的上傳次數上限，超過就撤銷連結
EXTERNAL_URL_PATH = '/qy/dms/request/'
EXTERNAL_MAIL_TEMPLATE = 'qy_dms_extra.mail_template_external_request'
BYTES_PER_MB = 1024 * 1024
PARAM_DMS_MAX_MB = 'dms.binary_max_size'           # 文件模組的檔案大小上限（MB）
PARAM_DMS_FORBIDDEN_EXT = 'dms.forbidden_extensions'   # 文件模組的禁止副檔名（逗號分隔）
DMS_MAX_MB_DEFAULT = 25                            # 文件模組沒設定時的預設值（與 dms 一致）
PUBLIC_UPLOAD_ROUTE_MAX_BYTES = 100 * BYTES_PER_MB  # 公開上傳路由的請求大小硬上限（含 dms 設定較大時）
PUBLIC_UPLOAD_OVERHEAD_BYTES = BYTES_PER_MB        # 表單欄位與分隔線的額外空間
# 公開上傳另外擋掉的副檔名（網頁、腳本、可執行檔：被內部同事點開時會執行）
PUBLIC_UPLOAD_BLOCKED_EXTENSIONS = frozenset({
    'html', 'htm', 'xhtml', 'svg', 'js', 'mjs', 'exe', 'bat', 'cmd', 'com', 'msi', 'scr', 'sh', 'php',
    'jar', 'vbs', 'ps1', 'dll', 'apk',
})
# 偵測內容像網頁／XML 的類型（沿用核心 ir.attachment 的判斷）；Office 檔案是 XML 壓縮包，例外放行
XML_LIKE_MIME_HINTS = ('ht', 'xml')
OFFICE_XML_MIME_PREFIX = 'application/vnd.openxmlformats'
UPLOAD_NAME_MAX_LENGTH = 255
UPLOAD_NAME_BAD_CHARS = r'[<>:"|?*]'
UPLOAD_NAME_DEFAULT = '上傳檔案'
# 公開路由的基本限流（單一程序內、依來源位址）：視窗內被拒絕（錯誤連結）次數上限
THROTTLE_WINDOW_SECONDS = 60
THROTTLE_MAX_MISSES = 20
THROTTLE_MAX_KEYS = 10000

# --- 檔案動作（星號、捷徑、網址、版本、拆 PDF、搬移、內部存取）---
URL_ALLOWED_PREFIXES = ('http://', 'https://')     # 加入網址只收這兩種開頭；其餘協定（例如 javascript:）一律擋
URL_MAX_LENGTH = 2048
URL_DEFAULT_NAME = '網址'
SHORTCUT_NAME_PREFIX = '捷徑 - '
PDF_MIMETYPE = 'application/pdf'
PDF_MAX_PAGES = 500                                # 一份 PDF 最多拆幾頁；超過就拒絕，避免一次產生上千個檔
ACCESS_NONE = 'none'
ACCESS_VIEW = 'view'
ACCESS_EDIT = 'edit'
ACCESS_LEVELS = [(ACCESS_NONE, '無'), (ACCESS_VIEW, '檢視'), (ACCESS_EDIT, '編輯')]
INTERNAL_GROUP_XMLID = 'base.group_user'           # 「內部使用者」＝Odoo 的內部使用者群組
PARAM_TRASH_AUTO_PURGE_OFF = 'qy_dms_extra.trash_auto_purge_off'   # 系統參數：有值＝暫停垃圾桶自動清除
ACTIVITY_DEFAULT_DAYS = 5                          # 資料夾「新檔自動排活動」預設幾天後到期
ACTIVITY_MAX_DAYS = 3650
PANEL_FIELDS = ('name', 'directory_id', 'qy_owner_id', 'qy_partner_id', 'tag_ids', 'res_model', 'res_id',
                'human_size', 'mimetype', 'qy_url', 'is_locked', 'qy_starred')

# --- 直接上傳（不必先選資料夾）---
INBOX_NAME = '未分類'                              # 沒選資料夾時檔案放這裡
INBOX_STORAGE_NAME = '檔案儲存區'                  # 收件資料夾用的儲存區：存在 filestore，不塞進資料庫
# 內部上傳的預設上限（MB）。檔案切段送，不受 Cloudflare 一次請求 100 MB 的限制；再放大要先想好 NAS 空間與每日備份。
# 對外公開的上傳連結不跟著放大，仍用 DMS_MAX_MB_DEFAULT。
INTERNAL_MAX_MB_DEFAULT = 2000
INTERNAL_MAX_MB_CEILING = 2047                     # 附件的大小欄位是 32 位元整數，2 GB 以上存不進去
UPLOAD_DIR = 'qy_dms_upload'                       # 還沒傳完的檔案放在 data_dir 底下這個資料夾
UPLOAD_TOKEN_REGEX = r'[0-9a-f]{32}'
DIGEST_SUFFIX = '.sha1'                            # 暫存檔旁邊記每一段指紋的檔案
UPLOAD_STALE_SECONDS = 24 * 3600                   # 傳到一半沒傳完的，一天後清掉
UPLOAD_MIN_FREE_BYTES = 5 * 1024 * BYTES_PER_MB    # 收完之後硬碟至少要剩這麼多，不夠就不收
UPLOAD_IN_MEMORY_MAX_BYTES = 20 * BYTES_PER_MB     # 不超過這個大小照原本的方式建檔；更大的直接接進 filestore
HASH_BLOCK_BYTES = BYTES_PER_MB
PARSE_MAX_BYTES = 100 * BYTES_PER_MB               # 要整個讀進記憶體才能做的事（縮圖、拆 PDF），超過這個大小就不做
MIME_HEAD_BYTES = 8192
THUMBNAIL_SIZE = (1920, 1920)
THUMBNAIL_MAX_PIXELS = 50_000_000                  # 超過這個像素數、又不能縮著解碼的圖不做縮圖，免得吃光記憶體
