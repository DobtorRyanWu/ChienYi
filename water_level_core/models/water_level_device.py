# -*- coding: utf-8 -*-
"""水位監測站主檔。

兩個設計決定，改動前先看這裡：

1. 警戒分級依經濟部水利署河川水位警戒，由輕到重是 三級 → 二級 → 一級
   （三級＝預估 2 小時內到達高灘地；二級＝預估 5 小時內到達計畫洪水位／堤頂；
   一級＝預估 2 小時內到達計畫洪水位／堤頂）。三個門檻都可留空，代表該站沒訂那一級。

2. 「水位等級」(level_state) 是 stored compute，只跟 last_value 與門檻有關，是純函數，
   不會過期。「斷線」(is_offline) 依賴當下時間，**故意不落地**——落地的時間相關狀態
   會出現「資料庫寫著正常、其實三小時沒訊號」的假狀態，且要靠 cron 才救得回來。
"""

import hashlib
import hmac
import json
import logging
import math
import secrets
from datetime import timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from . import demo_synth

_logger = logging.getLogger(__name__)

# 預設斷線判定門檻（分鐘）。平時採樣多為 10 分鐘一筆，取兩個週期多一點當預設。
DEFAULT_OFFLINE_MINUTES = 30

# 上報金鑰長度（bytes，token_urlsafe 會轉成約 1.3 倍長度的字串）
API_KEY_BYTES = 32

# 經緯度合法範圍
LATITUDE_LIMIT = 90.0
LONGITUDE_LIMIT = 180.0

# 設備時鐘與伺服器差多少秒視為異常（斷網期間靠設備 RTC 打時間戳，飄掉就無法舉證）
CLOCK_DRIFT_ALERT_SEC = 60

# 服務等級（對應 DM 的三種等級）
LEVEL_BASIC = 'basic'
LEVEL_ADVANCED = 'advanced'
LEVEL_FLAGSHIP = 'flagship'
# 等級的高低次序，用來判斷「有沒有含某個等級以上的功能」
SERVICE_LEVEL_RANK = {LEVEL_BASIC: 1, LEVEL_ADVANCED: 2, LEVEL_FLAGSHIP: 3}

# === 設備溫度（散熱狀況）===
# 三個門檻的預設值（°C）。取自 Jetson Orin Nano 設備程式設定檔記載的 85／90／95，
# **還沒對實機驗證過**，所以每台都可以在後台改。
DEFAULT_TEMP_WARN_C = 85.0
DEFAULT_TEMP_HOT_C = 90.0
DEFAULT_TEMP_CRITICAL_C = 95.0
# 設備回報的溫度落在這個範圍外就當成壞值丟掉（不寫入、記 log），不要讓一筆 NaN 或 9999 把狀態弄亂
TEMP_VALID_MIN_C = -40.0
TEMP_VALID_MAX_C = 150.0
# 溫度橫條（像汽車水溫計，前台、後台共用同一個位置值 0–100）：
# 「正常」區段從最左端（THERMAL_GAUGE_COLD_C）線性排到 THERMAL_GAUGE_NORMAL_MAX，每 THERMAL_GAUGE_STEP 一格；
# 偏高／過熱／危險各給一個固定位置。刻意不精確：老闆要的是「看得出狀態就好」。
THERMAL_GAUGE_COLD_C = 30.0
THERMAL_GAUGE_STEP = 10
THERMAL_GAUGE_NORMAL_MAX = 60
THERMAL_GAUGE_POS = {'warm': 75, 'hot': 90, 'critical': 100}
# 前台只分三段：後台的「危險」在前台也寫「過熱」
FRONTEND_THERMAL_STATE = {'normal': 'normal', 'warm': 'warm', 'hot': 'hot', 'critical': 'hot'}

# === 抽水機組 ===
# 設備可以回報的抽水機狀態（'unknown' 是我們自己的「還沒回報」，設備不能送）
PUMP_REPORT_STATES = ('running', 'standby', 'fault')
# 一站最多幾台抽水機：設備回報亂掉時不要建出一大堆
MAX_PUMPS_PER_DEVICE = 8

# === 警戒線（由輕到重）===
# 等級判定（_level_state_for）與「距下一級警戒」（_alert_margin_for）共用這兩張表，不各寫一份。
# 高水位：數線上 三級 < 二級 < 一級；低水位：數線上 嚴重缺水 < 低水位警戒 < 低水位注意（約束 _check_alert_levels 保證）。
HIGH_ALERT_LINES = (('lv3', 'level_3'), ('lv2', 'level_2'), ('lv1', 'level_1'))
LOW_ALERT_LINES = (('low3', 'low_level_3'), ('low2', 'low_level_2'), ('low1', 'low_level_1'))
ALERT_LINE_SELECTION = [
    ('lv3', '三級'), ('lv2', '二級'), ('lv1', '一級'),
    ('low3', '低水位注意'), ('low2', '低水位警戒'), ('low1', '嚴重缺水'),
]

# === 總覽「回看」===
# 時段粒度（會進 SQL 的 date_trunc，必須是白名單，不能吃使用者輸入）
TIMELINE_BUCKET_HOUR = 'hour'
TIMELINE_BUCKET_DAY = 'day'
TIMELINE_BUCKET_STEP = {TIMELINE_BUCKET_HOUR: timedelta(hours=1), TIMELINE_BUCKET_DAY: timedelta(days=1)}
TIMELINE_LABEL_FORMAT = {TIMELINE_BUCKET_HOUR: '%m/%d %H:00', TIMELINE_BUCKET_DAY: '%m/%d'}
# 一次最多幾格：前台最長 30 天，以小時算是 720 格；再多就是呼叫端算錯粒度，直接拒絕而不是把瀏覽器塞爆
TIMELINE_MAX_TICKS = 800
EPOCH_MS = 1000


class WaterLevelDevice(models.Model):
    _name = 'water.level.device'
    _description = '水位監測站'
    _inherit = ['mail.thread']
    # 工程模組會覆寫成 'project_id, seq, id'（後台依工程案件分群看）
    _order = 'site_id, seq, id'

    name = fields.Char(string='站名', required=True, tracking=True)
    site_id = fields.Many2one(
        'water.level.site', string='監測場域',
        required=True, ondelete='restrict', index=True, tracking=True)
    seq = fields.Integer(
        string='上下游序', default=10,
        help='數字小的在上游。前台站台列依此排序，看得出水從哪邊來。')
    map_label = fields.Char(
        string='地圖標籤', size=4,
        help='前台地圖上這個站要顯示的短代號（例如 A1）。'
             '留空就顯示「上下游序」——那是數字，對看畫面的人通常沒有意義。'
             '標記圖示只有 26×26 像素，所以最多四個字。')
    active = fields.Boolean(string='啟用', default=True)
    is_demo = fields.Boolean(
        string='示範資料', default=False, copy=False, index=True, tracking=True,
        help='示範資料：這台的讀數不是真實量測值，而是系統依歷史樣本合成的。打勾只是標示，不影響任何排程與稽核——**不要**改用 active=False 當標記，那會讓資料悄悄脫離稽核卻仍留在庫裡。')
    demo_baseline_device_id = fields.Many2one(
        'water.level.device', string='示範基線借用自',
        ondelete='set null', copy=False,
        help='這台沒有自己的歷史時，向哪一台借水文形狀（同一條河的鄰近測站）。'
             '斷面高程差請填在「基準高程」——合成器內部全程使用被借那台的值域，'
             '高程差只在寫入時加一次。留空代表用自己的歷史。')
    demo_profile = fields.Text(
        string='示範資料統計輪廓', copy=False,
        help='JSON：這台歷史序列的 p_zero／sigma／min／max，供示範資料合成器產生擬真讀數。'
             '由匯入腳本算一次寫入，之後不再變動。')

    # === 資料來源（pull 模式）===
    # 設備自己打進來（push）時這兩欄留空；由我們去對方資料庫撈時才需要。
    # 兩種模式並存：同一台設備不會同時用兩種，但整個系統要能同時服務兩種客戶。
    source_id = fields.Many2one(
        'water.level.source', string='資料來源',
        ondelete='restrict', index=True,
        help='留空代表這台設備自己把資料打進來（push）。')
    remote_key = fields.Char(
        string='來源端識別值',
        help='這台設備在對方系統裡的識別值，對應來源設定的「關鍵字：設備」。')

    device_uid = fields.Char(
        string='設備碼', required=True, index=True, copy=False, tracking=True,
        help='機器上報時放在 X-Device-Uid 標頭的識別碼，全庫唯一。')

    # === 位置 ===
    latitude = fields.Float(string='緯度', digits=(10, 7))
    longitude = fields.Float(string='經度', digits=(10, 7))

    # === 水位換算與警戒 ===
    datum_elevation = fields.Float(
        string='基準高程(m)', digits=(10, 3),
        help='感測器量到的是壓力或距離，不是絕對高程。上報值加上本欄才是水位高程。')
    alert_direction = fields.Selection(
        [('high', '高水位（漲水危險）'),
         ('low', '低水位（缺水危險）'),
         ('both', '高低都要')],
        string='警戒方向', default='high', required=True,
        help='工程河川看漲水、社區蓄水池看缺水。預設 high，工程端行為與 v1 相同。')

    # 高水位三級（經濟部水利署河川水位警戒，數字越小越嚴重）
    level_3 = fields.Float(string='三級警戒水位(m)', digits=(10, 3))
    level_2 = fields.Float(string='二級警戒水位(m)', digits=(10, 3))
    level_1 = fields.Float(string='一級警戒水位(m)', digits=(10, 3))

    # 低水位三級（缺水，數字越小越嚴重：low_1 最低最嚴重）
    low_level_3 = fields.Float(string='低水位注意(m)', digits=(10, 3))
    low_level_2 = fields.Float(string='低水位警戒(m)', digits=(10, 3))
    low_level_1 = fields.Float(string='嚴重缺水水位(m)', digits=(10, 3))

    expected_interval_min = fields.Integer(
        string='期望取樣間隔(分鐘)', default=1,
        help='這台設備多久應該有一筆。來源沒有流水號時，缺號偵測靠這把尺——'
             '沉默超過這個間隔的數倍就視為缺口。DM 對社區客戶的規格是每分鐘一筆。')

    offline_after_min = fields.Integer(
        string='斷線判定(分鐘)', default=DEFAULT_OFFLINE_MINUTES,
        help='超過這個時間沒收到新資料就視為斷線。')

    # === 最新狀態 ===
    last_value = fields.Float(string='最新水位(m)', digits=(10, 3), readonly=True)
    last_seen = fields.Datetime(string='最後上報時間', readonly=True, index=True)

    level_state = fields.Selection(
        [('normal', '正常'),
         ('low3', '低水位注意'),
         ('low2', '低水位警戒'),
         ('low1', '嚴重缺水'),
         ('lv3', '三級警戒'),
         ('lv2', '二級警戒'),
         ('lv1', '一級警戒')],
        string='水位等級', default='normal',
        compute='_compute_level_state', store=True, tracking=True)
    is_offline = fields.Boolean(
        string='斷線', compute='_compute_is_offline',
        help='依最後上報時間與斷線判定門檻即時計算，不落地。')

    # === 服務等級（DM 三種等級，一台一個價，所以放在設備不放場域）===
    service_level = fields.Selection(
        [(LEVEL_BASIC, '基本｜合規記錄'),
         (LEVEL_ADVANCED, '進階｜事件保全'),
         (LEVEL_FLAGSHIP, '旗艦｜即時告警與韌性')],
        string='服務等級', default=LEVEL_BASIC, required=True, tracking=True)

    # ⚠️ 這三個是**商業開關，不是安全邊界**。不得拿它們去省掉完整性檢查——
    #    客戶沒買進階不代表可以讓他的資料被竄改而不留痕跡。
    feature_event_capture = fields.Boolean(
        string='含事件保全', compute='_compute_features')
    feature_hash_chain = fields.Boolean(
        string='含雜湊鏈驗證', compute='_compute_features')
    feature_realtime_alert = fields.Boolean(
        string='含即時告警', compute='_compute_features')

    # === 序號與雜湊鏈游標（明細在 reading，這裡只放鏈尾，省得每次查表）===
    last_seq_no = fields.Integer(string='最後序號', readonly=True, copy=False)
    last_chain_hash = fields.Char(string='鏈尾雜湊', readonly=True, copy=False)
    chain_verified_seq = fields.Integer(
        string='已驗證到序號', readonly=True, copy=False,
        help='雜湊鏈驗證的進度游標。每日 cron 只驗這之後的增量。')
    chain_hash_origin = fields.Selection(
        [('device', '設備端計算'),
         ('server', '伺服器代算')],
        string='雜湊來源', default='device',
        help='伺服器代算的鏈只證明資料庫內部一致，不能證明來源未被竄改。報表必須誠實標示。')

    # === 現場韌性狀態（旗艦等級的賣點，由設備隨上報帶回來）===
    power_source = fields.Selection(
        [('mains', '市電'), ('ups', '不斷電系統'), ('battery', '電池')],
        string='電源', readonly=True)
    on_backup_power = fields.Boolean(string='使用備援電力', readonly=True)
    battery_percent = fields.Float(string='電池電量(%)', digits=(5, 1), readonly=True)
    comm_type = fields.Char(string='通訊方式', readonly=True)
    comm_path = fields.Selection(
        [('primary', '主線路'), ('backup', '備援線路')],
        string='目前線路', readonly=True)
    signal_dbm = fields.Integer(string='訊號強度(dBm)', readonly=True)
    firmware_version = fields.Char(string='韌體版本', readonly=True)
    model_version = fields.Char(string='辨識模型版本', readonly=True)
    firmware_target_version = fields.Char(
        string='指定韌體版本',
        help='宣告式更新：Odoo 只宣告要哪一版，設備自己去取。Odoo 不存也不推二進位。')
    model_target_version = fields.Char(string='指定模型版本')
    local_buffer_count = fields.Integer(
        string='設備本地待送筆數', readonly=True,
        help='斷網期間堆在設備上還沒送出來的筆數。')
    clock_drift_sec = fields.Float(
        string='時鐘偏移(秒)', digits=(10, 1), readonly=True)
    last_health_ts = fields.Datetime(string='最後健康回報', readonly=True)

    # === 設備溫度（散熱狀況，由設備隨上報帶回來）===
    # 度數與門檻只給內部使用者：前台只看得到狀態區段與橫條位置（thermal_state、thermal_gauge_pos）。
    device_temp_c = fields.Float(
        string='設備溫度(°C)', digits=(5, 1), readonly=True, groups='base.group_user',
        help='設備自己量到的機體溫度，用來看散熱狀況。前台不顯示度數，只顯示正常／偏高／過熱。')
    temp_reported_at = fields.Datetime(string='溫度回報時間', readonly=True)
    temp_warn_c = fields.Float(
        string='溫度偏高門檻(°C)', digits=(5, 1), default=DEFAULT_TEMP_WARN_C,
        groups='base.group_user')
    temp_hot_c = fields.Float(
        string='溫度過熱門檻(°C)', digits=(5, 1), default=DEFAULT_TEMP_HOT_C,
        groups='base.group_user')
    temp_critical_c = fields.Float(
        string='溫度危險門檻(°C)', digits=(5, 1), default=DEFAULT_TEMP_CRITICAL_C,
        groups='base.group_user')
    thermal_state = fields.Selection(
        [('unknown', '未回報'),
         ('normal', '正常'),
         ('warm', '偏高'),
         ('hot', '過熱'),
         ('critical', '危險')],
        string='溫度狀態', default='unknown',
        compute='_compute_thermal', store=True,
        help='只跟回報的溫度與三個門檻有關，是純函數。設備斷線時畫面另外顯示「未回報」。')
    thermal_gauge_pos = fields.Integer(
        string='溫度橫條位置', compute='_compute_thermal', store=True,
        help='0–100，給溫度橫條的指標用。刻意只有幾個粗略位置，不能反推度數。')

    # === 水位控制（抽水機啟停）===
    # 這兩個值是「設備那邊的設定」留在這裡的一份，用來畫線；改它**不會**送指令給設備。
    pump_start_level = fields.Float(
        string='抽水機啟動水位(m)', digits=(10, 3),
        help='水位到這裡抽水機啟動。與警戒水位同一個基準（水位高程）。'
             '只是記錄與顯示用，改這個值不會送指令到設備。')
    pump_stop_level = fields.Float(
        string='抽水機停止水位(m)', digits=(10, 3),
        help='水位到這裡抽水機停止。啟動高於停止＝排水；啟動低於停止＝補水。')
    pump_control_mode = fields.Selection(
        [('drain', '排水（高水位啟動）'),
         ('fill', '補水（低水位啟動）')],
        string='控制方式', compute='_compute_pump_control_mode', store=True)
    # 抽水機模型不給前台帳號任何權限（前台走 controller 的 sudo 摘要），所以這個欄位也只給內部使用者，
    # 否則前台帳號用 ORM 讀設備的全部欄位時會撞到 AccessError。
    pump_ids = fields.One2many(
        'water.level.pump', 'device_id', string='抽水機組', groups='base.group_user')
    pump_summary = fields.Char(
        string='抽水機', compute='_compute_pump_summary', compute_sudo=True)
    # 總覽表、地圖「抽水機」顯示用的台數（前台不能讀 pump_ids，所以在這裡算好）
    pump_count = fields.Integer(
        string='抽水機台數', compute='_compute_pump_counts', compute_sudo=True)
    pump_running_count = fields.Integer(
        string='運轉中台數', compute='_compute_pump_counts', compute_sudo=True)
    pump_fault_count = fields.Integer(
        string='故障台數', compute='_compute_pump_counts', compute_sudo=True)

    # === 總覽：離下一條還沒越過的警戒線多遠（不落地，跟著最新水位與門檻現算）===
    # 「下一條」＝高水位看上方最近一條、低水位看下方最近一條；高低都要時取近的那條。
    # 沒設警戒或每一條都已越過時 alert_margin_line 是空的（此時 alert_margin 讀起來是 0，不要拿它判斷）。
    alert_margin = fields.Float(
        string='距下一級警戒(m)', digits=(10, 2),
        compute='_compute_alert_margin', compute_sudo=True)
    alert_margin_line = fields.Selection(
        ALERT_LINE_SELECTION, string='下一級警戒',
        compute='_compute_alert_margin', compute_sudo=True)

    # 後台地圖用。leaflet_map view 只吃 Binary 影像當標記，不能用 CSS 上色，
    # 所以顏色要在後端畫成圖（見 water_level_marker.py）。
    marker_icon = fields.Binary(
        string='地圖標記', compute='_compute_marker_icon')
    # ⚠️ leaflet_map（OCA web_view_leaflet_map）是為 res.partner 寫的，controller 會
    #    **無條件** search_read 這個欄位名（res.partner 的 date_localization 來自
    #    base_geolocalize）。模型沒有它就直接 ValueError、地圖一個標記都畫不出來。
    #    這裡的用途只有一個：讓標記圖的 /web/image 快取失效。
    date_localization = fields.Datetime(
        string='圖資更新時間', compute='_compute_date_localization')

    reading_ids = fields.One2many(
        'water.level.reading', 'device_id', string='水位紀錄')
    reading_count = fields.Integer(
        string='紀錄筆數', compute='_compute_reading_count')

    # === 上報金鑰（只存雜湊，明文只在產生當下顯示一次）===
    api_key_hash = fields.Char(string='上報金鑰雜湊', readonly=True, copy=False)
    has_api_key = fields.Boolean(
        string='已設定上報金鑰', compute='_compute_has_api_key')

    _sql_constraints = [
        ('device_uid_uniq', 'unique(device_uid)', '設備碼已存在，請換一個。'),
    ]

    # ==================== Compute ====================

    @api.depends('service_level')
    def _compute_features(self):
        for device in self:
            rank = SERVICE_LEVEL_RANK.get(device.service_level, 1)
            device.feature_event_capture = rank >= SERVICE_LEVEL_RANK[LEVEL_ADVANCED]
            device.feature_hash_chain = rank >= SERVICE_LEVEL_RANK[LEVEL_ADVANCED]
            device.feature_realtime_alert = rank >= SERVICE_LEVEL_RANK[LEVEL_FLAGSHIP]

    @api.depends('last_value', 'alert_direction',
                 'level_1', 'level_2', 'level_3',
                 'low_level_1', 'low_level_2', 'low_level_3')
    def _compute_level_state(self):
        """水位等級：由重到輕比對，未訂該級（0）視為沒有這條線。

        高水位與低水位分開判斷，由 alert_direction 決定要看哪一邊。
        門檻順序由 constrains 保證（低三級 ≤ 高三級），所以兩邊不會同時成立。
        判定本身在 _level_state_for（總覽「回看」每一格也用它）。
        """
        for device in self:
            device.level_state = device._level_state_for(device.last_value)

    def _level_state_for(self, value):
        """一個水位值在這一站算哪一級。由重到輕比對，未訂該級（0）視為沒有這條線；壓線算越過。

        前台、後台的總覽「回看」用 JS 的 levelStateFor（static/src/js/wl_overview_logic.js）做同一件事，
        兩邊共用一份案例表（tests/data/level_state_cases.json）：改這裡的規則要一起改那邊，案例表會抓到不一致。
        """
        self.ensure_one()
        if self.alert_direction in ('high', 'both'):
            for state, fname in reversed(HIGH_ALERT_LINES):
                line = self[fname]
                if line and value >= line:
                    return state
        if self.alert_direction in ('low', 'both'):
            for state, fname in reversed(LOW_ALERT_LINES):
                line = self[fname]
                if line and value <= line:
                    return state
        return 'normal'

    def _alert_margin_for(self, value):
        """離下一條「還沒越過」的警戒線多遠：回 (線的代碼, 公尺)；沒設警戒或全部越過回 (False, 0.0)。

        壓線算越過（與 _level_state_for 一致），所以回傳的距離一定大於 0。
        """
        self.ensure_one()
        candidates = []
        if self.alert_direction in ('high', 'both'):
            for state, fname in HIGH_ALERT_LINES:
                line = self[fname]
                if line and line > value:
                    candidates.append((line - value, state))
        if self.alert_direction in ('low', 'both'):
            for state, fname in LOW_ALERT_LINES:
                line = self[fname]
                if line and line < value:
                    candidates.append((value - line, state))
        if not candidates:
            return False, 0.0
        margin, state = min(candidates)
        return state, margin

    @api.depends('last_value', 'alert_direction',
                 'level_1', 'level_2', 'level_3',
                 'low_level_1', 'low_level_2', 'low_level_3')
    def _compute_alert_margin(self):
        for device in self:
            line, margin = device._alert_margin_for(device.last_value)
            device.alert_margin_line = line
            device.alert_margin = margin

    @api.depends('pump_ids.state', 'pump_ids.active')
    def _compute_pump_counts(self):
        for device in self:
            pumps = device.pump_ids
            device.pump_count = len(pumps)
            device.pump_running_count = len(pumps.filtered(lambda p: p.state == 'running'))
            device.pump_fault_count = len(pumps.filtered(lambda p: p.state == 'fault'))

    @api.depends('device_temp_c', 'temp_reported_at',
                 'temp_warn_c', 'temp_hot_c', 'temp_critical_c')
    def _compute_thermal(self):
        """溫度狀態與橫條位置。沒回報過＝未回報；之後由重到輕比對三個門檻。"""
        for device in self:
            if not device.temp_reported_at:
                device.thermal_state = 'unknown'
                device.thermal_gauge_pos = 0
                continue
            temp = device.device_temp_c
            if temp >= device.temp_critical_c:
                state = 'critical'
            elif temp >= device.temp_hot_c:
                state = 'hot'
            elif temp >= device.temp_warn_c:
                state = 'warm'
            else:
                state = 'normal'
            device.thermal_state = state
            device.thermal_gauge_pos = device._thermal_gauge_position(state, temp)

    def _thermal_gauge_position(self, state, temp):
        """橫條指標位置（0–100）。正常區段線性分格，其餘狀態各一個固定位置。"""
        self.ensure_one()
        if state in THERMAL_GAUGE_POS:
            return THERMAL_GAUGE_POS[state]
        span = (self.temp_warn_c or DEFAULT_TEMP_WARN_C) - THERMAL_GAUGE_COLD_C
        if span <= 0:
            return 0
        ratio = max(0.0, min(1.0, (temp - THERMAL_GAUGE_COLD_C) / span))
        # 0、10、…、THERMAL_GAUGE_NORMAL_MAX 共 steps+1 個位置，把正常區段平均分給它們
        steps = THERMAL_GAUGE_NORMAL_MAX // THERMAL_GAUGE_STEP
        return min(steps, int(ratio * (steps + 1))) * THERMAL_GAUGE_STEP

    @api.depends('pump_start_level', 'pump_stop_level')
    def _compute_pump_control_mode(self):
        for device in self:
            start, stop = device.pump_start_level, device.pump_stop_level
            if not start or not stop or start == stop:
                device.pump_control_mode = False
            else:
                device.pump_control_mode = 'drain' if start > stop else 'fill'

    @api.depends('pump_ids.state', 'pump_ids.active')
    def _compute_pump_summary(self):
        for device in self:
            pumps = device.pump_ids
            if not pumps:
                device.pump_summary = False
                continue
            running = len(pumps.filtered(lambda p: p.state == 'running'))
            fault = len(pumps.filtered(lambda p: p.state == 'fault'))
            text = _('運轉 %(running)s／%(total)s 台', running=running, total=len(pumps))
            if fault:
                text += _('，故障 %s 台', fault)
            device.pump_summary = text

    # 這個 compute 依賴「現在幾點」，本來就不能 store。但 depends 還是要寫：
    # 少了它，同一個交易裡改完 last_seen 之後讀 is_offline 會拿到快取的舊值
    # （每個 HTTP request 是新的 env 所以前台看起來正常，但批次程式與測試會中招）。
    @api.depends('last_seen', 'offline_after_min')
    def _compute_is_offline(self):
        now = fields.Datetime.now()
        for device in self:
            if not device.last_seen:
                device.is_offline = True
                continue
            limit_min = device.offline_after_min or DEFAULT_OFFLINE_MINUTES
            elapsed_min = (now - device.last_seen).total_seconds() / 60.0
            device.is_offline = elapsed_min > limit_min

    def _compute_date_localization(self):
        for device in self:
            device.date_localization = device.write_date

    @api.depends('level_state', 'is_offline')
    def _compute_marker_icon(self):
        from .water_level_marker import color_for_level_state, marker_image
        for device in self:
            device.marker_icon = marker_image(
                color_for_level_state(device.level_state, device.is_offline))

    def _compute_reading_count(self):
        self.reading_count = 0
        saved = self.filtered(lambda d: isinstance(d.id, int))
        if not saved:
            return
        groups = self.env['water.level.reading']._read_group(
            [('device_id', 'in', saved.ids)],
            groupby=['device_id'],
            aggregates=['__count'],
        )
        counts = {device.id: count for device, count in groups}
        for device in saved:
            device.reading_count = counts.get(device.id, 0)

    def _compute_has_api_key(self):
        for device in self:
            device.has_api_key = bool(device.api_key_hash)

    # ==================== Constrains ====================

    @api.constrains('latitude', 'longitude')
    def _check_coordinates(self):
        """比照 supervision_project 的慣例：0 視為未填，放行。"""
        for device in self:
            if device.latitude and not -LATITUDE_LIMIT <= device.latitude <= LATITUDE_LIMIT:
                raise ValidationError(_('緯度必須介於 -90 到 90 之間。'))
            if device.longitude and not -LONGITUDE_LIMIT <= device.longitude <= LONGITUDE_LIMIT:
                raise ValidationError(_('經度必須介於 -180 到 180 之間。'))

    @api.constrains('level_1', 'level_2', 'level_3',
                    'low_level_1', 'low_level_2', 'low_level_3')
    def _check_alert_levels(self):
        """由低到高：嚴重缺水 ≤ 低水位警戒 ≤ 低水位注意 ≤ 三級 ≤ 二級 ≤ 一級。

        留空（0）的那級不參與比較。低水位那三級的嚴重度方向與高水位相反
        （low_1 最低最嚴重），但在數線上仍然是由小到大排列。
        """
        for device in self:
            ordered = [
                (device.low_level_1, '嚴重缺水'),
                (device.low_level_2, '低水位警戒'),
                (device.low_level_3, '低水位注意'),
                (device.level_3, '三級'),
                (device.level_2, '二級'),
                (device.level_1, '一級'),
            ]
            filled = [(value, label) for value, label in ordered if value]
            for (low, low_label), (high, high_label) in zip(filled, filled[1:]):
                if low > high:
                    raise ValidationError(_(
                        '%(low)s水位不可高於%(high)s水位。'
                        '由低到高的正確順序是：嚴重缺水 → 低水位警戒 → 低水位注意 → 三級 → 二級 → 一級。',
                        low=low_label, high=high_label))

    @api.constrains('temp_warn_c', 'temp_hot_c', 'temp_critical_c')
    def _check_temp_thresholds(self):
        """偏高 < 過熱 < 危險，三個都要填（有預設值）。"""
        for device in self:
            if not (0 < device.temp_warn_c < device.temp_hot_c < device.temp_critical_c):
                raise ValidationError(_(
                    '溫度門檻要由低到高：偏高 < 過熱 < 危險，而且都要大於 0。'))

    @api.constrains('pump_start_level', 'pump_stop_level')
    def _check_pump_levels(self):
        """啟動、停止水位要嘛都填、要嘛都不填，而且不能相同（0 視為未填）。"""
        for device in self:
            start, stop = device.pump_start_level, device.pump_stop_level
            if bool(start) != bool(stop):
                raise ValidationError(_('抽水機啟動水位與停止水位要一起填，不能只填一個。'))
            if start and start == stop:
                raise ValidationError(_('抽水機啟動水位與停止水位不能相同。'))

    # ==================== 雜湊鏈 ====================

    @staticmethod
    def chain_hash(device_uid, seq_no, ts, raw_value, prev_hash):
        """計算一筆讀值的鏈雜湊。**這是與設備端的契約，改一個字元兩邊就對不上。**

        定義（UTF-8 編碼後取 sha256 十六進位小寫）：
            device_uid | seq_no | ts(ISO8601 UTC, 秒精度, 帶 Z) | raw_value(小數三位) | prev_hash

        三個容易對不上的地方，契約文件裡有 golden vector 可以對：
        * raw_value 一律格式化成三位小數（3.4 要寫成 "3.400"）
        * ts 用 "%Y-%m-%dT%H:%M:%SZ"，不帶毫秒、不帶時區偏移
        * 第一筆的 prev_hash 用空字串

        用的是**設備原始上報值**不是換算後的水位高程：設備算雜湊時還不知道
        我們的基準高程，而且基準高程之後可能修正——鏈不能因為我們改設定就全紅。
        """
        payload = '%s|%s|%s|%.3f|%s' % (
            device_uid or '',
            seq_no if seq_no is not None else '',
            ts.strftime('%Y-%m-%dT%H:%M:%SZ') if ts else '',
            raw_value or 0.0,
            prev_hash or '',
        )
        return hashlib.sha256(payload.encode('utf-8')).hexdigest()

    # ==================== 上報金鑰 ====================

    @staticmethod
    def _hash_api_key(raw_key):
        """金鑰是高熵隨機字串，用 sha256 即可，不需要慢雜湊（沒有字典攻擊面）。"""
        return hashlib.sha256(raw_key.encode('utf-8')).hexdigest()

    def _verify_api_key(self, raw_key):
        """定時比對，避免以回應時間反推金鑰。"""
        self.ensure_one()
        if not self.api_key_hash or not raw_key:
            return False
        return hmac.compare_digest(self.api_key_hash, self._hash_api_key(raw_key))

    def action_generate_api_key(self):
        """產生新的上報金鑰。明文只在這一刻顯示，資料庫只留雜湊。"""
        self.ensure_one()
        # 先檢查權限再寫（2026-11-16）：下面是 sudo 寫入，原本靠後面 message_post 對前台帳號拋錯、
        # 整筆交易 rollback 才把新雜湊收回——那一行一改就變成前台帳號能讓舊金鑰失效。
        # 前台帳號（工程／社區前台讀得到設備的成員）一律拒絕；內部帳號照 ACL＋規則要有這台設備的寫入權。
        # 回歸：tests/test_api_key_access.py
        if not self.env.su:
            if not self.env.user._is_internal():
                raise AccessError(_('只有內部帳號可以產生上報金鑰。'))
            self.check_access('write')
        raw_key = secrets.token_urlsafe(API_KEY_BYTES)
        self.sudo().write({'api_key_hash': self._hash_api_key(raw_key)})
        self.message_post(body=_('已重新產生上報金鑰（舊金鑰即刻失效）。'))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('新的上報金鑰'),
                'message': _(
                    '設備碼 %(uid)s 的金鑰：%(key)s\n'
                    '請立刻複製，關掉這則通知就再也看不到（資料庫只存雜湊）。',
                    uid=self.device_uid, key=raw_key),
                'sticky': True,
                'type': 'warning',
            },
        }

    # ==================== 對外／對內共用的寫入路徑 ====================

    # @api.private：RPC 不能呼叫——裡面不查權限就 sudo 寫設備狀態／讀數，公開的話任何登入帳號
    # （含自行註冊的前台帳號）都能偽造設備健康與水位。只給 controllers/ingest.py 與排程用。
    @api.private
    def ingest_readings(self, rows):
        """寫入一批水位讀值，回傳寫入結果與要請設備補送的區間。

        :param rows: [{'ts': datetime(naive UTC), 'value': float,
                       'seq_no': int|None, 'hash': str|None}, ...]
                     為相容 v1，也吃 [(ts, value), ...] 的 2-tuple。
        :return: {'accepted', 'duplicated', 'ack_seq', 'resend', 'backfill'}

        走原生 SQL 的理由：一次可能進幾百筆，ORM create() 每筆都要跑 constraint 與
        compute，慢一個量級。重複的 (device_id, ts) 與 (device_id, seq_no) 由唯一約束
        擋掉，不報錯只略過，所以設備補傳、重送同一批都是安全的。

        controller（push）與未來可能的 cron（pull）共用這支，換方向不用改寫入邏輯。
        """
        self.ensure_one()
        rows = self._normalize_rows(rows)
        if not rows:
            return {'accepted': 0, 'duplicated': 0, 'ack_seq': self.last_seq_no,
                    'resend': [], 'backfill': False}

        from psycopg2.extras import execute_values

        now = fields.Datetime.now()
        # 感測器送來的是量測值，加上基準高程才是水位高程。換算只在這裡做一次，
        # 之後從資料庫到畫面都不要再動它（警戒門檻也是用高程比較）。
        # raw_value 原樣保留：雜湊鏈是對原始值算的，而且基準高程日後可能修正。
        offset = self.datum_elevation or 0.0
        # 其他模組要隨讀值一起寫的欄位（工程模組的 project_id）。原生 SQL 不會幫
        # stored related 補值，所以由擴充模組自己說要補哪幾欄、值是什麼。
        extra = self._ingest_extra_columns()
        extra_cols = list(extra)
        extra_vals = tuple(extra[col] for col in extra_cols)

        # 補送判斷以伺服器時間為準。設備可以在 payload 裡自稱是補送，但那只是提示——
        # 讓設備決定「這批要不要觸發告警」，等於把告警開關交給現場。
        newest_ts = max(row['ts'] for row in rows)
        backfill = bool(self.last_seen and newest_ts <= self.last_seen)

        self._fill_server_hashes(rows, backfill)
        values = [
            (self.id, row['ts'], row['value'] + offset, row['value'],
             row.get('seq_no'), row.get('hash'), now) + extra_vals
            for row in rows
        ]
        # 欄位名來自程式碼（_ingest_extra_columns 的鍵），不是使用者輸入，所以直接拼進 SQL。
        # fetch=True 不能省：execute_values 預設 page_size=100，會把一批拆成多個
        # INSERT 送出，這時 cr.rowcount 只剩最後一個 statement 的筆數（288 筆會回報 88）。
        inserted = execute_values(
            self.env.cr,
            """
            INSERT INTO water_level_reading
                (device_id, ts, value, raw_value, seq_no, chain_hash, received_at%s)
            VALUES %%s
            ON CONFLICT DO NOTHING
            RETURNING id
            """ % ''.join(', ' + col for col in extra_cols),
            values,
            fetch=True,
        )
        accepted = len(inserted)
        self.env['water.level.reading'].invalidate_model()

        self._advance_cursor(rows, backfill)
        seqs = [row['seq_no'] for row in rows if row.get('seq_no') is not None]
        if seqs:
            self.env['water.level.gap']._close_filled(self, seqs)

        return {
            'accepted': accepted,
            'duplicated': len(rows) - accepted,
            'ack_seq': self.last_seq_no,
            'resend': self.env['water.level.gap']._pending_ranges(self),
            'backfill': backfill,
        }

    def _ingest_extra_columns(self):
        """寫入讀值時要一起寫的額外欄位：{欄位名: 值}。核心沒有。

        擴充模組（例：工程水位的 project_id）覆寫這支並呼叫 super() 合併。
        值會原樣進原生 SQL，空的 Many2one 要給 None 不要給 False（integer 欄位吃不下 boolean）。
        """
        self.ensure_one()
        return {}

    def _fill_server_hashes(self, rows, backfill):
        """設備算不出雜湊時由伺服器代算。

        代算的鏈只證明「資料庫內部一致」——有 DB 權限的人改完重算就好，
        所以站點會被標成 server 來源，報表上要誠實顯示這個差別（見 chain_hash_origin）。

        只在「序號與游標連續且不是補送」時才算：鏈上有洞還硬算，等於製造一條
        看起來完整、其實接不起來的鏈，比沒有更糟。
        """
        if self.chain_hash_origin != 'server' or backfill:
            return
        with_seq = sorted((row for row in rows if row.get('seq_no') is not None),
                          key=lambda row: row['seq_no'])
        if not with_seq or with_seq[0]['seq_no'] != (self.last_seq_no or 0) + 1:
            return
        prev = self.last_chain_hash or ''
        expected_seq = with_seq[0]['seq_no']
        for row in with_seq:
            if row['seq_no'] != expected_seq:
                break
            if not row.get('hash'):
                row['hash'] = self.chain_hash(
                    self.device_uid, row['seq_no'], row['ts'], row['value'], prev)
            prev = row['hash']
            expected_seq += 1

    @staticmethod
    def _normalize_rows(rows):
        """v1 的 (ts, value) 與 v2 的 dict 統一成 dict，讓舊呼叫端不用改。"""
        out = []
        for row in rows or []:
            if isinstance(row, dict):
                out.append(row)
            else:
                ts, value = row
                out.append({'ts': ts, 'value': value})
        return out

    def _advance_cursor(self, rows, backfill):
        """推進最新狀態與序號游標，並在向前跳號時開缺口。

        缺口只在「向前跳號」時開：本批最小序號 > 游標 + 1。補送批次帶的是舊序號，
        走不到這裡——否則每次補送都會再開一個新缺口，永遠收斂不了。
        """
        offset = self.datum_elevation or 0.0
        vals = {}
        newest = max(rows, key=lambda row: row['ts'])
        if not backfill:
            vals.update(last_seen=newest['ts'], last_value=newest['value'] + offset)

        seqs = sorted(row['seq_no'] for row in rows if row.get('seq_no') is not None)
        if seqs:
            cursor = self.last_seq_no or 0
            if seqs[0] > cursor + 1 and cursor:
                self.env['water.level.gap']._open_gap(self, cursor + 1, seqs[0] - 1)
            # 本批自己內部的跳號也要開缺口
            for prev, nxt in zip(seqs, seqs[1:]):
                if nxt > prev + 1:
                    self.env['water.level.gap']._open_gap(self, prev + 1, nxt - 1)
            if seqs[-1] > cursor:
                vals['last_seq_no'] = seqs[-1]
                last_row = max((row for row in rows if row.get('seq_no') == seqs[-1]),
                               key=lambda row: row['ts'])
                if last_row.get('hash'):
                    vals['last_chain_hash'] = last_row['hash']
        if vals:
            self.sudo().write(vals)

    # @api.private：RPC 不能呼叫——裡面不查權限就 sudo 寫設備狀態／讀數，公開的話任何登入帳號
    # （含自行註冊的前台帳號）都能偽造設備健康與水位。只給 controllers/ingest.py 與排程用。
    @api.private
    def update_health(self, health):
        """設備隨上報帶回來的韌性狀態。欄位缺就不動，不要用預設值覆蓋掉既有資訊。"""
        self.ensure_one()
        if not health:
            return
        mapping = {
            'power_source': 'power_source',
            'on_backup_power': 'on_backup_power',
            'battery_percent': 'battery_percent',
            'comm_type': 'comm_type',
            'comm_path': 'comm_path',
            'signal_dbm': 'signal_dbm',
            'firmware_version': 'firmware_version',
            'model_version': 'model_version',
            'local_buffer_count': 'local_buffer_count',
            'clock_drift_sec': 'clock_drift_sec',
        }
        vals = {field: health[key] for key, field in mapping.items() if key in health}
        now = fields.Datetime.now()
        if 'temperature_c' in health:
            temp = self._clean_temperature(health['temperature_c'])
            if temp is not None:
                vals.update(device_temp_c=temp, temp_reported_at=now)
        if vals:
            vals['last_health_ts'] = now
            self.sudo().write(vals)
        if 'pumps' in health:
            self._update_pumps(health['pumps'], now)

    def _clean_temperature(self, raw):
        """設備回報的溫度 → float；不是數字或超出合理範圍就回 None（不寫入）。"""
        self.ensure_one()
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            _logger.warning('水位設備 %s 回報的溫度不是數字，略過：%r', self.device_uid, raw)
            return None
        temp = float(raw)
        if not math.isfinite(temp) or not TEMP_VALID_MIN_C <= temp <= TEMP_VALID_MAX_C:
            _logger.warning('水位設備 %s 回報的溫度超出合理範圍，略過：%r', self.device_uid, raw)
            return None
        return temp

    def _update_pumps(self, pumps, now):
        """設備回報的抽水機組狀態：[{'no': 1, 'state': 'running'|'standby'|'fault'}, ...]。

        依機號找既有那一台（含已封存的——封存只是不顯示，機號仍是它的），沒有就新增。
        狀態沒變就不寫，「狀態起始時間」才會是真的切換時間。格式不對的那一筆略過並記 log，
        不要因為一筆壞資料丟掉整批。
        """
        self.ensure_one()
        if not isinstance(pumps, (list, tuple)):
            _logger.warning('水位設備 %s 回報的 pumps 不是清單，略過', self.device_uid)
            return
        Pump = self.env['water.level.pump'].sudo().with_context(active_test=False)
        existing = {pump.pump_no: pump for pump in Pump.search([('device_id', '=', self.id)])}
        for entry in pumps:
            no = entry.get('no') if isinstance(entry, dict) else None
            state = entry.get('state') if isinstance(entry, dict) else None
            if (isinstance(no, bool) or not isinstance(no, int)
                    or not 1 <= no <= MAX_PUMPS_PER_DEVICE
                    or state not in PUMP_REPORT_STATES):
                _logger.warning('水位設備 %s 回報的抽水機資料格式不對，略過：%r',
                                self.device_uid, entry)
                continue
            pump = existing.get(no)
            if not pump:
                existing[no] = Pump.create({
                    'device_id': self.id,
                    'pump_no': no,
                    'name': _('%s 號機', no),
                    'sequence': no,
                    'state': state,
                    'state_since': now,
                })
            elif pump.state != state:
                pump.write({'state': state, 'state_since': now})

    # ==================== 前台共用：溫度與水位控制 ====================

    def _frontend_status_payload(self):
        """前台（工程頁、社區頁共用）要的溫度與水位控制摘要。

        * 沒回報過溫度 → thermal 是 None；沒設啟停水位也沒有抽水機 → control 是 None。
          前台看到 None 就不畫那一塊，所以沒設定的站畫面與以前完全一樣。
        * **不含度數**：只給狀態區段與橫條位置。
        * 斷線時一律「未回報」，不要給一個看起來正常的狀態。
        """
        self.ensure_one()
        offline = self.is_offline
        thermal = None
        if self.temp_reported_at:
            state = FRONTEND_THERMAL_STATE.get(self.thermal_state, 'unknown')
            thermal = {
                'state': 'unknown' if offline else state,
                'pos': None if offline else self.thermal_gauge_pos,
            }
        control = None
        pumps = self.pump_ids
        has_levels = bool(self.pump_start_level and self.pump_stop_level)
        if has_levels or pumps:
            control = {
                'start': self.pump_start_level if has_levels else None,
                'stop': self.pump_stop_level if has_levels else None,
                'mode': self.pump_control_mode or None,
                'pumps': [{'name': pump.name,
                           'state': 'unknown' if offline else pump.state}
                          for pump in pumps],
            }
        return {'thermal': thermal, 'control': control}

    # ==================== 總覽（前台工程頁、社區頁共用）====================

    def _overview_row(self):
        """總覽表一列要的資料（不含時間文字：「幾分鐘前」要照看的人的時區，由各自的 controller 補）。

        * 不含度數（溫度只有區段與橫條位置，沿用 _frontend_status_payload）。
        * 斷線時水位、距警戒、抽水機運轉／故障台數都給 None，狀態蓋成 'offline'——不給看起來正常的數字。
        * 沒有抽水機的站 pumps 是 None，前台就不畫那一欄。
        """
        self.ensure_one()
        offline = self.is_offline
        status = self._frontend_status_payload()
        pumps = None
        if self.pump_count:
            pumps = {
                'total': self.pump_count,
                'running': None if offline else self.pump_running_count,
                'fault': None if offline else self.pump_fault_count,
            }
        margin = None
        if not offline and self.alert_margin_line:
            margin = {'line': self.alert_margin_line, 'value': self.alert_margin}
        return {
            'thermal': status['thermal'],
            'control': status['control'],
            'id': self.id,
            'name': self.name,
            'is_demo': self.is_demo,
            'seq': self.seq,
            'map_label': self.map_label or '',
            'latitude': self.latitude,
            'longitude': self.longitude,
            'value': None if offline else self.last_value,
            'state': 'offline' if offline else self.level_state,
            # 回看時前端要用同一組門檻自己判等級（levelStateFor），所以方向與六條線都要給
            'direction': self.alert_direction,
            'levels': {
                'lv3': self.level_3 or None,
                'lv2': self.level_2 or None,
                'lv1': self.level_1 or None,
                'low3': self.low_level_3 or None,
                'low2': self.low_level_2 or None,
                'low1': self.low_level_1 or None,
            },
            'margin': margin,
            'pumps': pumps,
        }

    def _overview_timeline(self, start, end, bucket, tz_name):
        """總覽「回看」：這幾站在 [start, end]（UTC、naive）每個時段的最高水位。

        * 取最高不取平均：防汛看的是峰值，與歷程圖分桶同一規則。
        * 時段依 tz_name 的當地時間切（一天從當地 0 點開始），沒資料的時段給 None——不補值、不內插。
        * 回傳 {'bucket', 'ticks': [當地時間字串], 'epochs': [時段開始的 UTC 毫秒], 'series': [{'id', 'values'}]}，
          series 依 self 的順序。
        """
        if bucket not in TIMELINE_BUCKET_STEP:
            raise ValueError('不支援的時段粒度：%r' % bucket)
        tz = pytz.timezone(tz_name)
        step = TIMELINE_BUCKET_STEP[bucket]
        local_start = pytz.utc.localize(start).astimezone(tz).replace(tzinfo=None)
        local_end = pytz.utc.localize(end).astimezone(tz).replace(tzinfo=None)
        tick = local_start.replace(minute=0, second=0, microsecond=0)
        if bucket == TIMELINE_BUCKET_DAY:
            tick = tick.replace(hour=0)
        ticks = []
        while tick <= local_end:
            ticks.append(tick)
            if len(ticks) > TIMELINE_MAX_TICKS:
                raise ValueError('回看的時段太多（超過 %s 格）' % TIMELINE_MAX_TICKS)
            tick += step

        found = {}
        if self.ids and ticks:
            self.env.cr.execute(
                """
                SELECT device_id,
                       date_trunc(%s, (ts AT TIME ZONE 'UTC') AT TIME ZONE %s) AS bucket,
                       max(value) AS peak
                  FROM water_level_reading
                 WHERE device_id IN %s AND ts >= %s AND ts <= %s
                 GROUP BY device_id, bucket
                """,
                (bucket, tz_name, tuple(self.ids), start, end),
            )
            for device_id, bucket_start, peak in self.env.cr.fetchall():
                found[(device_id, bucket_start)] = float(peak)

        label_format = TIMELINE_LABEL_FORMAT[bucket]
        return {
            'bucket': bucket,
            'ticks': [t.strftime(label_format) for t in ticks],
            'epochs': [int(tz.localize(t).timestamp() * EPOCH_MS) for t in ticks],
            'series': [{'id': device.id,
                        'values': [found.get((device.id, t)) for t in ticks]}
                       for device in self],
        }

    # ==================== 示範資料：溫度與抽水機 ====================

    def _pump_demand_from_readings(self):
        """依水位歷程判斷「現在抽水機該不該轉」（啟停磁滯），沒有設定就回 None。

        不用另外記前一次的狀態：最近一筆「碰到啟動線或停止線」的讀值就決定了現在的狀態——
        排水：≥ 啟動水位＝轉、≤ 停止水位＝停；補水相反。兩條線中間的讀值不改變狀態，所以往回找。
        """
        self.ensure_one()
        start, stop = self.pump_start_level, self.pump_stop_level
        if not self.pump_control_mode:
            return None
        high, low = max(start, stop), min(start, stop)
        self.env.cr.execute(
            """SELECT value FROM water_level_reading
                WHERE device_id = %s AND (value >= %s OR value <= %s)
                ORDER BY ts DESC LIMIT 1""", (self.id, high, low))
        row = self.env.cr.fetchone()
        if not row:
            return False
        return demo_synth.step_pump_demand(False, row[0], start, stop)

    def _demo_apply_status(self, until):
        """示範來源專用：合成設備溫度與抽水機狀態，走跟真設備一樣的 update_health()。

        只有 demo_profile 裡寫了 thermal／pump 的設備才合成——沒設定的站什麼都不會多出來。
        """
        self.ensure_one()
        try:
            profile = json.loads(self.demo_profile or '{}')
        except ValueError:
            return
        if not isinstance(profile, dict):
            return
        tick = demo_synth.tick_of(until)
        health = {}
        if isinstance(profile.get('thermal'), dict):
            health['temperature_c'] = demo_synth.synth_temp_c(
                self.device_uid, tick, profile['thermal'])
        pumps = self.pump_ids
        if isinstance(profile.get('pump'), dict) and pumps:
            demand = self._pump_demand_from_readings()
            if demand is not None:
                numbers = pumps.sorted('pump_no').mapped('pump_no')
                health['pumps'] = demo_synth.pump_states(numbers, demand, tick)
        if health:
            self.update_health(health)

    def desired_versions(self):
        """宣告式更新：只告訴設備我們要哪一版，設備自己去取。Odoo 不存也不推二進位。"""
        self.ensure_one()
        desired = {}
        if self.firmware_target_version:
            desired['firmware'] = self.firmware_target_version
        if self.model_target_version:
            desired['model'] = self.model_target_version
        return desired

    def action_view_readings(self):
        """站點表單上的「水位紀錄」按鈕。"""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('%s 的水位紀錄', self.name),
            'res_model': 'water.level.reading',
            'view_mode': 'graph,list',
            'domain': [('device_id', '=', self.id)],
            'context': {'default_device_id': self.id, 'search_default_last_day': 1},
        }

    # 這幾種紀錄沒有自己的場域可以鎖（event.site_id 是 related），前台的成員 rule
    # 也都經 device 判斷屬於哪個場域——設備一換場域，整段歷史就跟著變成新場域的人看得到。
    SITE_LOCKING_HISTORY = (
        'water.level.reading', 'water.level.event', 'water.level.reading.daily')

    def write(self, vals):
        if 'site_id' in vals:
            self._check_site_change_allowed(vals['site_id'])
        return super().write(vals)

    def _check_site_change_allowed(self, new_site_id):
        """有歷史資料的監測站不准改掛到別的場域；要搬就停用、另建一台。

        讀值保存期滿會被清掉而日摘要還在，所以三種紀錄都要看，不能只看讀值。
        判斷「有沒有」一律不看 active（歸屬性判斷，停用的紀錄一樣屬於這台）。
        """
        moving = self.filtered(lambda device: device.site_id.id != new_site_id)
        for device in moving:
            for model in self.SITE_LOCKING_HISTORY:
                if self.env[model].sudo().with_context(active_test=False).search_count(
                        [('device_id', '=', device.id)], limit=1):
                    raise UserError(_(
                        '「%(name)s」已有水位紀錄、事件或日摘要，不能改掛到別的監測場域：'
                        '歷史資料會跟著變成新場域的人看得到。'
                        '要搬到別的地方，請把這台停用、另建一台新的監測站。',
                        name=device.name))

    def unlink(self):
        for device in self:
            if device.reading_count:
                raise UserError(_(
                    '「%(name)s」已有 %(count)s 筆水位紀錄，不能刪除。'
                    '要停用請取消「啟用」，紀錄要保留給監造報告舉證用。',
                    name=device.name, count=device.reading_count))
        return super().unlink()
