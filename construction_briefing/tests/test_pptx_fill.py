# -*- coding: utf-8 -*-
"""pptx_fill（把資料填進底版）的單元測試：不碰資料庫，底版用 python-pptx 現做。

鎖住使用者看得到的結果：代號換掉了（被拆成幾段也一樣）、表格列數＝資料筆數（放不下自動加頁、順序不變）、
圖表的類別與數值＝資料（立體圓餅也換得了、圖型不變）、有問題就報錯不出檔。
"""
import io
import zipfile
from unittest.mock import patch

from odoo.tests import BaseCase, tagged

from ..utils import pptx_fill
from ..utils.pptx_fill import BriefingFillError, NO_DATA_TEXT, fill_presentation, scan_template
from .common import break_package, make_template, read_back

VALUES = {
    'project.name': '測試工程', 'briefing.date': '115年12月21日', 'review.total': '7',
    'workday.text': '第 4／21 工作天，剩 17 工作天', 'progress.text': '預定 12.0%　實際 5.0%　落後 7.0%',
    'defect.total': '8', 'defect.closed': '1',
}
# 第 2、4、6 筆的「結果」故意長得像代號：換進去的資料不可以被當成代號再換一次，也不可以被當成「不認得的代號」
ROWS = [{'no': str(number), 'name': '材料 %d' % number,
         'finalReviewResult': '合格' if number % 2 else '{{row.no}}'} for number in range(1, 8)]
CHARTS = {'defect_category': {'categories': ['職安', '環境', '施工'], 'series': [('件數', [30, 10, 55])]}}
ROWS_PER_SLIDE = 3
EXPECTED_SLIDES = 5          # 文字 1 張＋表格 7 筆每張 3 筆＝3 張＋圖表 1 張
TEMPLATE_SLIDES = 3


@tagged('post_install', '-at_install', 'construction_briefing')
class TestPptxFill(BaseCase):

    def _fill(self, template=None, values=None, tables=None, charts=None):
        return fill_presentation(
            template or make_template(body_rows=ROWS_PER_SLIDE), VALUES if values is None else values,
            {'review': ROWS} if tables is None else tables, CHARTS if charts is None else charts)

    def test_text_tokens_replaced_even_when_split_across_runs(self):
        output, report = self._fill()
        texts = read_back(output)['texts']
        self.assertEqual(texts[0][0], '工程：測試工程（115年12月21日）')
        self.assertEqual(texts[0][1], '工期 第 4／21 工作天，剩 17 工作天；進度 預定 12.0%　實際 5.0%　落後 7.0%；缺失 8 件、已結案 1 件')
        self.assertIn('project.name', report['tokens'])

    def test_table_rows_equal_data_and_paginate(self):
        output, report = self._fill()
        result = read_back(output)
        self.assertEqual(result['slides'], EXPECTED_SLIDES)
        self.assertEqual(report['slides'], EXPECTED_SLIDES)
        self.assertEqual(report['tables'], {'review': len(ROWS)})
        self.assertEqual(len(result['tables']), 3, '7 筆、一張 3 筆 → 3 張表')
        body = []
        for number, table in enumerate(result['tables'], 1):
            self.assertEqual(table[0], ['項次', '名稱', '結果'], f'第 {number} 張的表頭要在')
            self.assertLessEqual(len(table) - 1, ROWS_PER_SLIDE)
            body.extend(table[1:])
            self.assertEqual(result['texts'][number][0], f'送審表（第 {number}／3 張）應送 7 項')
        self.assertEqual(body, [[row['no'], row['name'], row['finalReviewResult']] for row in ROWS],
                         '表格內容＝資料 7 筆、順序不變；資料長得像代號的原樣印出來')

    def test_table_that_fits_stays_on_one_slide(self):
        output, report = self._fill(tables={'review': ROWS[:2]})
        result = read_back(output)
        self.assertEqual(result['slides'], TEMPLATE_SLIDES)
        self.assertEqual(result['tables'][0][1:], [['1', '材料 1', '合格'], ['2', '材料 2', '{{row.no}}']])
        self.assertEqual(result['texts'][1][0], '送審表（第 1／1 張）應送 7 項')
        self.assertEqual(report['tables'], {'review': 2})

    def test_empty_table_says_no_data(self):
        output, report = self._fill(tables={'review': []})
        table = read_back(output)['tables'][0]
        self.assertEqual(len(table), 2)
        self.assertEqual(table[1][0], NO_DATA_TEXT)
        self.assertEqual(report['tables'], {'review': 0})

    def test_chart_data_replaced_and_chart_type_kept(self):
        for three_d in (False, True):
            output, report = self._fill(template=make_template(three_d=three_d, body_rows=ROWS_PER_SLIDE))
            result = read_back(output)
            self.assertEqual(result['chart'], (['職安', '環境', '施工'], [30.0, 10.0, 55.0]), f'立體＝{three_d}')
            self.assertEqual(result['pie3d'], three_d, '圖型不能被換掉')
            self.assertEqual(report['charts'], {'defect_category': 3})

    def test_problems_raise_and_produce_no_file(self):
        cases = (
            ('不認得的代號', dict(template=make_template(extra_text='這個不認得：{{no.such}}')), '{{no.such}}'),
            ('底版有表、沒給資料', dict(tables={}), 'table:review'),
            ('底版有圖、沒給資料', dict(charts={}), 'chart:defect_category'),
            ('資料少了表格要的欄位', dict(tables={'review': [{'no': '1'}]}), '{{row.name}}'),
            ('圖表沒有資料', dict(charts={'defect_category': {'categories': [], 'series': []}}), '沒有資料'),
            ('數列筆數對不上', dict(charts={'defect_category': {'categories': ['a', 'b'], 'series': [('件數', [1])]}}),
             '對不上'),
        )
        for label, kwargs, needle in cases:
            with self.subTest(label), self.assertRaises(BriefingFillError) as caught:
                self._fill(**kwargs)
            self.assertIn(needle, str(caught.exception), label)
        with self.assertRaises(BriefingFillError) as caught:
            fill_presentation(b'not a pptx', VALUES)
        self.assertIn('打不開', str(caught.exception))

    def test_broken_package_gives_plain_error(self):
        """開得起來、但裡面有壞掉的部件：掃描與填值都要報看得懂的錯，不可以丟 python-pptx 的原始例外。"""
        template = make_template(body_rows=ROWS_PER_SLIDE)
        cases = {
            '少一張投影片的檔': break_package(template, drop='ppt/slides/slide2.xml'),
            '投影片內容不是投影片': break_package(template, replace={'ppt/slides/slide1.xml': b'<x/>'}),
        }
        for label, broken in cases.items():
            with self.subTest(label, step='掃描'), self.assertLogs(pptx_fill.__name__, 'WARNING'), \
                    self.assertRaises(BriefingFillError) as caught:
                scan_template(broken)
            self.assertEqual(str(caught.exception), pptx_fill.BROKEN_MESSAGE)
            with self.subTest(label, step='填值'), self.assertLogs(pptx_fill.__name__, 'WARNING'), \
                    self.assertRaises(BriefingFillError) as caught:
                self._fill(template=broken)
            self.assertEqual(str(caught.exception), pptx_fill.BROKEN_MESSAGE)

    def test_package_bigger_than_limit_is_refused(self):
        """解開後超過上限就不讀（很小的壓縮檔解開可以很大）；剛好等於上限照常。"""
        template = make_template(body_rows=ROWS_PER_SLIDE)
        with zipfile.ZipFile(io.BytesIO(template)) as package:
            unpacked = sum(info.file_size for info in package.infolist())
        self.assertLess(unpacked, pptx_fill.MAX_UNPACKED_BYTES, '測試底版本身遠小於正式的上限')
        with patch.object(pptx_fill, 'MAX_UNPACKED_BYTES', unpacked):
            self.assertEqual(scan_template(template)['slides'], TEMPLATE_SLIDES)
        with patch.object(pptx_fill, 'MAX_UNPACKED_BYTES', unpacked - 1):
            with self.assertRaises(BriefingFillError) as caught:
                scan_template(template)
            self.assertIn('超過上限', str(caught.exception))
            with self.assertRaises(BriefingFillError):
                self._fill(template=template)
        # XML 另有一個小得多的上限（XML 讀進來會放大成十倍上下的記憶體）
        with zipfile.ZipFile(io.BytesIO(template)) as package:
            xml_bytes = sum(info.file_size for info in package.infolist()
                            if info.filename.lower().endswith(pptx_fill.XML_SUFFIXES))
        self.assertGreater(xml_bytes, 0)
        with patch.object(pptx_fill, 'MAX_XML_BYTES', xml_bytes):
            self.assertEqual(scan_template(template)['slides'], TEMPLATE_SLIDES)
        with patch.object(pptx_fill, 'MAX_XML_BYTES', xml_bytes - 1):
            with self.assertRaises(BriefingFillError) as caught:
                scan_template(template)
            self.assertIn('不算圖片的內容', str(caught.exception))
            with self.assertRaises(BriefingFillError):
                self._fill(template=template)
        # 真的做一個「壓起來很小、解開超過上限」的檔：不可以被讀進來
        padding = pptx_fill.MAX_UNPACKED_BYTES - unpacked + 1
        bomb = break_package(template, add={'ppt/media/padding.bin': b'\0' * padding})
        self.assertLess(len(bomb), pptx_fill.BYTES_PER_MB, '壓縮後不到 1 MB')
        with self.assertRaises(BriefingFillError) as caught:
            scan_template(bomb)
        self.assertIn('超過上限', str(caught.exception))

    def test_scan_template_lists_tokens_tables_charts(self):
        scan = scan_template(make_template(extra_text='{{no.such}}'))
        self.assertEqual((scan['tables'], scan['charts'], scan['slides']), (['review'], ['defect_category'], TEMPLATE_SLIDES))
        for token in ('project.name', 'briefing.date', 'no.such', 'row.no', 'page.total'):
            self.assertIn(token, scan['tokens'])
