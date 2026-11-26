"""Extract ordered picture and text blocks in the opt-in Docling environment."""

import base64
import io
import json
import sys

from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.base_models import ConversionStatus, DocumentStream, InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import DocItemLabel, PictureItem, TextItem


def extract(kind, content):
    format_ = InputFormat(kind)
    options = PdfPipelineOptions(
        generate_page_images=True,
        generate_picture_images=True,
        images_scale=2.0,
        do_ocr=False,
        do_table_structure=False,
        do_picture_description=False,
        enable_remote_services=False,
        accelerator_options=AcceleratorOptions(device=AcceleratorDevice.CPU, num_threads=4),
    )
    converter = DocumentConverter(
        allowed_formats=[format_],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)},
    )
    result = converter.convert(DocumentStream(name=f"source.{kind}", stream=io.BytesIO(content)), max_num_pages=16)
    if result.status != ConversionStatus.SUCCESS:
        raise ValueError("incomplete conversion")

    blocks = []
    picture_bytes = 0
    text_chars = 0
    picture_count = 0
    for item, _ in result.document.iterate_items():
        if isinstance(item, PictureItem):
            bitmap = item.get_image(result.document)
            picture_count += 1
            if bitmap is None or bitmap.width * bitmap.height > 4_000_000 or picture_count > 16:
                raise ValueError("picture unavailable or too large")
            png = io.BytesIO()
            bitmap.save(png, format="PNG")
            picture_bytes += png.tell()
            if picture_bytes > 8_000_000:
                raise ValueError("picture payload too large")
            location = {}
            if item.prov:
                location = {"page": item.prov[0].page_no, "bbox": item.prov[0].bbox.model_dump(mode="json")}
            blocks.append({"png": base64.b64encode(png.getvalue()).decode("ascii"), "location": location})
        elif isinstance(item, TextItem):
            if item.label not in {DocItemLabel.TEXT, DocItemLabel.PARAGRAPH, DocItemLabel.TITLE,
                                  DocItemLabel.SECTION_HEADER, DocItemLabel.CAPTION}:
                raise ValueError("unsupported text structure")
            text_chars += len(item.text)
            if text_chars > 100_000:
                raise ValueError("text payload too large")
            blocks.append({"text": item.text, "heading": item.label in {DocItemLabel.TITLE, DocItemLabel.SECTION_HEADER}})
        else:
            raise ValueError("unsupported structure")
        if len(blocks) > 512:
            raise ValueError("too many blocks")
    return blocks


if __name__ == "__main__":
    payload = sys.stdin.buffer.read(2_000_001)
    if len(payload) > 2_000_000:
        raise SystemExit(1)
    json.dump(extract(sys.argv[1], payload), sys.stdout, ensure_ascii=True)
