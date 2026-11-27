# -*- coding: utf-8 -*-
"""公文的收發文號（淞源 2026-11-26 書面需求 4：收文號、發文號要分開編；使用者 2026-11-27 選「照政府的做法」）。

政府公文：收文機關自己編收文號；發文字號＝機關代字＋「字第」＋文號＋「號」，文號前 3 碼是民國年度。
這裡鎖住：
* 收文、發文各一條序號，各家公司各自編，民國年度 3 碼＋流水號 4 碼（1150001），每年從 1 起；
* 年度看日期：收文看收文日期（沒有才看公文日期），發文看公文日期；
* 發文沒填文號、而且公司有設發文代字時，自動帶「○○字第1150001號」；手填的不動；來文上對方的字號照舊手填；
* 收發文改掉（或換公司）時，從另一條序號重新取號；
* 既有公文補號照日期先後；
* 關鍵字搜得到收發文號。
"""
from datetime import date

from odoo.tests import tagged

from .common import OfficeCase

DAY = date(2026, 3, 5)          # 民國 115 年


@tagged('post_install', '-at_install', 'construction_office')
class TestOfficialDocRegisterNo(OfficeCase):

    def _doc(self, direction, doc_date=DAY, company=None, **vals):
        values = {'subject': '登記號 %s' % direction, 'direction': direction, 'doc_date': doc_date,
                  'company_id': (company or self.co_s).id}
        values.update(vals)
        return self.Doc.create(values)

    def test_incoming_and_outgoing_have_separate_yearly_series(self):
        in1, in2 = self._doc('incoming'), self._doc('incoming')
        out1 = self._doc('outgoing')
        self.assertEqual((in1.register_no, in2.register_no, out1.register_no), ('1150001', '1150002', '1150001'))
        # 另一家公司自己從 1 起
        self.assertEqual(self._doc('incoming', company=self.co_a).register_no, '1150001')
        # 新的一年從 1 起
        self.assertEqual(self._doc('incoming', date(2027, 1, 5)).register_no, '1160001')
        # 收文看收文日期：12-30 的來文、隔年 1-02 才收到 → 算 116 年的收文
        late = self._doc('incoming', date(2026, 12, 30), receive_date=date(2027, 1, 2))
        self.assertEqual(late.register_no, '1160002')
        # 回頭登 115 年的，接著 115 年那一段編
        self.assertEqual(self._doc('incoming').register_no, '1150003')

    def test_outgoing_number_uses_company_prefix(self):
        self.co_s.official_doc_prefix = '測監工'
        out = self._doc('outgoing')
        self.assertEqual(out.doc_number, '測監工字第%s號' % out.register_no)
        manual = self._doc('outgoing', doc_number='手填字第 9 號')
        self.assertEqual(manual.doc_number, '手填字第 9 號', '手填的文號不動')
        self.assertTrue(manual.register_no, '手填文號的發文一樣有發文號')
        # 來文上對方的字號照舊手填；沒填就是空的，不會被套上我方的代字
        incoming = self._doc('incoming', doc_number='北市工水字第 1150012345 號')
        self.assertEqual(incoming.doc_number, '北市工水字第 1150012345 號')
        self.assertFalse(self._doc('incoming').doc_number)
        # 公司沒設發文代字：只給發文號，文號留給人填
        self.co_s.official_doc_prefix = False
        plain = self._doc('outgoing')
        self.assertTrue(plain.register_no)
        self.assertFalse(plain.doc_number)

    def test_direction_or_company_change_renumbers_from_the_other_series(self):
        doc = self._doc('incoming')
        self._doc('outgoing')
        self.assertEqual(doc.register_no, '1150001')
        doc.write({'direction': 'outgoing'})        # 發文那一條已經用掉 1 號
        self.assertEqual(doc.register_no, '1150002')
        doc.write({'company_id': self.co_a.id})     # 換到另一家公司：那家的發文從 1 起
        self.assertEqual(doc.register_no, '1150001')
        # 改別的欄位不重新取號
        doc.write({'subject': '改主旨'})
        self.assertEqual(doc.register_no, '1150001')

    def test_contractor_account_numbers_in_its_own_company(self):
        """營造方帳號建立的公文所屬公司一律是自己的範圍公司：收文號也跟著那家公司的序號。"""
        doc = self.Doc.with_user(self.a_field).sudo().create({
            'subject': '營造方收文', 'direction': 'incoming', 'doc_date': DAY, 'company_id': self.co_s.id})
        self.assertEqual(doc.company_id, self.co_a)
        self.assertEqual(doc.register_no, '1150001')
        self.assertEqual(self._doc('incoming').register_no, '1150001', '監造公司自己的收文不受影響')

    def test_backfill_existing_docs_in_date_order(self):
        """升級時替既有公文補號：照日期先後；發文字號不動。"""
        self.co_s.official_doc_prefix = '測監工'
        later = self._doc('incoming', date(2026, 5, 1))
        earlier = self._doc('incoming', date(2026, 2, 1))
        out = self._doc('outgoing', doc_number='舊發文字第 3 號')
        docs = later | earlier | out
        docs.with_context(office_register_no_assign=True).write({'register_no': False})
        self.assertGreaterEqual(self.Doc._backfill_register_no(), 3)
        # 收文那一條已經用掉 1、2 號：早的拿 3、晚的拿 4
        self.assertEqual((earlier.register_no, later.register_no), ('1150003', '1150004'))
        self.assertEqual((out.register_no, out.doc_number), ('1150002', '舊發文字第 3 號'))

    def test_keyword_search_matches_register_no(self):
        doc = self._doc('incoming', date(2027, 6, 1))
        self.assertEqual(doc.register_no, '1160001')
        found = self.Doc.search(self.Doc._search_domain(keyword='1160001') + [('company_id', '=', self.co_s.id)])
        self.assertIn(doc, found)
