(() => {
    const dialog = document.getElementById('vivu-confirmation');
    if (!dialog) return;

    window.vivuConfirm = (message) => {
        if (typeof dialog.showModal !== 'function') return Promise.resolve(window.confirm(message));
        if (dialog.open) return Promise.resolve(false);
        dialog.querySelector('#vivu-confirmation-message').textContent = message;
        dialog.returnValue = '';
        dialog.showModal();
        return new Promise(resolve => {
            dialog.addEventListener('close', () => resolve(dialog.returnValue === 'confirm'), {once: true});
        });
    };

    document.querySelectorAll('form[data-confirm-message]').forEach(form => {
        form.addEventListener('submit', async event => {
            event.preventDefault();
            if (await window.vivuConfirm(form.dataset.confirmMessage)) {
                HTMLFormElement.prototype.submit.call(form);
            }
        });
    });
})();
