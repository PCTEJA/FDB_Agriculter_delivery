/* AgriDirect — main.js */

document.addEventListener('DOMContentLoaded', function () {

  // ── Mobile nav toggle ──────────────────────────────────────────────────────
  const navToggle = document.getElementById('navToggle');
  const navLinks  = document.querySelector('.nav-links');
  if (navToggle && navLinks) {
    navToggle.addEventListener('click', () => {
      navLinks.classList.toggle('open');
    });
    // Close on outside click
    document.addEventListener('click', (e) => {
      if (!navToggle.contains(e.target) && !navLinks.contains(e.target)) {
        navLinks.classList.remove('open');
      }
    });
  }

  // ── Auto-dismiss flash messages after 5s ──────────────────────────────────
  document.querySelectorAll('.flash').forEach(flash => {
    setTimeout(() => {
      flash.style.transition = 'opacity 0.4s';
      flash.style.opacity = '0';
      setTimeout(() => flash.remove(), 400);
    }, 5000);
  });

  // ── Confirm on danger buttons ─────────────────────────────────────────────
  document.querySelectorAll('[data-confirm]').forEach(btn => {
    btn.addEventListener('click', function (e) {
      if (!confirm(this.dataset.confirm)) e.preventDefault();
    });
  });

  // ── Prevent double-submit on forms ───────────────────────────────────────
  document.querySelectorAll('form').forEach(form => {
    if (form.dataset.noDisable !== undefined) return;   // qty forms opt out
    form.addEventListener('submit', function () {
      const btns = this.querySelectorAll('button[type=submit]');
      btns.forEach(btn => {
        if (!btn.dataset.noDisable) btn.disabled = true;
      });
    });
  });

});
