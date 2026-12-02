# Community Library Management System

A simple, one-click library system on PostgreSQL (Neon).

## Run

```
pip install -r requirements.txt
python run.py
```

Open http://127.0.0.1:5000 — the first login is **admin / admin123** and you
must set a new password immediately.

## How it works

- **Members & books** can be added one-by-one or imported from Excel
  (`.xlsx`). Import matches on the member/book code: existing records are
  never duplicated; empty fields in the system are filled from the Excel
  value; new records are created.
- Every new member gets username = member code, default password = member
  code, and must change the password at first login.
- **Borrowers** (members) log in, browse the catalogue with availability,
  request books, follow request status, and see their loan history and
  on-time performance.
- **Librarians** review requests with each member's performance %, a
  suggestion, and history; approving an request issues the loan with the
  date the member took the book, an adjustable due date and per-day fine.
- Due dates and fines are adjustable per loan; the overdue view shows
  accruing fines to support auditing.
- **Reports** cover day / week / month / quarter / year and custom ranges,
  with top-10 borrowed books, top-10 borrowers (with performance %) and
  top-10 requested books — each as a chart + table card.

## Config

`DATABASE_URL` (Neon Postgres) and `SECRET_KEY` are read from the
environment. Defaults live in `config.py` — override `DATABASE_URL` in
production and rotate the Neon password if it was ever committed.
