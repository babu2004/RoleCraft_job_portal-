// ==============================================================
// Smart Job Search and Recruitment Portal - Vanilla JavaScript
// ==============================================================

document.addEventListener('DOMContentLoaded', function () {
  // 1. Automatic Dismissal for Flash Messages after 5 seconds
  const alerts = document.querySelectorAll('.alert-dismissible');
  alerts.forEach(function (alert) {
    setTimeout(function () {
      const bsAlert = bootstrap.Alert.getOrCreateInstance(alert);
      if (bsAlert) {
        bsAlert.close();
      }
    }, 5000);
  });

  // 2. Client-side PDF File Validation
  const fileInputs = document.querySelectorAll('input[type="file"][accept*=".pdf"]');
  fileInputs.forEach(function (input) {
    input.addEventListener('change', function () {
      const file = this.files[0];
      if (file) {
        const fileExt = file.name.split('.').pop().toLowerCase();
        if (fileExt !== 'pdf') {
          alert('Error: Only PDF documents are allowed as resume.');
          this.value = '';
          return;
        }
        // Check size (5MB = 5 * 1024 * 1024 bytes)
        const maxSize = 5 * 1024 * 1024;
        if (file.size > maxSize) {
          alert('Error: File size exceeds the maximum limit of 5 MB.');
          this.value = '';
          return;
        }
      }
    });
  });

  // 3. Confirm Delete Handlers
  const deleteForms = document.querySelectorAll('.confirm-action');
  deleteForms.forEach(function (form) {
    form.addEventListener('submit', function (e) {
      const message = form.getAttribute('data-confirm') || 'Are you sure you want to perform this action?';
      if (!confirm(message)) {
        e.preventDefault();
      }
    });
  });

  // 4. Role Selection enhancement on registration
  const roleCards = document.querySelectorAll('.role-select-card');
  roleCards.forEach(function (card) {
    card.addEventListener('click', function () {
      roleCards.forEach(c => c.classList.remove('border-primary', 'bg-light'));
      this.classList.add('border-primary', 'bg-light');
      const radio = this.querySelector('input[type="radio"]');
      if (radio) {
        radio.checked = true;
      }
    });
  });
});
