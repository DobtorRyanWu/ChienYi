# -*- coding: utf-8 -*-
"""查核簡報：把資料填進 pptx 底版（只用 python-pptx，不碰 Odoo，可以單獨測）。

1209 會議老闆：「我直接按一個輸出，他就會…簡報出來」「每個元件都是要可以被編輯的」——
所以做法是「拿公司自己的簡報當底版抽換」，產出來的文字、表格、圖表都還是 PowerPoint 的原生元件。

底版怎麼準備（每家公司自己的簡報檔整理一次）：

* 文字：要換的地方寫 ``{{代號}}``，例如 ``{{project.name}}``。PowerPoint 常把一段字拆成好幾段
  （中途換過字型、被拼字檢查切開），代號被拆開也換得到；換進去的字沿用代號開頭那一段的字型。
* 表格：在「選取窗格」把表格命名成 ``table:名稱``。表頭照畫；資料列畫幾列，一張投影片就放幾筆——
  第一列資料列的每一格寫 ``{{row.欄位}}``，其餘資料列只是佔位置（會換成第一列的樣子）。
  資料比一張放得下的多，那一張投影片會自動複製成第二張、第三張……同一張上可以寫
  ``{{page.no}}``、``{{page.total}}``（第幾張／共幾張）。
* 圖表：在「選取窗格」把圖表命名成 ``chart:名稱``。只換類別與數值，樣式、顏色、標籤設定都留著。
* 照片：要放照片的位置各畫一個方框，全部命名成 ``photo:名稱``（一張投影片畫幾個，就放幾張）；
  每個方框的圖說另外畫一個文字框、命名成 ``caption:名稱``，裡面寫 ``{{photo.欄位}}``（例如 ``{{photo.date}} {{photo.caption}}``）。
  方框與圖說都照「由上到下、由左到右」的順序一一對應。照片照比例縮進方框裡、置中，不裁切；產出後是 PowerPoint 的圖片，可以換、可以裁。
  照片比一張放得下的多，那一張會自動加頁（跟表格一樣）；最後一張用不到的方框與圖說會拿掉。
* 單張圖片（封面照片這一類）：畫一個方框、命名成 ``image:名稱``。圖片照比例放大到填滿方框、多出來的裁掉（在 PowerPoint 裡
  可以調整裁剪範圍）；這次沒有圖片時方框留著、裡面的說明字清掉。
* 加放的統計圖：畫一個方框、命名成 ``extra:chart``，標題寫 ``{{extra.title}}``、說明寫 ``{{extra.subtitle}}``。有幾張圖就出幾張投影片，
  沒有加放就整張不出。底版沒有這一張時，照底版裡最寬的那張圖表頁做一張（同樣的標題、版面配置），放在結尾頁前面。
* 加頁時的頁次：``{{page.label}}``——只有一張時是空白，兩張以上是「（1／3）」這種。

沒有資料的那一張不出：一張投影片上的表格、圖表、照片組（單張圖片不算）全部都沒有資料時，整張拿掉——
上台報告用的簡報，不放一張只寫「無資料」的投影片。只有一部分沒資料時那一張照出：空的表格留一列寫「（無資料）」、
空的圖表拿掉。拿掉了哪幾張記在報告的 dropped。

產出前檢查：還有沒換掉的 ``{{…}}``、底版要的表格或圖表沒有資料，都報錯不出檔
（寧可不出，也不要把代號印在簡報上交出去）。
"""
import copy
import functools
import io
import logging
import re
import warnings
import zipfile

from lxml import etree
from PIL import Image, ImageOps

from .pptx_charts import draw_statistics_chart

# python-pptx 是外部套件，Odoo 只在「安裝」這個模組時檢查有沒有它，平常載入不查。這裡直接 import 的話，
# 伺服器容器重建後少了它，模組一載入就 ImportError、整個站（共用容器的每個站）都起不來（2026-12-22 換版前審查）。
# 所以沒有它也讓這個檔載入完，只在真的要讀寫 pptx（scan_template、fill_presentation）時報錯。
try:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.opc.constants import CONTENT_TYPE as CT, RELATIONSHIP_TYPE as RT
    from pptx.opc.packuri import PackURI
    from pptx.oxml import parse_xml
    from pptx.oxml.ns import qn
    from pptx.shapes.group import GroupShape
    from pptx.util import Pt
except ImportError as error:
    PPTX_IMPORT_ERROR = error
    Presentation = CategoryChartData = CT = RT = PackURI = parse_xml = qn = GroupShape = Pt = None
else:
    PPTX_IMPORT_ERROR = None

TOKEN_RE = re.compile(r'\{\{\s*([A-Za-z0-9_.]+)\s*\}\}')
TABLE_PREFIX = 'table:'
CHART_PREFIX = 'chart:'
PHOTO_PREFIX = 'photo:'
CAPTION_PREFIX = 'caption:'
IMAGE_PREFIX = 'image:'
ROW_PREFIX = 'row.'
PHOTO_TOKEN_PREFIX = 'photo.'
PAGE_NO = 'page.no'
PAGE_TOTAL = 'page.total'
PAGE_LABEL = 'page.label'
# 加放的統計圖（0.6.0）
EXTRA_CHART_SLOT = 'extra:chart'
EXTRA_TITLE = 'extra.title'
EXTRA_SUBTITLE = 'extra.subtitle'
EXTRA_NAME = '加放 %d'
EXTRA_BOX_RATIO = (0.05, 0.2, 0.9, 0.7)     # 底版連一張圖表頁都沒有時，圖放在版面的哪裡（左、上、寬、高）
EXTRA_TITLE_BOX_RATIO = (0.05, 0.04, 0.9, 0.08)
EXTRA_SUBTITLE_BOX_RATIO = (0.05, 0.12, 0.9, 0.06)
EXTRA_TITLE_SIZE, EXTRA_SUBTITLE_SIZE = 28, 18
PAGE_LABEL_FORMAT = '（%d／%d）'         # 一樣東西分好幾張時標在標題後面；只有一張時是空白
NO_DATA_TEXT = '（無資料）'
NO_PHOTO_TEXT = '（無照片）'
# 照片放進簡報以前先縮小：手機原圖一張 3～8 MB，十幾張就讓簡報檔大到寄不出去。長邊縮到這麼多像素（投影片上一格約 9 公分寬，
# 1600 像素印出來也夠清楚），一律存成 JPEG。
PHOTO_MAX_EDGE = 1600
# 解碼後的像素上限：照片要整張解開才能縮小，解開吃的記憶體跟像素數成正比（2026-12-22 在開發站量：9000×9000 的 PNG
# 多吃約 308 MB；正式站六個站共用一個容器，一張就會連累別站）。JPEG 解碼時就先縮小（draft，見 prepare_image），
# 手機原圖（8064×6048）解開後也只有兩千多像素寬，碰不到這個上限；擋到的是 PNG 這類解碼時縮不了的大圖。
# 2,500 萬像素（6000×4000 的相機原圖算得進來）同一天實量：5000×5000 的 PNG 多吃約 117 MB、透明底的約 212 MB。
PHOTO_MAX_PIXELS = 25_000_000
PHOTO_TOO_BIG_MESSAGE = '照片太大（%d×%d 像素，上限 %d 萬像素），跳過'
PIXELS_PER_WAN = 10_000
PHOTO_JPEG_QUALITY = 85
PHOTO_BACKGROUND = (255, 255, 255)      # 透明底的圖（PNG）轉 JPEG 時墊白底
PHOTO_PICTURE_NAME = '照片 %d'
IMAGE_PICTURE_NAME = '圖片 %s'
BYTES_PER_MB = 1024 * 1024
# 底版解開後的總量上限。pptx 是壓縮檔，幾百 KB 的檔解開可以有幾百 MB，python-pptx 又是整包讀進記憶體。
# 這裡看的是壓縮檔自己宣告的大小：擋得住誤傳的大檔，擋不住故意把大小寫假的檔——現在只有系統管理員能上傳；
# 要開放給別人上傳以前，得改成實際邊解邊算。
MAX_UNPACKED_BYTES = 200 * BYTES_PER_MB
# 其中的 XML（投影片、版面、圖表…）另外設一個小得多的上限：XML 讀進來會展開成物件，吃的記憶體是檔案大小的十倍上下
# （50 MB 的投影片 XML 實測多吃約 640 MB）。真實的 46 張查核簡報 XML 合計 2.5 MB，20 MB 是它的八倍。
# 用副檔名認 XML：一樣擋不住故意把 XML 取成別種檔名的檔。
MAX_XML_BYTES = 20 * BYTES_PER_MB
XML_SUFFIXES = ('.xml', '.rels', '.vml')
CANNOT_OPEN_MESSAGE = '底版打不開，請確認它是 .pptx 檔（不是 .ppt，也沒有加密碼）。（%s）'
BROKEN_MESSAGE = '底版裡面有壞掉的地方，系統讀不了；請用 PowerPoint 打開它、另存成一份新的 .pptx 再上傳。'
TOO_BIG_MESSAGE = '底版解開後有 %d MB，超過上限 %d MB；請把很大的圖片或影片拿掉再上傳。'
TOO_MUCH_XML_MESSAGE = '底版不算圖片的內容解開後有 %d MB，超過上限 %d MB；一般的簡報不會這麼大，請確認這個檔。'
NO_PPTX_MESSAGE = '伺服器少了產出簡報要用的元件（python-pptx），現在不能讀底版、也不能產出簡報；請聯絡系統管理員。'
SLIDE_PARTNAME = '/ppt/slides/slide%d.xml'
DUPLICATE_PART_MESSAGE = '產出的簡報裡有重複的檔名（%s），PowerPoint 會打不開，所以沒有出檔；請把底版交給系統管理員檢查。'
LINE_BREAK_AS = '　'            # 換進去的字如果有換行，改成全形空白（一段文字裡的換行 PowerPoint 不認）
SHAPE_TREE_FIXED_CHILDREN = 2   # spTree 的頭兩個子元素是群組本身的屬性，不是圖形
STAND_IN_MARK = 'briefingOriginalTag'       # 暫時記在元素上的原本圖型，換完資料就拿掉
if PPTX_IMPORT_ERROR is None:
    # 複製投影片時要跟著改的關聯代號屬性（圖片、連結）
    REL_ATTRIBUTES = (qn('r:embed'), qn('r:link'), qn('r:id'), qn('r:pict'))
    # 複製投影片時不複製的關聯：版面配置由新投影片自己帶、備忘稿不帶
    SKIP_REL_TYPES = (RT.SLIDE_LAYOUT, RT.NOTES_SLIDE)
    # 這幾種關聯指向「每張投影片自己一份」的東西（圖表有自己的資料檔），共用同一份會互相蓋掉，所以不自動加頁
    UNSHARABLE_REL_TYPES = (RT.CHART,)
    # python-pptx 認不得的立體圖型（換資料時會丟 ValueError），資料的結構跟平面版一樣：
    # 換資料的那一下先把它當平面版處理，換完改回原本的圖型（樣式、立體設定都不動）
    PLOT_TAG_STAND_INS = {
        qn('c:pie3DChart'): qn('c:pieChart'),
        qn('c:bar3DChart'): qn('c:barChart'),
        qn('c:line3DChart'): qn('c:lineChart'),
    }
else:
    # 沒有 python-pptx：這幾個用不到（scan_template、fill_presentation 一開頭就報 NO_PPTX_MESSAGE），留空讓檔案載入得完
    REL_ATTRIBUTES, SKIP_REL_TYPES, UNSHARABLE_REL_TYPES, PLOT_TAG_STAND_INS = (), (), (), {}


_logger = logging.getLogger(__name__)
if PPTX_IMPORT_ERROR is not None:
    _logger.warning('查核簡報：伺服器沒有 python-pptx（%s），讀底版與產出簡報會報錯；其他功能照常', PPTX_IMPORT_ERROR)


class BriefingFillError(Exception):
    """底版或資料有問題、不能出檔。訊息是給操作的人看的白話。"""


def iter_shapes(shapes):
    """走過所有圖形，群組裡面的也算。"""
    for shape in shapes:
        yield shape
        if isinstance(shape, GroupShape):
            yield from iter_shapes(shape.shapes)


def _paragraphs(shape):
    """這個圖形裡所有的段落：文字框的，加上表格每一格的。"""
    if getattr(shape, 'has_text_frame', False) and shape.has_text_frame:
        yield from shape.text_frame.paragraphs
    if getattr(shape, 'has_table', False) and shape.has_table:
        for row in shape.table.rows:
            for cell in row.cells:
                yield from cell.text_frame.paragraphs


def _clean(value):
    if value is None or value is False:
        return ''
    return str(value).replace('\r\n', '\n').replace('\r', '\n').replace('\n', LINE_BREAK_AS)


def substitute_runs(runs, lookup):
    """把一段文字（好幾個 run）裡的代號換掉。lookup(代號) 回字串，或回 None 表示不認得（原樣留著）。

    代號可能橫跨好幾個 run：換進去的字放在代號開頭那個 run，中間的 run 清空，結尾那個 run 留下代號之後的字。
    換過的位置不再往回看（資料本身剛好長得像代號時，不會被當成代號再換一次）。
    回傳 (換掉了哪些代號, 不認得的代號)；不認得的只算底版原本寫的，換進去的資料長得像代號不算。
    """
    used, unknown = [], []
    search_from = 0
    while True:
        texts = [run.text for run in runs]
        joined = ''.join(texts)
        match, value = None, None
        for candidate in TOKEN_RE.finditer(joined, search_from):
            value = lookup(candidate.group(1))
            if value is not None:
                match = candidate
                break
            unknown.append(candidate.group(1))
            search_from = candidate.end()
        if match is None:
            return used, unknown
        value = _clean(value)
        position = 0
        first = last = None
        for index, text in enumerate(texts):
            if first is None and match.start() < position + len(text):
                first, first_offset = index, match.start() - position
            if first is not None and match.end() <= position + len(text):
                last, last_offset = index, match.end() - position
                break
            position += len(text)
        if first == last:
            runs[first].text = texts[first][:first_offset] + value + texts[first][last_offset:]
        else:
            runs[first].text = texts[first][:first_offset] + value
            for index in range(first + 1, last):
                runs[index].text = ''
            runs[last].text = texts[last][last_offset:]
        used.append(match.group(1))
        search_from = match.start() + len(value)


def _substitute_shape(shape, lookup):
    used, unknown = [], []
    for paragraph in _paragraphs(shape):
        done, missing = substitute_runs(paragraph.runs, lookup)
        used.extend(done)
        unknown.extend(missing)
    return used, unknown


def _named(slide, prefix):
    """這一張上名字是「前綴＋名稱」的圖形：[(名稱, 圖形)]"""
    found = []
    for shape in iter_shapes(slide.shapes):
        name = (shape.name or '').strip()
        if name.startswith(prefix) and name[len(prefix):].strip():
            found.append((name[len(prefix):].strip(), shape))
    return found


# ── 表格 ────────────────────────────────────────────────────────────────
def _table_pattern(key, shape):
    """表格的資料列從哪一列開始、一張放幾列。回 (第一列資料列的位置, 一張幾列)。"""
    if not getattr(shape, 'has_table', False) or not shape.has_table:
        raise BriefingFillError('底版裡名字是「%s%s」的東西不是表格。' % (TABLE_PREFIX, key))
    rows = list(shape.table.rows)
    for index, row in enumerate(rows):
        text = ''.join(cell.text_frame.text for cell in row.cells)
        if any(name.startswith(ROW_PREFIX) for name in TOKEN_RE.findall(text)):
            return index, len(rows) - index
    raise BriefingFillError(
        '底版的表格「%s%s」找不到資料列：請在第一列資料列的格子裡寫 {{row.欄位}}。' % (TABLE_PREFIX, key))


def _fill_table(shape, pattern_index, page_rows, lookup):
    """把這一張的資料列換成 page_rows（每筆一個 dict）。沒有資料時留一列寫「（無資料）」。"""
    table = shape.table
    tbl = table._tbl
    rows = list(tbl.tr_lst)
    pattern = copy.deepcopy(rows[pattern_index])
    for tr in rows[pattern_index:]:
        tbl.remove(tr)
    data = list(page_rows) or [None]
    for _ in data:
        tbl.append(copy.deepcopy(pattern))
    used, unknown = [], []
    for row, values in zip(list(table.rows)[pattern_index:], data):
        def row_lookup(name, values=values):
            if name.startswith(ROW_PREFIX):
                if values is None:
                    return ''
                key = name[len(ROW_PREFIX):]
                return values[key] if key in values else None
            return lookup(name)
        for cell in row.cells:
            for paragraph in cell.text_frame.paragraphs:
                done, missing = substitute_runs(paragraph.runs, row_lookup)
                used.extend(done)
                unknown.extend(missing)
        if values is None:
            first = row.cells[0].text_frame.paragraphs[0]
            if first.runs:
                first.runs[0].text = NO_DATA_TEXT
            else:
                first.add_run().text = NO_DATA_TEXT
    # 表頭那幾列也可能寫了代號
    for row in list(table.rows)[:pattern_index]:
        for cell in row.cells:
            for paragraph in cell.text_frame.paragraphs:
                done, missing = substitute_runs(paragraph.runs, lookup)
                used.extend(done)
                unknown.extend(missing)
    return used, unknown


# ── 複製投影片（表格一張放不下時加頁）──────────────────────────────────
def clone_slide(presentation, source, position, leave_out=()):
    """複製一張投影片，放到第 position 張（0 起）。圖片與連結跟著複製；有圖表的不能複製。

    leave_out：不要複製的圖形元素（加放統計圖時借用現成的圖表頁，只要它的標題與裝飾，不要它的圖和表）。
    """
    new = presentation.slides.add_slide(source.slide_layout)
    tree = new.shapes._spTree
    for element in list(tree)[SHAPE_TREE_FIXED_CHILDREN:]:
        tree.remove(element)
    rel_map = {}
    for rel in source.part.rels.values():
        if rel.reltype in SKIP_REL_TYPES or (leave_out and rel.reltype in UNSHARABLE_REL_TYPES):
            continue
        if rel.reltype in UNSHARABLE_REL_TYPES:
            raise BriefingFillError('底版裡要自動加頁的那一張（有資料很多的表格）上面還放了圖表；請把圖表移到別張。')
        if rel.is_external:
            rel_map[rel.rId] = new.part.relate_to(rel.target_ref, rel.reltype, is_external=True)
        else:
            rel_map[rel.rId] = new.part.relate_to(rel.target_part, rel.reltype)
    for element in list(source.shapes._spTree)[SHAPE_TREE_FIXED_CHILDREN:]:
        if any(element is skipped for skipped in leave_out):
            continue
        copied = copy.deepcopy(element)
        for node in copied.iter():
            for attribute in REL_ATTRIBUTES:
                value = node.get(attribute)
                if value in rel_map:
                    node.set(attribute, rel_map[value])
        tree.append(copied)
    slide_ids = presentation.slides._sldIdLst
    moved = slide_ids[-1]
    slide_ids.remove(moved)
    slide_ids.insert(position, moved)
    return new


# ── 照片 ────────────────────────────────────────────────────────────────
def prepare_image(content):
    """照片位元組 → (縮好的 JPEG 位元組, 寬, 高)。打不開、不是圖片、大得不合理都丟 BriefingFillError。

    照手機記的方向轉正（不然直拍的照片會躺著）；長邊超過 PHOTO_MAX_EDGE 就等比例縮小。
    JPEG 在解碼時就縮小（draft：直接解成 1/2、1/4 或 1/8 大小，不先整張解開）；解開後仍超過 PHOTO_MAX_PIXELS 的圖當成放不進。
    """
    try:
        with warnings.catch_warnings():
            # 像素多到 Pillow 提出警告的圖（解開要吃幾百 MB 記憶體）當成打不開
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(content))
            # 這時還只讀了檔頭；draft 只對 JPEG 有作用，解出來不小於要的大小（下面的 thumbnail 再縮到剛好）。
            # 要的大小是「長邊縮到 PHOTO_MAX_EDGE 之後」的寬高：Pillow 依寬、高各自的倍數取小的那個縮，
            # 直接要 1600×1600 的話，長條的全景照（12000×3000）短邊只有 3000，幾乎縮不到、解開後超過上限被跳過。
            scale = max(image.width, image.height) / PHOTO_MAX_EDGE
            if scale > 1:
                image.draft('RGB', (max(1, int(image.width / scale)), max(1, int(image.height / scale))))
            if image.width * image.height > PHOTO_MAX_PIXELS:
                raise BriefingFillError(PHOTO_TOO_BIG_MESSAGE % (image.width, image.height,
                                                                 PHOTO_MAX_PIXELS // PIXELS_PER_WAN))
            image = ImageOps.exif_transpose(image)
            if image.mode in ('RGBA', 'LA', 'P'):
                image = image.convert('RGBA')
                flat = Image.new('RGB', image.size, PHOTO_BACKGROUND)
                flat.paste(image, mask=image.split()[-1])
                image = flat
            elif image.mode != 'RGB':
                image = image.convert('RGB')
            image.thumbnail((PHOTO_MAX_EDGE, PHOTO_MAX_EDGE), Image.LANCZOS)
            output = io.BytesIO()
            image.save(output, 'JPEG', quality=PHOTO_JPEG_QUALITY)
            return output.getvalue(), image.width, image.height
    except BriefingFillError:
        raise
    except Exception as error:
        raise BriefingFillError('照片打不開（%s）' % error)


def _reading_order(shapes):
    """由上到下、由左到右。同一排的方框上緣會差一點點，所以先照上緣分排（差不到半個方框高算同一排）。"""
    shapes = sorted(shapes, key=lambda shape: (shape.top or 0, shape.left or 0))
    rows = []
    for shape in shapes:
        if rows and (shape.top or 0) - (rows[-1][0].top or 0) < (rows[-1][0].height or 0) / 2:
            rows[-1].append(shape)
        else:
            rows.append([shape])
    return [shape for row in rows for shape in sorted(row, key=lambda item: item.left or 0)]


def _grouped(slide, prefix):
    """這一張上同一個名字的圖形收在一起：{名稱: [圖形…（閱讀順序）]}"""
    groups = {}
    for key, shape in _named(slide, prefix):
        groups.setdefault(key, []).append(shape)
    return {key: _reading_order(shapes) for key, shapes in groups.items()}


def _remove_shape(shape):
    shape._element.getparent().remove(shape._element)


def _fill_photos(slide, key, slots, captions, page_photos, lookup, number_from):
    """把這一張的照片方框換成照片（page_photos：[{'image': JPEG 位元組, 'width', 'height', 其餘欄位給圖說用}]）。
    每張都填滿自己的方框、多的裁掉，所以同一頁的照片一樣大。

    回 (寫了幾張, 換掉的代號, 不認得的代號)。用不到的方框與圖說拿掉；一張都沒有時第一個方框留著寫「（無照片）」。
    """
    used, unknown = [], []
    for index, slot in enumerate(slots):
        caption = captions[index] if index < len(captions) else None
        photo = page_photos[index] if index < len(page_photos) else None
        if photo is None:
            if index == 0 and not page_photos and getattr(slot, 'has_text_frame', False) and slot.has_text_frame:
                slot.text_frame.paragraphs[0].text = NO_PHOTO_TEXT
            else:
                _remove_shape(slot)
            if caption is not None:
                _remove_shape(caption)
            continue
        # 填滿方框、多的裁掉（0.5.0；之前是照比例縮進方框，比例不同的照片大小不一，一頁六格排起來參差不齊）
        _place_picture(slide, slot, photo, PHOTO_PICTURE_NAME % (number_from + index))
        if caption is not None:
            def photo_lookup(name, photo=photo):
                if name.startswith(PHOTO_TOKEN_PREFIX):
                    field = name[len(PHOTO_TOKEN_PREFIX):]
                    return photo[field] if field in photo and field not in ('image', 'width', 'height') else None
                return lookup(name)
            done, missing = _substitute_shape(caption, photo_lookup)
            used.extend(done)
            unknown.extend(missing)
    for caption in captions[len(slots):]:               # 圖說比方框多：多的拿掉
        _remove_shape(caption)
    return min(len(page_photos), len(slots)), used, unknown


def _place_picture(slide, slot, image, name):
    """把方框換成圖片：照比例放大到填滿方框、多出來的裁掉（置中）。不變形；裁掉的部分還在檔案裡，
    在 PowerPoint 用「裁剪」可以把要看的地方拉回來。image：{'image': JPEG 位元組, 'width', 'height'}。"""
    picture = slide.shapes.add_picture(io.BytesIO(image['image']), slot.left, slot.top, slot.width, slot.height)
    picture.name = name
    slot_ratio = slot.width / slot.height
    image_ratio = image['width'] / image['height']
    if image_ratio > slot_ratio:                        # 圖比方框扁：裁左右
        hidden = (1 - slot_ratio / image_ratio) / 2
        picture.crop_left = picture.crop_right = hidden
    elif image_ratio < slot_ratio:                      # 圖比方框高：裁上下
        hidden = (1 - image_ratio / slot_ratio) / 2
        picture.crop_top = picture.crop_bottom = hidden
    slot._element.addprevious(picture._element)         # 放在方框原本的層次（不蓋住上面的字）
    _remove_shape(slot)
    return picture


def _fill_image(slide, key, slot, image):
    """把方框換成圖片（填滿方框、多的裁掉）。image 是 None 時方框留著、只把裡面的說明字清掉。

    回 放了幾張（0 或 1）。
    """
    if not image:
        if getattr(slot, 'has_text_frame', False) and slot.has_text_frame:
            for paragraph in slot.text_frame.paragraphs:
                for run in paragraph.runs:
                    run.text = ''
        return 0
    _place_picture(slide, slot, image, IMAGE_PICTURE_NAME % key)
    return 1


# ── 圖表 ────────────────────────────────────────────────────────────────
def _chart_is_empty(data):
    """這張圖沒有東西可畫：沒有類別、沒有數列，或每一個數值都是空的或 0。"""
    categories = list((data or {}).get('categories') or [])
    series = list((data or {}).get('series') or [])
    if not categories or not series:
        return True
    return not any(value for _name, values in series for value in values)


def _remove_chart(slide, shape):
    """把圖表從這一張拿掉（連同它的資料檔，不留在簡報檔裡）。"""
    rel_id = shape._element.chart_rId
    _remove_shape(shape)
    slide.part.drop_rel(rel_id)


def _drop_slide(presentation, slide):
    """把這一張從簡報拿掉（它的圖、圖表跟著不存進檔）。"""
    slide_ids = presentation.slides._sldIdLst
    target = slide.slide_id                 # 先記下來：拿掉以後就問不到這一張的編號了
    for slide_id in list(slide_ids):
        if slide_id.id == target:
            slide_ids.remove(slide_id)
            presentation.part.drop_rel(slide_id.rId)
            return


def _renumber_slides(presentation):
    """存檔前把投影片的檔名照播放順序重新編成 slide1、slide2……，並確認整包沒有重複的檔名。

    python-pptx 加頁時檔名用「目前張數＋1」，沒資料的張數先拿掉以後會撞到還在的那幾張：檔照樣存得出來，
    PowerPoint 打不開（2026-12-23 正式站中正橋：加頁的照片跟結尾頁都叫 slide12.xml）。
    拿掉的那一張如果還被別張用超連結指著（目錄頁連到各章），會留在檔裡、只是不播放，PowerPoint 照樣開得了；
    把它接在後面編號，不然它的舊檔名會跟新編的號碼撞。
    """
    shown = [presentation.part.related_part(slide_id.rId) for slide_id in presentation.slides._sldIdLst]
    parts = list(presentation.part.package.iter_parts())
    linked_only = [part for part in parts if part.content_type == CT.PML_SLIDE and part not in shown]
    for number, part in enumerate(shown + linked_only, 1):
        part.partname = PackURI(SLIDE_PARTNAME % number)
    seen, repeated = set(), set()
    for part in parts:
        name = str(part.partname).lower()               # 檔名不分大小寫（OPC 規格）
        (repeated if name in seen else seen).add(name)
    if repeated:
        raise BriefingFillError(DUPLICATE_PART_MESSAGE % '、'.join(sorted(repeated)))


def _fill_chart(key, shape, data):
    if not getattr(shape, 'has_chart', False) or not shape.has_chart:
        raise BriefingFillError('底版裡名字是「%s%s」的東西不是圖表。' % (CHART_PREFIX, key))
    categories = list(data.get('categories') or [])
    series = list(data.get('series') or [])
    if not categories or not series:
        raise BriefingFillError('圖表「%s%s」沒有資料可以畫。' % (CHART_PREFIX, key))
    chart_data = CategoryChartData()
    chart_data.categories = categories
    for name, values in series:
        values = list(values)
        if len(values) != len(categories):
            raise BriefingFillError('圖表「%s%s」的數列「%s」筆數跟類別對不上。' % (CHART_PREFIX, key, name))
        chart_data.add_series(name, values)
    try:
        _replace_chart_data(shape, chart_data)
    except BriefingFillError:
        raise
    except Exception as error:
        raise BriefingFillError(
            '圖表「%s%s」的圖型換不了資料，請在底版把它改成一般的圓餅圖或長條圖。（%s）' % (CHART_PREFIX, key, error))
    return len(categories)


def _replace_chart_data(shape, chart_data):
    """換圖表的資料。立體圖型（PLOT_TAG_STAND_INS）先當成平面版換，換完改回來。"""
    part = shape.chart_part
    stand_ins = list(part._element.iter(*PLOT_TAG_STAND_INS))
    if not stand_ins:
        part.chart.replace_data(chart_data)
        return
    for element in stand_ins:
        element.set(STAND_IN_MARK, element.tag)
        element.tag = PLOT_TAG_STAND_INS[element.tag]
    # 重新解析一次：python-pptx 是在解析時決定每個元素用哪個類別，只改標籤名稱它還是認不得
    part._element = parse_xml(etree.tostring(part._element))
    try:
        part.chart.replace_data(chart_data)
    finally:
        for element in part._element.iter(*PLOT_TAG_STAND_INS.values()):
            original = element.attrib.pop(STAND_IN_MARK, None)
            if original:
                element.tag = original


# ── 加放的統計圖 ────────────────────────────────────────────────────────
def _extra_slot(slide):
    """這一張上命名成 extra:chart 的方框；沒有回 None。"""
    return next((shape for shape in iter_shapes(slide.shapes) if (shape.name or '').strip() == EXTRA_CHART_SLOT), None)


def _has_data_shapes(slide):
    return any(_named(slide, prefix) for prefix in (TABLE_PREFIX, CHART_PREFIX, PHOTO_PREFIX))


def _write_text(shape, text):
    """把圖形裡的字整個換成 text，沿用原本第一段字的字型。"""
    paragraphs = shape.text_frame.paragraphs
    for paragraph in paragraphs[1:]:
        paragraph._p.getparent().remove(paragraph._p)
    runs = paragraphs[0].runs
    if not runs:
        paragraphs[0].text = text
        return
    runs[0].text = text
    for run in runs[1:]:
        run._r.getparent().remove(run._r)


def _box_of(presentation, ratios):
    width, height = presentation.slide_width, presentation.slide_height
    return int(width * ratios[0]), int(height * ratios[1]), int(width * ratios[2]), int(height * ratios[3])


def _group_has_data(shape):
    """這是一個群組、裡面有圖表或表格：借頁時整個群組不帶（圖表的內容不能跟著複製，帶過去檔案會壞）。"""
    return isinstance(shape, GroupShape) and any(
        (getattr(inner, 'has_chart', False) and inner.has_chart) or (getattr(inner, 'has_table', False) and inner.has_table)
        for inner in iter_shapes(shape.shapes))


def _add_extra_pattern(presentation):
    """底版沒有 extra:chart 那一張：借底版裡圖最寬的那張圖表頁做一張（留標題、裝飾與版面配置，拿掉它的圖、表和其他說明）。

    放在結尾頁前面（最後一張沒有表、圖、照片就當它是結尾頁），底版的其他張都不動。
    """
    slides = list(presentation.slides)
    position = len(slides)
    if len(slides) > 1 and not _has_data_shapes(slides[-1]) and _extra_slot(slides[-1]) is None:
        position -= 1
    # 一樣寬的取後面那一張：前面的圖表頁常常屬於某一章（頁首會標出章名），後面的統計頁才是通用的版面
    # 只借直接放在投影片上的圖：群組裡的圖，位置是相對群組的，而且整個群組會被一起複製（圖表複製不了，會變壞檔）
    donors = [(shape.width or 0, index, slide, shape) for index, slide in enumerate(slides)
              for shape in slide.shapes
              if (shape.name or '').strip().startswith(CHART_PREFIX)
              and getattr(shape, 'has_chart', False) and shape.has_chart and shape.width and shape.height]
    if donors:
        _width, _index, donor, chart = max(donors, key=lambda item: item[:2])
        box = (chart.left, chart.top, chart.width, chart.height)
        texts = [shape for shape in donor.shapes if shape.has_text_frame and shape.text_frame.text.strip()]
        title = donor.shapes.title if donor.shapes.title is not None else (texts[0] if texts else None)
        # 標題以外、在圖上方的第一段字拿來寫期間與合計；其餘的說明（圖下方的註記、別的小標）不要
        above = [shape for shape in texts if title is None or shape.shape_id != title.shape_id]
        above = [shape for shape in _reading_order(above) if shape.top is None or shape.top < chart.top]
        subtitle = above[0] if above else None
        keep = {shape.shape_id for shape in (title, subtitle) if shape is not None}
        leave_out = [shape._element for shape in donor.shapes
                     if shape.shape_id not in keep and (
                         shape in texts or (getattr(shape, 'has_table', False) and shape.has_table)
                         or (getattr(shape, 'has_chart', False) and shape.has_chart)
                         or _group_has_data(shape)
                         or (shape.name or '').startswith((PHOTO_PREFIX, CAPTION_PREFIX, IMAGE_PREFIX)))]
        ids = tuple(shape.shape_id if shape is not None else None for shape in (title, subtitle))
        pattern = clone_slide(presentation, donor, position, leave_out=leave_out or (None,))
        by_id = {shape.shape_id: shape for shape in pattern.shapes}
        title, subtitle = (by_id.get(number) for number in ids)
    else:
        layout = slides[-1].slide_layout if slides else presentation.slide_layouts[0]
        pattern = presentation.slides.add_slide(layout)
        for shape in list(pattern.placeholders):
            _remove_shape(shape)
        slide_ids = presentation.slides._sldIdLst
        moved = slide_ids[-1]
        slide_ids.remove(moved)
        slide_ids.insert(position, moved)
        box, title, subtitle = _box_of(presentation, EXTRA_BOX_RATIO), None, None
    for shape, token, ratios, size in ((title, EXTRA_TITLE, EXTRA_TITLE_BOX_RATIO, EXTRA_TITLE_SIZE),
                                       (subtitle, EXTRA_SUBTITLE, EXTRA_SUBTITLE_BOX_RATIO, EXTRA_SUBTITLE_SIZE)):
        if shape is None:
            shape = pattern.shapes.add_textbox(*_box_of(presentation, ratios))
            shape.text_frame.paragraphs[0].add_run().font.size = Pt(size)
        _write_text(shape, '{{%s}}' % token)
    slot = pattern.shapes.add_textbox(*box)
    slot.name = EXTRA_CHART_SLOT
    return pattern


def _fill_extra(slide, extra, number, lookup):
    """把 extra:chart 的方框換成統計圖，並換掉標題與說明的代號。回 (換掉的代號, 不認得的代號)。"""
    values = {EXTRA_TITLE: extra['title'], EXTRA_SUBTITLE: extra['subtitle']}
    slot = _extra_slot(slide)
    box = (slot.left, slot.top, slot.width, slot.height)
    _remove_shape(slot)
    used, unknown = [], []
    for shape in list(iter_shapes(slide.shapes)):
        done, missing = _substitute_shape(shape, lambda name: values[name] if name in values else lookup(name))
        used.extend(done)
        unknown.extend(missing)
    draw_statistics_chart(slide, box, extra['type'], extra['data'], EXTRA_NAME % number)
    return used, unknown


# ── 對外 ────────────────────────────────────────────────────────────────
def _plain_errors(function):
    """底版是外面來的檔：python-pptx 走到壞掉的部件會丟各種例外，一律換成看得懂的錯誤（原始錯誤留在 log）。"""
    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        if PPTX_IMPORT_ERROR is not None:
            raise BriefingFillError(NO_PPTX_MESSAGE)
        try:
            return function(*args, **kwargs)
        except (BriefingFillError, MemoryError):
            raise
        except Exception as error:
            _logger.warning('查核簡報底版讀到一半出錯：%s', error, exc_info=True)
            raise BriefingFillError(BROKEN_MESSAGE) from error
    return wrapper


@_plain_errors
def scan_template(content):
    """讀底版，回它用到的東西：{'tokens', 'tables', 'charts', 'photos', 'images': [名稱…], 'slides': 張數}。讀不了就報錯。"""
    presentation = _open(content)
    tokens, tables, charts, photos, images = [], [], [], [], []
    for slide in presentation.slides:
        for shape in iter_shapes(slide.shapes):
            for paragraph in _paragraphs(shape):
                tokens.extend(TOKEN_RE.findall(''.join(run.text for run in paragraph.runs)))
        tables.extend(key for key, _shape in _named(slide, TABLE_PREFIX))
        charts.extend(key for key, _shape in _named(slide, CHART_PREFIX))
        photos.extend(key for key, _shape in _named(slide, PHOTO_PREFIX))
        images.extend(key for key, _shape in _named(slide, IMAGE_PREFIX))
    unique = lambda items: sorted(set(items))     # noqa: E731
    return {'tokens': unique(tokens), 'tables': unique(tables), 'charts': unique(charts), 'photos': unique(photos),
            'images': unique(images), 'slides': len(presentation.slides)}


def _check_unpacked_size(content):
    """打開以前先看解開後有多大，太大就不讀。"""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as package:
            sizes = [(info.filename.lower(), info.file_size) for info in package.infolist()]
    except Exception as error:
        raise BriefingFillError(CANNOT_OPEN_MESSAGE % error)
    unpacked = sum(size for _name, size in sizes)
    if unpacked > MAX_UNPACKED_BYTES:
        raise BriefingFillError(TOO_BIG_MESSAGE % (unpacked // BYTES_PER_MB, MAX_UNPACKED_BYTES // BYTES_PER_MB))
    xml_bytes = sum(size for name, size in sizes if name.endswith(XML_SUFFIXES))
    if xml_bytes > MAX_XML_BYTES:
        raise BriefingFillError(TOO_MUCH_XML_MESSAGE % (xml_bytes // BYTES_PER_MB, MAX_XML_BYTES // BYTES_PER_MB))


def _open(content):
    _check_unpacked_size(content)
    try:
        return Presentation(io.BytesIO(content))
    except Exception as error:
        raise BriefingFillError(CANNOT_OPEN_MESSAGE % error)


@_plain_errors
def fill_presentation(content, values, tables=None, charts=None, photos=None, images=None, extras=None):
    """把資料填進底版。

    content：底版 pptx 的位元組。values：{代號: 字}。tables：{名稱: [每筆一個 {欄位: 字}]}。
    charts：{名稱: {'categories': [...], 'series': [(數列名稱, [數值…]), …]}}（數值可以是 None＝那一點不畫）。
    photos：{名稱: [{'image': prepare_image 縮好的 JPEG, 'width', 'height', 其餘欄位給圖說的 {{photo.欄位}}}]}。
    images：{名稱: {'image': prepare_image 縮好的 JPEG, 'width', 'height'}，或 None＝這次沒有圖}。
    extras：加放的統計圖 [{'title', 'subtitle', 'type'（bar／pie／radar）, 'data'（儀表板 get_dash_chart_data 的回傳）}]，一張圖一張投影片。
    回 (產出的 pptx 位元組, 報告)；報告＝{'slides': 張數, 'extras': 加放了幾張圖, 'tables': {名稱: 寫了幾筆}, 'charts': {名稱: 幾個類別},
    'photos': {名稱: 放了幾張}, 'images': {名稱: 放了幾張}, 'tokens': [換掉的代號…],
    'dropped': [因為沒有資料而沒出的那幾張，各是哪些東西沒資料：['table:plan'], …]}。
    呼叫的人用報告核對「上游有幾筆、這裡就寫幾筆」。
    """
    tables = tables or {}
    charts = charts or {}
    photos = photos or {}
    images = images or {}
    extras = list(extras or ())
    presentation = _open(content)
    if extras and not any(_extra_slot(slide) is not None for slide in presentation.slides):
        _add_extra_pattern(presentation)
    report = {'tables': {}, 'charts': {}, 'photos': {}, 'images': {}, 'tokens': [], 'dropped': [], 'extras': 0}
    unknown = []                    # [(投影片 id, 代號)]：底版寫了、但系統不認得的

    def value_lookup(name):
        return values[name] if name in values else None

    originals = list(presentation.slides)
    position = 0
    for slide in originals:
        if _extra_slot(slide) is not None:
            if not extras or report['extras']:          # 沒有加放；或底版放了兩張 extra:chart，只用第一張
                _drop_slide(presentation, slide)
                report['dropped'].append([EXTRA_CHART_SLOT])
                continue
            pages = [slide] + [clone_slide(presentation, slide, position + number) for number in range(1, len(extras))]
            for number, (page, extra) in enumerate(zip(pages, extras), 1):
                done, missing = _fill_extra(page, extra, number, value_lookup)
                report['tokens'].extend(done)
                unknown.extend((page.slide_id, name) for name in missing)
                report['extras'] += 1
            position += len(pages)
            continue
        named_tables = _named(slide, TABLE_PREFIX)
        named_charts = _named(slide, CHART_PREFIX)
        for key, _shape in named_tables:
            if key not in tables:
                raise BriefingFillError('底版有表格「%s%s」，但這次沒有這張表的資料。' % (TABLE_PREFIX, key))
        for key, _shape in named_charts:
            if key not in charts:
                raise BriefingFillError('底版有圖表「%s%s」，但這次沒有這張圖的資料。' % (CHART_PREFIX, key))
        photo_slots = _grouped(slide, PHOTO_PREFIX)
        for key in photo_slots:
            if key not in photos:
                raise BriefingFillError('底版有照片位置「%s%s」，但這次沒有這一組照片的資料。' % (PHOTO_PREFIX, key))
        for key in _grouped(slide, CAPTION_PREFIX):
            if key not in photo_slots:
                raise BriefingFillError('底版有圖說「%s%s」，但同一張上沒有「%s%s」的照片位置。' % (CAPTION_PREFIX, key, PHOTO_PREFIX, key))
        named_images = _named(slide, IMAGE_PREFIX)
        for key, _shape in named_images:
            if key not in images:
                raise BriefingFillError('底版有圖片位置「%s%s」，但這次沒有這張圖的資料。' % (IMAGE_PREFIX, key))
        patterns = {key: _table_pattern(key, shape) for key, shape in named_tables}
        # 這一張上的表格、圖表、照片組全部沒有資料：整張不出（單張圖片不算——封面沒有照片也要出）
        emptiness = ([(TABLE_PREFIX + key, not tables[key]) for key, _shape in named_tables]
                     + [(CHART_PREFIX + key, _chart_is_empty(charts[key])) for key, _shape in named_charts]
                     + [(PHOTO_PREFIX + key, not photos[key]) for key in photo_slots])
        if emptiness and all(empty for _name, empty in emptiness):
            _drop_slide(presentation, slide)
            report['dropped'].append(sorted(name for name, _empty in emptiness))
            continue
        # 每張表、每組照片要幾張投影片才放得完；同一張投影片上最多只能有一樣東西要加頁
        pages_of = {key: max(1, -(-len(tables[key]) // patterns[key][1])) for key, _shape in named_tables}
        photo_pages_of = {key: max(1, -(-len(photos[key]) // len(slots))) for key, slots in photo_slots.items()}
        overflow = ([TABLE_PREFIX + key for key, pages in pages_of.items() if pages > 1]
                    + [PHOTO_PREFIX + key for key, pages in photo_pages_of.items() if pages > 1])
        if len(overflow) > 1:
            raise BriefingFillError(
                '底版同一張投影片上有兩樣東西都放不下（%s），請把它們分到不同張。' % '、'.join(sorted(overflow)))
        total = max(list(pages_of.values()) + list(photo_pages_of.values()), default=1)
        pages = [slide]
        for extra in range(1, total):
            pages.append(clone_slide(presentation, slide, position + extra))
        for page_index, page in enumerate(pages):
            page_values = {PAGE_NO: str(page_index + 1), PAGE_TOTAL: str(total),
                           PAGE_LABEL: PAGE_LABEL_FORMAT % (page_index + 1, total) if total > 1 else ''}

            def lookup(name, page_values=page_values):
                return page_values[name] if name in page_values else value_lookup(name)
            page_tables = dict(_named(page, TABLE_PREFIX))
            for key, _shape in named_tables:
                pattern_index, per_page = patterns[key]
                # 不用加頁的表只寫在第一張；跟著被複製出去的那幾張上留「（無資料）」會誤導，所以也寫同一份
                rows = tables[key]
                chunk = rows[page_index * per_page:(page_index + 1) * per_page] if pages_of[key] > 1 else rows
                done, missing = _fill_table(page_tables[key], pattern_index, chunk, lookup)
                report['tokens'].extend(done)
                unknown.extend((page.slide_id, name) for name in missing)
                if page_index == 0 or pages_of[key] > 1:
                    report['tables'][key] = report['tables'].get(key, 0) + len(chunk)
            table_ids = {id(shape._element) for shape in page_tables.values()}
            # 照片：先換（圖說裡的 {{photo.欄位}} 在這裡換掉），換好的圖說不再當一般文字看（照片說明剛好長得像代號時不會被誤判）
            page_slots = _grouped(page, PHOTO_PREFIX)
            page_captions = _grouped(page, CAPTION_PREFIX)
            for key in photo_slots:
                slots, captions = page_slots[key], page_captions.get(key, [])
                per_page = len(slots)
                rows = photos[key]
                first = page_index * per_page if photo_pages_of[key] > 1 else 0
                chunk = rows[first:first + per_page]
                table_ids.update(id(shape._element) for shape in captions)
                written, done, missing = _fill_photos(page, key, slots, captions, chunk, lookup, first + 1)
                report['tokens'].extend(done)
                unknown.extend((page.slide_id, name) for name in missing)
                if page_index == 0 or photo_pages_of[key] > 1:
                    report['photos'][key] = report['photos'].get(key, 0) + written
            for key, slot in _named(page, IMAGE_PREFIX):
                placed = _fill_image(page, key, slot, images[key])
                if page_index == 0:
                    report['images'][key] = report['images'].get(key, 0) + placed
            for shape in iter_shapes(page.shapes):
                if id(shape._element) not in table_ids:
                    done, missing = _substitute_shape(shape, lookup)
                    report['tokens'].extend(done)
                    unknown.extend((page.slide_id, name) for name in missing)
            if page_index == 0:
                for key, shape in named_charts:
                    if _chart_is_empty(charts[key]):
                        # 這一張因為別的東西有資料而留著：空的圖表拿掉，不留底版的示意數字
                        _remove_chart(page, shape)
                        report['charts'][key] = 0
                    else:
                        report['charts'][key] = _fill_chart(key, shape, charts[key])
        position += total

    if unknown:
        number_of = {slide.slide_id: number for number, slide in enumerate(presentation.slides, 1)}
        leftovers = sorted({(number_of.get(slide_id, 0), name) for slide_id, name in unknown})
        raise BriefingFillError('底版裡有系統不認得的代號，沒有出檔：%s' % '、'.join(
            '第 %d 張 {{%s}}' % item for item in leftovers))

    report['slides'] = len(presentation.slides)
    report['tokens'] = sorted(set(report['tokens']))
    _renumber_slides(presentation)
    output = io.BytesIO()
    presentation.save(output)
    return output.getvalue(), report
