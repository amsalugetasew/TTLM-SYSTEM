/* ═══════════════════════════════════════════════════════════
   Sera CMS – Main JavaScript
   ═══════════════════════════════════════════════════════════ */

// ── Sidebar toggle (mobile) ──────────────────────────────────
const menuToggle = document.getElementById('menuToggle');
const sidebar    = document.getElementById('sidebar');
if (menuToggle && sidebar) {
  menuToggle.addEventListener('click', (e) => {
    e.stopPropagation();
    sidebar.classList.toggle('open');
  });
  document.addEventListener('click', (e) => {
    if (sidebar.classList.contains('open') &&
        !sidebar.contains(e.target) && e.target !== menuToggle) {
      sidebar.classList.remove('open');
    }
  });
}

// ── Mobile public nav ────────────────────────────────────────
const mobileMenuBtn = document.getElementById('mobileMenuBtn');
const pubNav        = document.getElementById('pubNav');
if (mobileMenuBtn && pubNav) {
  mobileMenuBtn.addEventListener('click', () => pubNav.classList.toggle('open'));
}

// ── User dropdown ─────────────────────────────────────────────
const userChip     = document.getElementById('userChip');
const userDropdown = document.getElementById('userDropdown');
if (userChip && userDropdown) {
  userChip.addEventListener('click', (e) => {
    e.stopPropagation();
    userDropdown.classList.toggle('open');
  });
  document.addEventListener('click', () => {
    userDropdown.classList.remove('open');
  });
}

// ── Auto-dismiss alerts ──────────────────────────────────────
document.querySelectorAll('.alert').forEach(el => {
  setTimeout(() => {
    el.style.transition = 'opacity .4s';
    el.style.opacity = '0';
    setTimeout(() => el.remove(), 400);
  }, 5000);
});

// ── Global search (books + members) ──────────────────────────
(function () {
  const input   = document.getElementById('globalSearch');
  const results = document.getElementById('globalResults');
  if (!input || !results) return;

  let timer;
  input.addEventListener('input', () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (q.length < 2) { results.innerHTML = ''; return; }
    timer = setTimeout(() => runSearch(q), 220);
  });

  document.addEventListener('click', (e) => {
    if (!input.contains(e.target) && !results.contains(e.target))
      results.innerHTML = '';
  });

  async function runSearch(q) {
    const enc = encodeURIComponent(q);
    const [books, members] = await Promise.all([
      fetch(`/lms/api/search-book?q=${enc}`).then(r => r.json()).catch(() => []),
      fetch(`/lms/api/search-member?q=${enc}`).then(r => r.json()).catch(() => [])
    ]);
    results.innerHTML = '';
    if (!books.length && !members.length) {
      results.innerHTML = '<div class="gsr-item" style="color:var(--text-muted)">No results</div>';
      return;
    }
    books.slice(0, 5).forEach(b => {
      const d = document.createElement('div');
      d.className = 'gsr-item';
      d.innerHTML = `<span class="gsr-type">Book</span> <strong>${b.title_en}</strong> <span style="color:var(--text-muted);font-size:.78rem">${b.book_code}</span>`;
      d.onclick = () => location.href = `/lms/books/${b.id}`;
      results.appendChild(d);
    });
    members.slice(0, 5).forEach(m => {
      const d = document.createElement('div');
      d.className = 'gsr-item';
      d.innerHTML = `<span class="gsr-type">Member</span> <strong>${m.full_name_en}</strong> <span style="color:var(--text-muted);font-size:.78rem">${m.member_code}</span>`;
      d.onclick = () => location.href = `/lms/members/${m.id}`;
      results.appendChild(d);
    });
  }
})();

// ── Autocomplete helper (issue book form) ────────────────────
function setupAutocomplete(inputId, listId, hiddenId, selectedId, apiUrl, valueGetter, labelGetter) {
  const input    = document.getElementById(inputId);
  const list     = document.getElementById(listId);
  const hidden   = document.getElementById(hiddenId);
  const selected = document.getElementById(selectedId);
  if (!input || !list) return;

  let currentIdx = -1;
  let debounceTimer;

  input.addEventListener('input', () => {
    clearTimeout(debounceTimer);
    const q = input.value.trim();
    if (q.length < 1) { list.innerHTML = ''; hidden.value = ''; selected.innerHTML = ''; return; }
    debounceTimer = setTimeout(() => fetchResults(q), 200);
  });

  input.addEventListener('keydown', (e) => {
    const items = list.querySelectorAll('.autocomplete-item');
    if (e.key === 'ArrowDown') { e.preventDefault(); currentIdx = Math.min(currentIdx + 1, items.length - 1); highlightItem(items); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); currentIdx = Math.max(currentIdx - 1, 0); highlightItem(items); }
    else if (e.key === 'Enter' && currentIdx >= 0) { e.preventDefault(); items[currentIdx]?.click(); }
    else if (e.key === 'Escape') { list.innerHTML = ''; }
  });

  document.addEventListener('click', (e) => {
    if (!input.contains(e.target) && !list.contains(e.target)) list.innerHTML = '';
  });

  function highlightItem(items) {
    items.forEach((it, i) => it.classList.toggle('highlighted', i === currentIdx));
  }
  function fetchResults(q) {
    fetch(`${apiUrl}?q=${encodeURIComponent(q)}`)
      .then(r => r.json())
      .then(results => {
        list.innerHTML = '';
        currentIdx = -1;
        if (!results.length) {
          list.innerHTML = '<div class="autocomplete-item" style="color:var(--text-muted)">No results</div>';
          return;
        }
        results.forEach(r => {
          const item = document.createElement('div');
          item.className = 'autocomplete-item';
          item.innerHTML = labelGetter(r);
          item.addEventListener('click', () => {
            hidden.value = valueGetter(r);
            input.value  = valueGetter(r);
            selected.innerHTML = labelGetter(r);
            list.innerHTML = '';
          });
          list.appendChild(item);
        });
      })
      .catch(() => { list.innerHTML = ''; });
  }
}

// ── Smooth scroll ─────────────────────────────────────────────
document.querySelectorAll('a[href^="#"]').forEach(a => {
  a.addEventListener('click', (e) => {
    const id = a.getAttribute('href').slice(1);
    const target = document.getElementById(id);
    if (target) { e.preventDefault(); target.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
  });
});

// ── Confirm destructive actions ───────────────────────────────
document.querySelectorAll('[data-confirm]').forEach(el => {
  el.addEventListener('click', (e) => {
    if (!confirm(el.dataset.confirm)) e.preventDefault();
  });
});

// ── Public section highlighting ───────────────────────────────
(function () {
  const sections = document.querySelectorAll('section[id]');
  if (!sections.length) return;
  const navLinks = document.querySelectorAll('.pub-nav a[href*="#"]');
  const observer = new IntersectionObserver((entries) => {
    entries.forEach(en => {
      if (en.isIntersecting) {
        navLinks.forEach(l => l.classList.remove('active'));
        const link = document.querySelector(`.pub-nav a[href="#${en.target.id}"]`);
        if (link) link.classList.add('active');
      }
    });
  }, { threshold: 0.4 });
  sections.forEach(s => observer.observe(s));
})();

/* ════════════════════════════════════════════════════════════════
   MODAL ENGINE
════════════════════════════════════════════════════════════════ */
(function () {
  // openModal(id) / closeModal(id)
  window.openModal = function (id) {
    const bd = document.getElementById(id);
    if (!bd) return;
    bd.classList.add('open');
    document.body.style.overflow = 'hidden';
    const first = bd.querySelector('input:not([type=hidden]),select,textarea');
    if (first) setTimeout(() => first.focus(), 120);
  };
  window.closeModal = function (id) {
    const bd = document.getElementById(id);
    if (!bd) return;
    bd.classList.remove('open');
    document.body.style.overflow = '';
  };

  // Close on backdrop click
  document.addEventListener('click', (e) => {
    if (e.target.classList.contains('modal-backdrop')) {
      e.target.classList.remove('open');
      document.body.style.overflow = '';
    }
  });

  // Close on Escape
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      document.querySelectorAll('.modal-backdrop.open').forEach(bd => {
        bd.classList.remove('open');
      });
      document.body.style.overflow = '';
    }
  });

  // Wire [data-modal-open] and [data-modal-close] attribute triggers
  document.addEventListener('click', (e) => {
    const opener = e.target.closest('[data-modal-open]');
    if (opener) { openModal(opener.dataset.modalOpen); return; }
    const closer = e.target.closest('[data-modal-close]');
    if (closer) { closeModal(closer.dataset.modalClose); }
  });
})();

/* ════════════════════════════════════════════════════════════════
   INTERACTIVE TABLE — client-side sort
════════════════════════════════════════════════════════════════ */
(function () {
  document.querySelectorAll('.it-table').forEach(table => {
    const headers = table.querySelectorAll('th:not(.no-sort)');
    headers.forEach((th, colIdx) => {
      th.addEventListener('click', () => {
        const asc = !th.classList.contains('sort-asc');
        // Clear all
        table.querySelectorAll('th').forEach(h => h.classList.remove('sort-asc','sort-desc'));
        th.classList.add(asc ? 'sort-asc' : 'sort-desc');

        const tbody = table.querySelector('tbody');
        const rows  = Array.from(tbody.querySelectorAll('tr'));
        rows.sort((a, b) => {
          const aVal = (a.cells[colIdx]?.innerText || '').trim().toLowerCase();
          const bVal = (b.cells[colIdx]?.innerText || '').trim().toLowerCase();
          // Numeric sort if both look like numbers
          const aNum = parseFloat(aVal), bNum = parseFloat(bVal);
          if (!isNaN(aNum) && !isNaN(bNum)) return asc ? aNum - bNum : bNum - aNum;
          return asc ? aVal.localeCompare(bVal,'am') : bVal.localeCompare(aVal,'am');
        });
        rows.forEach(r => tbody.appendChild(r));
      });
    });
  });
})();

/* ════════════════════════════════════════════════════════════════
   INTERACTIVE TABLE — row click (highlight + open detail link)
════════════════════════════════════════════════════════════════ */
(function () {
  document.querySelectorAll('.it-table tbody tr[data-href]').forEach(row => {
    row.addEventListener('click', (e) => {
      // Don't navigate if clicking a button/link/form inside the row
      if (e.target.closest('a,button,form,input,select')) return;
      row.classList.add('row-flash');
      setTimeout(() => { window.location = row.dataset.href; }, 150);
    });
  });
})();
