"""Code 128B barcode generator (pure Python, no dependencies).

Produces an SVG string for any printable ASCII string.
Used for book codes so each book gets a scannable barcode that
maps directly to its book_code — no extra DB column needed.

Also provides the /scan workflow:
  - Scan a book code → show book info + open loan or pending requests
  - Librarian can issue a loan directly from the scan page
  - Librarian can confirm a return directly from the scan page
"""
from datetime import date, timedelta
from flask import request, redirect, url_for, render_template, flash, \
    session, abort, Response

from app import db
from app.helpers import staff_required, log_audit, next_code, parse_int, \
    parse_float, parse_date
from app.lms import lms_bp

# ── Code 128B encoding tables ────────────────────────────────────────────────

# Each symbol is represented as an 11-bit bar pattern (1=bar, 0=space).
# Index = value; value 0–94 maps to ASCII 32–126 (space to ~).
_C128_PATTERNS = [
    '11011001100', '11001101100', '11001100110', '10010011000',
    '10010001100', '10001001100', '10011001000', '10011000100',
    '10001100100', '11001001000', '11001000100', '11000100100',
    '10110011100', '10011011100', '10011001110', '10111001100',
    '10011101100', '10011100110', '11001110010', '11001011100',
    '11001001110', '11011100100', '11001110100', '11101101110',
    '11101001100', '11100101100', '11100100110', '11101100100',
    '11100110100', '11100110010', '11011011000', '11011000110',
    '11000110110', '10100011000', '10001011000', '10001000110',
    '10110001000', '10001101000', '10001100010', '11010001000',
    '11000101000', '11000100010', '10110111000', '10110001110',
    '10001101110', '10111011000', '10111000110', '10001110110',
    '11101110110', '11010001110', '11000101110', '11011101000',
    '11011100010', '11011101110', '11101011000', '11101000110',
    '11100010110', '11101101000', '11101100010', '11100011010',
    '11101111010', '11001000010', '11110001010', '10100110000',
    '10100001100', '10010110000', '10010000110', '10000101100',
    '10000100110', '10110010000', '10110000100', '10011010000',
    '10011000010', '10000110100', '10000110010', '11000010010',
    '11001010000', '11110111010', '11000010100', '10001111010',
    '10100111100', '10010111100', '10010011110', '10111100100',
    '10011110100', '10011110010', '11110100100', '11110010100',
    '11110010010', '11011011110', '11011110110', '11110110110',
    '10101111000', '10100011110', '10001011110',
]
# Start B = value 104, Stop = value 106 pattern + termination bar
_START_B  = '11010010000'
_STOP     = '11000111010'
_TERM     = '11'           # 2-unit termination bar


def _encode_c128b(text):
    """Return list of bar-pattern strings for Code 128B encoding of text."""
    # value for each char: ASCII - 32
    values = [ord(c) - 32 for c in text]
    if any(v < 0 or v > 94 for v in values):
        raise ValueError(f'Code 128B: character out of range in "{text}"')

    checksum = 104  # start-B value
    for i, v in enumerate(values):
        checksum += (i + 1) * v
    checksum %= 103

    patterns = [_START_B]
    for v in values:
        patterns.append(_C128_PATTERNS[v])
    patterns.append(_C128_PATTERNS[checksum])
    patterns.append(_STOP)
    patterns.append(_TERM)
    return patterns


def barcode_svg(text, bar_width=2, bar_height=60, font_size=12,
                margin_x=10, margin_y=8):
    """Return a complete SVG string for the Code 128B barcode of text."""
    patterns = _encode_c128b(text)
    full = ''.join(patterns)

    width  = len(full) * bar_width + 2 * margin_x
    height = bar_height + font_size + margin_y * 3

    rects = []
    x = margin_x
    for bit in full:
        if bit == '1':
            rects.append(
                f'<rect x="{x}" y="{margin_y}" '
                f'width="{bar_width}" height="{bar_height}" fill="#000"/>')
        x += bar_width

    label_x = width / 2
    label_y = margin_y + bar_height + font_size

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        f'<rect width="{width}" height="{height}" fill="#fff"/>'
        + ''.join(rects) +
        f'<text x="{label_x}" y="{label_y}" '
        f'text-anchor="middle" font-family="monospace" '
        f'font-size="{font_size}" fill="#000">{text}</text>'
        f'</svg>'
    )
    return svg


# ── Flask routes ─────────────────────────────────────────────────────────────

@lms_bp.route('/books/<int:bid>/barcode.svg')
@staff_required
def book_barcode_svg(bid):
    """Serve the barcode SVG for a book (for embedding or download)."""
    book = db.one('SELECT book_code FROM books WHERE id = %s', (bid,))
    if not book:
        abort(404)
    svg = barcode_svg(book['book_code'])
    return Response(svg, mimetype='image/svg+xml',
                    headers={'Content-Disposition':
                             f'inline; filename="{book["book_code"]}.svg"'})


# ── Scan workflow ─────────────────────────────────────────────────────────────

@lms_bp.route('/scan', methods=['GET', 'POST'])
@staff_required
def scan():
    """
    Universal scan page.

    GET  ?code=<book_code>   → look up book, show lend or return panel
    POST action=lend         → issue a loan directly
    POST action=return       → confirm a return directly
    """
    code = (request.args.get('code') or '').strip().upper()
    book = loan = pending_requests = members_list = None
    action_done = False

    if request.method == 'POST':
        action = request.form.get('action', '')
        code   = (request.form.get('book_code') or '').strip().upper()

        if action == 'lend':
            # ── Issue a loan from the scan page ──────────────────────────
            book = db.one(
                '''SELECT b.*, CASE WHEN c.n > 0 THEN 'borrowed' ELSE 'available' END AS availability
                   FROM books b
                   LEFT JOIN (SELECT book_id, COUNT(*) AS n FROM loans
                              WHERE returned_at IS NULL GROUP BY book_id) c
                   ON c.book_id = b.id
                   WHERE b.book_code = %s''', (code,))
            if not book:
                flash(f'Book code "{code}" not found.', 'error')
                return redirect(url_for('lms.scan'))

            if book['availability'] == 'borrowed':
                flash('This book is currently on loan and cannot be issued again.', 'error')
                return redirect(url_for('lms.scan', code=code))

            member_id  = parse_int(request.form.get('member_id'))
            borrowed   = parse_date(request.form.get('borrowed_date'), date.today()) or date.today()
            due        = parse_date(request.form.get('due_date'))
            fine_per_day = parse_float(request.form.get('fine_per_day'),
                                       float(db.setting('fine_per_day', '5') or 5))
            if not member_id:
                flash('Select a member to lend the book to.', 'error')
                return redirect(url_for('lms.scan', code=code))

            member = db.one('SELECT * FROM members WHERE id = %s', (member_id,))
            if not member or member['status'] != 'active':
                flash('Member not found or not active.', 'error')
                return redirect(url_for('lms.scan', code=code))

            max_loans = int(db.setting('max_active_loans', '3') or 3)
            open_count = db.scalar(
                'SELECT COUNT(*) FROM loans WHERE member_id = %s AND returned_at IS NULL',
                (member_id,)) or 0
            if open_count >= max_loans:
                flash(f'Member already has {open_count} active loan(s); max is {max_loans}.', 'error')
                return redirect(url_for('lms.scan', code=code))

            if not due:
                loan_days = min(int(db.setting('loan_period_days', '14') or 14),
                                book['max_borrow_days'] or 14)
                due = borrowed + timedelta(days=loan_days)

            lc = next_code('loans', 'loan_code', db.setting('loan_prefix', 'L'))
            # If there's a pending request from this member for this book, fulfil it
            req = db.one(
                "SELECT id, request_code FROM borrow_requests "
                "WHERE book_id = %s AND member_id = %s AND status = 'pending'",
                (book['id'], member_id))
            db.execute(
                'INSERT INTO loans (loan_code, book_id, member_id, borrowed_at, '
                'due_at, fine_per_day, issued_by, request_id) '
                'VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
                (lc, book['id'], member_id, borrowed, due, fine_per_day,
                 session['user_id'], req['id'] if req else None))
            if req:
                db.execute(
                    "UPDATE borrow_requests SET status='fulfilled', decided_by=%s, "
                    "decided_at=now() WHERE id=%s", (session['user_id'], req['id']))
            log_audit('LOAN_ISSUED_SCAN', 'loan', lc,
                      f'book={code} member={member["member_code"]} due={due}')
            db.commit()
            flash(f'✅ Loan {lc} issued — {book["title"]} → {member["full_name"]}. Due {due}.', 'success')
            return redirect(url_for('lms.scan'))

        elif action == 'return':
            # ── Confirm a return from the scan page ──────────────────────
            loan_id = parse_int(request.form.get('loan_id'))
            row = db.one(
                '''SELECT l.*, b.title, b.book_code, b.id AS book_id,
                          m.full_name, m.member_code
                   FROM loans l
                   JOIN books b ON l.book_id = b.id
                   JOIN members m ON l.member_id = m.id
                   WHERE l.id = %s AND l.returned_at IS NULL''', (loan_id,)) if loan_id else None
            if not row:
                flash('Loan not found or already returned.', 'error')
                return redirect(url_for('lms.scan'))

            returned_on = parse_date(request.form.get('returned_on'), date.today()) or date.today()
            days_late   = max(0, (returned_on - row['due_at']).days)
            fine_amount = round(days_late * float(row['fine_per_day']), 2)
            condition   = (request.form.get('condition') or 'active').strip()
            db.execute(
                'UPDATE loans SET returned_at=%s, received_by=%s, fine_amount=%s WHERE id=%s',
                (returned_on, session['user_id'], fine_amount, row['id']))
            db.execute('UPDATE books SET copy_status=%s, updated_at=now() WHERE id=%s',
                       (condition, row['book_id']))
            log_audit('BOOK_RETURNED_SCAN', 'loan', row['loan_code'],
                      f'days_late={days_late} fine={fine_amount}')
            db.commit()
            msg = f'Fine: {fine_amount} ({days_late}d late).' if fine_amount else 'On time.'
            flash(f'✅ "{row["title"]}" returned by {row["full_name"]}. {msg}', 'success')
            return redirect(url_for('lms.scan'))

        # Unknown action — fall through to GET-style display with the code
        return redirect(url_for('lms.scan', code=code))

    # ── GET: look up the scanned code ────────────────────────────────────────
    if code:
        book = db.one(
            '''SELECT b.*, CASE WHEN c.n > 0 THEN 'borrowed' ELSE 'available' END AS availability
               FROM books b
               LEFT JOIN (SELECT book_id, COUNT(*) AS n FROM loans
                          WHERE returned_at IS NULL GROUP BY book_id) c
               ON c.book_id = b.id
               WHERE b.book_code = %s''', (code,))
        if not book:
            flash(f'No book found with code "{code}".', 'error')
        else:
            # Open loan for this book?
            loan = db.one(
                '''SELECT l.*, m.full_name, m.member_code, m.phone,
                          CASE WHEN l.due_at < CURRENT_DATE
                               THEN (CURRENT_DATE - l.due_at) ELSE 0 END AS days_overdue,
                          CASE WHEN l.due_at < CURRENT_DATE
                               THEN (CURRENT_DATE - l.due_at) * l.fine_per_day
                               ELSE 0 END AS fine_due
                   FROM loans l
                   JOIN members m ON l.member_id = m.id
                   WHERE l.book_id = %s AND l.returned_at IS NULL''', (book['id'],))

            # Pending requests for this book
            pending_requests = db.q(
                '''SELECT r.*, m.full_name, m.member_code
                   FROM borrow_requests r
                   JOIN members m ON r.member_id = m.id
                   WHERE r.book_id = %s AND r.status = 'pending'
                   ORDER BY r.requested_at''', (book['id'],))

            # All active members for the lend dropdown
            if not loan:
                members_list = db.q(
                    "SELECT id, member_code, full_name FROM members "
                    "WHERE status = 'active' ORDER BY full_name")

    loan_days = int(db.setting('loan_period_days', '14') or 14)
    default_fine = db.setting('fine_per_day', '5')
    suggested_due = (date.today() + timedelta(days=loan_days)).isoformat()

    return render_template('lms/scan.html',
                           code=code, book=book, loan=loan,
                           pending_requests=pending_requests or [],
                           members_list=members_list or [],
                           suggested_due=suggested_due,
                           default_fine=default_fine,
                           today=date.today().isoformat())
