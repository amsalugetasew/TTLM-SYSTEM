from flask import Blueprint, render_template, session, redirect, url_for

sms_bp = Blueprint('sms', __name__)


@sms_bp.route('/')
def index():
    if 'user_id' not in session:
        return redirect(url_for('auth.login', next=url_for('sms.index'), module='SMS'))
    return render_template('sms/coming_soon.html', module_name='Student Management System',
                           module_code='SMS')
