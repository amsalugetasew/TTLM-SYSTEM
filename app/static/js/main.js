// Mark the active sidebar link.
document.addEventListener('DOMContentLoaded', function () {
  var links = document.querySelectorAll('.sidebar nav a');
  var path = location.pathname;
  links.forEach(function (a) {
    if (a.getAttribute('href') === path.split('?')[0]) a.classList.add('active');
  });
});

// Small helper: draw a bar chart if the canvas exists.
function barChart(canvasId, labels, values, opts) {
  var c = document.getElementById(canvasId);
  if (!c || !window.Chart) return null;
  return new Chart(c, {
    type: 'bar',
    data: { labels: labels, datasets: [{ data: values, backgroundColor: '#2563eb', borderRadius: 4 }] },
    options: Object.assign({
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: { y: { beginAtZero: true, ticks: { precision: 0 } } }
    }, opts || {})
  });
}

function doughnutChart(canvasId, labels, values) {
  var c = document.getElementById(canvasId);
  if (!c || !window.Chart) return null;
  return new Chart(c, {
    type: 'doughnut',
    data: { labels: labels, datasets: [{ data: values, backgroundColor: ['#2563eb', '#16a34a', '#d97706', '#dc2626', '#64748b', '#a855f7'] }] },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'right' } } }
  });
}

function lineChart(canvasId, labels, values) {
  var c = document.getElementById(canvasId);
  if (!c || !window.Chart) return null;
  return new Chart(c, {
    type: 'line',
    data: { labels: labels, datasets: [{ data: values, borderColor: '#2563eb', fill: true, backgroundColor: 'rgba(37,99,235,.15)', tension: .25 }] },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true, ticks: { precision: 0 } } } }
  });
}
