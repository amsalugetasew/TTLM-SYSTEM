"""Member management: manual add/edit and Excel import with the
exists -> fill-empty-fields / not-exists -> insert rule. Every new member
gets a default username (member code) and password (member code) that must
be changed at first login."""
from io import BytesIO

from flask import request, redirect, url_for, render_template, flash, abort, send_file, session
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from werkzeug.security import generate_password_hash

from app import db
from app.helpers import (staff_required, log_audit, next_code, parse_int,
                         excel_cell, s)
from app.lms import lms_bp

MEMBER_COLUMNS = ['member_code', 'full_name', 'phone', 'address', 'status', 'notes']


def _member_stats(member_id):
    row = db.one(
        '''SELECT COUNT(*) FILTER (WHERE returned_at IS NOT NULL) AS total,
                  COUNT(*) FILTER (WHERE returned_at IS NOT NULL AND returned_at <= due_at) AS ontime,
                  COUNT(*) FILTER (WHERE returned_at IS NULL) AS active,
                  COUNT(*) FILTER (WHERE returned_at IS NULL AND due_at < CURRENT_DATE) AS overdue
           FROM loans WHERE member_id = %s''', (member_id,)) or {}
    total = row.get('total') or 0
    ontime = row.get('ontime') or 0
    pct = round(100.0 * ontime / total, 1) if total else None
    return {'total': total, 'ontime': ontime,
            'active': row.get('active') or 0, 'overdue': row.get('overdue') or 0,
            'pct': pct}


def performance_label(pct):
    if pct is None:
        return 'New member', 'muted'
    if pct >= 85:
        return f'{pct}% on-time', 'ok'
    if pct >= 60:
        return f'{pct}% on-time', 'warn'
    return f'{pct}% on-time', 'bad'


@lms_bp.route('/members')
@staff_required
def members_list():
    q = (request.args.get('q') or '').strip()
    status = (request.args.get('status') or '').strip()
    page = max(1, parse_int(request.args.get('page'), 1) or 1)
    per = 25

    where, params = ['1=1'], []
    if q:
        like = f'%{q}%'
        where.append('(full_name ILIKE %s OR member_code ILIKE %s OR '
                     'phone ILIKE %s OR address ILIKE %s)')
        params += [like] * 4
    if status:
        where.append('status = %s')
        params.append(status)
    where_sql = ' AND '.join(where)

    total = db.scalar(f'SELECT COUNT(*) FROM members WHERE {where_sql}', params) or 0
    rows = db.q(
        f'''SELECT m.*,
                   (SELECT COUNT(*) FROM loans WHERE member_id = m.id AND returned_at IS NULL) AS active_loans
            FROM members m WHERE {where_sql}
            ORDER BY m.full_name LIMIT %s OFFSET %s''',
        params + [per, (page - 1) * per])
    return render_template('lms/members.html', members=rows, q=q, status=status,
                           total=total, page=page, pages=max(1, -(-total // per)))


@lms_bp.route('/members/<int:mid>')
@staff_required
def member_detail(mid):
    member = db.one('SELECT * FROM members WHERE id = %s', (mid,))
    if not member:
        abort(404)
    loans = db.q(
        '''SELECT l.*, b.title, b.book_code, b.shelf
           FROM loans l JOIN books b ON l.book_id = b.id
           WHERE l.member_id = %s ORDER BY l.borrowed_at DESC''', (mid,))
    stats = _member_stats(mid)
    requests = db.q(
        '''SELECT r.*, b.title, b.book_code FROM borrow_requests r
           JOIN books b ON r.book_id = b.id
           WHERE r.member_id = %s ORDER BY r.requested_at DESC LIMIT 30''', (mid,))
    return render_template('lms/member_detail.html', member=member, loans=loans,
                           stats=stats, requests=requests)


@lms_bp.route('/members/new', methods=['GET', 'POST'])
@staff_required
def member_new():
    if request.method == 'POST':
        result = _save_member(None)
        if isinstance(result, tuple):
            err, username, password = result
            if err:
                flash(err, 'error')
            else:
                flash(f'Member registered. Give them these credentials — '
                      f'Username: <b>{username}</b> | Password: <b>{password}</b>. '
                      f'They must change the password at first login.', 'success')
                return redirect(url_for('lms.members_list'))
        else:
            flash(result, 'error') if result else None
    member = {c: '' for c in MEMBER_COLUMNS}
    member['status'] = 'active'
    member['member_code'] = next_code('members', 'member_code',
                                      db.setting('member_prefix', 'M'))
    return render_template('lms/member_form.html', member=member, action='new')


@lms_bp.route('/members/<int:mid>/edit', methods=['GET', 'POST'])
@staff_required
def member_edit(mid):
    member = db.one('SELECT * FROM members WHERE id = %s', (mid,))
    if not member:
        abort(404)
    if request.method == 'POST':
        err = _save_member(mid)
        if err:
            flash(err, 'error')
        else:
            flash('Member updated.', 'success')
            return redirect(url_for('lms.member_detail', mid=mid))
    # Users that are either unlinked or already linked to this member
    linkable_users = db.q(
        '''SELECT id, username, display_name FROM users
           WHERE role = 'member'
             AND (id NOT IN (SELECT user_id FROM members WHERE user_id IS NOT NULL)
                  OR id = %s)
           ORDER BY display_name''', (member.get('user_id'),))
    return render_template('lms/member_form.html', member=member, action='edit',
                           linkable_users=linkable_users)


def _save_member(mid):
    full_name = (request.form.get('full_name') or '').strip()
    if not full_name:
        return 'Full name is required.'

    values = {
        'full_name': full_name,
        'phone': s(request.form.get('phone')),
        'address': s(request.form.get('address')),
        'status': (request.form.get('status') or 'active').strip(),
        'notes': s(request.form.get('notes')),
    }

    if mid is None:
        mc = (request.form.get('member_code') or '').strip() or \
            next_code('members', 'member_code', db.setting('member_prefix', 'M'))
        if db.one('SELECT id FROM members WHERE member_code = %s', (mc,)):
            return f'Member code {mc} already exists.'

        username = mc.lower()
        if db.one('SELECT id FROM users WHERE LOWER(username) = %s', (username,)):
            username = f"{mc.lower()}_{full_name[:4].lower().replace(' ', '')}"
        password = mc  # default password = member code

        db.execute(
            'INSERT INTO users (username, password_hash, display_name, role, '
            'must_change_password) VALUES (%s, %s, %s, %s, true)',
            (username, generate_password_hash(password), full_name, 'member'))
        uid = db.one('SELECT id FROM users WHERE username = %s', (username,))['id']
        db.execute(
            'INSERT INTO members (member_code, full_name, phone, address, status, '
            'notes, user_id) VALUES (%s,%s,%s,%s,%s,%s,%s)',
            (mc, full_name, values['phone'], values['address'],
             values['status'], values['notes'], uid))
        log_audit('MEMBER_ADDED', 'member', mc, f'user={username}')
        db.commit()
        return None, username, password

    db.execute(
        'UPDATE members SET full_name = %s, phone = %s, address = %s, '
        'status = %s, notes = %s, updated_at = now() WHERE id = %s',
        (values['full_name'], values['phone'], values['address'],
         values['status'], values['notes'], mid))

    # Allow staff to link / change the user account for this member
    new_uid = s(request.form.get('user_id'))
    if new_uid is not None:
        uid_val = int(new_uid) if new_uid else None
        db.execute('UPDATE members SET user_id = %s WHERE id = %s', (uid_val, mid))

    log_audit('MEMBER_UPDATED', 'member', mid)
    db.commit()
    return None


@lms_bp.route('/members/<int:mid>/delete', methods=['POST'])
@staff_required
def member_delete(mid):
    member = db.one('SELECT * FROM members WHERE id = %s', (mid,))
    if not member:
        abort(404)
    open_loans = db.scalar(
        'SELECT COUNT(*) FROM loans WHERE member_id = %s AND returned_at IS NULL', (mid,))
    if open_loans:
        flash('Cannot delete a member with active loans. Return all books first.', 'error')
        return redirect(url_for('lms.member_detail', mid=mid))
    # Delete related records, then the member and their user account
    db.execute('DELETE FROM borrow_requests WHERE member_id = %s', (mid,))
    db.execute('DELETE FROM loans WHERE member_id = %s', (mid,))
    uid = member.get('user_id')
    db.execute('DELETE FROM members WHERE id = %s', (mid,))
    if uid:
        db.execute('DELETE FROM audit_logs WHERE actor_id = %s', (uid,))
        db.execute('DELETE FROM users WHERE id = %s', (uid,))
    log_audit('MEMBER_DELETED', 'member', member['member_code'])
    db.commit()
    flash(f'Member "{member["full_name"]}" deleted.', 'success')
    return redirect(url_for('lms.members_list'))


@lms_bp.route('/members/<int:mid>/reset-password', methods=['POST'])
@staff_required
def member_reset_password(mid):
    """Reset a member's password back to their member code (forces change)."""
    member = db.one('SELECT * FROM members WHERE id = %s', (mid,))
    if not member or not member['user_id']:
        abort(404)
    db.execute(
        'UPDATE users SET password_hash = %s, must_change_password = true, '
        'updated_at = now() WHERE id = %s',
        (generate_password_hash(member['member_code']), member['user_id']))
    log_audit('MEMBER_PASSWORD_RESET', 'member', member['member_code'])
    db.commit()
    flash(f"Password for {member['full_name']} reset to their member code "
          f"({member['member_code']}); it must be changed at next login.", 'success')
    return redirect(url_for('lms.member_detail', mid=mid))


# ── Excel import ─────────────────────────────────────────────────────────────

@lms_bp.route('/members/import', methods=['GET', 'POST'])
@staff_required
def member_import():
    if request.method == 'POST':
        f = request.files.get('file')
        if not f or not f.filename.lower().endswith(('.xlsx', '.xls')):
            flash('Please choose an .xlsx file.', 'error')
            return redirect(url_for('lms.member_import'))
        try:
            result = _import_members_xlsx(f)
        except Exception as e:
            flash(f'Import failed: {e}', 'error')
            return redirect(url_for('lms.member_import'))
        flash(f"Members: {result['added']} added, {result['updated']} updated "
              f"(filled empty fields), {result['skipped']} skipped (no useful change).",
              'success')
        if result['errors']:
            flash('Row errors: ' + '; '.join(result['errors'][:5]), 'error')
        return redirect(url_for('lms.members_list'))

    # Fallback GET — redirect to members list (import is now modal-only)
    return redirect(url_for('lms.members_list'))


def _import_members_xlsx(fileobj):
    wb = load_workbook(fileobj, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise ValueError('The file is empty.')

    # Normalise header
    raw_header = rows[0]
    header = {}
    for i, h in enumerate(raw_header):
        if h is not None:
            key = str(h).strip().lower().replace(' ', '_')
            header[key] = i

    col = {c: header.get(c) for c in MEMBER_COLUMNS}
    if col.get('full_name') is None and col.get('member_code') is None:
        raise ValueError('"member_code" and "full_name" columns are required.')

    added = updated = skipped = 0
    errors = []
    prefix = db.setting('member_prefix', 'M')

    for n, row in enumerate(rows[1:], start=2):
        if row is None or all(v is None for v in row):
            continue

        def get(c):
            idx = col.get(c)
            if idx is None or idx >= len(row):
                return None
            return row[idx]

        try:
            mc = s(get('member_code'))
            full_name = s(get('full_name'))
            if not full_name:
                if not mc:
                    errors.append(f'Row {n}: no member_code / full_name')
                    continue
                full_name = mc
            if not mc:
                mc = next_code('members', 'member_code', prefix)

            values = {
                'phone':   s(get('phone')),
                'address': s(get('address')),
                'status':  s(get('status')) or 'active',
                'notes':   s(get('notes')),
            }

            existing = db.one('SELECT * FROM members WHERE member_code = %s', (mc,))
            if existing:
                updates, uparams = [], []
                for c, v in values.items():
                    if v is not None and v != '' and (existing.get(c) is None or existing.get(c) == ''):
                        updates.append(f'{c} = %s')
                        uparams.append(v)
                if updates:
                    db.execute(
                        f'UPDATE members SET {", ".join(updates)}, updated_at = now() '
                        'WHERE id = %s', uparams + [existing['id']])
                    db.commit()
                    updated += 1
                else:
                    skipped += 1
            else:
                username = mc.lower()
                if db.one('SELECT id FROM users WHERE LOWER(username) = %s', (username,)):
                    username = f"{mc.lower()}_{full_name[:4].lower().replace(' ', '')}"
                db.execute(
                    'INSERT INTO users (username, password_hash, display_name, role, '
                    'must_change_password) VALUES (%s, %s, %s, %s, true)',
                    (username, generate_password_hash(mc), full_name, 'member'))
                uid = db.one('SELECT id FROM users WHERE username = %s', (username,))['id']
                db.execute(
                    'INSERT INTO members (member_code, full_name, phone, address, '
                    'status, notes, user_id) VALUES (%s,%s,%s,%s,%s,%s,%s)',
                    (mc, full_name, values['phone'], values['address'],
                     values['status'], values['notes'], uid))
                db.commit()
                added += 1

        except Exception as e:
            errors.append(f'Row {n}: {e}')

    log_audit('MEMBER_IMPORT', 'member', '',
              f'added={added} updated={updated} skipped={skipped} errors={len(errors)}')
    return {'added': added, 'updated': updated, 'skipped': skipped, 'errors': errors}


@lms_bp.route('/members/template.xlsx')
@staff_required
def member_template():
    wb = Workbook()
    ws = wb.active
    ws.title = 'Members'
    ws.append(MEMBER_COLUMNS)
    ws.append(['M00001', 'Sample Member Name', '+251900000000', 'Addis Ababa',
               'active', 'Optional notes'])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True,
                     download_name='members_import_template.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
