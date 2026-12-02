"""Staff dashboard + reporting: day / week / month / quarter / year and
custom date ranges, with top-10 cards (chart + table)."""
import json
from datetime import date, timedelta

from flask import request, render_template

from app import db
from app.helpers import staff_required, parse_date
from app.lms import lms_bp


def _period_range():
    """Return (label, start, end) for ?period= today|week|month|quarter|year
    or custom from/to."""
    today = date.today()
    period = (request.args.get('period') or 'month').strip()
    if period == 'custom' and request.args.get('from'):
        start = parse_date(request.args.get('from'), today - timedelta(days=30))
        end = parse_date(request.args.get('to'), today)
        return 'custom', start, end
    if period == 'today':
        return period, today, today
    if period == 'week':
        return period, today - timedelta(days=6), today
    if period == 'quarter':
        q = (today.month - 1) // 3 + 1
        start = date(today.year, 3 * q - 2, 1)
        return period, start, today
    if period == 'year':
        return period, date(today.year, 1, 1), today
    return 'month', date(today.year, today.month, 1), today  # default: month


@lms_bp.route('/dashboard')
@staff_required
def dashboard():
    today = date.today()
    stats = {
        'books': db.scalar("SELECT COUNT(*) FROM books WHERE copy_status = 'active'") or 0,
        'available': db.scalar(
            "SELECT COUNT(*) FROM books b WHERE b.copy_status = 'active' AND NOT EXISTS "
            '(SELECT 1 FROM loans l WHERE l.book_id = b.id AND l.returned_at IS NULL)') or 0,
        'borrowed': db.scalar('SELECT COUNT(*) FROM loans WHERE returned_at IS NULL') or 0,
        'overdue': db.scalar(
            'SELECT COUNT(*) FROM loans WHERE returned_at IS NULL AND due_at < CURRENT_DATE') or 0,
        'members': db.scalar("SELECT COUNT(*) FROM members WHERE status = 'active'") or 0,
        'pending_requests': db.scalar(
            "SELECT COUNT(*) FROM borrow_requests WHERE status = 'pending'") or 0,
        'fines_outstanding': float(db.scalar(
            'SELECT COALESCE(SUM((CURRENT_DATE - due_at) * fine_per_day), 0) '
            'FROM loans WHERE returned_at IS NULL AND due_at < CURRENT_DATE') or 0),
    }

    # Loans per month (last 12 months) for the chart.
    monthly = db.q(
        '''SELECT to_char(date_trunc('month', borrowed_at), 'YYYY-MM') AS month,
                  COUNT(*) AS loans
           FROM loans
           WHERE borrowed_at >= date_trunc('month', CURRENT_DATE) - interval '11 months'
           GROUP BY 1 ORDER BY 1''')
    # Requests by status.
    req_status = db.q(
        'SELECT status, COUNT(*) AS n FROM borrow_requests GROUP BY status')
    # Books by category.
    by_cat = db.q(
        '''SELECT COALESCE(category, 'Uncategorized') AS cat, COUNT(*) AS n
           FROM books GROUP BY 1 ORDER BY n DESC LIMIT 10''')

    due_soon = db.q(
        '''SELECT l.due_at, b.title, b.book_code, m.full_name, m.member_code
           FROM loans l JOIN books b ON l.book_id = b.id JOIN members m ON l.member_id = m.id
           WHERE l.returned_at IS NULL AND l.due_at BETWEEN CURRENT_DATE AND CURRENT_DATE + 3
           ORDER BY l.due_at LIMIT 10''')
    overdue = db.q(
        '''SELECT l.due_at, b.title, b.book_code, m.full_name, m.member_code,
                  (CURRENT_DATE - l.due_at) AS days_overdue
           FROM loans l JOIN books b ON l.book_id = b.id JOIN members m ON l.member_id = m.id
           WHERE l.returned_at IS NULL AND l.due_at < CURRENT_DATE
           ORDER BY l.due_at LIMIT 10''')
    latest_requests = db.q(
        '''SELECT r.requested_at, r.status, b.title, m.full_name
           FROM borrow_requests r JOIN books b ON r.book_id = b.id
           JOIN members m ON r.member_id = m.id
           ORDER BY r.requested_at DESC LIMIT 8''')

    return render_template(
        'lms/dashboard.html', stats=stats, monthly=monthly, req_status=req_status,
        by_cat=by_cat, due_soon=due_soon, overdue=overdue,
        latest_requests=latest_requests, today=today,
        monthly_json=json.dumps(monthly),
        req_json=json.dumps(req_status), cat_json=json.dumps(by_cat))


@lms_bp.route('/reports')
@staff_required
def reports():
    period, start, end = _period_range()

    # Top 10 borrowed books in the range.
    top_books = db.q(
        '''SELECT b.title, b.book_code, COALESCE(b.category, '') AS category,
                  COUNT(l.id) AS loans
           FROM loans l JOIN books b ON l.book_id = b.id
           WHERE l.borrowed_at BETWEEN %s AND %s
           GROUP BY b.id, b.title, b.book_code, category
           ORDER BY loans DESC, b.title LIMIT 10''', (start, end))

    # Top 10 borrowers in the range, with performance.
    top_borrowers = db.q(
        '''SELECT m.member_code, m.full_name, COUNT(l.id) AS loans,
                  COUNT(*) FILTER (WHERE l.returned_at IS NOT NULL
                                   AND l.returned_at <= l.due_at) AS ontime,
                  COUNT(*) FILTER (WHERE l.returned_at IS NULL
                                   AND l.due_at < CURRENT_DATE) AS overdue_now
           FROM loans l JOIN members m ON l.member_id = m.id
           WHERE l.borrowed_at BETWEEN %s AND %s
           GROUP BY m.id, m.member_code, m.full_name
           ORDER BY loans DESC, m.full_name LIMIT 10''', (start, end))
    for r in top_borrowers:
        r['pct'] = round(100.0 * r['ontime'] / r['loans'], 1) if r['loans'] else None

    # Top 10 requested books in the range.
    top_requested = db.q(
        '''SELECT b.title, b.book_code, COALESCE(b.category, '') AS category,
                  COUNT(r.id) AS requests,
                  COUNT(*) FILTER (WHERE r.status = 'fulfilled') AS approved
           FROM borrow_requests r JOIN books b ON r.book_id = b.id
           WHERE r.requested_at::date BETWEEN %s AND %s
           GROUP BY b.id, b.title, b.book_code, category
           ORDER BY requests DESC, b.title LIMIT 10''', (start, end))

    # Summary cards for the range.
    summary = {
        'loans': db.scalar('SELECT COUNT(*) FROM loans WHERE borrowed_at BETWEEN %s AND %s',
                           (start, end)) or 0,
        'returns': db.scalar(
            'SELECT COUNT(*) FROM loans WHERE returned_at BETWEEN %s AND %s',
            (start, end)) or 0,
        'on_time': db.scalar(
            'SELECT COUNT(*) FROM loans WHERE returned_at BETWEEN %s AND %s '
            'AND returned_at <= due_at', (start, end)) or 0,
        'overdue_returns': db.scalar(
            'SELECT COUNT(*) FROM loans WHERE returned_at BETWEEN %s AND %s '
            'AND returned_at > due_at', (start, end)) or 0,
        'requests': db.scalar(
            'SELECT COUNT(*) FROM borrow_requests WHERE requested_at::date '
            'BETWEEN %s AND %s', (start, end)) or 0,
        'new_members': db.scalar(
            'SELECT COUNT(*) FROM members WHERE joined_on BETWEEN %s AND %s',
            (start, end)) or 0,
        'fines': float(db.scalar(
            'SELECT COALESCE(SUM(fine_amount), 0) FROM loans '
            'WHERE returned_at BETWEEN %s AND %s', (start, end)) or 0),
    }

    # Loans per day for the chart.
    per_day = db.q(
        '''SELECT borrowed_at::date AS d, COUNT(*) AS n
           FROM loans WHERE borrowed_at BETWEEN %s AND %s
           GROUP BY 1 ORDER BY 1''', (start, end))

    return render_template(
        'lms/reports.html', period=period, start=start, end=end,
        top_books=top_books, top_borrowers=top_borrowers,
        top_requested=top_requested, summary=summary, per_day=per_day,
        per_day_json=json.dumps([{'d': str(r['d']), 'n': r['n']} for r in per_day]),
        books_json=json.dumps(top_books),
        borrowers_json=json.dumps(
            [{**r, 'pct': r['pct']} for r in top_borrowers]),
        requested_json=json.dumps(top_requested))
