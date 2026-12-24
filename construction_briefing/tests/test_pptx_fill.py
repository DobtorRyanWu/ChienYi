# -*- coding: utf-8 -*-
"""pptx_fill（把資料填進底版）的單元測試：不碰資料庫，底版用 python-pptx 現做。

鎖住使用者看得到的結果：代號換掉了（被拆成幾段也一樣）、表格列數＝資料筆數（放不下自動加頁、順序不變）、
圖表的類別與數值＝資料（立體圓餅也換得了、圖型不變）、有問題就報錯不出檔。
"""
import importlib.util
import io
import sys
import zipfile
from unittest.mock import patch

from PIL import Image

from odoo.tests import BaseCase, tagged

from ..utils import pptx_fill
from ..utils.pptx_fill import (
    BriefingFillError, NO_DATA_TEXT, NO_PHOTO_TEXT, PHOTO_MAX_EDGE, PHOTO_MAX_PIXELS, fill_presentation, prepare_image,
    scan_template,
)
from .common import (
    ENDING_TEXT, IMAGE_SLOT, IMAGE_SLOT_NOTE, PHOTO_SLOT_SIZE, PHOTO_SLOT_TOP, break_package,
    make_drop_then_page_template, make_image, make_image_template, make_label_template, make_mixed_template,
    make_photo_template, make_second_template, make_template, read_back, read_crops, read_slides,
)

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

    def test_slide_with_nothing_to_show_is_left_out(self):
        """一張上的表格、圖表全部沒有資料：整張不出，報告裡寫是哪一張（0.4.0）。

        修前（0.3.0）：照樣出一張只有表頭和「（無資料）」的投影片——開發站工程 500 的計畫書、自主檢查各佔一張空表，
        使用者：「無法上臺報告」。"""
        output, report = self._fill(tables={'review': []})
        result = read_back(output)
        self.assertEqual(result['slides'], TEMPLATE_SLIDES - 1)
        self.assertEqual(result['tables'], [], '那張空表不在簡報裡')
        self.assertEqual(report['dropped'], [['table:review']])
        self.assertNotIn('review', report['tables'])
        self.assertFalse([text for texts in result['texts'] for text in texts if '送審表' in text], '那一張的標題也跟著不出')
        # 圖表沒有東西可畫（沒有類別，或數值全是 0）也一樣
        for label, chart in (('沒有類別', {'categories': [], 'series': []}),
                             ('全是 0', {'categories': ['職安', '環境'], 'series': [('件數', [0, 0])]}),
                             ('全是空的', {'categories': ['職安', '環境'], 'series': [('件數', [None, None])]})):
            with self.subTest(label):
                output, report = self._fill(charts={'defect_category': chart})
                self.assertEqual(report['dropped'], [['chart:defect_category']])
                self.assertIsNone(read_back(output)['chart'])
                self.assertFalse([name for name in zipfile.ZipFile(io.BytesIO(output)).namelist()
                                  if name.startswith('ppt/charts/')], '圖表的資料檔不留在簡報檔裡')
        # 有資料的照常，報告的「沒出的」是空的
        _output, report = self._fill()
        self.assertEqual(report['dropped'], [])

    def test_empty_part_next_to_data_stays_and_says_so(self):
        """同一張上有一樣有資料：這一張留著；空的表寫「（無資料）」、空的圖表拿掉（不留底版的示意數字）。"""
        template = make_mixed_template(body_rows=ROWS_PER_SLIDE)
        values = dict(VALUES)
        # 表空、圖有
        output, report = fill_presentation(template, values, {'review': []}, CHARTS)
        slide = read_slides(output)[1]
        self.assertEqual(len(slide['tables']['table:review']), 2)
        self.assertEqual(slide['tables']['table:review'][1][0], NO_DATA_TEXT)
        self.assertEqual((report['tables'], report['charts'], report['dropped']), ({'review': 0}, {'defect_category': 3}, []))
        # 表有、圖空
        output, report = fill_presentation(template, values, {'review': ROWS[:2]},
                                           {'defect_category': {'categories': ['職安'], 'series': [('件數', [0])]}})
        slide = read_slides(output)[1]
        self.assertEqual(len(slide['tables']['table:review']), 3)
        self.assertNotIn('chart:defect_category', slide['names'], '空的圖表拿掉')
        self.assertEqual((report['tables'], report['charts'], report['dropped']), ({'review': 2}, {'defect_category': 0}, []))
        self.assertFalse([name for name in zipfile.ZipFile(io.BytesIO(output)).namelist() if name.startswith('ppt/charts/')])
        # 兩樣都空：整張不出
        output, report = fill_presentation(template, values, {'review': []},
                                           {'defect_category': {'categories': [], 'series': []}})
        self.assertEqual(len(read_slides(output)), 1)
        self.assertEqual(report['dropped'], [['chart:defect_category', 'table:review']])

    def test_page_label_only_shows_when_there_is_more_than_one_page(self):
        template = make_label_template(body_rows=ROWS_PER_SLIDE)
        output, _report = fill_presentation(template, VALUES, {'review': ROWS})
        self.assertEqual([slide['texts'][0] for slide in read_slides(output)], ['清單（%d／3）' % n for n in (1, 2, 3)])
        output, _report = fill_presentation(template, VALUES, {'review': ROWS[:2]})
        self.assertEqual([slide['texts'][0] for slide in read_slides(output)], ['清單'], '只有一張就不標')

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


PHOTO_VALUES = {'photo.total': '5'}
LANDSCAPE, PORTRAIT = (400, 200), (200, 400)       # 寬、高


def _photo(number, size=LANDSCAPE, caption=None):
    image, width, height = prepare_image(make_image(*size))
    return {'image': image, 'width': width, 'height': height, 'no': str(number), 'date': '115.01.%02d' % number,
            'caption': '說明 %d' % number if caption is None else caption}


@tagged('post_install', '-at_install', 'construction_briefing')
class TestPptxFillPhotos(BaseCase):
    """照片頁（0.3.0）：方框換成照片、圖說一一對應、放不下加頁、用不到的方框拿掉；
    0.5.0 起每張照片填滿自己的方框、多的裁掉（之前是縮進方框，一頁裡的照片大小不一）。"""

    def _fill(self, photos, slots=2, **kwargs):
        return fill_presentation(make_photo_template(slots=slots, **kwargs), PHOTO_VALUES, photos={'construction': photos})

    def test_photos_fill_slots_and_paginate(self):
        photos = [_photo(number) for number in range(1, 6)]
        output, report = self._fill(photos)
        slides = read_slides(output)
        self.assertEqual(report['photos'], {'construction': 5})
        self.assertEqual([len(slide['pictures']) for slide in slides], [2, 2, 1], '5 張、一張放 2 張 → 3 張投影片')
        captions = [text for slide in slides for text in slide['texts'] if '｜' in text]
        self.assertEqual(captions, ['%d｜115.01.%02d｜說明 %d' % (n, n, n) for n in range(1, 6)], '圖說照順序一一對應')
        self.assertEqual([slide['texts'][0] for slide in slides], ['照片（第 %d／3 張）共 5 張' % n for n in (1, 2, 3)])
        for slide in slides:
            self.assertNotIn('photo:construction', slide['names'], '方框換成照片以後不留著（最後一張用不到的也拿掉）')
        self.assertEqual(slides[2]['names'].count('caption:construction'), 1, '最後一張只剩一個圖說')

    def test_photos_are_the_same_size_and_cropped_not_stretched(self):
        """同一頁的照片一樣大（0.5.0）：填滿方框、多的對稱裁掉、不變形。
        修前（0.4.0）是照比例縮進方框：橫的照片矮一截、直的窄一截，排起來參差不齊。"""
        output, _report = self._fill([_photo(1, LANDSCAPE), _photo(2, PORTRAIT)])
        first, second = read_slides(output)[0]['pictures']
        slot_width, slot_height = PHOTO_SLOT_SIZE
        for _name, _left, top, width, height in (first, second):
            self.assertEqual((top, width, height), (PHOTO_SLOT_TOP, slot_width, slot_height), '位置與大小＝方框')
        self.assertLess(first[1], second[1], '照左到右的順序放')
        crops = read_crops(output)
        cases = (('照片 1', LANDSCAPE, (0.25, 0, 0.25, 0)),     # 2：1 放進 1：1 的方框：左右各裁 1/4
                 ('照片 2', PORTRAIT, (0, 0.25, 0, 0.25)))      # 1：2：上下各裁 1/4
        for name, (image_width, image_height), expected in cases:
            left, top, right, bottom = crops[name]
            for got, want in zip((left, top, right, bottom), expected):
                self.assertAlmostEqual(got, want, places=3, msg=name)
            shown = (image_width * (1 - left - right)) / (image_height * (1 - top - bottom))
            self.assertAlmostEqual(shown, slot_width / slot_height, places=3, msg='%s 露出來的部分跟方框同比例＝不變形' % name)

    def test_no_photos_means_no_photo_slide(self):
        """一張照片都沒有：照片頁整張不出（0.4.0；修前出一張只寫「（無照片）」的投影片）。"""
        output, report = self._fill([])
        self.assertEqual(read_slides(output), [])
        self.assertEqual(report['dropped'], [['photo:construction']])
        self.assertEqual(report['photos'], {})

    def test_no_photos_next_to_a_table_leaves_a_note(self):
        """照片頁上還有一張有資料的表：這一張留著，照片的位置寫「（無照片）」。"""
        output, report = fill_presentation(make_photo_template(slots=2, with_table=True), PHOTO_VALUES,
                                           tables={'review': [{'name': '甲'}]}, photos={'construction': []})
        slide, = read_slides(output)
        self.assertEqual(report['photos'], {'construction': 0})
        self.assertEqual(report['dropped'], [])
        self.assertEqual(slide['pictures'], [])
        self.assertIn(NO_PHOTO_TEXT, slide['texts'])
        self.assertEqual(slide['names'].count('photo:construction'), 1, '只留第一個方框寫「（無照片）」')
        self.assertNotIn('caption:construction', slide['names'])
        self.assertFalse([text for text in slide['texts'] if '{{' in text])

    def _slide_files(self, output):
        """簡報檔裡的投影片檔名；順便確認整包沒有重複的檔名（重複的話 PowerPoint 打不開）。"""
        names = zipfile.ZipFile(io.BytesIO(output)).namelist()
        self.assertEqual(sorted(name for name in set(names) if names.count(name) > 1), [], '檔裡有重複的檔名')
        return sorted(name for name in names if name.startswith('ppt/slides/slide'))

    def test_added_pages_do_not_reuse_a_file_name_after_a_slide_is_left_out(self):
        """前面有一張沒資料不出、後面照片又要加頁：每張投影片各有自己的檔名、順序與內容都對（0.5.2）。

        修前（0.5.1）：加的那一頁跟結尾頁都叫 slide4.xml——2026-12-23 正式站中正橋產出的檔有兩個 slide12.xml，
        PowerPoint 打不開。"""
        cases = (
            ('不出一張、多一頁', [], 3, 2),
            ('不出一張、多兩頁', [], 5, 3),
            ('都有資料、多一頁', [{'no': '1', 'name': '甲', 'finalReviewResult': '合格'}], 3, 2),
        )
        for label, review, photo_count, photo_pages in cases:
            with self.subTest(label):
                output, report = fill_presentation(
                    make_drop_then_page_template(), {'project.name': '測試工程', 'photo.total': str(photo_count)},
                    tables={'review': review}, photos={'construction': [_photo(n) for n in range(1, photo_count + 1)]})
                expected = 2 + photo_pages + (1 if review else 0)
                self.assertEqual(self._slide_files(output), ['ppt/slides/slide%d.xml' % n for n in range(1, expected + 1)])
                slides = read_slides(output)
                self.assertEqual((len(slides), report['slides']), (expected, expected))
                self.assertEqual(report['dropped'], [] if review else [['table:review']])
                self.assertEqual(slides[0]['texts'], ['工程：測試工程'])
                self.assertEqual([slide['texts'][0] for slide in slides[-1 - photo_pages:-1]],
                                 ['照片（第 %d／%d 張）共 %d 張' % (n, photo_pages, photo_count)
                                  for n in range(1, photo_pages + 1)], '加的頁接在原本那張後面')
                self.assertEqual([name for slide in slides for name, *_rest in slide['pictures']],
                                 ['照片 %d' % n for n in range(1, photo_count + 1)])
                self.assertEqual(slides[-1]['texts'], [ENDING_TEXT], '結尾頁還是最後一張')

    def test_link_to_a_left_out_slide_still_produces_a_file(self):
        """目錄頁連到各章、其中一章這次沒資料沒出：照常出檔、檔名不重複（只重新編號播放的那幾張時，
        沒出的那一張舊檔名會跟新號碼撞，變成整份產不出來——0.5.2 上線前審查抓到）。"""
        template = make_drop_then_page_template(link_to_empty=True)
        values = {'project.name': '測試工程', 'photo.total': '3'}
        for label, photo_count, shown in (('沒有加頁', 1, 3), ('又加了一頁', 3, 4)):
            with self.subTest(label):
                output, report = fill_presentation(
                    template, values, tables={'review': []},
                    photos={'construction': [_photo(n) for n in range(1, photo_count + 1)]})
                # 沒出的那一張還被連著，留在檔裡、排在播放的那幾張後面
                self.assertEqual(self._slide_files(output), ['ppt/slides/slide%d.xml' % n for n in range(1, shown + 2)])
                slides = read_slides(output)
                self.assertEqual((len(slides), report['slides']), (shown, shown))
                self.assertFalse([slide for slide in slides if slide['tables']], '沒出的那一張不在播放的裡面')
                self.assertEqual(slides[-1]['texts'], [ENDING_TEXT])

    def test_duplicate_file_names_are_refused(self):
        """保險：整包裡還是有重複的檔名時報錯，不出 PowerPoint 打不開的檔。"""
        with patch.object(pptx_fill, 'SLIDE_PARTNAME', '/ppt/slides/slide1.xml%.0s'), \
                self.assertRaises(BriefingFillError) as caught:
            self._fill([_photo(number) for number in range(1, 4)])
        self.assertIn('重複的檔名（/ppt/slides/slide1.xml）', str(caught.exception))

    def test_caption_that_looks_like_a_token_is_printed_as_is(self):
        output, _report = self._fill([_photo(1, caption='{{project.name}}'), _photo(2, caption='{{no.such}}')])
        texts = read_slides(output)[0]['texts']
        self.assertIn('1｜115.01.01｜{{project.name}}', texts)
        self.assertIn('2｜115.01.02｜{{no.such}}', texts)

    def test_template_problems_are_refused(self):
        with self.assertRaises(BriefingFillError) as caught:
            fill_presentation(make_photo_template(), PHOTO_VALUES)
        self.assertIn('photo:construction', str(caught.exception))
        with self.assertRaises(BriefingFillError) as caught:
            self._fill([_photo(1)], orphan_caption=True)
        self.assertIn('caption:nothing', str(caught.exception))
        with self.assertRaises(BriefingFillError) as caught:
            fill_presentation(make_photo_template(slots=1, with_table=True), PHOTO_VALUES,
                              tables={'review': [{'name': '甲'}, {'name': '乙'}]}, photos={'construction': [_photo(1), _photo(2)]})
        self.assertIn('兩樣東西都放不下', str(caught.exception))

    def test_prepare_image_shrinks_turns_and_rejects(self):
        image, width, height = prepare_image(make_image(4000, 3000))
        self.assertEqual((width, height), (PHOTO_MAX_EDGE, PHOTO_MAX_EDGE * 3 // 4), '長邊縮到上限、比例不變')
        self.assertTrue(image.startswith(b'\xff\xd8'), '一律存成 JPEG')
        self.assertLess(len(image), len(make_image(4000, 3000)))
        _image, width, height = prepare_image(make_image(400, 200, orientation=6))
        self.assertEqual((width, height), (200, 400), '手機直拍的照片照 EXIF 轉正')
        image, _width, _height = prepare_image(make_image(100, 100, color=(10, 20, 30), fmt='PNG', mode='RGBA'))
        self.assertTrue(image.startswith(b'\xff\xd8'), '透明底的 PNG 也轉成 JPEG')
        for bad in (b'', b'not an image', b'%PDF-1.4 fake'):
            with self.assertRaises(BriefingFillError):
                prepare_image(bad)

    def test_scan_lists_photo_groups_and_line_chart_keeps_blanks(self):
        template = make_second_template()
        scan = scan_template(template)
        self.assertEqual(scan['photos'], ['construction'])
        self.assertEqual(scan['charts'], ['progress_curve'])
        self.assertEqual(scan['tables'], ['inspection', 'plan', 'rain', 'test', 'works'])
        self.assertIn('photo.caption', scan['tokens'])
        tables = {key: [] for key in scan['tables']}
        values = {token: 'x' for token in scan['tokens']}
        curve = {'categories': ['114/01', '114/02', '114/03'], 'series': [('預定', [10, 40, 100]), ('實際', [8, 35, None])]}
        output, report = fill_presentation(template, values, tables, {'progress_curve': curve}, {'construction': []})
        chart_slide = [slide for slide in read_slides(output) if slide['charts']][0]
        self.assertEqual(chart_slide['categories']['chart:progress_curve'], ['114/01', '114/02', '114/03'])
        self.assertEqual(chart_slide['charts']['chart:progress_curve'], {'預定': [10.0, 40.0, 100.0], '實際': [8.0, 35.0, None]},
                         '還沒發生的月份實際進度是空的（線不往下掉到 0）')
        self.assertEqual(report['charts'], {'progress_curve': 3})


COVER_NAME = '圖片 cover'


@tagged('post_install', '-at_install', 'construction_briefing')
class TestPptxFillImage(BaseCase):
    """單張圖片（0.4.0，封面照片）：放大到填滿方框、多的置中裁掉、不變形；沒有圖時方框留著、說明字清掉。"""

    def _fill(self, image, **kwargs):
        return fill_presentation(make_image_template(**kwargs), {'project.name': '測試工程'},
                                 tables={'review': []}, images={'cover': image})

    @staticmethod
    def _image(width, height):
        image, width, height = prepare_image(make_image(width, height))
        return {'image': image, 'width': width, 'height': height}

    def test_image_fills_the_slot_and_crops_the_overflow(self):
        left, top, width, height = IMAGE_SLOT                      # 3：1
        cases = (
            ('比方框高（2：1）：裁上下', (400, 200), (0, 1 / 6, 0, 1 / 6)),
            ('比方框扁（4：1）：裁左右', (800, 200), (1 / 8, 0, 1 / 8, 0)),
            ('比例一樣：不裁', (600, 200), (0, 0, 0, 0)),
        )
        for label, size, expected in cases:
            with self.subTest(label):
                output, report = self._fill(self._image(*size))
                slide, = read_slides(output)
                self.assertEqual(slide['pictures'], [(COVER_NAME, left, top, width, height)], '圖片的位置與大小＝方框')
                for got, want in zip(read_crops(output)[COVER_NAME], expected):
                    self.assertAlmostEqual(got, want, places=3)
                self.assertNotIn('image:cover', slide['names'], '方框換成圖片以後不留著')
                self.assertNotIn(IMAGE_SLOT_NOTE, slide['texts'])
                self.assertEqual(report['images'], {'cover': 1})

    def test_no_image_keeps_the_box_without_its_note(self):
        output, report = self._fill(None)
        slide, = read_slides(output)
        self.assertEqual(slide['pictures'], [])
        self.assertIn('image:cover', slide['names'], '方框留著（有底色，封面不會開天窗）')
        self.assertNotIn(IMAGE_SLOT_NOTE, slide['texts'], '裡面的說明字清掉')
        self.assertIn('工程：測試工程', slide['texts'])
        self.assertEqual((report['images'], report['dropped']), ({'cover': 0}, []), '封面沒有照片也要出')

    def test_image_does_not_keep_an_otherwise_empty_slide(self):
        """有沒有資料只看表格、圖表、照片組；單張圖片不算——同一張的表沒資料，有圖也不出。"""
        output, report = self._fill(self._image(400, 200), with_table=True)
        self.assertEqual(read_slides(output), [])
        self.assertEqual(report['dropped'], [['table:review']])

    def test_scan_lists_images_and_missing_data_is_refused(self):
        self.assertEqual(scan_template(make_image_template())['images'], ['cover'])
        self.assertEqual(scan_template(make_template())['images'], [])
        with self.assertRaises(BriefingFillError) as caught:
            fill_presentation(make_image_template(), {'project.name': '測試工程'})
        self.assertIn('image:cover', str(caught.exception))

    def test_loads_without_python_pptx_and_refuses_politely(self):
        """伺服器少了 python-pptx：這個檔照樣載入完（修前 import 就 ImportError，共用容器的每個站都起不來），
        讀底版與出檔才報白話的錯；照片縮圖只用 Pillow，照常。"""
        template = make_template()
        blocked = {name: None for name in sys.modules if name == 'pptx' or name.startswith('pptx.')}
        blocked['pptx'] = None
        package = pptx_fill.__name__.rpartition('.')[0]
        probe_name = package + '.pptx_fill_without_pptx'
        spec = importlib.util.spec_from_file_location(probe_name, pptx_fill.__file__)
        probe = importlib.util.module_from_spec(spec)
        # 畫統計圖的 pptx_charts 也要在沒有 python-pptx 的情況下重新載一次；測完把原本載好的放回去
        with patch.dict(sys.modules, blocked), patch.object(sys.modules[package], 'pptx_charts', None), \
                self.assertLogs(probe_name, 'WARNING'):
            sys.modules.pop(package + '.pptx_charts')
            spec.loader.exec_module(probe)
        self.assertIsInstance(probe.PPTX_IMPORT_ERROR, ImportError)
        for name, call in (('scan_template', lambda: probe.scan_template(template)),
                           ('fill_presentation', lambda: probe.fill_presentation(template, VALUES))):
            with self.subTest(name):
                with self.assertRaises(probe.BriefingFillError) as caught:
                    call()
                self.assertEqual(str(caught.exception), probe.NO_PPTX_MESSAGE)
        small = (400, 300)
        _image, width, height = probe.prepare_image(make_image(*small))
        self.assertEqual((width, height), small)

    def test_prepare_image_decodes_big_jpeg_small_and_skips_huge_others(self):
        """大照片不整張解開（修前照單全收，9000×9000 一張多吃約 300 MB）：JPEG 解碼時就縮小；
        解碼時縮不了的（PNG）超過 PHOTO_MAX_PIXELS 當成放不進，剛好在上限的照常縮。"""
        decoded = []
        original_thumbnail = Image.Image.thumbnail

        def spy(image, *args, **kwargs):
            decoded.append(image.size)
            return original_thumbnail(image, *args, **kwargs)

        big_jpeg = (6400, 4800)         # 超過 PHOTO_MAX_PIXELS，但 JPEG 解碼時就縮成一半以下
        with patch.object(Image.Image, 'thumbnail', spy):
            _image, width, height = prepare_image(make_image(*big_jpeg))
        self.assertEqual((width, height), (PHOTO_MAX_EDGE, PHOTO_MAX_EDGE * 3 // 4), '長邊縮到上限、比例不變')
        self.assertLessEqual(decoded[0][0], big_jpeg[0] // 2, '解碼出來的大小：%s' % decoded)
        panorama = (12000, 3000)        # 長條的全景照：短邊不大，倍率要照長邊算才縮得下來（0.5.1 第一版被跳過）
        _image, width, height = prepare_image(make_image(*panorama))
        self.assertEqual((width, height), (PHOTO_MAX_EDGE, PHOTO_MAX_EDGE * panorama[1] // panorama[0]))
        side = int(PHOTO_MAX_PIXELS ** 0.5)
        with self.assertRaises(BriefingFillError) as caught:
            prepare_image(make_image(side + 1, side, fmt='PNG'))
        self.assertIn('照片太大', str(caught.exception))
        _image, width, height = prepare_image(make_image(side, side, fmt='PNG'))
        self.assertEqual((width, height), (PHOTO_MAX_EDGE, PHOTO_MAX_EDGE), '剛好在上限的照常縮')
