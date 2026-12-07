"""Book catalogue: search across every column, add/edit one-by-one,
bulk Excel import, shelf availability."""
from datetime import date
from io import BytesIO

from flask import request, redirect, url_for, render_template, flash, send_file, abort
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from app import db
from app.helpers import (staff_required, log_audit, next_code, parse_int,
                         parse_date, excel_cell, s)
from app.lms import lms_bp

BOOK_COLUMNS = ['book_code', 'title', 'author', 'isbn', 'category', 'language',
                'publisher', 'publication_year', 'shelf', 'copy_status',
                'max_borrow_days', 'notes']

SEARCHABLE = ['book_code', 'title', 'author', 'isbn', 'category', 'language',
              'publisher', 'publication_year', 'shelf', 'copy_status', 'notes']


def _book_with_status(where='1=1', params=()):
    return f'''
        SELECT b.*, c.open_loans,
               CASE WHEN b.copy_status <> 'active' THEN b.copy_status
                    WHEN c.open_loans > 0 THEN 'borrowed'
                    ELSE 'available' END AS availability
        FROM books b
        LEFT JOIN (SELECT book_id, COUNT(*) AS open_loans FROM loans
                   WHERE returned_at IS NULL GROUP BY book_id) c
          ON c.book_id = b.id
        WHERE {where}'''


@lms_bp.route('/books')
@staff_required
def books_list():
    q = (request.args.get('q') or '').strip()
    shelf = (request.args.get('shelf') or '').strip()
    status = (request.args.get('status') or '').strip()
    page, per, offset = _paginate()

    where, params = ['1=1'], []
    if q:
        like = f'%{q}%'
        cond = ' OR '.join(f'CAST(b.{c} AS text) ILIKE %s' for c in SEARCHABLE)
        where.append(f'({cond})')
        params += [like] * len(SEARCHABLE)
    if shelf:
        where.append('b.shelf = %s')
        params.append(shelf)
    if status:
        where.append('b.copy_status = %s')
        params.append(status)
    where_sql = ' AND '.join(where)

    total = db.scalar(f'SELECT COUNT(*) FROM books b WHERE {where_sql}', params) or 0
    rows = db.q(
        _book_with_status(where_sql, params) + ' ORDER BY b.title LIMIT %s OFFSET %s',
        params + [per, offset])

    shelves = db.q(
        '''SELECT shelf, COUNT(*) AS total,
                  COUNT(*) FILTER (WHERE b.copy_status = 'active' AND c.open_loans IS NULL) AS available
           FROM books b
           LEFT JOIN (SELECT book_id, COUNT(*) AS open_loans FROM loans
                      WHERE returned_at IS NULL GROUP BY book_id) c ON c.book_id = b.id
           WHERE shelf IS NOT NULL AND shelf <> ''
           GROUP BY shelf ORDER BY shelf''')
    return render_template('lms/books.html', books=rows, q=q, shelf=shelf,
                           status=status, shelves=shelves, total=total,
                           page=page, pages=max(1, -(-total // per)))


def _paginate(default=25):
    page = max(1, parse_int(request.args.get('page'), 1) or 1)
    per = parse_int(request.args.get('per'), default) or default
    return page, per, (page - 1) * per


@lms_bp.route('/books/<int:bid>')
@staff_required
def book_detail(bid):
    book = db.one(_book_with_status('b.id = %s', (bid,)) , (bid,))
    if not book:
        abort(404)
    loans = db.q(
        '''SELECT l.*, m.full_name, m.member_code
           FROM loans l JOIN members m ON l.member_id = m.id
           WHERE l.book_id = %s ORDER BY l.borrowed_at DESC LIMIT 50''', (bid,))
    requests = db.q(
        '''SELECT r.*, m.full_name, m.member_code
           FROM borrow_requests r JOIN members m ON r.member_id = m.id
           WHERE r.book_id = %s ORDER BY r.requested_at DESC LIMIT 50''', (bid,))
    return render_template('lms/book_detail.html', book=book, loans=loans,
                           requests=requests, today=date.today())


@lms_bp.route('/books/new', methods=['GET', 'POST'])
@staff_required
def book_new():
    if request.method == 'POST':
        err = _save_book(None)
        if err:
            flash(err, 'error')
        else:
            flash('Book added.', 'success')
            return redirect(url_for('lms.books_list'))
    book = {c: '' for c in BOOK_COLUMNS}
    book['language'] = 'en'
    book['copy_status'] = 'active'
    book['max_borrow_days'] = db.setting('loan_period_days', '14')
    book['book_code'] = next_code('books', 'book_code', db.setting('book_prefix', 'B'))
    return render_template('lms/book_form.html', book=book, action='new')


@lms_bp.route('/books/<int:bid>/edit', methods=['GET', 'POST'])
@staff_required
def book_edit(bid):
    book = db.one('SELECT * FROM books WHERE id = %s', (bid,))
    if not book:
        abort(404)
    if request.method == 'POST':
        err = _save_book(bid)
        if err:
            flash(err, 'error')
        else:
            flash('Book updated.', 'success')
            return redirect(url_for('lms.book_detail', bid=bid))
    return render_template('lms/book_form.html', book=book, action='edit')


@lms_bp.route('/books/<int:bid>/delete', methods=['POST'])
@staff_required
def book_delete(bid):
    book = db.one('SELECT * FROM books WHERE id = %s', (bid,))
    if not book:
        abort(404)
    # Prevent deletion if the book has open loans
    open_loans = db.scalar(
        'SELECT COUNT(*) FROM loans WHERE book_id = %s AND returned_at IS NULL', (bid,))
    if open_loans:
        flash('Cannot delete a book that has active loans. Return the book first.', 'error')
        return redirect(url_for('lms.book_detail', bid=bid))
    # Delete related records first
    db.execute('DELETE FROM borrow_requests WHERE book_id = %s', (bid,))
    db.execute('DELETE FROM loans WHERE book_id = %s', (bid,))
    db.execute('DELETE FROM books WHERE id = %s', (bid,))
    log_audit('BOOK_DELETED', 'book', book['book_code'])
    db.commit()
    flash(f'Book "{book["title"]}" deleted.', 'success')
    return redirect(url_for('lms.books_list'))


def _save_book(bid):
    title = (request.form.get('title') or '').strip()
    if not title:
        return 'Title is required.'

    values = {
        'title': title,
        'author': s(request.form.get('author')),
        'isbn': s(request.form.get('isbn')),
        'category': s(request.form.get('category')),
        'language': (request.form.get('language') or 'en').strip() or 'en',
        'publisher': s(request.form.get('publisher')),
        'publication_year': parse_int(request.form.get('publication_year')),
        'shelf': s(request.form.get('shelf')),
        'copy_status': (request.form.get('copy_status') or 'active').strip(),
        'max_borrow_days': parse_int(request.form.get('max_borrow_days'), 14) or 14,
        'notes': s(request.form.get('notes')),
    }

    if bid is None:
        book_code = (request.form.get('book_code') or '').strip() or \
            next_code('books', 'book_code', db.setting('book_prefix', 'B'))
        if db.one('SELECT id FROM books WHERE book_code = %s', (book_code,)):
            return f'Book code {book_code} already exists.'
        db.execute(
            'INSERT INTO books (book_code, title, author, isbn, category, language, '
            'publisher, publication_year, shelf, copy_status, max_borrow_days, notes, created_by) '
            'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
            (book_code, values['title'], values['author'], values['isbn'],
             values['category'], values['language'], values['publisher'],
             values['publication_year'], values['shelf'], values['copy_status'],
             values['max_borrow_days'], values['notes'], session_user_id()))
        log_audit('BOOK_ADDED', 'book', book_code)
        db.commit()
    else:
        sets = ', '.join(f'{c} = %s' for c in values)
        db.execute(
            f'UPDATE books SET {sets}, updated_at = now() WHERE id = %s',
            list(values.values()) + [bid])
        log_audit('BOOK_UPDATED', 'book', bid)
        db.commit()
    return None


def session_user_id():
    from flask import session
    return session.get('user_id')


# ── Excel import ─────────────────────────────────────────────────────────────

@lms_bp.route('/books/import', methods=['GET', 'POST'])
@staff_required
def book_import():
    if request.method == 'POST':
        f = request.files.get('file')
        if not f or not f.filename.lower().endswith(('.xlsx', '.xls')):
            flash('Please choose an .xlsx file.', 'error')
            return redirect(url_for('lms.book_import'))
        try:
            result = _import_books_xlsx(f)
        except Exception as e:
            flash(f'Import failed: {e}', 'error')
            return redirect(url_for('lms.book_import'))
        flash(f"Books: {result['added']} added, {result['updated']} updated "
              f"(filled empty fields), {result['skipped']} skipped (no useful change).",
              'success')
        if result['errors']:
            flash('Row errors: ' + '; '.join(result['errors'][:5]), 'error')
        return redirect(url_for('lms.books_list'))

    # Fallback GET — redirect to books list (import is now modal-only)
    return redirect(url_for('lms.books_list'))


def _import_books_xlsx(fileobj):
    wb = load_workbook(fileobj, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise ValueError('The file is empty.')

    # Normalise header: strip whitespace, lowercase, replace spaces with underscores
    raw_header = rows[0]
    header = {}
    for i, h in enumerate(raw_header):
        if h is not None:
            key = str(h).strip().lower().replace(' ', '_')
            header[key] = i

    col = {c: header.get(c) for c in BOOK_COLUMNS}
    if col.get('title') is None:
        raise ValueError('A "title" column is required in the first row.')
    if col.get('book_code') is None:
        raise ValueError('A "book_code" column is required in the first row.')

    added = updated = skipped = 0
    errors = []
    prefix = db.setting('book_prefix', 'B')

    for n, row in enumerate(rows[1:], start=2):
        if row is None or all(v is None for v in row):
            continue

        def get(c):
            idx = col.get(c)
            if idx is None or idx >= len(row):
                return None
            return row[idx]

        try:
            book_code = s(get('book_code'))
            title     = s(get('title')) or 'Untitled'
            values = {
                'author':           s(get('author')),
                'isbn':             s(get('isbn')),
                'category':         s(get('category')),
                'language':         s(get('language')) or 'en',
                'publisher':        s(get('publisher')),
                'publication_year': parse_int(excel_cell(get('publication_year'))),
                'shelf':            s(get('shelf')),
                'copy_status':      s(get('copy_status')) or 'active',
                'max_borrow_days':  parse_int(excel_cell(get('max_borrow_days')), 14) or 14,
                'notes':            s(get('notes')),
            }
            if not book_code:
                book_code = next_code('books', 'book_code', prefix)

            existing = db.one('SELECT * FROM books WHERE book_code = %s', (book_code,))
            if existing:
                updates, uparams = [], []
                for c, v in values.items():
                    if v is not None and v != '' and (existing.get(c) is None or existing.get(c) == ''):
                        updates.append(f'{c} = %s')
                        uparams.append(v)
                if updates:
                    db.execute(
                        f'UPDATE books SET {", ".join(updates)}, updated_at = now() '
                        'WHERE id = %s', uparams + [existing['id']])
                    db.commit()
                    updated += 1
                else:
                    skipped += 1
            else:
                db.execute(
                    'INSERT INTO books (book_code, title, author, isbn, category, '
                    'language, publisher, publication_year, shelf, copy_status, '
                    'max_borrow_days, notes, created_by) '
                    'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                    (book_code, title, values['author'], values['isbn'],
                     values['category'], values['language'], values['publisher'],
                     values['publication_year'], values['shelf'],
                     values['copy_status'], values['max_borrow_days'],
                     values['notes'], session_user_id()))
                db.commit()
                added += 1

        except Exception as e:
            errors.append(f'Row {n}: {e}')

    log_audit('BOOK_IMPORT', 'book', '',
              f'added={added} updated={updated} skipped={skipped} errors={len(errors)}')
    return {'added': added, 'updated': updated, 'skipped': skipped, 'errors': errors}


@lms_bp.route('/books/template.xlsx')
@staff_required
def book_template():
    wb = Workbook()
    ws = wb.active
    ws.title = 'Books'
    ws.append(BOOK_COLUMNS)
    ws.append(['B00001', 'Sample Book Title', 'Author Name', '978-0000000000',
               'Fiction', 'en', 'Publisher', 2020, 'Shelf A', 'active', 14,
               'Optional notes'])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True,
                     download_name='books_import_template.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
