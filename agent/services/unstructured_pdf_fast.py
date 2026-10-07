"""Lossless fast-element boundary for pinned Unstructured PDF partitioning.

Unstructured 0.18.32's list combiner can replace successive nested fragments
with ``initial_list_text + latest_fragment``, dropping earlier fragments. For
RAG, retaining all located elements is preferable to merging list items. No
text is invented, normalized away or merged across pages here.
"""

from __future__ import annotations

from contextlib import contextmanager
from threading import RLock

_PDF_PARTITION_LOCK = RLock()


@contextmanager
def preserve_pdf_elements(module, *, experimental_reading_order: bool = False):
    """Temporarily skip lossy list combining, restoring even on parse failure.

    This is a deliberately narrow shim around a pinned private API. All local
    PDF adapter calls serialize through this lock; sandbox processes still
    handle one file at a time. Do not use it around arbitrary plugin code.
    """
    from services.unstructured_material import ParserDependencyError

    with _PDF_PARTITION_LOCK:
        original = getattr(module, "_combine_list_elements", None)
        if not callable(original):
            raise ParserDependencyError("Unsupported Unstructured PDF list-combiner API")
        generator = getattr(module, "open_pdfminer_pages_generator", None)
        if experimental_reading_order and not callable(generator):
            raise ParserDependencyError("Unsupported Unstructured PDF page-generator API")

        def reordered_pages(*args, **kwargs):
            from services.pdf_reading_order import reordered_pdfminer_layout

            for page, layout in generator(*args, **kwargs):
                yield page, reordered_pdfminer_layout(layout)

        module._combine_list_elements = lambda elements, coordinate_system: elements
        if experimental_reading_order:
            module.open_pdfminer_pages_generator = reordered_pages
        try:
            yield
        finally:
            module._combine_list_elements = original
            if experimental_reading_order:
                module.open_pdfminer_pages_generator = generator
