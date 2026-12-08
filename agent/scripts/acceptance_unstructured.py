"""Offline native parser acceptance. All fixtures are synthetic, not user lectures."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from scripts.benchmark_material_parser import measure
from services.material_sandbox import process_with_deadline, verify_parser_runtime
from services.unstructured_material import (
    chunks_from_document,
    extract_document,
    preview_from_document,
    validate_document,
)


def text_pdf(path: Path) -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({NameObject('/Type'): NameObject('/Font'),
                             NameObject('/Subtype'): NameObject('/Type1'),
                             NameObject('/BaseFont'): NameObject('/Helvetica')})
    page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): DictionaryObject({
        NameObject('/F1'): writer._add_object(font),
    })})
    stream = DecodedStreamObject()
    stream.set_data(b'BT /F1 16 Tf 40 700 Td (Dijkstra shortest path requires nonnegative edge weights.) Tj ET')
    page[NameObject('/Contents')] = writer._add_object(stream)
    writer.write(path)


def main() -> None:
    verify_parser_runtime()
    with tempfile.TemporaryDirectory(prefix='native-parser-') as directory:
        root = Path(directory)
        text = root / 'text.pdf'
        text_pdf(text)
        image = Image.new('RGB', (1700, 2200), 'white')
        draw = ImageDraw.Draw(image)
        font = ImageFont.truetype('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc', 54)
        draw.text((100, 200), '图的遍历：广度优先搜索使用队列。', font=font, fill='black')
        draw.text((100, 320), 'Breadth first search uses a queue.', font=font, fill='black')
        scan = io.BytesIO()
        image.save(scan, format='PDF', resolution=150)
        scan.seek(0)
        writer = PdfWriter()
        writer.append(text)
        writer.append(PdfReader(scan))
        writer.add_blank_page(width=612, height=792)
        mixed = root / 'mixed.pdf'
        writer.write(mixed)
        document = extract_document(mixed)
        assert [s['locator'] for s in document['sections']] == ['page:1', 'page:2'], document
        assert 'Dijkstra' in document['sections'][0]['content']
        assert '广度优先搜索' in document['sections'][1]['content'], document
        assert 'queue' in document['sections'][1]['content'], document
        assert 'page:3:ocr_no_text' in document['warnings']
        assert all(c['locator'].startswith(('page:1;', 'page:2;')) for c in chunks_from_document(document)['chunks'])
        spool = root / 'spool'
        job = spool / 'signed-request'
        job.mkdir(parents=True)
        shutil.copy2(mixed, job / 'source.pdf')
        (job / 'parse-request.json').write_text(json.dumps({
            'attempt_id': 'native-acceptance', 'source_name': 'source.pdf',
            'source_sha256': hashlib.sha256(mixed.read_bytes()).hexdigest(),
        }))
        assert process_with_deadline(spool, 600)
        result = json.loads((job / 'parse-result.json').read_text())
        assert result['status'] == 'completed', result
        encoded = (job / 'extraction.json').read_bytes()
        assert hashlib.sha256(encoded).hexdigest() == result['extraction_sha256']
        assert validate_document(json.loads(encoded)) == document
        timed = spool / 'deadline-request'
        timed.mkdir()
        (timed / 'source.txt').write_text('Test local parser timeout.')
        (timed / 'parse-request.json').write_text(json.dumps({
            'attempt_id': 'deadline-acceptance', 'source_name': 'source.txt',
            'source_sha256': hashlib.sha256((timed / 'source.txt').read_bytes()).hexdigest(),
        }))
        assert process_with_deadline(spool, 0.01)
        assert json.loads((timed / 'parse-result.json').read_text())['error_code'] == 'material_parse_timeout'
        scan.seek(0)
        scanned = root / 'scanned.pdf'
        scanned.write_bytes(scan.read())
        results = [measure(text), measure(scanned), measure(mixed)]

        from docx import Document
        from pptx import Presentation
        from pptx.util import Inches

        docx = root / 'long.docx'
        word = Document()
        word.add_heading('First chapter', level=1)
        for _ in range(180):
            word.add_paragraph('This is a course paragraph describing graph search and queue traversal. ' * 12)
        word.add_heading('Final chapter', level=1)
        word.add_paragraph('FINAL_DOCX_ANCHOR explains the final chapter of this course.')
        word.save(docx)
        pptx = root / 'long.pptx'
        deck = Presentation()
        for number in range(80):
            slide = deck.slides.add_slide(deck.slide_layouts[6])
            slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(5)).text = (
                f'Slide {number + 1}\n' + 'Graph traversal uses a visited set and a queue. ' * 40
                + (' FINAL_PPTX_ANCHOR' if number == 79 else '')
            )
        deck.save(pptx)
        for path, anchor in ((docx, 'FINAL_DOCX_ANCHOR'), (pptx, 'FINAL_PPTX_ANCHOR')):
            complete = extract_document(path)
            assert complete['total_chars'] > 100_000
            assert len(preview_from_document(complete)['raw_text']) == 100_000
            assert any(anchor in c['content'] for c in chunks_from_document(complete)['chunks'])
            if path == pptx:
                assert complete['sections'][-1]['locator'] == 'slide:80'
            results.append(measure(path))
        for suffix in ('md', 'txt'):
            path = root / f'course.{suffix}'
            path.write_text('# Graph search\n\nBreadth first search uses a queue to visit vertices.\n', encoding='utf-8')
            assert 'queue' in str(extract_document(path))
            results.append(measure(path))
        print(json.dumps({'fixture_kind': 'synthetic', 'native_checks': 'passed',
                          'chinese_ocr_text': document['sections'][1]['content'],
                          'measurements': results}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
