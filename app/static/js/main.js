/* ═══════════════════════════════════════════════════════════
   Community Library — main.js
═══════════════════════════════════════════════════════════ */

/* ── Chart helpers ───────────────────────────────────────
   Defined at the top level so template <script> blocks can
   call them as soon as Chart.js is available.           */

window.barChart = function (canvasId, labels, values, opts) {
  var c = document.getElementById(canvasId);
  if (!c || !window.Chart) return null;
  return new Chart(c, {
    type: 'bar',
    data: {
      labels: labels,
      datasets: [{
        data: values,
        backgroundColor: 'rgba(79,70,229,.75)',
        hoverBackgroundColor: '#4f46e5',
        borderRadius: 5,
        borderSkipped: false,
      }]
    },
    options: Object.assign({
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: '#f1f5f9' } },
        x: { grid: { display: false } }
      }
    }, opts || {})
  });
};

window.doughnutChart = function (canvasId, labels, values) {
  var c = document.getElementById(canvasId);
  if (!c || !window.Chart) return null;
  return new Chart(c, {
    type: 'doughnut',
    data: {
      labels: labels,
      datasets: [{
        data: values,
        backgroundColor: ['#4f46e5','#059669','#d97706','#dc2626','#64748b','#a855f7'],
        borderWidth: 2,
        borderColor: '#fff',
        hoverOffset: 6,
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: 'right', labels: { font: { size: 12 }, padding: 16 } } },
      cutout: '62%',
    }
  });
};

window.lineChart = function (canvasId, labels, values) {
  var c = document.getElementById(canvasId);
  if (!c || !window.Chart) return null;
  return new Chart(c, {
    type: 'line',
    data: {
      labels: labels,
      datasets: [{
        data: values,
        borderColor: '#4f46e5',
        fill: true,
        backgroundColor: 'rgba(79,70,229,.08)',
        tension: .35,
        pointBackgroundColor: '#4f46e5',
        pointRadius: 4,
        pointHoverRadius: 6,
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: '#f1f5f9' } },
        x: { grid: { display: false } }
      }
    }
  });
};

/* ── Everything else runs after DOM is ready ─────────── */
document.addEventListener('DOMContentLoaded', function () {
  var path = location.pathname.split('?')[0];
  document.querySelectorAll('.sidebar nav a').forEach(function (a) {
    if (a.getAttribute('href') === path) a.classList.add('active');
  });

  /* ── Mobile sidebar toggle ───────────────────────────── */
  var toggle  = document.getElementById('menuToggle');
  var sidebar = document.getElementById('sidebar');
  var overlay = document.getElementById('sidebarOverlay');

  function openSidebar() {
    sidebar && sidebar.classList.add('open');
    overlay && overlay.classList.add('show');
    toggle  && toggle.classList.add('open');
    document.body.style.overflow = 'hidden';
  }
  function closeSidebar() {
    sidebar && sidebar.classList.remove('open');
    overlay && overlay.classList.remove('show');
    toggle  && toggle.classList.remove('open');
    document.body.style.overflow = '';
  }

  if (toggle) {
    toggle.addEventListener('click', function () {
      sidebar && sidebar.classList.contains('open') ? closeSidebar() : openSidebar();
    });
  }
  if (overlay) {
    overlay.addEventListener('click', closeSidebar);
  }
  /* Close sidebar when a nav link is tapped on mobile */
  if (sidebar) {
    sidebar.querySelectorAll('nav a').forEach(function (a) {
      a.addEventListener('click', function () {
        if (window.innerWidth <= 768) closeSidebar();
      });
    });
  }

  /* ── Auto-dismiss flash messages ─────────────────────── */
  document.querySelectorAll('.flash').forEach(function (el) {
    setTimeout(function () {
      el.style.transition = 'opacity .4s, max-height .4s, margin .4s, padding .4s';
      el.style.opacity = '0';
      el.style.maxHeight = '0';
      el.style.marginBottom = '0';
      el.style.padding = '0';
    }, 5000);
  });

  /* ══════════════════════════════════════════════════════
     MODAL SYSTEM
  ══════════════════════════════════════════════════════ */

  /**
   * Open a modal overlay by ID.
   * Usage:  openModal('modal-book-new')
   */
  window.openModal = function (id) {
    var overlay = document.getElementById(id);
    if (!overlay) return;
    overlay.classList.add('open');
    document.body.style.overflow = 'hidden';
    // Focus first focusable element
    var first = overlay.querySelector('input:not([type=hidden]), select, textarea, button:not(.modal-close)');
    if (first) setTimeout(function () { first.focus(); }, 220);
  };

  /**
   * Close a modal overlay by ID or by passing any child element.
   */
  window.closeModal = function (idOrEl) {
    var overlay = typeof idOrEl === 'string'
      ? document.getElementById(idOrEl)
      : idOrEl.closest('.modal-overlay');
    if (!overlay) return;
    overlay.classList.remove('open');
    document.body.style.overflow = '';
  };

  /* Close on overlay click (outside dialog box) */
  document.querySelectorAll('.modal-overlay').forEach(function (overlay) {
    overlay.addEventListener('click', function (e) {
      if (e.target === overlay) closeModal(overlay);
    });
  });

  /* Close on Escape key */
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') {
      var open = document.querySelector('.modal-overlay.open');
      if (open) closeModal(open);
    }
  });

  /* data-modal-open="<id>" triggers */
  document.querySelectorAll('[data-modal-open]').forEach(function (btn) {
    btn.addEventListener('click', function (e) {
      e.preventDefault();
      openModal(btn.dataset.modalOpen);
    });
  });

  /* data-modal-close triggers */
  document.querySelectorAll('[data-modal-close]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      closeModal(btn);
    });
  });

  /* Auto-open a modal if URL hash matches its ID */
  if (location.hash) {
    var target = document.getElementById(location.hash.slice(1));
    if (target && target.classList.contains('modal-overlay')) {
      openModal(target.id);
    }
  }

  /* ── Charts ──────────────────────────────────────────── */
  /* (barChart / doughnutChart / lineChart are defined above
     at module scope so template scripts can call them)   */

});
