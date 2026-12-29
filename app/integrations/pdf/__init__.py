"""PDF generation adapters built with ReportLab."""

from app.integrations.pdf.receipt_pdf import generate_fee_payment_receipt_pdf, generate_fee_receipt_pdf
from app.integrations.pdf.report_card_pdf import generate_report_card_pdf

__all__ = [
    "generate_fee_receipt_pdf",
    "generate_fee_payment_receipt_pdf",
    "generate_report_card_pdf",
]
