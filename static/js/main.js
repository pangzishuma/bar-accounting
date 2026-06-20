// ─── Modal helpers ─────────────────────────────────────────────
function openModal(id) {
  document.getElementById(id).classList.add('active');
}

function closeModal(id) {
  document.getElementById(id).classList.remove('active');
}

// Close modal on overlay click
document.addEventListener('click', function(e) {
  if (e.target.classList.contains('modal-overlay')) {
    e.target.classList.remove('active');
  }
});

// ─── Confirm delete ────────────────────────────────────────────
function confirmDelete(msg, formId) {
  if (confirm(msg || '确定要删除吗？')) {
    document.getElementById(formId).submit();
  }
}

// ─── Form validation ───────────────────────────────────────────
document.addEventListener('DOMContentLoaded', function() {
  // Auto-submit filter forms on change
  document.querySelectorAll('.filter-bar select, .filter-bar input[type="date"]').forEach(function(el) {
    el.addEventListener('change', function() {
      this.closest('form') && this.closest('form').submit();
    });
  });

  // ─── PWA Install Prompt ───────────────────────────────────────
  let deferredPrompt = null;

  window.addEventListener('beforeinstallprompt', function(e) {
    e.preventDefault();
    deferredPrompt = e;
    // Show banner only if not dismissed and on mobile
    if (window.innerWidth <= 768 && !localStorage.getItem('pwaBannerDismissed')) {
      document.getElementById('pwaBanner').classList.add('show');
    }
  });

  document.getElementById('installBtn').addEventListener('click', function() {
    if (!deferredPrompt) return;
    deferredPrompt.prompt();
    deferredPrompt.userChoice.then(function(result) {
      if (result.outcome === 'accepted') {
        document.getElementById('pwaBanner').classList.remove('show');
        localStorage.setItem('pwaBannerDismissed', 'true');
      }
      deferredPrompt = null;
    });
  });
});
