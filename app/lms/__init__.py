from flask import Blueprint

lms_bp = Blueprint('lms', __name__, template_folder='templates')

from app.lms import books, members, circulation, portal, reports, barcode  # noqa: E402,F401
