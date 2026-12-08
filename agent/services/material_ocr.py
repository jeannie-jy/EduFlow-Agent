"""Local page-text OCR for Unstructured; deliberately no layout/table inference.

Upstream word-to-paragraph grouping drops unspaced CJK when hOCR words do not
match whitespace tokens. Keep Tesseract's full page text as one located region.
"""

from __future__ import annotations

import numpy as np
from unstructured.partition.utils.ocr_models.tesseract_ocr import OCRAgentTesseract
from unstructured_inference.inference.layoutelement import LayoutElements


class PageTextOCRAgent(OCRAgentTesseract):
    def get_layout_elements_from_image(self, image) -> LayoutElements:
        content = self.get_text_from_image(image).strip()
        coords = [[0, 0, image.width, image.height]] if content else []
        return LayoutElements(
            element_coords=np.asarray(coords, dtype=float).reshape((-1, 4)),
            texts=np.asarray([content] if content else [], dtype=str),
            element_class_ids=np.zeros(1 if content else 0, dtype=int),
            element_class_id_map={0: "UncategorizedText"},
        )
