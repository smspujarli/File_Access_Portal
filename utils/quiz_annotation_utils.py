import base64
import binascii
from io import BytesIO
import json
import os
from pathlib import Path

from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


MAX_ANNOTATION_BYTES = 5 * 1024 * 1024
MAX_PAGE_IMAGE_BYTES = 6 * 1024 * 1024
MAX_FINAL_IMAGE_BYTES = 40 * 1024 * 1024
MAX_ANNOTATION_OBJECTS = 2500
ALLOWED_FABRIC_OBJECTS = {"ellipse", "group", "i-text", "line", "path", "text", "textbox"}


def annotation_storage_dir(upload_root, teacher_id, quiz_id, submission_id):
    return (
        Path(upload_root)
        / f"teacher_{teacher_id}"
        / f"quiz_{quiz_id}"
        / f"submission_{submission_id}"
    )


def atomic_write_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def validate_annotation_data(value):
    if not isinstance(value, dict) or value.get("version") != 1:
        raise ValueError("Invalid annotation document.")
    pages = value.get("pages")
    if not isinstance(pages, dict):
        raise ValueError("Invalid annotation pages.")

    object_count = 0
    for page_number, page_data in pages.items():
        if not str(page_number).isdigit() or not isinstance(page_data, dict):
            raise ValueError("Invalid annotation page.")
        width = page_data.get("width")
        height = page_data.get("height")
        fabric_data = page_data.get("fabric", {})
        if not isinstance(width, (int, float)) or not isinstance(height, (int, float)) or width <= 0 or height <= 0:
            raise ValueError("Invalid annotation page dimensions.")
        if not isinstance(fabric_data, dict) or not isinstance(fabric_data.get("objects", []), list):
            raise ValueError("Invalid annotation objects.")
        objects = fabric_data.get("objects", [])
        object_count += len(objects)
        pending = list(objects)
        while pending:
            annotation_object = pending.pop()
            if not isinstance(annotation_object, dict) or annotation_object.get("type") not in ALLOWED_FABRIC_OBJECTS:
                raise ValueError("Unsupported annotation object.")
            text = annotation_object.get("text")
            if text is not None and (not isinstance(text, str) or len(text) > 500):
                raise ValueError("Annotation remarks must be 500 characters or fewer.")
            path = annotation_object.get("path")
            if path is not None and (not isinstance(path, list) or len(path) > 20000):
                raise ValueError("One pen stroke is too complex.")
            children = annotation_object.get("objects", [])
            if children:
                if not isinstance(children, list):
                    raise ValueError("Invalid grouped annotation.")
                object_count += len(children)
                pending.extend(children)

    if object_count > MAX_ANNOTATION_OBJECTS:
        raise ValueError("This response contains too many annotation objects.")
    encoded = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(encoded) > MAX_ANNOTATION_BYTES:
        raise ValueError("The annotation draft is too large.")
    return value


def decode_page_images(page_images, page_count):
    if not isinstance(page_images, dict):
        raise ValueError("Invalid finalized page images.")
    decoded = {}
    total_size = 0
    for raw_page_number, data_url in page_images.items():
        try:
            page_number = int(raw_page_number)
        except (TypeError, ValueError):
            raise ValueError("Invalid finalized page number.") from None
        if page_number < 1 or page_number > page_count:
            raise ValueError("Finalized page number is outside the PDF.")
        if not isinstance(data_url, str) or not data_url.startswith("data:image/png;base64,"):
            raise ValueError("Finalized annotations must be PNG images.")
        try:
            image_bytes = base64.b64decode(data_url.split(",", 1)[1], validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("Invalid finalized annotation image.") from None
        if len(image_bytes) > MAX_PAGE_IMAGE_BYTES:
            raise ValueError("One annotation page is too large.")
        total_size += len(image_bytes)
        if total_size > MAX_FINAL_IMAGE_BYTES:
            raise ValueError("The finalized annotation is too large.")
        if not image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Invalid PNG annotation image.")
        decoded[page_number] = image_bytes
    return decoded


def build_annotated_pdf(base_pdf_path, page_images, output_path):
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(str(base_pdf_path))
    decoded_images = decode_page_images(page_images, len(reader.pages))
    writer = PdfWriter()

    for page_number, page in enumerate(reader.pages, start=1):
        image_bytes = decoded_images.get(page_number)
        if image_bytes:
            width = float(page.mediabox.width)
            height = float(page.mediabox.height)
            overlay_buffer = BytesIO()
            overlay = canvas.Canvas(overlay_buffer, pagesize=(width, height))
            overlay.drawImage(
                ImageReader(BytesIO(image_bytes)),
                0,
                0,
                width=width,
                height=height,
                preserveAspectRatio=False,
                mask="auto",
            )
            overlay.save()
            overlay_buffer.seek(0)
            page.merge_page(PdfReader(overlay_buffer).pages[0])
        writer.add_page(page)

    output = BytesIO()
    writer.write(output)
    atomic_write_bytes(output_path, output.getvalue())
