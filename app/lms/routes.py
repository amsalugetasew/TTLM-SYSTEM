import csv
import io
import math
from datetime import date, timedelta, datetime

from flask import (Blueprint, render_template, request, session,
                   redirect, url_for, flash, abort, Response)

from app.database import get_db
from app.helpers import (lms_access_required, lms_write_required, admin_required,
                         log_audit, next_code, borrower_required, is_staff)

lms_bp = Blueprint('lms', __name__)

PER_PAGE = 25


def lms_setting(db, key, default=None):
    row = db.execute('SELECT value FROM lms_settings WHERE key=?', (key,)).fetchone()
    return row['value'] if row else default


# ── Dashboard ────────────────────────────────────────────────────────────────

@lms_bp.route('/')
@lms_access_required
def dashboard():
    db = get_db()
    today = date.today().isoformat()
    due_soon_days = int(lms_setting(db, 'due_soon_days', 2))
    due_soon_date = (date.today() + timedelta(days=due_soon_days)).isoformat()

    stats = {
        'total_copies':   db.execute("SELECT COUNT(*) FROM lms_books WHERE copy_status != 'withdrawn'").fetchone()[0],
        'active_copies':  db.execute("SELECT COUNT(*) FROM lms_books WHERE copy_status = 'active'").fetchone()[0],
        'borrowed':       db.execute("SELECT COUNT(*) FROM lms_loans WHERE returned_at IS NULL").fetchone()[0],
        'overdue':        db.execute("SELECT COUNT(*) FROM lms_loans WHERE returned_at IS NULL AND due_at < ?", (today,)).fetchone()[0],
        'active_members': db.execute("SELECT COUNT(*) FROM lms_members WHERE member_status = 'active'").fetchone()[0],
        'lost_damaged':   db.execute("SELECT COUNT(*) FROM lms_books WHERE copy_status IN ('lost','damaged')").fetchone()[0],
    }
    stats['available'] = stats['active_copies'] - stats['borrowed']

    due_today = db.execute(
        '''SELECT l.*, b.title_en, b.book_code, m.full_name_en, m.member_code
           FROM lms_loans l
           JOIN lms_books b ON l.book_id = b.id
           JOIN lms_members m ON l.member_id = m.id
           WHERE l.returned_at IS NULL AND l.due_at = ?
           ORDER BY l.due_at LIMIT 20''', (today,)
    ).fetchall()

    due_soon = db.execute(
        '''SELECT l.*, b.title_en, b.book_code, m.full_name_en, m.member_code
           FROM lms_loans l
           JOIN lms_books b ON l.book_id = b.id
           JOIN lms_members m ON l.member_id = m.id
           WHERE l.returned_at IS NULL AND l.due_at > ? AND l.due_at <= ?
           ORDER BY l.due_at LIMIT 20''', (today, due_soon_date)
    ).fetchall()

    overdue = db.execute(
        '''SELECT l.*, b.title_en, b.book_code, m.full_name_en, m.member_code
           FROM lms_loans l
           JOIN lms_books b ON l.book_id = b.id
           JOIN lms_members m ON l.member_id = m.id
           WHERE l.returned_at IS NULL AND l.due_at < ?
           ORDER BY l.due_at LIMIT 20''', (today,)
    ).fetchall()

    recent_issued = db.execute(
        '''SELECT l.*, b.title_en, b.book_code, m.full_name_en
           FROM lms_loans l
           JOIN lms_books b ON l.book_id = b.id
           JOIN lms_members m ON l.member_id = m.id
           WHERE l.returned_at IS NULL
           ORDER BY l.borrowed_at DESC LIMIT 10'''
    ).fetchall()

    return render_template('lms/dashboard.html',
                           stats=stats, due_today=due_today,
                           due_soon=due_soon, overdue=overdue,
                           recent_issued=recent_issued, today=today)


# ── Books ─────────────────────────────────────────────────────────────────────

@lms_bp.route('/books')
@lms_access_required
def books():
    db    = get_db()
    q     = request.args.get('q', '').strip()
    cat   = request.args.get('cat', '')
    shelf = request.args.get('shelf', '')
    status= request.args.get('status', '')
    page  = max(1, int(request.args.get('page', 1)))

    base  = '''SELECT b.*, c.name_en AS cat_name, s.name_en AS shelf_name
               FROM lms_books b
               LEFT JOIN lms_categories c ON b.category_id = c.id
               LEFT JOIN lms_shelves s ON b.shelf_id = s.id
               WHERE 1=1'''
    params = []

    if q:
        base += ''' AND (b.title_en LIKE ? OR b.title_am LIKE ?
                         OR b.author LIKE ? OR b.isbn LIKE ? OR b.book_code LIKE ?)'''
        like = f'%{q}%'
        params.extend([like, like, like, like, like])
    if cat:
        base += ' AND b.category_id = ?'; params.append(cat)
    if shelf:
        base += ' AND b.shelf_id = ?'; params.append(shelf)
    if status:
        base += ' AND b.copy_status = ?'; params.append(status)

    total  = db.execute(f'SELECT COUNT(*) FROM ({base}) AS _c', params).fetchone()[0]
    pages  = max(1, math.ceil(total / PER_PAGE))
    offset = (page - 1) * PER_PAGE
    books_ = db.execute(f'{base} ORDER BY b.title_en LIMIT ? OFFSET ?', params + [PER_PAGE, offset]).fetchall()

    cats    = db.execute('SELECT * FROM lms_categories ORDER BY name_en').fetchall()
    shelves = db.execute('SELECT * FROM lms_shelves ORDER BY name_en').fetchall()
    return render_template('lms/books.html',
                           books=books_, q=q, cat=cat, shelf=shelf, status=status,
                           cats=cats, shelves=shelves,
                           page=page, pages=pages, total=total)


@lms_bp.route('/books/new', methods=['GET', 'POST'])
@lms_write_required
def books_new():
    db = get_db()
    if request.method == 'POST':
        err = _save_book(db, None)
        if err:
            flash(err, 'error')
        else:
            flash('Book added successfully.', 'success')
            return redirect(url_for('lms.books'))
    cats    = db.execute('SELECT * FROM lms_categories ORDER BY name_en').fetchall()
    shelves = db.execute('SELECT * FROM lms_shelves ORDER BY name_en').fetchall()
    prefix  = lms_setting(db, 'book_prefix', 'B')
    next_bc = next_code(db, 'lms_books', 'book_code', prefix)
    return render_template('lms/book_form.html', book=None, cats=cats, shelves=shelves,
                           action='new', next_code=next_bc)


@lms_bp.route('/books/<int:bid>')
@lms_access_required
def books_detail(bid):
    db = get_db()
    book = db.execute(
        '''SELECT b.*, c.name_en AS cat_name, s.name_en AS shelf_name
           FROM lms_books b
           LEFT JOIN lms_categories c ON b.category_id = c.id
           LEFT JOIN lms_shelves s ON b.shelf_id = s.id
           WHERE b.id = ?''', (bid,)
    ).fetchone()
    if not book:
        abort(404)
    loans = db.execute(
        '''SELECT l.*, m.full_name_en, m.member_code
           FROM lms_loans l JOIN lms_members m ON l.member_id = m.id
           WHERE l.book_id = ? ORDER BY l.borrowed_at DESC LIMIT 50''', (bid,)
    ).fetchall()
    open_loan = db.execute(
        'SELECT * FROM lms_loans WHERE book_id=? AND returned_at IS NULL', (bid,)
    ).fetchone()
    return render_template('lms/book_detail.html', book=book, loans=loans, open_loan=open_loan)


@lms_bp.route('/books/<int:bid>/edit', methods=['GET', 'POST'])
@lms_write_required
def books_edit(bid):
    db = get_db()
    book = db.execute('SELECT * FROM lms_books WHERE id=?', (bid,)).fetchone()
    if not book:
        abort(404)
    if request.method == 'POST':
        err = _save_book(db, bid)
        if err:
            flash(err, 'error')
        else:
            flash('Book updated.', 'success')
            return redirect(url_for('lms.books_detail', bid=bid))
    cats    = db.execute('SELECT * FROM lms_categories ORDER BY name_en').fetchall()
    shelves = db.execute('SELECT * FROM lms_shelves ORDER BY name_en').fetchall()
    return render_template('lms/book_form.html', book=book, cats=cats, shelves=shelves, action='edit')


def _save_book(db, bid):
    title_en  = request.form.get('title_en', '').strip()
    title_am  = request.form.get('title_am', '').strip()
    author    = request.form.get('author', '').strip()
    isbn      = request.form.get('isbn', '').strip() or None
    cat_id    = request.form.get('category_id') or None
    language  = request.form.get('language', 'en')
    publisher = request.form.get('publisher', '').strip() or None
    pub_year  = request.form.get('publication_year', '').strip() or None
    shelf_id  = request.form.get('shelf_id') or None
    copy_status = request.form.get('copy_status', 'active')
    notes     = request.form.get('notes', '').strip() or None

    if not title_en:
        return 'English title is required.'

    if bid is None:
        prefix = lms_setting(db, 'book_prefix', 'B')
        book_code = request.form.get('book_code', '').strip() or next_code(db, 'lms_books', 'book_code', prefix)
        if db.execute('SELECT id FROM lms_books WHERE book_code=?', (book_code,)).fetchone():
            return f'Book code {book_code} already exists.'
        db.execute(
            '''INSERT INTO lms_books
               (book_code, title_en, title_am, author, isbn, category_id, language,
                publisher, publication_year, shelf_id, copy_status, notes, created_by, updated_by)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (book_code, title_en, title_am, author, isbn, cat_id, language,
             publisher, pub_year, shelf_id, copy_status, notes,
             session['user_id'], session['user_id'])
        )
        log_audit(db, 'LMS', session['user_id'], 'BOOK_ADDED', 'book', book_code)
    else:
        db.execute(
            '''UPDATE lms_books SET title_en=?, title_am=?, author=?, isbn=?, category_id=?,
               language=?, publisher=?, publication_year=?, shelf_id=?, copy_status=?,
               notes=?, updated_at=datetime('now'), updated_by=? WHERE id=?''',
            (title_en, title_am, author, isbn, cat_id, language,
             publisher, pub_year, shelf_id, copy_status, notes,
             session['user_id'], bid)
        )
        log_audit(db, 'LMS', session['user_id'], 'BOOK_UPDATED', 'book', str(bid))
    db.commit()
    return None


# ── Members ───────────────────────────────────────────────────────────────────

@lms_bp.route('/members')
@lms_access_required
def members():
    db   = get_db()
    q    = request.args.get('q', '').strip()
    status = request.args.get('status', '')
    page = max(1, int(request.args.get('page', 1)))

    base = 'SELECT * FROM lms_members WHERE 1=1'
    params = []
    if q:
        like = f'%{q}%'
        base += ' AND (full_name_en LIKE ? OR full_name_am LIKE ? OR member_code LIKE ? OR phone LIKE ?)'
        params.extend([like, like, like, like])
    if status:
        base += ' AND member_status = ?'; params.append(status)

    total   = db.execute(f'SELECT COUNT(*) FROM ({base}) AS _c', params).fetchone()[0]
    pages   = max(1, math.ceil(total / PER_PAGE))
    offset  = (page - 1) * PER_PAGE
    members_ = db.execute(f'{base} ORDER BY full_name_en LIMIT ? OFFSET ?', params + [PER_PAGE, offset]).fetchall()
    return render_template('lms/members.html',
                           members=members_, q=q, status=status,
                           page=page, pages=pages, total=total)


@lms_bp.route('/members/new', methods=['GET', 'POST'])
@lms_write_required
def members_new():
    db = get_db()
    if request.method == 'POST':
        result = _save_member(db, None)
        if isinstance(result, tuple):
            err, username, default_pw = result
            if err:
                flash(err, 'error')
            else:
                flash(
                    f'Member registered. Login credentials: '
                    f'Username: <strong>{username}</strong> | '
                    f'Password: <strong>{default_pw}</strong> — '
                    f'Please give these to the member.',
                    'success'
                )
                return redirect(url_for('lms.members'))
        elif result:
            flash(result, 'error')
        else:
            flash('Member registered.', 'success')
            return redirect(url_for('lms.members'))
    prefix  = lms_setting(db, 'member_prefix', 'M')
    next_mc = next_code(db, 'lms_members', 'member_code', prefix)
    return render_template('lms/member_form.html', member=None, action='new', next_code=next_mc)


@lms_bp.route('/members/<int:mid>')
@lms_access_required
def members_detail(mid):
    db = get_db()
    member = db.execute('SELECT * FROM lms_members WHERE id=?', (mid,)).fetchone()
    if not member:
        abort(404)
    linked_user = None
    if member['user_id']:
        linked_user = db.execute('SELECT * FROM users WHERE id=?', (member['user_id'],)).fetchone()
    today = date.today().isoformat()
    loans = db.execute(
        '''SELECT l.*, b.title_en, b.book_code
           FROM lms_loans l JOIN lms_books b ON l.book_id = b.id
           WHERE l.member_id=? ORDER BY l.borrowed_at DESC''', (mid,)
    ).fetchall()
    open_loans = [l for l in loans if l['returned_at'] is None]
    loan_period   = int(lms_setting(db, 'loan_period_days', 14))
    suggested_due = (date.today() + timedelta(days=loan_period)).isoformat()
    return render_template('lms/member_detail.html',
                           member=member, loans=loans, open_loans=open_loans,
                           linked_user=linked_user, today=today,
                           suggested_due=suggested_due)


@lms_bp.route('/members/<int:mid>/edit', methods=['GET', 'POST'])
@lms_write_required
def members_edit(mid):
    db = get_db()
    member = db.execute('SELECT * FROM lms_members WHERE id=?', (mid,)).fetchone()
    if not member:
        abort(404)
    linked_user = None
    if member['user_id']:
        linked_user = db.execute('SELECT * FROM users WHERE id=?', (member['user_id'],)).fetchone()
    if request.method == 'POST':
        result = _save_member(db, mid)
        if result and not isinstance(result, tuple):
            flash(result, 'error')
        else:
            flash('Member updated.', 'success')
            return redirect(url_for('lms.members_detail', mid=mid))
    return render_template('lms/member_form.html', member=member, action='edit',
                           linked_user=linked_user)


def _save_member(db, mid):
    from werkzeug.security import generate_password_hash
    full_name_en = request.form.get('full_name_en', '').strip()
    full_name_am = request.form.get('full_name_am', '').strip()
    phone        = request.form.get('phone', '').strip() or None
    address      = request.form.get('community_or_address', '').strip() or None
    status       = request.form.get('member_status', 'active')
    notes        = request.form.get('notes', '').strip() or None
    new_role     = request.form.get('user_role', '').strip() or None

    if not full_name_en:
        return 'English name is required.'

    if mid is None:
        prefix = lms_setting(db, 'member_prefix', 'M')
        mc     = request.form.get('member_code', '').strip() or next_code(db, 'lms_members', 'member_code', prefix)
        if db.execute('SELECT id FROM lms_members WHERE member_code=?', (mc,)).fetchone():
            return f'Member code {mc} already exists.'

        username = mc.lower()
        if db.execute('SELECT id FROM users WHERE LOWER(username) = LOWER(?)', (username,)).fetchone():
            username = f"{mc.lower()}_{full_name_en[:4].lower().replace(' ','')}"

        default_pw    = mc
        password_hash = generate_password_hash(default_pw)

        db.execute(
            'INSERT INTO users (username, password_hash, display_name, role) VALUES (?,?,?,?)',
            (username, password_hash, full_name_en, 'borrower')
        )
        user_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]

        db.execute(
            '''INSERT INTO lms_members
               (member_code, full_name_en, full_name_am, phone, community_or_address,
                member_status, notes, user_id)
               VALUES (?,?,?,?,?,?,?,?)''',
            (mc, full_name_en, full_name_am, phone, address, status, notes, user_id)
        )
        log_audit(db, 'LMS', session['user_id'], 'MEMBER_ADDED', 'member', mc,
                  f"auto_user={username}")
        db.commit()
        return None, username, default_pw

    else:
        db.execute(
            '''UPDATE lms_members SET full_name_en=?, full_name_am=?, phone=?,
               community_or_address=?, member_status=?, notes=?,
               updated_at=datetime('now')
               WHERE id=?''',
            (full_name_en, full_name_am, phone, address, status, notes, mid)
        )
        if new_role and new_role in ('borrower', 'librarian', 'lms_admin', 'admin'):
            member = db.execute('SELECT user_id FROM lms_members WHERE id=?', (mid,)).fetchone()
            if member and member['user_id']:
                db.execute(
                    "UPDATE users SET role=?, updated_at=datetime('now') WHERE id=?",
                    (new_role, member['user_id'])
                )
                log_audit(db, 'CMS', session['user_id'], 'USER_ROLE_CHANGED', 'user',
                          str(member['user_id']), f"new_role={new_role}")
        log_audit(db, 'LMS', session['user_id'], 'MEMBER_UPDATED', 'member', str(mid))
        db.commit()
        return None


# ── Loans ─────────────────────────────────────────────────────────────────────

@lms_bp.route('/loans/new', methods=['GET', 'POST'])
@lms_write_required
def loans_new():
    db = get_db()
    loan_period = int(lms_setting(db, 'loan_period_days', 14))
    max_loans   = int(lms_setting(db, 'max_active_loans', 3))

    if request.method == 'POST':
        member_id = request.form.get('member_id', '').strip()
        book_id   = request.form.get('book_id', '').strip()
        due_date  = request.form.get('due_date', '').strip()
        note      = request.form.get('issue_note', '').strip() or None

        member = db.execute(
            'SELECT * FROM lms_members WHERE id=? OR member_code LIKE ?',
            (member_id, member_id)
        ).fetchone()
        if not member:
            flash('Member not found.', 'error')
            return redirect(url_for('lms.loans_new'))
        if member['member_status'] != 'active':
            flash(f'Member is {member["member_status"]} and cannot borrow.', 'error')
            return redirect(url_for('lms.loans_new'))

        open_count = db.execute(
            'SELECT COUNT(*) FROM lms_loans WHERE member_id=? AND returned_at IS NULL',
            (member['id'],)
        ).fetchone()[0]
        if open_count >= max_loans:
            flash(f'Member already has {open_count} active loan(s). Maximum is {max_loans}.', 'error')
            return redirect(url_for('lms.loans_new'))

        book = db.execute(
            'SELECT * FROM lms_books WHERE id=? OR book_code LIKE ?',
            (book_id, book_id)
        ).fetchone()
        if not book:
            flash('Book not found.', 'error')
            return redirect(url_for('lms.loans_new'))
        if book['copy_status'] != 'active':
            flash(f'Book copy status is "{book["copy_status"]}" and cannot be lent.', 'error')
            return redirect(url_for('lms.loans_new'))
        if db.execute('SELECT id FROM lms_loans WHERE book_id=? AND returned_at IS NULL', (book['id'],)).fetchone():
            flash('This book copy already has an open loan.', 'error')
            return redirect(url_for('lms.loans_new'))

        today_str = date.today().isoformat()
        if not due_date:
            due_date = (date.today() + timedelta(days=loan_period)).isoformat()
        if due_date < today_str:
            flash('Due date cannot be before today.', 'error')
            return redirect(url_for('lms.loans_new'))

        prefix = lms_setting(db, 'loan_prefix', 'L')
        lc = next_code(db, 'lms_loans', 'loan_code', prefix)
        db.execute(
            '''INSERT INTO lms_loans (loan_code, book_id, member_id, due_at, issued_by, issue_note)
               VALUES (?,?,?,?,?,?)''',
            (lc, book['id'], member['id'], due_date, session['user_id'], note)
        )
        log_audit(db, 'LMS', session['user_id'], 'BOOK_ISSUED', 'loan', lc,
                  f"book={book['book_code']} member={member['member_code']}")
        db.commit()
        flash(f'Book issued. Loan code: {lc}. Due: {due_date}.', 'success')
        return redirect(url_for('lms.loans_active'))

    suggested_due = (date.today() + timedelta(days=loan_period)).isoformat()
    prefill_member = request.args.get('member_id', '')
    prefill_book   = request.args.get('book_id', '')
    return render_template('lms/loan_new.html',
                           suggested_due=suggested_due,
                           prefill_member=prefill_member,
                           prefill_book=prefill_book)


@lms_bp.route('/loans/active')
@lms_access_required
def loans_active():
    db   = get_db()
    q    = request.args.get('q', '').strip()
    page = max(1, int(request.args.get('page', 1)))
    today = date.today().isoformat()

    base = '''SELECT l.*, b.title_en, b.book_code, m.full_name_en, m.member_code,
                     CASE WHEN l.due_at < ? THEN 1 ELSE 0 END AS is_overdue
              FROM lms_loans l
              JOIN lms_books b ON l.book_id = b.id
              JOIN lms_members m ON l.member_id = m.id
              WHERE l.returned_at IS NULL'''
    params = [today]
    if q:
        like = f'%{q}%'
        base += ' AND (b.book_code LIKE ? OR b.title_en LIKE ? OR m.full_name_en LIKE ? OR m.member_code LIKE ? OR l.loan_code LIKE ?)'
        params.extend([like, like, like, like, like])

    total  = db.execute(f'SELECT COUNT(*) FROM ({base}) AS _c', params).fetchone()[0]
    pages  = max(1, math.ceil(total / PER_PAGE))
    offset = (page - 1) * PER_PAGE
    loans  = db.execute(f'{base} ORDER BY l.due_at LIMIT ? OFFSET ?', params + [PER_PAGE, offset]).fetchall()
    return render_template('lms/loans_active.html',
                           loans=loans, q=q, page=page, pages=pages,
                           total=total, today=today)


@lms_bp.route('/loans/overdue')
@lms_access_required
def loans_overdue():
    db    = get_db()
    today = date.today().isoformat()
    q     = request.args.get('q', '').strip()
    page  = max(1, int(request.args.get('page', 1)))

    base = '''SELECT l.*, b.title_en, b.book_code, m.full_name_en, m.member_code,
                     CAST((julianday('now') - julianday(l.due_at)) AS INTEGER) AS days_overdue
              FROM lms_loans l
              JOIN lms_books b ON l.book_id = b.id
              JOIN lms_members m ON l.member_id = m.id
              WHERE l.returned_at IS NULL AND l.due_at < ?'''
    params = [today]
    if q:
        like = f'%{q}%'
        base += ' AND (b.book_code LIKE ? OR b.title_en LIKE ? OR m.full_name_en LIKE ? OR m.member_code LIKE ?)'
        params.extend([like, like, like, like])

    total  = db.execute(f'SELECT COUNT(*) FROM ({base}) AS _c', params).fetchone()[0]
    pages  = max(1, math.ceil(total / PER_PAGE))
    offset = (page - 1) * PER_PAGE
    loans  = db.execute(f'{base} ORDER BY l.due_at LIMIT ? OFFSET ?', params + [PER_PAGE, offset]).fetchall()
    return render_template('lms/loans_overdue.html',
                           loans=loans, q=q, page=page, pages=pages,
                           total=total, today=today)


# ── Returns ───────────────────────────────────────────────────────────────────

@lms_bp.route('/returns', methods=['GET', 'POST'])
@lms_write_required
def returns():
    db  = get_db()
    loan = None
    q    = request.args.get('q', '').strip()

    if q:
        loan = db.execute(
            '''SELECT l.*, b.title_en, b.book_code, b.copy_status,
                      m.full_name_en, m.member_code
               FROM lms_loans l
               JOIN lms_books b ON l.book_id = b.id
               JOIN lms_members m ON l.member_id = m.id
               WHERE l.returned_at IS NULL
                 AND (l.loan_code LIKE ? OR b.book_code LIKE ? OR m.member_code LIKE ?)''',
            (f'%{q}%', f'%{q}%', f'%{q}%')
        ).fetchone()

    if request.method == 'POST':
        loan_id     = request.form.get('loan_id')
        condition   = request.form.get('condition', 'active')
        return_note = request.form.get('return_note', '').strip() or None

        loan_row = db.execute(
            '''SELECT l.*, b.book_code FROM lms_loans l
               JOIN lms_books b ON l.book_id = b.id
               WHERE l.id=? AND l.returned_at IS NULL''', (loan_id,)
        ).fetchone()
        if not loan_row:
            flash('Loan not found or already returned.', 'error')
            return redirect(url_for('lms.returns'))

        db.execute(
            "UPDATE lms_loans SET returned_at=datetime('now'), received_by=?, return_note=? WHERE id=?",
            (session['user_id'], return_note, loan_id)
        )
        db.execute(
            "UPDATE lms_books SET copy_status=?, updated_at=datetime('now') WHERE id=?",
            (condition, loan_row['book_id'])
        )
        log_audit(db, 'LMS', session['user_id'], 'BOOK_RETURNED', 'loan', loan_row['loan_code'],
                  f"condition={condition}")
        db.commit()
        flash(f'Book {loan_row["book_code"]} returned successfully.', 'success')
        return redirect(url_for('lms.returns'))

    return render_template('lms/returns.html', loan=loan, q=q)


# ── Reports ───────────────────────────────────────────────────────────────────

@lms_bp.route('/reports')
@lms_access_required
def reports():
    db    = get_db()
    today = date.today().isoformat()
    report = request.args.get('report', 'summary')

    data = {}
    if report == 'summary':
        data['stats'] = {
            'total':    db.execute('SELECT COUNT(*) FROM lms_books').fetchone()[0],
            'active':   db.execute("SELECT COUNT(*) FROM lms_books WHERE copy_status='active'").fetchone()[0],
            'borrowed': db.execute('SELECT COUNT(*) FROM lms_loans WHERE returned_at IS NULL').fetchone()[0],
            'overdue':  db.execute('SELECT COUNT(*) FROM lms_loans WHERE returned_at IS NULL AND due_at < ?', (today,)).fetchone()[0],
            'members':  db.execute("SELECT COUNT(*) FROM lms_members WHERE member_status='active'").fetchone()[0],
            'lost':     db.execute("SELECT COUNT(*) FROM lms_books WHERE copy_status IN ('lost','damaged')").fetchone()[0],
        }
        data['by_cat'] = db.execute(
            '''SELECT c.name_en, COUNT(b.id) AS cnt
               FROM lms_categories c LEFT JOIN lms_books b ON b.category_id=c.id
               GROUP BY c.id ORDER BY cnt DESC'''
        ).fetchall()
        data['top_books'] = db.execute(
            '''SELECT b.title_en, b.book_code, COUNT(l.id) AS loan_count
               FROM lms_books b LEFT JOIN lms_loans l ON l.book_id=b.id
               GROUP BY b.id ORDER BY loan_count DESC LIMIT 10'''
        ).fetchall()

    elif report == 'inventory':
        data['books'] = db.execute(
            '''SELECT b.*, c.name_en AS cat_name, s.name_en AS shelf_name
               FROM lms_books b
               LEFT JOIN lms_categories c ON b.category_id=c.id
               LEFT JOIN lms_shelves s ON b.shelf_id=s.id
               ORDER BY b.book_code'''
        ).fetchall()

    elif report == 'overdue':
        data['loans'] = db.execute(
            '''SELECT l.*, b.title_en, b.book_code, m.full_name_en, m.member_code, m.phone,
                      CAST((julianday('now') - julianday(l.due_at)) AS INTEGER) AS days_overdue
               FROM lms_loans l
               JOIN lms_books b ON l.book_id=b.id
               JOIN lms_members m ON l.member_id=m.id
               WHERE l.returned_at IS NULL AND l.due_at < ?
               ORDER BY l.due_at''', (today,)
        ).fetchall()

    elif report == 'circulation':
        date_from = request.args.get('from', (date.today() - timedelta(days=30)).isoformat())
        date_to   = request.args.get('to', today)
        data['loans'] = db.execute(
            '''SELECT l.*, b.title_en, b.book_code, m.full_name_en, m.member_code
               FROM lms_loans l
               JOIN lms_books b ON l.book_id=b.id
               JOIN lms_members m ON l.member_id=m.id
               WHERE l.borrowed_at BETWEEN ? AND ?
               ORDER BY l.borrowed_at DESC''',
            (date_from, date_to + ' 23:59:59')
        ).fetchall()
        data['date_from'] = date_from
        data['date_to']   = date_to

    return render_template('lms/reports.html', report=report, data=data, today=today)


@lms_bp.route('/reports/export/<report_type>')
@lms_access_required
def reports_export(report_type):
    db    = get_db()
    today = date.today().isoformat()
    output = io.StringIO()
    writer = csv.writer(output)

    if report_type == 'inventory':
        writer.writerow(['Book Code', 'Title (EN)', 'Title (AM)', 'Author', 'ISBN', 'Category', 'Shelf', 'Status', 'Language'])
        rows = db.execute(
            '''SELECT b.book_code, b.title_en, b.title_am, b.author, b.isbn,
                      c.name_en, s.name_en, b.copy_status, b.language
               FROM lms_books b
               LEFT JOIN lms_categories c ON b.category_id=c.id
               LEFT JOIN lms_shelves s ON b.shelf_id=s.id
               ORDER BY b.book_code'''
        ).fetchall()
        for r in rows:
            writer.writerow(list(r))

    elif report_type == 'overdue':
        writer.writerow(['Loan Code', 'Book Code', 'Title', 'Member Code', 'Member Name', 'Phone', 'Due Date', 'Days Overdue'])
        rows = db.execute(
            '''SELECT l.loan_code, b.book_code, b.title_en, m.member_code, m.full_name_en, m.phone,
                      l.due_at, CAST((julianday('now') - julianday(l.due_at)) AS INTEGER) AS days_overdue
               FROM lms_loans l
               JOIN lms_books b ON l.book_id=b.id
               JOIN lms_members m ON l.member_id=m.id
               WHERE l.returned_at IS NULL AND l.due_at < ?
               ORDER BY l.due_at''', (today,)
        ).fetchall()
        for r in rows:
            writer.writerow(list(r))

    elif report_type == 'members':
        writer.writerow(['Member Code', 'Name (EN)', 'Name (AM)', 'Phone', 'Address', 'Joined', 'Status'])
        rows = db.execute(
            'SELECT member_code, full_name_en, full_name_am, phone, community_or_address, joined_on, member_status FROM lms_members ORDER BY member_code'
        ).fetchall()
        for r in rows:
            writer.writerow(list(r))

    csv_data = output.getvalue()
    return Response(
        csv_data,
        mimetype='text/csv',
        headers={'Content-Disposition': f'attachment; filename={report_type}_{today}.csv'}
    )


# ── LMS Settings ──────────────────────────────────────────────────────────────

@lms_bp.route('/settings', methods=['GET', 'POST'])
@lms_write_required
def settings():
    db  = get_db()
    if request.method == 'POST':
        keys = ['loan_period_days', 'max_active_loans', 'due_soon_days',
                'book_prefix', 'member_prefix', 'loan_prefix',
                'library_name_en', 'library_name_am']
        for k in keys:
            v = request.form.get(k, '').strip()
            if v:
                db.execute(
                    'INSERT OR REPLACE INTO lms_settings (key, value) VALUES (?, ?)',
                    (k, v)
                )
        log_audit(db, 'LMS', session['user_id'], 'LMS_SETTINGS_UPDATED')
        db.commit()
        flash('Settings saved.', 'success')
        return redirect(url_for('lms.settings'))

    s = {r['key']: r['value'] for r in db.execute('SELECT * FROM lms_settings').fetchall()}
    cats = db.execute(
        '''SELECT c.*, COUNT(b.id) AS book_count
           FROM lms_categories c
           LEFT JOIN lms_books b ON b.category_id = c.id
           GROUP BY c.id ORDER BY c.name_en'''
    ).fetchall()
    shelves = db.execute(
        '''SELECT s.*, COUNT(b.id) AS book_count
           FROM lms_shelves s
           LEFT JOIN lms_books b ON b.shelf_id = s.id
           GROUP BY s.id ORDER BY s.name_en'''
    ).fetchall()
    return render_template('lms/settings.html', s=s, cats=cats, shelves=shelves)


@lms_bp.route('/settings/category/add', methods=['POST'])
@lms_write_required
def add_category():
    db  = get_db()
    name_en = request.form.get('name_en', '').strip()
    name_am = request.form.get('name_am', '').strip()
    if not name_en:
        flash('English name is required.', 'error')
    else:
        if db.execute('SELECT id FROM lms_categories WHERE LOWER(name_en) = LOWER(?)', (name_en,)).fetchone():
            flash(f'Category "{name_en}" already exists.', 'error')
        else:
            db.execute('INSERT INTO lms_categories (name_en, name_am) VALUES (?, ?)', (name_en, name_am))
            db.commit()
            flash(f'Category "{name_en}" added.', 'success')
    return redirect(url_for('lms.settings'))


@lms_bp.route('/settings/category/<int:cid>/edit', methods=['POST'])
@lms_write_required
def edit_category(cid):
    db  = get_db()
    if not db.execute('SELECT * FROM lms_categories WHERE id=?', (cid,)).fetchone():
        abort(404)
    name_en = request.form.get('name_en', '').strip()
    name_am = request.form.get('name_am', '').strip()
    if not name_en:
        flash('English name is required.', 'error')
    else:
        db.execute('UPDATE lms_categories SET name_en=?, name_am=? WHERE id=?', (name_en, name_am, cid))
        log_audit(db, 'LMS', session['user_id'], 'CATEGORY_UPDATED', 'category', str(cid))
        db.commit()
        flash(f'Category updated to "{name_en}".', 'success')
    return redirect(url_for('lms.settings'))


@lms_bp.route('/settings/category/<int:cid>/delete', methods=['POST'])
@lms_write_required
def delete_category(cid):
    db  = get_db()
    used = db.execute('SELECT COUNT(*) FROM lms_books WHERE category_id=?', (cid,)).fetchone()[0]
    if used:
        flash(f'Cannot delete: {used} book(s) are assigned to this category. Reassign them first.', 'error')
    else:
        db.execute('DELETE FROM lms_categories WHERE id=?', (cid,))
        log_audit(db, 'LMS', session['user_id'], 'CATEGORY_DELETED', 'category', str(cid))
        db.commit()
        flash('Category deleted.', 'success')
    return redirect(url_for('lms.settings'))


@lms_bp.route('/settings/shelf/add', methods=['POST'])
@lms_write_required
def add_shelf():
    db  = get_db()
    name_en = request.form.get('name_en', '').strip()
    name_am = request.form.get('name_am', '').strip()
    if not name_en:
        flash('English name is required.', 'error')
    else:
        if db.execute('SELECT id FROM lms_shelves WHERE LOWER(name_en) = LOWER(?)', (name_en,)).fetchone():
            flash(f'Shelf "{name_en}" already exists.', 'error')
        else:
            db.execute('INSERT INTO lms_shelves (name_en, name_am) VALUES (?, ?)', (name_en, name_am))
            db.commit()
            flash(f'Shelf "{name_en}" added.', 'success')
    return redirect(url_for('lms.settings'))


@lms_bp.route('/settings/shelf/<int:sid>/edit', methods=['POST'])
@lms_write_required
def edit_shelf(sid):
    db  = get_db()
    if not db.execute('SELECT * FROM lms_shelves WHERE id=?', (sid,)).fetchone():
        abort(404)
    name_en = request.form.get('name_en', '').strip()
    name_am = request.form.get('name_am', '').strip()
    if not name_en:
        flash('English name is required.', 'error')
    else:
        db.execute('UPDATE lms_shelves SET name_en=?, name_am=? WHERE id=?', (name_en, name_am, sid))
        log_audit(db, 'LMS', session['user_id'], 'SHELF_UPDATED', 'shelf', str(sid))
        db.commit()
        flash(f'Shelf updated to "{name_en}".', 'success')
    return redirect(url_for('lms.settings'))


@lms_bp.route('/settings/shelf/<int:sid>/delete', methods=['POST'])
@lms_write_required
def delete_shelf(sid):
    db  = get_db()
    used = db.execute('SELECT COUNT(*) FROM lms_books WHERE shelf_id=?', (sid,)).fetchone()[0]
    if used:
        flash(f'Cannot delete: {used} book(s) are on this shelf. Reassign them first.', 'error')
    else:
        db.execute('DELETE FROM lms_shelves WHERE id=?', (sid,))
        log_audit(db, 'LMS', session['user_id'], 'SHELF_DELETED', 'shelf', str(sid))
        db.commit()
        flash('Shelf deleted.', 'success')
    return redirect(url_for('lms.settings'))


# ── AJAX search helpers ───────────────────────────────────────────────────────

@lms_bp.route('/api/search-member')
@lms_access_required
def api_search_member():
    from flask import jsonify
    q  = request.args.get('q', '').strip()
    if not q:
        return jsonify([])
    db  = get_db()
    rows = db.execute(
        '''SELECT id, member_code, full_name_en, full_name_am, member_status
           FROM lms_members
           WHERE (full_name_en LIKE ? OR member_code LIKE ? OR phone LIKE ?)
             AND member_status = 'active'
           LIMIT 10''',
        (f'%{q}%', f'%{q}%', f'%{q}%')
    ).fetchall()
    return jsonify([dict(r) for r in rows])


@lms_bp.route('/api/search-book')
@lms_access_required
def api_search_book():
    from flask import jsonify
    q  = request.args.get('q', '').strip()
    if not q:
        return jsonify([])
    db  = get_db()
    rows = db.execute(
        '''SELECT b.id, b.book_code, b.title_en, b.title_am, b.copy_status,
                  CASE WHEN l.id IS NULL THEN 1 ELSE 0 END AS available
           FROM lms_books b
           LEFT JOIN lms_loans l ON l.book_id=b.id AND l.returned_at IS NULL
           WHERE b.copy_status='active'
             AND (b.title_en LIKE ? OR b.book_code LIKE ? OR b.author LIKE ?)
           LIMIT 10''',
        (f'%{q}%', f'%{q}%', f'%{q}%')
    ).fetchall()
    return jsonify([dict(r) for r in rows])


# ═══════════════════════════════════════════════════════════════════════════════
# BORROWER PORTAL
# ═══════════════════════════════════════════════════════════════════════════════

def _get_linked_member(db, user_id):
    return db.execute('SELECT * FROM lms_members WHERE user_id = ?', (user_id,)).fetchone()


@lms_bp.route('/portal')
@borrower_required
def borrower_portal():
    db     = get_db()
    role   = session.get('user_role')
    today  = date.today().isoformat()

    if is_staff(role):
        return redirect(url_for('lms.dashboard'))

    member = _get_linked_member(db, session['user_id'])

    q     = request.args.get('q', '').strip()
    cat   = request.args.get('cat', '')
    page  = max(1, int(request.args.get('page', 1)))

    base = '''SELECT b.*, c.name_en AS cat_name,
                     CASE WHEN l.id IS NULL THEN 1 ELSE 0 END AS available,
                     (SELECT COUNT(*) FROM lms_borrow_requests r2
                      WHERE r2.book_id=b.id AND r2.status='pending') AS pending_requests
              FROM lms_books b
              LEFT JOIN lms_categories c ON b.category_id = c.id
              LEFT JOIN lms_loans l ON l.book_id = b.id AND l.returned_at IS NULL
              WHERE b.copy_status = 'active' '''
    params = []
    if q:
        like = f'%{q}%'
        base += ' AND (b.title_en LIKE ? OR b.title_am LIKE ? OR b.author LIKE ? OR b.book_code LIKE ?)'
        params.extend([like, like, like, like])
    if cat:
        base += ' AND b.category_id = ?'
        params.append(cat)

    total  = db.execute(f'SELECT COUNT(*) FROM ({base}) AS _c', params).fetchone()[0]
    pages  = max(1, math.ceil(total / PER_PAGE))
    offset = (page - 1) * PER_PAGE
    books  = db.execute(f'{base} ORDER BY b.title_en LIMIT ? OFFSET ?', params + [PER_PAGE, offset]).fetchall()

    my_requests = []
    my_loans    = []
    if member:
        my_requests = db.execute(
            '''SELECT r.*, b.title_en, b.book_code, b.author
               FROM lms_borrow_requests r
               JOIN lms_books b ON r.book_id = b.id
               WHERE r.member_id = ? AND r.status IN ('pending','approved')
               ORDER BY r.requested_at DESC''', (member['id'],)
        ).fetchall()
        my_loans = db.execute(
            '''SELECT l.*, b.title_en, b.book_code,
                      CASE WHEN l.due_at < ? THEN 1 ELSE 0 END AS is_overdue
               FROM lms_loans l
               JOIN lms_books b ON l.book_id = b.id
               WHERE l.member_id = ? AND l.returned_at IS NULL
               ORDER BY l.due_at''', (today, member['id'])
        ).fetchall()

    cats = db.execute('SELECT * FROM lms_categories ORDER BY name_en').fetchall()

    return render_template('lms/borrower_portal.html',
                           books=books, q=q, cat=cat,
                           page=page, pages=pages, total=total,
                           cats=cats, member=member,
                           my_requests=my_requests, my_loans=my_loans,
                           today=today)


@lms_bp.route('/portal/request/<int:book_id>', methods=['GET', 'POST'])
@borrower_required
def borrower_request(book_id):
    db   = get_db()
    role = session.get('user_role')
    if is_staff(role):
        abort(403)

    member = _get_linked_member(db, session['user_id'])

    book = db.execute(
        '''SELECT b.*, c.name_en AS cat_name, s.name_en AS shelf_name,
                  CASE WHEN l.id IS NULL THEN 1 ELSE 0 END AS available,
                  (SELECT COUNT(*) FROM lms_borrow_requests r2
                   WHERE r2.book_id=b.id AND r2.status='pending') AS queue_len
           FROM lms_books b
           LEFT JOIN lms_categories c ON b.category_id=c.id
           LEFT JOIN lms_shelves s    ON b.shelf_id=s.id
           LEFT JOIN lms_loans l      ON l.book_id=b.id AND l.returned_at IS NULL
           WHERE b.id=? AND b.copy_status='active' ''', (book_id,)
    ).fetchone()

    if not book:
        flash('Book not found or not available.', 'error')
        return redirect(url_for('lms.borrower_portal'))

    existing = None
    if member:
        existing = db.execute(
            '''SELECT * FROM lms_borrow_requests
               WHERE book_id=? AND member_id=? AND status IN ('pending','approved')''',
            (book_id, member['id'])
        ).fetchone()

    if request.method == 'GET':
        return render_template('lms/borrower_request_form.html',
                               book=book, member=member, existing=existing)

    if not member:
        flash('Your account is not linked to a library member record. Ask a librarian.', 'error')
        return redirect(url_for('lms.borrower_request', book_id=book_id))
    if member['member_status'] != 'active':
        flash('Your library membership is not active.', 'error')
        return redirect(url_for('lms.borrower_request', book_id=book_id))
    if existing:
        flash('You already have a pending or approved request for this book.', 'warning')
        return redirect(url_for('lms.borrower_request', book_id=book_id))

    max_loans  = int(lms_setting(db, 'max_active_loans', 3))
    open_loans = db.execute(
        'SELECT COUNT(*) FROM lms_loans WHERE member_id=? AND returned_at IS NULL',
        (member['id'],)
    ).fetchone()[0]
    if open_loans >= max_loans:
        flash(f'You already have {open_loans} active loan(s). Return a book before requesting another.', 'error')
        return redirect(url_for('lms.borrower_request', book_id=book_id))

    queue_pos = db.execute(
        "SELECT COUNT(*) + 1 AS pos FROM lms_borrow_requests WHERE book_id=? AND status='pending'",
        (book_id,)
    ).fetchone()[0]
    note      = request.form.get('request_note', '').strip() or None
    req_code  = next_code(db, 'lms_borrow_requests', 'request_code', 'REQ')

    db.execute(
        '''INSERT INTO lms_borrow_requests
           (request_code, book_id, member_id, user_id, status, queue_position, request_note)
           VALUES (?,?,?,?,?,?,?)''',
        (req_code, book_id, member['id'], session['user_id'], 'pending', queue_pos, note)
    )
    log_audit(db, 'LMS', session['user_id'], 'BORROW_REQUESTED', 'request', req_code,
              f"book={book['book_code']} member={member['member_code']} queue={queue_pos}")
    db.commit()
    flash(f'Request submitted! You are #{queue_pos} in the queue for "{book["title_en"]}".', 'success')
    return redirect(url_for('lms.borrower_portal'))


@lms_bp.route('/portal/request/<int:req_id>/cancel', methods=['POST'])
@borrower_required
def borrower_cancel_request(req_id):
    db  = get_db()
    req = db.execute(
        'SELECT * FROM lms_borrow_requests WHERE id=? AND user_id=?',
        (req_id, session['user_id'])
    ).fetchone()
    if not req:
        abort(404)
    if req['status'] not in ('pending',):
        flash('Only pending requests can be cancelled.', 'error')
        return redirect(url_for('lms.borrower_portal'))

    db.execute(
        "UPDATE lms_borrow_requests SET status='cancelled', decided_at=datetime('now') WHERE id=?",
        (req_id,)
    )
    _requeue_book(db, req['book_id'])
    log_audit(db, 'LMS', session['user_id'], 'REQUEST_CANCELLED', 'request', req['request_code'])
    db.commit()
    flash('Request cancelled.', 'success')
    return redirect(url_for('lms.borrower_portal'))


@lms_bp.route('/portal/history')
@borrower_required
def borrower_history():
    db  = get_db()
    if is_staff(session.get('user_role')):
        abort(403)
    member = _get_linked_member(db, session['user_id'])
    if not member:
        flash('Your account is not linked to a library member record.', 'error')
        return redirect(url_for('lms.borrower_portal'))

    requests = db.execute(
        '''SELECT r.*, b.title_en, b.book_code, b.author,
                  u.display_name AS decided_by_name
           FROM lms_borrow_requests r
           JOIN lms_books b ON r.book_id = b.id
           LEFT JOIN users u ON r.decided_by = u.id
           WHERE r.member_id = ?
           ORDER BY r.requested_at DESC''', (member['id'],)
    ).fetchall()

    loans = db.execute(
        '''SELECT l.*, b.title_en, b.book_code
           FROM lms_loans l JOIN lms_books b ON l.book_id = b.id
           WHERE l.member_id = ? ORDER BY l.borrowed_at DESC''', (member['id'],)
    ).fetchall()

    return render_template('lms/borrower_history.html',
                           member=member, requests=requests, loans=loans)


# ═══════════════════════════════════════════════════════════════════════════════
# LIBRARIAN: REQUEST QUEUE
# ═══════════════════════════════════════════════════════════════════════════════

@lms_bp.route('/requests')
@lms_access_required
def requests_queue():
    db    = get_db()
    q     = request.args.get('q', '').strip()
    status_filter = request.args.get('status', 'pending')
    page  = max(1, int(request.args.get('page', 1)))

    base = '''SELECT r.*, b.title_en, b.book_code, b.copy_status,
                     m.full_name_en, m.member_code, m.member_status,
                     CASE WHEN l.id IS NULL THEN 1 ELSE 0 END AS book_available
              FROM lms_borrow_requests r
              JOIN lms_books b ON r.book_id = b.id
              JOIN lms_members m ON r.member_id = m.id
              LEFT JOIN lms_loans l ON l.book_id = b.id AND l.returned_at IS NULL
              WHERE 1=1'''
    params = []
    if status_filter:
        base += ' AND r.status = ?'; params.append(status_filter)
    if q:
        like = f'%{q}%'
        base += ' AND (b.title_en LIKE ? OR b.book_code LIKE ? OR m.full_name_en LIKE ? OR m.member_code LIKE ? OR r.request_code LIKE ?)'
        params.extend([like, like, like, like, like])

    total  = db.execute(f'SELECT COUNT(*) FROM ({base}) AS _c', params).fetchone()[0]
    pages  = max(1, math.ceil(total / PER_PAGE))
    offset = (page - 1) * PER_PAGE
    reqs   = db.execute(
        f'{base} ORDER BY r.queue_position, r.requested_at LIMIT ? OFFSET ?',
        params + [PER_PAGE, offset]
    ).fetchall()

    counts = {}
    for s in ('pending', 'approved', 'rejected', 'fulfilled', 'cancelled'):
        counts[s] = db.execute('SELECT COUNT(*) FROM lms_borrow_requests WHERE status=?', (s,)).fetchone()[0]

    return render_template('lms/requests_queue.html',
                           reqs=reqs, q=q, status_filter=status_filter,
                           page=page, pages=pages, total=total, counts=counts)


@lms_bp.route('/requests/<int:req_id>')
@lms_access_required
def request_detail(req_id):
    db  = get_db()
    req = db.execute(
        '''SELECT r.*,
                  b.title_en, b.title_am, b.book_code, b.author, b.isbn,
                  b.copy_status, b.language, b.publisher, b.publication_year,
                  c.name_en AS cat_name, s.name_en AS shelf_name,
                  m.full_name_en, m.full_name_am, m.member_code,
                  m.phone, m.community_or_address, m.member_status,
                  CASE WHEN l.id IS NULL THEN 1 ELSE 0 END AS book_available,
                  u.display_name AS decided_by_name,
                  ru.display_name AS requester_name
           FROM lms_borrow_requests r
           JOIN lms_books b     ON r.book_id   = b.id
           LEFT JOIN lms_categories c ON b.category_id = c.id
           LEFT JOIN lms_shelves   s ON b.shelf_id    = s.id
           JOIN lms_members m    ON r.member_id  = m.id
           LEFT JOIN lms_loans l ON l.book_id = b.id AND l.returned_at IS NULL
           LEFT JOIN users u     ON r.decided_by = u.id
           LEFT JOIN users ru    ON r.user_id    = ru.id
           WHERE r.id = ?''', (req_id,)
    ).fetchone()
    if not req:
        abort(404)

    queue = db.execute(
        '''SELECT r2.*, m2.full_name_en, m2.member_code
           FROM lms_borrow_requests r2
           JOIN lms_members m2 ON r2.member_id = m2.id
           WHERE r2.book_id = ? AND r2.status = 'pending'
           ORDER BY r2.queue_position''',
        (req['book_id'],)
    ).fetchall()

    loan_history = db.execute(
        '''SELECT l.*, b2.title_en, b2.book_code
           FROM lms_loans l JOIN lms_books b2 ON l.book_id = b2.id
           WHERE l.member_id = ? ORDER BY l.borrowed_at DESC LIMIT 10''',
        (req['member_id'],)
    ).fetchall()

    loan_period   = int(lms_setting(db, 'loan_period_days', 14))
    suggested_due = (date.today() + timedelta(days=loan_period)).isoformat()

    return render_template('lms/request_detail.html',
                           req=req, queue=queue,
                           loan_history=loan_history,
                           suggested_due=suggested_due)


@lms_bp.route('/requests/<int:req_id>/approve', methods=['POST'])
@lms_write_required
def request_approve(req_id):
    db  = get_db()
    req = db.execute(
        '''SELECT r.*, b.book_code, b.copy_status, m.member_code, m.member_status
           FROM lms_borrow_requests r
           JOIN lms_books b ON r.book_id = b.id
           JOIN lms_members m ON r.member_id = m.id
           WHERE r.id=?''', (req_id,)
    ).fetchone()
    if not req:
        abort(404)
    if req['status'] != 'pending':
        flash('Only pending requests can be approved.', 'error')
        return redirect(url_for('lms.requests_queue'))

    if req['copy_status'] != 'active':
        flash(f'Book is currently "{req["copy_status"]}" and cannot be lent.', 'error')
        return redirect(url_for('lms.requests_queue'))
    if req['member_status'] != 'active':
        flash(f'Member is "{req["member_status"]}" and cannot borrow.', 'error')
        return redirect(url_for('lms.requests_queue'))

    if db.execute('SELECT id FROM lms_loans WHERE book_id=? AND returned_at IS NULL', (req['book_id'],)).fetchone():
        flash('This book copy is already on loan. Cannot approve.', 'error')
        return redirect(url_for('lms.requests_queue'))

    max_loans  = int(lms_setting(db, 'max_active_loans', 3))
    open_count = db.execute(
        'SELECT COUNT(*) FROM lms_loans WHERE member_id=? AND returned_at IS NULL',
        (req['member_id'],)
    ).fetchone()[0]
    if open_count >= max_loans:
        flash(f'Member already has {open_count} active loan(s). Cannot approve.', 'error')
        return redirect(url_for('lms.requests_queue'))

    loan_period   = int(lms_setting(db, 'loan_period_days', 14))
    due_date      = (date.today() + timedelta(days=loan_period)).isoformat()
    decision_note = request.form.get('decision_note', '').strip() or None
    loan_prefix   = lms_setting(db, 'loan_prefix', 'L')
    lc            = next_code(db, 'lms_loans', 'loan_code', loan_prefix)

    db.execute(
        '''INSERT INTO lms_loans (loan_code, book_id, member_id, due_at, issued_by, issue_note)
           VALUES (?,?,?,?,?,?)''',
        (lc, req['book_id'], req['member_id'], due_date, session['user_id'], decision_note)
    )
    db.execute(
        '''UPDATE lms_borrow_requests
           SET status='fulfilled', decided_by=?, decided_at=datetime('now'), decision_note=?
           WHERE id=?''',
        (session['user_id'], decision_note, req_id)
    )
    db.execute(
        '''UPDATE lms_borrow_requests SET status='cancelled',
           decided_at=datetime('now'),
           decision_note='Book issued to another requester'
           WHERE book_id=? AND id!=? AND status='pending' ''',
        (req['book_id'], req_id)
    )
    log_audit(db, 'LMS', session['user_id'], 'REQUEST_APPROVED', 'request', req['request_code'],
              f"loan={lc} book={req['book_code']} member={req['member_code']}")
    db.commit()
    flash(f'Request approved. Loan {lc} created for {req["member_code"]}. Due: {due_date}.', 'success')
    return redirect(url_for('lms.requests_queue'))


@lms_bp.route('/requests/<int:req_id>/reject', methods=['POST'])
@lms_write_required
def request_reject(req_id):
    db  = get_db()
    req = db.execute(
        '''SELECT r.*, b.book_code, m.member_code
           FROM lms_borrow_requests r
           JOIN lms_books b ON r.book_id=b.id
           JOIN lms_members m ON r.member_id=m.id
           WHERE r.id=?''', (req_id,)
    ).fetchone()
    if not req or req['status'] != 'pending':
        flash('Request not found or not pending.', 'error')
        return redirect(url_for('lms.requests_queue'))

    decision_note = request.form.get('decision_note', '').strip() or None
    db.execute(
        '''UPDATE lms_borrow_requests
           SET status='rejected', decided_by=?, decided_at=datetime('now'), decision_note=?
           WHERE id=?''',
        (session['user_id'], decision_note, req_id)
    )
    _requeue_book(db, req['book_id'])
    log_audit(db, 'LMS', session['user_id'], 'REQUEST_REJECTED', 'request', req['request_code'])
    db.commit()
    flash(f'Request {req["request_code"]} rejected.', 'success')
    return redirect(url_for('lms.requests_queue'))


def _requeue_book(db, book_id):
    remaining = db.execute(
        '''SELECT id FROM lms_borrow_requests
           WHERE book_id=? AND status='pending'
           ORDER BY requested_at''', (book_id,)
    ).fetchall()
    for pos, row in enumerate(remaining, start=1):
        db.execute('UPDATE lms_borrow_requests SET queue_position=? WHERE id=?', (pos, row['id']))


# ── Public catalogue ──────────────────────────────────────────────────────────

@lms_bp.route('/catalogue')
def catalogue():
    db    = get_db()
    q     = request.args.get('q', '').strip()
    cat   = request.args.get('cat', '')
    page  = max(1, int(request.args.get('page', 1)))

    base = '''SELECT b.*, c.name_en AS cat_name,
                     CASE WHEN l.id IS NULL THEN 1 ELSE 0 END AS available,
                     (SELECT COUNT(*) FROM lms_borrow_requests r2
                      WHERE r2.book_id=b.id AND r2.status='pending') AS queue_len
              FROM lms_books b
              LEFT JOIN lms_categories c ON b.category_id = c.id
              LEFT JOIN lms_loans l ON l.book_id = b.id AND l.returned_at IS NULL
              WHERE b.copy_status = 'active' '''
    params = []
    if q:
        like = f'%{q}%'
        base += ' AND (b.title_en LIKE ? OR b.title_am LIKE ? OR b.author LIKE ? OR b.book_code LIKE ?)'
        params.extend([like, like, like, like])
    if cat:
        base += ' AND b.category_id = ?'
        params.append(cat)

    total  = db.execute(f'SELECT COUNT(*) FROM ({base}) AS _c', params).fetchone()[0]
    pages  = max(1, math.ceil(total / PER_PAGE))
    offset = (page - 1) * PER_PAGE
    books  = db.execute(f'{base} ORDER BY b.title_en LIMIT ? OFFSET ?', params + [PER_PAGE, offset]).fetchall()
    cats   = db.execute('SELECT * FROM lms_categories ORDER BY name_en').fetchall()

    return render_template('lms/catalogue.html',
                           books=books, q=q, cat=cat,
                           page=page, pages=pages, total=total, cats=cats)


@lms_bp.route('/api/search-book-public')
def api_search_book_public():
    from flask import jsonify
    q = request.args.get('q', '').strip()
    if not q:
        return jsonify([])
    db  = get_db()
    rows = db.execute(
        '''SELECT b.id, b.book_code, b.title_en, b.author,
                  CASE WHEN l.id IS NULL THEN 1 ELSE 0 END AS available
           FROM lms_books b
           LEFT JOIN lms_loans l ON l.book_id=b.id AND l.returned_at IS NULL
           WHERE b.copy_status='active'
             AND (b.title_en LIKE ? OR b.book_code LIKE ? OR b.author LIKE ?)
           LIMIT 10''',
        (f'%{q}%', f'%{q}%', f'%{q}%')
    ).fetchall()
    return jsonify([dict(r) for r in rows])
