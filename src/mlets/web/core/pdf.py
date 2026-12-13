"""Server-side PDF rendering.

WeasyPrint turns the same HTML the screen shows into a print document. The
templates carry a print stylesheet, so the PDF and the browser's own print
output agree.
"""

from __future__ import annotations

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.template.loader import render_to_string


def render_pdf_bytes(
    request: HttpRequest | None, template: str, context: dict
) -> bytes:
    """Render a template to PDF bytes, for attaching to an email."""
    from weasyprint import HTML

    html = render_to_string(template, context, request=request)
    document = HTML(string=html, base_url=str(settings.BASE_DIR))
    return document.write_pdf()


def render_pdf(
    request: HttpRequest,
    template: str,
    context: dict,
    filename: str,
    *,
    inline: bool = True,
) -> HttpResponse:
    document = render_pdf_bytes(request, template, context)
    disposition = "inline" if inline else "attachment"
    response = HttpResponse(document, content_type="application/pdf")
    response["Content-Disposition"] = f'{disposition}; filename="{filename}"'
    return response


def csv_response(text: str, filename: str) -> HttpResponse:
    response = HttpResponse(text, content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
