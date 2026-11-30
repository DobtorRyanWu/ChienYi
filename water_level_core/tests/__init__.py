# -*- coding: utf-8 -*-

from . import test_alert_channel
from . import test_alert_recovery
from . import test_retention
from . import test_device_site_lock
from . import test_alert_audience_discord
from . import test_daily_rollup
from . import test_tile_url_default
from . import test_rpc_private  # update_health／ingest_readings 不能被 RPC 呼叫
from . import test_api_key_access  # 產生上報金鑰先檢查權限，不靠交易 rollback 擋（2026-11-16）
from . import test_device_status  # 設備溫度（度數不外流）與水位控制（啟停水位、抽水機組）（2026-11-30）
from . import test_demo_status_synth  # 示範資料：溫度、抽水機狀態、水池補水模擬（2026-11-30）
from . import test_overview  # 水位總覽：等級共用判定（與前端 JS 同一份案例表）、距下一級警戒、回看時段（2026-11-30）
