# -*- coding: utf-8 -*-
"""最近收文（models/official_doc.py 的 _office_recent_incoming；公司儀表板的「重要訊息」用）。

淞源 2026-11-26 會議記錄 2.11：「有公文進來、有比較重要的訊息，要在這裡看得到」。這裡鎖住哪些算「最近收到的」：
* 只算收文；含今天往回 RECENT_INCOMING_DAYS 天（今天−6 算、今天−7 不算）；
* 有填收文日期看收文日期（公文日期很舊、這幾天才收到的要列），沒填才看公文日期；
* 依收到的日期新的在前；件數是全部、清單受上限；可再加條件（只看某個工程）；
* 以呼叫者自己的權限讀：同一個工程上另一方的公文不列。
期望值依夾具寫死，不是拿實作再算一次。
"""
from datetime import timedelta

from odoo.tests import tagged

from ..models.official_doc import RECENT_INCOMING_DAYS
from .common import OfficeCase

PLENTY = 500
WINDOW_DAYS = 7                 # 測試自己的尺：含今天共 7 天


@tagged('post_install', '-at_install', 'construction_office')
class TestRecentIncoming(OfficeCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        day = cls.today
        cls.in_today = cls._doc('RECENT 今天收到', cls.co_s, cls.p1, doc_date=day, organization='RECENT 水利局',
                                doc_number='RECENT字第1號')
        cls.edge_in = cls._doc('RECENT 第七天', cls.co_s, cls.p1, doc_date=day - timedelta(days=WINDOW_DAYS - 1))
        cls.edge_out = cls._doc('RECENT 第八天', cls.co_s, cls.p1, doc_date=day - timedelta(days=WINDOW_DAYS))
        # 公文日期一個月前、昨天才收到：要列，日期顯示收到的那天
        cls.late_arrival = cls._doc('RECENT 舊公文昨天才到', cls.co_s, cls.p2, doc_date=day - timedelta(days=30),
                                    receive_date=cls.yesterday, reply_deadline=cls.tomorrow)
        # 20 天前收到的：不列（就算公文日期更舊）
        cls.old_receive = cls._doc('RECENT 二十天前收到', cls.co_s, cls.p1, doc_date=day - timedelta(days=40),
                                   receive_date=day - timedelta(days=20))
        cls.outgoing = cls._doc('RECENT 今天發文', cls.co_s, cls.p1, doc_date=day, direction='outgoing')
        cls.docs = cls.in_today | cls.edge_in | cls.edge_out | cls.late_arrival | cls.old_receive | cls.outgoing
        cls.expected = cls.in_today | cls.edge_in | cls.late_arrival

    def _recent(self, user, extra=None, limit=PLENTY):
        """只看這支測試建的公文（庫裡可能有既有的收文）。"""
        return self.Doc.with_user(user)._office_recent_incoming(
            limit=limit, extra_domain=[('id', 'in', self.docs.ids)] + list(extra or []))

    def test_window_direction_and_receive_date(self):
        self.assertEqual(RECENT_INCOMING_DAYS, WINDOW_DAYS, '前提：產品定的是含今天 7 天')
        result = self._recent(self.staff)
        # 依收到的日期新的在前：今天 → 昨天才到的舊公文 → 第七天
        self.assertEqual([item['id'] for item in result['items']],
                         [self.in_today.id, self.late_arrival.id, self.edge_in.id])
        self.assertEqual((result['count'], result['days'], result['today']),
                         (len(self.expected), WINDOW_DAYS, self.today.isoformat()))
        rows = {item['id']: item for item in result['items']}
        # 今天收到的：日期、是今天、存查（沒有辦理期限）、機關與文號照帶
        today_row = rows[self.in_today.id]
        self.assertEqual((today_row['day'], today_row['is_today'], today_row['state'], today_row['state_label'],
                          today_row['reply_deadline'], today_row['organization'], today_row['doc_number'],
                          today_row['subject'], today_row['project_name']),
                         (self.today.isoformat(), True, 'filed', '存查', False, 'RECENT 水利局', 'RECENT字第1號',
                          'RECENT 今天收到', self.p1.name))
        # 舊公文昨天才到：日期是收到的那天，不是公文日期；有辦理期限＝待辦
        late_row = rows[self.late_arrival.id]
        self.assertEqual((late_row['day'], late_row['is_today'], late_row['state'], late_row['reply_deadline']),
                         (self.yesterday.isoformat(), False, 'pending', self.tomorrow.isoformat()))

    def test_count_is_total_and_list_is_capped(self):
        result = self._recent(self.staff, limit=1)
        self.assertEqual(([item['id'] for item in result['items']], result['count']),
                         ([self.in_today.id], len(self.expected)))

    def test_extra_domain_narrows_list_and_count(self):
        result = self._recent(self.staff, extra=[('project_id', '=', self.p2.id)])
        self.assertEqual(([item['id'] for item in result['items']], result['count']), ([self.late_arrival.id], 1))

    def test_other_side_documents_are_not_listed(self):
        """營造 A 的現場人員（工程一成員）：監造公司的收文一份都不列；自己公司的照列。"""
        mine = self._doc('RECENT 營造 A 今天收到', self.co_a, self.p1, doc_date=self.today)
        self.docs |= mine
        result = self._recent(self.a_field)
        self.assertEqual(([item['id'] for item in result['items']], result['count']), ([mine.id], 1))
        self.assertEqual(result['items'][0]['project_name'], self.p1.name)
