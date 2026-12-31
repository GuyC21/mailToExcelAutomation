"""Content-addressed mock transcriptions for bundled sample supplier documents.

Maps SHA-256 content digests of the five canonical sample PDFs to faithful
structured transcriptions (including deliberate supplier arithmetic, VAT, and
missing-field defects). Keeping this catalog in its own module isolates static
fixture data from ``MockProvider`` orchestration logic and enables realistic,
zero-token demonstrations in offline and live Demo Visitor environments.
"""
import copy
from typing import Any, Dict, Optional

_MOCK_NOTE = "נתוני דמה (Mock) – חילוץ מדומה ללא מפתח API לספק AI"

_SAMPLE_CATALOG_BY_SHA256: Dict[str, Dict[str, Any]] = {
    # 1. טופס התחשבנות ספק - מדי-פארם בע_מ.pdf (Valid)
    "09778b9ac6dd1c61a5d335285ea81a6cbe97e2652cab6b85992b0aa3062f455c": {
        "document_type": "טופס התחשבנות",
        "document_number": "MP-2026-0894",
        "document_date": "2026-09-15",
        "billing_period_start": "2026-08-01",
        "billing_period_end": "2026-08-31",
        "due_date": None,
        "supplier_name": 'מדי-פארם ציוד רפואי וסיעודי בע"מ',
        "supplier_tax_id": "514892031",
        "customer_name": 'בילינגסטרים שירותי סיעוד ורפואה בע"מ',
        "currency": "ILS",
        "payment_terms": "שוטף + 30",
        "line_items": [
            {
                "line_number": 1,
                "service_date": "2026-08-04",
                "description": "ערכות ציוד סיעודי מתכלה - אספקה חודשית מרוכזת",
                "quantity": 25.0,
                "unit_price": 320.0,
                "line_total": 8000.0,
            },
            {
                "line_number": 2,
                "service_date": "2026-08-28",
                "description": "תחזוקה תקופתית וכיול מכשירי ניטור ומדדי לחץ דם",
                "quantity": 12.0,
                "unit_price": 250.0,
                "line_total": 3000.0,
            },
            {
                "line_number": 3,
                "service_date": "2026-08-20",
                "description": "השכרת מיטות סיעודיות חשמליות ומזרני לחץ דינמיים",
                "quantity": 8.0,
                "unit_price": 450.0,
                "line_total": 3600.0,
            },
            {
                "line_number": 4,
                "service_date": "2026-09-28",
                "description": "מילוי ואספקה דחופה של מחוליי ובלוני חמצן",
                "quantity": 5.0,
                "unit_price": 280.0,
                "line_total": 1400.0,
            },
        ],
        "subtotal": 16000.0,
        "vat_rate": 17.0,
        "vat_amount": 2720.0,
        "total_amount": 18720.0,
        "extraction_notes": [_MOCK_NOTE],
    },
    # 2. טופס התחשבנות 2 (תקין - עיצוב שונה) - ש.ל.ה הסעות רפואיות.pdf (Valid)
    "5e1dd9236f7bf8c8eafbadd9dc6a52902f9bd697c1fecf4048484a50b07c7536": {
        "document_type": "מסמך התחשבנות ספק מוסדי",
        "document_number": "SLH-88421",
        "document_date": "2026-08-30",
        "billing_period_start": None,
        "billing_period_end": None,
        "due_date": None,
        "supplier_name": 'ש.ל.ה שירותי לוגיסטיקה והסעות רפואיות בע"מ',
        "supplier_tax_id": "512998410",
        "customer_name": "BillingStream",
        "currency": "ILS",
        "payment_terms": "שוטף + 45",
        "line_items": [
            {
                "line_number": 1,
                "service_date": None,
                "description": "הסעת מטופלים בכיסאות גלגלים",
                "quantity": 18.0,
                "unit_price": 350.0,
                "line_total": 6300.0,
            },
            {
                "line_number": 2,
                "service_date": None,
                "description": "שינוע דגימות מעבדה וציוד סטרילי בקירור (8-2 מעלות)",
                "quantity": 22.0,
                "unit_price": 150.0,
                "line_total": 3300.0,
            },
            {
                "line_number": 3,
                "service_date": None,
                "description": "הזנקת חירום לילית - פינוי מטופל בליווי חובש",
                "quantity": 2.0,
                "unit_price": 700.0,
                "line_total": 1400.0,
            },
        ],
        "subtotal": 11000.0,
        "vat_rate": 17.0,
        "vat_amount": 1870.0,
        "total_amount": 12870.0,
        "extraction_notes": [_MOCK_NOTE],
    },
    # 3. טופס התחשבנות 3 (תקול - אי התאמה בחישוב) - קלין-טק כביסה.pdf (Subtotal & Total Mismatch)
    "ff9b82c5ce224d52b57feb1625b114a71af97ed86186d912434730d5d73db9cd": {
        "document_type": "טופס התחשבנות חודשי",
        "document_number": "CT-2026-409",
        "document_date": "2026-09-10",
        "billing_period_start": None,
        "billing_period_end": None,
        "due_date": None,
        "supplier_name": 'קלין-טק שירותי כביסה וסטריליזציה למוסדות בע"מ',
        "supplier_tax_id": "515602119",
        "customer_name": 'בילינגסטרים שירותי סיעוד ורפואה בע"מ',
        "currency": "ILS",
        "payment_terms": None,
        "line_items": [
            {
                "line_number": 1,
                "service_date": "2026-08-07",
                "description": 'כביסה וחיטוי תרמי של מצעים, סדינים ומגבות (לפי משקל בק"ג)',
                "quantity": 1200.0,
                "unit_price": 6.5,
                "line_total": 7800.0,
            },
            {
                "line_number": 2,
                "service_date": "2026-08-15",
                "description": "ניקוי יבש, חיטוי וגיהוץ מדי צוות רפואי וסיעודי (יחידות)",
                "quantity": 150.0,
                "unit_price": 18.0,
                "line_total": 2700.0,
            },
            {
                "line_number": 3,
                "service_date": "2026-08-23",
                "description": "טיפול מיוחד בכביסה מזוהמת ואריזת ואקום לחדרי בידוד",
                "quantity": 80.0,
                "unit_price": 25.0,
                "line_total": 2000.0,
            },
            {
                "line_number": 4,
                "service_date": "2026-08-31",
                "description": "דמי הובלה, איסוף, והפצה שבועיים במשאית ייעודית (4 סבבים)",
                "quantity": 4.0,
                "unit_price": 400.0,
                "line_total": 1600.0,
            },
        ],
        "subtotal": 12500.0,
        "vat_rate": 17.0,
        "vat_amount": 2125.0,
        "total_amount": 15625.0,
        "extraction_notes": [_MOCK_NOTE],
    },
    # 4. טופס התחשבנות 4 (תקול - חוסר שדות וערכים לא מספריים) - א.ב. מיזוג.pdf (Missing Fields & Non-Numeric)
    "7e7105d5cc73a94edde9b68ebf8ca7d0cb18fd3b15e5dfc0b88b28852e181470": {
        "document_type": "טופס התחשבנות זמני",
        "document_number": None,
        "document_date": None,
        "billing_period_start": None,
        "billing_period_end": None,
        "due_date": None,
        "supplier_name": "א.ב. הנדסת מיזוג אוויר ואחזקת מבנים",
        "supplier_tax_id": "039481221",
        "customer_name": 'גולדנקייר שירותי סיעוד ורפואה בע"מ',
        "currency": "ILS",
        "payment_terms": None,
        "line_items": [
            {
                "line_number": 1,
                "service_date": "2026-08-03",
                "description": "החלפת מדחס מרכזי במערכת צ'ילר ראשית כולל פירוק והרכבה",
                "quantity": 1.0,
                "unit_price": 6400.0,
                "line_total": 6400.0,
            },
            {
                "line_number": 2,
                "service_date": "2026-08-11",
                "description": "ניקוי סוללות, שטיפת פילטרים וחיטוי תעלות ב-35 חדרי אשפוז",
                "quantity": 35.0,
                "unit_price": 90.0,
                "line_total": 3150.0,
            },
            {
                "line_number": 3,
                "service_date": "2026-08-26",
                "description": "איתור דליפת גז בצנרת גג ומילוי גז פריאון R410A (לפי משקל)",
                "quantity": 1.0,
                "unit_price": None,
                "line_total": None,
            },
        ],
        "subtotal": 9550.0,
        "vat_rate": 17.0,
        "vat_amount": None,
        "total_amount": None,
        "extraction_notes": [
            "מספר מסמך ותאריך מסמך חסרים בטופס המקור",
            "שורה 3: מחיר יחידה ('טרם תומחר') וסה\"כ שורה ('בבירור מול קבלן') אינם מספריים",
            "סכום מע\"מ ('לא חושב') וסה\"כ לתשלום ('ממתין לאישור מנהל אחזקה') אינם מספריים",
            _MOCK_NOTE,
        ],
    },
    # 5. טופס התחשבנות 5 (תקול - טעות כפל בשורה ומע_מ שגוי) - שפע קייטרינג.pdf (Line Math & VAT Mismatch)
    "d1642084c3760f2fb3720b8a5cc6ca6506c6c24bdcd887be066ecf3bb0479ad7": {
        "document_type": "חשבונית ריכוז",
        "document_number": "SH-2026-9912",
        "document_date": "2026-09-02",
        "billing_period_start": "2026-08-01",
        "billing_period_end": "2026-08-31",
        "due_date": None,
        "supplier_name": 'שפע טעמים – הסעדה וקייטרינג למוסדות רפואיים בע"מ',
        "supplier_tax_id": "511209844",
        "customer_name": 'גולדנקייר שירותי סיעוד ורפואה בע"מ',
        "currency": "ILS",
        "payment_terms": "שוטף + 30",
        "line_items": [
            {
                "line_number": 1,
                "service_date": "2026-08-10",
                "description": "מנות צהריים חמות מותאמות (דל נתרן / מרקם טחון) – עשרת ראשונה",
                "quantity": 400.0,
                "unit_price": 28.0,
                "line_total": 11200.0,
            },
            {
                "line_number": 2,
                "service_date": "2026-08-20",
                "description": "מארזי ארוחות בוקר וערב אישיים למחלקת שיקום ותשושי נפש",
                "quantity": 250.0,
                "unit_price": 16.0,
                "line_total": 4800.0,
            },
            {
                "line_number": 3,
                "service_date": "2026-08-31",
                "description": "אספקת פורמולות העשרה תזונתית ואבקות חלבון קליניות",
                "quantity": 60.0,
                "unit_price": 45.0,
                "line_total": 2700.0,
            },
        ],
        "subtotal": 18700.0,
        "vat_rate": 17.0,
        "vat_amount": 3366.0,
        "total_amount": 22066.0,
        "extraction_notes": [_MOCK_NOTE],
    },
}


def get_mock_document_by_sha256(sha256_hex: str) -> Optional[Dict[str, Any]]:
    """Looks up a deterministic mock transcription by file SHA-256 digest.

    Args:
        sha256_hex: Lowercase hexadecimal SHA-256 digest of the source file bytes.

    Returns:
        Deep copy of the matching transcription payload, or ``None`` if unknown.
    """
    entry = _SAMPLE_CATALOG_BY_SHA256.get((sha256_hex or "").strip().lower())
    return copy.deepcopy(entry) if entry is not None else None
