# Sera Community Management System (CMS)

A bilingual (English + Amharic) local-network web application for community management.

**Current active module:** Library Management System (LMS)
**Technology:** Python · Flask · SQLite · HTML/CSS · JavaScript

---

## Quick Start

```bash
# 1. Install dependencies
pip install flask werkzeug

# 2. Run the development server
python run.py
```

Open **http://localhost:5000** in your browser.

---

## Default Login

| Username | Password  | Role  |
|----------|-----------|-------|
| admin    | admin123  | Admin |

**Change this password immediately after first login.**

---

## Project Structure

```
community-management-system/
├── run.py                   ← Start the server
├── config.py                ← Configuration
├── requirements.txt
├── app/
│   ├── __init__.py          ← App factory
│   ├── database.py          ← SQLite init & helpers
│   ├── helpers.py           ← Decorators, audit, utilities
│   ├── core/routes.py       ← CMS home, admin, settings
│   ├── auth/routes.py       ← Login, logout, account
│   ├── lms/routes.py        ← Library module
│   ├── sms/routes.py        ← Coming-soon placeholder
│   ├── tms/routes.py        ← Coming-soon placeholder
│   ├── templates/           ← Jinja2 HTML templates
│   └── static/css/main.css  ← All styles
│           js/main.js       ← Interactivity
├── instance/cms.db          ← SQLite database (auto-created)
└── backups/                 ← Database backups
```

---

## Module Status

| Module | Status        | Route  |
|--------|---------------|--------|
| LMS    | ✅ Active     | /lms/  |
| SMS    | 🔜 Coming Soon| /sms/  |
| TMS    | 🔜 Coming Soon| /tms/  |

---

## Roles

| Role       | Access                                 |
|------------|----------------------------------------|
| admin      | Full platform + LMS                    |
| lms_admin  | Full LMS access                        |
| librarian  | Books, members, borrow, return         |
| viewer     | Read-only LMS access                   |

---

## Local Network Deployment

1. Run on the library server computer
2. Access from any device on the same Wi-Fi: `http://<server-ip>:5000`
3. No internet required for core functions

---

## Backups

Back up the `instance/cms.db` file regularly.
Keep a copy on a separate drive and test restores.
