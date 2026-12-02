from flask import Blueprint, render_template, session, redirect, url_for

tms_bp = Blueprint('tms', __name__)


@tms_bp.route('/')
def index():
    if 'user_id' not in session:
        return redirect(url_for('auth.login', next=url_for('tms.index'), module='TMS'))
    return render_template('tms/coming_soon.html', module_name='Teacher Management System',
                           module_code='TMS')
